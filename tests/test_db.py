from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from app.db.connection import connect, init_db, transaction
from app.db.repository import Repository
from app.domain.models import (
    ApplicantNote,
    DISCLAIMER,
    DISCLAIMER_VERSION,
    DecisionOutcome,
    DecisionPayload,
    Document,
    DocumentVersion,
    ExtractedPage,
    FACT_FIELDS,
    Fact,
    FactRef,
    FactStatus,
    IdempotencyRecord,
    Job,
    JobStatus,
    Override,
    OverrideAction,
    PolicyCitation,
    Profile,
    Provenance,
    QueueStatus,
    SchemeId,
    TextChunk,
    canonical_json,
    coerce_form_value,
    decimal_str,
    fact_value_hash,
    sha256_hex,
    validate_fact_value,
)

NOW = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)
DAY = date(2026, 12, 23)
DOC_ID = "pmegp-guidelines-2023-12-07"
DOC_VERSION = "sha256:" + "a" * 64


def make_db(tmp_path: Path):
    db_path = tmp_path / "data" / "polydae.sqlite3"
    report = init_db(db_path)
    conn = connect(db_path)
    return db_path, report, conn, Repository(conn)


def make_profile(profile_id: str = "prof_aaaaaaaaaaaa", label: str = "SYN-CASE-01") -> Profile:
    return Profile(
        profile_id=profile_id,
        synthetic_label=label,
        scheme=SchemeId.PMEGP,
        state="UP",
        as_of=DAY,
        version=1,
        created_at=NOW,
        updated_at=NOW,
    )


def make_document() -> tuple[Document, ExtractedPage, TextChunk]:
    text = "hello employment policy world"
    chunk = TextChunk(
        page=1,
        section=None,
        start_char=0,
        end_char=len(text),
        token_count=4,
        text=text,
        text_hash=sha256_hex(text),
    )
    version = DocumentVersion(
        doc_version=DOC_VERSION,
        doc_id=DOC_ID,
        sha256="a" * 64,
        mime="text/plain",
        stored_path="/tmp/doc.bin",
        page_count=1,
        char_count=len(text),
        retrieved_at=NOW,
        verified_at=DAY,
        sanitized_at=None,
        created_at=NOW,
    )
    page = ExtractedPage(page=1, text=text)
    doc = Document(
        doc_id=DOC_ID,
        title="PMEGP Guidelines",
        source_url="https://example.gov.in/pmegp",
        license="curated demo excerpt",
        as_of=DAY,
        manifest_id="pmegp-guidelines",
        created_at=NOW,
        current=version,
    )
    return doc, page, chunk


def make_decision(
    decision_id: str = "dec_aaaaaaaaaaaa",
    profile_id: str = "prof_aaaaaaaaaaaa",
    *,
    doc_id: str | None = DOC_ID,
) -> DecisionPayload:
    citations = []
    if doc_id is not None:
        citations.append(
            PolicyCitation(
                doc_id=doc_id,
                doc_version=DOC_VERSION,
                page=1,
                paragraph="hello",
                start_char=0,
                end_char=5,
                quote_hash="sha256:" + sha256_hex("hello"),
                rule_id="R01",
                rule_version="2026.12.1",
                verified_at=DAY,
            )
        )
    return DecisionPayload(
        decision_id=decision_id,
        profile_id=profile_id,
        scheme=SchemeId.PMEGP,
        as_of=DAY,
        engine_version="0.1",
        rule_versions={"R01": "2026.12.1"},
        outcome=DecisionOutcome.needs_review,
        rule_results=[],
        input_facts=[
            FactRef(
                field_path="age",
                fact_id="fact_aaaaaaaaaaaa",
                version=1,
                value_hash=fact_value_hash(19),
            )
        ],
        input_facts_hash=sha256_hex("[]"),
        missing_paths=["age"],
        policy_citations=citations,
        disclaimer=DISCLAIMER,
        disclaimer_version=DISCLAIMER_VERSION,
        parent_decision_id=None,
        origin="evaluation",
        created_at=NOW,
    )


