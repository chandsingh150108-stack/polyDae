from __future__ import annotations

import html as html_lib
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.audit.chain import append_event, verify_chain
from app.config import Settings
from app.db.connection import connect, init_db, transaction
from app.db.repository import Repository
from app.domain.errors import NotFound
from app.domain.models import (
    ApplicantNote,
    Fact,
    FactStatus,
    IdempotencyRecord,
    Job,
    JobStatus,
    Provenance,
    Profile,
    QueueStatus,
    SchemeId,
    sha256_hex,
)
from app.extraction import ExtractionError, LlmUnavailableError, ProposedFact
from app.main import create_app
from app.services import PolicyService, run_job
from scripts.seed import run_seed

REPO_ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "http://127.0.0.1:8000"
CSRF = "jobs-csrf-token"
HEADERS = {
    "Origin": BASE_URL,
    "Sec-Fetch-Site": "same-origin",
    "X-POLYDAE-CSRF": CSRF,
}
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
        csrf_token=CSRF,
        llm_health_timeout_s=0.05,
        llm_extract_timeout_s=1.0,
    )
    data.update(overrides)
    return Settings(**data)


def setup_case(tmp_path: Path, *, note_text: str = "Synthetic note CANARY-NOTE", job_status: JobStatus = JobStatus.queued, expires: datetime | None = None, profile_id: str = "prof_000000000001"):
    settings = make_settings(tmp_path)
    init_db(Path(settings.db_path))
    conn = connect(Path(settings.db_path))
    repo = Repository(conn)
    profile = Profile(
        profile_id=profile_id,
        synthetic_label="SYN-JOB-01",
        scheme=SchemeId.PMEGP,
        state="UP",
        as_of=date(2026, 12, 23),
        version=1,
        created_at=NOW,
        updated_at=NOW,
        deleted_at=None,
    )
    note = ApplicantNote(
        profile_id=profile_id,
        text=note_text,
        note_hash=sha256_hex(note_text),
        created_at=NOW,
        retention_expires_at=NOW + timedelta(days=30),
    )
    job = Job(
        job_id="job_000000000001",
        kind="extract_note",
        status=job_status,
        error_code=None,
        result_ref=None,
        profile_id=profile_id,
        created_at=NOW,
        updated_at=NOW,
        expires_at=expires,
    )
    with transaction(conn):
        repo.insert_profile(profile)
        repo.upsert_note(note)
        repo.insert_job(job)
    return settings, conn, repo


def test_run_job_creates_proposed_facts_only_for_free_fields(tmp_path: Path, monkeypatch, caplog) -> None:
    settings, conn, repo = setup_case(tmp_path)
    existing_accepted = Fact(
        fact_id="fact_000000000001",
        profile_id="prof_000000000001",
        field_path="age",
        value=25,
        provenance=Provenance.manual,
        method="seed",
        model_version=None,
        status=FactStatus.accepted,
        version=1,
        supersedes_id=None,
        created_at=NOW,
        updated_at=NOW,
        reject_reason=None,
    )
    existing_proposed = Fact(
        fact_id="fact_000000000002",
        profile_id="prof_000000000001",
        field_path="sector",
        value="service",
        provenance=Provenance.llm,
        method="seed",
        model_version=None,
        status=FactStatus.proposed,
        version=1,
        supersedes_id=None,
        created_at=NOW,
        updated_at=NOW,
        reject_reason=None,
    )
    with transaction(conn):
        repo.insert_fact(existing_accepted)
        repo.insert_fact(existing_proposed)

    proposed = [
        ProposedFact("age", 30),
        ProposedFact("sector", "manufacturing"),
        ProposedFact("project_type", "new"),
        ProposedFact("own_contribution_pct", Decimal("12.5")),
    ]
    monkeypatch.setattr("app.services.jobs.normalize_note", lambda note, client: proposed)
    run_job("job_000000000001", settings=settings)

    job = repo.get_job("job_000000000001")
    assert job is not None
    assert job.status is JobStatus.succeeded
    assert job.error_code is None
    facts = repo.list_facts("prof_000000000001")
    by_field = {f.field_path: f for f in facts}
    assert by_field["age"].fact_id == "fact_000000000001"
    assert by_field["sector"].fact_id == "fact_000000000002"
    assert by_field["project_type"].status is FactStatus.proposed
    assert by_field["project_type"].provenance is Provenance.llm
    assert by_field["project_type"].method == "ollama"
    assert by_field["project_type"].model_version == settings.ollama_model
    assert by_field["project_type"].version == 1
    assert by_field["own_contribution_pct"].value == Decimal("12.5")
    assert job.result_ref == by_field["project_type"].fact_id

    events = repo.list_audit_events()
    assert len(events) == 2
    assert all(e.type == "fact.created" for e in events)
    payload_text = json.dumps([e.payload for e in events])
    assert "CANARY-NOTE" not in payload_text
    assert "12.5" not in payload_text
    assert "manufacturing" not in payload_text
    assert verify_chain(conn).ok is True
    conn.close()


