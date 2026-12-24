from __future__ import annotations

import base64
import json
import re
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.audit.chain import append_event, verify_chain
from app.config import Settings, get_settings
from app.db.connection import connect, transaction
from app.db.repository import Repository
from app.domain.models import DocumentUploadMeta, Fact, FactStatus, Provenance
from app.extraction.client import LlmStatus, LlmUnavailableError, OllamaClient
from app.ingestion import ingest_extracted, inspect_and_extract
from app.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "http://127.0.0.1:8000"
CSRF = "test-csrf-token"
HEADERS = {
    "Origin": BASE_URL,
    "Sec-Fetch-Site": "same-origin",
    "X-POLYDAE-CSRF": CSRF,
}
AS_OF = "2026-12-23"
BASE_TIME = datetime(2026, 12, 23, 0, 0, 0, tzinfo=timezone.utc)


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
                doc = ingest_extracted(
                    repo,
                    conn,
                    doc_id=doc_id,
                    meta=meta,
                    pages=pages,
                    stored_path=str(stored),
                    now=BASE_TIME,
                    verified_at=meta.as_of,
                    mime="text/plain",
                    manifest_id=doc_id,
                )
                append_event(
                    conn,
                    type="document.ingested",
                    actor="system",
                    entity_refs={"doc_id": doc_id},
                    payload={
                        "doc_id": doc_id,
                        "doc_version": doc.current.doc_version,
                        "sha256": doc.current.sha256,
                    },
                    ts=BASE_TIME,
                )
    finally:
        conn.close()


@pytest.fixture()
def api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    settings = make_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app, base_url=BASE_URL, raise_server_exceptions=False) as client:
        seed_documents(settings)
        yield client, settings


def patch_preflight_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    def _preflight(self):
        return LlmStatus(
            reachable=True,
            model_present=True,
            model=self.model,
            mode="cpu",
            ollama_version="0.1.0",
        )

    monkeypatch.setattr(OllamaClient, "preflight", _preflight)


def create_profile(
    client: TestClient,
    label: str,
    *,
    scheme: str = "PMEGP",
    state: str = "UP",
    as_of: str = AS_OF,
):
    return client.post(
        "/api/v1/profiles",
        json={
            "synthetic_label": label,
            "scheme": scheme,
            "state": state,
            "as_of": as_of,
        },
        headers=HEADERS,
    )


def add_fact(client: TestClient, profile_id: str, field_path: str, value):
    facts = client.get(f"/api/v1/profiles/{profile_id}/facts")
    assert facts.status_code == 200
    etag = facts.headers["ETag"]
    return client.post(
        f"/api/v1/profiles/{profile_id}/facts/manual",
        json={"field_path": field_path, "value": value},
        headers={**HEADERS, "If-Match": etag},
    )


def insert_proposed_fact(
    settings: Settings,
    profile_id: str,
    field_path: str,
    value,
) -> str:
    import secrets

    conn = connect(Path(settings.db_path))
    try:
        repo = Repository(conn)
        fact = Fact(
            fact_id="fact_" + secrets.token_hex(6),
            profile_id=profile_id,
            field_path=field_path,
            value=value,
            provenance=Provenance.llm,
            method="ollama",
            model_version="qwen2.5:1.5b",
            status=FactStatus.proposed,
            version=1,
            supersedes_id=None,
            created_at=BASE_TIME,
            updated_at=BASE_TIME,
            reject_reason=None,
        )
        with transaction(conn):
            repo.insert_fact(fact)
            append_event(
                conn,
                type="fact.created",
                actor="system",
                entity_refs={"fact_id": fact.fact_id, "profile_id": profile_id},
                payload={
                    "field_path": field_path,
                    "fact_id": fact.fact_id,
                    "provenance": "llm",
                },
                ts=BASE_TIME,
            )
        return fact.fact_id
    finally:
        conn.close()


