from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.domain.models import AUDIT_LIMITATION, DISCLAIMER

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
TEMPLATES = WEB / "templates"
STATIC = WEB / "static"
TEMPLATE_NAMES = ["base.html", "case.html", "decision.html", "review_queue.html", "error.html"]
ALL_TEMPLATES = [TEMPLATES / name for name in TEMPLATE_NAMES]
APP_JS = STATIC / "js" / "app.js"
APP_CSS = STATIC / "css" / "app.css"
BADGE_TEXT = "policy quote matched verbatim; threshold manually reviewed"
MALICIOUS = "<script>alert('xss')</script>"
MALICIOUS_IMG = '<img src=x onerror="alert(1)">'


def _env() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(TEMPLATES)),
        autoescape=select_autoescape(["html", "xml"]),
        trim_blocks=False,
        lstrip_blocks=False,
    )


def _assert_escaped(html: str, payload: str = MALICIOUS) -> None:
    assert payload not in html
    assert "&lt;script&gt;" in html or "&lt;img" in html


def _base_ctx(**extra):
    ctx = {
        "csrf_token": "csrf-token-test",
        "disclaimer": DISCLAIMER,
        "disclaimer_version": "2026-12-23",
    }
    ctx.update(extra)
    return ctx


def _citation(paragraph: str = MALICIOUS) -> NS:
    return NS(
        doc_id="doc_aaaaaaaaaaaa",
        doc_version="sha256:" + "a" * 64,
        page=4,
        paragraph=paragraph,
        start_char=10,
        end_char=40,
        quote_hash="sha256:" + "b" * 64,
        rule_id="R01",
        rule_version="2026.12.1",
        verified_at=date(2026, 12, 23),
    )


def _scheme(status: str = "active") -> NS:
    return NS(
        scheme="PMEGP",
        name="Prime Minister's Employment Generation Programme",
        status=status,
        effective_from=date(2026, 12, 23),
        valid_to=None,
        source_urls=[
            "https://example.gov.in/policy",
            "javascript:alert(1)",
            "http://example.org/guidelines",
        ],
        as_of=date(2026, 12, 23),
    )


def _profile(label: str = "SYN-CASE-01") -> NS:
    return NS(
        profile_id="prof_aaaaaaaaaaaa",
        synthetic_label=label,
        scheme="PMEGP",
        state="UP",
        as_of=date(2026, 12, 23),
        version=1,
        created_at="2026-12-23T12:00:00Z",
        updated_at="2026-12-23T12:00:00Z",
        deleted_at=None,
    )


def _fields() -> dict[str, NS]:
    return {
        "age": NS(
            field_path="age",
            value_type="integer",
            unit="years",
            enum=None,
            min_value=0,
            max_value=120,
            pii_class="low",
        ),
        "sector": NS(
            field_path="sector",
            value_type="enum",
            unit=None,
            enum=("manufacturing", "service", "trading"),
            min_value=None,
            max_value=None,
            pii_class="none",
        ),
    }


def _rule(rule_id: str = "R01", status: object = "pass", effect: str = "eligibility") -> NS:
    return NS(
        rule_id=rule_id,
        rule_version="2026.12.1",
        effect=effect,
        status=status,
        used_fields=["age", "sector"],
        missing_paths=["<script>alert('field')</script>"],
        informational="<script>alert('informational')</script>" if effect == "informational" else None,
        policy_citations=[_citation()],
    )


def _fact(**extra) -> NS:
    data = dict(
        fact_id="fact_bbbbbbbbbbbb",
        profile_id="prof_aaaaaaaaaaaa",
        field_path="sector",
        value="<script>alert('value')</script>",
        provenance="llm",
        method=None,
        model_version="qwen2.5:1.5b",
        status="proposed",
        version=1,
        supersedes_id=None,
        created_at="2026-12-23T12:00:00Z",
        updated_at="2026-12-23T12:00:00Z",
        reject_reason=MALICIOUS_IMG,
    )
    data.update(extra)
    return NS(**data)


