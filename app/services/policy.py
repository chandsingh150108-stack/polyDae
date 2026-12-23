"""Application services: policy documents, profiles, facts, decisions, audit (contract §5)."""

from __future__ import annotations

import base64
import binascii
import json
import os
import secrets
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.audit.chain import append_event, decision_payload_hash, verify_chain
from app.config import Settings, get_settings
from app.db.connection import transaction
from app.db.repository import Repository
from app.domain.errors import (
    Conflict,
    DocumentInUse,
    DomainError,
    EtagMismatch,
    IdempotencyMismatch,
    NotFound,
    SchemeClosed,
    ServiceUnavailable,
    StaleCollection,
    StaleSource,
    UploadRejected,
    ValidationProblem,
)
from app.domain.models import (
    AUDIT_LIMITATION,
    DISCLAIMER,
    DISCLAIMER_VERSION,
    ENGINE_VERSION,
    ApplicantNote,
    DecisionAuditView,
    DecisionCreate,
    DecisionOutcome,
    DecisionPayload,
    Document,
    DocumentUploadMeta,
    ExtractRequest,
    ExtractedPage,
    Fact,
    FactAccept,
    FactFieldSpec,
    FactReject,
    FactRef,
    FactStatus,
    IdempotencyRecord,
    Job,
    JobRef,
    JobStatus,
    ManualFactCreate,
    Override,
    OverrideAction,
    OverrideCreate,
    OverrideResult,
    PreviewResult,
    Profile,
    ProfileCreate,
    Provenance,
    QueueStatus,
    RuleResult,
    RuleView,
    Scheme,
    SchemeId,
    SchemeStatus,
    Scalar,
    canonical_json,
    fact_value_hash,
    format_timestamp,
    sha256_hex,
    utcnow,
    validate_fact_value,
)
from app.extraction.client import LlmUnavailableError, OllamaClient
from app.ingestion.pdf import DocumentUploadRejected, inspect_and_extract
from app.ingestion.pipeline import ingest_extracted
from app.ingestion.verify import CitationMismatchError, verify_policy_ref
from app.rules.dsl import RuleEnvelope
from app.rules.engine import decide
from app.rules.loader import (
    assert_not_stale,
    load_rule_envelopes,
    load_rules_for_scheme,
    load_schemes,
)

ID_ALPHABET_HEX = "0123456789abcdef"


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


def etag_for(jsonable: object) -> str:
    return '"' + sha256_hex(canonical_json(jsonable))[:32] + '"'


def etag_matches(header: str | None, etag: str) -> bool:
    if header is None:
        return False
    raw = header.strip()
    if not raw:
        return False
    if raw == "*":
        return True
    for candidate in raw.split(","):
        if candidate.strip() == etag:
            return True
    return False


def require_if_match(header: str | None, etag: str) -> None:
    if not etag_matches(header, etag):
        raise EtagMismatch("etag_mismatch")


def document_etag(doc: Document) -> str:
    return etag_for(doc.model_dump(mode="json"))


def profile_etag(profile: Profile) -> str:
    return etag_for(profile.model_dump(mode="json"))


def fact_etag(fact: Fact) -> str:
    return etag_for(fact.model_dump(mode="json"))


def facts_etag(facts: Sequence[Fact]) -> str:
    ordered = sorted(facts, key=lambda f: (f.field_path, f.fact_id))
    return etag_for([f.model_dump(mode="json") for f in ordered])


def build_rule_views(
    rule_results: Sequence[RuleResult],
    policy_citations: Sequence[Any],
) -> list[RuleView]:
    views: list[RuleView] = []
    ordered = sorted(rule_results, key=lambda r: r.rule_id)
    for result in ordered:
        citations = [
            c for c in policy_citations if getattr(c, "rule_id", None) == result.rule_id
        ]
        views.append(
            RuleView(
                rule_id=result.rule_id,
                rule_version=result.rule_version,
                effect=result.effect,
                status=result.status,
                used_fields=list(result.used_fields),
                missing_paths=list(result.missing_paths),
                informational=result.informational,
                policy_citations=list(citations),
            )
        )
    return views


def _encode_cursor(offset: int) -> str:
    raw = canonical_json({"offset": offset}).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_cursor(cursor: str) -> int:
    if not isinstance(cursor, str) or not cursor:
        raise ValidationProblem("invalid_cursor")
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        raw = base64.b64decode(padded.encode("ascii"), altchars=b"-_", validate=True)
        obj = json.loads(raw.decode("utf-8"))
    except (binascii.Error, UnicodeEncodeError, UnicodeDecodeError, ValueError, json.JSONDecodeError):
        raise ValidationProblem("invalid_cursor")
    if not isinstance(obj, dict) or set(obj.keys()) != {"offset"}:
        raise ValidationProblem("invalid_cursor")
    offset = obj.get("offset")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValidationProblem("invalid_cursor")
    return offset


def _parse_timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _normalize_now(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc, microsecond=0)
    return value.astimezone(timezone.utc).replace(microsecond=0)