def test_problem_details_docs_disabled_and_validation_sanitized(api) -> None:
    client, _settings = api
    canary = "CANARY-PII-<script>alert(1)</script>"
    r = client.get("/api/v1/does-not-exist")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/problem+json")
    body = r.json()
    for key in ("type", "title", "status", "detail", "instance", "code"):
        assert key in body
    assert body["status"] == 404
    assert body["code"] == "not_found"
    assert "input" not in body and "ctx" not in body and "raw" not in body

    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404

    r = client.post(
        "/api/v1/profiles",
        json={
            "synthetic_label": canary,
            "scheme": "PMEGP",
            "state": "UP",
            "as_of": AS_OF,
        },
        headers=HEADERS,
    )
    assert r.status_code == 422
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["code"] == "validation_error"
    assert canary not in r.text
    assert "input" not in r.json() and "ctx" not in r.json() and "raw" not in r.json()

    r = client.post(
        "/api/v1/profiles",
        json={
            "synthetic_label": "SYN-VALID-01",
            "scheme": "PMEGP",
            "state": "UP",
            "as_of": AS_OF,
            "extra": canary,
        },
        headers=HEADERS,
    )
    assert r.status_code == 422
    assert canary not in r.text


def test_profile_etag_delete_and_review_queue(api) -> None:
    client, _settings = api
    r = create_profile(client, "SYN-QUEUE-01")
    assert r.status_code == 201
    profile = r.json()
    pid = profile["profile_id"]
    etag = r.headers["ETag"]
    assert r.headers["Location"] == f"/api/v1/profiles/{pid}"

    r = create_profile(client, "SYN-QUEUE-01")
    assert r.status_code == 422

    r = client.get(f"/api/v1/profiles/{pid}")
    assert r.status_code == 200
    assert r.headers["ETag"] == etag
    r = client.get(
        f"/api/v1/profiles/{pid}", headers={"If-None-Match": etag}
    )
    assert r.status_code == 304 and r.content == b""

    r = client.delete(f"/api/v1/profiles/{pid}", headers=HEADERS)
    assert r.status_code == 412 and r.json()["code"] == "etag_mismatch"
    r = client.delete(
        f"/api/v1/profiles/{pid}", headers={**HEADERS, "If-Match": '"wrong"'}
    )
    assert r.status_code == 412

    for i in range(2, 5):
        assert create_profile(client, f"SYN-QUEUE-0{i}").status_code == 201

    r = client.get("/api/v1/review-queue?limit=2&status=open")
    assert r.status_code == 200
    page = r.json()
    assert len(page["items"]) == 2
    assert page["next_cursor"]
    padded = page["next_cursor"] + "=" * (-len(page["next_cursor"]) % 4)
    cursor_obj = json.loads(base64.urlsafe_b64decode(padded.encode()).decode())
    assert cursor_obj == {"offset": 2}
    r2 = client.get(
        f"/api/v1/review-queue?limit=2&status=open&cursor={page['next_cursor']}"
    )
    assert r2.status_code == 200
    ids = {item["profile_id"] for item in page["items"] + r2.json()["items"]}
    assert len(ids) == 4

    assert client.get("/api/v1/review-queue?status=bogus").status_code == 422
    assert client.get("/api/v1/review-queue?cursor=bad!").status_code == 422
    assert client.get("/api/v1/review-queue?limit=0").status_code == 422
    assert client.get("/api/v1/review-queue?limit=101").status_code == 422

    r = client.delete(
        f"/api/v1/profiles/{pid}", headers={**HEADERS, "If-Match": etag}
    )
    assert r.status_code == 204
    assert client.get(f"/api/v1/profiles/{pid}").status_code == 404


