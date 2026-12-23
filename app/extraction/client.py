"""Loopback-only Ollama HTTP client (contract §5)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx


class LlmUnavailableError(Exception):
    """Raised when the local Ollama endpoint is unreachable or misbehaves."""


@dataclass(frozen=True)
class LlmStatus:
    reachable: bool
    model_present: bool
    model: str
    mode: Literal["gpu", "cpu", "unknown"]
    ollama_version: str | None = None


def _normalize_base_url(base_url: str) -> str:
    raw = str(base_url or "").strip()
    if not raw:
        raise ValueError("invalid_ollama_base_url")
    if "://" not in raw:
        raw = "http://" + raw
    parts = urlsplit(raw)
    host = (parts.hostname or "").lower()
    if host not in ("127.0.0.1", "localhost"):
        raise ValueError("non_loopback_ollama_host")
    if parts.scheme not in ("http", "https"):
        raise ValueError("invalid_ollama_scheme")
    if parts.query or parts.fragment:
        raise ValueError("invalid_ollama_base_url")
    if parts.username is not None or parts.password is not None:
        raise ValueError("invalid_ollama_base_url")
    netloc = host if parts.port is None else f"{host}:{parts.port}"
    return f"{parts.scheme}://{netloc}{parts.path.rstrip('/')}"


class OllamaClient:
    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        health_timeout_s: float = 1.0,
        extract_timeout_s: float = 120.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.base_url = _normalize_base_url(base_url)
        self.model = model
        self.health_timeout_s = float(health_timeout_s)
        self.extract_timeout_s = float(extract_timeout_s)
        if http_client is None:
            self._client = httpx.Client(
                follow_redirects=False,
                trust_env=False,
                timeout=self.extract_timeout_s,
            )
            self._owns_client = True
        else:
            self._client = http_client
            self._owns_client = False

    def close(self) -> None:
        if self._owns_client:
            try:
                self._client.close()
            except Exception:
                pass

    def _request_json(
        self, method: str, path: str, *, timeout: float, **kwargs: Any
    ) -> Any:
        url = self.base_url + path
        try:
            response = self._client.request(
                method,
                url,
                timeout=timeout,
                follow_redirects=False,
                **kwargs,
            )
        except httpx.HTTPError as exc:
            raise LlmUnavailableError("ollama_unreachable") from exc
        except Exception as exc:
            raise LlmUnavailableError("ollama_unreachable") from exc
        if response.status_code < 200 or response.status_code >= 300:
            raise LlmUnavailableError("ollama_http_error")
        try:
            return response.json()
        except Exception as exc:
            raise LlmUnavailableError("ollama_invalid_response") from exc

    def preflight(self) -> LlmStatus:
        tags = self._request_json(
            "GET", "/api/tags", timeout=self.health_timeout_s
        )
        ps = self._request_json("GET", "/api/ps", timeout=self.health_timeout_s)
        if not isinstance(tags, dict):
            raise LlmUnavailableError("ollama_invalid_response")
        if not isinstance(ps, dict):
            raise LlmUnavailableError("ollama_invalid_response")

        models_raw = tags.get("models")
        model_present = False
        if isinstance(models_raw, list):
            for entry in models_raw:
                if not isinstance(entry, dict):
                    continue
                candidates = {
                    str(entry.get("name", "")),
                    str(entry.get("model", "")),
                }
                if self.model in candidates:
                    model_present = True
                    break

        mode: Literal["gpu", "cpu", "unknown"] = "unknown"
        loaded_raw = ps.get("models")
        if isinstance(loaded_raw, list):
            for entry in loaded_raw:
                if not isinstance(entry, dict):
                    continue
                candidates = {
                    str(entry.get("name", "")),
                    str(entry.get("model", "")),
                }
                if self.model not in candidates:
                    continue
                size_vram = entry.get("size_vram")
                if isinstance(size_vram, bool) or not isinstance(size_vram, (int, float)):
                    mode = "unknown"
                elif size_vram > 0:
                    mode = "gpu"
                elif size_vram == 0:
                    mode = "cpu"
                else:
                    mode = "unknown"
                break

        ollama_version: str | None = None
        try:
            version_payload = self._request_json(
                "GET", "/api/version", timeout=self.health_timeout_s
            )
            if isinstance(version_payload, dict):
                raw_version = version_payload.get("version")
                if isinstance(raw_version, str) and raw_version:
                    ollama_version = raw_version
        except Exception:
            ollama_version = None

        return LlmStatus(
            reachable=True,
            model_present=model_present,
            model=self.model,
            mode=mode,
            ollama_version=ollama_version,
        )

    def chat_json(self, messages: list[dict[str, str]], schema: dict[str, object]) -> str:
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "format": schema,
            "options": {"temperature": 0, "seed": 0, "num_ctx": 4096},
            "keep_alive": "10m",
        }
        data = self._request_json(
            "POST",
            "/api/chat",
            timeout=self.extract_timeout_s,
            json=payload,
        )
        if not isinstance(data, dict):
            raise LlmUnavailableError("ollama_invalid_response")
        message = data.get("message")
        if not isinstance(message, dict):
            raise LlmUnavailableError("ollama_invalid_response")
        content = message.get("content")
        if not isinstance(content, str):
            raise LlmUnavailableError("ollama_invalid_response")
        return content


__all__ = ["LlmStatus", "LlmUnavailableError", "OllamaClient"]
