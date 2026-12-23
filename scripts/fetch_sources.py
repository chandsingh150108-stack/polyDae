#!/usr/bin/env python3
"""Optional curator-only official source fetcher (never imported by app runtime).

Reads sources/manifest.json and downloads only the official http(s) source URLs
into sources/official/ with a local FETCH_LOCK.json. Never modifies demo
excerpts, rules, or data/. Enforces a 20MB cap and 30s timeout per request.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

_REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = _REPO_ROOT / "sources" / "manifest.json"
OUT_DIR = _REPO_ROOT / "sources" / "official"
MAX_BYTES = 20 * 1024 * 1024
TIMEOUT_S = 30.0
_SOURCE_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")

# opener(url, timeout) -> (http_status, body_bytes)
Opener = Callable[[str, float], tuple[int, bytes]]


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def _validate_url(url: object) -> str:
    if not isinstance(url, str) or not url or any(ch.isspace() for ch in url):
        raise ValueError("invalid_source_url")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("invalid_source_url")
    return url


def _default_open(url: str, timeout: float) -> tuple[int, bytes]:
    request = Request(
        url,
        headers={"User-Agent": "polyDae-source-curator/0.1 (curator-only)"},
    )
    with urlopen(request, timeout=timeout) as response:  # noqa: S310 - manifest allowlist
        status = int(getattr(response, "status", 200))
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = response.read(1024 * 64)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_BYTES:
                raise ValueError("source_too_large")
            chunks.append(chunk)
        return status, b"".join(chunks)


def _load_manifest(manifest_path: Path) -> list[dict[str, Any]]:
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid_manifest_json") from exc
    if not isinstance(manifest, dict) or not isinstance(
        manifest.get("sources"), list
    ):
        raise ValueError("invalid_manifest")
    entries: list[dict[str, Any]] = []
    for raw in manifest["sources"]:
        if not isinstance(raw, dict):
            raise ValueError("invalid_manifest_entry")
        source_id = raw.get("source_id")
        if not isinstance(source_id, str) or not _SOURCE_ID_RE.match(source_id):
            raise ValueError("invalid_source_id")
        if source_id in ("", ".", "..") or ".." in source_id:
            raise ValueError("invalid_source_id")
        url = _validate_url(raw.get("source_url"))
        entries.append({"source_id": source_id, "url": url, "scheme": raw.get("scheme")})
    return entries


def fetch_all(
    manifest_path: Path | str = MANIFEST_PATH,
    out_dir: Path | str = OUT_DIR,
    *,
    opener: Opener | None = None,
) -> dict[str, Any]:
    """Fetch manifest official URLs into out_dir and write FETCH_LOCK.json."""
    entries = _load_manifest(Path(manifest_path))
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    try:
        out.chmod(0o700)
    except OSError:
        pass
    open_fn = opener or _default_open
    lock_entries: list[dict[str, Any]] = []
    for entry in entries:
        source_id = str(entry["source_id"])
        url = str(entry["url"])
        status, body = open_fn(url, TIMEOUT_S)
        if len(body) > MAX_BYTES:
            raise ValueError("source_too_large")
        digest = hashlib.sha256(body).hexdigest()
        retrieved_at = _utc_now()
        filename = f"{source_id}.bin"
        target = out / filename
        target.write_bytes(body)
        try:
            target.chmod(0o600)
        except OSError:
            pass
        lock_entries.append(
            {
                "source_id": source_id,
                "url": url,
                "http_status": int(status),
                "sha256": digest,
                "bytes": len(body),
                "retrieved_at": retrieved_at,
                "stored_path": filename,
            }
        )
    lock = {"retrieved_at": _utc_now(), "sources": lock_entries}
    lock_path = out / "FETCH_LOCK.json"
    lock_path.write_text(
        json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    try:
        lock_path.chmod(0o600)
    except OSError:
        pass
    return lock


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Optional curator-only fetch of official source URLs"
    )
    parser.add_argument("--manifest", default=str(MANIFEST_PATH))
    parser.add_argument("--out-dir", default=str(OUT_DIR))
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        lock = fetch_all(args.manifest, args.out_dir)
    except Exception as exc:  # noqa: BLE001 - sanitized CLI error
        print(f"fetch_sources: FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"ok": True, "fetched": len(lock["sources"])}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
