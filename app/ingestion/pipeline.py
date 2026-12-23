"""Policy document ingestion pipeline (contract §5)."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Sequence

from app.db.repository import Repository
from app.domain.models import (
    Document,
    DocumentUploadMeta,
    DocumentVersion,
    ExtractedPage,
    canonical_json,
    sha256_hex,
)
from app.ingestion.chunker import chunk_pages


def _normalize_pages(pages: Sequence[ExtractedPage]) -> list[ExtractedPage]:
    if not pages:
        raise ValueError("empty_pages")
    ordered = sorted(pages, key=lambda p: p.page)
    seen: set[int] = set()
    normalized: list[ExtractedPage] = []
    for index, page in enumerate(ordered, start=1):
        if isinstance(page.page, bool) or not isinstance(page.page, int):
            raise ValueError("invalid_pages")
        if page.page != index or page.page in seen:
            raise ValueError("invalid_pages")
        seen.add(page.page)
        text = page.text.replace("\r\n", "\n").replace("\r", "\n")
        normalized.append(ExtractedPage(page=page.page, text=text))
    return normalized


def ingest_extracted(
    repo: Repository,
    conn,
    *,
    doc_id: str,
    meta: DocumentUploadMeta,
    pages: Sequence[ExtractedPage],
    stored_path: str,
    now: datetime,
    verified_at: date | None,
    mime: str | None = None,
    manifest_id: str | None = None,
) -> Document:
    """Validate pages, chunk, and insert document/version/pages/chunks/FTS."""
    if not isinstance(meta, DocumentUploadMeta):
        meta = DocumentUploadMeta.model_validate(meta)
    normalized = _normalize_pages(pages)
    try:
        raw_bytes = Path(stored_path).read_bytes()
    except OSError:
        raw_bytes = "\f".join(p.text for p in normalized).encode("utf-8")
    sha256 = sha256_hex(raw_bytes)
    doc_version = "sha256:" + sha256
    chunks = chunk_pages(normalized)
    resolved_mime = mime or (
        "application/pdf" if str(stored_path).lower().endswith(".pdf") else "text/plain"
    )
    version = DocumentVersion(
        doc_version=doc_version,
        doc_id=doc_id,
        sha256=sha256,
        mime=resolved_mime,
        stored_path=str(stored_path),
        page_count=len(normalized),
        char_count=sum(len(p.text) for p in normalized),
        retrieved_at=now,
        verified_at=verified_at,
        sanitized_at=None,
        created_at=now,
    )
    document = Document(
        doc_id=doc_id,
        title=meta.title,
        source_url=meta.source_url,
        license=meta.license,
        as_of=meta.as_of,
        manifest_id=manifest_id,
        created_at=now,
        current=version,
    )
    repo.insert_document(document)
    repo.insert_version(doc_id, version, normalized, chunks)
    return document


__all__ = ["ingest_extracted"]
