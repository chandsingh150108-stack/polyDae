"""Verbatim policy citation verification (contract §5)."""

from __future__ import annotations

from datetime import date
from typing import Sequence

from app.domain.models import PolicyCitation, PolicyRef, sha256_hex


class CitationMismatchError(ValueError):
    """Raised when a policy reference does not match stored document pages."""


def verify_policy_ref(
    ref: PolicyRef,
    *,
    doc_id: str,
    doc_version: str,
    pages: Sequence[str],
    verified_at: date | None,
    as_of: date,
    ttl_days: int = 90,
    rule_id: str = "",
    rule_version: str = "",
) -> PolicyCitation:
    if ref.doc_id != doc_id:
        raise CitationMismatchError("doc_id_mismatch")
    if ref.doc_version != doc_version:
        raise CitationMismatchError("doc_version_mismatch")
    if ref.page < 1 or ref.page > len(pages):
        raise CitationMismatchError("page_out_of_range")
    page_text = pages[ref.page - 1]
    if (
        isinstance(ref.start_char, bool)
        or isinstance(ref.end_char, bool)
        or ref.start_char < 0
        or ref.end_char <= ref.start_char
        or ref.end_char > len(page_text)
    ):
        raise CitationMismatchError("invalid_offsets")
    if page_text[ref.start_char:ref.end_char] != ref.paragraph:
        raise CitationMismatchError("paragraph_mismatch")
    expected_hash = "sha256:" + sha256_hex(ref.paragraph)
    if ref.quote_hash != expected_hash:
        raise CitationMismatchError("quote_hash_mismatch")
    if verified_at is None:
        raise CitationMismatchError("unverified_document")
    if verified_at > as_of:
        raise CitationMismatchError("verified_after_as_of")
    if (as_of - verified_at).days > ttl_days:
        raise CitationMismatchError("source_ttl_expired")
    if not rule_id:
        rule_id = str(getattr(ref, "rule_id", "") or "")
    if not rule_version:
        rule_version = str(getattr(ref, "rule_version", "") or "")
    return PolicyCitation(
        doc_id=ref.doc_id,
        doc_version=ref.doc_version,
        page=ref.page,
        paragraph=ref.paragraph,
        start_char=ref.start_char,
        end_char=ref.end_char,
        quote_hash=ref.quote_hash,
        rule_id=rule_id,
        rule_version=rule_version,
        verified_at=verified_at,
    )


__all__ = ["CitationMismatchError", "verify_policy_ref"]
