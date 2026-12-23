"""Extraction package exports (contract §5)."""

from app.extraction.client import LlmStatus, LlmUnavailableError, OllamaClient
from app.extraction.normalize import ExtractionError, ProposedFact, normalize_note
from app.extraction.prompt import SYSTEM_PROMPT, build_json_schema, build_messages

__all__ = [
    "ExtractionError",
    "LlmStatus",
    "LlmUnavailableError",
    "OllamaClient",
    "ProposedFact",
    "SYSTEM_PROMPT",
    "build_json_schema",
    "build_messages",
    "normalize_note",
]
