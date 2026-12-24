"""Regression tests for pre-push security / reliability findings."""

from __future__ import annotations

import io
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from app.audit.chain import append_event
from app.config import Settings
from app.db.connection import connect, init_db, transaction
from app.db.repository import Repository
from app.domain.models import (
    ApplicantNote,
    DocumentUploadMeta,
    Fact,
    FactStatus,
    Job,
    JobStatus,
    Profile,
    Provenance,
    SchemeId,
    sha256_hex,
)
from app.extraction import ProposedFact
from app.extraction.client import LlmStatus, OllamaClient
from app.ingestion import DocumentUploadRejected, ingest_extracted, inspect_and_extract
import app.ingestion.pdf as pdf_module
from app.main import create_app
from app.services.jobs import run_job

REPO_ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "http://127.0.0.1:8000"
NOW = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)


def make_settings(tmp_path: Path, **overrides) -> Settings:
    data = dict(
        data_dir=tmp_path / "data",
        db_path=tmp_path / "data" / "polydae.sqlite3",
        rules_dir=REPO_ROOT / "rules",
        schemes_dir=REPO_ROOT / "schemes",
        templates_dir=REPO_ROOT / "web" / "templates",
        static_dir=REPO_ROOT / "web" / "static",
        allowed_hosts=["127.0.0.1:8000"],
        csrf_token="bugfix-csrf-token",
        llm_health_timeout_s=0.05,
        llm_extract_timeout_s=1.0,
    )
    data.update(overrides)
    return Settings(**data)


def headers_for(settings: Settings) -> dict[str, str]:
    return {
        "Origin": BASE_URL,
        "Sec-Fetch-Site": "same-origin",
        "X-POLYDAE-CSRF": settings.csrf_token,
    }


def seed_documents(settings: Settings) -> None:
    manifest = json.loads(
        (REPO_ROOT / "sources" / "manifest.json").read_text(encoding="utf-8")
    )
    documents_dir = Path(settings.data_dir) / "documents"
    documents_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    conn = connect(Path(settings.db_path))
    try:
        repo = Repository(conn)
        for entry in manifest["sources"]:
            raw = (REPO_ROOT / entry["demo_excerpt"]).read_bytes()
            pages = inspect_and_extract(
                raw,
                filename=Path(entry["demo_excerpt"]).name,
                content_type="text/plain",
            )
            doc_id = str(entry["source_id"])
            stored = documents_dir / f"{doc_id}.bin"
            stored.write_bytes(raw)
            meta = DocumentUploadMeta(
                title=str(entry["title"]),
                source_url=str(entry["source_url"]),
                license=str(entry["license"]),
                as_of=date.fromisoformat(str(entry["as_of"])),
            )
            with transaction(conn):
                ingest_extracted(
                    repo,
                    conn,
                    doc_id=doc_id,
                    meta=meta,
                    pages=pages,
                    stored_path=str(stored),
                    now=NOW,
                    verified_at=meta.as_of,
                    mime="text/plain",
                    manifest_id=doc_id,
                )
                append_event(
                    conn,
                    type="document.ingested",
                    actor="system",
                    entity_refs={"doc_id": doc_id},
                    payload={"doc_id": doc_id},
                    ts=NOW,
                )
    finally:
        conn.close()


@pytest.fixture()
def api(tmp_path: Path):
    settings = make_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app, base_url=BASE_URL, raise_server_exceptions=False) as client:
        seed_documents(settings)
        yield client, settings


def _make_pdf() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _create_profile(client: TestClient, settings: Settings, *, scheme: str, label: str):
    return client.post(
        "/api/v1/profiles",
        json={
            "synthetic_label": label,
            "scheme": scheme,
            "state": "UP",
            "as_of": "2026-12-23",
        },
        headers=headers_for(settings),
    )


def test_sis_archived_fact_mutations_return_409_scheme_closed(api) -> None:
    client, settings = api
    headers = headers_for(settings)
    r = _create_profile(client, settings, scheme="SISFS", label="SYN-SISFS-READONLY")
    assert r.status_code == 201, r.text
    pid = r.json()["profile_id"]

    facts_resp = client.get(f"/api/v1/profiles/{pid}/facts")
    assert facts_resp.status_code == 200
    collection_etag = facts_resp.headers["ETag"]

    r = client.post(
        f"/api/v1/profiles/{pid}/facts/manual",
        json={"field_path": "age", "value": 30},
        headers={**headers, "If-Match": collection_etag},
    )
    assert r.status_code == 409 and r.json()["code"] == "scheme_closed"

    conn = connect(Path(settings.db_path))
    try:
        repo = Repository(conn)
        fact = Fact(
            fact_id="fact_sisfs000001",
            profile_id=pid,
            field_path="age",
            value=30,
            provenance=Provenance.llm,
            method="ollama",
            model_version="test",
            status=FactStatus.proposed,
            version=1,
            supersedes_id=None,
            created_at=NOW,
            updated_at=NOW,
            reject_reason=None,
        )
        with transaction(conn):
            repo.insert_fact(fact)
    finally:
        conn.close()

    fact_resp = client.get(f"/api/v1/profiles/{pid}/facts/fact_sisfs000001")
    assert fact_resp.status_code == 200
    fact_etag = fact_resp.headers["ETag"]

    r = client.post(
        f"/api/v1/profiles/{pid}/facts/fact_sisfs000001/accept",
        headers={**headers, "If-Match": fact_etag},
    )
    assert r.status_code == 409 and r.json()["code"] == "scheme_closed"

    r = client.post(
        f"/api/v1/profiles/{pid}/facts/fact_sisfs000001/reject",
        json={"reason": "archived"},
        headers={**headers, "If-Match": fact_etag},
    )
    assert r.status_code == 409 and r.json()["code"] == "scheme_closed"