def _queue_item(**extra) -> NS:
    data = dict(
        profile_id="prof_aaaaaaaaaaaa",
        synthetic_label="<script>alert('label')</script>",
        scheme="PMEGP",
        state="UP",
        status="open",
        decision_id="dec_cccccccccccc",
        outcome="needs_review",
        created_at="2026-12-23T12:00:00Z",
        updated_at="2026-12-23T12:00:00Z",
    )
    data.update(extra)
    return NS(**data)


def _decision() -> NS:
    return NS(
        decision_id="dec_cccccccccccc",
        profile_id="prof_aaaaaaaaaaaa",
        scheme="PMEGP",
        as_of=date(2026, 12, 23),
        engine_version="0.1",
        rule_versions={"R01": "2026.12.1", "R05": "2026.12.1"},
        outcome="needs_review",
        rule_results=[],
        input_facts=[NS(field_path="age", fact_id="fact_bbbbbbbbbbbb", version=1, value_hash="0" * 64)],
        input_facts_hash="1" * 64,
        missing_paths=["<script>alert('missing')</script>"],
        policy_citations=[_citation()],
        disclaimer=DISCLAIMER,
        disclaimer_version="2026-12-23",
        parent_decision_id=None,
        origin="evaluation",
        created_at="2026-12-23T12:00:00Z",
    )


# ---------------------------------------------------------------------------
# Static security / structure checks
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", TEMPLATE_NAMES)
def test_template_exists_and_has_no_unsafe_constructs(name: str) -> None:
    path = TEMPLATES / name
    assert path.is_file(), f"missing template: {path}"
    text = path.read_text(encoding="utf-8")
    assert text.strip()
    assert not re.search(r"\|\s*safe\b", text), f"{name} uses the safe filter"
    assert not re.search(r"autoescape\s+false", text, flags=re.I)
    assert not re.search(r"style\s*=", text, flags=re.I)
    assert not re.search(r"<style\b", text, flags=re.I)
    assert not re.search(r"\son(?:click|load|error|mouseover|mouseout|focus|blur|submit|change|input|keydown|keyup)\s*=", text, flags=re.I)
    script_tags = re.findall(r"<script\b[^>]*>.*?</script>", text, flags=re.I | re.S)
    for tag in script_tags:
        assert 'src="/static/js/app.js"' in tag
        assert "defer" in tag
        inner = re.sub(r"<script\b[^>]*>", "", tag, flags=re.I)
        inner = re.sub(r"</script>", "", inner, flags=re.I)
        assert inner.strip() == ""
    assert "javascript:" not in text


@pytest.mark.parametrize("name", TEMPLATE_NAMES)
def test_template_compiles_and_escapes_by_default(name: str) -> None:
    template = _env().get_template(name)
    assert template is not None


def test_templates_external_links_are_safe() -> None:
    for path in ALL_TEMPLATES:
        text = path.read_text(encoding="utf-8")
        for href in re.findall(r'href="([^"]*)"', text):
            assert not href.lower().startswith("javascript:")
            assert not href.lower().startswith("data:")
            if href.startswith("http://") or href.startswith("https://"):
                assert False, f"hardcoded external link in {path.name}: {href}"
            if href.startswith("{{"):
                assert "source_url" in href
                assert 'rel="noopener noreferrer"' in text
        for tag in re.findall(r"<a\b[^>]*target=\"_blank\"[^>]*>", text):
            assert 'rel="noopener noreferrer"' in tag, f"unsafe _blank link in {path.name}"


def test_required_contract_strings_and_badges_present() -> None:
    base = (TEMPLATES / "base.html").read_text(encoding="utf-8")
    case = (TEMPLATES / "case.html").read_text(encoding="utf-8")
    decision = (TEMPLATES / "decision.html").read_text(encoding="utf-8")
    queue = (TEMPLATES / "review_queue.html").read_text(encoding="utf-8")
    error = (TEMPLATES / "error.html").read_text(encoding="utf-8")

    assert DISCLAIMER in base
    assert 'name="csrf-token"' in base
    assert "polyDae" in base
    assert 'href="/review-queue"' in base
    assert AUDIT_LIMITATION in decision
    assert BADGE_TEXT in case
    assert BADGE_TEXT in decision
    assert "policy quote matched verbatim; threshold manually reviewed" == BADGE_TEXT
    assert error.count("problem") >= 1