def test_init_db_pragmas_permissions_and_idempotent_migrations(tmp_path: Path) -> None:
    db_path, report, conn, _repo = make_db(tmp_path)
    try:
        assert report.recovered is False
        assert report.quarantine_dir is None
        assert report.db_path == str(db_path)
        assert (db_path.stat().st_mode & 0o777) == 0o600
        assert (db_path.parent.stat().st_mode & 0o777) == 0o700
        assert conn.isolation_level is None
        assert conn.row_factory is sqlite3.Row
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA secure_delete").fetchone()[0] == 1

        tables = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'chunks_fts_%'"
            ).fetchall()
        }
        assert {
            "schema_migrations",
            "documents",
            "document_versions",
            "doc_pages",
            "chunks",
            "chunks_fts",
            "profiles",
            "notes",
            "facts",
            "decisions",
            "overrides",
            "review_queue_items",
            "jobs",
            "idempotency_keys",
            "audit_events",
        } <= tables

        triggers = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'"
            ).fetchall()
        }
        assert {
            "decisions_no_update",
            "decisions_no_delete",
            "audit_events_no_update",
            "audit_events_no_delete",
            "overrides_no_update",
            "overrides_no_delete",
        } <= triggers

        indexes = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        assert {
            "idx_facts_profile_status",
            "idx_chunks_doc_version",
            "idx_decisions_profile_created",
            "idx_review_queue_status_created",
        } <= indexes

        fts_sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE name='chunks_fts'"
        ).fetchone()[0]
        assert "fts5" in fts_sql.lower()
        assert "unicode61" in fts_sql
    finally:
        conn.close()

    # second init is idempotent and does not re-apply migration 1
    second = init_db(db_path)
    assert second.recovered is False
    assert second.quarantine_dir is None
    conn2 = connect(db_path)
    try:
        rows = conn2.execute("SELECT version FROM schema_migrations").fetchall()
        assert [r[0] for r in rows] == [1]
        assert conn2.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        conn2.close()


def test_corrupt_db_is_quarantined_and_recreated(tmp_path: Path) -> None:
    db_path = tmp_path / "data" / "polydae.sqlite3"
    db_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    db_path.write_bytes(b"not a sqlite database at all")
    Path(str(db_path) + "-wal").write_bytes(b"bad wal")
    Path(str(db_path) + "-shm").write_bytes(b"bad shm")

    report = init_db(db_path)
    assert report.recovered is True
    assert report.quarantine_dir is not None
    qdir = Path(report.quarantine_dir)
    assert qdir.is_dir()
    assert (qdir.stat().st_mode & 0o777) == 0o700
    assert (qdir / db_path.name).read_bytes() == b"not a sqlite database at all"
    assert (qdir / (db_path.name + "-wal")).read_bytes() == b"bad wal"
    assert (qdir / (db_path.name + "-shm")).read_bytes() == b"bad shm"

    conn = connect(db_path)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 1
        assert conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='trigger'"
        ).fetchone()[0] == 6
    finally:
        conn.close()


def test_immutability_triggers_abort_update_and_delete(tmp_path: Path) -> None:
    _db_path, _report, conn, repo = make_db(tmp_path)
    try:
        profile = make_profile()
        decision = make_decision()
        payload_json = canonical_json(decision.model_dump(mode="json"))
        payload_hash = sha256_hex(payload_json)
        override = Override(
            override_id="ovr_aaaaaaaaaaaa",
            decision_id=decision.decision_id,
            actor="local-user",
            reason="looks good",
            action=OverrideAction.confirm,
            linked_decision_id=None,
            created_at=NOW,
        )
        with transaction(conn):
            repo.insert_profile(profile)
            repo.insert_decision(
                decision, payload_json=payload_json, payload_hash=payload_hash,
                idempotency_key="idem-1",
            )
            repo.insert_override(override)
            conn.execute(
                "INSERT INTO audit_events "
                "(seq, ts, type, actor, entity_refs_json, payload_json, prev_hash, event_hash, decision_payload_hash) "
                "VALUES (1, '2026-12-23T12:00:00Z', 'profile.created', 'local-user', '{}', '{}', ?, ?, NULL)",
                ("0" * 64, "b" * 64),
            )

        mutations = [
            ("decisions", "UPDATE decisions SET outcome = 'eligible' WHERE decision_id = ?", decision.decision_id),
            ("decisions", "DELETE FROM decisions WHERE decision_id = ?", decision.decision_id),
            ("overrides", "UPDATE overrides SET reason = 'x' WHERE override_id = ?", override.override_id),
            ("overrides", "DELETE FROM overrides WHERE override_id = ?", override.override_id),
            ("audit_events", "UPDATE audit_events SET actor = 'x' WHERE seq = ?", 1),
            ("audit_events", "DELETE FROM audit_events WHERE seq = ?", 1),
        ]
        for table, sql, arg in mutations:
            with pytest.raises(sqlite3.IntegrityError) as excinfo:
                conn.execute(sql, (arg,))
            assert f"immutable:{table}" in str(excinfo.value)
    finally:
        conn.close()


