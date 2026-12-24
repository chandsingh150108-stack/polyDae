from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "http://127.0.0.1:8000"
CSRF = "security-test-token"
SAME_ORIGIN = {"Origin": BASE_URL, "Sec-Fetch-Site": "same-origin"}


def make_settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        db_path=tmp_path / "data" / "polydae.sqlite3",
        rules_dir=REPO_ROOT / "rules",
        schemes_dir=REPO_ROOT / "schemes",
        templates_dir=REPO_ROOT / "web" / "templates",
        static_dir=REPO_ROOT / "web" / "static",
        allowed_hosts=["127.0.0.1:8000", "localhost:8000"],
        csrf_token=CSRF,
        llm_health_timeout_s=0.05,
    )


@pytest.fixture()
def client(tmp_path: Path):
    app = create_app(make_settings(tmp_path))
    with TestClient(app, base_url=BASE_URL, raise_server_exceptions=False) as c:
        yield c


def assert_security_headers(response) -> None:
    csp = response.headers.get("content-security-policy", "")
    assert "default-src 'self'" in csp
    assert "script-src 'self'" in csp
    assert "object-src 'none'" in csp
    assert "frame-ancestors 'none'" in csp
    assert response.headers.get("x-content-type-options") == "nosniff"
    assert response.headers.get("referrer-policy") == "no-referrer"
    assert "access-control-allow-origin" not in {
        k.lower() for k in response.headers.keys()
    }


def test_host_allowlist_and_security_headers_on_all_responses(client) -> None:
    r = client.get("/api/v1/health", headers={"Host": "evil.example"})
    assert r.status_code == 400
    assert r.json()["code"] == "invalid_host"
    assert_security_headers(r)

    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert_security_headers(r)

    r = client.get("/review-queue")
    assert r.status_code == 200
    assert_security_headers(r)

    r = client.get("/static/css/app.css")
    assert r.status_code == 200
    assert_security_headers(r)

    r = client.get("/api/v1/missing")
    assert r.status_code == 404
    assert_security_headers(r)

    r = client.get("/review-queue", headers={"Origin": "http://evil.example"})
    assert r.status_code == 200
    assert "access-control-allow-origin" not in {
        k.lower() for k in r.headers.keys()
    }


def test_csrf_header_origin_and_sec_fetch_site_checks(client) -> None:
    body = {
        "synthetic_label": "SYN-SEC-01",
        "scheme": "PMEGP",
        "state": "UP",
        "as_of": "2026-12-23",
    }

    # Missing CSRF header.
    r = client.post("/api/v1/profiles", json=body, headers=SAME_ORIGIN)
    assert r.status_code == 403 and r.json()["code"] == "csrf_failed"
    assert_security_headers(r)

    # Wrong CSRF header.
    r = client.post(
        "/api/v1/profiles",
        json=body,
        headers={**SAME_ORIGIN, "X-POLYDAE-CSRF": "wrong"},
    )
    assert r.status_code == 403 and r.json()["code"] == "csrf_failed"

    # Missing Origin.
    r = client.post(
        "/api/v1/profiles",
        json=body,
        headers={"Sec-Fetch-Site": "same-origin", "X-POLYDAE-CSRF": CSRF},
    )
    assert r.status_code == 403

    # Cross origin.
    r = client.post(
        "/api/v1/profiles",
        json=body,
        headers={
            "Origin": "http://evil.example",
            "Sec-Fetch-Site": "same-origin",
            "X-POLYDAE-CSRF": CSRF,
        },
    )
    assert r.status_code == 403

    # Cross-site Sec-Fetch-Site.
    r = client.post(
        "/api/v1/profiles",
        json=body,
        headers={
            "Origin": BASE_URL,
            "Sec-Fetch-Site": "cross-site",
            "X-POLYDAE-CSRF": CSRF,
        },
    )
    assert r.status_code == 403

    # Valid header path succeeds.
    r = client.post(
        "/api/v1/profiles",
        json=body,
        headers={**SAME_ORIGIN, "X-POLYDAE-CSRF": CSRF},
    )
    assert r.status_code == 201


def test_csrf_form_token_for_browser_posts(client) -> None:
    r = client.get("/review-queue")
    assert r.status_code == 200
    match = re.search(r'name="csrf_token" value="([^"]*)"', r.text)
    assert match and match.group(1) == CSRF
    token = match.group(1)

    form = {
        "csrf_token": token,
        "synthetic_label": "SYN-SEC-FORM-01",
        "scheme": "PMEGP",
        "state": "UP",
        "as_of": "2026-12-23",
    }
    r = client.post(
        "/cases",
        data=form,
        headers=SAME_ORIGIN,
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert r.headers["location"].startswith("/cases/prof_")

    bad = dict(form)
    bad["csrf_token"] = "wrong"
    r = client.post(
        "/cases", data=bad, headers=SAME_ORIGIN, follow_redirects=False
    )
    assert r.status_code == 403
    assert_security_headers(r)

    missing = {k: v for k, v in form.items() if k != "csrf_token"}
    r = client.post(
        "/cases", data=missing, headers=SAME_ORIGIN, follow_redirects=False
    )
    assert r.status_code == 403

    # Even a valid form token needs same-origin headers.
    r = client.post(
        "/cases",
        data={**form, "synthetic_label": "SYN-SEC-FORM-02"},
        headers={"Origin": "http://evil.example", "Sec-Fetch-Site": "same-origin"},
        follow_redirects=False,
    )
    assert r.status_code == 403

    # Sec-Fetch-Site may be absent for browser-like clients.
    r = client.post(
        "/cases",
        data={**form, "synthetic_label": "SYN-SEC-FORM-03"},
        headers={"Origin": BASE_URL},
        follow_redirects=False,
    )
    assert r.status_code == 303


def test_error_pages_are_html_and_have_security_headers(client) -> None:
    r = client.get("/cases/prof_ffffffffffff")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("text/html")
    assert "prof_ffffffffffff" not in r.text
    assert_security_headers(r)
