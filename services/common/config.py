"""Configuration & rubric loader for all modules."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


def get_config_dir() -> Path:
    env_dir = os.getenv("CONFIG_DIR")
    return Path(env_dir) if env_dir else REPO_ROOT / "config"


def get_rubrics_dir() -> Path:
    env_dir = os.getenv("RUBRICS_DIR")
    return Path(env_dir) if env_dir else REPO_ROOT / "rubrics"


@lru_cache(maxsize=4)
def load_verdict_config() -> dict[str, Any]:
    path = get_config_dir() / "verdict_config.yaml"
    with path.open("r", encoding="utf-8") as f:
        return dict(yaml.safe_load(f))


@lru_cache(maxsize=4)
def load_budgets_config() -> dict[str, Any]:
    path = get_config_dir() / "budgets.yaml"
    with path.open("r", encoding="utf-8") as f:
        return dict(yaml.safe_load(f))


@lru_cache(maxsize=4)
def load_prompt_registry() -> dict[str, Any]:
    path = get_config_dir() / "prompt_versions.yaml"
    with path.open("r", encoding="utf-8") as f:
        return dict(yaml.safe_load(f))


@lru_cache(maxsize=16)
def load_rubric(dimension: str) -> dict[str, Any]:
    path = get_rubrics_dir() / f"{dimension}.yaml"
    with path.open("r", encoding="utf-8") as f:
        return dict(yaml.safe_load(f))


def load_all_rubrics() -> dict[str, dict[str, Any]]:
    dimensions = [
        "demand_pain",
        "competition",
        "differentiation",
        "feasibility",
        "risk",
        "learning",
    ]
    return {dim: load_rubric(dim) for dim in dimensions}
