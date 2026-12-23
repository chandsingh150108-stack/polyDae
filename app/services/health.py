"""Health checks for DB and loopback Ollama (contract §5)."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from app.config import Settings, get_settings
from app.domain.models import (
    DISCLAIMER_VERSION,
    ENGINE_VERSION,
    DbHealth,
    HealthComponents,
    HealthPins,
    HealthResponse,
    LlmHealth,
)
from app.extraction.client import LlmUnavailableError, OllamaClient
from app.rules.loader import load_rule_envelopes

APP_VERSION = "0.1.0"


def _check_db(settings: Settings) -> DbHealth:
    started = time.perf_counter()
    db_path = Path(settings.db_path)
    timeout = float(settings.db_health_timeout_s)
    try:
        if not db_path.is_file():
            raise sqlite3.OperationalError("db_missing")
        conn = sqlite3.connect(str(db_path), timeout=timeout)
        try:
            conn.execute(
                f"PRAGMA busy_timeout = {max(1, int(timeout * 1000))}"
            )
            conn.execute("SELECT 1").fetchone()
        finally:
            conn.close()
        latency = (time.perf_counter() - started) * 1000.0
        return DbHealth(ok=True, latency_ms=round(latency, 3), error_code=None)
    except Exception:
        latency = (time.perf_counter() - started) * 1000.0
        return DbHealth(
            ok=False,
            latency_ms=round(latency, 3),
            error_code="db_unavailable",
        )


def _check_llm(settings: Settings) -> LlmHealth:
    started = time.perf_counter()
    try:
        client = OllamaClient(
            settings.ollama_base_url,
            settings.ollama_model,
            health_timeout_s=settings.llm_health_timeout_s,
            extract_timeout_s=settings.llm_extract_timeout_s,
        )
        try:
            status = client.preflight()
        finally:
            try:
                client.close()
            except Exception:
                pass
        latency = (time.perf_counter() - started) * 1000.0
        ok = bool(status.reachable and status.model_present)
        mode = status.mode if ok else "unknown"
        return LlmHealth(
            ok=ok,
            base_url=settings.ollama_base_url,
            model=settings.ollama_model,
            mode=mode,
            latency_ms=round(latency, 3),
            error_code=None if ok else "llm_unavailable",
        )
    except LlmUnavailableError:
        latency = (time.perf_counter() - started) * 1000.0
        return LlmHealth(
            ok=False,
            base_url=settings.ollama_base_url,
            model=settings.ollama_model,
            mode="unknown",
            latency_ms=round(latency, 3),
            error_code="llm_unavailable",
        )
    except Exception:
        latency = (time.perf_counter() - started) * 1000.0
        return LlmHealth(
            ok=False,
            base_url=settings.ollama_base_url,
            model=settings.ollama_model,
            mode="unknown",
            latency_ms=round(latency, 3),
            error_code="llm_unavailable",
        )


def _rule_set_version(settings: Settings) -> str | None:
    try:
        envelopes = load_rule_envelopes(settings.rules_dir)
        versions = {env.version for env in envelopes.values()}
        if len(versions) == 1:
            return next(iter(versions))
        return None
    except Exception:
        return None


def check_health(settings: Settings | None = None) -> HealthResponse:
    settings = settings or get_settings()
    try:
        db_health = _check_db(settings)
    except Exception:
        db_health = DbHealth(ok=False, latency_ms=0.0, error_code="db_unavailable")
    try:
        llm_health = _check_llm(settings)
    except Exception:
        llm_health = LlmHealth(
            ok=False,
            base_url=settings.ollama_base_url,
            model=settings.ollama_model,
            mode="unknown",
            latency_ms=0.0,
            error_code="llm_unavailable",
        )
    pins = HealthPins(
        app_version=APP_VERSION,
        engine_version=ENGINE_VERSION,
        rule_set_version=_rule_set_version(settings),
        ollama_version_pin=settings.ollama_version_pin or None,
        model_digest_pin=settings.model_digest_pin or None,
        disclaimer_version=DISCLAIMER_VERSION,
    )
    overall = "ok" if (db_health.ok and llm_health.ok) else "degraded"
    return HealthResponse(
        status=overall,
        components=HealthComponents(db=db_health, llm=llm_health),
        pins=pins,
    )


__all__ = ["APP_VERSION", "check_health"]
