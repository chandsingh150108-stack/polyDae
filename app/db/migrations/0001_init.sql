-- polyDae v0.1 initial schema (contract §4)

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    doc_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    source_url TEXT NOT NULL,
    license TEXT NOT NULL,
    as_of TEXT NOT NULL,
    manifest_id TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS document_versions (
    doc_version TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    sha256 TEXT NOT NULL,
    mime TEXT NOT NULL,
    stored_path TEXT NOT NULL,
    page_count INTEGER NOT NULL,
    char_count INTEGER NOT NULL,
    retrieved_at TEXT NOT NULL,
    verified_at TEXT,
    sanitized_at TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(doc_id, doc_version)
);

CREATE TABLE IF NOT EXISTS doc_pages (
    doc_id TEXT NOT NULL,
    doc_version TEXT NOT NULL REFERENCES document_versions(doc_version) ON DELETE CASCADE,
    page INTEGER NOT NULL,
    text TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    PRIMARY KEY (doc_id, doc_version, page)
);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL,
    doc_version TEXT NOT NULL REFERENCES document_versions(doc_version) ON DELETE CASCADE,
    page INTEGER NOT NULL,
    section TEXT,
    start_char INTEGER NOT NULL,
    end_char INTEGER NOT NULL,
    token_count INTEGER NOT NULL,
    text TEXT NOT NULL,
    text_hash TEXT NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    text,
    chunk_id UNINDEXED,
    doc_id UNINDEXED,
    doc_version UNINDEXED,
    tokenize='unicode61'
);

CREATE TABLE IF NOT EXISTS profiles (
    profile_id TEXT PRIMARY KEY,
    synthetic_label TEXT NOT NULL,
    scheme TEXT NOT NULL,
    state TEXT NOT NULL CHECK(length(state)=2),
    as_of TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT
);

CREATE TABLE IF NOT EXISTS notes (
    profile_id TEXT PRIMARY KEY REFERENCES profiles(profile_id) ON DELETE CASCADE,
    text TEXT NOT NULL,
    note_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    retention_expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS facts (
    fact_id TEXT PRIMARY KEY,
    profile_id TEXT NOT NULL REFERENCES profiles(profile_id) ON DELETE CASCADE,
    field_path TEXT NOT NULL,
    value_json TEXT NOT NULL,
    provenance TEXT NOT NULL CHECK(provenance IN ('llm','manual','oracle')),
    method TEXT,
    model_version TEXT,
    status TEXT NOT NULL CHECK(status IN ('proposed','accepted','rejected','superseded')),
    version INTEGER NOT NULL,
    supersedes_id TEXT REFERENCES facts(fact_id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    reject_reason TEXT
);

CREATE TABLE IF NOT EXISTS decisions (
    decision_id TEXT PRIMARY KEY,
    profile_id TEXT NOT NULL REFERENCES profiles(profile_id) ON DELETE RESTRICT,
    scheme TEXT NOT NULL,
    as_of TEXT NOT NULL,
    engine_version TEXT NOT NULL,
    rule_versions_json TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK(outcome IN ('eligible','ineligible','needs_review')),
    rule_results_json TEXT NOT NULL,
    input_facts_json TEXT NOT NULL,
    input_facts_hash TEXT NOT NULL,
    missing_paths_json TEXT NOT NULL,
    policy_citations_json TEXT NOT NULL,
    disclaimer_version TEXT NOT NULL,
    parent_decision_id TEXT REFERENCES decisions(decision_id),
    origin TEXT NOT NULL CHECK(origin IN ('evaluation','override')),
    decision_payload_json TEXT NOT NULL,
    decision_payload_hash TEXT NOT NULL,
    idempotency_key TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS overrides (
    override_id TEXT PRIMARY KEY,
    decision_id TEXT NOT NULL REFERENCES decisions(decision_id) ON DELETE RESTRICT,
    actor TEXT NOT NULL,
    reason TEXT NOT NULL CHECK(length(reason)>0),
    action TEXT NOT NULL CHECK(action IN ('confirm','request_review','set_outcome')),
    linked_decision_id TEXT REFERENCES decisions(decision_id),
    created_at TEXT NOT NULL,
    idempotency_key TEXT,
    CHECK((action='set_outcome') = (linked_decision_id IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS review_queue_items (
    profile_id TEXT PRIMARY KEY REFERENCES profiles(profile_id) ON DELETE CASCADE,
    decision_id TEXT REFERENCES decisions(decision_id),
    status TEXT NOT NULL CHECK(status IN ('open','in_review','resolved')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('ingest_document','extract_note')),
    status TEXT NOT NULL CHECK(status IN ('queued','running','succeeded','failed')),
    error_code TEXT,
    result_ref TEXT,
    profile_id TEXT REFERENCES profiles(profile_id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    expires_at TEXT
);

CREATE TABLE IF NOT EXISTS idempotency_keys (
    scope TEXT NOT NULL,
    key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    status_code INTEGER NOT NULL,
    response_json TEXT NOT NULL,
    resource_id TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    PRIMARY KEY (scope, key)
);

CREATE TABLE IF NOT EXISTS audit_events (
    seq INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    type TEXT NOT NULL CHECK(type IN (
        'document.ingested','document.deleted','profile.created','profile.deleted',
        'fact.created','fact.accepted','fact.edited','fact.rejected',
        'decision.created','override.created'
    )),
    actor TEXT NOT NULL,
    entity_refs_json TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    event_hash TEXT NOT NULL UNIQUE,
    decision_payload_hash TEXT
);

-- Immutability triggers: decisions, audit_events, overrides reject UPDATE/DELETE.
CREATE TRIGGER IF NOT EXISTS decisions_no_update
BEFORE UPDATE ON decisions
BEGIN
    SELECT RAISE(ABORT, 'immutable:decisions');
END;

CREATE TRIGGER IF NOT EXISTS decisions_no_delete
BEFORE DELETE ON decisions
BEGIN
    SELECT RAISE(ABORT, 'immutable:decisions');
END;

CREATE TRIGGER IF NOT EXISTS audit_events_no_update
BEFORE UPDATE ON audit_events
BEGIN
    SELECT RAISE(ABORT, 'immutable:audit_events');
END;

CREATE TRIGGER IF NOT EXISTS audit_events_no_delete
BEFORE DELETE ON audit_events
BEGIN
    SELECT RAISE(ABORT, 'immutable:audit_events');
END;

CREATE TRIGGER IF NOT EXISTS overrides_no_update
BEFORE UPDATE ON overrides
BEGIN
    SELECT RAISE(ABORT, 'immutable:overrides');
END;

CREATE TRIGGER IF NOT EXISTS overrides_no_delete
BEFORE DELETE ON overrides
BEGIN
    SELECT RAISE(ABORT, 'immutable:overrides');
END;

CREATE INDEX IF NOT EXISTS idx_facts_profile_status ON facts(profile_id, status);
CREATE INDEX IF NOT EXISTS idx_chunks_doc_version ON chunks(doc_id, doc_version);
CREATE INDEX IF NOT EXISTS idx_decisions_profile_created ON decisions(profile_id, created_at);
CREATE INDEX IF NOT EXISTS idx_review_queue_status_created ON review_queue_items(status, created_at, profile_id);
