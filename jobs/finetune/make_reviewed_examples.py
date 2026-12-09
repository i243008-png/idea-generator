"""Turn hand-scored label sheets into reviewed_examples rows (one per idea and dimension)."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIMENSIONS = ("demand_pain", "competition", "differentiation", "feasibility", "risk", "learning")
SHEETS = ("hafsa_label_sheet.csv", "hafsa_label_sheet_batch2.csv")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=ROOT / "data/snapshots/real_cards.jsonl")
    parser.add_argument("--labels-dir", type=Path, default=ROOT / "data/labels")
    parser.add_argument(
        "--out", type=Path, default=ROOT / "data/finetune/reviewed_examples_hafsa.jsonl"
    )
    parser.add_argument("--reviewer", default="Hafsa")
    parser.add_argument("--confidence", type=float, default=0.8)
    parser.add_argument("--min-evidence", type=int, default=2)
    args = parser.parse_args()

    lines = args.snapshot.read_text(encoding="utf-8").splitlines()
    cards = {c["id"]: c for c in (json.loads(x) for x in lines if x.strip())}

    rows: list[dict[str, object]] = []
    ideas = dropped = 0
    for sheet in SHEETS:
        with (args.labels_dir / sheet).open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                if row["checked_by_hafsa"] != "yes":
                    continue
                evidence = []
                for i in (1, 2, 3):
                    card = cards.get(row[f"ev{i}_id"])
                    if card:
                        evidence.append(
                            {
                                "evidence_id": f"{card['id']}#c0",
                                "card_id": card["id"],
                                "quote": card["summary"].strip()[:300],
                                "source": card["source"],
                                "url": card["url"],
                            }
                        )
                if len(evidence) < args.min_evidence:
                    dropped += 1
                    continue
                ideas += 1
                for dim in DIMENSIONS:
                    score = float(row[dim])
                    rows.append(
                        {
                            "idea_id": f"hafsa_idea_{row['row']}",
                            "idea_title": row["idea_name"],
                            "idea_description": row["idea_text"],
                            "dimension": dim,
                            "score": score,
                            "confidence": args.confidence,
                            "evidence": evidence,
                            "reason": (
                                f"{args.reviewer} scored {dim} {score:g} out of 5 "
                                f"from the cited evidence using rubric {dim}@v3."
                            ),
                            "label_source": "human",
                            "human_checked": True,
                            "checked_by": args.reviewer,
                        }
                    )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8"
    )
    print(f"ideas kept: {ideas}, ideas dropped (too little evidence): {dropped}")
    print(f"wrote {len(rows)} rows to {args.out}")


if __name__ == "__main__":
    main()
