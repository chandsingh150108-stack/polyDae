"""PII canary, logging/audit redaction, retention and file-permission tests."""

from __future__ import annotations

import json
import logging
import stat
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.config import Settings
from app.db.connection import connect
from app.domain.errors import NotFound
from app.domain.models import (
    ExtractRequest,
    ProfileCreate,
    SchemeId,
)
from app.extraction.client import LlmStatus, OllamaClient
from app.services.jobs import run_job
from app.services.policy import PolicyService


def _api_headers(settings: Settings) -> dict[str, str]:
    return {
        "Host": "127.0.0.1:8000",
        "Origin": "http://127.0.0.1:8000",
        "Sec-Fetch-Site": "same-origin",
        "X-POLYDAE-CSRF": settings.csrf_token,
    }


def _table_blob(settings: Settings, table: str) -> str:
    conn = connect(Path(settings.db_path))
    try:
        rows = conn.execute(f"SELECT * FROM {table}").fetchall()
        return "\n".join(
            json.dumps(dict(row), sort_keys=True, default=str) for row in rows
        )
    finally:
        conn.close()


def _audit_blob(settings: Settings) -> str:
    return _table_blob(settings, "audit_events")


def _checkpoint_and_scan_absent(
    settings: Settings, canaries: list[str]
) -> None:
    db_path = Path(settings.db_path)
    conn = connect(db_path)
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(db_path) + suffix)
        if not candidate.exists():
            continue
        data = candidate.read_bytes()
        for canary in canaries:
            assert canary.encode("utf-8") not in data, (
                f"canary retained in {candidate.name}: {canary}"
            )