class PolicyService:
    def __init__(
        self,
        conn,
        *,
        settings: Settings | None = None,
        now: Callable[[], datetime] = utcnow,
        actor: str = "local-user",
        ollama_client: OllamaClient | None = None,
    ) -> None:
        self.conn = conn
        self.settings = settings or get_settings()
        self.repo = Repository(conn)
        self.now = now
        self.actor = actor
        self._ollama_client = ollama_client

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _now_dt(self) -> datetime:
        return _normalize_now(self.now())

    def _load_schemes(self) -> dict[SchemeId, Scheme]:
        return load_schemes(self.settings.schemes_dir)

    def _load_rules_map(self) -> dict[str, RuleEnvelope]:
        return load_rule_envelopes(self.settings.rules_dir)

    def _rules_for(self, scheme: SchemeId) -> list[RuleEnvelope]:
        return load_rules_for_scheme(scheme, self.settings.rules_dir)

    def _get_active_profile(self, profile_id: str) -> Profile:
        profile = self.repo.get_profile(profile_id)
        if profile is None or profile.deleted_at is not None:
            raise NotFound("profile_not_found")
        return profile

    def _get_profile_or_404(self, profile_id: str) -> Profile:
        return self._get_active_profile(profile_id)

    def _assert_scheme_writable(self, profile: Profile) -> Scheme:
        schemes = self._load_schemes()
        scheme = schemes.get(profile.scheme)
        if (
            scheme is None
            or scheme.status is SchemeStatus.closed
            or profile.scheme is SchemeId.SISFS
        ):
            raise SchemeClosed("scheme_closed")
        return scheme

    def _has_active_extraction(self, profile_id: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM jobs WHERE profile_id = ? AND kind = 'extract_note' "
            "AND status IN ('queued', 'running') LIMIT 1",
            (profile_id,),
        ).fetchone()
        return row is not None

    def _get_fact_or_404(self, profile_id: str, fact_id: str) -> Fact:
        fact = self.repo.get_fact(profile_id, fact_id)
        if fact is None:
            raise NotFound("fact_not_found")
        return fact

    def _page_expired(self, timestamp: str | None, now_dt: datetime) -> bool:
        if timestamp is None:
            return False
        return _parse_timestamp(timestamp) <= now_dt

    def _collect_citations(
        self,
        scheme: Scheme,
        rules: Sequence[RuleEnvelope],
        as_of: date,
    ) -> list[Any]:
        if as_of < scheme.effective_from or (
            scheme.valid_to is not None and as_of > scheme.valid_to
        ):
            raise StaleSource("scheme_outside_validity_window")
        verified_map = self.repo.verified_at_map()
        pages_cache: dict[tuple[str, str], list[str]] = {}
        citations = []
        for rule in rules:
            assert_not_stale(
                rule,
                as_of,
                verified_map,
                ttl_days=self.settings.source_ttl_days,
            )
            for ref in rule.policy_refs:
                key = (ref.doc_id, ref.doc_version)
                pages = pages_cache.get(key)
                if pages is None:
                    pages = self.repo.get_pages(ref.doc_id, ref.doc_version)
                    pages_cache[key] = pages
                if not pages:
                    raise StaleSource(f"rule={rule.id} reason=unverified_document")
                verified_at = verified_map.get(key)
                if verified_at is None:
                    raise StaleSource(f"rule={rule.id} reason=unverified_document")
                try:
                    citation = verify_policy_ref(
                        ref,
                        doc_id=ref.doc_id,
                        doc_version=ref.doc_version,
                        pages=pages,
                        verified_at=verified_at,
                        as_of=as_of,
                        ttl_days=self.settings.source_ttl_days,
                        rule_id=rule.id,
                        rule_version=rule.version,
                    )
                except (CitationMismatchError, ValueError) as exc:
                    raise StaleSource(
                        f"rule={rule.id} reason=citation_mismatch"
                    ) from exc
                citations.append(citation)
        return citations

    def _accepted_facts(self, profile_id: str) -> tuple[dict[str, Scalar], list[FactRef]]:
        facts = [
            f
            for f in self.repo.list_facts(profile_id)
            if f.status is FactStatus.accepted
        ]
        facts.sort(key=lambda f: (f.field_path, f.fact_id))
        typed: dict[str, Scalar] = {}
        refs: list[FactRef] = []
        for fact in facts:
            typed[fact.field_path] = fact.value
            refs.append(
                FactRef(
                    field_path=fact.field_path,
                    fact_id=fact.fact_id,
                    version=fact.version,
                    value_hash=fact_value_hash(fact.value),
                )
            )
        return typed, refs

    def _all_facts_for_etag(self, profile_id: str) -> list[Fact]:
        return self.repo.list_facts(profile_id)

    def _get_ollama_client(self) -> OllamaClient:
        if self._ollama_client is not None:
            return self._ollama_client
        return OllamaClient(
            self.settings.ollama_base_url,
            self.settings.ollama_model,
            health_timeout_s=self.settings.llm_health_timeout_s,
            extract_timeout_s=self.settings.llm_extract_timeout_s,
        )

    # ------------------------------------------------------------------
    # Read-only catalog
    # ------------------------------------------------------------------

    def list_schemes(self) -> list[Scheme]:
        schemes = self._load_schemes()
        return [schemes[key] for key in sorted(schemes, key=lambda s: s.value)]

    def list_rules(self) -> list[RuleEnvelope]:
        envelopes = self._load_rules_map()
        return [envelopes[key] for key in sorted(envelopes)]

    def list_documents(self) -> list[Document]:
        return self.repo.list_documents()

    def get_document(self, doc_id: str) -> Document:
        doc = self.repo.get_document(doc_id)
        if doc is None:
            raise NotFound("document_not_found")
        return doc

    # ------------------------------------------------------------------
    # Documents
    # ------------------------------------------------------------------

    def start_document_ingest(
        self,
        *,
        filename: str,
        content_type: str,
        data: bytes,
        meta: DocumentUploadMeta,
    ) -> JobRef:
        if not isinstance(meta, DocumentUploadMeta):
            try:
                meta = DocumentUploadMeta.model_validate(meta)
            except ValidationError as exc:
                raise ValidationProblem("invalid_document_meta") from exc
        else:
            try:
                meta = DocumentUploadMeta.model_validate(meta.model_dump())
            except ValidationError as exc:
                raise ValidationProblem("invalid_document_meta") from exc
        if len(data) > self.settings.max_upload_bytes:
            raise UploadRejected("upload_too_large", code="upload_too_large")
        try:
            pages = inspect_and_extract(
                data,
                filename=filename,
                content_type=content_type,
                max_upload_bytes=self.settings.max_upload_bytes,
            )
        except DocumentUploadRejected as exc:
            raise UploadRejected(exc.detail, code=exc.code) from exc

        mime = (content_type or "").split(";", 1)[0].strip().lower()
        doc_id = new_id("doc")
        docs_dir = Path(self.settings.data_dir) / "documents"
        docs_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(docs_dir, 0o700)
        except OSError:
            pass
        stored_path = docs_dir / f"{doc_id}.bin"
        fd = os.open(str(stored_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            try:
                os.chmod(stored_path, 0o600)
            except OSError:
                pass
        except Exception:
            try:
                stored_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise

        now_dt = self._now_dt()
        try:
            with transaction(self.conn):
                doc = ingest_extracted(
                    self.repo,
                    self.conn,
                    doc_id=doc_id,
                    meta=meta,
                    pages=pages,
                    stored_path=str(stored_path),
                    now=now_dt,
                    verified_at=None,
                    mime=mime or None,
                )
                append_event(
                    self.conn,
                    type="document.ingested",
                    actor=self.actor,
                    entity_refs={"doc_id": doc_id},
                    payload={
                        "doc_id": doc_id,
                        "doc_version": doc.current.doc_version,
                        "sha256": doc.current.sha256,
                    },
                    ts=now_dt,
                )
                job = Job(
                    job_id=new_id("job"),
                    kind="ingest_document",
                    status=JobStatus.succeeded,
                    error_code=None,
                    result_ref=doc_id,
                    profile_id=None,
                    created_at=now_dt,
                    updated_at=now_dt,
                    expires_at=None,
                )
                self.repo.insert_job(job)
        except BaseException:
            try:
                stored_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        return JobRef(job_id=job.job_id)

    def delete_document(self, doc_id: str, *, if_match: str | None) -> None:
        stored_path: str | None = None
        with transaction(self.conn):
            doc = self.repo.get_document(doc_id)
            if doc is None:
                raise NotFound("document_not_found")
            require_if_match(if_match, document_etag(doc))
            envelopes = self._load_rules_map()
            for rule in envelopes.values():
                if any(ref.doc_id == doc_id for ref in rule.policy_refs):
                    raise DocumentInUse("document_cited_by_rules")
            if self.repo.decisions_citing_doc(doc_id):
                raise DocumentInUse("document_cited_by_decisions")
            stored_path = doc.current.stored_path
            doc_version = doc.current.doc_version
            self.repo.delete_document(doc_id)
            append_event(
                self.conn,
                type="document.deleted",
                actor=self.actor,
                entity_refs={"doc_id": doc_id},
                payload={"doc_id": doc_id, "doc_version": doc_version},
                ts=self._now_dt(),
            )
        if stored_path:
            try:
                Path(stored_path).unlink(missing_ok=True)
            except OSError:
                pass

    # ------------------------------------------------------------------
    # Jobs
    # ------------------------------------------------------------------

    def get_job(self, job_id: str) -> Job:
        job = self.repo.get_job(job_id)
        if job is None or self._page_expired(job.expires_at, self._now_dt()):
            raise NotFound("job_not_found")
        return job

    # ------------------------------------------------------------------
    # Profiles / notes
    # ------------------------------------------------------------------

    def create_profile(self, req: ProfileCreate) -> Profile:
        if not isinstance(req, ProfileCreate):
            try:
                req = ProfileCreate.model_validate(req)
            except ValidationError as exc:
                raise ValidationProblem("invalid_profile") from exc
        now_dt = self._now_dt()
        with transaction(self.conn):
            existing = self.conn.execute(
                "SELECT profile_id FROM profiles WHERE synthetic_label = ? "
                "AND deleted_at IS NULL LIMIT 1",
                (req.synthetic_label,),
            ).fetchone()
            if existing is not None:
                raise ValidationProblem("duplicate_synthetic_label")
            profile = Profile(
                profile_id=new_id("prof"),
                synthetic_label=req.synthetic_label,
                scheme=req.scheme,
                state=req.state,
                as_of=req.as_of,
                version=1,
                created_at=now_dt,
                updated_at=now_dt,
                deleted_at=None,
            )
            self.repo.insert_profile(profile)
            self.repo.upsert_queue_item(
                profile.profile_id, QueueStatus.open, None, now_dt
            )
            append_event(
                self.conn,
                type="profile.created",
                actor=self.actor,
                entity_refs={"profile_id": profile.profile_id},
                payload={
                    "profile_id": profile.profile_id,
                    "scheme": str(req.scheme.value),
                },
                ts=now_dt,
            )
            return profile

    def get_profile(self, profile_id: str) -> Profile:
        return self._get_active_profile(profile_id)

    def delete_profile(self, profile_id: str, *, if_match: str | None) -> None:
        now_dt = self._now_dt()
        with transaction(self.conn):
            profile = self._get_active_profile(profile_id)
            require_if_match(if_match, profile_etag(profile))
            self.repo.delete_note(profile_id)
            self.repo.delete_facts(profile_id)
            self.repo.delete_jobs_for_profile(profile_id)
            self.repo.delete_queue_item(profile_id)
            self.repo.tombstone_profile(profile_id, now_dt)
            append_event(
                self.conn,
                type="profile.deleted",
                actor=self.actor,
                entity_refs={"profile_id": profile_id},
                payload={"profile_id": profile_id},
                ts=now_dt,
            )

    def get_note(self, profile_id: str) -> ApplicantNote | None:
        self._get_active_profile(profile_id)
        note = self.repo.get_note(profile_id)
        if note is None:
            return None
        if self._page_expired(note.retention_expires_at, self._now_dt()):
            return None
        return note

    def start_extraction(self, profile_id: str, req: ExtractRequest) -> JobRef:
        if not isinstance(req, ExtractRequest):
            try:
                req = ExtractRequest.model_validate(req)
            except ValidationError as exc:
                raise ValidationProblem("invalid_extract_request") from exc
        profile = self._get_active_profile(profile_id)
        scheme = self._assert_scheme_writable(profile)

        now_dt = self._now_dt()
        note_text: str | None = None
        if req.note:
            note_text = req.note
        else:
            stored = self.repo.get_note(profile_id)
            if stored is not None and not self._page_expired(
                stored.retention_expires_at, now_dt
            ):
                note_text = stored.text
        if not note_text:
            raise ValidationProblem("note_required")
        if len(note_text) > self.settings.max_note_chars:
            raise ValidationProblem("note_too_long")

        rules = self._rules_for(profile.scheme)
        self._collect_citations(scheme, rules, profile.as_of)

        try:
            client = self._get_ollama_client()
            status = client.preflight()
        except LlmUnavailableError as exc:
            raise ServiceUnavailable(
                "llm_unavailable", code="llm_unavailable"
            ) from exc
        except Exception as exc:
            raise ServiceUnavailable(
                "llm_unavailable", code="llm_unavailable"
            ) from exc
        if not (
            getattr(status, "reachable", False)
            and getattr(status, "model_present", False)
        ):
            raise ServiceUnavailable("llm_unavailable", code="llm_unavailable")
        if self._has_active_extraction(profile_id):
            raise Conflict("extraction_in_progress")

        retention_expires = now_dt + timedelta(days=self.settings.note_retention_days)
        job_id = new_id("job")
        with transaction(self.conn):
            self._get_active_profile(profile_id)
            if self._has_active_extraction(profile_id):
                raise Conflict("extraction_in_progress")
            note = ApplicantNote(
                profile_id=profile_id,
                text=note_text,
                note_hash=sha256_hex(note_text),
                created_at=now_dt,
                retention_expires_at=retention_expires,
            )
            self.repo.upsert_note(note)
            job = Job(
                job_id=job_id,
                kind="extract_note",
                status=JobStatus.queued,
                error_code=None,
                result_ref=None,
                profile_id=profile_id,
                created_at=now_dt,
                updated_at=now_dt,
                expires_at=retention_expires,
            )
            self.repo.insert_job(job)
        return JobRef(job_id=job_id)

    # ------------------------------------------------------------------
    # Facts
    # ------------------------------------------------------------------

    def list_facts(self, profile_id: str) -> list[Fact]:
        self._get_active_profile(profile_id)
        return self.repo.list_facts(profile_id)

    def get_fact(self, profile_id: str, fact_id: str) -> Fact:
        self._get_active_profile(profile_id)
        return self._get_fact_or_404(profile_id, fact_id)

    def add_manual_fact(
        self, profile_id: str, req: ManualFactCreate, *, if_match: str | None
    ) -> Fact:
        if not isinstance(req, ManualFactCreate):
            try:
                req = ManualFactCreate.model_validate(req)
            except ValidationError as exc:
                raise ValidationProblem("invalid_fact") from exc
        try:
            value = validate_fact_value(req.field_path, req.value)
        except ValueError as exc:
            raise ValidationProblem(str(exc)) from exc
        now_dt = self._now_dt()
        with transaction(self.conn):
            profile = self._get_active_profile(profile_id)
            self._assert_scheme_writable(profile)
            current_facts = self._all_facts_for_etag(profile_id)
            require_if_match(if_match, facts_etag(current_facts))
            active = self.repo.active_fact_for_field(profile_id, req.field_path)
            if active is not None:
                raise StaleCollection("active_fact_exists")
            fact = Fact(
                fact_id=new_id("fact"),
                profile_id=profile_id,
                field_path=req.field_path,
                value=value,
                provenance=Provenance.manual,
                method=None,
                model_version=None,
                status=FactStatus.accepted,
                version=1,
                supersedes_id=None,
                created_at=now_dt,
                updated_at=now_dt,
                reject_reason=None,
            )
            self.repo.insert_fact(fact)
            append_event(
                self.conn,
                type="fact.created",
                actor=self.actor,
                entity_refs={"fact_id": fact.fact_id, "profile_id": profile_id},
                payload={
                    "field_path": fact.field_path,
                    "fact_id": fact.fact_id,
                    "provenance": "manual",
                },
                ts=now_dt,
            )
            return fact

    def accept_fact(
        self,
        profile_id: str,
        fact_id: str,
        req: FactAccept,
        *,
        if_match: str | None,
    ) -> Fact:
        if not isinstance(req, FactAccept):
            try:
                req = FactAccept.model_validate(req)
            except ValidationError as exc:
                raise ValidationProblem("invalid_accept") from exc
        now_dt = self._now_dt()
        with transaction(self.conn):
            profile = self._get_active_profile(profile_id)
            self._assert_scheme_writable(profile)
            fact = self._get_fact_or_404(profile_id, fact_id)
            require_if_match(if_match, fact_etag(fact))
            if fact.status not in (FactStatus.proposed, FactStatus.accepted):
                raise StaleCollection("fact_not_active")
            if req.value is None:
                updated = Fact(
                    fact_id=fact.fact_id,
                    profile_id=fact.profile_id,
                    field_path=fact.field_path,
                    value=fact.value,
                    provenance=fact.provenance,
                    method=fact.method,
                    model_version=fact.model_version,
                    status=FactStatus.accepted,
                    version=fact.version + 1,
                    supersedes_id=fact.supersedes_id,
                    created_at=fact.created_at,
                    updated_at=now_dt,
                    reject_reason=None,
                )
                self.repo.update_fact(updated)
                append_event(
                    self.conn,
                    type="fact.accepted",
                    actor=self.actor,
                    entity_refs={"fact_id": updated.fact_id, "profile_id": profile_id},
                    payload={
                        "field_path": updated.field_path,
                        "fact_id": updated.fact_id,
                        "provenance": str(updated.provenance.value),
                    },
                    ts=now_dt,
                )
                return updated
            try:
                new_value = validate_fact_value(fact.field_path, req.value)
            except ValueError as exc:
                raise ValidationProblem(str(exc)) from exc
            superseded = Fact(
                fact_id=fact.fact_id,
                profile_id=fact.profile_id,
                field_path=fact.field_path,
                value=fact.value,
                provenance=fact.provenance,
                method=fact.method,
                model_version=fact.model_version,
                status=FactStatus.superseded,
                version=fact.version,
                supersedes_id=fact.supersedes_id,
                created_at=fact.created_at,
                updated_at=now_dt,
                reject_reason=fact.reject_reason,
            )
            new_fact = Fact(
                fact_id=new_id("fact"),
                profile_id=profile_id,
                field_path=fact.field_path,
                value=new_value,
                provenance=Provenance.manual,
                method="manual_edit",
                model_version=None,
                status=FactStatus.accepted,
                version=fact.version + 1,
                supersedes_id=fact.fact_id,
                created_at=now_dt,
                updated_at=now_dt,
                reject_reason=None,
            )
            self.repo.insert_fact(new_fact)
            self.repo.update_fact(superseded)
            append_event(
                self.conn,
                type="fact.edited",
                actor=self.actor,
                entity_refs={"fact_id": new_fact.fact_id, "profile_id": profile_id},
                payload={
                    "field_path": new_fact.field_path,
                    "fact_id": new_fact.fact_id,
                    "supersedes_id": fact.fact_id,
                },
                ts=now_dt,
            )
            return new_fact

    def reject_fact(
        self,
        profile_id: str,
        fact_id: str,
        req: FactReject,
        *,
        if_match: str | None,
    ) -> Fact:
        if not isinstance(req, FactReject):
            try:
                req = FactReject.model_validate(req)
            except ValidationError as exc:
                raise ValidationProblem("invalid_reject") from exc
        if not req.reason or len(req.reason) > 280:
            raise ValidationProblem("invalid_reason")
        now_dt = self._now_dt()
        with transaction(self.conn):
            profile = self._get_active_profile(profile_id)
            self._assert_scheme_writable(profile)
            fact = self._get_fact_or_404(profile_id, fact_id)
            require_if_match(if_match, fact_etag(fact))
            if fact.status not in (FactStatus.proposed, FactStatus.accepted):
                raise StaleCollection("fact_not_active")
            rejected = Fact(
                fact_id=fact.fact_id,
                profile_id=fact.profile_id,
                field_path=fact.field_path,
                value=fact.value,
                provenance=fact.provenance,
                method=fact.method,
                model_version=fact.model_version,
                status=FactStatus.rejected,
                version=fact.version + 1,
                supersedes_id=fact.supersedes_id,
                created_at=fact.created_at,
                updated_at=now_dt,
                reject_reason=req.reason,
            )
            self.repo.update_fact(rejected)
            append_event(
                self.conn,
                type="fact.rejected",
                actor=self.actor,
                entity_refs={"fact_id": rejected.fact_id, "profile_id": profile_id},
                payload={
                    "field_path": rejected.field_path,
                    "fact_id": rejected.fact_id,
                },
                ts=now_dt,
            )
            return rejected

    # ------------------------------------------------------------------
    # Decisions / previews
    # ------------------------------------------------------------------

    def preview_decision(
        self, profile_id: str, *, as_of: date | None = None
    ) -> PreviewResult:
        profile = self._get_active_profile(profile_id)
        effective_as_of = as_of or profile.as_of
        schemes = self._load_schemes()
        scheme = schemes.get(profile.scheme)
        if (
            scheme is None
            or scheme.status is SchemeStatus.closed
            or profile.scheme is SchemeId.SISFS
        ):
            return PreviewResult(
                profile_id=profile_id,
                scheme=profile.scheme,
                as_of=effective_as_of,
                scheme_closed=True,
                stale=False,
                outcome=None,
                rule_results=[],
                input_facts=[],
                missing_paths=[],
                policy_citations=[],
            )
        rules = self._rules_for(profile.scheme)
        try:
            citations = self._collect_citations(scheme, rules, effective_as_of)
        except (StaleSource, DomainError):
            return PreviewResult(
                profile_id=profile_id,
                scheme=profile.scheme,
                as_of=effective_as_of,
                scheme_closed=False,
                stale=True,
                outcome=None,
                rule_results=[],
                input_facts=[],
                missing_paths=[],
                policy_citations=[],
            )
        typed_facts, input_facts = self._accepted_facts(profile_id)
        evaluation = decide(rules, typed_facts)
        return PreviewResult(
            profile_id=profile_id,
            scheme=profile.scheme,
            as_of=effective_as_of,
            scheme_closed=False,
            stale=False,
            outcome=evaluation.outcome,
            rule_results=evaluation.rule_results,
            input_facts=input_facts,
            missing_paths=evaluation.eligibility_missing_paths,
            policy_citations=citations,
        )

    def create_decision(
        self,
        profile_id: str,
        *,
        idempotency_key: str | None,
        req: DecisionCreate | None = None,
    ) -> DecisionPayload:
        if req is None:
            req = DecisionCreate()
        elif not isinstance(req, DecisionCreate):
            try:
                req = DecisionCreate.model_validate(req)
            except ValidationError as exc:
                raise ValidationProblem("invalid_decision_request") from exc
        scope = f"POST /api/v1/profiles/{profile_id}/decisions"
        now_dt = self._now_dt()
        with transaction(self.conn):
            profile = self._get_active_profile(profile_id)
            schemes = self._load_schemes()
            scheme = schemes.get(profile.scheme)
            if (
                scheme is None
                or scheme.status is SchemeStatus.closed
                or profile.scheme is SchemeId.SISFS
            ):
                raise SchemeClosed("scheme_closed")
            if not idempotency_key or not isinstance(idempotency_key, str):
                raise ValidationProblem("idempotency_key_required")
            effective_as_of = req.as_of or profile.as_of
            request_hash = sha256_hex(
                canonical_json(
                    {
                        "profile_id": profile_id,
                        "as_of": effective_as_of.isoformat(),
                    }
                )
            )
            record = self.repo.get_idempotency(scope, idempotency_key)
            if record is not None:
                if _parse_timestamp(record.expires_at) > now_dt:
                    if record.request_hash != request_hash:
                        raise IdempotencyMismatch("idempotency_key_mismatch")
                    return DecisionPayload.model_validate_json(record.response_json)
                self.conn.execute(
                    "DELETE FROM idempotency_keys WHERE scope = ? AND key = ?",
                    (scope, idempotency_key),
                )

            rules = self._rules_for(profile.scheme)
            citations = self._collect_citations(scheme, rules, effective_as_of)
            typed_facts, input_facts = self._accepted_facts(profile_id)
            evaluation = decide(rules, typed_facts)
            input_facts_hash = sha256_hex(
                canonical_json(
                    [ref.model_dump(mode="json") for ref in input_facts]
                )
            )
            decision_id = new_id("dec")
            payload = DecisionPayload(
                decision_id=decision_id,
                profile_id=profile_id,
                scheme=profile.scheme,
                as_of=effective_as_of,
                engine_version=ENGINE_VERSION,
                rule_versions={rule.id: rule.version for rule in rules},
                outcome=evaluation.outcome,
                rule_results=evaluation.rule_results,
                input_facts=input_facts,
                input_facts_hash=input_facts_hash,
                missing_paths=evaluation.eligibility_missing_paths,
                policy_citations=citations,
                disclaimer=DISCLAIMER,
                disclaimer_version=DISCLAIMER_VERSION,
                parent_decision_id=None,
                origin="evaluation",
                created_at=now_dt,
            )
            payload_dump = payload.model_dump(mode="json")
            payload_json = canonical_json(payload_dump)
            payload_hash = decision_payload_hash(payload_dump)
            self.repo.insert_decision(
                payload,
                payload_json=payload_json,
                payload_hash=payload_hash,
                idempotency_key=idempotency_key,
            )
            append_event(
                self.conn,
                type="decision.created",
                actor=self.actor,
                entity_refs={
                    "decision_id": decision_id,
                    "profile_id": profile_id,
                },
                payload={
                    "decision_id": decision_id,
                    "outcome": str(payload.outcome.value),
                    "origin": "evaluation",
                },
                decision_payload_hash=payload_hash,
                ts=now_dt,
            )
            self.repo.upsert_queue_item(
                profile_id, QueueStatus.in_review, decision_id, now_dt
            )
            self.repo.insert_idempotency(
                IdempotencyRecord(
                    scope=scope,
                    key=idempotency_key,
                    request_hash=request_hash,
                    status_code=201,
                    response_json=payload_json,
                    resource_id=decision_id,
                    created_at=now_dt,
                    expires_at=now_dt + timedelta(hours=24),
                )
            )
            return payload

    def get_decision(self, decision_id: str) -> DecisionPayload:
        decision = self.repo.get_decision(decision_id)
        if decision is None:
            raise NotFound("decision_not_found")
        return decision

    def get_decision_audit(self, decision_id: str) -> DecisionAuditView:
        record = self.repo.get_decision_record(decision_id)
        if record is None:
            raise NotFound("decision_not_found")
        _payload, payload_hash = record
        events = self.repo.list_audit_events()
        chain = verify_chain(self.conn)
        overrides = self.repo.list_overrides(decision_id)
        return DecisionAuditView(
            decision_id=decision_id,
            decision_payload_hash=payload_hash,
            events=events,
            chain=chain,
            overrides=overrides,
            audit_limitation=AUDIT_LIMITATION,
        )

    # ------------------------------------------------------------------
    # Overrides
    # ------------------------------------------------------------------

    def create_override(
        self,
        decision_id: str,
        *,
        idempotency_key: str | None,
        req: OverrideCreate,
    ) -> OverrideResult:
        if not isinstance(req, OverrideCreate):
            try:
                req = OverrideCreate.model_validate(req)
            except ValidationError as exc:
                raise ValidationProblem("invalid_override") from exc
        scope = f"POST /api/v1/decisions/{decision_id}/overrides"
        request_hash = sha256_hex(canonical_json(req.model_dump(mode="json")))
        now_dt = self._now_dt()
        with transaction(self.conn):
            base = self.repo.get_decision(decision_id)
            if base is None:
                raise NotFound("decision_not_found")
            if req.action is OverrideAction.set_outcome:
                if req.outcome is None:
                    raise ValidationProblem("outcome_required")
            else:
                if req.outcome is not None:
                    raise ValidationProblem("outcome_forbidden")
            if not req.reason or len(req.reason) > 280:
                raise ValidationProblem("invalid_reason")
            if not idempotency_key or not isinstance(idempotency_key, str):
                raise ValidationProblem("idempotency_key_required")

            record = self.repo.get_idempotency(scope, idempotency_key)
            if record is not None:
                if _parse_timestamp(record.expires_at) > now_dt:
                    if record.request_hash != request_hash:
                        raise IdempotencyMismatch("idempotency_key_mismatch")
                    return OverrideResult.model_validate_json(record.response_json)
                self.conn.execute(
                    "DELETE FROM idempotency_keys WHERE scope = ? AND key = ?",
                    (scope, idempotency_key),
                )

            override_id = new_id("ovr")
            linked_payload: DecisionPayload | None = None
            linked_decision_id: str | None = None

            if req.action is OverrideAction.set_outcome:
                if self.repo.has_set_outcome(decision_id):
                    raise Conflict("set_outcome_already_recorded")
                assert req.outcome is not None
                new_decision_id = new_id("dec")
                linked_payload = DecisionPayload(
                    decision_id=new_decision_id,
                    profile_id=base.profile_id,
                    scheme=base.scheme,
                    as_of=base.as_of,
                    engine_version=base.engine_version,
                    rule_versions=dict(base.rule_versions),
                    outcome=req.outcome,
                    rule_results=list(base.rule_results),
                    input_facts=list(base.input_facts),
                    input_facts_hash=base.input_facts_hash,
                    missing_paths=list(base.missing_paths),
                    policy_citations=list(base.policy_citations),
                    disclaimer=base.disclaimer,
                    disclaimer_version=base.disclaimer_version,
                    parent_decision_id=base.decision_id,
                    origin="override",
                    created_at=now_dt,
                )
                linked_dump = linked_payload.model_dump(mode="json")
                linked_json = canonical_json(linked_dump)
                linked_hash = decision_payload_hash(linked_dump)
                self.repo.insert_decision(
                    linked_payload,
                    payload_json=linked_json,
                    payload_hash=linked_hash,
                    idempotency_key=idempotency_key,
                )
                append_event(
                    self.conn,
                    type="decision.created",
                    actor=self.actor,
                    entity_refs={
                        "decision_id": new_decision_id,
                        "profile_id": base.profile_id,
                    },
                    payload={
                        "decision_id": new_decision_id,
                        "outcome": str(req.outcome.value),
                        "origin": "override",
                        "parent_decision_id": decision_id,
                    },
                    decision_payload_hash=linked_hash,
                    ts=now_dt,
                )
                linked_decision_id = new_decision_id

            override = Override(
                override_id=override_id,
                decision_id=decision_id,
                actor=self.actor,
                reason=req.reason,
                action=req.action,
                linked_decision_id=linked_decision_id,
                created_at=now_dt,
            )
            self.repo.insert_override(override)
            append_event(
                self.conn,
                type="override.created",
                actor=self.actor,
                entity_refs={
                    "override_id": override_id,
                    "decision_id": decision_id,
                },
                payload={
                    "override_id": override_id,
                    "decision_id": decision_id,
                    "action": str(req.action.value),
                    **(
                        {"linked_decision_id": linked_decision_id}
                        if linked_decision_id is not None
                        else {}
                    ),
                },
                ts=now_dt,
            )
            queue_status = (
                QueueStatus.resolved
                if req.action is OverrideAction.confirm
                else QueueStatus.in_review
            )
            queue_decision_id = (
                linked_decision_id
                if linked_decision_id is not None
                else decision_id
            )
            self.repo.upsert_queue_item(
                base.profile_id, queue_status, queue_decision_id, now_dt
            )
            result = OverrideResult(
                override=override, linked_decision=linked_payload
            )
            result_dump = result.model_dump(mode="json")
            self.repo.insert_idempotency(
                IdempotencyRecord(
                    scope=scope,
                    key=idempotency_key,
                    request_hash=request_hash,
                    status_code=201,
                    response_json=canonical_json(result_dump),
                    resource_id=override_id,
                    created_at=now_dt,
                    expires_at=now_dt + timedelta(hours=24),
                )
            )
            return result

    # ------------------------------------------------------------------
    # Review queue
    # ------------------------------------------------------------------

    def list_review_queue(
        self,
        *,
        status: str = "all",
        cursor: str | None = None,
        limit: int = 20,
    ) -> Any:
        from app.domain.models import ReviewQueuePage

        if not isinstance(status, str) or status not in (
            "all",
            "open",
            "in_review",
            "resolved",
        ):
            raise ValidationProblem("invalid_status")
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or limit < 1
            or limit > 100
        ):
            raise ValidationProblem("invalid_limit")
        offset = 0
        if cursor is not None and cursor != "":
            offset = _decode_cursor(cursor)
        items, total = self.repo.list_queue_items(status, offset, limit)
        next_offset = offset + len(items)
        next_cursor = _encode_cursor(next_offset) if next_offset < total else None
        return ReviewQueuePage(items=items, next_cursor=next_cursor)

    # ------------------------------------------------------------------
    # Retention
    # ------------------------------------------------------------------

    def purge_expired(self) -> dict[str, int]:
        now_dt = self._now_dt()
        with transaction(self.conn):
            return self.repo.delete_expired(now_dt)


__all__ = [
    "PolicyService",
    "build_rule_views",
    "document_etag",
    "etag_for",
    "etag_matches",
    "fact_etag",
    "facts_etag",
    "new_id",
    "profile_etag",
    "require_if_match",
]
