"""Blind review of the 16 verdict ideas: score each one without seeing the existing labels."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "eval" / "verdicts" / "labelled_ideas.jsonl"
REVIEWER = sys.argv[1] if len(sys.argv) > 1 else "Hafsa"
SHEET = Path(__file__).resolve().parent / f"{REVIEWER.lower()}_verdict_review.csv"
DIMS = ["demand_pain", "competition", "differentiation", "feasibility", "risk", "learning"]
VERDICTS = {"g": "GO", "p": "PIVOT", "n": "NO-GO", "i": "INSUFFICIENT_EVIDENCE"}
INFO = [
    "id", "title", "description", "estimated_hours", "goal",
    "hours_per_week", "weeks", "team_size", "n_sources", "n_platforms",
]
FIELDS = [*INFO, *DIMS, "verdict", "checked_by"]


def make_sheet() -> None:
    lines = SOURCE.read_text(encoding="utf-8").splitlines()
    ideas = [json.loads(x) for x in lines if x.strip()]
    with SHEET.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        for idea in ideas:
            writer.writerow({k: idea.get(k, "") for k in INFO})


def main() -> None:
    if not SHEET.exists():
        make_sheet()
    with SHEET.open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))

    def save() -> None:
        with SHEET.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)

    todo = [r for r in rows if not r["checked_by"]]
    print(f"{len(todo)} ideas to review. Scores 0-5, higher is better, in this order:")
    print("  " + ", ".join(DIMS))
    print("Verdict letter: G=GO, P=PIVOT, N=NO-GO, I=INSUFFICIENT_EVIDENCE")
    for r in todo:
        print("\n" + "=" * 70)
        print(f"{r['id']}: {r['title']}")
        print(r["description"])
        print(
            f"  goal: {r['goal']} | team of {r['team_size']}, {r['hours_per_week']} h/week "
            f"for {r['weeks']} weeks | estimated {r['estimated_hours']} h"
        )
        print(f"  evidence: {r['n_sources']} sources on {r['n_platforms']} platforms")
        while True:
            answer = input("6 numbers + letter, e.g. 3 2 4 3 4 3 G  (q=quit) > ").strip().lower()
            if answer == "q":
                save()
                print("saved, bye")
                return
            parts = answer.split()
            try:
                nums = [float(x) for x in parts[:6]]
            except ValueError:
                nums = []
            if len(parts) == 7 and len(nums) == 6 and parts[6] in VERDICTS \
                    and all(0 <= n <= 5 for n in nums):
                for dim, n in zip(DIMS, nums, strict=True):
                    r[dim] = str(n)
                r["verdict"] = VERDICTS[parts[6]]
                r["checked_by"] = REVIEWER
                break
            print("  type six numbers between 0 and 5, then one letter G, P, N or I")
        save()
    save()
    print("Done. Ideas reviewed:", sum(1 for r in rows if r["checked_by"] == REVIEWER))


if __name__ == "__main__":
    main()
