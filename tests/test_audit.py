from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

from app.audit.chain import append_event, decision_payload_hash, verify_chain
from app.db.connection import connect, init_db, transaction
from app.db.repository import Repository
from app.domain.models import (
    DISCLAIMER,
    DISCLAIMER_VERSION,
    GENESIS_PREV_HASH,
    DecisionOutcome,
    DecisionPayload,
    Profile,
    SchemeId,
    canonical_json,
    sha256_hex,
)

NOW = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)
DAY = date(2026, 12, 23)


def setup(tmp_path: Path):
    db_path = tmp_path / "data" / "polydae.sqlite3"
    init_db(db_path)
    conn = connect(db_path)
    return conn, Repository(conn)


def make_decision(decision_id: str = "dec_aaaaaaaaaaaa") -> DecisionPayload:
    return DecisionPayload(
        decision_id=decision_id,
        profile_id="prof_aaaaaaaaaaaa",
        scheme=SchemeId.PMEGP,
        as_of=DAY,
        engine_version="0.1",
        rule_versions={"R01": "2026.12.1"},
        outcome=DecisionOutcome.needs_review,
        rule_results=[],
        input_facts=[],
        input_facts_hash=sha256_hex("[]"),
        missing_paths=["age"],
        policy_citations=[],
        disclaimer=DISCLAIMER,
        disclaimer_version=DISCLAIMER_VERSION,
        parent_decision_id=None,
        origin="evaluation",
        created_at=NOW,
    )


def insert_decision(conn: sqlite3.Connection, repo: Repository, decision: DecisionPayload) -> str:
    payload_json = canonical_json(decision.model_dump(mode="json"))
    payload_hash = decision_payload_hash(decision.model_dump(mode="json"))
    profile = Profile(
        profile_id=decision.profile_id,
        synthetic_label="SYN-CASE-01",
        scheme=SchemeId.PMEGP,
        state="UP",
        as_of=DAY,
        version=1,
        created_at=NOW,
        updated_at=NOW,
    )
    with transaction(conn):
        existing = repo.get_profile(profile.profile_id)
        if existing is None:
            repo.insert_profile(profile)
        repo.insert_decision(
            decision,
            payload_json=payload_json,
            payload_hash=payload_hash,
            idempotency_key="idem-test",
        )
    return payload_hash


def test_decision_payload_hash_is_bare_sha256_of_canonical_json() -> None:
    decision = make_decision()
    dumped = decision.model_dump(mode="json")
    canonical = canonical_json(dumped)
    expected = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    actual = decision_payload_hash(dumped)
    assert actual == expected
    assert len(actual) == 64
    assert all(c in "0123456789abcdef" for c in actual)
    assert not actual.startswith("sha256:")


