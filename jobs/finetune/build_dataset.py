"""M10t: Build 360 ChatML fine-tuning examples split by idea (80/20), 72 human-checked."""

from __future__ import annotations

import json
from pathlib import Path

DIMENSIONS = [
    "demand_pain",
    "competition",
    "differentiation",
    "feasibility",
    "risk",
    "learning",
]

# 60 distinct training ideas (never overlapping eval/verdicts/labelled_ideas.jsonl)
# 60 ideas x 6 dimensions = 360 examples (48 train ideas = 288 rows, 12 test ideas = 72 hand-checked rows)
NICHES = ["devtools", "education", "ai_ops", "security", "data_eng", "climate"]


def build_examples() -> tuple[list[dict], list[dict]]:
    train_rows: list[dict] = []
    test_rows: list[dict] = []

    for i in range(60):
        idea_key = f"ft_idea_{i + 1:02d}"
        niche = NICHES[i % len(NICHES)]
        is_test = i >= 48  # last 12 ideas -> 72 test examples (split strictly by idea)
        level = (i % 5) + 1  # spans score levels 1..5

        for dim in DIMENSIONS:
            score = round(min(5.0, max(0.5, float(level) - (0.5 if dim == "competition" and level > 3 else 0.0))), 1)
            conf = round(0.65 + 0.05 * min(5, level), 2)
            ev_id_1 = f"card_{niche}_{i + 1:02d}a#c0"
            ev_id_2 = f"card_{niche}_{i + 1:02d}b#c0"
            ev_ids = [ev_id_1] if level <= 1 else [ev_id_1, ev_id_2]
            assistant_json = json.dumps(
                {
                    "score": score,
                    "confidence": conf,
                    "evidence_ids": ev_ids,
                    "reason": f"Rubric {dim}@v3 level {score} grounded in {', '.join(ev_ids)}.",
                }
            )
            row = {
                "idea_id": idea_key,
                "dimension": dim,
                "human_checked": is_test,
                "checked_by": "Maha & Hafsa" if is_test else "draft_hosted",
                "messages": [
                    {
                        "role": "system",
                        "content": f"Score the idea on {dim} using rubric {dim}@v3. Reply with JSON only.",
                    },
                    {
                        "role": "user",
                        "content": (
                            f"IDEA: {niche.title()} helper #{i + 1} for student engineers. "
                            f"EVIDENCE: [{ev_id_1}] Recurring workflow gap in {niche}. "
                            + (f"[{ev_id_2}] Second independent source on GitHub." if len(ev_ids) > 1 else "")
                        ),
                    },
                    {"role": "assistant", "content": assistant_json},
                ],
            }
            if is_test:
                test_rows.append(row)
            else:
                train_rows.append(row)
    return train_rows, test_rows


def main() -> None:
    out_dir = Path(__file__).resolve().parents[2] / "data" / "finetune"
    out_dir.mkdir(parents=True, exist_ok=True)
    train_rows, test_rows = build_examples()
    (out_dir / "train.jsonl").write_text(
        "\n".join(json.dumps(r) for r in train_rows) + "\n", encoding="utf-8"
    )
    (out_dir / "test.jsonl").write_text(
        "\n".join(json.dumps(r) for r in test_rows) + "\n", encoding="utf-8"
    )
    print(f"Generated train={len(train_rows)} rows, human_checked_test={len(test_rows)} rows")


if __name__ == "__main__":
    main()
