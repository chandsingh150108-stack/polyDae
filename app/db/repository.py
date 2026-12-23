"""Persistence repository over SQLite (contract §4)."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime
from typing import Sequence

from app.domain.models import (
    ApplicantNote,
    AuditEvent,
    DecisionOutcome,
    DecisionPayload,
    Document,
    DocumentVersion,
    ExtractedPage,
    Fact,
    FactStatus,
    IdempotencyRecord,
    Job,
    JobStatus,
    Override,
    OverrideAction,
    Profile,
    Provenance,
    QueueStatus,
    ReviewQueueItemView,
    SchemeId,
    TextChunk,
    canonical_json,
    format_timestamp,
    sha256_hex,
)


def _enum_val(v: object) -> str:
    return str(v.value) if hasattr(v, "value") else str(v)


def _parse_date(value: object) -> date | None:
    if value is None:
        return None
    return date.fromisoformat(str(value))


def _fact_from_row(row: sqlite3.Row) -> Fact:
    raw_value = json.loads(row["value_json"])
    return Fact(
        fact_id=row["fact_id"],
        profile_id=row["profile_id"],
        field_path=row["field_path"],
        value=raw_value,
        provenance=Provenance(row["provenance"]),
        method=row["method"],
        model_version=row["model_version"],
        status=FactStatus(row["status"]),
        version=int(row["version"]),
        supersedes_id=row["supersedes_id"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        reject_reason=row["reject_reason"],
    )


def _version_from_row(row: sqlite3.Row) -> DocumentVersion:
    return DocumentVersion(
        doc_version=row["doc_version"],
        doc_id=row["doc_id"],
        sha256=row["sha256"],
        mime=row["mime"],
        stored_path=row["stored_path"],
        page_count=int(row["page_count"]),
        char_count=int(row["char_count"]),
        retrieved_at=row["retrieved_at"],
        verified_at=_parse_date(row["verified_at"]),
        sanitized_at=_parse_date(row["sanitized_at"]),
        created_at=row["created_at"],
    )


def _job_from_row(row: sqlite3.Row) -> Job:
    return Job(
        job_id=row["job_id"],
        kind=row["kind"],
        status=JobStatus(row["status"]),
        error_code=row["error_code"],
        result_ref=row["result_ref"],
        profile_id=row["profile_id"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        expires_at=row["expires_at"],
    )


def _override_from_row(row: sqlite3.Row) -> Override:
    return Override(
        override_id=row["override_id"],
        decision_id=row["decision_id"],
        actor=row["actor"],
        reason=row["reason"],
        action=OverrideAction(row["action"]),
        linked_decision_id=row["linked_decision_id"],
        created_at=row["created_at"],
    )


class Repository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    # ------------------------------------------------------------------
    # Documents
    # ------------------------------------------------------------------

    def insert_document(self, doc: Document) -> None:
        self.conn.execute(
            "INSERT INTO documents "
            "(doc_id, title, source_url, license, as_of, manifest_id, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                doc.doc_id,
                doc.title,
                doc.source_url,
                doc.license,
                doc.as_of.isoformat(),
                doc.manifest_id,
                format_timestamp(doc.created_at),
            ),
        )

    def insert_version(
        self,
        doc_id: str,
        ver: DocumentVersion,
        pages: Sequence[ExtractedPage],
        chunks: Sequence[TextChunk],
    ) -> None:
        self.conn.execute(
            "INSERT INTO document_versions "
            "(doc_version, doc_id, sha256, mime, stored_path, page_count, char_count, "
            "retrieved_at, verified_at, sanitized_at, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                ver.doc_version,
                doc_id,
                ver.sha256,
                ver.mime,
                ver.stored_path,
                int(ver.page_count),
                int(ver.char_count),
                format_timestamp(ver.retrieved_at),
                ver.verified_at.isoformat() if ver.verified_at is not None else None,
                ver.sanitized_at.isoformat() if ver.sanitized_at is not None else None,
                format_timestamp(ver.created_at),
            ),
        )
        for page in pages:
            self.conn.execute(
                "INSERT INTO doc_pages (doc_id, doc_version, page, text, text_hash) "
                "VALUES (?, ?, ?, ?, ?)",
                (doc_id, ver.doc_version, int(page.page), page.text, sha256_hex(page.text)),
            )
        for chunk in chunks:
            chunk_id = "chk_" + sha256_hex(
                canonical_json(
                    {
                        "doc_id": doc_id,
                        "doc_version": ver.doc_version,
                        "page": int(chunk.page),
                        "start_char": int(chunk.start_char),
                        "end_char": int(chunk.end_char),
                    }
                )
            )[:12]
            self.conn.execute(
                "INSERT INTO chunks "
                "(chunk_id, doc_id, doc_version, page, section, start_char, end_char, "
                "token_count, text, text_hash) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    chunk_id,
                    doc_id,
                    ver.doc_version,
                    int(chunk.page),
                    chunk.section,
                    int(chunk.start_char),
                    int(chunk.end_char),
                    int(chunk.token_count),
                    chunk.text,
                    chunk.text_hash,
                ),
            )
            self.conn.execute(
                "INSERT INTO chunks_fts (text, chunk_id, doc_id, doc_version) VALUES (?, ?, ?, ?)",
                (chunk.text, chunk_id, doc_id, ver.doc_version),
            )

    def _current_version(self, doc_id: str) -> DocumentVersion | None:
        row = self.conn.execute(
            "SELECT * FROM document_versions WHERE doc_id = ? "
            "ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (doc_id,),
        ).fetchone()
        return _version_from_row(row) if row is not None else None

    def _document_from_row(self, row: sqlite3.Row) -> Document | None:
        version = self._current_version(row["doc_id"])
        if version is None:
            return None
        return Document(
            doc_id=row["doc_id"],
            title=row["title"],
            source_url=row["source_url"],
            license=row["license"],
            as_of=_parse_date(row["as_of"]),
            manifest_id=row["manifest_id"],
            created_at=row["created_at"],
            current=version,
        )

    def get_document(self, doc_id: str) -> Document | None:
        row = self.conn.execute("SELECT * FROM documents WHERE doc_id = ?", (doc_id,)).fetchone()
        if row is None:
            return None
        return self._document_from_row(row)

    def list_documents(self) -> list[Document]:
        rows = self.conn.execute("SELECT * FROM documents ORDER BY doc_id ASC").fetchall()
        out: list[Document] = []
        for row in rows:
            doc = self._document_from_row(row)
            if doc is not None:
                out.append(doc)
        return out

    def get_pages(self, doc_id: str, doc_version: str) -> list[str]:
        rows = self.conn.execute(
            "SELECT text FROM doc_pages WHERE doc_id = ? AND doc_version = ? ORDER BY page ASC",
            (doc_id, doc_version),
        ).fetchall()
        return [str(r["text"]) for r in rows]

    def verified_at_map(self) -> dict[tuple[str, str], date]:
        rows = self.conn.execute(
            "SELECT doc_id, doc_version, verified_at FROM document_versions "
            "WHERE verified_at IS NOT NULL"
        ).fetchall()
        out: dict[tuple[str, str], date] = {}
        for row in rows:
            parsed = _parse_date(row["verified_at"])
            if parsed is not None:
                out[(row["doc_id"], row["doc_version"])] = parsed
        return out

    def delete_document(self, doc_id: str) -> None:
        self.conn.execute("DELETE FROM chunks_fts WHERE doc_id = ?", (doc_id,))
        self.conn.execute("DELETE FROM documents WHERE doc_id = ?", (doc_id,))

    def decisions_citing_doc(self, doc_id: str) -> list[str]:
        rows = self.conn.execute(
            "SELECT decision_id, policy_citations_json FROM decisions ORDER BY decision_id ASC"
        ).fetchall()
        cited: list[str] = []
        for row in rows:
            try:
                citations = json.loads(row["policy_citations_json"])
            except (TypeError, ValueError):
                continue
            if isinstance(citations, list):
                for citation in citations:
                    if isinstance(citation, dict) and citation.get("doc_id") == doc_id:
                        cited.append(str(row["decision_id"]))
                        break
        return cited

    # ------------------------------------------------------------------
    # Profiles / notes
    # ------------------------------------------------------------------

    def insert_profile(self, p: Profile) -> None:
        self.conn.execute(
            "INSERT INTO profiles "
            "(profile_id, synthetic_label, scheme, state, as_of, version, created_at, updated_at, deleted_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                p.profile_id,
                p.synthetic_label,
                _enum_val(p.scheme),
                p.state,
                p.as_of.isoformat(),
                int(p.version),
                format_timestamp(p.created_at),
                format_timestamp(p.updated_at),
                format_timestamp(p.deleted_at) if p.deleted_at is not None else None,
            ),
        )

    def _profile_from_row(self, row: sqlite3.Row) -> Profile:
        return Profile(
            profile_id=row["profile_id"],
            synthetic_label=row["synthetic_label"],
            scheme=SchemeId(row["scheme"]),
            state=row["state"],
            as_of=_parse_date(row["as_of"]),
            version=int(row["version"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            deleted_at=row["deleted_at"],
        )

    def get_profile(self, profile_id: str) -> Profile | None:
        row = self.conn.execute(
            "SELECT * FROM profiles WHERE profile_id = ?", (profile_id,)
        ).fetchone()
        return self._profile_from_row(row) if row is not None else None

    def update_profile(self, p: Profile) -> None:
        self.conn.execute(
            "UPDATE profiles SET synthetic_label = ?, scheme = ?, state = ?, as_of = ?, "
            "version = ?, created_at = ?, updated_at = ?, deleted_at = ? WHERE profile_id = ?",
            (
                p.synthetic_label,
                _enum_val(p.scheme),
                p.state,
                p.as_of.isoformat(),
                int(p.version),
                format_timestamp(p.created_at),
                format_timestamp(p.updated_at),
                format_timestamp(p.deleted_at) if p.deleted_at is not None else None,
                p.profile_id,
            ),
        )

    def tombstone_profile(self, profile_id: str, now: datetime) -> None:
        now_str = format_timestamp(now)
        self.conn.execute(
            "UPDATE profiles SET synthetic_label = '[deleted]', deleted_at = ?, updated_at = ?, "
            "version = version + 1 WHERE profile_id = ?",
            (now_str, now_str, profile_id),
        )

    def upsert_note(self, n: ApplicantNote) -> None:
        self.conn.execute(
            "INSERT INTO notes (profile_id, text, note_hash, created_at, retention_expires_at) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(profile_id) DO UPDATE SET "
            "text = excluded.text, note_hash = excluded.note_hash, "
            "created_at = excluded.created_at, retention_expires_at = excluded.retention_expires_at",
            (
                n.profile_id,
                n.text,
                n.note_hash,
                format_timestamp(n.created_at),
                format_timestamp(n.retention_expires_at),
            ),
        )

    def get_note(self, profile_id: str) -> ApplicantNote | None:
        row = self.conn.execute(
            "SELECT * FROM notes WHERE profile_id = ?", (profile_id,)
        ).fetchone()
        if row is None:
            return None
        return ApplicantNote(
            profile_id=row["profile_id"],
            text=row["text"],
            note_hash=row["note_hash"],
            created_at=row["created_at"],
            retention_expires_at=row["retention_expires_at"],
        )

    def delete_note(self, profile_id: str) -> None:
        self.conn.execute("DELETE FROM notes WHERE profile_id = ?", (profile_id,))

    def delete_facts(self, profile_id: str) -> None:
        self.conn.execute(
            "UPDATE facts SET supersedes_id = NULL WHERE profile_id = ?", (profile_id,)
        )
        self.conn.execute("DELETE FROM facts WHERE profile_id = ?", (profile_id,))

    def delete_queue_item(self, profile_id: str) -> None:
        self.conn.execute(
            "DELETE FROM review_queue_items WHERE profile_id = ?", (profile_id,)
        )

    def delete_jobs_for_profile(self, profile_id: str) -> None:
        self.conn.execute("DELETE FROM jobs WHERE profile_id = ?", (profile_id,))

    # ------------------------------------------------------------------
    # Facts
    # ------------------------------------------------------------------

    def insert_fact(self, f: Fact) -> None:
        self.conn.execute(
            "INSERT INTO facts "
            "(fact_id, profile_id, field_path, value_json, provenance, method, model_version, "
            "status, version, supersedes_id, created_at, updated_at, reject_reason) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f.fact_id,
                f.profile_id,
                f.field_path,
                canonical_json(f.value),
                _enum_val(f.provenance),
                f.method,
                f.model_version,
                _enum_val(f.status),
                int(f.version),
                f.supersedes_id,
                format_timestamp(f.created_at),
                format_timestamp(f.updated_at),
                f.reject_reason,
            ),
        )

    def update_fact(self, f: Fact) -> None:
        self.conn.execute(
            "UPDATE facts SET profile_id = ?, field_path = ?, value_json = ?, provenance = ?, "
            "method = ?, model_version = ?, status = ?, version = ?, supersedes_id = ?, "
            "created_at = ?, updated_at = ?, reject_reason = ? WHERE fact_id = ?",
            (
                f.profile_id,
                f.field_path,
                canonical_json(f.value),
                _enum_val(f.provenance),
                f.method,
                f.model_version,
                _enum_val(f.status),
                int(f.version),
                f.supersedes_id,
                format_timestamp(f.created_at),
                format_timestamp(f.updated_at),
                f.reject_reason,
                f.fact_id,
            ),
        )

    def get_fact(self, profile_id: str, fact_id: str) -> Fact | None:
        row = self.conn.execute(
            "SELECT * FROM facts WHERE profile_id = ? AND fact_id = ?",
            (profile_id, fact_id),
        ).fetchone()
        return _fact_from_row(row) if row is not None else None

    def list_facts(self, profile_id: str, *, include_superseded: bool = False) -> list[Fact]:
        if include_superseded:
            rows = self.conn.execute(
                "SELECT * FROM facts WHERE profile_id = ? ORDER BY field_path ASC, fact_id ASC",
                (profile_id,),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM facts WHERE profile_id = ? AND status != 'superseded' "
                "ORDER BY field_path ASC, fact_id ASC",
                (profile_id,),
            ).fetchall()
        return [_fact_from_row(r) for r in rows]

    def active_fact_for_field(self, profile_id: str, field_path: str) -> Fact | None:
        row = self.conn.execute(
            "SELECT * FROM facts WHERE profile_id = ? AND field_path = ? "
            "AND status IN ('proposed', 'accepted') "
            "ORDER BY updated_at DESC, fact_id DESC LIMIT 1",
            (profile_id, field_path),
        ).fetchone()
        return _fact_from_row(row) if row is not None else None

    # ------------------------------------------------------------------
    # Decisions / overrides
    # ------------------------------------------------------------------

    def insert_decision(
        self,
        d: DecisionPayload,
        *,
        payload_json: str,
        payload_hash: str,
        idempotency_key: str | None,
    ) -> None:
        self.conn.execute(
            "INSERT INTO decisions "
            "(decision_id, profile_id, scheme, as_of, engine_version, rule_versions_json, "
            "outcome, rule_results_json, input_facts_json, input_facts_hash, missing_paths_json, "
            "policy_citations_json, disclaimer_version, parent_decision_id, origin, "
            "decision_payload_json, decision_payload_hash, idempotency_key, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                d.decision_id,
                d.profile_id,
                _enum_val(d.scheme),
                d.as_of.isoformat(),
                d.engine_version,
                canonical_json(d.rule_versions),
                _enum_val(d.outcome),
                canonical_json([r.model_dump(mode="json") for r in d.rule_results]),
                canonical_json([r.model_dump(mode="json") for r in d.input_facts]),
                d.input_facts_hash,
                canonical_json(d.missing_paths),
                canonical_json([c.model_dump(mode="json") for c in d.policy_citations]),
                d.disclaimer_version,
                d.parent_decision_id,
                d.origin,
                payload_json,
                payload_hash,
                idempotency_key,
                format_timestamp(d.created_at),
            ),
        )

    def get_decision(self, decision_id: str) -> DecisionPayload | None:
        record = self.get_decision_record(decision_id)
        return record[0] if record is not None else None

    def get_decision_record(self, decision_id: str) -> tuple[DecisionPayload, str] | None:
        row = self.conn.execute(
            "SELECT decision_payload_json, decision_payload_hash FROM decisions "
            "WHERE decision_id = ?",
            (decision_id,),
        ).fetchone()
        if row is None:
            return None
        payload = DecisionPayload.model_validate_json(row["decision_payload_json"])
        return payload, str(row["decision_payload_hash"])

    def insert_override(self, o: Override) -> None:
        self.conn.execute(
            "INSERT INTO overrides "
            "(override_id, decision_id, actor, reason, action, linked_decision_id, created_at, idempotency_key) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
            (
                o.override_id,
                o.decision_id,
                o.actor,
                o.reason,
                _enum_val(o.action),
                o.linked_decision_id,
                format_timestamp(o.created_at),
            ),
        )

    def list_overrides(self, decision_id: str) -> list[Override]:
        rows = self.conn.execute(
            "SELECT * FROM overrides WHERE decision_id = ? ORDER BY created_at ASC, override_id ASC",
            (decision_id,),
        ).fetchall()
        return [_override_from_row(r) for r in rows]

    def has_set_outcome(self, decision_id: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM overrides WHERE decision_id = ? AND action = 'set_outcome' LIMIT 1",
            (decision_id,),
        ).fetchone()
        return row is not None

    # ------------------------------------------------------------------
    # Review queue
    # ------------------------------------------------------------------

    def upsert_queue_item(
        self,
        profile_id: str,
        status: QueueStatus,
        decision_id: str | None,
        now: datetime,
    ) -> None:
        now_str = format_timestamp(now)
        self.conn.execute(
            "INSERT INTO review_queue_items "
            "(profile_id, decision_id, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(profile_id) DO UPDATE SET "
            "decision_id = excluded.decision_id, status = excluded.status, "
            "updated_at = excluded.updated_at",
            (profile_id, decision_id, _enum_val(status), now_str, now_str),
        )

    def list_queue_items(
        self, status: str, offset: int, limit: int
    ) -> tuple[list[ReviewQueueItemView], int]:
        where = ""
        params: list[object] = []
        status_value = "all" if status == "all" else _enum_val(status)
        if status_value != "all":
            where = "WHERE q.status = ?"
            params.append(status_value)

        count_row = self.conn.execute(
            f"SELECT COUNT(*) AS n FROM review_queue_items q {where}", tuple(params)
        ).fetchone()
        total = int(count_row["n"]) if count_row is not None else 0

        rows = self.conn.execute(
            f"SELECT q.profile_id, p.synthetic_label, p.scheme, p.state, q.status, "
            f"q.decision_id, d.outcome, q.created_at, q.updated_at "
            f"FROM review_queue_items q "
            f"JOIN profiles p ON p.profile_id = q.profile_id "
            f"LEFT JOIN decisions d ON d.decision_id = q.decision_id "
            f"{where} "
            f"ORDER BY q.created_at DESC, q.profile_id DESC "
            f"LIMIT ? OFFSET ?",
            tuple(params) + (int(limit), int(offset)),
        ).fetchall()
        items: list[ReviewQueueItemView] = []
        for row in rows:
            outcome = DecisionOutcome(row["outcome"]) if row["outcome"] is not None else None
            items.append(
                ReviewQueueItemView(
                    profile_id=row["profile_id"],
                    synthetic_label=row["synthetic_label"],
                    scheme=SchemeId(row["scheme"]),
                    state=row["state"],
                    status=QueueStatus(row["status"]),
                    decision_id=row["decision_id"],
                    outcome=outcome,
                    created_at=row["created_at"],
                    updated_at=row["updated_at"],
                )
            )
        return items, total

    # ------------------------------------------------------------------
    # Jobs / idempotency / audit
    # ------------------------------------------------------------------

    def insert_job(self, j: Job) -> None:
        self.conn.execute(
            "INSERT INTO jobs "
            "(job_id, kind, status, error_code, result_ref, profile_id, created_at, updated_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                j.job_id,
                j.kind,
                _enum_val(j.status),
                j.error_code,
                j.result_ref,
                j.profile_id,
                format_timestamp(j.created_at),
                format_timestamp(j.updated_at),
                format_timestamp(j.expires_at) if j.expires_at is not None else None,
            ),
        )

    def get_job(self, job_id: str) -> Job | None:
        row = self.conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        return _job_from_row(row) if row is not None else None

    def update_job(self, j: Job) -> None:
        self.conn.execute(
            "UPDATE jobs SET kind = ?, status = ?, error_code = ?, result_ref = ?, "
            "profile_id = ?, created_at = ?, updated_at = ?, expires_at = ? WHERE job_id = ?",
            (
                j.kind,
                _enum_val(j.status),
                j.error_code,
                j.result_ref,
                j.profile_id,
                format_timestamp(j.created_at),
                format_timestamp(j.updated_at),
                format_timestamp(j.expires_at) if j.expires_at is not None else None,
                j.job_id,
            ),
        )

    def get_idempotency(self, scope: str, key: str) -> IdempotencyRecord | None:
        row = self.conn.execute(
            "SELECT * FROM idempotency_keys WHERE scope = ? AND key = ?", (scope, key)
        ).fetchone()
        if row is None:
            return None
        return IdempotencyRecord(
            scope=row["scope"],
            key=row["key"],
            request_hash=row["request_hash"],
            status_code=int(row["status_code"]),
            response_json=row["response_json"],
            resource_id=row["resource_id"],
            created_at=row["created_at"],
            expires_at=row["expires_at"],
        )

    def insert_idempotency(self, r: IdempotencyRecord) -> None:
        self.conn.execute(
            "INSERT INTO idempotency_keys "
            "(scope, key, request_hash, status_code, response_json, resource_id, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                r.scope,
                r.key,
                r.request_hash,
                int(r.status_code),
                r.response_json,
                r.resource_id,
                format_timestamp(r.created_at),
                format_timestamp(r.expires_at),
            ),
        )

    def delete_expired(self, now: datetime) -> dict[str, int]:
        now_str = format_timestamp(now)
        notes = self.conn.execute(
            "DELETE FROM notes WHERE retention_expires_at <= ?", (now_str,)
        ).rowcount
        jobs = self.conn.execute(
            "DELETE FROM jobs WHERE expires_at IS NOT NULL AND expires_at <= ?", (now_str,)
        ).rowcount
        idem = self.conn.execute(
            "DELETE FROM idempotency_keys WHERE expires_at <= ?", (now_str,)
        ).rowcount
        return {
            "notes": int(max(notes, 0)),
            "jobs": int(max(jobs, 0)),
            "idempotency_keys": int(max(idem, 0)),
        }

    def list_audit_events(self) -> list[AuditEvent]:
        rows = self.conn.execute(
            "SELECT seq, ts, type, actor, entity_refs_json, payload_json, prev_hash, "
            "event_hash, decision_payload_hash FROM audit_events ORDER BY seq ASC"
        ).fetchall()
        events: list[AuditEvent] = []
        for row in rows:
            events.append(
                AuditEvent(
                    seq=int(row["seq"]),
                    ts=row["ts"],
                    type=row["type"],
                    actor=row["actor"],
                    entity_refs=json.loads(row["entity_refs_json"]),
                    payload=json.loads(row["payload_json"]),
                    prev_hash=row["prev_hash"],
                    event_hash=row["event_hash"],
                    decision_payload_hash=row["decision_payload_hash"],
                )
            )
        return events
