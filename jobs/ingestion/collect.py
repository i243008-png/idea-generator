"""M4/M6i: collect real cards from live sources and save them, without duplicate URLs."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from services.common.card_quality import normalize_url
from services.scouts.main import filter_quality_cards, scout_source

OUT = Path(__file__).resolve().parents[2] / "data" / "snapshots" / "real_cards.jsonl"
QUERIES = [
    "developer tools", "education", "study app", "machine learning", "llm agents",
    "security", "privacy", "data pipeline", "climate", "health",
    "finance", "productivity", "accessibility", "e-commerce", "devops",
    "testing", "monitoring", "automation", "open source", "mobile app",
]
LIMIT = 100
PAUSE_SECONDS = 7  # GitHub allows about 10 unauthenticated searches a minute
PRODUCTHUNT_TOPICS = ["developer-tools", "education", "artificial-intelligence"]


def _url_key(url: str) -> str:
    return normalize_url(url)


def load_urls(path: Path) -> set[str]:
    if not path.exists():
        return set()
    with path.open(encoding="utf-8") as f:
        return {_url_key(json.loads(line)["url"]) for line in f if line.strip()}


async def main() -> None:
    has_producthunt_token = bool(os.getenv("PRODUCTHUNT_TOKEN", "").strip())
    if not has_producthunt_token:
        print("Skipping Product Hunt: set PRODUCTHUNT_TOKEN in the environment to enable it.")
    seen = load_urls(OUT)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    for query in QUERIES:
        for source in ["hn", "github"]:
            cards, error = await scout_source(source, query, LIMIT)
            cards = filter_quality_cards(cards)
            new = 0
            with OUT.open("a", encoding="utf-8") as f:
                for card in cards:
                    row = card.model_dump(mode="json")
                    if _url_key(row["url"]) in seen:
                        continue
                    seen.add(_url_key(row["url"]))
                    f.write(json.dumps(row) + "\n")
                    new += 1
            note = f" ERROR: {error}" if error else ""
            print(f"{source:7} {query:18} +{new:3}  total {len(seen)}{note}")
        await asyncio.sleep(PAUSE_SECONDS)

    if has_producthunt_token:
        for topic in PRODUCTHUNT_TOPICS:
            cards, error = await scout_source("producthunt", topic, limit=20)
            cards = filter_quality_cards(cards)
            new = 0
            with OUT.open("a", encoding="utf-8") as f:
                for card in cards:
                    row = card.model_dump(mode="json")
                    if _url_key(row["url"]) in seen:
                        continue
                    seen.add(_url_key(row["url"]))
                    f.write(json.dumps(row) + "\n")
                    new += 1
            note = f" ERROR: {error}" if error else ""
            print(f"producthunt {topic:18} +{new:3}  total {len(seen)}{note}")


if __name__ == "__main__":
    asyncio.run(main())