@pytest.mark.parametrize(
    "error,expected_code",
    [
        (ExtractionError("llm_invalid_output"), "llm_invalid_output"),
        (ExtractionError("llm_unavailable"), "llm_unavailable"),
        (LlmUnavailableError("down CANARY"), "llm_unavailable"),
        (RuntimeError("CANARY-INTERNAL"), "internal_error"),
    ],
)
def test_run_job_sanitized_failures(tmp_path: Path, monkeypatch, caplog, error, expected_code) -> None:
    settings, conn, repo = setup_case(tmp_path)

    def _fail(note, client):
        raise error

    monkeypatch.setattr("app.services.jobs.normalize_note", _fail)
    run_job("job_000000000001", settings=settings)
    job = repo.get_job("job_000000000001")
    assert job is not None
    assert job.status is JobStatus.failed
    assert job.error_code == expected_code
    assert job.result_ref is None
    assert repo.list_facts("prof_000000000001") == []
    assert repo.list_audit_events() == []
    log_text = "\n".join(r.getMessage() for r in caplog.records)
    assert "CANARY" not in log_text
    assert "CANARY-NOTE" not in log_text
    assert "CANARY-NOTE" not in job.model_dump_json()
    conn.close()


def test_run_job_missing_job_and_missing_note(tmp_path: Path) -> None:
    settings, conn, repo = setup_case(tmp_path)
    run_job("job_ffffffffffff", settings=settings)
    with transaction(conn):
        repo.delete_note("prof_000000000001")
    run_job("job_000000000001", settings=settings)
    job = repo.get_job("job_000000000001")
    assert job is not None
    assert job.status is JobStatus.failed
    assert job.error_code == "internal_error"
    conn.close()


def test_purge_expired_and_reads_ignore_expired_rows(tmp_path: Path) -> None:
    settings, conn, repo = setup_case(
        tmp_path, expires=NOW - timedelta(seconds=1)
    )
    with transaction(conn):
        repo.insert_idempotency(
            IdempotencyRecord(
                scope="POST /api/v1/profiles/x/decisions",
                key="old",
                request_hash="a" * 64,
                status_code=201,
                response_json="{}",
                resource_id=None,
                created_at=NOW - timedelta(hours=25),
                expires_at=NOW - timedelta(hours=1),
            )
        )
        repo.insert_idempotency(
            IdempotencyRecord(
                scope="POST /api/v1/profiles/x/decisions",
                key="fresh",
                request_hash="b" * 64,
                status_code=201,
                response_json="{}",
                resource_id=None,
                created_at=NOW,
                expires_at=NOW + timedelta(hours=24),
            )
        )
    service = PolicyService(conn, settings=settings, now=lambda: NOW)
    with pytest.raises(NotFound):
        service.get_job("job_000000000001")
    with transaction(conn):
        conn.execute(
            "UPDATE notes SET retention_expires_at = ? WHERE profile_id = ?",
            ("2026-12-01T00:00:00Z", "prof_000000000001"),
        )
    assert service.get_note("prof_000000000001") is None

    counts = service.purge_expired()
    assert counts["notes"] == 1
    assert counts["jobs"] == 1
    assert counts["idempotency_keys"] == 1
    assert repo.get_idempotency("POST /api/v1/profiles/x/decisions", "fresh") is not None
    assert repo.get_idempotency("POST /api/v1/profiles/x/decisions", "old") is None
    conn.close()


