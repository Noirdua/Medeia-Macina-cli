"""Runtime compatibility for older medeia_api packages in CLI-only installs.

Older CLI-only installs may have an older medeia-macina-api package in their
virtualenv that lacks remote API URL support. This module patches the loaded
API client/server helpers in-place so the CLI can still connect to a configured
API URL/token without requiring an immediate package upgrade.
"""

from __future__ import annotations

import http.client
import json
from typing import Any, Dict, Optional
from urllib.parse import urlparse, urlunparse


def normalize_api_url(raw: Any) -> tuple[str, str]:
    text = str(raw or "").strip()
    if not text:
        return "", "API URL is required."
    candidate = text if "://" in text else f"http://{text}"
    try:
        parsed = urlparse(candidate)
    except Exception as exc:
        return "", f"Invalid API URL: {exc}"
    scheme = (parsed.scheme or "").strip().lower()
    if scheme not in {"http", "https"}:
        return "", "API URL must start with http:// or https://."
    if not parsed.hostname:
        return "", "API URL is missing a host name."
    try:
        _ = parsed.port
    except ValueError as exc:
        return "", f"Invalid port in API URL: {exc}"
    base_path = (parsed.path or "").rstrip("/")
    return urlunparse((scheme, parsed.netloc, base_path, "", "", "")), ""


def _request_with_url(
    settings: Dict[str, Any],
    method: str,
    path: str,
    body: Optional[Dict[str, Any]] = None,
    *,
    timeout: float = 5.0,
) -> tuple[int, Dict[str, Any]]:
    scheme = "http"
    host = str(settings.get("host") or "127.0.0.1")
    if host in {"0.0.0.0", "::", "[::]", "*"}:
        host = "127.0.0.1"
    try:
        port = int(settings.get("port") or 8765)
    except Exception:
        port = 8765
    base_path = ""
    raw_url = str(settings.get("url") or "").strip()
    if raw_url:
        normalized, error = normalize_api_url(raw_url)
        if normalized:
            parsed = urlparse(normalized)
            scheme = parsed.scheme.lower()
            host = parsed.hostname or host
            port = int(parsed.port or (443 if scheme == "https" else 80))
            base_path = (parsed.path or "").rstrip("/")
        elif error:
            raise ValueError(error)
    if base_path:
        request_path = path if path.startswith("/") else f"/{path}"
        if not request_path.startswith(base_path + "/") and request_path != base_path:
            path = f"{base_path}{request_path}"
    headers: Dict[str, str] = {}
    token = str(settings.get("token") or "")
    if token:
        headers["X-Medeia-Token"] = token
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if scheme == "https":
        conn = http.client.HTTPSConnection(host, port, timeout=timeout)
    else:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request(method, path, body=data, headers=headers)
        response = conn.getresponse()
        raw = response.read()
        status = response.status
    finally:
        conn.close()
    try:
        parsed_body = json.loads(raw.decode("utf-8", errors="replace") or "{}") if raw else {}
    except Exception:
        parsed_body = {}
    return status, parsed_body if isinstance(parsed_body, dict) else {}


def _probe_connection(settings: Dict[str, Any], *, timeout: float = 3.5) -> tuple[bool, str, int]:
    try:
        status, data = _request_with_url(settings, "GET", "/status", timeout=timeout)
    except Exception as exc:
        return False, f"Could not reach API: {exc}", 0
    if status == 200 and bool(data.get("ok")):
        return True, "Connection verified", status
    if status in {401, 403}:
        return False, "Authentication failed — check the API token.", status
    error = str(data.get("error") or data.get("message") or "").strip()
    return False, error or f"API returned HTTP {status}.", status


def _read_api_block_from_config(config: Any) -> Dict[str, Any]:
    if not isinstance(config, dict):
        try:
            from SYS.config import load_config

            config = load_config()
        except Exception:
            config = {}
    plugin = config.get("plugin") if isinstance(config, dict) else {}
    block = plugin.get("api") if isinstance(plugin, dict) else {}
    return block if isinstance(block, dict) else {}


def ensure_api_url_support() -> None:
    """Patch older medeia_api client/server modules to support saved API URLs."""
    try:
        from medeia_api import client, server
    except Exception:
        return
    if getattr(server, "_mm_cli_url_compat", False):
        return

    if not hasattr(client, "normalize_api_url"):
        client.normalize_api_url = normalize_api_url  # type: ignore[attr-defined]
    if not hasattr(client, "probe_connection"):
        client.probe_connection = _probe_connection  # type: ignore[attr-defined]

    # Wrap read_settings so URL configured by the CLI wizard is returned even
    # when the installed API package predates URL support.
    original_read_settings = server.read_settings

    def read_settings(config: Any = None) -> Dict[str, Any]:
        settings = dict(original_read_settings(config) or {})
        if not str(settings.get("url") or "").strip():
            block = _read_api_block_from_config(config)
            raw_url = str(
                block.get("url")
                or block.get("api_url")
                or block.get("base_url")
                or ""
            ).strip()
            if raw_url:
                normalized, _error = normalize_api_url(raw_url)
                if normalized:
                    settings["url"] = normalized
            if not settings.get("token") and block.get("token"):
                settings["token"] = str(block.get("token") or "").strip()
        return settings

    server.read_settings = read_settings  # type: ignore[assignment]

    # Wrap request/connection helpers for the older client implementation.
    original_request = getattr(client, "_request", None)

    def request_compat(
        settings: Dict[str, Any],
        method: str,
        path: str,
        body: Optional[Dict[str, Any]] = None,
        *,
        timeout: float = 5.0,
    ) -> tuple[int, Dict[str, Any]]:
        current_settings = dict(settings or {})
        if not str(current_settings.get("url") or "").strip():
            try:
                merged = dict(server.read_settings() or {})
                if merged.get("url"):
                    current_settings["url"] = merged.get("url")
                if not current_settings.get("token") and merged.get("token"):
                    current_settings["token"] = merged.get("token")
            except Exception:
                pass
        if str(current_settings.get("url") or "").strip():
            return _request_with_url(current_settings, method, path, body, timeout=timeout)
        if callable(original_request):
            return original_request(settings, method, path, body, timeout=timeout)
        return 0, {"ok": False, "error": "API request transport unavailable."}

    client._request = request_compat  # type: ignore[assignment]

    def ensure_api(settings: Dict[str, Any]) -> bool:
        if str(settings.get("url") or "").strip():
            ok, _message, _status = _probe_connection(settings, timeout=1.5)
            return ok
        try:
            if server.running_status(timeout=0.8):
                return True
        except Exception:
            pass
        try:
            if server.start_background(quiet=True) == 0 and server.running_status(timeout=1.0):
                return True
        except Exception:
            pass
        return False

    client._ensure_api = ensure_api  # type: ignore[assignment]
    server._mm_cli_url_compat = True