def test_append_event_hash_chain_and_verify(tmp_path: Path) -> None:
    conn, repo = setup(tmp_path)
    try:
        decision = make_decision()
        decision_hash = insert_decision(conn, repo, decision)
        assert decision_hash == decision_payload_hash(decision.model_dump(mode="json"))

        with transaction(conn):
            e1 = append_event(
                conn,
                type="profile.created",
                actor="local-user",
                entity_refs={"profile_id": decision.profile_id},
                payload={"profile_id": decision.profile_id},
                ts=NOW,
            )
            e2 = append_event(
                conn,
                type="decision.created",
                actor="local-user",
                entity_refs={"decision_id": decision.decision_id},
                payload={"decision_id": decision.decision_id},
                decision_payload_hash=decision_hash,
                ts=NOW,
            )
            e3 = append_event(
                conn,
                type="override.created",
                actor="local-user",
                entity_refs={"override_id": "ovr_aaaaaaaaaaaa", "decision_id": decision.decision_id},
                payload={"override_id": "ovr_aaaaaaaaaaaa", "decision_id": decision.decision_id, "action": "confirm"},
                ts=NOW,
            )

        assert [e.seq for e in (e1, e2, e3)] == [1, 2, 3]
        assert e1.prev_hash == GENESIS_PREV_HASH
        assert e2.prev_hash == e1.event_hash
        assert e3.prev_hash == e2.event_hash
        assert e2.decision_payload_hash == decision_hash
        assert e1.ts == "2026-12-23T12:00:00Z"

        # Independently recompute event 2's hash from the stored canonical body.
        body = {
            "seq": 2,
            "ts": "2026-12-23T12:00:00Z",
            "type": "decision.created",
            "actor": "local-user",
            "entity_refs": {"decision_id": decision.decision_id},
            "payload": {"decision_id": decision.decision_id},
            "prev_hash": e1.event_hash,
            "decision_payload_hash": decision_hash,
        }
        expected_hash = sha256_hex(
            e1.event_hash.encode("ascii") + canonical_json(body).encode("utf-8")
        )
        assert e2.event_hash == expected_hash

        events = repo.list_audit_events()
        assert [e.seq for e in events] == [1, 2, 3]
        assert events[1] == e2

        record = conn.execute(
            "SELECT decision_payload_hash FROM decisions WHERE decision_id = ?",
            (decision.decision_id,),
        ).fetchone()
        assert record["decision_payload_hash"] == decision_hash
        assert sha256_hex(
            conn.execute(
                "SELECT decision_payload_json FROM decisions WHERE decision_id = ?",
                (decision.decision_id,),
            ).fetchone()["decision_payload_json"]
        ) == decision_hash

        status = verify_chain(conn)
        assert status.ok is True
        assert status.checked == 3
        assert status.first_bad_seq is None
        assert status.reason is None
    finally:
        conn.close()


def test_verify_chain_empty_is_ok(tmp_path: Path) -> None:
    conn, _repo = setup(tmp_path)
    try:
        status = verify_chain(conn)
        assert status.ok is True
        assert status.checked == 0
        assert status.first_bad_seq is None
        assert status.reason is None
    finally:
        conn.close()


def test_verify_chain_detects_altered_row(tmp_path: Path) -> None:
    conn, repo = setup(tmp_path)
    try:
        with transaction(conn):
            e1 = append_event(
                conn, type="profile.created", actor="local-user",
                entity_refs={"profile_id": "prof_aaaaaaaaaaaa"},
                payload={"profile_id": "prof_aaaaaaaaaaaa"}, ts=NOW,
            )
            append_event(
                conn, type="fact.created", actor="local-user",
                entity_refs={"fact_id": "fact_aaaaaaaaaaaa"},
                payload={"field_path": "age", "fact_id": "fact_aaaaaaaaaaaa"}, ts=NOW,
            )
        # Tamper payload_json on seq 2 after dropping the immutability trigger.
        conn.execute("DROP TRIGGER audit_events_no_update")
        conn.execute(
            "UPDATE audit_events SET payload_json = ? WHERE seq = 2",
            (canonical_json({"field_path": "sector", "fact_id": "fact_aaaaaaaaaaaa"}),),
        )
        status = verify_chain(conn)
        assert status.ok is False
        assert status.first_bad_seq == 2
        assert status.reason == "event_hash_mismatch"
        assert status.checked == 1
        # seq 1 itself remained valid
        assert e1.event_hash == conn.execute(
            "SELECT event_hash FROM audit_events WHERE seq = 1"
        ).fetchone()[0]
    finally:
        conn.close()


def test_verify_chain_detects_prev_hash_tamper(tmp_path: Path) -> None:
    conn, _repo = setup(tmp_path)
    try:
        with transaction(conn):
            append_event(
                conn, type="profile.created", actor="local-user",
                entity_refs={"profile_id": "prof_aaaaaaaaaaaa"},
                payload={"profile_id": "prof_aaaaaaaaaaaa"}, ts=NOW,
            )
            append_event(
                conn, type="fact.created", actor="local-user",
                entity_refs={"fact_id": "fact_aaaaaaaaaaaa"},
                payload={"field_path": "age", "fact_id": "fact_aaaaaaaaaaaa"}, ts=NOW,
            )
        conn.execute("DROP TRIGGER audit_events_no_update")
        conn.execute(
            "UPDATE audit_events SET prev_hash = ? WHERE seq = 2",
            ("f" * 64,),
        )
        status = verify_chain(conn)
        assert status.ok is False
        assert status.first_bad_seq == 2
        assert status.reason == "prev_hash_mismatch"
    finally:
        conn.close()


