"""Typed domain errors mapped to RFC 9457 problem responses (contract §2, §5)."""

from __future__ import annotations


class DomainError(Exception):
    """Base error carrying sanitized HTTP problem details."""

    status: int = 500
    code: str = "internal_error"
    title: str = "Internal Server Error"

    def __init__(
        self,
        detail: str,
        instance: str | None = None,
        *,
        status: int | None = None,
        code: str | None = None,
        title: str | None = None,
    ) -> None:
        self.detail = str(detail)
        self.instance = instance
        if status is not None:
            self.status = status
        if code is not None:
            self.code = code
        if title is not None:
            self.title = title
        super().__init__(self.detail)


class NotFound(DomainError):
    status = 404
    code = "not_found"
    title = "Not Found"

    def __init__(self, detail: str, instance: str | None = None) -> None:
        super().__init__(detail, instance)


class ValidationProblem(DomainError):
    status = 422
    code = "validation_error"
    title = "Validation Error"

    def __init__(self, detail: str, instance: str | None = None) -> None:
        super().__init__(detail, instance)


class EtagMismatch(DomainError):
    status = 412
    code = "etag_mismatch"
    title = "Precondition Failed"

    def __init__(self, detail: str, instance: str | None = None) -> None:
        super().__init__(detail, instance)


class StaleCollection(DomainError):
    status = 409
    code = "stale_collection"
    title = "Stale Collection"

    def __init__(self, detail: str, instance: str | None = None) -> None:
        super().__init__(detail, instance)


class SchemeClosed(DomainError):
    status = 409
    code = "scheme_closed"
    title = "Scheme Closed"

    def __init__(self, detail: str, instance: str | None = None) -> None:
        super().__init__(detail, instance)


class StaleSource(DomainError):
    status = 422
    code = "stale_source"
    title = "Stale Source"

    def __init__(self, detail: str, instance: str | None = None) -> None:
        super().__init__(detail, instance)


class DocumentInUse(DomainError):
    status = 409
    code = "document_in_use"
    title = "Document In Use"

    def __init__(self, detail: str, instance: str | None = None) -> None:
        super().__init__(detail, instance)


class IdempotencyMismatch(DomainError):
    status = 409
    code = "idempotency_mismatch"
    title = "Idempotency Mismatch"

    def __init__(self, detail: str, instance: str | None = None) -> None:
        super().__init__(detail, instance)


class Conflict(DomainError):
    status = 409
    code = "conflict"
    title = "Conflict"

    def __init__(self, detail: str, instance: str | None = None) -> None:
        super().__init__(detail, instance)


_SERVICE_CODES = {"llm_unavailable", "db_unavailable"}


class ServiceUnavailable(DomainError):
    status = 503
    code = "llm_unavailable"
    title = "Service Unavailable"

    def __init__(
        self,
        detail: str,
        instance: str | None = None,
        code: str | None = None,
        *,
        status: int | None = None,
    ) -> None:
        resolved = code or "llm_unavailable"
        if resolved not in _SERVICE_CODES:
            resolved = "llm_unavailable"
        self.status = status if status is not None else 503
        self.code = resolved
        self.title = "Service Unavailable"
        super().__init__(detail, instance, status=self.status, code=self.code, title=self.title)


_UPLOAD_CODES = {
    "upload_too_large": (413, "Payload Too Large"),
    "unsupported_media_type": (415, "Unsupported Media Type"),
    "invalid_pdf": (422, "Invalid PDF"),
}


class UploadRejected(DomainError):
    code = "upload_too_large"

    def __init__(
        self,
        detail: str,
        instance: str | None = None,
        code: str | None = None,
        *,
        status: int | None = None,
        title: str | None = None,
    ) -> None:
        resolved = code if code in _UPLOAD_CODES else "upload_too_large"
        default_status, default_title = _UPLOAD_CODES[resolved]
        self.status = status if status is not None else default_status
        self.code = resolved
        self.title = title if title is not None else default_title
        super().__init__(detail, instance, status=self.status, code=self.code, title=self.title)


class CsrfFailed(DomainError):
    status = 403
    code = "csrf_failed"
    title = "Forbidden"

    def __init__(self, detail: str, instance: str | None = None) -> None:
        super().__init__(detail, instance)


class InvalidHost(DomainError):
    status = 400
    code = "invalid_host"
    title = "Bad Request"

    def __init__(self, detail: str, instance: str | None = None) -> None:
        super().__init__(detail, instance)
