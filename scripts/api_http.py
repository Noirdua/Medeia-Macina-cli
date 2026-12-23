"""HTTP helpers for the thin CLI shell."""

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


def request_with_url(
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


def probe_connection(settings: Dict[str, Any], *, timeout: float = 3.5) -> tuple[bool, str, int]:
    try:
        status, data = request_with_url(settings, "GET", "/status", timeout=timeout)
    except Exception as exc:
        return False, f"Could not reach API: {exc}", 0
    if status == 200 and bool(data.get("ok")):
        return True, "Connection verified", status
    if status in {401, 403}:
        return False, "Authentication failed — check the API token.", status
    error = str(data.get("error") or data.get("message") or "").strip()
    return False, error or f"API returned HTTP {status}.", status
