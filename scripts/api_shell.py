"""Thin API-only CLI shell used when the API core package is not installed.

The CLI frontend is meant to be a shell over a remote/local Medeia API. When
the optional Python API core package is absent, this module provides the REPL
and one-shot command path using only HTTP calls and the CLI frontend packages.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from scripts.api_compat import _probe_connection, _request_with_url, normalize_api_url


try:
    from rich.console import Console
    from rich.prompt import Prompt
    from rich.table import Table as RichTable
except Exception:  # pragma: no cover - rich is a CLI frontend dependency
    Console = None  # type: ignore
    Prompt = None  # type: ignore
    RichTable = None  # type: ignore

_CONSOLE = Console() if Console is not None else None


def _print(*args: Any, **kwargs: Any) -> None:
    if _CONSOLE is not None:
        _CONSOLE.print(*args, **kwargs)
    else:
        print(*args, **kwargs)


def _connection_config_path() -> Path:
    env_path = str(os.environ.get("MEDEIA_CLI_CONFIG") or "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / ".config" / "medeia-macina" / "connection.json"


def load_connection() -> Dict[str, str]:
    config: Dict[str, str] = {}
    try:
        path = _connection_config_path()
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                config["url"] = str(data.get("url") or "").strip()
                config["token"] = str(data.get("token") or "").strip()
    except Exception:
        pass
    env_url = str(os.environ.get("MEDEIA_API_URL") or "").strip()
    env_token = str(os.environ.get("MEDEIA_API_TOKEN") or "").strip()
    if env_url:
        config["url"] = env_url
    if env_token:
        config["token"] = env_token
    return config


def save_connection(url: str, token: str) -> None:
    try:
        path = _connection_config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"url": str(url or "").strip(), "token": str(token or "").strip()}, indent=2),
            encoding="utf-8",
        )
        try:
            os.chmod(path, 0o600)
        except Exception:
            pass
    except Exception as exc:
        print(f"Warning: could not save CLI connection settings: {exc}", file=sys.stderr)


def _ask(prompt: str, *, default: str = "", password: bool = False) -> str:
    if Prompt is not None:
        return str(Prompt.ask(prompt, default=default, password=password, show_default=bool(default and not password)))
    if password:
        import getpass

        return getpass.getpass(f"{prompt}: ")
    if default:
        return input(f"{prompt} [{default}]: ").strip() or default
    return input(f"{prompt}: ").strip()


def ensure_connected(*, force: bool = False) -> Tuple[str, str]:
    config = load_connection()
    url = str(config.get("url") or "").strip()
    token = str(config.get("token") or "").strip()
    if url and not force:
        ok, _message, _status = _probe_connection({"url": url, "token": token}, timeout=2.5)
        if ok:
            return url, token
    if not sys.stdin.isatty():
        print(f"Not connected to Medeia API at {url or 'http://127.0.0.1:8765'}.", file=sys.stderr)
        print("Run 'mm' interactively to enter the API URL and token.", file=sys.stderr)
        raise SystemExit(1)
    _print()
    _print("[bold]Connect to Medeia API[/bold]")
    _print("[dim]Enter the API URL and token to get connected before continuing.[/dim]")
    current_url = url or "http://127.0.0.1:8765"
    current_token = token
    while True:
        try:
            raw_url = _ask("API URL", default=current_url)
            label = "API token" + (" (Enter to keep current)" if current_token else "")
            raw_token = _ask(label, default=current_token, password=True)
        except (EOFError, KeyboardInterrupt):
            _print("\n[red]Connection setup cancelled.[/red]")
            raise SystemExit(1)
        normalized, error = normalize_api_url(raw_url)
        if error:
            _print(f"[red]{error}[/red]")
            current_url = str(raw_url or current_url)
            continue
        candidate_token = str(raw_token or "").strip()
        ok, message, _status = _probe_connection({"url": normalized, "token": candidate_token}, timeout=4.0)
        if ok:
            save_connection(normalized, candidate_token)
            _print(f"[green]Connected[/green] — {message} ({normalized})")
            return normalized, candidate_token
        _print(f"[red]{message}[/red]")
        if "127.0.0.1" in normalized or "localhost" in normalized:
            _print("[dim]Start a local API server separately (install API core with --frontend api).[/dim]")
        current_url = normalized
        current_token = candidate_token


def _api_request(method: str, path: str, body: Optional[Dict[str, Any]] = None, *, timeout: float = 30.0) -> Tuple[int, Dict[str, Any]]:
    url, token = ensure_connected()
    return _request_with_url({"url": url, "token": token}, method, path, body, timeout=timeout)


def render_result(payload: Dict[str, Any]) -> None:
    if not isinstance(payload, dict):
        return
    message = str(payload.get("message") or "").strip()
    if message:
        _print(message)
    title = str(payload.get("title") or "").strip()
    columns = payload.get("columns") if isinstance(payload.get("columns"), list) else []
    rows = payload.get("rows") if isinstance(payload.get("rows"), list) else []
    if columns and RichTable is not None:
        table = RichTable(title=title or None)
        table.add_column("#", justify="right", no_wrap=True)
        for column in columns:
            table.add_column(str(column))
        for row_index, row in enumerate(rows, start=1):
            cells = [str(cell) for cell in (row or [])]
            while len(cells) < len(columns):
                cells.append("")
            table.add_row(str(row_index), *cells[: len(columns)])
        if rows:
            _print(table)
    elif columns and rows:
        _print("# | " + " | ".join(str(c) for c in columns))
        for row_index, row in enumerate(rows, start=1):
            _print(f"{row_index} | " + " | ".join(str(c) for c in (row or [])))
    details = payload.get("details") if isinstance(payload.get("details"), dict) else {}
    fields = details.get("fields") if isinstance(details.get("fields"), list) else []
    if fields:
        if details.get("title"):
            _print(f"[bold]{details.get('title')}[/bold]")
        for field in fields:
            if isinstance(field, dict):
                label = str(field.get("label") or "")
                value = str(field.get("value") or "")
                if label or value:
                    _print(f"{label}: {value}")
    for group in details.get("tag_groups") or []:
        if not isinstance(group, dict):
            continue
        namespace = str(group.get("namespace") or "")
        values = [str(value) for value in (group.get("values") or [])]
        if values:
            prefix = f"{namespace}:" if namespace else ""
            _print(f"Tags({namespace or 'tags'}): " + ", ".join(f"{prefix}{value}" for value in values))
    tags = details.get("tags") if isinstance(details.get("tags"), list) else []
    if tags:
        _print("Tags: " + ", ".join(str(tag) for tag in tags))


def _follow_job(snapshot: Dict[str, Any]) -> int:
    job_id = str(snapshot.get("job_id") or snapshot.get("id") or "")
    if not job_id:
        render_result(snapshot)
        return 0 if snapshot.get("ok", True) else 1
    last_progress = ""
    last_seq = 0
    while True:
        current_status = str(snapshot.get("status") or "")
        if current_status in {"completed", "failed"}:
            break
        progress_text = f"{snapshot.get('status_text') or current_status} {int(snapshot.get('percent') or 0)}%"
        if progress_text != last_progress:
            last_progress = progress_text
            _print(f"[dim]{progress_text}[/dim]")
        time.sleep(0.2)
        try:
            req_status, next_snapshot = _api_request("GET", f"/job/{job_id}?since={last_seq}", timeout=10.0)
        except Exception as exc:
            _print(f"[red]Lost API connection: {exc}[/red]")
            return 1
        if req_status != 200 or not next_snapshot.get("ok"):
            _print(f"[red]{next_snapshot.get('error') or f'API job poll failed ({req_status})'}[/red]")
            return 1
        events = next_snapshot.get("events")
        if isinstance(events, list) and events:
            try:
                last_seq = max(int(event.get("seq") or 0) for event in events if isinstance(event, dict))
            except Exception:
                pass
        snapshot = next_snapshot
    result = snapshot.get("result") if isinstance(snapshot.get("result"), dict) else {}
    ok = str(snapshot.get("status") or "") == "completed" and bool(result.get("ok", True))
    error = str(snapshot.get("error") or result.get("error") or "")
    if result:
        render_result(result)
    if not ok:
        _print(f"[red]{error or 'Pipeline failed'}[/red]")
        return 1
    return 0


def _run_command(command_text: str = "", tokens: Optional[List[str]] = None) -> int:
    body: Dict[str, Any] = {}
    if tokens is not None:
        body["tokens"] = [str(token) for token in tokens]
    if command_text:
        body["command"] = command_text
    if not body:
        return 1
    status, start = _api_request("POST", "/run", body, timeout=30.0)
    if status != 200 or not start.get("ok"):
        _print(f"[red]{start.get('error') or f'API request failed ({status})'}[/red]")
        return 1
    return _follow_job(start)


def _select_row(index: int) -> int:
    status, payload = _api_request("POST", "/select", {"index": int(index)}, timeout=30.0)
    if status != 200 or not payload.get("ok"):
        _print(f"[red]{payload.get('error') or f'Selection failed ({status})'}[/red]")
        return 1
    if payload.get("job_id"):
        return _follow_job(payload)
    render_result(payload)
    return 0


def run_api_shell() -> int:
    url, _token = ensure_connected()
    _print()
    _print("[bold]Medeia-Macina API Shell[/bold]")
    _print(f"[dim]Connected to {url}[/dim]")
    _print("[dim]Type a command (e.g. file -search \"...\"), @N to select a row, .connect to change API, or exit.[/dim]")
    while True:
        try:
            line = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            _print()
            break
        if not line:
            continue
        low = line.lower()
        if low in {"exit", "quit", "q"}:
            break
        if low in {"help", "?"}:
            _print("Commands are sent to the connected API server.")
            _print("  @N            select / follow up on a numbered result row")
            _print("  .config       open server configuration (sections, plugins, preferences)")
            _print("  .plugin       manage plugins (use .plugin -available to install)")
            _print("  .connect      change API URL/token")
            _print("  .jobs         list recent API jobs")
            _print("  exit / quit   leave the shell")
            continue
        if low in {".connect", ".api"}:
            try:
                url, _token = ensure_connected(force=True)
                _print(f"[dim]Connected to {url}[/dim]")
            except SystemExit:
                return 1
            continue
        if low in {".jobs", "jobs"}:
            status, payload = _api_request("GET", "/jobs", timeout=15.0)
            if status == 200 and payload.get("ok"):
                render_result({"message": json.dumps(payload.get("jobs", [])[:10], indent=2)})
            else:
                _print(f"[red]{payload.get('error') or f'Jobs request failed ({status})'}[/red]")
            continue
        match = re.fullmatch(r"@(\d+)", line)
        if match:
            _select_row(int(match.group(1)))
            continue
        _run_command(command_text=line)
    return 0


def run_one_shot_via_shell(args: List[str]) -> int:
    if not args:
        return run_api_shell()
    first = str(args[0]).strip().lower()
    if first in {"api"}:
        _print("No local API core is installed in this CLI environment.")
        _print("Connect this CLI to an API server instead, or install API core with --frontend api.")
        return 1
    if first in {"-h", "--help", "help"}:
        _print("Medeia-Macina CLI (API shell). Usage: mm [command ...]")
        _print("Run 'mm' with no arguments for the interactive shell. Configure the API URL/token on first launch.")
        return 0
    if first in {"repl"}:
        return run_api_shell()
    pipeline_text = ""
    tokens: Optional[List[str]] = list(args)
    if first == "pipeline":
        for index, token in enumerate(args):
            if token in {"--pipeline", "-p"} and index + 1 < len(args):
                pipeline_text = str(args[index + 1])
                tokens = None
                break
            if token.startswith("--pipeline="):
                pipeline_text = token.split("=", 1)[1]
                tokens = None
                break
        if tokens is not None and len(args) > 1 and args[1].startswith("-"):
            tokens = None
            pipeline_text = " ".join(args[1:])
    if pipeline_text:
        return _run_command(command_text=pipeline_text)
    return _run_command(command_text=" ".join(args), tokens=tokens)