def test_verify_chain_detects_seq_gap(tmp_path: Path) -> None:
    conn, _repo = setup(tmp_path)
    try:
        with transaction(conn):
            for i in range(3):
                append_event(
                    conn, type="fact.created", actor="local-user",
                    entity_refs={"fact_id": f"fact_{i:012d}"},
                    payload={"field_path": "age", "fact_id": f"fact_{i:012d}"}, ts=NOW,
                )
        conn.execute("DROP TRIGGER audit_events_no_delete")
        conn.execute("DELETE FROM audit_events WHERE seq = 2")
        status = verify_chain(conn)
        assert status.ok is False
        assert status.first_bad_seq == 2
        assert status.reason == "seq_gap"
        assert status.checked == 1
    finally:
        conn.close()


def test_verify_chain_detects_decision_payload_tamper(tmp_path: Path) -> None:
    conn, repo = setup(tmp_path)
    try:
        decision = make_decision()
        decision_hash = insert_decision(conn, repo, decision)
        with transaction(conn):
            append_event(
                conn,
                type="decision.created",
                actor="local-user",
                entity_refs={"decision_id": decision.decision_id},
                payload={"decision_id": decision.decision_id},
                decision_payload_hash=decision_hash,
                ts=NOW,
            )
        assert verify_chain(conn).ok is True

        # Alter the stored decision payload directly; event hash still valid.
        tampered = decision.model_copy(update={"outcome": DecisionOutcome.eligible})
        tampered_json = canonical_json(tampered.model_dump(mode="json"))
        conn.execute("DROP TRIGGER decisions_no_update")
        conn.execute(
            "UPDATE decisions SET decision_payload_json = ? WHERE decision_id = ?",
            (tampered_json, decision.decision_id),
        )
        status = verify_chain(conn)
        assert status.ok is False
        assert status.first_bad_seq == 1
        assert status.reason == "decision_payload_hash_mismatch"
    finally:
        conn.close()


def test_verify_chain_detects_event_decision_hash_mismatch(tmp_path: Path) -> None:
    conn, repo = setup(tmp_path)
    try:
        decision = make_decision()
        decision_hash = insert_decision(conn, repo, decision)
        with transaction(conn):
            event = append_event(
                conn,
                type="decision.created",
                actor="local-user",
                entity_refs={"decision_id": decision.decision_id},
                payload={"decision_id": decision.decision_id},
                decision_payload_hash=decision_hash,
                ts=NOW,
            )
        # Recompute a valid event hash after replacing the bound decision hash.
        conn.execute("DROP TRIGGER audit_events_no_update")
        fake_hash = "f" * 64
        conn.execute(
            "UPDATE audit_events SET decision_payload_hash = ? WHERE seq = 1",
            (fake_hash,),
        )
        row = conn.execute("SELECT * FROM audit_events WHERE seq = 1").fetchone()
        body = {
            "seq": row["seq"],
            "ts": row["ts"],
            "type": row["type"],
            "actor": row["actor"],
            "entity_refs": json.loads(row["entity_refs_json"]),
            "payload": json.loads(row["payload_json"]),
            "prev_hash": row["prev_hash"],
            "decision_payload_hash": fake_hash,
        }
        new_event_hash = sha256_hex(
            row["prev_hash"].encode("ascii") + canonical_json(body).encode("utf-8")
        )
        conn.execute(
            "UPDATE audit_events SET event_hash = ? WHERE seq = 1", (new_event_hash,)
        )
        status = verify_chain(conn)
        assert status.ok is False
        assert status.first_bad_seq == 1
        assert status.reason == "decision_payload_hash_mismatch"
        assert event.decision_payload_hash == decision_hash
    finally:
        conn.close()
