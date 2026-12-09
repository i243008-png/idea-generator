"""Build a leakage-safe ChatML dataset from source-backed, reviewed scoring labels."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

DIMENSIONS = (
    "demand_pain",
    "competition",
    "differentiation",
    "feasibility",
    "risk",
    "learning",
)
SCORE_LEVELS = set(range(1, 6))
ROOT = Path(__file__).resolve().parents[2]


def _jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise ValueError(f"Required input file does not exist: {path}")
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_public_url(value: str) -> bool:
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower().rstrip(".")
    reserved = host == "example.com" or host.endswith(".example") or host.endswith(".invalid")
    return parsed.scheme == "https" and bool(host) and not reserved


def _verdict_set_keys(path: Path) -> tuple[set[str], set[str]]:
    if not path.exists():
        return set(), set()
    rows = _jsonl(path)
    ids = {str(row.get("id", "")).strip() for row in rows}
    titles = {str(row.get("title", "")).strip().casefold() for row in rows}
    return ids - {""}, titles - {""}


def build_examples(
    source_path: Path,
    snapshot_path: Path,
    verdict_labels_path: Path,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate labels and hold out whole human-reviewed ideas for evaluation."""
    cards = {
        str(row["id"]): row
        for line in snapshot_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
        for row in [json.loads(line)]
    }
    verdict_ids, verdict_titles = _verdict_set_keys(verdict_labels_path)
    raw_rows = _jsonl(source_path)
    if len(raw_rows) < 300:
        raise ValueError(f"Need at least 300 reviewed-source examples; found {len(raw_rows)}.")

    checked_count = 0
    dimensions: set[str] = set()
    score_levels: set[int] = set()
    idea_titles: dict[str, str] = {}
    normalized: list[dict[str, Any]] = []
    unique_keys: set[tuple[str, str]] = set()

    for index, row in enumerate(raw_rows, start=1):
        idea_id = str(row.get("idea_id", "")).strip()
        title = str(row.get("idea_title", "")).strip()
        description = str(row.get("idea_description", "")).strip()
        dimension = str(row.get("dimension", "")).strip()
        score = row.get("score")
        confidence = row.get("confidence")
        evidence = row.get("evidence")
        reason = str(row.get("reason", "")).strip()
        human_checked = row.get("human_checked") is True
        checked_by = str(row.get("checked_by", "")).strip()
        label_source = str(row.get("label_source", "")).strip()

        if not idea_id or not title or not description or dimension not in DIMENSIONS:
            raise ValueError(f"Row {index} is missing idea identity, description, or dimension.")
        if idea_id in verdict_ids or title.casefold() in verdict_titles:
            raise ValueError(f"Row {index} overlaps the separate verdict-labelled set: {idea_id}.")
        if isinstance(score, bool) or not isinstance(score, float | int) or not 1 <= score <= 5:
            raise ValueError(f"Row {index} score must be numeric and within 1..5.")
        if human_checked:
            if confidence is not None and (
                isinstance(confidence, bool)
                or not isinstance(confidence, float | int)
                or not 0 <= confidence <= 1
            ):
                raise ValueError(f"Row {index} confidence must be numeric and within 0..1.")
        elif (
            isinstance(confidence, bool)
            or not isinstance(confidence, float | int)
            or not 0 <= confidence <= 1
        ):
            raise ValueError(f"Row {index} confidence must be numeric and within 0..1.")
        if not isinstance(evidence, list) or not evidence or (not human_checked and not reason):
            raise ValueError(f"Row {index} needs evidence records and, for draft labels, a rationale.")
        if human_checked and not checked_by:
            raise ValueError(f"Human-checked row {index} must record its reviewer.")
        if human_checked and label_source != "human":
            raise ValueError(f"Human-checked row {index} must use label_source='human'.")
        if not human_checked and (checked_by or label_source != "hosted_draft"):
            raise ValueError(
                f"Unreviewed row {index} must use label_source='hosted_draft' and no reviewer."
            )

        evidence_lines: list[str] = []
        cited_ids: list[str] = []
        for item in evidence:
            card_id = str(item.get("card_id", "")).strip()
            evidence_id = str(item.get("evidence_id", "")).strip()
            quote = str(item.get("quote", "")).strip()
            source = str(item.get("source", "")).strip()
            url = str(item.get("url", "")).strip()
            card = cards.get(card_id)
            if not card or not evidence_id.startswith(f"{card_id}#") or not quote:
                raise ValueError(f"Row {index} cites an unknown or malformed evidence item.")
            if source != card.get("source") or url != card.get("url") or not _is_public_url(url):
                raise ValueError(f"Row {index} evidence source or public URL does not match the KB card.")
            cited_ids.append(evidence_id)
            evidence_lines.append(f"[{evidence_id}] ({source}) {quote}")

        if len(set(cited_ids)) != len(cited_ids):
            raise ValueError(f"Row {index} repeats an evidence ID.")
        key = (idea_id, dimension)
        if key in unique_keys:
            raise ValueError(f"Duplicate idea/dimension label: {idea_id}/{dimension}.")
        unique_keys.add(key)
        idea_titles[idea_id] = title
        dimensions.add(dimension)
        if float(score).is_integer():
            score_levels.add(int(score))
        checked_count += int(human_checked)

        evidence_context = "\n".join(evidence_lines)
        assistant = json.dumps(
            {
                "score": float(score),
                "evidence_ids": cited_ids,
            },
            ensure_ascii=False,
        )
        assistant_payload = json.loads(assistant)
        if confidence is not None:
            assistant_payload["confidence"] = float(confidence)
        if reason:
            assistant_payload["reason"] = reason
        assistant = json.dumps(assistant_payload, ensure_ascii=False)
        normalized.append(
            {
                "idea_id": idea_id,
                "idea_title": title,
                "dimension": dimension,
                "human_checked": human_checked,
                "checked_by": checked_by or None,
                "label_source": label_source,
                "evidence_context": evidence_context,
                "source_urls": [str(item["url"]) for item in evidence],
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            f"Score the idea on {dimension} using rubric {dimension}@v3. "
                            "Use only the supplied evidence. Reply with JSON only."
                        ),
                    },
                    {
                        "role": "user",
                        "content": (
                            f"IDEA: {title}\nDESCRIPTION: {description}\n"
                            f"EVIDENCE:\n{evidence_context}"
                        ),
                    },
                    {"role": "assistant", "content": assistant},
                ],
            }
        )

    missing_dimensions = set(DIMENSIONS) - dimensions
    missing_scores = SCORE_LEVELS - score_levels
    if missing_dimensions or missing_scores:
        raise ValueError(
            f"Coverage incomplete; missing dimensions={sorted(missing_dimensions)}, "
            f"integer score levels={sorted(missing_scores)}."
        )
    if checked_count < 60:
        raise ValueError(f"Need at least 60 human-checked labels; found {checked_count}.")

    checked_ideas = sorted({row["idea_id"] for row in normalized if row["human_checked"]})
    test_ideas = {idea_id for index, idea_id in enumerate(checked_ideas) if index % 3 == 0}
    train_rows = [row for row in normalized if row["idea_id"] not in test_ideas]
    test_rows = [row for row in normalized if row["idea_id"] in test_ideas and row["human_checked"]]
    if len(train_rows) + len(test_rows) < 300:
        raise ValueError("At least 300 usable examples must remain after the idea-level holdout.")
    checked_test = sum(row["human_checked"] is True for row in test_rows)
    if checked_test < 60:
        raise ValueError(f"Test split needs 60 reviewed examples; found {checked_test}.")
    if {row["idea_id"] for row in train_rows} & {row["idea_id"] for row in test_rows}:
        raise AssertionError("Idea leakage between train and test split.")
    return train_rows, test_rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "data/finetune/reviewed_examples.jsonl")
    parser.add_argument("--snapshot", type=Path, default=ROOT / "data/snapshots/real_cards.jsonl")
    parser.add_argument(
        "--verdict-labels", type=Path, default=ROOT / "eval/verdicts/labelled_ideas.jsonl"
    )
    parser.add_argument("--out-dir", type=Path, default=ROOT / "data/finetune")
    args = parser.parse_args()

    try:
        train_rows, test_rows = build_examples(args.source, args.snapshot, args.verdict_labels)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    args.out_dir.mkdir(parents=True, exist_ok=True)
    for filename, rows in (("train.jsonl", train_rows), ("test.jsonl", test_rows)):
        output = "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n"
        (args.out_dir / filename).write_text(output, encoding="utf-8")
    checked = sum(row["human_checked"] is True for row in test_rows)
    manifest = {
        "status": "source_validated",
        "source_file": str(args.source.resolve()),
        "source_sha256": _sha256(args.source),
        "snapshot_sha256": _sha256(args.snapshot),
        "verdict_labels_sha256": _sha256(args.verdict_labels)
        if args.verdict_labels.exists()
        else None,
        "train_rows": len(train_rows),
        "test_rows": len(test_rows),
        "human_checked_test_rows": checked,
        "train_sha256": _sha256(args.out_dir / "train.jsonl"),
        "test_sha256": _sha256(args.out_dir / "test.jsonl"),
        "held_out_idea_ids": sorted({row["idea_id"] for row in test_rows}),
    }
    (args.out_dir / "dataset_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    print(f"Built train={len(train_rows)}, test={len(test_rows)}, human-checked test={checked}")


if __name__ == "__main__":
    main()
