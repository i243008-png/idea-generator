import csv
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
PATH = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data/labels/hafsa_label_sheet_batch2.csv")
DIMS = ["demand_pain", "competition", "differentiation", "feasibility", "risk", "learning"]

with PATH.open(newline="", encoding="utf-8-sig") as f:
    reader = csv.DictReader(f)
    fields = reader.fieldnames
    rows = list(reader)


def save() -> None:
    with PATH.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


todo = [r for r in rows if not r["checked_by_hafsa"]]
print(f"{len(todo)} rows to score. Six numbers 0-5, higher = better:")
print("  " + ", ".join(DIMS))
for r in todo:
    print("\n" + "=" * 70)
    print(f"ROW {r['row']}: {r['idea_name']}")
    print(r["idea_text"][:300])
    for i in (1, 2, 3):
        print(f"  evidence {i}: {r[f'ev{i}_text'][:160]}")
    while True:
        a = input("6 numbers | s=skip | q=quit > ").strip().lower()
        if a == "q":
            save()
            print("saved, bye")
            raise SystemExit
        if a == "s":
            r["notes"] = "skip: evidence weak (Hafsa)"
            r["checked_by_hafsa"] = "skipped"
            break
        try:
            nums = [float(x) for x in a.split()]
        except ValueError:
            nums = []
        if len(nums) == 6 and all(0 <= n <= 5 for n in nums):
            for d, n in zip(DIMS, nums, strict=True):
                r[d] = str(n)
            r["notes"] = "scored by Hafsa"
            r["checked_by_hafsa"] = "yes"
            break
        print("  type 6 numbers between 0 and 5, or s or q")
    save()
save()
print("Done. Rows scored:", sum(1 for r in rows if r["checked_by_hafsa"] == "yes"))
