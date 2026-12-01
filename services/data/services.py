"""M2 Services layer: auth password hashing, profile management, idea history, versioned cache."""

from __future__ import annotations

import hashlib
import hmac
import os
from typing import Any

from schemas.models import StudentProfile, VerdictResult
from services.data.repositories import CacheRepository, DataRepository


def _hash_password(password: str, salt: str | None = None) -> str:
    salt_val = salt or os.urandom(16).hex()
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_val.encode("utf-8"), 100000).hex()
    return f"{salt_val}${digest}"


def _verify_password(password: str, stored_hash: str) -> bool:
    if "$" not in stored_hash:
        return False
    salt_val, expected = stored_hash.split("$", 1)
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_val.encode("utf-8"), 100000).hex()
    return hmac.compare_digest(actual, expected)


class DataService:
    """Business logic coordinating Postgres repository and versioned Redis cache."""

    def __init__(self, repo: DataRepository, cache: CacheRepository) -> None:
        self.repo = repo
        self.cache = cache
        self.verdict_ttl = int(os.getenv("VERDICT_CACHE_TTL_SECONDS", "3600"))
        self.retrieval_ttl = int(os.getenv("RETRIEVAL_CACHE_TTL_SECONDS", "1800"))

    def register_user(self, email: str, password: str) -> dict[str, Any]:
        pw_hash = _hash_password(password)
        user = self.repo.create_user(email.strip().lower(), pw_hash)
        default_profile = StudentProfile(
            user_id=user["id"],
            skills=["python", "react"],
            hours_per_week=15,
            weeks_available=12,
            team_size=2,
        )
        self.repo.upsert_profile(default_profile)
        return user

    def authenticate_user(self, email: str, password: str) -> dict[str, Any] | None:
        user = self.repo.get_user_by_email(email.strip().lower())
        if not user or not _verify_password(password, user["password_hash"]):
            return None
        return {"id": user["id"], "email": user["email"], "created_at": user["created_at"]}

    def get_profile(self, user_id: str) -> StudentProfile | None:
        return self.repo.get_profile(user_id)

    def update_profile(self, profile: StudentProfile) -> StudentProfile:
        return self.repo.upsert_profile(profile)

    def save_verdict(
        self,
        user_id: str,
        title: str,
        description: str,
        source: str,
        verdict: VerdictResult,
        profile_version: int,
        rubric_version: str,
    ) -> dict[str, Any]:
        saved = self.repo.save_idea_verdict(user_id, title, description, source, verdict)
        key = self.cache.verdict_cache_key(
            verdict.idea_id, verdict.version, profile_version, rubric_version
        )
        self.cache.set_json(key, saved, ttl_seconds=self.verdict_ttl)
        return saved

    def get_cached_verdict(
        self,
        idea_id: str,
        version: int,
        profile_version: int,
        rubric_version: str,
    ) -> tuple[dict[str, Any] | None, bool]:
        key = self.cache.verdict_cache_key(idea_id, version, profile_version, rubric_version)
        return self.cache.get_json(key)

    def get_cached_retrieval(
        self, query: str, filters: dict[str, Any], rubric_version: str
    ) -> tuple[Any | None, bool]:
        key = self.cache.retrieval_cache_key(query, filters, rubric_version)
        return self.cache.get_json(key)

    def set_cached_retrieval(
        self, query: str, filters: dict[str, Any], rubric_version: str, value: Any
    ) -> None:
        key = self.cache.retrieval_cache_key(query, filters, rubric_version)
        self.cache.set_json(key, value, ttl_seconds=self.retrieval_ttl)

    def list_ideas(self, user_id: str) -> list[dict[str, Any]]:
        return self.repo.list_ideas(user_id)

    def get_idea_versions(self, idea_id: str) -> dict[str, Any] | None:
        meta = self.repo.get_idea_meta(idea_id)
        if not meta:
            return None
        versions = self.repo.get_idea_versions(idea_id)
        return {"idea": meta, "versions": versions}

    def compare_ideas(self, idea_id_1: str, idea_id_2: str) -> dict[str, Any] | None:
        v1 = self.repo.get_idea_versions(idea_id_1)
        v2 = self.repo.get_idea_versions(idea_id_2)
        m1 = self.repo.get_idea_meta(idea_id_1)
        m2 = self.repo.get_idea_meta(idea_id_2)
        if not v1 or not v2 or not m1 or not m2:
            return None
        return {
            "left": {"idea": m1, "verdict": v1[-1]},
            "right": {"idea": m2, "verdict": v2[-1]},
        }
