"""Domain models, canonical helpers, and constants for polyDae (contract §0, §2)."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator

# ---------------------------------------------------------------------------
# Constants (§0)
# ---------------------------------------------------------------------------

DISCLAIMER = (
    "Decision support only — not legal, financial, or official eligibility advice, "
    "and not a government determination. Scheme rules change; verify with the "
    "official authority before applying."
)
DISCLAIMER_VERSION = "2026-12-23"
ENGINE_VERSION = "0.1"
AUDIT_LIMITATION = (
    "detects local row edits unless the chain is recomputed; no external anchor; "
    "not tamper-proof against local root"
)
GENESIS_PREV_HASH = "0" * 64
EDUCATION_RANK = {
    "none": 0,
    "class_8": 1,
    "class_10": 2,
    "class_12": 3,
    "graduate": 4,
}


def estimate_tokens(text: str) -> int:
    return len(text.split())


# ---------------------------------------------------------------------------
# Determinism / canonical helpers (§0)
# ---------------------------------------------------------------------------

def decimal_str(d: Decimal) -> str:
    """Canonical decimal string; reject non-finite or >2 decimal places."""
    if not isinstance(d, Decimal):
        d = Decimal(str(d))
    if not d.is_finite():
        raise ValueError("invalid_decimal")
    normalized = d.normalize()
    if normalized.as_tuple().exponent < -2:
        raise ValueError("invalid_decimal")
    return format(normalized, "f")


def _jsonable(obj: object) -> object:
    if isinstance(obj, Decimal):
        return decimal_str(obj)
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    return obj


def canonical_json(obj: object) -> str:
    return json.dumps(
        _jsonable(obj),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def sha256_hex(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def fact_value_hash(value: object) -> str:
    return "sha256:" + sha256_hex(canonical_json(value))


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def format_timestamp(value: datetime | str) -> str:
    """Format a datetime (or ISO string) as UTC YYYY-MM-DDTHH:MM:SSZ."""
    if isinstance(value, str):
        s = value.strip()
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("invalid_timestamp") from exc
    elif isinstance(value, datetime):
        dt = value
    else:
        raise ValueError("invalid_timestamp")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


UtcTimestamp = Annotated[str, BeforeValidator(format_timestamp)]


# ---------------------------------------------------------------------------
# Enums (§2)
# ---------------------------------------------------------------------------

class SchemeId(StrEnum):
    PMEGP = "PMEGP"
    SUI = "SUI"
    SISFS = "SISFS"


class SchemeStatus(StrEnum):
    active = "active"
    closed = "closed"


class EntityType(StrEnum):
    individual = "individual"
    non_individual = "non_individual"


class ApplicantCategory(StrEnum):
    woman = "woman"
    sc_st = "sc_st"
    general = "general"


class Sector(StrEnum):
    manufacturing = "manufacturing"
    service = "service"
    trading = "trading"


class ProjectType(StrEnum):
    new = "new"
    expansion = "expansion"
    upgrade = "upgrade"


class EducationLevel(StrEnum):
    none = "none"
    class_8 = "class_8"
    class_10 = "class_10"
    class_12 = "class_12"
    graduate = "graduate"


class Provenance(StrEnum):
    llm = "llm"
    manual = "manual"
    oracle = "oracle"


class FactStatus(StrEnum):
    proposed = "proposed"
    accepted = "accepted"
    rejected = "rejected"
    superseded = "superseded"


class DecisionOutcome(StrEnum):
    eligible = "eligible"
    ineligible = "ineligible"
    needs_review = "needs_review"


class OverrideAction(StrEnum):
    confirm = "confirm"
    request_review = "request_review"
    set_outcome = "set_outcome"


class JobStatus(StrEnum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"


class QueueStatus(StrEnum):
    open = "open"
    in_review = "in_review"
    resolved = "resolved"


class RuleEffect(StrEnum):
    eligibility = "eligibility"
    informational = "informational"


class Tri(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    UNKNOWN = "unknown"


Scalar = bool | int | str | Decimal

# ---------------------------------------------------------------------------
# Fact field specification and canonical FACT_FIELDS (§2)
# ---------------------------------------------------------------------------

class FactFieldSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    field_path: str
    value_type: Literal["enum", "integer", "decimal", "boolean", "date", "string"]
    unit: str | None = None
    enum: tuple[str, ...] | None = None
    min_value: Decimal | None = None
    max_value: Decimal | None = None
    pii_class: Literal["none", "low", "sensitive", "high"]


FACT_FIELDS: dict[str, FactFieldSpec] = {
    "age": FactFieldSpec(
        field_path="age", value_type="integer", unit="years",
        min_value=Decimal("0"), max_value=Decimal("120"), pii_class="low",
    ),
    "applicant_category": FactFieldSpec(
        field_path="applicant_category", value_type="enum",
        enum=("woman", "sc_st", "general"), pii_class="sensitive",
    ),
    "entity_type": FactFieldSpec(
        field_path="entity_type", value_type="enum",
        enum=("individual", "non_individual"), pii_class="none",
    ),
    "qualifying_promoter_control_pct": FactFieldSpec(
        field_path="qualifying_promoter_control_pct", value_type="decimal", unit="percent",
        min_value=Decimal("0"), max_value=Decimal("100"), pii_class="sensitive",
    ),
    "sector": FactFieldSpec(
        field_path="sector", value_type="enum",
        enum=("manufacturing", "service", "trading"), pii_class="none",
    ),
    "project_type": FactFieldSpec(
        field_path="project_type", value_type="enum",
        enum=("new", "expansion", "upgrade"), pii_class="none",
    ),
    "project_cost_inr": FactFieldSpec(
        field_path="project_cost_inr", value_type="integer", unit="INR",
        min_value=Decimal("0"), max_value=Decimal("1000000000000"), pii_class="sensitive",
    ),
    "education_level": FactFieldSpec(
        field_path="education_level", value_type="enum",
        enum=("none", "class_8", "class_10", "class_12", "graduate"), pii_class="low",
    ),
    "family_availed_pmegp": FactFieldSpec(
        field_path="family_availed_pmegp", value_type="boolean", pii_class="low",
    ),
    "udyam_registered": FactFieldSpec(
        field_path="udyam_registered", value_type="boolean", pii_class="none",
    ),
    "activity_on_negative_list": FactFieldSpec(
        field_path="activity_on_negative_list", value_type="boolean", pii_class="sensitive",
    ),
    "pmegp_judgement_clear": FactFieldSpec(
        field_path="pmegp_judgement_clear", value_type="boolean", pii_class="sensitive",
    ),
    "first_time_venture": FactFieldSpec(
        field_path="first_time_venture", value_type="boolean", pii_class="none",
    ),
    "defaulted_to_bank": FactFieldSpec(
        field_path="defaulted_to_bank", value_type="boolean", pii_class="sensitive",
    ),
    "loan_amount_inr": FactFieldSpec(
        field_path="loan_amount_inr", value_type="integer", unit="INR",
        min_value=Decimal("0"), max_value=Decimal("1000000000000"), pii_class="sensitive",
    ),
    "own_contribution_pct": FactFieldSpec(
        field_path="own_contribution_pct", value_type="decimal", unit="percent",
        min_value=Decimal("0"), max_value=Decimal("100"), pii_class="sensitive",
    ),
}


# ---------------------------------------------------------------------------
# Fact value validation / coercion (§2)
# ---------------------------------------------------------------------------

def _parse_decimal(value: object) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError("invalid_type")
    if isinstance(value, Decimal):
        d = value
    elif isinstance(value, int):
        d = Decimal(value)
    elif isinstance(value, str):
        s = value.strip()
        if not s:
            raise ValueError("invalid_type")
        try:
            d = Decimal(s)
        except InvalidOperation as exc:
            raise ValueError("invalid_type") from exc
    else:
        raise ValueError("invalid_type")
    if not d.is_finite():
        raise ValueError("invalid_decimal")
    return d


def validate_fact_value(field_path: str, value: object) -> Scalar:
    spec = FACT_FIELDS.get(field_path)
    if spec is None:
        raise ValueError("invalid_field")

    vt = spec.value_type
    out: Scalar

    if vt == "boolean":
        if not isinstance(value, bool):
            raise ValueError("invalid_type")
        out = value
    elif vt == "integer":
        if isinstance(value, bool) or isinstance(value, float):
            raise ValueError("invalid_type")
        if isinstance(value, int):
            out = value
        elif isinstance(value, Decimal):
            if not value.is_finite():
                raise ValueError("invalid_decimal")
            if value != value.to_integral_value():
                raise ValueError("invalid_type")
            out = int(value)
        elif isinstance(value, str):
            s = value.strip()
            if not re.fullmatch(r"[+-]?[0-9]+", s):
                raise ValueError("invalid_type")
            out = int(s)
        else:
            raise ValueError("invalid_type")
    elif vt == "decimal":
        d = _parse_decimal(value)
        if d.as_tuple().exponent < -2:
            raise ValueError("invalid_decimal")
        try:
            decimal_str(d)
        except ValueError:
            raise
        out = d
    elif vt == "enum":
        if not isinstance(value, str):
            raise ValueError("invalid_type")
        if spec.enum is not None and value not in spec.enum:
            raise ValueError("invalid_enum")
        out = value
    elif vt == "date":
        if not isinstance(value, str):
            raise ValueError("invalid_type")
        try:
            date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("invalid_type") from exc
        out = value
    else:  # string
        if not isinstance(value, str):
            raise ValueError("invalid_type")
        out = value

    if isinstance(out, Decimal):
        numeric: Decimal | None = out
    elif isinstance(out, bool):
        numeric = None
    elif isinstance(out, int):
        numeric = Decimal(out)
    else:
        numeric = None

    if numeric is not None:
        if spec.min_value is not None and numeric < spec.min_value:
            raise ValueError("out_of_range")
        if spec.max_value is not None and numeric > spec.max_value:
            raise ValueError("out_of_range")

    return out


def coerce_form_value(field_path: str, raw: str) -> Scalar:
    spec = FACT_FIELDS.get(field_path)
    if spec is None:
        raise ValueError("invalid_field")
    if not isinstance(raw, str):
        raise ValueError("invalid_type")
    s = raw.strip()
    vt = spec.value_type
    if vt == "boolean":
        if s == "true":
            return validate_fact_value(field_path, True)
        if s == "false":
            return validate_fact_value(field_path, False)
        raise ValueError("invalid_type")
    if vt == "integer":
        if not re.fullmatch(r"[+-]?[0-9]+", s):
            raise ValueError("invalid_type")
        return validate_fact_value(field_path, int(s))
    if vt == "decimal":
        if not re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", s):
            raise ValueError("invalid_type")
        return validate_fact_value(field_path, s)
    if vt == "enum":
        return validate_fact_value(field_path, s)
    return validate_fact_value(field_path, s)


# ---------------------------------------------------------------------------
# Common validation helpers
# ---------------------------------------------------------------------------

def _validate_source_url(value: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError("invalid_source_url")
    if any(ch.isspace() or ord(ch) < 0x20 for ch in value):
        raise ValueError("invalid_source_url")
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("invalid_source_url")
    return value


class DomainModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


# ---------------------------------------------------------------------------
# Core domain models (§2)
# ---------------------------------------------------------------------------

class Fact(DomainModel):
    fact_id: str
    profile_id: str
    field_path: str
    value: Scalar
    provenance: Provenance
    method: str | None = None
    model_version: str | None = None
    status: FactStatus
    version: int
    supersedes_id: str | None = None
    created_at: UtcTimestamp
    updated_at: UtcTimestamp
    reject_reason: str | None = None

    @model_validator(mode="after")
    def _check_value(self) -> "Fact":
        self.value = validate_fact_value(self.field_path, self.value)
        return self


class FactRef(DomainModel):
    field_path: str
    fact_id: str
    version: int
    value_hash: str


class FactCollection(DomainModel):
    items: list[Fact]


class PolicyRef(DomainModel):
    doc_id: str
    doc_version: str
    page: int
    paragraph: str
    start_char: int
    end_char: int
    quote_hash: str


class PolicyCitation(PolicyRef):
    rule_id: str
    rule_version: str
    verified_at: date


class RuleResult(DomainModel):
    rule_id: str
    rule_version: str
    effect: RuleEffect
    status: Tri
    used_fields: list[str]
    missing_paths: list[str]
    informational: str | None = None


class EvaluationResult(DomainModel):
    outcome: DecisionOutcome
    rule_results: list[RuleResult]
    eligibility_missing_paths: list[str]


class RuleView(DomainModel):
    rule_id: str
    rule_version: str
    effect: RuleEffect
    status: Tri | None = None
    used_fields: list[str]
    missing_paths: list[str]
    informational: str | None = None
    policy_citations: list[PolicyCitation]


class Scheme(DomainModel):
    scheme: SchemeId
    name: str
    status: SchemeStatus
    effective_from: date
    valid_to: date | None = None
    source_urls: list[str]
    as_of: date


class DocumentVersion(DomainModel):
    doc_version: str
    doc_id: str
    sha256: str
    mime: str
    stored_path: str
    page_count: int
    char_count: int
    retrieved_at: UtcTimestamp
    verified_at: date | None = None
    sanitized_at: date | None = None
    created_at: UtcTimestamp


class Document(DomainModel):
    doc_id: str
    title: str
    source_url: str
    license: str
    as_of: date
    manifest_id: str | None = None
    created_at: UtcTimestamp
    current: DocumentVersion

    @field_validator("source_url")
    @classmethod
    def _source_url(cls, v: str) -> str:
        return _validate_source_url(v)


class Profile(DomainModel):
    profile_id: str
    synthetic_label: str = Field(pattern=r"^(SYN-[A-Z0-9-]{1,30}|\[deleted\])$")
    scheme: SchemeId
    state: str = Field(pattern=r"^[A-Z]{2}$")
    as_of: date
    version: int
    created_at: UtcTimestamp
    updated_at: UtcTimestamp
    deleted_at: UtcTimestamp | None = None


class ApplicantNote(DomainModel):
    profile_id: str
    text: str
    note_hash: str
    created_at: UtcTimestamp
    retention_expires_at: UtcTimestamp


class Job(DomainModel):
    job_id: str
    kind: Literal["ingest_document", "extract_note"]
    status: JobStatus
    error_code: str | None = None
    result_ref: str | None = None
    profile_id: str | None = None
    created_at: UtcTimestamp
    updated_at: UtcTimestamp
    expires_at: UtcTimestamp | None = None


class ExtractedPage(DomainModel):
    page: int
    text: str


class TextChunk(DomainModel):
    page: int
    section: str | None = None
    start_char: int
    end_char: int
    token_count: int
    text: str
    text_hash: str


class IdempotencyRecord(DomainModel):
    scope: str
    key: str
    request_hash: str
    status_code: int
    response_json: str
    resource_id: str | None = None
    created_at: UtcTimestamp
    expires_at: UtcTimestamp


# ---------------------------------------------------------------------------
# Decision / audit / view models (§2)
# ---------------------------------------------------------------------------

class DecisionPayload(DomainModel):
    decision_id: str
    profile_id: str
    scheme: SchemeId
    as_of: date
    engine_version: str
    rule_versions: dict[str, str]
    outcome: DecisionOutcome
    rule_results: list[RuleResult]
    input_facts: list[FactRef]
    input_facts_hash: str
    missing_paths: list[str]
    policy_citations: list[PolicyCitation]
    disclaimer: str
    disclaimer_version: str
    parent_decision_id: str | None = None
    origin: Literal["evaluation", "override"]
    created_at: UtcTimestamp


class PreviewResult(DomainModel):
    profile_id: str
    scheme: SchemeId
    as_of: date
    scheme_closed: bool
    stale: bool
    outcome: DecisionOutcome | None = None
    rule_results: list[RuleResult]
    input_facts: list[FactRef]
    missing_paths: list[str]
    policy_citations: list[PolicyCitation]


class Override(DomainModel):
    override_id: str
    decision_id: str
    actor: str
    reason: str
    action: OverrideAction
    linked_decision_id: str | None = None
    created_at: UtcTimestamp


class OverrideResult(DomainModel):
    override: Override
    linked_decision: DecisionPayload | None = None


class AuditEvent(DomainModel):
    seq: int
    ts: UtcTimestamp
    type: str
    actor: str
    entity_refs: dict[str, str]
    payload: dict[str, object]
    prev_hash: str
    event_hash: str
    decision_payload_hash: str | None = None


class ChainStatus(DomainModel):
    ok: bool
    checked: int
    first_bad_seq: int | None = None
    reason: str | None = None


class DecisionAuditView(DomainModel):
    decision_id: str
    decision_payload_hash: str
    events: list[AuditEvent]
    chain: ChainStatus
    overrides: list[Override]
    audit_limitation: str


class ReviewQueueItemView(DomainModel):
    profile_id: str
    synthetic_label: str
    scheme: SchemeId
    state: str
    status: QueueStatus
    decision_id: str | None = None
    outcome: DecisionOutcome | None = None
    created_at: UtcTimestamp
    updated_at: UtcTimestamp


class ReviewQueuePage(DomainModel):
    items: list[ReviewQueueItemView]
    next_cursor: str | None = None


class JobRef(DomainModel):
    job_id: str


class InitReport(DomainModel):
    db_path: str
    recovered: bool
    quarantine_dir: str | None = None


class DbHealth(DomainModel):
    ok: bool
    latency_ms: float
    error_code: str | None = None


class LlmHealth(DomainModel):
    ok: bool
    base_url: str
    model: str
    mode: Literal["gpu", "cpu", "unknown"]
    latency_ms: float
    error_code: str | None = None


class HealthComponents(DomainModel):
    db: DbHealth
    llm: LlmHealth


class HealthPins(DomainModel):
    app_version: str
    engine_version: str
    rule_set_version: str | None = None
    ollama_version_pin: str | None = None
    model_digest_pin: str | None = None
    disclaimer_version: str


class HealthResponse(DomainModel):
    status: Literal["ok", "degraded"]
    components: HealthComponents
    pins: HealthPins


# ---------------------------------------------------------------------------
# Request models (§2)
# ---------------------------------------------------------------------------

class ProfileCreate(DomainModel):
    synthetic_label: str = Field(
        min_length=1, max_length=40, pattern=r"^SYN-[A-Z0-9-]{1,30}$"
    )
    scheme: SchemeId
    state: str = Field(pattern=r"^[A-Z]{2}$")
    as_of: date


class ExtractRequest(DomainModel):
    note: str | None = None


class ManualFactCreate(DomainModel):
    field_path: str
    value: Scalar
    note: str | None = None

    @model_validator(mode="after")
    def _check_value(self) -> "ManualFactCreate":
        if self.value is not None:
            self.value = validate_fact_value(self.field_path, self.value)
        return self


class FactAccept(DomainModel):
    value: Scalar | None = None


class FactReject(DomainModel):
    reason: str = Field(min_length=1, max_length=280)


class DecisionCreate(DomainModel):
    as_of: date | None = None


class OverrideCreate(DomainModel):
    action: OverrideAction
    reason: str = Field(min_length=1, max_length=280)
    outcome: DecisionOutcome | None = None


class DocumentUploadMeta(DomainModel):
    title: str = Field(min_length=1, max_length=300)
    source_url: str
    license: str = Field(min_length=1, max_length=200)
    as_of: date

    @field_validator("source_url")
    @classmethod
    def _source_url(cls, v: str) -> str:
        return _validate_source_url(v)