def test_facts_etag_accept_edit_reject_and_profile_deletion(api, monkeypatch) -> None:
    client, settings = api
    patch_preflight_ok(monkeypatch)
    r = create_profile(client, "SYN-FACTS-01")
    pid = r.json()["profile_id"]

    r = client.get(f"/api/v1/profiles/{pid}/facts")
    assert r.status_code == 200
    collection_etag = r.headers["ETag"]

    body = {"field_path": "age", "value": 24}
    r = client.post(
        f"/api/v1/profiles/{pid}/facts/manual", json=body, headers=HEADERS
    )
    assert r.status_code == 412
    r = client.post(
        f"/api/v1/profiles/{pid}/facts/manual",
        json=body,
        headers={**HEADERS, "If-Match": collection_etag},
    )
    assert r.status_code == 201
    fact = r.json()
    assert fact["status"] == "accepted" and fact["provenance"] == "manual"
    fact_etag_value = r.headers["ETag"]

    r = client.get(f"/api/v1/profiles/{pid}/facts")
    collection_etag = r.headers["ETag"]
    r = client.post(
        f"/api/v1/profiles/{pid}/facts/manual",
        json={"field_path": "age", "value": 25},
        headers={**HEADERS, "If-Match": collection_etag},
    )
    assert r.status_code == 409 and r.json()["code"] == "stale_collection"

    r = client.get(
        f"/api/v1/profiles/{pid}/facts/{fact['fact_id']}",
        headers={"If-None-Match": fact_etag_value},
    )
    assert r.status_code == 304

    proposed_id = insert_proposed_fact(settings, pid, "sector", "manufacturing")
    r = client.get(f"/api/v1/profiles/{pid}/facts/{proposed_id}")
    proposed_etag = r.headers["ETag"]
    assert r.json()["status"] == "proposed"

    r = client.post(
        f"/api/v1/profiles/{pid}/facts/{proposed_id}/accept",
        headers=HEADERS,
    )
    assert r.status_code == 412
    r = client.post(
        f"/api/v1/profiles/{pid}/facts/{proposed_id}/accept",
        headers={**HEADERS, "If-Match": proposed_etag},
    )
    assert r.status_code == 200
    accepted = r.json()
    assert accepted["status"] == "accepted"
    assert accepted["version"] == 2
    assert accepted["provenance"] == "llm"
    edited_etag = r.headers["ETag"]

    r = client.post(
        f"/api/v1/profiles/{pid}/facts/{proposed_id}/accept",
        json={"value": "service"},
        headers={**HEADERS, "If-Match": edited_etag},
    )
    assert r.status_code == 200
    edited = r.json()
    assert edited["fact_id"] != proposed_id
    assert edited["status"] == "accepted"
    assert edited["provenance"] == "manual"
    assert edited["method"] == "manual_edit"
    assert edited["supersedes_id"] == proposed_id
    assert edited["version"] == 3

    r = client.get(f"/api/v1/profiles/{pid}/facts/{proposed_id}")
    old_etag = r.headers["ETag"]
    assert r.json()["status"] == "superseded"
    r = client.post(
        f"/api/v1/profiles/{pid}/facts/{proposed_id}/reject",
        json={"reason": "stale"},
        headers={**HEADERS, "If-Match": old_etag},
    )
    assert r.status_code == 409 and r.json()["code"] == "stale_collection"

    canary_reason = "CANARY-REJECT-REASON"
    proposed_id2 = insert_proposed_fact(settings, pid, "project_type", "new")
    r = client.get(f"/api/v1/profiles/{pid}/facts/{proposed_id2}")
    etag2 = r.headers["ETag"]
    r = client.post(
        f"/api/v1/profiles/{pid}/facts/{proposed_id2}/reject",
        json={"reason": canary_reason},
        headers={**HEADERS, "If-Match": etag2},
    )
    assert r.status_code == 200
    rejected = r.json()
    assert rejected["status"] == "rejected"
    assert rejected["reject_reason"] == canary_reason

    conn = connect(Path(settings.db_path))
    try:
        events_json = json.dumps(
            [row["payload_json"] + row["entity_refs_json"] for row in conn.execute("SELECT * FROM audit_events")],
            sort_keys=True,
        )
        assert canary_reason not in events_json
    finally:
        conn.close()

    # Extraction preflight / note cap / job creation.
    note_canary = "CANARY-NOTE-TEXT-" + ("x" * 20)
    r = client.post(
        f"/api/v1/profiles/{pid}/extract",
        json={"note": note_canary},
        headers=HEADERS,
    )
    assert r.status_code == 202
    job_id = r.json()["job_id"]
    r = client.get(f"/api/v1/jobs/{job_id}")
    assert r.status_code == 200
    assert r.json()["status"] == "queued"
    assert note_canary not in r.text
    conn = connect(Path(settings.db_path))
    try:
        note_row = conn.execute(
            "SELECT text, note_hash FROM notes WHERE profile_id = ?", (pid,)
        ).fetchone()
        assert note_row["text"] == note_canary
        assert note_row["note_hash"] != note_canary
        job_row = conn.execute(
            "SELECT error_code, result_ref FROM jobs WHERE job_id = ?", (job_id,)
        ).fetchone()
        assert job_row["error_code"] is None and job_row["result_ref"] is None
    finally:
        conn.close()

    too_long = "x" * (settings.max_note_chars + 1)
    r = client.post(
        f"/api/v1/profiles/{pid}/extract",
        json={"note": too_long},
        headers=HEADERS,
    )
    assert r.status_code == 422 and r.json()["code"] == "validation_error"
    assert too_long not in r.text

    def _unavailable(self):
        raise LlmUnavailableError("down")

    monkeypatch.setattr(OllamaClient, "preflight", _unavailable)
    r = client.post(
        f"/api/v1/profiles/{pid}/extract",
        json={"note": "synthetic note"},
        headers=HEADERS,
    )
    assert r.status_code == 503
    assert r.json()["code"] == "llm_unavailable"

    # Decision before deletion; after deletion decisions stay readable and note/facts/jobs are gone.
    monkeypatch.setattr(
        OllamaClient,
        "preflight",
        lambda self: LlmStatus(True, True, self.model, "cpu", "0.1.0"),
    )
    r = client.post(
        f"/api/v1/profiles/{pid}/decisions",
        headers={**HEADERS, "Idempotency-Key": "facts-case-decision"},
    )
    assert r.status_code == 201
    decision_id = r.json()["decision_id"]
    r = client.get(f"/api/v1/profiles/{pid}")
    profile_etag = r.headers["ETag"]
    r = client.delete(
        f"/api/v1/profiles/{pid}", headers={**HEADERS, "If-Match": profile_etag}
    )
    assert r.status_code == 204
    assert client.get(f"/api/v1/profiles/{pid}").status_code == 404
    assert client.get(f"/api/v1/profiles/{pid}/facts").status_code == 404
    assert client.get(f"/api/v1/decisions/{decision_id}").status_code == 200
    conn = connect(Path(settings.db_path))
    try:
        for table in ("notes", "facts", "jobs", "review_queue_items"):
            count = conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE profile_id = ?", (pid,)
            ).fetchone()[0]
            assert count == 0, table
    finally:
        conn.close()


