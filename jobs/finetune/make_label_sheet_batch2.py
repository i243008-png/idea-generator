"""Batch 2 label sheet: stricter evidence, no AI-drafted scores."""

from __future__ import annotations

import csv
import json
import random
from pathlib import Path

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel

ROOT = Path(__file__).resolve().parents[2]
CARDS = ROOT / "data" / "snapshots" / "real_cards.jsonl"
OLD = ROOT / "data" / "labels" / "hafsa_label_sheet.csv"
OUT = ROOT / "data" / "labels" / "hafsa_label_sheet_batch2.csv"
ROWS = 30
MIN_SIM = 0.18
DIMS = ["demand_pain", "competition", "differentiation", "feasibility", "risk", "learning"]


def owner(card: dict) -> str:
    return card["name"].split("/")[0].lower() if "/" in card["name"] else ""


def repo(card: dict) -> str:
    return str(card["name"]).split("/")[-1].lower()


def is_idea(card: dict) -> bool:
    text = card["summary"].strip()
    if card["source"] == "github":
        return len(text) >= 40 and text.isascii()
    return text.lower().startswith("show hn") and len(text) >= 30


def good_evidence(idea: dict, ev: dict) -> bool:
    if len(ev["summary"].strip()) < 40:
        return False
    if owner(idea) and owner(idea) == owner(ev):
        return False
    return repo(idea) not in (ev["name"] + " " + ev["summary"]).lower()


def main() -> None:
    cards = [json.loads(x) for x in CARDS.read_text(encoding="utf-8").splitlines() if x]
    with OLD.open(encoding="utf-8-sig", newline="") as f:
        used = {r["idea_name"] for r in csv.DictReader(f)}
    docs = [f"{c['name']} {c['summary']}" for c in cards]
    matrix = TfidfVectorizer(stop_words="english", min_df=2).fit_transform(docs)
    rng = random.Random(3186)
    order = [i for i, c in enumerate(cards) if is_idea(c) and c["name"] not in used]
    rng.shuffle(order)

    header = ["row", "idea_name", "idea_text", "idea_url"]
    for i in (1, 2, 3):
        header += [f"ev{i}_id", f"ev{i}_text", f"ev{i}_url"]
    header += DIMS + ["notes", "draft_by", "checked_by_hafsa"]

    seen: set[str] = set()
    n = 0
    with OUT.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(header)
        for i in order:
            idea = cards[i]
            sims = linear_kernel(matrix[i], matrix).ravel()
            sims[i] = 0
            ev: list[dict] = []
            for j in sims.argsort()[::-1][:15]:
                c = cards[j]
                if sims[j] < MIN_SIM or not good_evidence(idea, c) or c["name"] in seen:
                    continue
                ev.append(c)
                if len(ev) == 3:
                    break
            if len(ev) < 3:
                continue
            seen.add(idea["name"])
            n += 1
            row = [100 + n, idea["name"], idea["summary"], idea["url"]]
            for e in ev:
                row += [e["id"], e["summary"][:220], e["url"]]
            w.writerow(row + [""] * (len(DIMS) + 3))
            if n >= ROWS:
                break
    print(f"wrote {n} rows to {OUT}")


if __name__ == "__main__":
    main()
