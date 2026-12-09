"""Build a CSV of real ideas with related evidence cards for hand scoring.

Evidence = the 3 cards most similar to the idea text (TF-IDF), from other sources
or other products. Needs scikit-learn (already in requirements-dev.txt).
"""

from __future__ import annotations

import csv
import json
import random
from pathlib import Path

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel

ROOT = Path(__file__).resolve().parents[2]
CARDS = ROOT / "data" / "snapshots" / "real_cards.jsonl"
OUT = ROOT / "data" / "labels" / "hafsa_label_sheet.csv"
ROWS = 45
MIN_SIM = 0.12
DIMS = ["demand_pain", "competition", "differentiation", "feasibility", "risk", "learning"]


def is_idea(card: dict) -> bool:
    text = card["summary"].strip()
    if card["source"] == "github":
        return len(text) >= 40 and text.isascii()
    return text.lower().startswith("show hn") and len(text) >= 30


def main() -> None:
    cards = [json.loads(x) for x in CARDS.read_text(encoding="utf-8").splitlines() if x]
    docs = [f"{c['name']} {c['summary']}" for c in cards]
    matrix = TfidfVectorizer(stop_words="english", min_df=2).fit_transform(docs)
    rng = random.Random(3185)
    order = [i for i, c in enumerate(cards) if is_idea(c)]
    rng.shuffle(order)

    header = ["row", "idea_name", "idea_text", "idea_url"]
    for i in (1, 2, 3):
        header += [f"ev{i}_id", f"ev{i}_text", f"ev{i}_url"]
    header += DIMS + ["notes", "draft_by", "checked_by_hafsa"]

    OUT.parent.mkdir(parents=True, exist_ok=True)
    seen_names: set[str] = set()
    n = 0
    with OUT.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(header)
        for i in order:
            idea = cards[i]
            sims = linear_kernel(matrix[i], matrix).ravel()
            sims[i] = 0
            best = [j for j in sims.argsort()[::-1][:12] if sims[j] >= MIN_SIM]
            ev: list[dict] = []
            for j in best:
                c = cards[j]
                if c["name"].lower() == idea["name"].lower() or c["name"] in seen_names:
                    continue
                ev.append(c)
                if len(ev) == 3:
                    break
            if len(ev) < 3:
                continue
            seen_names.add(idea["name"])
            n += 1
            row = [n, idea["name"], idea["summary"], idea["url"]]
            for e in ev:
                row += [e["id"], e["summary"][:220], e["url"]]
            w.writerow(row + [""] * (len(DIMS) + 3))
            if n >= ROWS:
                break
    print(f"wrote {n} rows to {OUT}")


if __name__ == "__main__":
    main()
