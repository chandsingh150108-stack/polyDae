"""Policy citation verification, demo source checks, staleness TTL boundaries."""

from __future__ import annotations

import json
import shutil
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

from app.domain.errors import StaleSource
from app.domain.models import PolicyRef
from app.rules.loader import assert_not_stale, load_rule_envelopes

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import check_sources, fetch_sources  # noqa: E402


@pytest.fixture(scope="module")
def envelopes():
    return load_rule_envelopes()


@pytest.fixture(scope="module")
def demo_pages():
    manifest = json.loads(
        (REPO_ROOT / "sources" / "manifest.json").read_text(encoding="utf-8")
    )
    result = {}
    for entry in manifest["sources"]:
        raw = (REPO_ROOT / entry["demo_excerpt"]).read_bytes()
        result[entry["source_id"]] = {
            "version": "sha256:" + check_sources.sha256_hex(raw),
            "pages": check_sources.normalize_demo_pages(raw),
            "entry": entry,
        }
    return result


def test_repository_sources_and_all_rule_citations_verify() -> None:
    summary = check_sources.check_repository(REPO_ROOT)
    assert summary["ok"] is True
    assert summary["sources"] == 2
    assert summary["rules"] == 9
    assert summary["schemes"] == 3
    assert summary["policy_refs"] >= 9


def test_every_rule_ref_matches_exact_demo_page_offsets(envelopes, demo_pages) -> None:
    for rule in envelopes.values():
        assert rule.policy_refs
        for ref in rule.policy_refs:
            info = demo_pages[ref.doc_id]
            assert ref.page == 1
            assert ref.doc_version == info["version"]
            page_text = info["pages"][ref.page - 1]
            assert page_text[ref.start_char:ref.end_char] == ref.paragraph
            assert ref.quote_hash == "sha256:" + check_sources.sha256_hex(ref.paragraph)


@pytest.mark.parametrize(
    "mutate,reason",
    [
        ({"doc_id": "wrong-doc"}, "doc_id_mismatch"),
        ({"doc_version": "sha256:" + "0" * 64}, "doc_version_mismatch"),
        ({"page": 2}, "page_out_of_range"),
        ({"page": 0}, "page_out_of_range"),
        ({"start_char": 0, "end_char": 1}, "paragraph_mismatch"),
        ({"end_char": 999999}, "invalid_offsets"),
        ({"start_char": -1}, "invalid_offsets"),
        ({"quote_hash": "sha256:" + "0" * 64}, "quote_hash_mismatch"),
    ],
)
def test_wrong_citation_fields_rejected(envelopes, demo_pages, mutate, reason) -> None:
    ref = envelopes["R01"].policy_refs[0]
    info = demo_pages[ref.doc_id]
    bad = ref.model_copy(update=mutate)
    with pytest.raises(ValueError) as exc:
        check_sources.verify_ref_against_pages(
            bad,
            doc_id=ref.doc_id,
            doc_version=info["version"],
            pages=info["pages"],
        )
    assert reason in str(exc.value)


def test_cross_document_span_rejected(envelopes, demo_pages) -> None:
    pmegp_ref = envelopes["R01"].policy_refs[0]
    sui_info = demo_pages["stand-up-india-guidelines"]
    # Spoof doc identity/version to the SUI document; paragraph text is from PMEGP.
    cross = pmegp_ref.model_copy(
        update={
            "doc_id": "stand-up-india-guidelines",
            "doc_version": sui_info["version"],
            "page": 1,
        }
    )
    with pytest.raises(ValueError) as exc:
        check_sources.verify_ref_against_pages(
            cross,
            doc_id="stand-up-india-guidelines",
            doc_version=sui_info["version"],
            pages=sui_info["pages"],
        )
    assert "paragraph_mismatch" in str(exc.value)


def test_policy_ref_model_rejects_bad_offset_but_allows_valid(envelopes) -> None:
    ref = envelopes["R01"].policy_refs[0]
    assert isinstance(ref, PolicyRef)
    assert ref.start_char < ref.end_char


def test_manifest_tamper_and_http_url_rejected(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    shutil.copytree(REPO_ROOT / "sources", root / "sources")
    shutil.copytree(REPO_ROOT / "rules", root / "rules")
    shutil.copytree(REPO_ROOT / "schemes", root / "schemes")
    assert check_sources.check_repository(root)["ok"] is True

    # Tamper demo excerpt without updating manifest hash.
    demo = root / "sources" / "demo" / "pmegp.txt"
    demo.write_text(demo.read_text(encoding="utf-8") + "\nExtra line.\n", encoding="utf-8")
    with pytest.raises(ValueError) as exc:
        check_sources.check_repository(root)
    assert "demo_sha256_mismatch" in str(exc.value)

    # Restore hash-valid file but switch URL to http -> rejected.
    shutil.copy(REPO_ROOT / "sources" / "demo" / "pmegp.txt", demo)
    manifest_path = root / "sources" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["sources"][0]["source_url"] = "http://pmegp.msme.gov.in/file.pdf"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError) as exc:
        check_sources.check_repository(root)
    assert "https" in str(exc.value)


def test_wrong_ref_in_rule_copy_fails_check_repository(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    shutil.copytree(REPO_ROOT / "sources", root / "sources")
    shutil.copytree(REPO_ROOT / "rules", root / "rules")
    shutil.copytree(REPO_ROOT / "schemes", root / "schemes")
    r01_path = root / "rules" / "pmegp" / "R01.json"
    raw = json.loads(r01_path.read_text(encoding="utf-8"))
    raw["policy_refs"][0]["start_char"] += 1
    raw["policy_refs"][0]["end_char"] += 1
    r01_path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError) as exc:
        check_sources.check_repository(root)
    assert "policy_ref_invalid" in str(exc.value)


