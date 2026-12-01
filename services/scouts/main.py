"""M4 Scout agents supporting Hacker News, GitHub, Reddit, and offline snapshot fallback."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel

from schemas.models import IdeaCard, IdeaStage, utc_now_iso
from services.common.service_app import create_service_app

M5_TOOLS_URL = os.getenv("M5_TOOLS_URL", "http://tool-layer:8000").rstrip("/")
SNAPSHOT_PATH = Path(__file__).resolve().parents[2] / "data" / "snapshots" / "seed_cards.jsonl"

app, metrics, logger = create_service_app(
    service_name="scouts",
    title="M4 Scout Agents",
    readiness_check=lambda: True,
)


class ScoutRequest(BaseModel):
    source: str = "all"  # hn | github | reddit | all
    query: str = "developer tools"
    limit: int = 10


def _card_id(prefix: str, unique_key: str) -> str:
    digest = hashlib.sha256(unique_key.encode("utf-8")).hexdigest()[:8]
    return f"card_{prefix}_{digest}"


def _normalize_hn(hits: list[dict[str, Any]], query: str) -> list[IdeaCard]:
    cards: list[IdeaCard] = []
    for h in hits:
        title = (h.get("title") or h.get("story_title") or "").strip()
        if not title:
            continue
        url = h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID', '0')}"
        text = (h.get("story_text") or h.get("comment_text") or title)[:1200]
        created = (h.get("created_at") or utc_now_iso())[:10]
        cards.append(
            IdeaCard(
                id=_card_id("hn", url),
                name=title[:90],
                summary=title[:220],
                problem=text[:240],
                customer="developers and technical builders",
                niche_tags=[query.lower().replace(" ", "_"), "hackernews"],
                stage=IdeaStage.LAUNCHED if "Show HN" in title else IdeaStage.IDEA,
                source="hackernews",
                url=url,
                published_at=created,
                text=f"{title}. {text}",
            )
        )
    return cards


def _normalize_github(items: list[dict[str, Any]], query: str) -> list[IdeaCard]:
    cards: list[IdeaCard] = []
    for repo in items:
        name = repo.get("full_name") or repo.get("name") or ""
        url = repo.get("html_url") or ""
        desc = (repo.get("description") or "Open source repository").strip()
        if not name or not url:
            continue
        topics = repo.get("topics") or []
        tags = [t.lower() for t in topics[:3]] or [query.lower().replace(" ", "_"), "devtools"]
        cards.append(
            IdeaCard(
                id=_card_id("gh", url),
                name=name[:90],
                summary=desc[:220],
                problem=desc[:240],
                customer="software engineers",
                niche_tags=tags,
                stage=IdeaStage.LAUNCHED,
                source="github",
                url=url,
                published_at=(repo.get("created_at") or utc_now_iso())[:10],
                text=f"{name}: {desc}. Stars: {repo.get('stargazers_count', 0)}",
            )
        )
    return cards


def _normalize_reddit(children: list[dict[str, Any]], query: str) -> list[IdeaCard]:
    cards: list[IdeaCard] = []
    for child in children:
        post = child.get("data", {})
        title = (post.get("title") or "").strip()
        permalink = post.get("permalink") or ""
        if not title:
            continue
        url = f"https://www.reddit.com{permalink}" if permalink else (post.get("url") or "")
        selftext = (post.get("selftext") or title)[:1000]
        cards.append(
            IdeaCard(
                id=_card_id("rd", url or title),
                name=title[:90],
                summary=title[:220],
                problem=selftext[:240],
                customer="startup founders and builders",
                niche_tags=[query.lower().replace(" ", "_"), "reddit"],
                stage=IdeaStage.IDEA,
                source="reddit",
                url=url or "https://www.reddit.com/r/SideProject/",
                published_at=utc_now_iso()[:10],
                text=f"{title}. {selftext}",
            )
        )
    return cards


async def _fetch_via_m5(url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=12.0) as client:
        resp = await client.post(
            f"{M5_TOOLS_URL}/fetch",
            json={"url": url, "params": params or {}, "respect_robots": True},
        )
        resp.raise_for_status()
        return dict(resp.json())


async def scout_source(source: str, query: str, limit: int = 10) -> tuple[list[IdeaCard], str | None]:
    """Fetch and normalize cards from one source via M5, capturing graceful error fallback."""
    try:
        if source == "hn":
            res = await _fetch_via_m5(
                "https://hn.algolia.com/api/v1/search",
                {"query": query, "tags": "story", "hitsPerPage": limit},
            )
            return _normalize_hn(res.get("data", {}).get("hits", []), query), None
        if source == "github":
            res = await _fetch_via_m5(
                "https://api.github.com/search/repositories",
                {"q": query, "sort": "stars", "per_page": limit},
            )
            return _normalize_github(res.get("data", {}).get("items", []), query), None
        if source == "reddit":
            res = await _fetch_via_m5(
                "https://www.reddit.com/r/SideProject/search.json",
                {"q": query, "restrict_sr": 1, "limit": limit},
            )
            children = res.get("data", {}).get("data", {}).get("children", [])
            return _normalize_reddit(children, query), None
        return [], f"Unknown source '{source}'"
    except Exception as exc:
        metrics.inc(f"scout_{source}_errors_total")
        return [], str(exc)


@app.post("/scout")
async def run_scout(req: ScoutRequest) -> dict[str, Any]:
    sources = ["hn", "github", "reddit"] if req.source == "all" else [req.source]
    all_cards: list[IdeaCard] = []
    errors: dict[str, str] = {}

    results = await asyncio.gather(*(scout_source(s, req.query, req.limit) for s in sources))
    for src, (cards, err) in zip(sources, results, strict=True):
        all_cards.extend(cards)
        if err:
            errors[src] = err

    # Fallback to matching cards from snapshot if live sources failed/rate-limited
    used_snapshot = False
    if not all_cards and SNAPSHOT_PATH.exists():
        used_snapshot = True
        terms = [t.lower() for t in req.query.split() if len(t) > 2]
        with SNAPSHOT_PATH.open("r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                row = json.loads(line)
                hay = f"{row.get('name', '')} {row.get('summary', '')} {row.get('text', '')}".lower()
                if not terms or any(t in hay for t in terms):
                    all_cards.append(IdeaCard(**row))
                    if len(all_cards) >= req.limit:
                        break

    metrics.inc("cards_scouted_total", len(all_cards))
    return {
        "cards": [c.model_dump() for c in all_cards],
        "count": len(all_cards),
        "errors": errors,
        "used_snapshot_fallback": used_snapshot,
    }


def cli() -> None:
    parser = argparse.ArgumentParser(description="M4 Scheduled Scout Runner")
    parser.add_argument("--source", default="hn", choices=["hn", "github", "reddit", "all"])
    parser.add_argument("--query", default="developer tools")
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    out = asyncio.run(run_scout(ScoutRequest(source=args.source, query=args.query, limit=args.limit)))
    print(json.dumps({"source": args.source, "count": out["count"], "errors": out["errors"]}))


if __name__ == "__main__":
    cli()
