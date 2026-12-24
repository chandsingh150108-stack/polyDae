"""Independent end-to-end QA flows across the HTML UI and JSON API."""

from __future__ import annotations

import html as html_lib
import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from app.audit.chain import verify_chain
from app.config import Settings
from app.db.connection import connect
from app.domain.models import AUDIT_LIMITATION, DISCLAIMER, DISCLAIMER_VERSION
from app.services.jobs import run_job

REPO_ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "http://127.0.0.1:8000"
EXPECTED_CSP = (
    "default-src 'self'; script-src 'self'; connect-src 'self'; "
    "img-src 'self' data:; object-src 'none'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)
BADGE_TEXT = "policy quote matched verbatim; threshold manually reviewed"


def _api_headers(settings: Settings) -> dict[str, str]:
    return {
        "Host": "127.0.0.1:8000",
        "Origin": BASE_URL,
        "Sec-Fetch-Site": "same-origin",
        "X-POLYDAE-CSRF": settings.csrf_token,
    }


def _form_headers() -> dict[str, str]:
    return {
        "Host": "127.0.0.1:8000",
        "Origin": BASE_URL,
        "Sec-Fetch-Site": "same-origin",
    }


def _assert_security_headers(response) -> None:
    assert response.headers.get("content-security-policy") == EXPECTED_CSP
    assert response.headers.get("x-content-type-options") == "nosniff"
    assert response.headers.get("referrer-policy") == "no-referrer"
    lowered = {key.lower() for key in response.headers.keys()}
    assert "access-control-allow-origin" not in lowered


def _forms_for_action(html: str, action: str) -> list[str]:
    pattern = (
        r'<form[^>]+action="' + re.escape(action) + r'"[^>]*>.*?</form>'
    )
    return re.findall(pattern, html, flags=re.S)


def _form_for_action(html: str, action: str, *, must_contain: str | None = None) -> str:
    forms = _forms_for_action(html, action)
    if must_contain is not None:
        forms = [form for form in forms if must_contain in form]
    assert forms, f"form not found: action={action} marker={must_contain}"
    return forms[0]


def _hidden_value(form_html: str, name: str) -> str:
    match = re.search(
        r'name="' + re.escape(name) + r'"[^>]*value="([^"]*)"', form_html
    )
    assert match, f"hidden field not found: {name}"
    return html_lib.unescape(match.group(1))


def _add_manual_fact_api(client, pid: str, headers: dict[str, str], field: str, value):
    facts = client.get(f"/api/v1/profiles/{pid}/facts", headers=headers)
    assert facts.status_code == 200
    etag = facts.headers["ETag"]
    return client.post(
        f"/api/v1/profiles/{pid}/facts/manual",
        json={"field_path": field, "value": value},
        headers={**headers, "If-Match": etag},
    )


def _add_manual_fact_html(
    client, pid: str, csrf: str, field: str, value: str
) -> None:
    page = client.get(f"/cases/{pid}")
    assert page.status_code == 200
    form = _form_for_action(page.text, f"/cases/{pid}/facts/manual")
    if_match = _hidden_value(form, "if_match")
    r = client.post(
        f"/cases/{pid}/facts/manual",
        data={
            "csrf_token": csrf,
            "if_match": if_match,
            "field_path": field,
            "value": value,
        },
        headers=_form_headers(),
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text
    assert r.headers["location"] == f"/cases/{pid}"


def test_html_full_flow_with_csrf_escaping_disclaimer_and_review_queue(
    app_client, tmp_settings, fake_ollama
) -> None:
    client = app_client
    csrf = tmp_settings.csrf_token

    queue_page = client.get("/review-queue")
    assert queue_page.status_code == 200
    _assert_security_headers(queue_page)
    assert DISCLAIMER in queue_page.text
    assert DISCLAIMER_VERSION in queue_page.text

    # New synthetic case through the browser form (form CSRF token, no API header).
    r = client.post(
        "/cases",
        data={
            "csrf_token": csrf,
            "synthetic_label": "SYN-E2E-HTML",
            "scheme": "PMEGP",
            "state": "UP",
            "as_of": "2026-12-23",
        },
        headers=_form_headers(),
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text
    case_url = r.headers["location"]
    assert re.fullmatch(r"/cases/prof_[0-9a-f]{12}", case_url)
    pid = case_url.rsplit("/", 1)[-1]

    # Extract a synthetic note with XSS payload through the HTML form + job runner.
    note_payload = (
        "Synthetic note <script>alert('note-xss')</script> "
        "CANARY-E2E-NOTE"
    )
    fake_ollama.queue(
        json.dumps(
            {
                "fields": {
                    "education_level": "class_12",
                    "applicant_category": "general",
                }
            }
        )
    )
    r = client.post(
        f"/cases/{pid}/extract",
        data={"csrf_token": csrf, "note": note_payload},
        headers=_form_headers(),
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text
    location = r.headers["location"]
    assert location.startswith(f"/cases/{pid}?job=")
    job_id = location.split("job=", 1)[1]
    run_job(job_id, settings=tmp_settings)

    page = client.get(f"/cases/{pid}")
    assert page.status_code == 200
    assert "<script>alert('note-xss')</script>" not in page.text
    assert "&lt;script&gt;alert(&#39;note-xss&#39;)&lt;/script&gt;" in page.text

    facts = client.get(
        f"/api/v1/profiles/{pid}/facts", headers=_api_headers(tmp_settings)
    ).json()["items"]
    by_field = {fact["field_path"]: fact for fact in facts}
    assert by_field["education_level"]["status"] == "proposed"
    assert by_field["applicant_category"]["status"] == "proposed"

    # Accept one proposed fact through the HTML form.
    edu_id = by_field["education_level"]["fact_id"]
    edu_etag = client.get(
        f"/api/v1/profiles/{pid}/facts/{edu_id}",
        headers=_api_headers(tmp_settings),
    ).headers["ETag"]
    r = client.post(
        f"/cases/{pid}/facts/{edu_id}/accept",
        data={"csrf_token": csrf, "if_match": edu_etag},
        headers=_form_headers(),
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text
    accepted = client.get(
        f"/api/v1/profiles/{pid}/facts/{edu_id}",
        headers=_api_headers(tmp_settings),
    ).json()
    assert accepted["status"] == "accepted"

    # Reject the other proposed fact with an XSS-shaped reason; rendered escaped.
    cat_id = by_field["applicant_category"]["fact_id"]
    cat_etag = client.get(
        f"/api/v1/profiles/{pid}/facts/{cat_id}",
        headers=_api_headers(tmp_settings),
    ).headers["ETag"]
    xss_reason = "<img src=x onerror=alert('reject-xss')>"
    r = client.post(
        f"/cases/{pid}/facts/{cat_id}/reject",
        data={"csrf_token": csrf, "if_match": cat_etag, "reason": xss_reason},
        headers=_form_headers(),
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text
    page = client.get(f"/cases/{pid}").text
    assert xss_reason not in page
    assert "&lt;img src=x onerror=alert(&#39;reject-xss&#39;)&gt;" in page

    # Remaining accepted facts via the manual-fact HTML form.
    manual_facts = [
        ("age", "28"),
        ("sector", "service"),
        ("project_type", "new"),
        ("project_cost_inr", "1500000"),
        ("family_availed_pmegp", "false"),
        ("udyam_registered", "true"),
        ("activity_on_negative_list", "false"),
        ("pmegp_judgement_clear", "true"),
        ("defaulted_to_bank", "false"),
    ]
    for field, value in manual_facts:
        _add_manual_fact_html(client, pid, csrf, field, value)

    case_html = client.get(f"/cases/{pid}").text
    assert DISCLAIMER in case_html
    assert BADGE_TEXT in case_html

    # Make a decision using the form-rendered idempotency key.
    decision_form = _form_for_action(
        case_html, f"/cases/{pid}/decisions"
    )
    idem_key = _hidden_value(decision_form, "idempotency_key")
    r = client.post(
        f"/cases/{pid}/decisions",
        data={"csrf_token": csrf, "idempotency_key": idem_key},
        headers=_form_headers(),
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text
    decision_url = r.headers["location"]
    assert re.fullmatch(r"/decisions/dec_[0-9a-f]{12}", decision_url)
    did = decision_url.rsplit("/", 1)[-1]

    decision = client.get(
        f"/api/v1/decisions/{did}", headers=_api_headers(tmp_settings)
    ).json()
    assert decision["outcome"] == "eligible"
    assert decision["disclaimer"] == DISCLAIMER
    assert decision["disclaimer_version"] == DISCLAIMER_VERSION

    decision_page = client.get(decision_url)
    assert decision_page.status_code == 200
    decision_html = decision_page.text
    assert DISCLAIMER in decision_html
    assert AUDIT_LIMITATION in decision_html
    assert "chain verified" in decision_html
    assert BADGE_TEXT in decision_html
    assert "An applicant must be above 18 years of age" in decision_html

    # Confirm the decision through the HTML override form with an XSS reason.
    confirm_form = _form_for_action(
        decision_html,
        f"/decisions/{did}/overrides",
        must_contain='name="action" value="confirm"',
    )
    confirm_key = _hidden_value(confirm_form, "idempotency_key")
    override_reason = "confirm <script>alert('override-xss')</script>"
    r = client.post(
        f"/decisions/{did}/overrides",
        data={
            "csrf_token": csrf,
            "idempotency_key": confirm_key,
            "action": "confirm",
            "reason": override_reason,
        },
        headers=_form_headers(),
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text
    assert r.headers["location"] == decision_url
    decision_html = client.get(decision_url).text
    assert override_reason not in decision_html
    assert "&lt;script&gt;alert(&#39;override-xss&#39;)&lt;/script&gt;" in decision_html
    assert "chain verified" in decision_html

    # Resolved queue item is visible in HTML and JSON queue.
    queue_html = client.get("/review-queue?status=resolved")
    assert queue_html.status_code == 200
    assert "SYN-E2E-HTML" in queue_html.text
    assert pid in queue_html.text and did in queue_html.text
    queue_json = client.get(
        "/api/v1/review-queue?status=resolved", headers=_api_headers(tmp_settings)
    ).json()
    matching = [item for item in queue_json["items"] if item["profile_id"] == pid]
    assert len(matching) == 1
    assert matching[0]["status"] == "resolved"
    assert matching[0]["decision_id"] == did
    assert matching[0]["outcome"] == "eligible"


def test_sisjs_archived_case_is_read_only_and_returns_409(
    app_client, tmp_settings
) -> None:
    client = app_client
    csrf = tmp_settings.csrf_token
    r = client.post(
        "/cases",
        data={
            "csrf_token": csrf,
            "synthetic_label": "SYN-E2E-SISFS",
            "scheme": "SISFS",
            "state": "UP",
            "as_of": "2026-12-23",
        },
        headers=_form_headers(),
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text
    sid = r.headers["location"].rsplit("/", 1)[-1]

    page = client.get(f"/cases/{sid}")
    assert page.status_code == 200
    assert "Archived scheme" in page.text
    assert "read-only" in page.text.lower()
    assert f'action="/cases/{sid}/decisions"' not in page.text
    assert f'action="/cases/{sid}/extract"' not in page.text
    assert f'action="/cases/{sid}/facts/manual"' not in page.text

    api_headers = _api_headers(tmp_settings)
    r = client.post(
        f"/api/v1/profiles/{sid}/decisions",
        headers={**api_headers, "Idempotency-Key": "sis-e2e-dec"},
    )
    assert r.status_code == 409 and r.json()["code"] == "scheme_closed"
    r = client.post(
        f"/api/v1/profiles/{sid}/extract",
        json={"note": "Synthetic archived case"},
        headers=api_headers,
    )
    assert r.status_code == 409 and r.json()["code"] == "scheme_closed"

    r = client.post(
        f"/cases/{sid}/decisions",
        data={"csrf_token": csrf, "idempotency_key": "sis-e2e-html-dec"},
        headers=_form_headers(),
        follow_redirects=False,
    )
    assert r.status_code == 409
    assert "scheme_closed" in r.text
    r = client.post(
        f"/cases/{sid}/extract",
        data={"csrf_token": csrf, "note": "Synthetic archived case"},
        headers=_form_headers(),
        follow_redirects=False,
    )
    assert r.status_code == 409
    assert "scheme_closed" in r.text


def test_docs_disabled_and_static_assets_served_with_security_headers(
    app_client,
) -> None:
    client = app_client
    for path in ("/docs", "/redoc", "/openapi.json"):
        r = client.get(path)
        assert r.status_code == 404, path
        _assert_security_headers(r)
    assert client.get("/api/v1/openapi.json").status_code == 404

    r = client.get("/static/css/app.css")
    assert r.status_code == 200
    assert "text/css" in r.headers["content-type"]
    assert len(r.content) > 0
    _assert_security_headers(r)

    r = client.get("/static/js/app.js")
    assert r.status_code == 200
    assert "javascript" in r.headers["content-type"]
    assert b"textContent" in r.content
    _assert_security_headers(r)

    r = client.get("/api/v1/health")
    assert r.status_code == 200
    _assert_security_headers(r)

    r = client.get("/api/v1/health", headers={"Host": "evil.example"})
    assert r.status_code == 400 and r.json()["code"] == "invalid_host"
    _assert_security_headers(r)


def test_api_full_flow_etags_idempotency_conflicts_validation_and_audit(
    app_client, tmp_settings
) -> None:
    client = app_client
    headers = _api_headers(tmp_settings)

    # Profile create, Location/ETag, and 304 conditional GET.
    r = client.post(
        "/api/v1/profiles",
        json={
            "synthetic_label": "SYN-E2E-API",
            "scheme": "PMEGP",
            "state": "UP",
            "as_of": "2026-12-23",
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    profile = r.json()
    pid = profile["profile_id"]
    profile_etag = r.headers["ETag"]
    assert r.headers["Location"] == f"/api/v1/profiles/{pid}"
    assert profile["synthetic_label"] == "SYN-E2E-API"

    r = client.get(f"/api/v1/profiles/{pid}", headers=headers)
    assert r.status_code == 200 and r.headers["ETag"] == profile_etag
    r = client.get(
        f"/api/v1/profiles/{pid}",
        headers={**headers, "If-None-Match": profile_etag},
    )
    assert r.status_code == 304 and r.content == b""

    # 422 validation responses strip submitted input/canaries.
    raw_canary = "CANARY-API-RAW-422"
    r = client.post(
        "/api/v1/profiles",
        json={
            "synthetic_label": raw_canary,
            "scheme": "PMEGP",
            "state": "UP",
            "as_of": "2026-12-23",
            "extra": raw_canary,
        },
        headers=headers,
    )
    assert r.status_code == 422
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["code"] == "validation_error"
    assert raw_canary not in r.text
    assert "input" not in r.json() and "ctx" not in r.json() and "raw" not in r.json()

    # Facts collection ETag / If-Match preconditions.
    facts = client.get(f"/api/v1/profiles/{pid}/facts", headers=headers)
    assert facts.status_code == 200
    collection_etag = facts.headers["ETag"]

    r = client.post(
        f"/api/v1/profiles/{pid}/facts/manual",
        json={"field_path": "first_time_venture", "value": True},
        headers=headers,
    )
    assert r.status_code == 412 and r.json()["code"] == "etag_mismatch"
    r = client.post(
        f"/api/v1/profiles/{pid}/facts/manual",
        json={"field_path": "first_time_venture", "value": True},
        headers={**headers, "If-Match": '"wrong"'},
    )
    assert r.status_code == 412
    r = client.post(
        f"/api/v1/profiles/{pid}/facts/manual",
        json={"field_path": "first_time_venture", "value": True},
        headers={**headers, "If-Match": collection_etag},
    )
    assert r.status_code == 201, r.text
    fact = r.json()
    assert fact["status"] == "accepted" and fact["provenance"] == "manual"
    assert r.headers["Location"] == (
        f"/api/v1/profiles/{pid}/facts/{fact['fact_id']}"
    )
    fact_id = fact["fact_id"]
    fact_etag = r.headers["ETag"]

    r = client.get(
        f"/api/v1/profiles/{pid}/facts/{fact_id}",
        headers={**headers, "If-None-Match": fact_etag},
    )
    assert r.status_code == 304 and r.content == b""

    # Duplicate active field -> 409 stale_collection.
    facts = client.get(f"/api/v1/profiles/{pid}/facts", headers=headers)
    r = client.post(
        f"/api/v1/profiles/{pid}/facts/manual",
        json={"field_path": "first_time_venture", "value": False},
        headers={**headers, "If-Match": facts.headers["ETag"]},
    )
    assert r.status_code == 409 and r.json()["code"] == "stale_collection"

    # Invalid fact value is a stripped 422.
    facts = client.get(f"/api/v1/profiles/{pid}/facts", headers=headers)
    r = client.post(
        f"/api/v1/profiles/{pid}/facts/manual",
        json={"field_path": "age", "value": raw_canary},
        headers={**headers, "If-Match": facts.headers["ETag"]},
    )
    assert r.status_code == 422
    assert raw_canary not in r.text
    assert r.json()["code"] == "validation_error"

    # Accept requires If-Match; then edit creates a new manual version.
    r = client.post(
        f"/api/v1/profiles/{pid}/facts/{fact_id}/accept",
        json={"value": None},
        headers=headers,
    )
    assert r.status_code == 412
    r = client.post(
        f"/api/v1/profiles/{pid}/facts/{fact_id}/accept",
        json={"value": None},
        headers={**headers, "If-Match": fact_etag},
    )
    assert r.status_code == 200
    accepted = r.json()
    assert accepted["status"] == "accepted" and accepted["version"] == 2
    assert accepted["fact_id"] == fact_id
    accepted_etag = r.headers["ETag"]

    r = client.post(
        f"/api/v1/profiles/{pid}/facts/{fact_id}/accept",
        json={"value": False},
        headers={**headers, "If-Match": accepted_etag},
    )
    assert r.status_code == 200
    edited = r.json()
    assert edited["fact_id"] != fact_id
    assert edited["status"] == "accepted"
    assert edited["version"] == 3
    assert edited["provenance"] == "manual"
    assert edited["method"] == "manual_edit"
    assert edited["supersedes_id"] == fact_id
    edited_id = edited["fact_id"]
    edited_etag = r.headers["ETag"]

    old = client.get(
        f"/api/v1/profiles/{pid}/facts/{fact_id}", headers=headers
    ).json()
    assert old["status"] == "superseded"

    # Reject requires If-Match and records the sanitized reason.
    r = client.post(
        f"/api/v1/profiles/{pid}/facts/{edited_id}/reject",
        json={"reason": "synthetic rejection"},
        headers=headers,
    )
    assert r.status_code == 412
    r = client.post(
        f"/api/v1/profiles/{pid}/facts/{edited_id}/reject",
        json={"reason": "synthetic rejection"},
        headers={**headers, "If-Match": edited_etag},
    )
    assert r.status_code == 200
    rejected = r.json()
    assert rejected["status"] == "rejected"
    assert rejected["reject_reason"] == "synthetic rejection"

    # Add accepted manual facts needed to make PMEGP eligible.
    for field, value in [
        ("age", 28),
        ("sector", "service"),
        ("project_type", "new"),
        ("project_cost_inr", 1500000),
        ("education_level", "class_12"),
        ("applicant_category", "general"),
        ("family_availed_pmegp", False),
        ("udyam_registered", True),
        ("activity_on_negative_list", False),
        ("pmegp_judgement_clear", True),
        ("defaulted_to_bank", False),
    ]:
        added = _add_manual_fact_api(client, pid, headers, field, value)
        assert added.status_code == 201, (field, added.text)

    # Decision idempotency: key required, replay, mismatch, audit.
    r = client.post(f"/api/v1/profiles/{pid}/decisions", headers=headers)
    assert r.status_code == 422 and r.json()["code"] == "validation_error"

    r = client.post(
        f"/api/v1/profiles/{pid}/decisions",
        headers={**headers, "Idempotency-Key": "e2e-dec-1"},
    )
    assert r.status_code == 201, r.text
    decision = r.json()
    did = decision["decision_id"]
    assert decision["outcome"] == "eligible"
    assert decision["origin"] == "evaluation"
    assert decision["disclaimer"] == DISCLAIMER
    assert decision["disclaimer_version"] == DISCLAIMER_VERSION
    assert r.headers["Location"] == f"/api/v1/decisions/{did}"

    r = client.post(
        f"/api/v1/profiles/{pid}/decisions",
        headers={**headers, "Idempotency-Key": "e2e-dec-1"},
    )
    assert r.status_code == 201 and r.json() == decision
    r = client.post(
        f"/api/v1/profiles/{pid}/decisions",
        json={"as_of": "2026-12-24"},
        headers={**headers, "Idempotency-Key": "e2e-dec-1"},
    )
    assert r.status_code == 409 and r.json()["code"] == "idempotency_mismatch"

    r = client.get(f"/api/v1/decisions/{did}", headers=headers)
    assert r.status_code == 200 and r.json() == decision
    audit = client.get(f"/api/v1/decisions/{did}/audit", headers=headers)
    assert audit.status_code == 200
    audit_body = audit.json()
    assert audit_body["chain"]["ok"] is True
    assert audit_body["overrides"] == []
    assert audit_body["audit_limitation"] == AUDIT_LIMITATION
    event_types = {event["type"] for event in audit_body["events"]}
    assert {"profile.created", "fact.created", "decision.created"} <= event_types

    # Overrides: replay, idempotency mismatch, validation, linked decision, conflict.
    r = client.post(
        f"/api/v1/decisions/{did}/overrides",
        json={"action": "confirm", "reason": "e2e confirm"},
        headers=headers,
    )
    assert r.status_code == 422 and r.json()["code"] == "validation_error"

    confirm_body = {"action": "confirm", "reason": "e2e confirm"}
    r = client.post(
        f"/api/v1/decisions/{did}/overrides",
        json=confirm_body,
        headers={**headers, "Idempotency-Key": "e2e-ovr-confirm"},
    )
    assert r.status_code == 201, r.text
    confirm = r.json()
    assert confirm["override"]["action"] == "confirm"
    assert confirm["linked_decision"] is None
    assert r.headers["Location"] == (
        f"/api/v1/decisions/{did}/overrides/{confirm['override']['override_id']}"
    )
    r = client.post(
        f"/api/v1/decisions/{did}/overrides",
        json=confirm_body,
        headers={**headers, "Idempotency-Key": "e2e-ovr-confirm"},
    )
    assert r.status_code == 201 and r.json() == confirm
    r = client.post(
        f"/api/v1/decisions/{did}/overrides",
        json={"action": "confirm", "reason": "different"},
        headers={**headers, "Idempotency-Key": "e2e-ovr-confirm"},
    )
    assert r.status_code == 409 and r.json()["code"] == "idempotency_mismatch"

    queue = client.get(
        "/api/v1/review-queue?status=resolved", headers=headers
    ).json()
    matching = [item for item in queue["items"] if item["profile_id"] == pid]
    assert matching and matching[0]["decision_id"] == did

    r = client.post(
        f"/api/v1/decisions/{did}/overrides",
        json={"action": "request_review", "reason": "needs another look"},
        headers={**headers, "Idempotency-Key": "e2e-ovr-review"},
    )
    assert r.status_code == 201
    assert r.json()["override"]["action"] == "request_review"
    queue = client.get(
        "/api/v1/review-queue?status=in_review", headers=headers
    ).json()
    assert any(item["profile_id"] == pid for item in queue["items"])

    r = client.post(
        f"/api/v1/decisions/{did}/overrides",
        json={"action": "set_outcome", "reason": "missing outcome"},
        headers={**headers, "Idempotency-Key": "e2e-ovr-set-bad"},
    )
    assert r.status_code == 422
    r = client.post(
        f"/api/v1/decisions/{did}/overrides",
        json={"action": "confirm", "reason": "bad", "outcome": "eligible"},
        headers={**headers, "Idempotency-Key": "e2e-ovr-confirm-out"},
    )
    assert r.status_code == 422

    r = client.post(
        f"/api/v1/decisions/{did}/overrides",
        json={
            "action": "set_outcome",
            "reason": "reviewer changed outcome",
            "outcome": "ineligible",
        },
        headers={**headers, "Idempotency-Key": "e2e-ovr-set"},
    )
    assert r.status_code == 201, r.text
    override_result = r.json()
    linked = override_result["linked_decision"]
    assert linked["decision_id"] != did
    assert linked["origin"] == "override"
    assert linked["parent_decision_id"] == did
    assert linked["outcome"] == "ineligible"
    assert override_result["override"]["linked_decision_id"] == linked["decision_id"]
    assert client.get(f"/api/v1/decisions/{did}", headers=headers).json()[
        "outcome"
    ] == "eligible"

    r = client.post(
        f"/api/v1/decisions/{did}/overrides",
        json={
            "action": "set_outcome",
            "reason": "second set",
            "outcome": "eligible",
        },
        headers={**headers, "Idempotency-Key": "e2e-ovr-set-2"},
    )
    assert r.status_code == 409 and r.json()["code"] == "conflict"

    audit_after = client.get(f"/api/v1/decisions/{did}/audit", headers=headers).json()
    assert audit_after["chain"]["ok"] is True
    assert len(audit_after["overrides"]) == 3
    assert any(event["type"] == "override.created" for event in audit_after["events"])
    linked_audit = client.get(
        f"/api/v1/decisions/{linked['decision_id']}/audit", headers=headers
    )
    assert linked_audit.status_code == 200
    assert linked_audit.json()["chain"]["ok"] is True

    # Profile delete ETag precondition + tombstone; decisions stay readable.
    r = client.get(f"/api/v1/profiles/{pid}", headers=headers)
    current_profile_etag = r.headers["ETag"]
    r = client.delete(f"/api/v1/profiles/{pid}", headers=headers)
    assert r.status_code == 412 and r.json()["code"] == "etag_mismatch"
    r = client.delete(
        f"/api/v1/profiles/{pid}",
        headers={**headers, "If-Match": current_profile_etag},
    )
    assert r.status_code == 204
    assert client.get(f"/api/v1/profiles/{pid}", headers=headers).status_code == 404
    assert client.get(f"/api/v1/decisions/{did}", headers=headers).status_code == 200

    # Audit chain verifies and immutable triggers reject UPDATE/DELETE.
    conn = connect(Path(tmp_settings.db_path))
    try:
        assert verify_chain(conn).ok is True
        for table in ("decisions", "audit_events", "overrides"):
            with pytest.raises(sqlite3.DatabaseError, match="immutable"):
                conn.execute(
                    f"UPDATE {table} SET rowid = rowid "
                    f"WHERE rowid = (SELECT MIN(rowid) FROM {table})"
                )
            with pytest.raises(sqlite3.DatabaseError, match="immutable"):
                conn.execute(
                    f"DELETE FROM {table} "
                    f"WHERE rowid = (SELECT MIN(rowid) FROM {table})"
                )
        assert verify_chain(conn).ok is True
    finally:
        conn.close()


def test_seed_and_verify_audit_smoke_in_temp_env(tmp_path: Path) -> None:
    data_dir = tmp_path / "seed-data"
    db_path = data_dir / "polydae.sqlite3"
    env = os.environ.copy()
    env["POLYDAE_DATA_DIR"] = str(data_dir)
    env["POLYDAE_DB_PATH"] = str(db_path)

    seed = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "seed.py")],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert seed.returncode == 0, seed.stderr
    summary = json.loads(seed.stdout)
    assert summary["audit_ok"] is True
    assert summary["audit_checked"] > 0
    assert len(summary["documents"]) == 2
    assert {item["label"] for item in summary["profiles"]} == {
        "SYN-CASE-01",
        "SYN-CASE-02",
        "SYN-CASE-03",
    }
    assert {item["status"] for item in summary["queue"]} == {
        "open",
        "in_review",
        "resolved",
    }
    assert db_path.is_file()
    assert (data_dir / "documents").is_dir()
    assert all(
        (data_dir / "documents" / f"{doc['doc_id']}.bin").is_file()
        for doc in summary["documents"]
    )

    verify = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "verify_audit.py"),
            str(db_path),
        ],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert verify.returncode == 0, verify.stderr
    report = json.loads(verify.stdout)
    assert report["ok"] is True
    assert report["checked"] == summary["audit_checked"]
    assert report["audit_limitation"] == AUDIT_LIMITATION
