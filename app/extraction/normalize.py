"""Strict normalization of Ollama JSON output into proposed facts (contract §5)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal

from app.domain.models import FACT_FIELDS, Scalar, canonical_json, validate_fact_value
from app.extraction.client import LlmUnavailableError, OllamaClient
from app.extraction.prompt import SYSTEM_PROMPT, build_json_schema, build_messages


class ExtractionError(Exception):
    def __init__(self, code: Literal["llm_unavailable", "llm_invalid_output"]) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class ProposedFact:
    field_path: str
    value: Scalar


def _validate_payload(content: str) -> tuple[dict[str, Scalar] | None, str | None]:
    try:
        parsed: Any = json.loads(content)
    except (TypeError, ValueError):
        return None, "json_parse_error"
    if not isinstance(parsed, dict):
        return None, "invalid_root"
    if set(parsed.keys()) != {"fields"}:
        return None, "invalid_root_keys"
    raw_fields = parsed.get("fields")
    if not isinstance(raw_fields, dict):
        return None, "invalid_fields"
    validated: dict[str, Scalar] = {}
    for key, raw_value in raw_fields.items():
        if not isinstance(key, str) or key not in FACT_FIELDS:
            return None, "unknown_field"
        try:
            value = validate_fact_value(key, raw_value)
        except ValueError:
            return None, "invalid_value"
        validated[key] = value
    return validated, None


def _repair_messages(error_summary: str) -> list[dict[str, str]]:
    schema_text = canonical_json(build_json_schema())
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                "The previous response was invalid (error: "
                f"{error_summary}). Return only a JSON object matching this "
                "schema exactly, with no extra keys and no citations:\n"
                f"{schema_text}"
            ),
        },
    ]


def normalize_note(
    note: str, client: OllamaClient, *, max_repairs: int = 1
) -> list[ProposedFact]:
    if max_repairs < 0:
        max_repairs = 0
    schema = build_json_schema()
    try:
        messages = build_messages(note)
        content = client.chat_json(messages, schema)
    except LlmUnavailableError as exc:
        raise ExtractionError("llm_unavailable") from exc
    except ValueError as exc:
        raise ExtractionError("llm_invalid_output") from exc

    for attempt in range(max_repairs + 1):
        validated, error_summary = _validate_payload(content)
        if validated is not None:
            return [
                ProposedFact(field_path=name, value=validated[name])
                for name in FACT_FIELDS
                if name in validated
            ]
        if attempt >= max_repairs:
            break
        try:
            content = client.chat_json(
                _repair_messages(error_summary or "invalid_output"), schema
            )
        except LlmUnavailableError as exc:
            raise ExtractionError("llm_unavailable") from exc
        except ValueError as exc:
            raise ExtractionError("llm_invalid_output") from exc
    raise ExtractionError("llm_invalid_output")


__all__ = ["ExtractionError", "ProposedFact", "normalize_note"]
