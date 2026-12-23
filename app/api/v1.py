"""JSON API routes under /api/v1 (contract §6)."""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Header, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError

from app.config import Settings
from app.db.connection import get_db
from app.domain.errors import ValidationProblem
from app.domain.models import (
    DecisionCreate,
    DocumentUploadMeta,
    ExtractRequest,
    FactAccept,
    FactReject,
    ManualFactCreate,
    OverrideCreate,
    ProfileCreate,
)
from app.services.health import check_health
from app.services.policy import (
    PolicyService,
    document_etag,
    etag_for,
    etag_matches,
    fact_etag,
    facts_etag,
    profile_etag,
)

router = APIRouter(prefix="/api/v1")


async def db_conn(request: Request):
    gen = get_db(request)
    try:
        conn = next(gen)
        yield conn
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def _get_service(request: Request, conn: sqlite3.Connection) -> PolicyService:
    state = request.app.state
    client = getattr(state, "ollama_client", None)
    default = getattr(state, "_default_ollama_client", None)
    injected = client if client is not None and client is not default else None
    return PolicyService(
        conn,
        settings=state.settings,
        ollama_client=injected,
    )


def _json(
    content: Any,
    *,
    status_code: int = 200,
    etag: str | None = None,
    location: str | None = None,
) -> JSONResponse:
    headers: dict[str, str] = {}
    if etag is not None:
        headers["ETag"] = etag
    if location is not None:
        headers["Location"] = location
    return JSONResponse(content=content, status_code=status_code, headers=headers)


def _not_modified(etag: str) -> Response:
    return Response(status_code=304, headers={"ETag": etag})


def _public_document_dump(doc: Any) -> dict[str, Any]:
    payload = doc.model_dump(mode="json")
    current = payload.get("current")
    if isinstance(current, dict):
        current.pop("stored_path", None)
    return payload


_SAFE_VALIDATION_CODES = {
    "invalid_field",
    "invalid_type",
    "invalid_enum",
    "out_of_range",
    "invalid_decimal",
    "invalid_source_url",
    "invalid_timestamp",
}


def _validation_detail(exc: ValidationError) -> str:
    try:
        for err in exc.errors():
            msg = str(err.get("msg", ""))
            prefix = "Value error, "
            if msg.startswith(prefix):
                code = msg[len(prefix):].strip()
                if code in _SAFE_VALIDATION_CODES:
                    return code
    except Exception:
        pass
    return "invalid_request"


async def _read_model(request: Request, model_cls, *, optional: bool = False):
    raw = await request.body()
    if not raw or not raw.strip():
        if optional:
            return None
        raise ValidationProblem("invalid_request")
    try:
        return model_cls.model_validate_json(raw)
    except ValidationError as exc:
        raise ValidationProblem(_validation_detail(exc)) from exc
    except ValueError as exc:
        raise ValidationProblem("invalid_request") from exc


def _parse_meta(title: str, source_url: str, license_text: str, as_of_text: str) -> DocumentUploadMeta:
    try:
        as_of = date.fromisoformat(str(as_of_text))
    except ValueError as exc:
        raise ValidationProblem("invalid_as_of") from exc
    try:
        return DocumentUploadMeta(
            title=title,
            source_url=source_url,
            license=license_text,
            as_of=as_of,
        )
    except ValidationError as exc:
        detail = _validation_detail(exc)
        raise ValidationProblem(
            detail if detail != "invalid_request" else "invalid_document_meta"
        ) from exc


@router.get("/health")
async def health(request: Request) -> JSONResponse:
    settings: Settings = request.app.state.settings
    payload = check_health(settings)
    return _json(payload.model_dump(mode="json"))


@router.get("/schemes")
async def list_schemes(
    request: Request, conn: sqlite3.Connection = Depends(db_conn)
) -> JSONResponse:
    service = _get_service(request, conn)
    items = [s.model_dump(mode="json") for s in service.list_schemes()]
    return _json({"items": items})


@router.get("/rules")
async def list_rules(
    request: Request, conn: sqlite3.Connection = Depends(db_conn)
) -> JSONResponse:
    service = _get_service(request, conn)
    items = [
        r.model_dump(mode="json", by_alias=True) for r in service.list_rules()
    ]
    return _json({"items": items})