def test_review_queue_has_filter_pagination_and_new_case_form() -> None:
    text = (TEMPLATES / "review_queue.html").read_text(encoding="utf-8")
    for needle in [
        'action="/cases"',
        'name="csrf_token"',
        'name="synthetic_label"',
        'name="scheme"',
        'name="state"',
        'name="as_of"',
        'value="PMEGP"',
        'value="SUI"',
        'value="SISFS"',
        'name="status"',
        'name="limit"',
        "next_cursor",
        "/cases/{{ item.profile_id }}",
        "/decisions/{{ item.decision_id }}",
        "Review queue",
    ]:
        assert needle in text, f"missing {needle} in review_queue.html"


def test_case_workspace_forms_and_archived_notice() -> None:
    text = (TEMPLATES / "case.html").read_text(encoding="utf-8")
    for needle in [
        'action="/cases/{{ profile_id }}/extract"',
        'action="/cases/{{ profile_id }}/facts/manual"',
        "/facts/{{ fact.fact_id }}/accept",
        "/facts/{{ fact.fact_id }}/reject",
        'action="/cases/{{ profile_id }}/decisions"',
        'name="if_match"',
        'name="idempotency_key"',
        "fact_etags",
        "facts_etag",
        "data-job-id",
        "Archived scheme",
        "PENDING",
        "PASS",
        "FAIL",
        "UNKNOWN",
        "informational",
        "is_closed",
        "No bulk",
    ]:
        assert needle in text, f"missing {needle} in case.html"
    assert "accept-all" not in text.lower()
    assert "accept_all" not in text.lower()


def test_decision_page_forms_and_audit() -> None:
    text = (TEMPLATES / "decision.html").read_text(encoding="utf-8")
    for needle in [
        'action="/decisions/{{ decision.decision_id }}/overrides"',
        'name="csrf_token"',
        'name="idempotency_key"',
        'name="action" value="confirm"',
        'name="action" value="request_review"',
        'name="action" value="set_outcome"',
        'name="outcome"',
        "audit_events",
        "audit_limitation",
        "chain",
        "overrides",
        "Policy citation snapshot",
        "PASS",
        "UNKNOWN",
    ]:
        assert needle in text, f"missing {needle} in decision.html"
    assert "decision.policy_citations" in text
    assert "event.event_hash" in text
    assert "event.prev_hash" in text


def test_app_js_uses_safe_dom_and_polls_jobs() -> None:
    js = APP_JS.read_text(encoding="utf-8")
    for forbidden in [
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
        "new Function",
        "http://",
        "https://",
    ]:
        assert forbidden not in js
    for needle in [
        'meta[name="csrf-token"]',
        "textContent",
        '"/api/v1/jobs/"',
        "credentials: \"same-origin\"",
        "X-POLYDAE-CSRF",
        "POLL_LIMIT_MS = 60000",
        "window.location.reload()",
        "data-job-id",
        "encodeURIComponent(jobId)",
    ]:
        assert needle in js, f"missing {needle} in app.js"


def test_css_is_offline_responsive_and_accessible() -> None:
    css = APP_CSS.read_text(encoding="utf-8")
    for forbidden in ["@import", "http://", "https://", "javascript:", "url("]:
        assert forbidden not in css
    for needle in [
        "@media",
        "prefers-reduced-motion",
        ":focus-visible",
        "skip-link",
        "mark",
        ".policy-quote",
        ".badge--pass",
        ".badge--fail",
        ".badge--unknown",
        ".badge--pending",
        ".badge--archived",
        "--bg",
        ".btn",
    ]:
        assert needle in css, f"missing {needle} in app.css"


# ---------------------------------------------------------------------------
# Rendered-template escaping and state tests
# ---------------------------------------------------------------------------

def test_base_disclaimer_fallback_is_exact_and_persistent() -> None:
    html = _env().get_template("review_queue.html").render(
        items=[], next_cursor=None, status="all", limit=20,
        csrf_token="csrf-token-test",
    )
    assert DISCLAIMER in html
    assert 'name="csrf-token" content="csrf-token-test"' in html
    assert '@media' not in html
    assert " style=" not in html