def test_non_ascii_csrf_token_returns_403_not_500(api) -> None:
    client, settings = api
    r = client.post(
        "/api/v1/profiles",
        data={
            "csrf_token": "tökén-\u2603",
            "synthetic_label": "SYN-CSRF-UNICODE",
            "scheme": "PMEGP",
            "state": "UP",
            "as_of": "2026-12-23",
        },
        headers={"Origin": BASE_URL, "Sec-Fetch-Site": "same-origin"},
    )
    assert r.status_code == 403
    assert r.json()["code"] == "csrf_failed"


def test_start_extraction_rejects_concurrent_active_job(api, monkeypatch) -> None:
    client, settings = api

    def _preflight(self):
        return LlmStatus(
            reachable=True,
            model_present=True,
            model=self.model,
            mode="cpu",
            ollama_version="0.1.0",
        )

    monkeypatch.setattr(OllamaClient, "preflight", _preflight)
    r = _create_profile(client, settings, scheme="PMEGP", label="SYN-EXTRACT-RACE")
    assert r.status_code == 201, r.text
    pid = r.json()["profile_id"]
    headers = headers_for(settings)

    first = client.post(
        f"/api/v1/profiles/{pid}/extract",
        json={"note": "Synthetic applicant note for first job"},
        headers=headers,
    )
    assert first.status_code == 202, first.text
    second = client.post(
        f"/api/v1/profiles/{pid}/extract",
        json={"note": "Replacement note while first job is active"},
        headers=headers,
    )
    assert second.status_code == 409
    assert second.json()["code"] in {"conflict", "stale_collection"}


def _setup_job_case(tmp_path: Path, **overrides):
    settings = make_settings(tmp_path, **overrides)
    init_db(Path(settings.db_path))
    conn = connect(Path(settings.db_path))
    repo = Repository(conn)
    profile_id = "prof_bugfix000001"
    now = NOW
    profile = Profile(
        profile_id=profile_id,
        synthetic_label="SYN-BUGFIX-JOB",
        scheme=SchemeId.PMEGP,
        state="UP",
        as_of=date(2026, 12, 23),
        version=1,
        created_at=now,
        updated_at=now,
        deleted_at=None,
    )
    note_text = "Synthetic note CANARY-RACE"
    note = ApplicantNote(
        profile_id=profile_id,
        text=note_text,
        note_hash=sha256_hex(note_text),
        created_at=now,
        retention_expires_at=now + timedelta(days=30),
    )
    job = Job(
        job_id="job_bugfix000001",
        kind="extract_note",
        status=JobStatus.queued,
        error_code=None,
        result_ref=None,
        profile_id=profile_id,
        created_at=now,
        updated_at=now,
        expires_at=None,
    )
    with transaction(conn):
        repo.insert_profile(profile)
        repo.upsert_note(note)
        repo.insert_job(job)
    return settings, conn, repo, profile_id


def test_run_job_final_transaction_rejects_deleted_profile(tmp_path: Path, monkeypatch) -> None:
    settings, conn, repo, profile_id = _setup_job_case(tmp_path)

    def _normalize(note, client):
        other = connect(Path(settings.db_path))
        try:
            with transaction(other):
                other.execute(
                    "UPDATE profiles SET deleted_at = ? WHERE profile_id = ?",
                    ("2026-12-23T12:01:00Z", profile_id),
                )
        finally:
            other.close()
        return [ProposedFact("age", 30)]

    monkeypatch.setattr("app.services.jobs.normalize_note", _normalize)
    run_job("job_bugfix000001", settings=settings)
    job = repo.get_job("job_bugfix000001")
    assert job is not None
    assert job.status is JobStatus.failed
    assert job.error_code == "internal_error"
    assert repo.list_facts(profile_id) == []
    assert repo.list_audit_events() == []
    conn.close()


