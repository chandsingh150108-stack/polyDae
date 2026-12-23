"""Background extraction job runner (contract §5)."""

from __future__ import annotations

import logging
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.audit.chain import append_event
from app.config import Settings, get_settings
from app.db.connection import connect, transaction
from app.db.repository import Repository
from app.domain.models import (
    Fact,
    FactStatus,
    Job,
    JobStatus,
    Provenance,
    canonical_json,
    estimate_tokens,
    validate_fact_value,
)
from app.extraction.client import LlmUnavailableError, OllamaClient
from app.extraction.normalize import ExtractionError, normalize_note
from app.extraction.prompt import SYSTEM_PROMPT

logger = logging.getLogger("app.services.jobs")
_ALLOWED_ERROR_CODES = {"llm_unavailable", "llm_invalid_output", "internal_error"}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


def _set_job_state(
    conn: sqlite3.Connection,
    repo: Repository,
    job_id: str,
    *,
    status: JobStatus,
    error_code: str | None = None,
    result_ref: str | None = None,
    now_dt: datetime | None = None,
) -> None:
    now = now_dt or _utcnow()
    with transaction(conn):
        job = repo.get_job(job_id)
        if job is None:
            return
        updated = Job(
            job_id=job.job_id,
            kind=job.kind,
            status=status,
            error_code=error_code,
            result_ref=result_ref,
            profile_id=job.profile_id,
            created_at=job.created_at,
            updated_at=now,
            expires_at=job.expires_at,
        )
        repo.update_job(updated)


def _fail_job(
    conn: sqlite3.Connection,
    repo: Repository,
    job_id: str,
    code: str,
) -> None:
    sanitized = code if code in _ALLOWED_ERROR_CODES else "internal_error"
    try:
        _set_job_state(
            conn,
            repo,
            job_id,
            status=JobStatus.failed,
            error_code=sanitized,
            result_ref=None,
        )
    except Exception:
        pass
    logger.error("job_failed job_id=%s code=%s", job_id, sanitized)


def run_job(job_id: str, *, settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    conn = connect(Path(settings.db_path))
    try:
        repo = Repository(conn)
        job = repo.get_job(job_id)
        if job is None:
            return
        if job.kind != "extract_note":
            return
        if job.status is JobStatus.succeeded:
            return
        now_running = _utcnow()
        _set_job_state(
            conn,
            repo,
            job_id,
            status=JobStatus.running,
            error_code=None,
            result_ref=None,
            now_dt=now_running,
        )
        job = repo.get_job(job_id)
        if job is None:
            return
        profile_id = job.profile_id
        if profile_id is None:
            _fail_job(conn, repo, job_id, "internal_error")
            return
        profile = repo.get_profile(profile_id)
        if profile is None or profile.deleted_at is not None:
            _fail_job(conn, repo, job_id, "internal_error")
            return
        note = repo.get_note(profile_id)
        if note is None:
            _fail_job(conn, repo, job_id, "internal_error")
            return
        try:
            expires = datetime.fromisoformat(
                note.retention_expires_at.replace("Z", "+00:00")
            )
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
            if expires <= now_running:
                _fail_job(conn, repo, job_id, "internal_error")
                return
        except ValueError:
            _fail_job(conn, repo, job_id, "internal_error")
            return

        safe_note = str(note.text).replace(
            "</applicant_note>", "&lt;/applicant_note&gt;"
        )
        prompt_tokens = estimate_tokens(SYSTEM_PROMPT) + estimate_tokens(
            "<applicant_note>\n" + safe_note + "\n</applicant_note>"
        )
        if prompt_tokens > settings.prompt_token_budget:
            _fail_job(conn, repo, job_id, "llm_invalid_output")
            return

        client = OllamaClient(
            settings.ollama_base_url,
            settings.ollama_model,
            health_timeout_s=settings.llm_health_timeout_s,
            extract_timeout_s=settings.llm_extract_timeout_s,
        )
        try:
            proposed = normalize_note(note.text, client)
        except ExtractionError as exc:
            code = exc.code if exc.code in _ALLOWED_ERROR_CODES else "internal_error"
            _fail_job(conn, repo, job_id, code)
            return
        except LlmUnavailableError:
            _fail_job(conn, repo, job_id, "llm_unavailable")
            return
        except Exception:
            _fail_job(conn, repo, job_id, "internal_error")
            return
        finally:
            try:
                client.close()
            except Exception:
                pass

        now_success = _utcnow()
        try:
            with transaction(conn):
                current_profile = repo.get_profile(profile_id)
                if current_profile is None or current_profile.deleted_at is not None:
                    raise RuntimeError("profile_missing")
                current_job = repo.get_job(job_id)
                if (
                    current_job is None
                    or current_job.status is not JobStatus.running
                    or current_job.kind != "extract_note"
                    or current_job.profile_id != profile_id
                ):
                    raise RuntimeError("job_invalid")
                created_ids: list[str] = []
                for proposed_fact in proposed:
                    existing = repo.active_fact_for_field(
                        profile_id, proposed_fact.field_path
                    )
                    if existing is not None:
                        continue
                    value = validate_fact_value(
                        proposed_fact.field_path, proposed_fact.value
                    )
                    fact = Fact(
                        fact_id=_new_id("fact"),
                        profile_id=profile_id,
                        field_path=proposed_fact.field_path,
                        value=value,
                        provenance=Provenance.llm,
                        method="ollama",
                        model_version=settings.ollama_model,
                        status=FactStatus.proposed,
                        version=1,
                        supersedes_id=None,
                        created_at=now_success,
                        updated_at=now_success,
                        reject_reason=None,
                    )
                    repo.insert_fact(fact)
                    append_event(
                        conn,
                        type="fact.created",
                        actor="local-user",
                        entity_refs={
                            "fact_id": fact.fact_id,
                            "profile_id": profile_id,
                        },
                        payload={
                            "field_path": fact.field_path,
                            "fact_id": fact.fact_id,
                            "provenance": "llm",
                        },
                        ts=now_success,
                    )
                    created_ids.append(fact.fact_id)
                updated = Job(
                    job_id=current_job.job_id,
                    kind=current_job.kind,
                    status=JobStatus.succeeded,
                    error_code=None,
                    result_ref=created_ids[0] if created_ids else None,
                    profile_id=current_job.profile_id,
                    created_at=current_job.created_at,
                    updated_at=now_success,
                    expires_at=current_job.expires_at,
                )
                repo.update_job(updated)
        except Exception:
            _fail_job(conn, repo, job_id, "internal_error")
    except Exception:
        try:
            _fail_job(conn, Repository(conn), job_id, "internal_error")
        except Exception:
            pass
    finally:
        try:
            conn.close()
        except Exception:
            pass


__all__ = ["run_job"]