def test_review_queue_escapes_untrusted_fields_and_paginates() -> None:
    html = _env().get_template("review_queue.html").render(
        **_base_ctx(
            items=[_queue_item()],
            next_cursor="eyJvZmZzZXQiOjIwfQ",
            status="all",
            limit=20,
        )
    )
    _assert_escaped(html, "<script>alert('label')</script>")
    assert "&lt;script&gt;alert(&#39;label&#39;)&lt;/script&gt;" in html
    assert "cursor=eyJvZmZzZXQiOjIwfQ" in html
    assert 'action="/cases"' in html


def test_case_escapes_every_untrusted_surface_and_renders_forms() -> None:
    preview = NS(
        profile_id="prof_aaaaaaaaaaaa",
        scheme="PMEGP",
        as_of=date(2026, 12, 23),
        scheme_closed=False,
        stale=False,
        outcome="needs_review",
        rule_results=[],
        input_facts=[],
        missing_paths=["<script>alert('missing')</script>"],
        policy_citations=[_citation()],
    )
    note = NS(
        text="<script>alert('note')</script>",
        note_hash="sha256:" + "c" * 64,
        created_at="2026-12-23T12:00:00Z",
        retention_expires_at="2027-01-22T12:00:00Z",
    )
    job = NS(
        job_id="job_dddddddddddd",
        kind="extract_note",
        status="queued",
        error_code=None,
        profile_id="prof_aaaaaaaaaaaa",
        created_at="2026-12-23T12:00:00Z",
        updated_at="2026-12-23T12:00:00Z",
        result_ref=None,
        expires_at=None,
    )
    html = _env().get_template("case.html").render(
        **_base_ctx(
            profile=_profile(label="SYN-<script>alert('profile')</script>"),
            scheme=_scheme(),
            scheme_closed=False,
            facts=[_fact()],
            facts_etag='"facts-etag"',
            fact_etags={"fact_bbbbbbbbbbbb": '"fact-etag"'},
            note=note,
            fields=_fields(),
            preview=preview,
            rule_views=[_rule("R01", "pass"), _rule("R05", None, "informational")],
            latest_decision=NS(decision_id="dec_cccccccccccc", outcome="needs_review"),
            current_job=job,
            idempotency_key="idem-case-key",
            error=None,
        )
    )
    for payload in [
        "<script>alert('profile')</script>",
        "<script>alert('note')</script>",
        "<script>alert('value')</script>",
        "<script>alert('xss')</script>",
        "<script>alert('field')</script>",
        "<script>alert('informational')</script>",
        "<script>alert('missing')</script>",
        '<img src=x onerror="alert(1)">',
    ]:
        assert payload not in html, f"unescaped payload: {payload}"
    assert "&lt;script&gt;" in html
    assert "&lt;img" in html
    assert BADGE_TEXT in html
    assert 'data-job-id="job_dddddddddddd"' in html
    assert 'name="csrf_token"' in html
    assert 'name="if_match" value="&#34;fact-etag&#34;"' in html
    assert 'name="idempotency_key" value="idem-case-key"' in html
    assert 'href="https://example.gov.in/policy" target="_blank" rel="noopener noreferrer"' in html
    assert 'href="javascript:' not in html
    assert "javascript:alert(1)" in html
    assert "PENDING" in html
    assert "PASS" in html
    assert "informational" in html.lower()
    assert "Make decision" in html
    assert "No bulk" in html or "per-fact" in html.lower() or "each fact" in html.lower()


def test_case_archived_sisFS_is_read_only() -> None:
    html = _env().get_template("case.html").render(
        **_base_ctx(
            profile=_profile(label="SYN-ARCHIVED-01"),
            scheme=_scheme(status="closed"),
            scheme_closed=True,
            facts=[_fact(fact_id="fact_bbbbbbbbbbbb", profile_id="prof_aaaaaaaaaaaa")],
            facts_etag='"facts-etag"',
            fact_etags={"fact_bbbbbbbbbbbb": '"fact-etag"'},
            note=None,
            fields=_fields(),
            preview=None,
            rule_views=[],
            latest_decision=None,
            current_job=None,
            idempotency_key="idem-archived-key",
            error=None,
        )
    )
    assert "Archived scheme" in html
    assert "read-only" in html.lower()
    assert 'action="/cases/prof_aaaaaaaaaaaa/extract"' not in html
    assert 'action="/cases/prof_aaaaaaaaaaaa/facts/manual"' not in html
    assert "/accept" not in html or 'action="/cases/prof_aaaaaaaaaaaa/facts/' not in html
    assert 'action="/cases/prof_aaaaaaaaaaaa/facts/' not in html
    assert 'action="/cases/prof_aaaaaaaaaaaa/decisions"' not in html
    assert "<textarea" not in html
    assert "Make decision (archived)" in html
    assert "disabled" in html