def test_web_case_forms_flow_and_archived_case(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    run_seed(settings)
    app = create_app(settings)
    with TestClient(app, base_url=BASE_URL, raise_server_exceptions=False) as client:
        r = client.get("/cases/prof_000000000001")
        assert r.status_code == 200
        html = r.text
        assert "SYN-CASE-01" in html
        assert "Make decision" in html
        assert "policy quote matched verbatim; threshold manually reviewed" in html
        csrf_match = re.search(r'name="csrf_token" value="([^"]*)"', html)
        assert csrf_match and csrf_match.group(1) == CSRF
        csrf = csrf_match.group(1)

        # Extract manual form hidden if_match for the facts collection.
        manual_form = re.search(
            r'<form method="post" action="/cases/prof_000000000001/facts/manual".*?</form>',
            html,
            flags=re.S,
        )
        assert manual_form
        if_match = html_lib.unescape(
            re.search(
                r'name="if_match" value="([^"]*)"', manual_form.group(0)
            ).group(1)
        )

        r = client.post(
            "/cases/prof_000000000001/facts/manual",
            data={
                "csrf_token": csrf,
                "if_match": if_match,
                "field_path": "loan_amount_inr",
                "value": "1500000",
            },
            headers={"Origin": BASE_URL, "Sec-Fetch-Site": "same-origin"},
            follow_redirects=False,
        )
        assert r.status_code == 303
        assert r.headers["location"] == "/cases/prof_000000000001"

        # Accept proposed education_level fact via the HTML form.
        facts_resp = client.get("/api/v1/profiles/prof_000000000001/facts")
        facts = facts_resp.json()["items"]
        proposed = [f for f in facts if f["field_path"] == "education_level"][0]
        assert proposed["status"] == "proposed"
        fact_etag = client.get(
            f"/api/v1/profiles/prof_000000000001/facts/{proposed['fact_id']}"
        ).headers["ETag"]
        r = client.post(
            f"/cases/prof_000000000001/facts/{proposed['fact_id']}/accept",
            data={"csrf_token": csrf, "if_match": fact_etag},
            headers={"Origin": BASE_URL, "Sec-Fetch-Site": "same-origin"},
            follow_redirects=False,
        )
        assert r.status_code == 303
        accepted = client.get(
            f"/api/v1/profiles/prof_000000000001/facts/{proposed['fact_id']}"
        ).json()
        assert accepted["status"] == "accepted"

        # Reject the proposed applicant_category fact with a required reason.
        cat_fact = [f for f in facts if f["field_path"] == "applicant_category"][0]
        cat_etag = client.get(
            f"/api/v1/profiles/prof_000000000001/facts/{cat_fact['fact_id']}"
        ).headers["ETag"]
        r = client.post(
            f"/cases/prof_000000000001/facts/{cat_fact['fact_id']}/reject",
            data={
                "csrf_token": csrf,
                "if_match": cat_etag,
                "reason": "not provided in synthetic note",
            },
            headers={"Origin": BASE_URL, "Sec-Fetch-Site": "same-origin"},
            follow_redirects=False,
        )
        assert r.status_code == 303

        # Make a decision with the page-rendered idempotency key.
        r = client.get("/cases/prof_000000000001")
        html = r.text
        idem_match = re.search(
            r'action="/cases/prof_000000000001/decisions".*?name="idempotency_key" value="([^"]*)"',
            html,
            flags=re.S,
        )
        assert idem_match
        idem_key = idem_match.group(1)
        r = client.post(
            "/cases/prof_000000000001/decisions",
            data={"csrf_token": csrf, "idempotency_key": idem_key},
            headers={"Origin": BASE_URL, "Sec-Fetch-Site": "same-origin"},
            follow_redirects=False,
        )
        assert r.status_code == 303
        location = r.headers["location"]
        assert location.startswith("/decisions/dec_")
        decision_id = location.rsplit("/", 1)[-1]

        r = client.get(location)
        assert r.status_code == 200
        decision_html = r.text
        assert "Audit hash chain" in decision_html
        assert "chain verified" in decision_html
        assert "Input facts snapshot" in decision_html
        confirm_key = f"decision-{decision_id}-confirm"
        r = client.post(
            f"/decisions/{decision_id}/overrides",
            data={
                "csrf_token": csrf,
                "idempotency_key": confirm_key,
                "action": "confirm",
                "reason": "web reviewer confirmed",
            },
            headers={"Origin": BASE_URL, "Sec-Fetch-Site": "same-origin"},
            follow_redirects=False,
        )
        assert r.status_code == 303
        assert r.headers["location"] == f"/decisions/{decision_id}"
        r = client.get(location)
        assert "web reviewer confirmed" in r.text
        assert "confirm" in r.text

        # Archived SISFS case is read-only on the HTML page.
        r = client.post(
            "/api/v1/profiles",
            json={
                "synthetic_label": "SYN-WEB-SISFS",
                "scheme": "SISFS",
                "state": "UP",
                "as_of": "2026-12-23",
            },
            headers={**HEADERS, "X-POLYDAE-CSRF": CSRF},
        )
        assert r.status_code == 201
        sis_id = r.json()["profile_id"]
        r = client.get(f"/cases/{sis_id}")
        assert r.status_code == 200
        assert "Archived scheme" in r.text
        assert "read-only" in r.text.lower()
        assert f'action="/cases/{sis_id}/decisions"' not in r.text
        assert f'action="/cases/{sis_id}/extract"' not in r.text
