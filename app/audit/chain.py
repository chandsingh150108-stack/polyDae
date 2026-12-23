"""Hash-chained audit log and decision payload binding (contract §4)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Mapping

from app.domain.models import (
    GENESIS_PREV_HASH,
    AuditEvent,
    ChainStatus,
    canonical_json,
    format_timestamp,
    sha256_hex,
    utcnow,
)


def decision_payload_hash(payload: Mapping[str, object]) -> str:
    """Bare SHA-256 hex of canonical JSON for DecisionPayload.model_dump(mode='json')."""
    return sha256_hex(canonical_json(dict(payload)))


def append_event(
    conn: sqlite3.Connection,
    *,
    type: str,
    actor: str,
    entity_refs: Mapping[str, str],
    payload: Mapping[str, object],
    decision_payload_hash: str | None = None,
    ts: datetime | None = None,
) -> AuditEvent:
    """Append one audit event. Caller must hold a BEGIN IMMEDIATE transaction."""
    ts_str = format_timestamp(ts if ts is not None else utcnow())
    row = conn.execute("SELECT COALESCE(MAX(seq), 0) + 1 AS next_seq FROM audit_events").fetchone()
    seq = int(row["next_seq"])
    if seq == 1:
        prev_hash = GENESIS_PREV_HASH
    else:
        prev_row = conn.execute(
            "SELECT event_hash FROM audit_events ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        if prev_row is None:
            prev_hash = GENESIS_PREV_HASH
        else:
            prev_hash = str(prev_row["event_hash"])

    refs = dict(entity_refs)
    body_payload = dict(payload)
    body = {
        "seq": seq,
        "ts": ts_str,
        "type": type,
        "actor": actor,
        "entity_refs": refs,
        "payload": body_payload,
        "prev_hash": prev_hash,
        "decision_payload_hash": decision_payload_hash,
    }
    event_hash = sha256_hex(prev_hash.encode("ascii") + canonical_json(body).encode("utf-8"))
    entity_refs_json = canonical_json(refs)
    payload_json = canonical_json(body_payload)

    conn.execute(
        "INSERT INTO audit_events "
        "(seq, ts, type, actor, entity_refs_json, payload_json, prev_hash, event_hash, decision_payload_hash) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            seq,
            ts_str,
            type,
            actor,
            entity_refs_json,
            payload_json,
            prev_hash,
            event_hash,
            decision_payload_hash,
        ),
    )

    return AuditEvent(
        seq=seq,
        ts=ts_str,
        type=type,
        actor=actor,
        entity_refs=refs,
        payload=body_payload,
        prev_hash=prev_hash,
        event_hash=event_hash,
        decision_payload_hash=decision_payload_hash,
    )


def verify_chain(conn: sqlite3.Connection) -> ChainStatus:
    """Verify sequence contiguity, hash linkage, event hashes, and decision bindings."""
    rows = conn.execute(
        "SELECT seq, ts, type, actor, entity_refs_json, payload_json, prev_hash, "
        "event_hash, decision_payload_hash FROM audit_events ORDER BY seq ASC"
    ).fetchall()

    checked = 0
    expected_seq = 1
    prev_event_hash: str | None = None

    for row in rows:
        seq = int(row["seq"])
        if seq != expected_seq:
            return ChainStatus(
                ok=False, checked=checked, first_bad_seq=expected_seq, reason="seq_gap"
            )

        row_prev_hash = str(row["prev_hash"])
        if expected_seq == 1:
            if row_prev_hash != GENESIS_PREV_HASH:
                return ChainStatus(
                    ok=False, checked=checked, first_bad_seq=seq, reason="prev_hash_mismatch"
                )
        else:
            if row_prev_hash != prev_event_hash:
                return ChainStatus(
                    ok=False, checked=checked, first_bad_seq=seq, reason="prev_hash_mismatch"
                )

        try:
            refs = json.loads(row["entity_refs_json"])
            body_payload = json.loads(row["payload_json"])
        except (TypeError, ValueError):
            return ChainStatus(
                ok=False, checked=checked, first_bad_seq=seq, reason="event_hash_mismatch"
            )
        if not isinstance(refs, dict) or not isinstance(body_payload, dict):
            return ChainStatus(
                ok=False, checked=checked, first_bad_seq=seq, reason="event_hash_mismatch"
            )

        decision_hash = row["decision_payload_hash"]
        body = {
            "seq": seq,
            "ts": str(row["ts"]),
            "type": str(row["type"]),
            "actor": str(row["actor"]),
            "entity_refs": refs,
            "payload": body_payload,
            "prev_hash": row_prev_hash,
            "decision_payload_hash": decision_hash,
        }
        recomputed = sha256_hex(
            row_prev_hash.encode("ascii") + canonical_json(body).encode("utf-8")
        )
        stored_event_hash = str(row["event_hash"])
        if recomputed != stored_event_hash:
            return ChainStatus(
                ok=False, checked=checked, first_bad_seq=seq, reason="event_hash_mismatch"
            )

        if row["type"] == "decision.created":
            decision_id = None
            for candidate in (
                refs.get("decision_id"),
                body_payload.get("decision_id"),
                refs.get("decision"),
                body_payload.get("decision"),
            ):
                if isinstance(candidate, str) and candidate:
                    decision_id = candidate
                    break
            if decision_id is None and len(refs) == 1:
                only = next(iter(refs.values()))
                if isinstance(only, str) and only:
                    decision_id = only
            if decision_hash is None:
                return ChainStatus(
                    ok=False,
                    checked=checked,
                    first_bad_seq=seq,
                    reason="decision_payload_hash_mismatch",
                )
            if decision_id is not None:
                dec_row = conn.execute(
                    "SELECT decision_payload_hash, decision_payload_json "
                    "FROM decisions WHERE decision_id = ?",
                    (decision_id,),
                ).fetchone()
            else:
                dec_row = conn.execute(
                    "SELECT decision_payload_hash, decision_payload_json "
                    "FROM decisions WHERE decision_payload_hash = ? LIMIT 1",
                    (decision_hash,),
                ).fetchone()
            if dec_row is None:
                return ChainStatus(
                    ok=False,
                    checked=checked,
                    first_bad_seq=seq,
                    reason="decision_payload_hash_mismatch",
                )
            stored_decision_hash = str(dec_row["decision_payload_hash"])
            stored_payload_json = str(dec_row["decision_payload_json"])
            computed_decision_hash = sha256_hex(stored_payload_json)
            if (
                str(decision_hash) != stored_decision_hash
                or computed_decision_hash != stored_decision_hash
                or computed_decision_hash != str(decision_hash)
            ):
                return ChainStatus(
                    ok=False,
                    checked=checked,
                    first_bad_seq=seq,
                    reason="decision_payload_hash_mismatch",
                )

        checked += 1
        expected_seq += 1
        prev_event_hash = stored_event_hash

    return ChainStatus(ok=True, checked=checked, first_bad_seq=None, reason=None)