def test_decision_idempotency_overrides_audit_and_documents(api, monkeypatch) -> None:
    client, settings = api
    patch_preflight_ok(monkeypatch)
    r = create_profile(client, "SYN-DEC-01")
    pid = r.json()["profile_id"]
    facts = [
        ("age", 28),
        ("sector", "service"),
        ("project_type", "new"),
        ("project_cost_inr", 1500000),
        ("education_level", "class_12"),
        ("applicant_category", "general"),
        ("family_availed_pmegp", False),
        ("udyam_registered", True),
        ("activity_on_negative_list", False),
        ("pmegp_judgement_clear", True),
        ("defaulted_to_bank", False),
    ]
    for field_path, value in facts:
        added = add_fact(client, pid, field_path, value)
        assert added.status_code == 201, added.text

    r = client.post(f"/api/v1/profiles/{pid}/decisions", headers=HEADERS)
    assert r.status_code == 422 and r.json()["code"] == "validation_error"

    r = client.post(
        f"/api/v1/profiles/{pid}/decisions",
        headers={**HEADERS, "Idempotency-Key": "dec-key-1"},
    )
    assert r.status_code == 201
    decision = r.json()
    assert decision["outcome"] == "eligible"
    assert decision["origin"] == "evaluation"
    assert decision["disclaimer_version"] == "2026-12-23"
    assert len(decision["policy_citations"]) >= 6
    assert r.headers["Location"] == f"/api/v1/decisions/{decision['decision_id']}"
    did = decision["decision_id"]

    r = client.post(
        f"/api/v1/profiles/{pid}/decisions",
        headers={**HEADERS, "Idempotency-Key": "dec-key-1"},
    )
    assert r.status_code == 201 and r.json()["decision_id"] == did

    r = client.post(
        f"/api/v1/profiles/{pid}/decisions",
        json={"as_of": "2026-12-24"},
        headers={**HEADERS, "Idempotency-Key": "dec-key-1"},
    )
    assert r.status_code == 409 and r.json()["code"] == "idempotency_mismatch"

    r = client.post(
        f"/api/v1/profiles/{pid}/decisions",
        json={"as_of": "2020-01-01"},
        headers={**HEADERS, "Idempotency-Key": "dec-key-stale"},
    )
    assert r.status_code == 422 and r.json()["code"] == "stale_source"

    r = client.get(f"/api/v1/decisions/{did}/audit")
    assert r.status_code == 200
    audit = r.json()
    assert audit["chain"]["ok"] is True
    assert audit["overrides"] == []
    assert audit["audit_limitation"]

    reason_canary = "CANARY-OVERRIDE-REASON"
    r = client.post(
        f"/api/v1/decisions/{did}/overrides",
        json={"action": "confirm", "reason": reason_canary},
        headers={**HEADERS, "Idempotency-Key": "ovr-confirm-1"},
    )
    assert r.status_code == 201
    confirm = r.json()
    assert confirm["override"]["action"] == "confirm"
    assert confirm["linked_decision"] is None
    r = client.post(
        f"/api/v1/decisions/{did}/overrides",
        json={"action": "confirm", "reason": reason_canary},
        headers={**HEADERS, "Idempotency-Key": "ovr-confirm-1"},
    )
    assert r.status_code == 201
    assert r.json()["override"]["override_id"] == confirm["override"]["override_id"]
    r = client.post(
        f"/api/v1/decisions/{did}/overrides",
        json={"action": "request_review", "reason": "different"},
        headers={**HEADERS, "Idempotency-Key": "ovr-confirm-1"},
    )
    assert r.status_code == 409 and r.json()["code"] == "idempotency_mismatch"

    r = client.get("/api/v1/review-queue?status=resolved")
    assert any(
        item["profile_id"] == pid for item in r.json()["items"]
    )

    r = client.post(
        f"/api/v1/decisions/{did}/overrides",
        json={"action": "request_review", "reason": "needs another look"},
        headers={**HEADERS, "Idempotency-Key": "ovr-review-1"},
    )
    assert r.status_code == 201
    assert r.json()["override"]["action"] == "request_review"

    r = client.post(
        f"/api/v1/decisions/{did}/overrides",
        json={"action": "set_outcome", "reason": "bad", "outcome": None},
        headers={**HEADERS, "Idempotency-Key": "ovr-set-missing"},
    )
    assert r.status_code == 422
    r = client.post(
        f"/api/v1/decisions/{did}/overrides",
        json={"action": "confirm", "reason": "bad", "outcome": "eligible"},
        headers={**HEADERS, "Idempotency-Key": "ovr-confirm-outcome"},
    )
    assert r.status_code == 422

    r = client.post(
        f"/api/v1/decisions/{did}/overrides",
        json={
            "action": "set_outcome",
            "reason": "reviewer set outcome",
            "outcome": "ineligible",
        },
        headers={**HEADERS, "Idempotency-Key": "ovr-set-1"},
    )
    assert r.status_code == 201
    override_result = r.json()
    linked = override_result["linked_decision"]
    assert linked["parent_decision_id"] == did
    assert linked["origin"] == "override"
    assert linked["outcome"] == "ineligible"
    assert override_result["override"]["linked_decision_id"] == linked["decision_id"]
    assert override_result["override"]["action"] == "set_outcome"
    assert client.get(f"/api/v1/decisions/{did}").json()["outcome"] == "eligible"

    r = client.post(
        f"/api/v1/decisions/{did}/overrides",
        json={
            "action": "set_outcome",
            "reason": "second attempt",
            "outcome": "eligible",
        },
        headers={**HEADERS, "Idempotency-Key": "ovr-set-2"},
    )
    assert r.status_code == 409 and r.json()["code"] == "conflict"

    audit = client.get(f"/api/v1/decisions/{did}/audit").json()
    assert audit["chain"]["ok"] is True
    assert len(audit["overrides"]) == 3
    assert reason_canary not in json.dumps(audit["events"])

    # SISFS archived scheme rejects decisions and extraction.
    r = create_profile(client, "SYN-SISFS-01", scheme="SISFS")
    assert r.status_code == 201
    sis_pid = r.json()["profile_id"]
    r = client.post(
        f"/api/v1/profiles/{sis_pid}/decisions",
        headers={**HEADERS, "Idempotency-Key": "sis-key"},
    )
    assert r.status_code == 409 and r.json()["code"] == "scheme_closed"
    r = client.post(
        f"/api/v1/profiles/{sis_pid}/extract",
        json={"note": "synthetic"},
        headers=HEADERS,
    )
    assert r.status_code == 409 and r.json()["code"] == "scheme_closed"

    # Document upload via multipart, metadata validation, blocked rule-cited delete.
    docs = client.get("/api/v1/documents")
    assert docs.status_code == 200
    demo_doc = docs.json()["items"][0]
    demo_etag = client.get(
        f"/api/v1/documents/{demo_doc['doc_id']}"
    ).headers["ETag"]
    r = client.delete(
        f"/api/v1/documents/{demo_doc['doc_id']}",
        headers={**HEADERS, "If-Match": demo_etag},
    )
    assert r.status_code == 409 and r.json()["code"] == "document_in_use"

    r = client.post(
        "/api/v1/documents",
        files={"file": ("notes.txt", b"alpha\x0cbeta", "text/plain")},
        data={
            "title": "Uploaded notes",
            "source_url": "https://example.invalid/policy",
            "license": "synthetic",
            "as_of": AS_OF,
        },
        headers=HEADERS,
    )
    assert r.status_code == 202
    job_id = r.json()["job_id"]
    r = client.get(f"/api/v1/jobs/{job_id}")
    assert r.status_code == 200
    assert r.json()["status"] == "succeeded"
    new_doc_id = r.json()["result_ref"]
    r = client.get(f"/api/v1/documents/{new_doc_id}")
    assert r.status_code == 200
    upload_etag = r.headers["ETag"]
    assert r.json()["current"]["page_count"] == 2
    r = client.delete(
        f"/api/v1/documents/{new_doc_id}",
        headers={**HEADERS, "If-Match": upload_etag},
    )
    assert r.status_code == 204
    assert client.get(f"/api/v1/documents/{new_doc_id}").status_code == 404
    assert not (Path(settings.data_dir) / "documents" / f"{new_doc_id}.bin").exists()

    r = client.post(
        "/api/v1/documents",
        files={"file": ("notes.txt", b"hello", "text/plain")},
        data={
            "title": "Bad URL",
            "source_url": "ftp://example.invalid/file",
            "license": "synthetic",
            "as_of": AS_OF,
        },
        headers=HEADERS,
    )
    assert r.status_code == 422 and r.json()["code"] == "validation_error"

    r = client.delete(
        "/api/v1/documents/doc_ffffffffffff",
        headers={**HEADERS, "If-Match": '"x"'},
    )
    assert r.status_code == 404