def test_override_set_outcome_check_constraint(tmp_path: Path) -> None:
    _db_path, _report, conn, repo = make_db(tmp_path)
    try:
        profile = make_profile()
        decision = make_decision()
        payload_json = canonical_json(decision.model_dump(mode="json"))
        payload_hash = sha256_hex(payload_json)
        bad_override = Override(
            override_id="ovr_bbbbbbbbbbbb",
            decision_id=decision.decision_id,
            actor="local-user",
            reason="set outcome without link",
            action=OverrideAction.set_outcome,
            linked_decision_id=None,
            created_at=NOW,
        )
        with transaction(conn):
            repo.insert_profile(profile)
            repo.insert_decision(
                decision, payload_json=payload_json, payload_hash=payload_hash,
                idempotency_key=None,
            )
        with pytest.raises(sqlite3.IntegrityError):
            repo.insert_override(bad_override)
    finally:
        conn.close()


def test_repository_documents_fts_citations_and_delete(tmp_path: Path) -> None:
    _db_path, _report, conn, repo = make_db(tmp_path)
    try:
        doc, page, chunk = make_document()
        profile = make_profile()
        decision = make_decision()
        payload_json = canonical_json(decision.model_dump(mode="json"))
        payload_hash = sha256_hex(payload_json)
        with transaction(conn):
            repo.insert_document(doc)
            repo.insert_version(doc.doc_id, doc.current, [page], [chunk])
            repo.insert_profile(profile)
            repo.insert_decision(
                decision, payload_json=payload_json, payload_hash=payload_hash,
                idempotency_key=None,
            )

        got = repo.get_document(doc.doc_id)
        assert got is not None
        assert got.doc_id == doc.doc_id
        assert got.current.doc_version == DOC_VERSION
        assert got.current.verified_at == DAY
        docs = repo.list_documents()
        assert [d.doc_id for d in docs] == [doc.doc_id]
        assert repo.get_pages(doc.doc_id, DOC_VERSION) == [page.text]
        assert repo.verified_at_map() == {(doc.doc_id, DOC_VERSION): DAY}

        fts_rows = conn.execute(
            "SELECT chunk_id, doc_id, doc_version FROM chunks_fts "
            "WHERE chunks_fts MATCH 'employment'"
        ).fetchall()
        assert len(fts_rows) == 1
        assert fts_rows[0]["doc_id"] == doc.doc_id
        assert fts_rows[0]["chunk_id"].startswith("chk_")

        assert repo.decisions_citing_doc(doc.doc_id) == [decision.decision_id]
        assert repo.decisions_citing_doc("other-doc") == []

        repo.delete_document(doc.doc_id)
        assert repo.get_document(doc.doc_id) is None
        assert repo.get_pages(doc.doc_id, DOC_VERSION) == []
        assert conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM chunks_fts").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM document_versions").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM doc_pages").fetchone()[0] == 0
    finally:
        conn.close()


