"""M2 Repositories: Postgres + Redis with clean in-memory fallback for isolated unit tests."""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from typing import Any

from schemas.models import StudentProfile, VerdictResult, utc_now_iso


class MemoryCache:
    """In-memory TTL cache fallback when Redis is unavailable."""

    def __init__(self) -> None:
        self._store: dict[str, tuple[float, str]] = {}

    def get(self, key: str) -> str | None:
        item = self._store.get(key)
        if not item:
            return None
        expires_at, val = item
        if time.time() > expires_at:
            self._store.pop(key, None)
            return None
        return val

    def setex(self, key: str, ttl: int, value: str) -> None:
        self._store[key] = (time.time() + ttl, value)

    def delete_prefix(self, prefix: str) -> int:
        keys = [k for k in self._store if k.startswith(prefix)]
        for k in keys:
            self._store.pop(k, None)
        return len(keys)


class CacheRepository:
    """Redis-backed cache with automatic fallback and visible hit/miss tracking."""

    def __init__(self) -> None:
        self._memory = MemoryCache()
        self._redis: Any = None
        redis_url = os.getenv("REDIS_URL", "")
        if redis_url and os.getenv("DISABLE_EXTERNAL_STORES", "0") != "1":
            try:
                import redis

                client = redis.from_url(redis_url, decode_responses=True, socket_connect_timeout=1)
                client.ping()
                self._redis = client
            except Exception:
                self._redis = None

    @property
    def backend_name(self) -> str:
        return "redis" if self._redis is not None else "memory"

    @staticmethod
    def verdict_cache_key(
        idea_id: str,
        version: int,
        profile_version: int,
        rubric_version: str,
    ) -> str:
        return f"verdict:{idea_id}:v{version}:p{profile_version}:r{rubric_version}"

    @staticmethod
    def retrieval_cache_key(query: str, filters: dict[str, Any], rubric_version: str) -> str:
        digest = hashlib.sha256(
            json.dumps({"q": query, "f": filters}, sort_keys=True).encode("utf-8")
        ).hexdigest()[:16]
        return f"retrieval:{digest}:r{rubric_version}"

    def get_json(self, key: str) -> tuple[Any | None, bool]:
        raw: str | None
        if self._redis is not None:
            raw = self._redis.get(key)
        else:
            raw = self._memory.get(key)
        if raw is None:
            return None, False
        return json.loads(raw), True

    def set_json(self, key: str, value: Any, ttl_seconds: int = 3600) -> None:
        raw = json.dumps(value)
        if self._redis is not None:
            self._redis.setex(key, ttl_seconds, raw)
        else:
            self._memory.setex(key, ttl_seconds, raw)