def test_health_503_database_and_sanitized_500(api, monkeypatch) -> None:
    client, settings = api
    from app.services import health as health_module

    monkeypatch.setattr(
        health_module.OllamaClient,
        "preflight",
        lambda self: LlmStatus(True, True, self.model, "gpu", "0.1.0"),
    )
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["components"]["db"]["ok"] is True
    assert body["components"]["llm"]["ok"] is True
    assert body["components"]["llm"]["mode"] == "gpu"
    assert body["pins"]["app_version"] == "0.1.0"
    assert body["pins"]["engine_version"] == "0.1"
    assert body["pins"]["disclaimer_version"] == "2026-12-23"

    def _bad_preflight(self):
        raise LlmUnavailableError("CANARY-LLM-DOWN")

    monkeypatch.setattr(
        health_module.OllamaClient, "preflight", _bad_preflight
    )
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json()["status"] == "degraded"
    assert r.json()["components"]["llm"]["error_code"] == "llm_unavailable"
    assert "CANARY-LLM-DOWN" not in r.text

    import app.db.connection as db_connection

    def _db_down(*args, **kwargs):
        raise sqlite3.OperationalError("CANARY-DB-DOWN")

    real_connect = db_connection.connect
    monkeypatch.setattr(db_connection, "connect", _db_down)
    r = client.get("/api/v1/schemes")
    assert r.status_code == 503
    assert r.json()["code"] == "db_unavailable"
    assert "CANARY-DB-DOWN" not in r.text
    monkeypatch.setattr(db_connection, "connect", real_connect)

    from app.services.policy import PolicyService

    def _boom(self):
        raise RuntimeError("CANARY-INTERNAL-ERROR")

    monkeypatch.setattr(PolicyService, "list_schemes", _boom)
    r = client.get("/api/v1/schemes")
    assert r.status_code == 500
    assert r.json()["code"] == "internal_error"
    assert "CANARY-INTERNAL-ERROR" not in r.text
    assert "CANARY-INTERNAL-ERROR" not in r.text