def test_repository_profiles_notes_and_facts(tmp_path: Path) -> None:
    _db_path, _report, conn, repo = make_db(tmp_path)
    try:
        profile = make_profile()
        with transaction(conn):
            repo.insert_profile(profile)
        assert repo.get_profile(profile.profile_id) == profile
        assert repo.get_profile("prof_missing") is None

        updated = profile.model_copy(update={"state": "MH", "version": 2, "updated_at": NOW})
        repo.update_profile(updated)
        assert repo.get_profile(profile.profile_id).state == "MH"

        note = ApplicantNote(
            profile_id=profile.profile_id,
            text="applicant note text",
            note_hash=sha256_hex("applicant note text"),
            created_at=NOW,
            retention_expires_at=NOW + timedelta(days=30),
        )
        repo.upsert_note(note)
        assert repo.get_note(profile.profile_id) == note
        note2 = note.model_copy(update={"text": "edited note", "note_hash": sha256_hex("edited note")})
        repo.upsert_note(note2)
        assert repo.get_note(profile.profile_id).text == "edited note"

        old = Fact(
            fact_id="fact_000000000001",
            profile_id=profile.profile_id,
            field_path="own_contribution_pct",
            value=Decimal("10.5"),
            provenance=Provenance.llm,
            method="ollama",
            model_version="qwen",
            status=FactStatus.superseded,
            version=1,
            supersedes_id=None,
            created_at=NOW,
            updated_at=NOW,
        )
        accepted = Fact(
            fact_id="fact_000000000002",
            profile_id=profile.profile_id,
            field_path="own_contribution_pct",
            value=Decimal("10.5"),
            provenance=Provenance.manual,
            method="manual_edit",
            model_version=None,
            status=FactStatus.accepted,
            version=2,
            supersedes_id=old.fact_id,
            created_at=NOW,
            updated_at=NOW,
        )
        proposed = Fact(
            fact_id="fact_000000000003",
            profile_id=profile.profile_id,
            field_path="udyam_registered",
            value=True,
            provenance=Provenance.llm,
            status=FactStatus.proposed,
            version=1,
            created_at=NOW,
            updated_at=NOW,
        )
        with transaction(conn):
            repo.insert_fact(old)
            repo.insert_fact(accepted)
            repo.insert_fact(proposed)

        assert repo.get_fact(profile.profile_id, accepted.fact_id).value == Decimal("10.5")
        assert repo.list_facts(profile.profile_id) == sorted(
            [accepted, proposed], key=lambda f: (f.field_path, f.fact_id)
        )
        all_facts = repo.list_facts(profile.profile_id, include_superseded=True)
        assert len(all_facts) == 3
        assert repo.active_fact_for_field(profile.profile_id, "own_contribution_pct") == accepted
        assert repo.active_fact_for_field(profile.profile_id, "age") is None

        rejected = accepted.model_copy(
            update={
                "status": FactStatus.rejected,
                "version": 3,
                "reject_reason": "does not match document",
                "updated_at": NOW,
            }
        )
        repo.update_fact(rejected)
        assert repo.get_fact(profile.profile_id, rejected.fact_id).reject_reason == "does not match document"
        assert repo.active_fact_for_field(profile.profile_id, "own_contribution_pct") is None

        repo.delete_note(profile.profile_id)
        assert repo.get_note(profile.profile_id) is None
        with transaction(conn):
            repo.tombstone_profile(profile.profile_id, NOW)
        tomb = repo.get_profile(profile.profile_id)
        assert tomb.synthetic_label == "[deleted]"
        assert tomb.deleted_at == "2026-12-23T12:00:00Z"
        assert tomb.version == 3

        repo.delete_facts(profile.profile_id)
        assert repo.list_facts(profile.profile_id, include_superseded=True) == []
    finally:
        conn.close()


