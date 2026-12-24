"""Application settings loaded from environment variables (contract §7).

pydantic-settings is not a runtime dependency, so environment loading is done
explicitly with os.environ and an optional local ``.env`` file.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, field_validator

_REPO_ROOT = Path(__file__).resolve().parents[1]

_ENV_MAP: dict[str, str] = {
    "data_dir": "POLYDAE_DATA_DIR",
    "db_path": "POLYDAE_DB_PATH",
    "rules_dir": "POLYDAE_RULES_DIR",
    "schemes_dir": "POLYDAE_SCHEMES_DIR",
    "templates_dir": "POLYDAE_TEMPLATES_DIR",
    "static_dir": "POLYDAE_STATIC_DIR",
    "allowed_hosts": "POLYDAE_ALLOWED_HOSTS",
    "csrf_token": "POLYDAE_CSRF_TOKEN",
    "ollama_base_url": "OLLAMA_HOST",
    "ollama_model": "POLYDAE_OLLAMA_MODEL",
    "ollama_version_pin": "POLYDAE_OLLAMA_VERSION_PIN",
    "model_digest_pin": "POLYDAE_MODEL_DIGEST_PIN",
    "db_health_timeout_s": "POLYDAE_DB_HEALTH_TIMEOUT_S",
    "llm_health_timeout_s": "POLYDAE_LLM_HEALTH_TIMEOUT_S",
    "llm_extract_timeout_s": "POLYDAE_LLM_EXTRACT_TIMEOUT_S",
    "source_ttl_days": "POLYDAE_SOURCE_TTL_DAYS",
    "note_retention_days": "POLYDAE_NOTE_RETENTION_DAYS",
    "max_upload_bytes": "POLYDAE_MAX_UPLOAD_BYTES",
    "max_note_chars": "POLYDAE_MAX_NOTE_CHARS",
    "prompt_token_budget": "POLYDAE_PROMPT_TOKEN_BUDGET",
}


def _read_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return values
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped[len("export "):].strip()
        if "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def _environment_values() -> dict[str, str]:
    dotenv = _read_dotenv(Path(".env"))
    out: dict[str, str] = {}
    for field_name, env_name in _ENV_MAP.items():
        if env_name in os.environ:
            out[field_name] = os.environ[env_name]
        elif env_name in dotenv:
            out[field_name] = dotenv[env_name]
    return out


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_dir: Path = Path("./data")
    db_path: Path = Path("./data/polydae.sqlite3")
    rules_dir: Path = _REPO_ROOT / "rules"
    schemes_dir: Path = _REPO_ROOT / "schemes"
    templates_dir: Path = _REPO_ROOT / "web" / "templates"
    static_dir: Path = _REPO_ROOT / "web" / "static"
    allowed_hosts: list[str] = ["127.0.0.1:8000", "localhost:8000"]
    csrf_token: str = "polydae-local-csrf"
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:1.5b"
    ollama_version_pin: str = ""
    model_digest_pin: str = ""
    db_health_timeout_s: float = 0.5
    llm_health_timeout_s: float = 1.0
    llm_extract_timeout_s: float = 120.0
    source_ttl_days: int = 90
    note_retention_days: int = 30
    max_upload_bytes: int = 20971520
    max_note_chars: int = 4000
    prompt_token_budget: int = 2500

    def __init__(self, **data: Any) -> None:
        env_values = _environment_values()
        merged: dict[str, Any] = {
            key: value for key, value in env_values.items() if key not in data
        }
        merged.update(data)
        super().__init__(**merged)

    @field_validator("allowed_hosts", mode="before")
    @classmethod
    def _parse_allowed_hosts(cls, value: Any) -> list[str]:
        if isinstance(value, str):
            hosts = [part.strip().lower() for part in value.split(",") if part.strip()]
        elif isinstance(value, (list, tuple)):
            hosts = [str(part).strip().lower() for part in value if str(part).strip()]
        else:
            raise ValueError("invalid_allowed_hosts")
        if not hosts:
            hosts = ["127.0.0.1:8000", "localhost:8000"]
        return hosts

    @field_validator("ollama_base_url", mode="before")
    @classmethod
    def _validate_ollama_url(cls, value: Any) -> str:
        if not isinstance(value, str):
            raise ValueError("invalid_ollama_base_url")
        raw = value.strip()
        if not raw:
            raise ValueError("invalid_ollama_base_url")
        if "://" not in raw:
            raw = "http://" + raw
        parts = urlsplit(raw)
        if parts.scheme not in ("http", "https"):
            raise ValueError("invalid_ollama_scheme")
        host = (parts.hostname or "").lower()
        if host not in ("127.0.0.1", "localhost"):
            raise ValueError("non_loopback_ollama_host")
        if parts.username is not None or parts.password is not None:
            raise ValueError("invalid_ollama_base_url")
        if parts.query or parts.fragment:
            raise ValueError("invalid_ollama_base_url")
        try:
            port = parts.port
        except ValueError as exc:
            raise ValueError("invalid_ollama_base_url") from exc
        netloc = host if port is None else f"{host}:{port}"
        path = parts.path.rstrip("/")
        return f"{parts.scheme}://{netloc}{path}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


__all__ = ["Settings", "get_settings"]
