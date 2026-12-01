"""M6i Ingestion job: reads snapshot/scout JSONL, dedupes, indexes into M6, logs drift."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import httpx


def run_ingestion(snapshot_path: Path, kb_url: str, agentops_url: str | None = None) -> dict[str, int]:
    cards = []
    with snapshot_path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                cards.append(json.loads(line))

    total_added = 0
    total_dropped = 0
    total_cards = 0
    batch_size = 300
    with httpx.Client(timeout=30.0) as client:
        for i in range(0, len(cards), batch_size):
            batch = cards[i : i + batch_size]
            resp = client.post(
                f"{kb_url.rstrip('/')}/ingest",
                json={"cards": batch, "run_source": snapshot_path.name},
            )
            resp.raise_for_status()
            res = resp.json()
            total_added += res["added"]
            total_dropped += res["dropped"]
            total_cards = res["total_cards"]

        if agentops_url:
            stats = client.get(f"{kb_url.rstrip('/')}/stats").json()
            client.post(f"{agentops_url.rstrip('/')}/drift/report", json={"kb_stats": stats})

    return {"added": total_added, "dropped": total_dropped, "total_cards": total_cards}


def main() -> None:
    parser = argparse.ArgumentParser(description="M6i Idempotent Ingestion Job")
    parser.add_argument(
        "--snapshot",
        default=str(Path(__file__).resolve().parents[2] / "data" / "snapshots" / "seed_cards.jsonl"),
    )
    parser.add_argument("--kb-url", default=os.getenv("M6_KB_URL", "http://kb:8000"))
    parser.add_argument("--agentops-url", default=os.getenv("M13_AGENTICOPS_URL", ""))
    args = parser.parse_args()
    res = run_ingestion(Path(args.snapshot), args.kb_url, args.agentops_url or None)
    print(json.dumps(res))


if __name__ == "__main__":
    main()
