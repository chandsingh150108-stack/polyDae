#!/usr/bin/env python3
"""Offline verifier for source manifest, demo excerpts, and rule policy refs.

Never performs network I/O. Verifies:
- manifest structure, https source URLs, demo file hashes and headers;
- source_id 1:1 correspondence with rule doc_id values;
- every rule policy reference matches normalized demo page text/offsets/hash;
- rules and schemes validate (via app.rules.loader).
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from app.domain.models import PolicyRef  # noqa: E402
from app.rules.loader import (  # noqa: E402
    load_rule_envelopes,
    load_schemes,
    verify_rule_set,
)

REPO_ROOT = _REPO_ROOT
MANIFEST_PATH = REPO_ROOT / "sources" / "manifest.json"


def sha256_hex(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def normalize_demo_pages(raw_bytes: bytes) -> list[str]:
    """Normalize CRLF/CR to LF and split pages on form-feed (1-based pages)."""
    text = raw_bytes.decode("utf-8")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text.split("\f")


def _is_sha256_hex(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(ch in "0123456789abcdef" for ch in value)
    )


def _is_sha256_ref(value: object) -> bool:
    return (
        isinstance(value, str)
        and value.startswith("sha256:")
        and _is_sha256_hex(value[len("sha256:"):])
    )


def _header_end(page_text: str) -> int:
    """Return char offset after the leading attribution header block."""
    pos = 0
    for line in page_text.splitlines(keepends=True):
        if line.startswith("#"):
            pos += len(line)
            continue
        break
    return pos


def verify_ref_against_pages(
    ref: PolicyRef,
    *,
    doc_id: str,
    doc_version: str,
    pages: Sequence[str],
) -> None:
    """Raise ValueError(reason) when a PolicyRef does not match demo pages."""
    if ref.doc_id != doc_id:
        raise ValueError("doc_id_mismatch")
    if ref.doc_version != doc_version:
        raise ValueError("doc_version_mismatch")
    if ref.page < 1 or ref.page > len(pages):
        raise ValueError("page_out_of_range")
    page_text = pages[ref.page - 1]
    if (
        isinstance(ref.start_char, bool)
        or isinstance(ref.end_char, bool)
        or ref.start_char < 0
        or ref.end_char <= ref.start_char
        or ref.end_char > len(page_text)
    ):
        raise ValueError("invalid_offsets")
    if page_text[ref.start_char:ref.end_char] != ref.paragraph:
        raise ValueError("paragraph_mismatch")
    if ref.quote_hash != "sha256:" + sha256_hex(ref.paragraph):
        raise ValueError("quote_hash_mismatch")


def _check_url(url: object) -> str:
    if not isinstance(url, str) or not url or any(ch.isspace() for ch in url):
        raise ValueError("invalid_source_url")
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.netloc:
        raise ValueError("source_url_must_be_https")
    return url


def _check_manifest_entry(entry: object) -> dict[str, Any]:
    if not isinstance(entry, Mapping):
        raise ValueError("invalid_manifest_entry")
    required = (
        "source_id",
        "title",
        "source_url",
        "license",
        "scheme",
        "demo_excerpt",
        "demo_sha256",
        "as_of",
    )
    for key in required:
        if key not in entry:
            raise ValueError(f"manifest_missing:{key}")
    source_id = entry["source_id"]
    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError("invalid_source_id")
    for key in ("title", "license"):
        if not isinstance(entry[key], str) or not entry[key].strip():
            raise ValueError(f"invalid_{key}")
    if entry["scheme"] not in ("PMEGP", "SUI", "SISFS"):
        raise ValueError("invalid_scheme")
    _check_url(entry["source_url"])
    if not _is_sha256_hex(entry["demo_sha256"]):
        raise ValueError("invalid_demo_sha256")
    as_of = entry["as_of"]
    if not isinstance(as_of, str):
        raise ValueError("invalid_as_of")
    try:
        date.fromisoformat(as_of)
    except ValueError as exc:
        raise ValueError("invalid_as_of") from exc
    excerpt = entry["demo_excerpt"]
    if not isinstance(excerpt, str) or not excerpt.strip():
        raise ValueError("invalid_demo_excerpt")
    return dict(entry)


def _check_demo_file(
    entry: Mapping[str, Any], root: Path
) -> tuple[bytes, list[str], str]:
    rel = Path(str(entry["demo_excerpt"]))
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError("invalid_demo_excerpt_path")
    path = root / rel
    if not path.is_file():
        raise ValueError(f"missing_demo_excerpt:{rel.as_posix()}")
    raw = path.read_bytes()
    digest = sha256_hex(raw)
    if digest != entry["demo_sha256"]:
        raise ValueError(f"demo_sha256_mismatch:{rel.as_posix()}")
    pages = normalize_demo_pages(raw)
    if not pages or not pages[0].strip():
        raise ValueError(f"empty_demo_excerpt:{rel.as_posix()}")
    header_lines = pages[0].splitlines()
    for prefix in ("# Title:", "# Source-URL:", "# License:", "# Note:"):
        if not any(line.startswith(prefix) for line in header_lines):
            raise ValueError(f"missing_header:{prefix}")
    source_url_line = next(
        (line for line in header_lines if line.startswith("# Source-URL:")), ""
    )
    header_url = source_url_line.split(":", 1)[1].strip() if ":" in source_url_line else ""
    if header_url != entry["source_url"]:
        raise ValueError("header_source_url_mismatch")
    return raw, pages, "sha256:" + digest


def check_repository(root: Path | str = REPO_ROOT) -> dict[str, object]:
    """Run all offline source/citation checks; raise ValueError on any failure."""
    base = Path(root)
    manifest_path = base / "sources" / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid_manifest_json") from exc
    if not isinstance(manifest, Mapping):
        raise ValueError("invalid_manifest")
    sources_raw = manifest.get("sources")
    if not isinstance(sources_raw, list) or not sources_raw:
        raise ValueError("invalid_manifest_sources")

    entries: dict[str, dict[str, Any]] = {}
    demo: dict[str, tuple[bytes, list[str], str]] = {}
    for raw_entry in sources_raw:
        entry = _check_manifest_entry(raw_entry)
        source_id = str(entry["source_id"])
        if source_id in entries:
            raise ValueError(f"duplicate_source_id:{source_id}")
        entries[source_id] = entry
        demo[source_id] = _check_demo_file(entry, base)

    if len(entries) != len(sources_raw):
        raise ValueError("duplicate_source_id")

    envelopes = load_rule_envelopes(base / "rules")
    schemes = load_schemes(base / "schemes")
    verify_rule_set(envelopes, schemes)

    referenced_doc_ids = {
        ref.doc_id for env in envelopes.values() for ref in env.policy_refs
    }
    if referenced_doc_ids != set(entries):
        raise ValueError("manifest_rule_doc_id_mismatch")

    ref_count = 0
    for rule_id, env in envelopes.items():
        for index, ref in enumerate(env.policy_refs):
            entry = entries.get(ref.doc_id)
            if entry is None:
                raise ValueError(f"unknown_doc_id:{ref.doc_id}")
            if str(entry["scheme"]) != env.scheme.value:
                raise ValueError(f"scheme_mismatch:{rule_id}")
            _raw, pages, doc_version = demo[ref.doc_id]
            try:
                verify_ref_against_pages(
                    ref,
                    doc_id=ref.doc_id,
                    doc_version=doc_version,
                    pages=pages,
                )
            except ValueError as exc:
                raise ValueError(
                    f"policy_ref_invalid:{rule_id}[{index}]:{exc}"
                ) from exc
            header_end = _header_end(pages[ref.page - 1])
            if ref.start_char < header_end:
                raise ValueError(f"policy_ref_before_header:{rule_id}[{index}]")
            ref_count += 1

    return {
        "ok": True,
        "sources": len(entries),
        "rules": len(envelopes),
        "schemes": len(schemes),
        "policy_refs": ref_count,
        "demo_sha256": {
            source_id: entry["demo_sha256"] for source_id, entry in entries.items()
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    root = Path(args[0]) if args else REPO_ROOT
    try:
        summary = check_repository(root)
    except (ValueError, OSError) as exc:
        print(f"check_sources: FAIL: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