@router.post("/documents", status_code=202)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    title: str = Form(...),
    source_url: str = Form(...),
    license: str = Form(...),
    as_of: str = Form(...),
    conn: sqlite3.Connection = Depends(db_conn),
) -> JSONResponse:
    meta = _parse_meta(title, source_url, license, as_of)
    settings: Settings = request.app.state.settings
    read_limit = max(0, int(settings.max_upload_bytes)) + 1
    data = await file.read(read_limit)
    filename = file.filename or "upload"
    content_type = file.content_type or ""
    try:
        await file.close()
    except Exception:
        pass
    service = _get_service(request, conn)
    ref = service.start_document_ingest(
        filename=filename,
        content_type=content_type,
        data=data,
        meta=meta,
    )
    return _json({"job_id": ref.job_id}, status_code=202)


@router.get("/documents")
async def list_documents(
    request: Request,
    if_none_match: str | None = Header(default=None, alias="If-None-Match"),
    conn: sqlite3.Connection = Depends(db_conn),
) -> Response:
    service = _get_service(request, conn)
    docs = service.list_documents()
    dumps = [_public_document_dump(d) for d in docs]
    etag = etag_for([d.model_dump(mode="json") for d in docs])
    if etag_matches(if_none_match, etag):
        return _not_modified(etag)
    return _json({"items": dumps}, etag=etag)


@router.get("/documents/{doc_id}")
async def get_document(
    doc_id: str,
    request: Request,
    if_none_match: str | None = Header(default=None, alias="If-None-Match"),
    conn: sqlite3.Connection = Depends(db_conn),
) -> Response:
    service = _get_service(request, conn)
    doc = service.get_document(doc_id)
    payload = _public_document_dump(doc)
    etag = document_etag(doc)
    if etag_matches(if_none_match, etag):
        return _not_modified(etag)
    return _json(payload, etag=etag)


@router.delete("/documents/{doc_id}", status_code=204)
async def delete_document(
    doc_id: str,
    request: Request,
    if_match: str | None = Header(default=None, alias="If-Match"),
    conn: sqlite3.Connection = Depends(db_conn),
) -> Response:
    service = _get_service(request, conn)
    service.delete_document(doc_id, if_match=if_match)
    return Response(status_code=204)


@router.get("/jobs/{job_id}")
async def get_job(
    job_id: str,
    request: Request,
    conn: sqlite3.Connection = Depends(db_conn),
) -> JSONResponse:
    service = _get_service(request, conn)
    job = service.get_job(job_id)
    return _json(job.model_dump(mode="json"))


@router.post("/profiles", status_code=201)
async def create_profile(
    request: Request,
    conn: sqlite3.Connection = Depends(db_conn),
) -> JSONResponse:
    req = await _read_model(request, ProfileCreate)
    service = _get_service(request, conn)
    profile = service.create_profile(req)
    etag = profile_etag(profile)
    return _json(
        profile.model_dump(mode="json"),
        status_code=201,
        etag=etag,
        location=f"/api/v1/profiles/{profile.profile_id}",
    )


@router.get("/profiles/{profile_id}")
async def get_profile(
    profile_id: str,
    request: Request,
    if_none_match: str | None = Header(default=None, alias="If-None-Match"),
    conn: sqlite3.Connection = Depends(db_conn),
) -> Response:
    service = _get_service(request, conn)
    profile = service.get_profile(profile_id)
    etag = profile_etag(profile)
    if etag_matches(if_none_match, etag):
        return _not_modified(etag)
    return _json(profile.model_dump(mode="json"), etag=etag)


@router.delete("/profiles/{profile_id}", status_code=204)
async def delete_profile(
    profile_id: str,
    request: Request,
    if_match: str | None = Header(default=None, alias="If-Match"),
    conn: sqlite3.Connection = Depends(db_conn),
) -> Response:
    service = _get_service(request, conn)
    service.delete_profile(profile_id, if_match=if_match)
    return Response(status_code=204)


@router.post("/profiles/{profile_id}/extract", status_code=202)
async def extract_note(
    profile_id: str,
    request: Request,
    conn: sqlite3.Connection = Depends(db_conn),
) -> JSONResponse:
    req = await _read_model(request, ExtractRequest, optional=True)
    service = _get_service(request, conn)
    payload = req if req is not None else ExtractRequest()
    ref = service.start_extraction(profile_id, payload)
    return _json({"job_id": ref.job_id}, status_code=202)


@router.get("/profiles/{profile_id}/facts")
async def list_facts(
    profile_id: str,
    request: Request,
    if_none_match: str | None = Header(default=None, alias="If-None-Match"),
    conn: sqlite3.Connection = Depends(db_conn),
) -> Response:
    service = _get_service(request, conn)
    facts = service.list_facts(profile_id)
    etag = facts_etag(facts)
    if etag_matches(if_none_match, etag):
        return _not_modified(etag)
    return _json(
        {"items": [f.model_dump(mode="json") for f in facts]}, etag=etag
    )


