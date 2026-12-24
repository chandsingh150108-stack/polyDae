"""Shared fixtures for independent QA / e2e / security regression tests."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.audit.chain import append_event
from app.config import Settings
from app.db.connection import connect, transaction
from app.db.repository import Repository
from app.domain.models import DocumentUploadMeta
from app.extraction.client import LlmStatus, OllamaClient
from app.ingestion import ingest_extracted, inspect_and_extract
from app.main import create_app
from app.services.policy import PolicyService

REPO_ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "http://127.0.0.1:8000"
CSRF_TOKEN = "qa-test-csrf-token"
SEED_TIME = datetime(2026, 12, 23, 0, 0, 0, tzinfo=timezone.utc)


def build_settings(tmp_path: Path, **overrides: Any) -> Settings:
    """Build isolated settings; never points at the repository ./data directory."""
    values: dict[str, Any] = dict(
        data_dir=tmp_path / "data",
        db_path=tmp_path / "data" / "polydae.sqlite3",
        rules_dir=REPO_ROOT / "rules",
        schemes_dir=REPO_ROOT / "schemes",
        templates_dir=REPO_ROOT / "web" / "templates",
        static_dir=REPO_ROOT / "web" / "static",
        allowed_hosts=["127.0.0.1:8000"],
        csrf_token=CSRF_TOKEN,
        llm_health_timeout_s=0.05,
        llm_extract_timeout_s=1.0,
    )
    values.update(overrides)
    return Settings(**values)


def seed_demo_documents(settings: Settings) -> None:
    """Ingest the curated demo fixtures into an isolated test database."""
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
                    now=SEED_TIME,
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
                    ts=SEED_TIME,
                )
    finally:
        conn.close()


@pytest.fixture
def tmp_settings(tmp_path: Path) -> Settings:
    return build_settings(tmp_path)


@pytest.fixture
def app_client(tmp_settings: Settings):
    app = create_app(tmp_settings)
    with TestClient(
        app, base_url=BASE_URL, raise_server_exceptions=False
    ) as client:
        seed_demo_documents(tmp_settings)
        yield client


@pytest.fixture
def seeded_service(tmp_settings: Settings):
    from scripts.seed import run_seed

    run_seed(tmp_settings)
    conn = connect(Path(tmp_settings.db_path))
    try:
        yield PolicyService(conn, settings=tmp_settings)
    finally:
        conn.close()


class FakeOllama:
    """Deterministic stand-in for OllamaClient without any network access."""

    def __init__(self) -> None:
        self.preflight_status = LlmStatus(
            reachable=True,
            model_present=True,
            model="qwen2.5:1.5b",
            mode="cpu",
            ollama_version="0.1.0",
        )
        self.responses: list[object] = []
        self.chat_calls: list[tuple[list[dict[str, str]], dict[str, object]]] = []

    def queue(self, *responses: object) -> None:
        self.responses.extend(responses)


@pytest.fixture
def fake_ollama(monkeypatch: pytest.MonkeyPatch) -> FakeOllama:
    fake = FakeOllama()
    monkeypatch.setattr(
        OllamaClient, "preflight", lambda self: fake.preflight_status
    )

    def _chat_json(
        self: OllamaClient,
        messages: list[dict[str, str]],
        schema: dict[str, object],
    ) -> str:
        fake.chat_calls.append((messages, schema))
        if not fake.responses:
            raise AssertionError("unexpected Ollama chat_json call")
        item = fake.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return str(item)

    monkeypatch.setattr(OllamaClient, "chat_json", _chat_json)
    return fake