class DataRepository:
    """Postgres repository with in-memory fallback for tests and local runs without DB."""

    def __init__(self) -> None:
        self._conn: Any = None
        self.users: dict[str, dict[str, Any]] = {}
        self.emails: dict[str, str] = {}
        self.profiles: dict[str, dict[str, Any]] = {}
        self.ideas: dict[str, dict[str, Any]] = {}
        self.versions: dict[str, list[dict[str, Any]]] = {}
        self.verdicts: dict[str, list[dict[str, Any]]] = {}
        self.approvals: dict[str, dict[str, Any]] = {}
        self.traces_index: dict[str, dict[str, Any]] = {}

        dsn = os.getenv("POSTGRES_DSN", "")
        if dsn and os.getenv("DISABLE_EXTERNAL_STORES", "0") != "1":
            try:
                import psycopg

                self._conn = psycopg.connect(dsn, connect_timeout=1)
                self._conn.autocommit = True
                self._apply_migrations()
            except Exception:
                self._conn = None

    @property
    def backend_name(self) -> str:
        return "postgres" if self._conn is not None else "memory"

    def _apply_migrations(self) -> None:
        if self._conn is None:
            return
        from pathlib import Path

        sql_path = Path(__file__).resolve().parent / "migrations" / "001_init.sql"
        sql = sql_path.read_text(encoding="utf-8")
        with self._conn.cursor() as cur:
            cur.execute(sql)

    def create_user(self, email: str, password_hash: str) -> dict[str, Any]:
        if self._conn is not None:
            with self._conn.cursor() as cur:
                cur.execute("SELECT id FROM users WHERE email = %s", (email,))
                if cur.fetchone():
                    raise ValueError("Email already registered")
                uid = f"u_{uuid.uuid4().hex[:8]}"
                cur.execute(
                    "INSERT INTO users (id, email, password_hash) VALUES (%s, %s, %s)",
                    (uid, email, password_hash),
                )
                return {"id": uid, "email": email, "created_at": utc_now_iso()}

        if email in self.emails:
            raise ValueError("Email already registered")
        uid = f"u_{uuid.uuid4().hex[:8]}"
        user = {
            "id": uid,
            "email": email,
            "password_hash": password_hash,
            "created_at": utc_now_iso(),
        }
        self.users[uid] = user
        self.emails[email] = uid
        return {"id": uid, "email": email, "created_at": user["created_at"]}

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        if self._conn is not None:
            with self._conn.cursor() as cur:
                cur.execute(
                    "SELECT id, email, password_hash, created_at FROM users WHERE email = %s",
                    (email,),
                )
                row = cur.fetchone()
                if not row:
                    return None
                return {
                    "id": row[0],
                    "email": row[1],
                    "password_hash": row[2],
                    "created_at": row[3].isoformat(),
                }
        uid = self.emails.get(email)
        return self.users.get(uid) if uid else None

    def upsert_profile(self, profile: StudentProfile) -> StudentProfile:
        existing = self.get_profile(profile.user_id)
        next_ver = (existing.profile_version + 1) if existing else 1
        updated = profile.model_copy(update={"profile_version": next_ver})
        if self._conn is not None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO profiles (
                        user_id, skills, hours_per_week, weeks_available,
                        team_size, compute, goal, interests, profile_version
                    ) VALUES (%s, %s::jsonb, %s, %s, %s, %s, %s, %s::jsonb, %s)
                    ON CONFLICT (user_id) DO UPDATE SET
                        skills = EXCLUDED.skills,
                        hours_per_week = EXCLUDED.hours_per_week,
                        weeks_available = EXCLUDED.weeks_available,
                        team_size = EXCLUDED.team_size,
                        compute = EXCLUDED.compute,
                        goal = EXCLUDED.goal,
                        interests = EXCLUDED.interests,
                        profile_version = EXCLUDED.profile_version,
                        updated_at = NOW()
                    """,
                    (
                        updated.user_id,
                        json.dumps(updated.skills),
                        updated.hours_per_week,
                        updated.weeks_available,
                        updated.team_size,
                        updated.compute.value,
                        updated.goal.value,
                        json.dumps(updated.interests),
                        updated.profile_version,
                    ),
                )
        else:
            self.profiles[updated.user_id] = updated.model_dump()
        return updated

    def get_profile(self, user_id: str) -> StudentProfile | None:
        if self._conn is not None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT user_id, skills, hours_per_week, weeks_available,
                           team_size, compute, goal, interests, profile_version
                    FROM profiles WHERE user_id = %s
                    """,
                    (user_id,),
                )
                row = cur.fetchone()
                if not row:
                    return None
                return StudentProfile(
                    user_id=row[0],
                    skills=row[1],
                    hours_per_week=row[2],
                    weeks_available=row[3],
                    team_size=row[4],
                    compute=row[5],
                    goal=row[6],
                    interests=row[7],
                    profile_version=row[8],
                )
        data = self.profiles.get(user_id)
        return StudentProfile(**data) if data else None

    def save_idea_verdict(
        self,
        user_id: str,
        title: str,
        description: str,
        source: str,
        verdict: VerdictResult,
    ) -> dict[str, Any]:
        payload = verdict.model_dump()
        if self._conn is not None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO ideas (id, user_id, title, description, source)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO UPDATE SET title = EXCLUDED.title, description = EXCLUDED.description
                    """,
                    (verdict.idea_id, user_id, title, description, source),
                )
                ver_id = f"{verdict.idea_id}_v{verdict.version}"
                cur.execute(
                    """
                    INSERT INTO idea_versions (id, idea_id, version, text)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (idea_id, version) DO UPDATE SET text = EXCLUDED.text
                    """,
                    (ver_id, verdict.idea_id, verdict.version, description),
                )
                vid = f"verd_{uuid.uuid4().hex[:8]}"
                cur.execute(
                    """
                    INSERT INTO verdicts (id, idea_id, version, run_id, verdict, stability, score, confidence, payload)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                    """,
                    (
                        vid,
                        verdict.idea_id,
                        verdict.version,
                        verdict.run_id,
                        verdict.verdict.value,
                        verdict.stability.value,
                        verdict.score,
                        verdict.confidence,
                        json.dumps(payload),
                    ),
                )
                for s in verdict.scores:
                    cur.execute(
                        """
                        INSERT INTO dimension_scores (verdict_id, dimension, score, conf, evidence)
                        VALUES (%s, %s, %s, %s, %s::jsonb)
                        """,
                        (vid, s.dimension.value, s.score, s.confidence, json.dumps(s.evidence_ids)),
                    )
            return payload

        self.ideas[verdict.idea_id] = {
            "id": verdict.idea_id,
            "user_id": user_id,
            "title": title,
            "description": description,
            "source": source,
            "created_at": self.ideas.get(verdict.idea_id, {}).get("created_at", utc_now_iso()),
        }
        self.versions.setdefault(verdict.idea_id, []).append(
            {
                "idea_id": verdict.idea_id,
                "version": verdict.version,
                "text": description,
                "created_at": utc_now_iso(),
            }
        )
        self.verdicts.setdefault(verdict.idea_id, []).append(payload)
        return payload

    def list_ideas(self, user_id: str) -> list[dict[str, Any]]:
        if self._conn is not None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT i.id, i.title, i.description, i.source, i.created_at,
                           v.payload
                    FROM ideas i
                    LEFT JOIN LATERAL (
                        SELECT payload FROM verdicts
                        WHERE idea_id = i.id
                        ORDER BY version DESC, created_at DESC LIMIT 1
                    ) v ON true
                    WHERE i.user_id = %s
                    ORDER BY i.created_at DESC
                    """,
                    (user_id,),
                )
                out = []
                for row in cur.fetchall():
                    out.append(
                        {
                            "id": row[0],
                            "title": row[1],
                            "description": row[2],
                            "source": row[3],
                            "created_at": row[4].isoformat(),
                            "latest_verdict": row[5],
                        }
                    )
                return out

        result = []
        for idea_id, meta in self.ideas.items():
            if meta["user_id"] != user_id:
                continue
            vlist = self.verdicts.get(idea_id, [])
            result.append({**meta, "latest_verdict": vlist[-1] if vlist else None})
        return result

    def get_idea_versions(self, idea_id: str) -> list[dict[str, Any]]:
        if self._conn is not None:
            with self._conn.cursor() as cur:
                cur.execute(
                    "SELECT payload FROM verdicts WHERE idea_id = %s ORDER BY version ASC, created_at ASC",
                    (idea_id,),
                )
                return [row[0] for row in cur.fetchall()]
        return list(self.verdicts.get(idea_id, []))

    def get_idea_meta(self, idea_id: str) -> dict[str, Any] | None:
        if self._conn is not None:
            with self._conn.cursor() as cur:
                cur.execute(
                    "SELECT id, user_id, title, description, source, created_at FROM ideas WHERE id = %s",
                    (idea_id,),
                )
                row = cur.fetchone()
                if not row:
                    return None
                return {
                    "id": row[0],
                    "user_id": row[1],
                    "title": row[2],
                    "description": row[3],
                    "source": row[4],
                    "created_at": row[5].isoformat(),
                }
        return self.ideas.get(idea_id)

    def save_approval(self, run_id: str, action: str, decision: str) -> None:
        if self._conn is not None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO approvals (run_id, action, decision)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (run_id) DO UPDATE SET action = EXCLUDED.action, decision = EXCLUDED.decision
                    """,
                    (run_id, action, decision),
                )
        else:
            self.approvals[run_id] = {"run_id": run_id, "action": action, "decision": decision}

    def save_trace_index(
        self, run_id: str, user_id: str, workflow: str, cost: float, latency: int, status: str
    ) -> None:
        if self._conn is not None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO traces_index (run_id, user_id, workflow, cost, latency, status)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (run_id) DO UPDATE SET
                        cost = EXCLUDED.cost, latency = EXCLUDED.latency, status = EXCLUDED.status
                    """,
                    (run_id, user_id, workflow, cost, latency, status),
                )
        else:
            self.traces_index[run_id] = {
                "run_id": run_id,
                "user_id": user_id,
                "workflow": workflow,
                "cost": cost,
                "latency": latency,
                "status": status,
            }
