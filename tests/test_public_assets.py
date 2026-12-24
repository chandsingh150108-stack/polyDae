"""Public release-asset checks: LICENSE, notices, .env.example, .gitignore, secrets."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from app.config import _ENV_MAP

ROOT = Path(__file__).resolve().parents[1]


def test_license_and_third_party_notices_are_present() -> None:
    license_path = ROOT / "LICENSE"
    notices_path = ROOT / "THIRD_PARTY_NOTICES"
    assert license_path.is_file() and notices_path.is_file()

    license_text = license_path.read_text(encoding="utf-8")
    assert "GNU GENERAL PUBLIC LICENSE" in license_text
    assert "Version 2, June 1991" in license_text
    assert "either version 2 of the License, or" in license_text
    assert "SPDX-License-Identifier: GPL-2.0-or-later" in license_text

    notices_text = notices_path.read_text(encoding="utf-8")
    assert len(notices_text.strip()) > 200
    lowered = notices_text.lower()
    for dependency in (
        "fastapi",
        "pydantic",
        "jinja2",
        "uvicorn",
        "python-multipart",
        "httpx",
        "pypdf",
        "pytest",
    ):
        assert dependency in lowered, f"missing dependency notice: {dependency}"


def test_env_example_documents_every_contract_env_key_with_safe_defaults() -> None:
    env_path = ROOT / ".env.example"
    assert env_path.is_file()
    text = env_path.read_text(encoding="utf-8")
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key.strip()] = value

    expected_keys = set(_ENV_MAP.values())
    missing = sorted(expected_keys - set(values))
    assert not missing, (
        ".env.example is missing contract environment keys: "
        + ", ".join(missing)
    )

    # Any listed network endpoint must stay loopback-only.
    for key in ("OLLAMA_HOST", "POLYDAE_ALLOWED_HOSTS"):
        if key in values and values[key]:
            entry = values[key].lower()
            assert "127.0.0.1" in entry or "localhost" in entry, (
                f"{key} is not loopback-only: {values[key]}"
            )


def test_gitignore_covers_local_secrets_and_runtime_data() -> None:
    gitignore = ROOT / ".gitignore"
    assert gitignore.is_file()
    lines = [
        line.strip()
        for line in gitignore.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    for required in (
        ".env",
        "data/",
        ".venv/",
        "__pycache__/",
        ".pytest_cache/",
    ):
        assert required in lines, f".gitignore missing: {required}"
    # Ensure .env is not re-included by a negation rule.
    assert not any(line in ("!.env", "!.env*") for line in lines)


def test_check_secrets_script_passes_on_public_repo() -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_secrets.py"), str(ROOT)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["ok"] is True
    assert report["findings"] == 0
    assert report["scanned"] > 0

    for name in ("LICENSE", "THIRD_PARTY_NOTICES", ".env.example", ".gitignore"):
        path = ROOT / name
        assert path.is_file()
        assert path.read_text(encoding="utf-8").strip()
