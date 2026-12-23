#!/usr/bin/env python3
"""Scan tracked/untracked non-ignored text files for secret patterns."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "aws_access_key",
        re.compile(r"(?<![A-Z0-9])(?:AKIA|ASIA)[0-9A-Z]{16}(?![A-Z0-9])"),
    ),
    (
        "github_token",
        re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    ),
    (
        "slack_token",
        re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b"),
    ),
    (
        "openai_key",
        re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    ),
    (
        "google_api_key",
        re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    ),
    (
        "private_key_block",
        re.compile(
            r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----"
        ),
    ),
    (
        "secret_assignment",
        re.compile(
            r"(?i)\b(?:aws_secret_access_key|api[_-]?key|secret[_-]?key|password)"
            r"\s*[:=]\s*['\"][^'\"\s]{8,}['\"]"
        ),
    ),
]

_SKIP_DIRS = {
    ".git",
    ".venv",
    "__pycache__",
    ".pytest_cache",
    ".agent-workspace",
    ".worktrees",
    "data",
    "node_modules",
}


def _git_files(root: Path) -> list[Path] | None:
    try:
        proc = subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "ls-files",
                "-z",
                "--cached",
                "--others",
                "--exclude-standard",
            ],
            capture_output=True,
            check=False,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    names = [part for part in proc.stdout.split(b"\x00") if part]
    out: list[Path] = []
    for raw in names:
        try:
            rel = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        candidate = root / rel
        if candidate.is_file():
            out.append(candidate)
    return out


def _walk_files(root: Path) -> list[Path]:
    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            name for name in dirnames if name not in _SKIP_DIRS
        ]
        for filename in filenames:
            out.append(Path(dirpath) / filename)
    return out


def _is_binary(data: bytes) -> bool:
    return b"\x00" in data[:8192]


def scan_files(root: Path, files: Sequence[Path]) -> list[dict[str, object]]:
    findings: list[dict[str, object]] = []
    for path in files:
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if _is_binary(data):
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        rel = path.relative_to(root).as_posix()
        for line_no, line in enumerate(text.splitlines(), start=1):
            for name, pattern in _PATTERNS:
                if pattern.search(line):
                    findings.append(
                        {
                            "path": rel,
                            "line": line_no,
                            "pattern": name,
                        }
                    )
                    break
    return findings


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    root = Path(args[0]).resolve() if args else _REPO_ROOT
    if not root.is_dir():
        print("check_secrets: FAIL: root_not_found", file=sys.stderr)
        return 2
    files = _git_files(root)
    if files is None:
        files = _walk_files(root)
    findings = scan_files(root, files)
    if findings:
        for finding in findings:
            print(
                f"check_secrets: FAIL: {finding['path']}:{finding['line']}:"
                f"{finding['pattern']}",
                file=sys.stderr,
            )
        return 1
    print(json.dumps({"ok": True, "scanned": len(files), "findings": 0}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