def test_pii_canaries_absent_from_errors_logs_audit_and_erased_after_delete(
    app_client, tmp_settings, fake_ollama, caplog, monkeypatch
) -> None:
    caplog.set_level(logging.DEBUG)
    client = app_client
    settings = tmp_settings
    headers = _api_headers(settings)

    label_canary = "SYN-PIILABEL-556677"
    note_canary = "CANARY-NOTE-PII-556677"
    reason_canary = "CANARY-REASON-PII-556677"
    all_canaries = (label_canary, note_canary, reason_canary)

    r = client.post(
        "/api/v1/profiles",
        json={
            "synthetic_label": label_canary,
            "scheme": "PMEGP",
            "state": "UP",
            "as_of": "2026-12-23",
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    pid = r.json()["profile_id"]
    # Audit payloads never carry the deleted/synthetic label.
    assert label_canary not in _audit_blob(settings)

    # 422 error response with label/note canaries in the invalid request body.
    r = client.post(
        "/api/v1/profiles",
        json={
            "synthetic_label": label_canary + "!",
            "scheme": "PMEGP",
            "state": "UP",
            "as_of": "2026-12-23",
            "note": note_canary,
        },
        headers=headers,
    )
    assert r.status_code == 422
    assert r.json()["code"] == "validation_error"
    assert label_canary not in r.text and note_canary not in r.text
    assert "input" not in r.json() and "ctx" not in r.json()

    # 422 note-too-long and malformed JSON responses are sanitized.
    too_long = note_canary + ("x" * (settings.max_note_chars + 1))
    r = client.post(
        f"/api/v1/profiles/{pid}/extract",
        json={"note": too_long},
        headers=headers,
    )
    assert r.status_code == 422 and r.json()["code"] == "validation_error"
    assert note_canary not in r.text
    r = client.post(
        f"/api/v1/profiles/{pid}/extract",
        content='{"note": "' + note_canary + '"',
        headers={**headers, "Content-Type": "application/json"},
    )
    assert r.status_code == 422
    assert note_canary not in r.text

    # Valid extraction stores the note for the local workflow, but responses,
    # jobs, audit and logs must not expose it.
    r = client.post(
        f"/api/v1/profiles/{pid}/extract",
        json={"note": note_canary},
        headers=headers,
    )
    assert r.status_code == 202, r.text
    require_note_absent = note_canary not in r.text
    assert require_note_absent
    job_id = r.json()["job_id"]
    r = client.get(f"/api/v1/jobs/{job_id}", headers=headers)
    assert r.status_code == 200
    assert note_canary not in r.text
    assert note_canary not in _table_blob(settings, "jobs")
    assert note_canary not in _audit_blob(settings)

    # Failed extraction job uses a sanitized error_code and logs no note text.
    fake_ollama.queue("not-json", "still-not-json")
    run_job(job_id, settings=settings)
    r = client.get(f"/api/v1/jobs/{job_id}", headers=headers)
    assert r.status_code == 200
    job = r.json()
    assert job["status"] == "failed"
    assert job["error_code"] == "llm_invalid_output"
    assert note_canary not in r.text
    assert note_canary not in _table_blob(settings, "jobs")

    # A 500 handler never leaks exception text or raw canaries.
    def _boom(self, *args, **kwargs):
        raise RuntimeError(note_canary)

    monkeypatch.setattr(PolicyService, "list_schemes", _boom)
    r = client.get("/api/v1/schemes", headers=headers)
    assert r.status_code == 500
    assert r.json()["code"] == "internal_error"
    assert note_canary not in r.text
    assert "input" not in r.json() and "raw" not in r.json()

    # Rejection reason is stored only on the fact; audit/logs/errors stay clean.
    facts = client.get(f"/api/v1/profiles/{pid}/facts", headers=headers)
    assert facts.status_code == 200
    r = client.post(
        f"/api/v1/profiles/{pid}/facts/manual",
        json={"field_path": "age", "value": 30},
        headers={**headers, "If-Match": facts.headers["ETag"]},
    )
    assert r.status_code == 201, r.text
    fact_id = r.json()["fact_id"]
    fact_etag = client.get(
        f"/api/v1/profiles/{pid}/facts/{fact_id}", headers=headers
    ).headers["ETag"]
    r = client.post(
        f"/api/v1/profiles/{pid}/facts/{fact_id}/reject",
        json={"reason": reason_canary},
        headers={**headers, "If-Match": fact_etag},
    )
    assert r.status_code == 200
    # The Fact resource itself contains reject_reason; audit/logs must not.
    assert r.json()["reject_reason"] == reason_canary
    assert reason_canary not in _audit_blob(settings)
    assert reason_canary not in caplog.text

    # Error responses carrying the canary reason are stripped.
    r = client.post(
        f"/api/v1/profiles/{pid}/facts/{fact_id}/reject",
        json={"reason": reason_canary},
        headers=headers,
    )
    assert r.status_code == 412
    assert reason_canary not in r.text
    r = client.post(
        f"/api/v1/profiles/{pid}/facts/{fact_id}/reject",
        json={"reason": reason_canary + ("z" * 300)},
        headers={**headers, "If-Match": fact_etag},
    )
    assert r.status_code == 422
    assert reason_canary not in r.text

    # Decision with no accepted facts is needs_review and carries no canaries.
    r = client.post(
        f"/api/v1/profiles/{pid}/decisions",
        headers={**headers, "Idempotency-Key": "pii-decision-1"},
    )
    assert r.status_code == 201, r.text
    decision = r.json()
    assert decision["outcome"] == "needs_review"
    for canary in all_canaries:
        assert canary not in r.text
        assert canary not in _audit_blob(settings)

    audit = client.get(
        f"/api/v1/decisions/{decision['decision_id']}/audit", headers=headers
    )
    assert audit.status_code == 200
    audit_events_json = json.dumps(audit.json()["events"], sort_keys=True)
    for canary in all_canaries:
        assert canary not in audit_events_json

    # Delete the profile: tombstone label, erase note/facts/jobs/queue rows.
    profile = client.get(f"/api/v1/profiles/{pid}", headers=headers)
    assert profile.status_code == 200
    r = client.delete(
        f"/api/v1/profiles/{pid}",
        headers={**headers, "If-Match": profile.headers["ETag"]},
    )
    assert r.status_code == 204
    assert r.content == b""
    r = client.get(f"/api/v1/profiles/{pid}", headers=headers)
    assert r.status_code == 404
    for canary in all_canaries:
        assert canary not in r.text
    assert client.get(
        f"/api/v1/profiles/{pid}/facts", headers=headers
    ).status_code == 404

    conn = connect(Path(settings.db_path))
    try:
        row = conn.execute(
            "SELECT synthetic_label FROM profiles WHERE profile_id = ?", (pid,)
        ).fetchone()
        assert row is not None and row["synthetic_label"] == "[deleted]"
        for table in ("notes", "facts", "jobs", "review_queue_items"):
            count = conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE profile_id = ?", (pid,)
            ).fetchone()[0]
            assert count == 0, table
    finally:
        conn.close()

    audit_blob = _audit_blob(settings)
    for canary in all_canaries:
        assert canary not in audit_blob
        assert canary not in caplog.text
    _checkpoint_and_scan_absent(settings, list(all_canaries))


def test_data_db_and_document_files_are_private(app_client, tmp_settings) -> None:
    client = app_client
    settings = tmp_settings
    headers = _api_headers(settings)
    data_dir = Path(settings.data_dir)
    documents_dir = data_dir / "documents"
    db_path = Path(settings.db_path)

    assert stat.S_IMODE(data_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE(documents_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE(db_path.stat().st_mode) == 0o600

    r = client.post(
        "/api/v1/documents",
        files={"file": ("private.txt", b"synthetic policy text", "text/plain")},
        data={
            "title": "Synthetic permissions document",
            "source_url": "https://example.invalid/synthetic-policy",
            "license": "synthetic test fixture",
            "as_of": "2026-12-23",
        },
        headers=headers,
    )
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    job = client.get(f"/api/v1/jobs/{job_id}", headers=headers)
    assert job.status_code == 200
    assert job.json()["status"] == "succeeded"
    doc_id = job.json()["result_ref"]
    stored = documents_dir / f"{doc_id}.bin"
    assert stored.is_file()
    assert stat.S_IMODE(stored.stat().st_mode) == 0o600

    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(db_path) + suffix)
        if sidecar.exists():
            assert stat.S_IMODE(sidecar.stat().st_mode) == 0o600


def test_retention_purge_erases_note_canary_from_db_wal_and_shm(
    app_client, tmp_settings, monkeypatch
) -> None:
    settings = tmp_settings
    monkeypatch.setattr(
        OllamaClient,
        "preflight",
        lambda self: LlmStatus(True, True, self.model, "cpu", "0.1.0"),
    )
    now = [datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)]
    conn = connect(Path(settings.db_path))
    note_canary = "CANARY-RETENTION-NOTE-334455"
    try:
        service = PolicyService(
            conn, settings=settings, now=lambda: now[0], actor="local-user"
        )
        profile = service.create_profile(
            ProfileCreate(
                synthetic_label="SYN-RETENTION-01",
                scheme=SchemeId.PMEGP,
                state="UP",
                as_of=date(2026, 12, 23),
            )
        )
        job_ref = service.start_extraction(
            profile.profile_id, ExtractRequest(note=note_canary)
        )
        note = service.get_note(profile.profile_id)
        assert note is not None and note.text == note_canary
        assert service.get_job(job_ref.job_id).status.value == "queued"

        now[0] = now[0] + timedelta(days=settings.note_retention_days + 1)
        # Reads ignore expired data even before physical purge.
        assert service.get_note(profile.profile_id) is None
        with pytest.raises(NotFound):
            service.get_job(job_ref.job_id)

        counts = service.purge_expired()
        assert counts["notes"] >= 1
        assert counts["jobs"] >= 1
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM notes WHERE profile_id = ?",
                (profile.profile_id,),
            ).fetchone()[0]
            == 0
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM jobs WHERE job_id = ?", (job_ref.job_id,)
            ).fetchone()[0]
            == 0
        )
    finally:
        conn.close()
    _checkpoint_and_scan_absent(settings, [note_canary])