def test_seed_script_and_verify_audit_smoke(tmp_path: Path, monkeypatch, capsys) -> None:
    data_dir = tmp_path / "seed-data"
    db_path = data_dir / "polydae.sqlite3"
    monkeypatch.setenv("POLYDAE_DATA_DIR", str(data_dir))
    monkeypatch.setenv("POLYDAE_DB_PATH", str(db_path))
    get_settings.cache_clear()
    try:
        from scripts import seed, verify_audit

        rc = seed.main([])
        out = capsys.readouterr()
        assert rc == 0, out.err
        summary = json.loads(out.out)
        assert len(summary["documents"]) == 2
        assert {p["label"] for p in summary["profiles"]} == {
            "SYN-CASE-01",
            "SYN-CASE-02",
            "SYN-CASE-03",
        }
        assert summary["audit_ok"] is True
        assert {q["status"] for q in summary["queue"]} == {
            "open",
            "in_review",
            "resolved",
        }

        conn = connect(db_path)
        try:
            repo = Repository(conn)
            profiles = conn.execute(
                "SELECT profile_id, synthetic_label FROM profiles ORDER BY profile_id"
            ).fetchall()
            assert len(profiles) == 3
            docs = repo.list_documents()
            assert {d.doc_id for d in docs} == {
                "pmegp-guidelines-2023-12-07",
                "stand-up-india-guidelines",
            }
            assert len(repo.list_facts(profiles[0]["profile_id"])) > 0
            assert verify_chain(conn).ok is True
        finally:
            conn.close()

        rc = verify_audit.main([str(db_path)])
        audit_out = capsys.readouterr()
        assert rc == 0
        assert json.loads(audit_out.out)["ok"] is True

        rc = seed.main([])
        out2 = capsys.readouterr()
        assert rc == 0
        summary2 = json.loads(out2.out)
        assert len(summary2["profiles"]) == 3
    finally:
        monkeypatch.delenv("POLYDAE_DATA_DIR", raising=False)
        monkeypatch.delenv("POLYDAE_DB_PATH", raising=False)
        get_settings.cache_clear()
