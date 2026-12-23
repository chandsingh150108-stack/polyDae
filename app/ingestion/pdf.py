"""PDF and text upload inspection/extraction (contract §5)."""

from __future__ import annotations

import io
import time
from typing import Any

from pypdf import PdfReader
from pypdf.generic import ArrayObject, IndirectObject

from app.domain.models import ExtractedPage

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_PAGES = 200
MAX_TEXT_CHARS = 1_000_000
PARSE_TIMEOUT_S = 30.0


class DocumentUploadRejected(Exception):
    def __init__(self, status: int, code: str, detail: str) -> None:
        self.status = status
        self.code = code
        self.detail = detail
        super().__init__(detail)


def _normalize_text(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _resolve(obj: Any) -> Any:
    if isinstance(obj, IndirectObject):
        try:
            return obj.get_object()
        except Exception:
            return None
    return obj


def _scan_pdf_objects(root: Any) -> tuple[bool, bool]:
    """Return (has_active_content, has_embedded_files) for reachable objects."""
    active = False
    embedded = False
    seen: set[int] = set()
    active_names = {
        "/javascript",
        "/js",
        "/launch",
        "/openaction",
        "/aa",
        "/submitform",
        "/importdata",
        "/gotoe",
        "/uri",
    }
    embedded_names = {"/embeddedfiles", "/embeddedfile", "/filespec"}

    def visit(obj: Any, depth: int) -> None:
        nonlocal active, embedded
        if active or embedded or depth > 120 or len(seen) > 20000:
            return
        resolved = _resolve(obj)
        if resolved is None:
            return
        oid = id(resolved)
        if oid in seen:
            return
        seen.add(oid)

        if isinstance(resolved, dict):
            for key, value in resolved.items():
                key_l = str(key).lower()
                if key_l in active_names:
                    active = True
                    return
                if key_l in embedded_names:
                    embedded = True
                    return
                resolved_value = _resolve(value)
                if isinstance(resolved_value, str) and not isinstance(resolved_value, bytes):
                    value_l = str(resolved_value).lower()
                    if value_l in active_names:
                        active = True
                        return
                    if value_l in embedded_names:
                        embedded = True
                        return
                visit(resolved_value, depth + 1)
                if active or embedded:
                    return
        elif isinstance(resolved, (list, tuple, ArrayObject)):
            for item in resolved:
                visit(item, depth + 1)
                if active or embedded:
                    return

    visit(root, 0)
    return active, embedded


def _inspect_pdf(data: bytes) -> list[ExtractedPage]:
    started = time.monotonic()

    def check_timeout() -> None:
        if time.monotonic() - started > PARSE_TIMEOUT_S:
            raise DocumentUploadRejected(422, "invalid_pdf", "parse_timeout")

    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
    except Exception as exc:
        raise DocumentUploadRejected(422, "invalid_pdf", "malformed") from exc

    check_timeout()

    try:
        if bool(getattr(reader, "is_encrypted", False)):
            raise DocumentUploadRejected(422, "invalid_pdf", "encrypted_pdf")
    except DocumentUploadRejected:
        raise
    except Exception as exc:
        raise DocumentUploadRejected(422, "invalid_pdf", "malformed") from exc

    # Structural and byte-level active content / embedded-file screening.
    # Fail closed: inability to inspect reachable objects rejects the upload.
    try:
        active, embedded = _scan_pdf_objects(reader.trailer)
    except Exception as exc:
        raise DocumentUploadRejected(422, "invalid_pdf", "malformed") from exc
    raw_lower = data.lower()
    if (not active) and any(
        token in raw_lower
        for token in (
            b"/javascript",
            b"/js",
            b"/launch",
            b"/openaction",
            b"/aa",
            b"/submitform",
            b"/importdata",
            b"/gotoe",
            b"/uri",
        )
    ):
        active = True
    if (not embedded) and any(
        token in raw_lower
        for token in (b"/embeddedfile", b"/filespec")
    ):
        embedded = True
    if active:
        raise DocumentUploadRejected(422, "invalid_pdf", "active_content")
    if embedded:
        raise DocumentUploadRejected(422, "invalid_pdf", "embedded_files")

    check_timeout()

    try:
        page_count = len(reader.pages)
    except Exception as exc:
        raise DocumentUploadRejected(422, "invalid_pdf", "malformed") from exc
    if page_count <= 0:
        raise DocumentUploadRejected(422, "invalid_pdf", "malformed")
    if page_count > MAX_PAGES:
        raise DocumentUploadRejected(422, "invalid_pdf", "page_limit")

    pages: list[ExtractedPage] = []
    total_chars = 0
    for index in range(page_count):
        check_timeout()
        try:
            page_obj = reader.pages[index]
            extracted = page_obj.extract_text() or ""
        except Exception as exc:
            raise DocumentUploadRejected(422, "invalid_pdf", "malformed") from exc
        text = _normalize_text(str(extracted))
        total_chars += len(text)
        if total_chars > MAX_TEXT_CHARS:
            raise DocumentUploadRejected(422, "invalid_pdf", "text_limit")
        pages.append(ExtractedPage(page=index + 1, text=text))

    check_timeout()
    return pages


def _inspect_text(data: bytes) -> list[ExtractedPage]:
    if b"\x00" in data:
        raise DocumentUploadRejected(415, "unsupported_media_type", "invalid_text")
    try:
        decoded = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise DocumentUploadRejected(415, "unsupported_media_type", "invalid_text") from exc
    text = _normalize_text(decoded)
    page_texts = text.split("\f")
    total_chars = sum(len(part) for part in page_texts)
    if total_chars > MAX_TEXT_CHARS:
        raise DocumentUploadRejected(422, "invalid_pdf", "text_limit")
    return [
        ExtractedPage(page=index + 1, text=part)
        for index, part in enumerate(page_texts)
    ]


def inspect_and_extract(
    data: bytes,
    *,
    filename: str,
    content_type: str,
    max_upload_bytes: int | None = None,
) -> list[ExtractedPage]:
    """Validate upload bytes and return normalized 1-based pages."""
    limit = (
        MAX_UPLOAD_BYTES
        if max_upload_bytes is None
        else max(0, int(max_upload_bytes))
    )
    if len(data) > limit:
        raise DocumentUploadRejected(413, "upload_too_large", "upload_too_large")
    mime = (content_type or "").split(";", 1)[0].strip().lower()
    if mime == "application/pdf":
        if not data.startswith(b"%PDF-"):
            raise DocumentUploadRejected(
                415, "unsupported_media_type", "magic_mismatch"
            )
        return _inspect_pdf(data)
    if mime == "text/plain":
        return _inspect_text(data)
    raise DocumentUploadRejected(415, "unsupported_media_type", "unsupported_media_type")


__all__ = [
    "DocumentUploadRejected",
    "MAX_PAGES",
    "MAX_TEXT_CHARS",
    "MAX_UPLOAD_BYTES",
    "PARSE_TIMEOUT_S",
    "inspect_and_extract",
]
