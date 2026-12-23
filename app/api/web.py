"""Server-rendered HTML routes and form posts (contract §6)."""

from __future__ import annotations

import sqlite3
from datetime import date

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import ValidationError
from starlette.datastructures import FormData

from app.api.v1 import db_conn
from app.config import Settings
from app.domain.errors import DomainError, ValidationProblem
from app.domain.models import (
    DISCLAIMER,
    DISCLAIMER_VERSION,
    FACT_FIELDS,
    DecisionCreate,
    DecisionOutcome,
    ExtractRequest,
    FactAccept,
    FactReject,
    ManualFactCreate,
    OverrideAction,
    OverrideCreate,
    ProfileCreate,
    SchemeId,
    SchemeStatus,
    canonical_json,
    coerce_form_value,
    sha256_hex,
)
from app.rules.loader import load_schemes
from app.services.policy import (
    PolicyService,
    build_rule_views,
    fact_etag,
    facts_etag,
    profile_etag,
)

router = APIRouter()


def _get_service(request: Request, conn: sqlite3.Connection) -> PolicyService:
    state = request.app.state
    client = getattr(state, "ollama_client", None)
    default = getattr(state, "_default_ollama_client", None)
    injected = client if client is not None and client is not default else None
    return PolicyService(conn, settings=state.settings, ollama_client=injected)


def _base_context(request: Request, title: str) -> dict[str, object]:
    settings: Settings = request.app.state.settings
    return {
        "title": title,
        "csrf_token": settings.csrf_token,
        "disclaimer": DISCLAIMER,
        "disclaimer_version": DISCLAIMER_VERSION,
    }


def _render(
    request: Request,
    template_name: str,
    context: dict[str, object],
    *,
    status_code: int = 200,
) -> HTMLResponse:
    templates = request.app.state.templates
    html = templates.get_template(template_name).render(**context)
    return HTMLResponse(content=html, status_code=status_code)


def _form_str(form: FormData, key: str) -> str | None:
    value = form.get(key)
    return value if isinstance(value, str) else None


@router.get("/")
async def index() -> RedirectResponse:
    return RedirectResponse(url="/review-queue", status_code=303)


@router.get("/review-queue")
async def review_queue_page(
    request: Request,
    conn: sqlite3.Connection = Depends(db_conn),
) -> Response:
    service = _get_service(request, conn)
    status = request.query_params.get("status", "all")
    cursor = request.query_params.get("cursor")
    limit_raw = request.query_params.get("limit", "20")
    try:
        limit = int(limit_raw)
    except (TypeError, ValueError) as exc:
        raise ValidationProblem("invalid_limit") from exc
    page = service.list_review_queue(status=status, cursor=cursor, limit=limit)
    context = _base_context(request, "Review queue")
    context.update(
        {
            "items": page.items,
            "next_cursor": page.next_cursor,
            "status": status,
            "limit": limit,
        }
    )
    return _render(request, "review_queue.html", context)


@router.post("/cases")
async def create_case(
    request: Request,
    conn: sqlite3.Connection = Depends(db_conn),
) -> Response:
    form = await request.form()
    synthetic_label = _form_str(form, "synthetic_label") or ""
    scheme_raw = _form_str(form, "scheme") or ""
    state = _form_str(form, "state") or ""
    as_of_raw = _form_str(form, "as_of") or ""
    try:
        scheme = SchemeId(scheme_raw)
        as_of = date.fromisoformat(as_of_raw)
        req = ProfileCreate(
            synthetic_label=synthetic_label,
            scheme=scheme,
            state=state,
            as_of=as_of,
        )
    except (ValueError, ValidationError) as exc:
        raise ValidationProblem("invalid_profile") from exc
    service = _get_service(request, conn)
    profile = service.create_profile(req)
    return RedirectResponse(url=f"/cases/{profile.profile_id}", status_code=303)


def _latest_decision(conn: sqlite3.Connection, service: PolicyService, profile_id: str):
    row = conn.execute(
        "SELECT decision_id FROM decisions WHERE profile_id = ? "
        "ORDER BY created_at DESC, rowid DESC LIMIT 1",
        (profile_id,),
    ).fetchone()
    if row is None:
        return None
    return service.get_decision(str(row["decision_id"]))