def test_run_job_final_transaction_rejects_deleted_job(tmp_path: Path, monkeypatch) -> None:
    settings, conn, repo, profile_id = _setup_job_case(tmp_path)

    def _normalize(note, client):
        other = connect(Path(settings.db_path))
        try:
            with transaction(other):
                other.execute("DELETE FROM jobs WHERE job_id = ?", ("job_bugfix000001",))
        finally:
            other.close()
        return [ProposedFact("age", 30)]

    monkeypatch.setattr("app.services.jobs.normalize_note", _normalize)
    run_job("job_bugfix000001", settings=settings)
    assert repo.get_job("job_bugfix000001") is None
    assert repo.list_facts(profile_id) == []
    assert repo.list_audit_events() == []
    conn.close()


def test_pdf_scanner_exception_fails_closed(monkeypatch) -> None:
    def _boom(root):
        raise RuntimeError("scanner failure CANARY")

    monkeypatch.setattr(pdf_module, "_scan_pdf_objects", _boom)
    with pytest.raises(DocumentUploadRejected) as exc:
        inspect_and_extract(
            _make_pdf(), filename="x.pdf", content_type="application/pdf"
        )
    assert exc.value.status == 422 and exc.value.code == "invalid_pdf"


@pytest.mark.parametrize(
    "token",
    [
        b"/JS",
        b"/OpenAction",
        b"/AA",
        b"/SubmitForm",
        b"/ImportData",
        b"/GoToE",
        b"/URI",
    ],
)
def test_pdf_raw_fallback_detects_active_markers(token: bytes) -> None:
    raw = _make_pdf() + b"\n% " + token + b" marker\n"
    with pytest.raises(DocumentUploadRejected) as exc:
        inspect_and_extract(raw, filename="x.pdf", content_type="application/pdf")
    assert exc.value.status == 422 and exc.value.code == "invalid_pdf"
    assert exc.value.detail == "active_content"


def test_inspect_and_extract_configured_size_limit() -> None:
    with pytest.raises(DocumentUploadRejected) as exc:
        inspect_and_extract(
            b"hello",
            filename="x.txt",
            content_type="text/plain",
            max_upload_bytes=4,
        )
    assert exc.value.status == 413 and exc.value.code == "upload_too_large"


def test_document_json_omits_internal_stored_path(api) -> None:
    client, settings = api
    r = client.get("/api/v1/documents")
    assert r.status_code == 200
    payload = r.json()
    assert payload["items"]
    body_text = json.dumps(payload)
    assert "stored_path" not in body_text
    assert str(settings.data_dir) not in body_text
    doc_id = payload["items"][0]["doc_id"]

    r = client.get(f"/api/v1/documents/{doc_id}")
    assert r.status_code == 200
    one_text = json.dumps(r.json())
    assert "stored_path" not in one_text
    assert str(settings.data_dir) not in one_text


def test_csp_directives_and_no_store_cache_control(api) -> None:
    client, _settings = api
    for path in ("/review-queue", "/api/v1/health"):
        r = client.get(path)
        assert r.status_code == 200
        csp = r.headers.get("content-security-policy", "")
        assert "base-uri 'none'" in csp
        assert "form-action 'self'" in csp
        assert r.headers.get("cache-control") == "no-store"


def test_upload_content_length_cap_returns_413(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, max_upload_bytes=16)
    app = create_app(settings)
    with TestClient(app, base_url=BASE_URL, raise_server_exceptions=False) as client:
        body = b"x" * (1024 * 1024 + 4096)
        r = client.post(
            "/api/v1/documents",
            files={"file": ("big.txt", body, "text/plain")},
            data={
                "title": "Too large",
                "source_url": "https://example.invalid/policy",
                "license": "synthetic",
                "as_of": "2026-12-23",
            },
            headers=headers_for(settings),
        )
        assert r.status_code == 413
        assert r.json()["code"] == "upload_too_large"


def test_v1_upload_read_is_bounded_by_configured_max(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, max_upload_bytes=10)
    app = create_app(settings)
    with TestClient(app, base_url=BASE_URL, raise_server_exceptions=False) as client:
        r = client.post(
            "/api/v1/documents",
            files={"file": ("small.txt", b"0123456789abcdef", "text/plain")},
            data={
                "title": "Too large after read cap",
                "source_url": "https://example.invalid/policy",
                "license": "synthetic",
                "as_of": "2026-12-23",
            },
            headers=headers_for(settings),
        )
        assert r.status_code == 413
        assert r.json()["code"] == "upload_too_large"


def test_run_job_honors_configured_prompt_token_budget(
    tmp_path: Path, monkeypatch
) -> None:
    settings, conn, repo, profile_id = _setup_job_case(
        tmp_path, prompt_token_budget=1
    )
    called = {"count": 0}

    def _normalize(note, client):
        called["count"] += 1
        return [ProposedFact("age", 30)]

    monkeypatch.setattr("app.services.jobs.normalize_note", _normalize)
    run_job("job_bugfix000001", settings=settings)
    job = repo.get_job("job_bugfix000001")
    assert job is not None
    assert job.status is JobStatus.failed
    assert job.error_code == "llm_invalid_output"
    assert called["count"] == 0
    assert repo.list_facts(profile_id) == []
    conn.close()
