"""FastAPI application factory and process entrypoint (contract §5)."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader, select_autoescape
from starlette.templating import Jinja2Templates

from app.api.errors import register_error_handlers
from app.api.security import SecurityMiddleware
from app.api.v1 import router as api_router
from app.api.web import router as web_router
from app.config import Settings, get_settings
from app.db.connection import connect, init_db
from app.extraction.client import OllamaClient
from app.rules.loader import (
    load_rule_envelopes,
    load_schemes,
    verify_rule_set,
)
from app.services.policy import PolicyService


def _ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        data_dir = Path(settings.data_dir)
        _ensure_dir(data_dir)
        _ensure_dir(data_dir / "documents")
        init_db(Path(settings.db_path))
        envelopes = load_rule_envelopes(settings.rules_dir)
        schemes = load_schemes(settings.schemes_dir)
        verify_rule_set(envelopes, schemes)
        conn = connect(Path(settings.db_path))
        try:
            PolicyService(conn, settings=settings).purge_expired()
        finally:
            conn.close()
        yield

    application = FastAPI(
        title="polyDae",
        version="0.1.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        debug=False,
        lifespan=lifespan,
    )
    application.state.settings = settings
    default_client = OllamaClient(
        settings.ollama_base_url,
        settings.ollama_model,
        health_timeout_s=settings.llm_health_timeout_s,
        extract_timeout_s=settings.llm_extract_timeout_s,
    )
    application.state.ollama_client = default_client
    application.state._default_ollama_client = default_client
    template_env = Environment(
        loader=FileSystemLoader(str(settings.templates_dir)),
        autoescape=select_autoescape(["html", "xml"]),
        trim_blocks=False,
        lstrip_blocks=False,
    )
    application.state.templates = Jinja2Templates(env=template_env)

    register_error_handlers(application)
    application.add_middleware(SecurityMiddleware, settings=settings)
    application.include_router(api_router)
    application.include_router(web_router)
    application.mount(
        "/static",
        StaticFiles(directory=str(settings.static_dir), check_dir=False),
        name="static",
    )
    return application


app = create_app(Settings())

__all__ = ["app", "create_app"]
