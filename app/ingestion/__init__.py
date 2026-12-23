"""Ingestion package exports (contract §5)."""

from app.ingestion.chunker import chunk_pages
from app.ingestion.pdf import DocumentUploadRejected, inspect_and_extract
from app.ingestion.pipeline import ingest_extracted
from app.ingestion.retrieval import ChunkHit, search_chunks
from app.ingestion.verify import CitationMismatchError, verify_policy_ref
from app.domain.models import ExtractedPage, TextChunk

__all__ = [
    "ChunkHit",
    "CitationMismatchError",
    "DocumentUploadRejected",
    "ExtractedPage",
    "TextChunk",
    "chunk_pages",
    "ingest_extracted",
    "inspect_and_extract",
    "search_chunks",
    "verify_policy_ref",
]
