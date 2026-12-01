"""M4/M6i: collect real cards from live sources and save them, without duplicate URLs."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from services.scouts.main import scout_source

OUT = Path(__file__).resolve().parents[2] / "data" / "snapshots" / "real_cards.jsonl"
SOURCES = ["hn", "github"]
QUERIES = [
    "developer tools", "education", "study app", "machine learning", "llm agents",
    "security", "privacy", "data pipeline", "climate", "health",
    "finance", "productivity", "accessibility", "e-commerce", "devops",
    "testing", "monitoring", "automation", "open source", "mobile app",
]
LIMIT = 100
PAUSE_SECONDS = 7  # GitHub allows about 10 unauthenticated searches a minute


def load_urls(path: Path) -> set[str]:
    if not path.exists():
        return set()
    with path.open(encoding="utf-8") as f:
        return {json.loads(line)["url"] for line in f if line.strip()}


async def main() -> None:
    seen = load_urls(OUT)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    for query in QUERIES:
        for source in SOURCES:
            cards, error = await scout_source(source, query, LIMIT)
            new = 0
            with OUT.open("a", encoding="utf-8") as f:
                for card in cards:
                    row = card.model_dump(mode="json")
                    if row["url"] in seen:
                        continue
                    seen.add(row["url"])
                    f.write(json.dumps(row) + "\n")
                    new += 1
            note = f" ERROR: {error}" if error else ""
            print(f"{source:7} {query:18} +{new:3}  total {len(seen)}{note}")
        await asyncio.sleep(PAUSE_SECONDS)


if __name__ == "__main__":
    asyncio.run(main())