def test_repository_queue_jobs_idempotency_and_cleanup(tmp_path: Path) -> None:
    _db_path, _report, conn, repo = make_db(tmp_path)
    try:
        p1 = make_profile("prof_000000000001", "SYN-CASE-01")
        p2 = make_profile("prof_000000000002", "SYN-CASE-02")
        decision = make_decision("dec_000000000001", p1.profile_id)
        payload_json = canonical_json(decision.model_dump(mode="json"))
        payload_hash = sha256_hex(payload_json)
        with transaction(conn):
            repo.insert_profile(p1)
            repo.insert_profile(p2)
            repo.insert_decision(
                decision, payload_json=payload_json, payload_hash=payload_hash,
                idempotency_key="k",
            )
            repo.upsert_queue_item(p1.profile_id, QueueStatus.open, None, NOW)
            repo.upsert_queue_item(p2.profile_id, QueueStatus.open, None, NOW)
            repo.upsert_queue_item(
                p1.profile_id, QueueStatus.in_review, decision.decision_id, NOW + timedelta(minutes=1)
            )

        items, total = repo.list_queue_items("all", 0, 10)
        assert total == 2
        # equal created_at -> profile_id DESC tie-break; upsert preserves created_at
        assert [i.profile_id for i in items] == [p2.profile_id, p1.profile_id]
        p1_item = next(i for i in items if i.profile_id == p1.profile_id)
        assert p1_item.status == QueueStatus.in_review
        assert p1_item.decision_id == decision.decision_id
        assert p1_item.outcome == DecisionOutcome.needs_review
        in_review, n_in = repo.list_queue_items("in_review", 0, 10)
        assert n_in == 1 and in_review[0].profile_id == p1.profile_id
        page, page_total = repo.list_queue_items("all", 1, 1)
        assert page_total == 2 and len(page) == 1 and page[0].profile_id == p1.profile_id

        job = Job(
            job_id="job_000000000001",
            kind="extract_note",
            status=JobStatus.queued,
            error_code=None,
            result_ref=None,
            profile_id=p1.profile_id,
            created_at=NOW,
            updated_at=NOW,
            expires_at=NOW + timedelta(days=30),
        )
        idem = IdempotencyRecord(
            scope="POST /api/v1/profiles/x/decisions",
            key="key-1",
            request_hash="h" * 64,
            status_code=201,
            response_json='{"ok":true}',
            resource_id=decision.decision_id,
            created_at=NOW,
            expires_at=NOW + timedelta(hours=24),
        )
        expired_job = job.model_copy(
            update={"job_id": "job_000000000002", "expires_at": NOW - timedelta(seconds=1)}
        )
        expired_idem = idem.model_copy(
            update={"key": "key-old", "expires_at": NOW - timedelta(seconds=1)}
        )
        expired_note = ApplicantNote(
            profile_id=p2.profile_id,
            text="old",
            note_hash=sha256_hex("old"),
            created_at=NOW - timedelta(days=31),
            retention_expires_at=NOW - timedelta(seconds=1),
        )
        with transaction(conn):
            repo.insert_job(job)
            repo.insert_job(expired_job)
            repo.insert_idempotency(idem)
            repo.insert_idempotency(expired_idem)
            repo.upsert_note(expired_note)

        assert repo.get_job(job.job_id) == job
        done = job.model_copy(
            update={
                "status": JobStatus.succeeded,
                "result_ref": "fact_aaaaaaaaaaaa",
                "updated_at": NOW + timedelta(seconds=5),
            }
        )
        repo.update_job(done)
        assert repo.get_job(job.job_id).status == JobStatus.succeeded
        assert repo.get_job("job_missing") is None
        assert repo.get_idempotency(idem.scope, "key-1") == idem
        assert repo.get_idempotency(idem.scope, "missing") is None

        counts = repo.delete_expired(NOW)
        assert counts == {"notes": 1, "jobs": 1, "idempotency_keys": 1}
        assert repo.get_job(expired_job.job_id) is None
        assert repo.get_job(job.job_id) is not None
        assert repo.get_idempotency(idem.scope, "key-old") is None
        assert repo.get_idempotency(idem.scope, "key-1") is not None
        assert repo.get_note(p2.profile_id) is None

        repo.delete_jobs_for_profile(p1.profile_id)
        assert repo.get_job(job.job_id) is None
        repo.delete_queue_item(p1.profile_id)
        assert repo.list_queue_items("all", 0, 10)[1] == 1
    finally:
        conn.close()