@router.get("/profiles/{profile_id}/facts/{fact_id}")
async def get_fact(
    profile_id: str,
    fact_id: str,
    request: Request,
    if_none_match: str | None = Header(default=None, alias="If-None-Match"),
    conn: sqlite3.Connection = Depends(db_conn),
) -> Response:
    service = _get_service(request, conn)
    fact = service.get_fact(profile_id, fact_id)
    etag = fact_etag(fact)
    if etag_matches(if_none_match, etag):
        return _not_modified(etag)
    return _json(fact.model_dump(mode="json"), etag=etag)


@router.post("/profiles/{profile_id}/facts/manual", status_code=201)
async def add_manual_fact(
    profile_id: str,
    request: Request,
    if_match: str | None = Header(default=None, alias="If-Match"),
    conn: sqlite3.Connection = Depends(db_conn),
) -> JSONResponse:
    req = await _read_model(request, ManualFactCreate)
    service = _get_service(request, conn)
    fact = service.add_manual_fact(profile_id, req, if_match=if_match)
    etag = fact_etag(fact)
    return _json(
        fact.model_dump(mode="json"),
        status_code=201,
        etag=etag,
        location=f"/api/v1/profiles/{profile_id}/facts/{fact.fact_id}",
    )


@router.post("/profiles/{profile_id}/facts/{fact_id}/accept")
async def accept_fact(
    profile_id: str,
    fact_id: str,
    request: Request,
    if_match: str | None = Header(default=None, alias="If-Match"),
    conn: sqlite3.Connection = Depends(db_conn),
) -> JSONResponse:
    req = await _read_model(request, FactAccept, optional=True)
    service = _get_service(request, conn)
    payload = req if req is not None else FactAccept()
    fact = service.accept_fact(profile_id, fact_id, payload, if_match=if_match)
    etag = fact_etag(fact)
    return _json(fact.model_dump(mode="json"), etag=etag)


@router.post("/profiles/{profile_id}/facts/{fact_id}/reject")
async def reject_fact(
    profile_id: str,
    fact_id: str,
    request: Request,
    if_match: str | None = Header(default=None, alias="If-Match"),
    conn: sqlite3.Connection = Depends(db_conn),
) -> JSONResponse:
    req = await _read_model(request, FactReject)
    service = _get_service(request, conn)
    fact = service.reject_fact(profile_id, fact_id, req, if_match=if_match)
    etag = fact_etag(fact)
    return _json(fact.model_dump(mode="json"), etag=etag)


@router.post("/profiles/{profile_id}/decisions", status_code=201)
async def create_decision(
    profile_id: str,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    conn: sqlite3.Connection = Depends(db_conn),
) -> JSONResponse:
    req = await _read_model(request, DecisionCreate, optional=True)
    service = _get_service(request, conn)
    decision = service.create_decision(
        profile_id, idempotency_key=idempotency_key, req=req
    )
    return _json(
        decision.model_dump(mode="json"),
        status_code=201,
        location=f"/api/v1/decisions/{decision.decision_id}",
    )


@router.get("/decisions/{decision_id}")
async def get_decision(
    decision_id: str,
    request: Request,
    conn: sqlite3.Connection = Depends(db_conn),
) -> JSONResponse:
    service = _get_service(request, conn)
    decision = service.get_decision(decision_id)
    return _json(decision.model_dump(mode="json"))


@router.get("/decisions/{decision_id}/audit")
async def get_decision_audit(
    decision_id: str,
    request: Request,
    conn: sqlite3.Connection = Depends(db_conn),
) -> JSONResponse:
    service = _get_service(request, conn)
    audit = service.get_decision_audit(decision_id)
    return _json(audit.model_dump(mode="json"))


@router.post("/decisions/{decision_id}/overrides", status_code=201)
async def create_override(
    decision_id: str,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    conn: sqlite3.Connection = Depends(db_conn),
) -> JSONResponse:
    req = await _read_model(request, OverrideCreate)
    service = _get_service(request, conn)
    result = service.create_override(
        decision_id, idempotency_key=idempotency_key, req=req
    )
    return _json(
        result.model_dump(mode="json"),
        status_code=201,
        location=f"/api/v1/decisions/{decision_id}/overrides/{result.override.override_id}",
    )


@router.get("/review-queue")
async def review_queue(
    request: Request,
    status: str = "all",
    cursor: str | None = None,
    limit: int = 20,
    conn: sqlite3.Connection = Depends(db_conn),
) -> JSONResponse:
    service = _get_service(request, conn)
    page = service.list_review_queue(status=status, cursor=cursor, limit=limit)
    return _json(page.model_dump(mode="json"))


__all__ = ["db_conn", "router"]