def test_decision_escapes_untrusted_fields_and_renders_audit() -> None:
    rules = [
        _rule("R01", "pass"),
        _rule("R02", "unknown"),
        _rule("R03", "fail"),
        _rule("R05", None, "informational"),
    ]
    override = NS(
        override_id="ovr_eeeeeeeeeeee",
        decision_id="dec_cccccccccccc",
        actor="local-user",
        reason="<script>alert('reason')</script>",
        action="set_outcome",
        linked_decision_id="dec_ffffffffffff",
        created_at="2026-12-23T12:05:00Z",
    )
    event = NS(
        seq=1,
        ts="2026-12-23T12:00:00Z",
        type="decision.created",
        actor="local-user",
        entity_refs={"decision_id": "dec_cccccccccccc", "evil": "<script>alert('ref')</script>"},
        payload={"outcome": "needs_review", "evil": "<script>alert('payload')</script>"},
        prev_hash="0" * 64,
        event_hash="2" * 64,
        decision_payload_hash="3" * 64,
    )
    profile = _profile(label="SYN-<script>alert('decision-profile')</script>")
    html = _env().get_template("decision.html").render(
        **_base_ctx(
            decision=_decision(),
            profile=profile,
            rule_views=rules,
            overrides=[override],
            audit_events=[event],
            chain=NS(ok=False, checked=1, first_bad_seq=1, reason="event_hash_mismatch"),
            audit_limitation=AUDIT_LIMITATION,
            idempotency_key="idem-decision-key",
        )
    )
    for payload in [
        "<script>alert('xss')</script>",
        "<script>alert('reason')</script>",
        "<script>alert('ref')</script>",
        "<script>alert('payload')</script>",
        "<script>alert('decision-profile')</script>",
        "<script>alert('missing')</script>",
    ]:
        assert payload not in html, f"unescaped payload: {payload}"
    assert "&lt;script&gt;" in html
    assert BADGE_TEXT in html
    assert AUDIT_LIMITATION in html
    assert "event_hash_mismatch" in html
    assert 'action="/decisions/dec_cccccccccccc/overrides"' in html
    assert 'name="idempotency_key"' in html
    assert 'name="action" value="confirm"' in html
    assert 'name="action" value="request_review"' in html
    assert 'name="action" value="set_outcome"' in html
    assert 'name="outcome"' in html
    assert "PASS" in html and "UNKNOWN" in html and "FAIL" in html and "PENDING" in html
    assert "chain check failed" in html
    assert "linked decision" in html.lower()


def test_error_page_escapes_problem_fields() -> None:
    html = _env().get_template("error.html").render(
        **_base_ctx(
            problem={
                "type": "about:blank",
                "title": "<script>alert('title')</script>",
                "status": 422,
                "detail": MALICIOUS_IMG,
                "code": "<script>alert('code')</script>",
            }
        )
    )
    assert "<script>alert('title')</script>" not in html
    assert "<script>alert('code')</script>" not in html
    assert MALICIOUS_IMG not in html
    assert "&lt;script&gt;" in html
    assert "&lt;img" in html
    assert "422" in html
    assert "validation" not in html or "&lt;script&gt;" in html
    assert 'href="/review-queue"' in html


def test_no_rendered_template_contains_inline_script_or_style() -> None:
    html = _env().get_template("review_queue.html").render(
        **_base_ctx(items=[], next_cursor=None, status="all", limit=20)
    )
    for tag in re.findall(r"<script\b[^>]*>.*?</script>", html, flags=re.I | re.S):
        assert tag == '<script src="/static/js/app.js" defer></script>'
    assert "<style" not in html.lower()
    assert " style=" not in html.lower()
    assert "onerror=" not in html.lower()
    assert "onclick=" not in html.lower()