def test_repository_decisions_and_overrides(tmp_path: Path) -> None:
    _db_path, _report, conn, repo = make_db(tmp_path)
    try:
        profile = make_profile()
        decision = make_decision()
        payload_json = canonical_json(decision.model_dump(mode="json"))
        payload_hash = sha256_hex(payload_json)
        with transaction(conn):
            repo.insert_profile(profile)
            repo.insert_decision(
                decision, payload_json=payload_json, payload_hash=payload_hash,
                idempotency_key="idem-dec",
            )

        row = conn.execute(
            "SELECT decision_payload_json, decision_payload_hash, idempotency_key "
            "FROM decisions WHERE decision_id = ?",
            (decision.decision_id,),
        ).fetchone()
        assert row["decision_payload_json"] == payload_json
        assert row["decision_payload_hash"] == payload_hash
        assert row["decision_payload_json"] == canonical_json(decision.model_dump(mode="json"))
        assert repo.get_decision(decision.decision_id) == decision
        record = repo.get_decision_record(decision.decision_id)
        assert record is not None and record[0] == decision and record[1] == payload_hash
        assert repo.get_decision("dec_missing") is None
        assert repo.get_decision_record("dec_missing") is None

        confirm = Override(
            override_id="ovr_000000000001",
            decision_id=decision.decision_id,
            actor="local-user",
            reason="verified by reviewer",
            action=OverrideAction.confirm,
            linked_decision_id=None,
            created_at=NOW,
        )
        linked_id = "dec_000000000002"
        linked = make_decision(linked_id)
        linked_json = canonical_json(linked.model_dump(mode="json"))
        set_outcome = Override(
            override_id="ovr_000000000002",
            decision_id=decision.decision_id,
            actor="local-user",
            reason="manual outcome",
            action=OverrideAction.set_outcome,
            linked_decision_id=linked_id,
            created_at=NOW + timedelta(seconds=1),
        )
        assert repo.has_set_outcome(decision.decision_id) is False
        with transaction(conn):
            repo.insert_override(confirm)
            repo.insert_decision(
                linked, payload_json=linked_json, payload_hash=sha256_hex(linked_json),
                idempotency_key=None,
            )
            repo.insert_override(set_outcome)
        overrides = repo.list_overrides(decision.decision_id)
        assert [o.override_id for o in overrides] == [confirm.override_id, set_outcome.override_id]
        assert overrides[0].reason == "verified by reviewer"
        assert repo.has_set_outcome(decision.decision_id) is True
        assert repo.has_set_outcome("dec_missing") is False
    finally:
        conn.close()


def test_fact_fields_and_value_validation_contract() -> None:
    assert len(FACT_FIELDS) == 16
    assert Fact is not None
    assert validate_fact_value("age", 19) == 19
    assert validate_fact_value("age", "19") == 19
    assert validate_fact_value("age", Decimal("19")) == 19
    assert validate_fact_value("own_contribution_pct", "10.25") == Decimal("10.25")
    assert validate_fact_value("family_availed_pmegp", True) is True
    assert validate_fact_value("sector", "manufacturing") == "manufacturing"
    assert coerce_form_value("family_availed_pmegp", "false") is False
    assert coerce_form_value("age", "42") == 42
    assert coerce_form_value("applicant_category", "woman") == "woman"
    assert decimal_str(Decimal("10.500")) == "10.5"

    cases = [
        ("unknown_field", 1, "invalid_field"),
        ("age", True, "invalid_type"),
        ("age", 1.5, "invalid_type"),
        ("own_contribution_pct", 1.5, "invalid_type"),
        ("own_contribution_pct", "1.234", "invalid_decimal"),
        ("own_contribution_pct", "NaN", "invalid_decimal"),
        ("sector", "unknown", "invalid_enum"),
        ("age", -1, "out_of_range"),
        ("age", 121, "out_of_range"),
        ("project_cost_inr", 1_000_000_000_001, "out_of_range"),
    ]
    for field_path, value, code in cases:
        with pytest.raises(ValueError) as excinfo:
            validate_fact_value(field_path, value)
        assert str(excinfo.value) == code