def _current_job(
    conn: sqlite3.Connection,
    service: PolicyService,
    profile_id: str,
    job_query: str | None,
):
    if job_query:
        try:
            job = service.get_job(job_query)
        except DomainError:
            return None
        if job.profile_id != profile_id:
            return None
        return job
    row = conn.execute(
        "SELECT job_id FROM jobs WHERE profile_id = ? AND kind = 'extract_note' "
        "ORDER BY created_at DESC, rowid DESC LIMIT 1",
        (profile_id,),
    ).fetchone()
    if row is None:
        return None
    try:
        return service.get_job(str(row["job_id"]))
    except DomainError:
        return None


@router.get("/cases/{profile_id}")
async def case_page(
    profile_id: str,
    request: Request,
    conn: sqlite3.Connection = Depends(db_conn),
) -> Response:
    service = _get_service(request, conn)
    profile = service.get_profile(profile_id)
    settings: Settings = request.app.state.settings
    schemes = load_schemes(settings.schemes_dir)
    scheme = schemes.get(profile.scheme)
    scheme_closed = (
        scheme is None
        or scheme.status is SchemeStatus.closed
        or profile.scheme is SchemeId.SISFS
    )
    facts = service.list_facts(profile_id)
    facts_etag_value = facts_etag(facts)
    fact_etag_values = {fact.fact_id: fact_etag(fact) for fact in facts}
    note = service.get_note(profile_id)
    preview = service.preview_decision(profile_id)
    latest_decision = _latest_decision(conn, service, profile_id)
    if preview is not None and not preview.stale and not preview.scheme_closed:
        rule_views = build_rule_views(
            preview.rule_results, preview.policy_citations
        )
    elif latest_decision is not None:
        rule_views = build_rule_views(
            latest_decision.rule_results, latest_decision.policy_citations
        )
    else:
        rule_views = []
    current_job = _current_job(
        conn,
        service,
        profile_id,
        request.query_params.get("job"),
    )
    preview_outcome = (
        str(preview.outcome.value)
        if preview is not None and preview.outcome is not None
        else None
    )
    idem_payload = {
        "profile_id": profile_id,
        "facts_etag": facts_etag_value,
        "preview_outcome": preview_outcome,
        "preview_stale": bool(preview.stale) if preview is not None else False,
    }
    idempotency_key = "case-" + sha256_hex(canonical_json(idem_payload))[:32]
    context = _base_context(request, f"Case {profile.synthetic_label}")
    context.update(
        {
            "profile": profile,
            "scheme": scheme,
            "scheme_closed": scheme_closed,
            "facts": facts,
            "facts_etag": facts_etag_value,
            "fact_etags": fact_etag_values,
            "note": note,
            "fields": FACT_FIELDS,
            "preview": preview,
            "rule_views": rule_views,
            "latest_decision": latest_decision,
            "current_job": current_job,
            "idempotency_key": idempotency_key,
            "error": None,
        }
    )
    return _render(request, "case.html", context)


@router.post("/cases/{profile_id}/extract")
async def extract_case(
    profile_id: str,
    request: Request,
    conn: sqlite3.Connection = Depends(db_conn),
) -> Response:
    form = await request.form()
    note_raw = _form_str(form, "note")
    note_value = note_raw if note_raw else None
    try:
        req = ExtractRequest(note=note_value)
    except ValidationError as exc:
        raise ValidationProblem("invalid_extract_request") from exc
    service = _get_service(request, conn)
    ref = service.start_extraction(profile_id, req)
    return RedirectResponse(
        url=f"/cases/{profile_id}?job={ref.job_id}", status_code=303
    )


@router.post("/cases/{profile_id}/facts/manual")
async def add_manual_fact_form(
    profile_id: str,
    request: Request,
    conn: sqlite3.Connection = Depends(db_conn),
) -> Response:
    form = await request.form()
    if_match = _form_str(form, "if_match") or None
    field_path = _form_str(form, "field_path") or ""
    raw_value = _form_str(form, "value")
    if raw_value is None:
        raise ValidationProblem("invalid_value")
    try:
        value = coerce_form_value(field_path, raw_value)
        req = ManualFactCreate(field_path=field_path, value=value)
    except (ValueError, ValidationError) as exc:
        code = str(exc) if isinstance(exc, ValueError) else "invalid_fact"
        if code not in {
            "invalid_field",
            "invalid_type",
            "invalid_enum",
            "out_of_range",
            "invalid_decimal",
        }:
            code = "invalid_fact"
        raise ValidationProblem(code) from exc
    service = _get_service(request, conn)
    service.add_manual_fact(profile_id, req, if_match=if_match)
    return RedirectResponse(url=f"/cases/{profile_id}", status_code=303)