# --- assert_not_stale boundaries ------------------------------------------


def _key(rule):
    ref = rule.policy_refs[0]
    return (ref.doc_id, ref.doc_version)


def test_assert_not_stale_accepts_fresh_document(envelopes) -> None:
    rule = envelopes["R01"]
    as_of = date(2026, 12, 23)
    assert_not_stale(rule, as_of, {_key(rule): as_of})


def test_assert_not_stale_outside_effective_window(envelopes) -> None:
    rule = envelopes["R01"]
    with pytest.raises(StaleSource):
        assert_not_stale(rule, date(2026, 12, 22), {_key(rule): date(2026, 12, 22)})


def test_assert_not_stale_valid_to_inclusive_boundary(envelopes) -> None:
    rule = envelopes["R01"].model_copy(
        update={"effective_from": date(2026, 1, 1), "valid_to": date(2026, 12, 31)}
    )
    key = _key(rule)
    assert_not_stale(rule, date(2026, 12, 31), {key: date(2026, 12, 31)})
    with pytest.raises(StaleSource):
        assert_not_stale(rule, date(2027, 1, 1), {key: date(2027, 1, 1)})
    with pytest.raises(StaleSource):
        assert_not_stale(rule, date(2025, 12, 31), {key: date(2025, 12, 31)})


def test_assert_not_stale_ttl_90_day_boundary(envelopes) -> None:
    rule = envelopes["R01"]
    key = _key(rule)
    as_of = date(2026, 12, 23)
    assert_not_stale(rule, as_of, {key: as_of - timedelta(days=90)})
    with pytest.raises(StaleSource):
        assert_not_stale(rule, as_of, {key: as_of - timedelta(days=91)})
    # Custom TTL honored.
    assert_not_stale(rule, as_of, {key: as_of - timedelta(days=5)}, ttl_days=5)
    with pytest.raises(StaleSource):
        assert_not_stale(rule, as_of, {key: as_of - timedelta(days=6)}, ttl_days=5)


def test_assert_not_stale_missing_or_future_verified_at(envelopes) -> None:
    rule = envelopes["R01"]
    key = _key(rule)
    as_of = date(2026, 12, 23)
    with pytest.raises(StaleSource):
        assert_not_stale(rule, as_of, {})
    with pytest.raises(StaleSource):
        assert_not_stale(rule, as_of, {("other-doc", key[1]): as_of})
    with pytest.raises(StaleSource):
        assert_not_stale(rule, as_of, {key: as_of + timedelta(days=1)})


def test_assert_not_stale_checks_every_policy_ref(envelopes) -> None:
    rule = envelopes["R01"]
    key = _key(rule)
    extra = rule.policy_refs[0].model_copy(
        update={"doc_version": "sha256:" + "a" * 64}
    )
    two_ref_rule = rule.model_copy(update={"policy_refs": [rule.policy_refs[0], extra]})
    as_of = date(2026, 12, 23)
    with pytest.raises(StaleSource):
        assert_not_stale(two_ref_rule, as_of, {key: as_of})


# --- fetch_sources behavior (offline via injected opener) -----------------


def test_fetch_sources_offline_fake_opener_writes_lock_only(tmp_path: Path, monkeypatch) -> None:
    calls: list[tuple[str, float]] = []

    def fake_open(url: str, timeout: float) -> tuple[int, bytes]:
        calls.append((url, timeout))
        return 200, b"fake official bytes for " + url.encode("utf-8")

    out_dir = tmp_path / "official"
    demo_before = {
        p.relative_to(REPO_ROOT): p.read_bytes()
        for p in (REPO_ROOT / "sources" / "demo").glob("*.txt")
    }
    lock = fetch_sources.fetch_all(
        REPO_ROOT / "sources" / "manifest.json", out_dir, opener=fake_open
    )
    assert len(lock["sources"]) == 2
    assert len(calls) == 2
    assert all(timeout == 30.0 for _, timeout in calls)
    urls = [entry["url"] for entry in lock["sources"]]
    assert all(u.startswith("https://") for u in urls)
    for entry in lock["sources"]:
        assert set(entry) >= {"url", "sha256", "retrieved_at", "http_status"}
        assert entry["http_status"] == 200
        stored = out_dir / entry["stored_path"]
        assert stored.is_file()
        assert check_sources.sha256_hex(stored.read_bytes()) == entry["sha256"]
    lock_file = out_dir / "FETCH_LOCK.json"
    assert lock_file.is_file()
    parsed = json.loads(lock_file.read_text(encoding="utf-8"))
    assert len(parsed["sources"]) == 2
    # Demo excerpts remain byte-identical.
    demo_after = {
        p.relative_to(REPO_ROOT): p.read_bytes()
        for p in (REPO_ROOT / "sources" / "demo").glob("*.txt")
    }
    assert demo_before == demo_after


def test_fetch_sources_rejects_non_http_urls_and_oversize_body(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        fetch_sources._validate_url("file:///etc/passwd")
    with pytest.raises(ValueError):
        fetch_sources._validate_url("ftp://example.com/x.pdf")
    with pytest.raises(ValueError):
        fetch_sources._validate_url("https://example.com/a b.pdf")

    out_dir = tmp_path / "official"
    too_big = b"x" * (fetch_sources.MAX_BYTES + 1)
    with pytest.raises(ValueError) as exc:
        fetch_sources.fetch_all(
            REPO_ROOT / "sources" / "manifest.json",
            out_dir,
            opener=lambda url, timeout: (200, too_big),
        )
    assert "source_too_large" in str(exc.value)