@router.post("/cases/{profile_id}/facts/{fact_id}/accept")
async def accept_fact_form(
    profile_id: str,
    fact_id: str,
    request: Request,
    conn: sqlite3.Connection = Depends(db_conn),
) -> Response:
    form = await request.form()
    if_match = _form_str(form, "if_match") or None
    service = _get_service(request, conn)
    if "value" in form:
        fact = service.get_fact(profile_id, fact_id)
        raw_value = form.get("value")
        if not isinstance(raw_value, str):
            raise ValidationProblem("invalid_type")
        try:
            value = coerce_form_value(fact.field_path, raw_value)
            req = FactAccept(value=value)
        except (ValueError, ValidationError) as exc:
            code = str(exc) if isinstance(exc, ValueError) else "invalid_type"
            if code not in {
                "invalid_field",
                "invalid_type",
                "invalid_enum",
                "out_of_range",
                "invalid_decimal",
            }:
                code = "invalid_type"
            raise ValidationProblem(code) from exc
    else:
        req = FactAccept()
    service.accept_fact(profile_id, fact_id, req, if_match=if_match)
    return RedirectResponse(url=f"/cases/{profile_id}", status_code=303)


@router.post("/cases/{profile_id}/facts/{fact_id}/reject")
async def reject_fact_form(
    profile_id: str,
    fact_id: str,
    request: Request,
    conn: sqlite3.Connection = Depends(db_conn),
) -> Response:
    form = await request.form()
    if_match = _form_str(form, "if_match") or None
    reason = _form_str(form, "reason") or ""
    try:
        req = FactReject(reason=reason)
    except ValidationError as exc:
        raise ValidationProblem("invalid_reason") from exc
    service = _get_service(request, conn)
    service.reject_fact(profile_id, fact_id, req, if_match=if_match)
    return RedirectResponse(url=f"/cases/{profile_id}", status_code=303)


@router.post("/cases/{profile_id}/decisions")
async def create_decision_form(
    profile_id: str,
    request: Request,
    conn: sqlite3.Connection = Depends(db_conn),
) -> Response:
    form = await request.form()
    idempotency_key = _form_str(form, "idempotency_key")
    service = _get_service(request, conn)
    decision = service.create_decision(
        profile_id,
        idempotency_key=idempotency_key,
        req=DecisionCreate(),
    )
    return RedirectResponse(
        url=f"/decisions/{decision.decision_id}", status_code=303
    )


@router.get("/decisions/{decision_id}")
async def decision_page(
    decision_id: str,
    request: Request,
    conn: sqlite3.Connection = Depends(db_conn),
) -> Response:
    service = _get_service(request, conn)
    decision = service.get_decision(decision_id)
    try:
        profile = service.get_profile(decision.profile_id)
    except DomainError:
        profile = None
    rule_views = build_rule_views(
        decision.rule_results, decision.policy_citations
    )
    audit = service.get_decision_audit(decision_id)
    context = _base_context(request, f"Decision {decision_id}")
    context.update(
        {
            "decision": decision,
            "profile": profile,
            "rule_views": rule_views,
            "overrides": audit.overrides,
            "audit_events": audit.events,
            "chain": audit.chain,
            "audit_limitation": audit.audit_limitation,
            "idempotency_key": f"decision-{decision_id}",
        }
    )
    return _render(request, "decision.html", context)


@router.post("/decisions/{decision_id}/overrides")
async def create_override_form(
    decision_id: str,
    request: Request,
    conn: sqlite3.Connection = Depends(db_conn),
) -> Response:
    form = await request.form()
    idempotency_key = _form_str(form, "idempotency_key")
    action_raw = _form_str(form, "action") or ""
    reason = _form_str(form, "reason") or ""
    outcome_raw = _form_str(form, "outcome")
    try:
        action = OverrideAction(action_raw)
        outcome = (
            DecisionOutcome(outcome_raw)
            if outcome_raw is not None and outcome_raw != ""
            else None
        )
        req = OverrideCreate(action=action, reason=reason, outcome=outcome)
    except (ValueError, ValidationError) as exc:
        raise ValidationProblem("invalid_override") from exc
    service = _get_service(request, conn)
    service.create_override(
        decision_id, idempotency_key=idempotency_key, req=req
    )
    return RedirectResponse(url=f"/decisions/{decision_id}", status_code=303)


__all__ = ["router"]
