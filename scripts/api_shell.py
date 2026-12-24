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

from scripts.api_http import probe_connection as _probe_connection, request_with_url as _request_with_url, normalize_api_url
from scripts import cli_config
from scripts.cli_config import (
    load_cli_config,
    load_connection,
    load_shell_appearance,
    save_cli_config,
    save_connection,
)
from scripts.cli_visuals import print_quote, render_banner, render_startup_status


try:
    from rich.console import Console
    from rich.prompt import Prompt
    from rich.table import Table as RichTable
except Exception:  # pragma: no cover - rich is a CLI frontend dependency
    Console = None  # type: ignore
    Prompt = None  # type: ignore
    RichTable = None  # type: ignore

try:
    from prompt_toolkit import PromptSession
    from prompt_toolkit.completion import Completer, Completion
    from prompt_toolkit.document import Document
    from prompt_toolkit.key_binding import KeyBindings
    from prompt_toolkit.lexers import Lexer
    from prompt_toolkit.styles import Style
except Exception:  # pragma: no cover - prompt_toolkit is a CLI frontend dependency
    PromptSession = None  # type: ignore
    Completer = object  # type: ignore
    Completion = None  # type: ignore
    Document = object  # type: ignore
    KeyBindings = None  # type: ignore
    Lexer = object  # type: ignore
    Style = None  # type: ignore

_CONSOLE = Console() if Console is not None else None


def _print(*args: Any, **kwargs: Any) -> None:
    if _CONSOLE is not None:
        _CONSOLE.print(*args, **kwargs)
    else:
        print(*args, **kwargs)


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
    if not force:
        probe_urls = [url] if url else ["http://127.0.0.1:8765"]
        for cand_url in probe_urls:
            ok, _message, _status = _probe_connection({"url": cand_url, "token": token}, timeout=2.5)
            if ok:
                return cand_url, token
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


class _ApiCatalog:
    """Cached API command/plugin metadata for shell completion."""

    def __init__(self) -> None:
        self.loaded_at = 0.0
        self.commands: List[Dict[str, Any]] = []
        self.plugins: List[Dict[str, Any]] = []
        self.by_name: Dict[str, Dict[str, Any]] = {}
        self.aliases: Dict[str, str] = {}

    def _fetch(self) -> Dict[str, Any]:
        config = load_connection()
        url = str(config.get("url") or "").strip()
        token = str(config.get("token") or "").strip()
        if not url:
            return {}
        status, payload = _request_with_url(
            {"url": url, "token": token},
            "GET",
            "/catalog",
            timeout=5.0,
        )
        if status != 200 or not payload.get("ok"):
            return {}
        return payload

    def ensure(self, *, force: bool = False) -> None:
        if not force and self.commands and time.time() - self.loaded_at < 20.0:
            return
        try:
            payload = self._fetch()
            commands = payload.get("commands") if isinstance(payload, dict) else []
            plugins = payload.get("plugins") if isinstance(payload, dict) else []
            self.commands = [c for c in (commands or []) if isinstance(c, dict)]
            self.plugins = [p for p in (plugins or []) if isinstance(p, dict)]
            self.by_name = {}
            self.aliases = {}
            for command in self.commands:
                name = str(command.get("name") or "").strip()
                if not name:
                    continue
                self.by_name[name.replace("_", "-").lower()] = command
                for alias in command.get("aliases") or []:
                    alias_text = str(alias or "").strip().replace("_", "-").lower()
                    if alias_text:
                        self.aliases[alias_text] = name.replace("_", "-").lower()
            self.loaded_at = time.time()
        except Exception:
            pass

    def invalidate(self) -> None:
        self.loaded_at = 0.0

    def command(self, token: str) -> Optional[Dict[str, Any]]:
        key = str(token or "").strip().replace("_", "-").lower()
        key = self.aliases.get(key, key)
        return self.by_name.get(key)

    def plugin(self, name: str) -> Optional[Dict[str, Any]]:
        wanted = str(name or "").strip().lower()
        for plugin in self.plugins:
            if str(plugin.get("name") or "").strip().lower() == wanted:
                return plugin
        return None


_CATALOG = _ApiCatalog()


def _flag_entries(command: Dict[str, Any]) -> List[Tuple[str, str]]:
    usage = str(command.get("usage") or "")
    entries: List[Tuple[str, str]] = []
    seen: set[str] = set()
    for arg in command.get("args") or []:
        if not isinstance(arg, dict):
            continue
        name = str(arg.get("name") or "").strip()
        if not name:
            continue
        description = str(arg.get("description") or arg.get("type") or "")
        choices = arg.get("choices") if isinstance(arg.get("choices"), list) else []
        flag = name if name.startswith("-") else ""
        if not flag:
            if arg.get("type") == "flag" or choices or f"-{name}" in usage:
                flag = f"-{name}"
        if not flag or flag in seen:
            continue
        seen.add(flag)
        entries.append((flag, description))
    for match in re.finditer(r"(?<!\w)(-[A-Za-z][A-Za-z0-9_-]*)", usage):
        flag = match.group(1)
        if flag not in seen:
            seen.add(flag)
            entries.append((flag, ""))
    return entries


def _arg_choices(command: Dict[str, Any], flag_name: str) -> List[str]:
    wanted = str(flag_name or "").strip().lstrip("-").lower()
    for arg in command.get("args") or []:
        if not isinstance(arg, dict):
            continue
        name = str(arg.get("name") or "").strip().lstrip("-").lower()
        if name == wanted or str(arg.get("query_key") or "").strip().lower() == wanted:
            choices = arg.get("choices")
            if isinstance(choices, list):
                return [str(choice) for choice in choices if str(choice or "").strip()]
    return []


def _tokenize_for_completion(text: str) -> Tuple[List[Dict[str, Any]], Optional[Dict[str, Any]]]:
    tokens: List[Dict[str, Any]] = []
    current = ""
    token_start = 0
    quote: Optional[str] = None
    for index, ch in enumerate(text):
        if quote:
            if ch == quote:
                quote = None
            else:
                current += ch
            continue
        if ch in {"'", '"'}:
            quote = ch
            continue
        if ch.isspace():
            if current:
                tokens.append({"text": current, "start": token_start, "end": index})
                current = ""
            continue
        if ch == "|":
            if current:
                tokens.append({"text": current, "start": token_start, "end": index})
                current = ""
            tokens.append({"text": "|", "start": index, "end": index + 1})
            continue
        if not current:
            token_start = index
        current += ch
    current_token = {"text": current, "start": token_start, "end": len(text)} if current else None
    return tokens, current_token


class _ApiCompleter(Completer):  # type: ignore[misc]
    def get_completions(self, document: Any, complete_event: Any):
        if Completion is None:
            return
        try:
            yield from self._iter(document.text_before_cursor)
        except Exception:
            return

    def _iter(self, text: str):
        _CATALOG.ensure()
        completed_tokens, current_token = _tokenize_for_completion(text)
        last_pipe = -1
        for index, token in enumerate(completed_tokens):
            if token.get("text") == "|":
                last_pipe = index
        stage_tokens = completed_tokens[last_pipe + 1:]
        partial = str(current_token.get("text") or "") if current_token else ""
        start_position = -len(partial) if partial else 0

        if not stage_tokens:
            matched = False
            for command in _CATALOG.commands:
                name = str(command.get("name") or "").strip()
                if not name:
                    continue
                if partial and not name.lower().startswith(partial.lower()) and not any(
                    str(alias).lower().startswith(partial.lower()) for alias in (command.get("aliases") or [])
                ):
                    continue
                matched = True
                yield Completion(
                    name,
                    start_position=start_position,
                    display_meta=str(command.get("summary") or command.get("group") or "command"),
                )
            if not matched and not partial:
                return
            return

        first = stage_tokens[0]
        command = _CATALOG.command(first.get("text") or "")
        if command is None:
            return

        previous = str(stage_tokens[-1].get("text") or "") if stage_tokens else ""
        previous_lower = previous.lower()
        all_flags = _flag_entries(command)
        used_flags = {
            str(token.get("text") or "").lower()
            for token in stage_tokens[1:]
            if str(token.get("text") or "").startswith("-")
        }
        flags = [(flag, desc) for flag, desc in all_flags if flag.lower() not in used_flags]

        if partial.startswith("-"):
            for flag, description in flags:
                if flag.startswith(partial):
                    yield Completion(flag, start_position=start_position, display_meta=description or "option")
            return

        plugin_arg_flags = {"-plugin", "plugin"}
        instance_arg_flags = {"-instance", "instance", "-store", "store"}
        if previous_lower in plugin_arg_flags or (previous_lower in {"-add", "-install", "-remove", "-uninstall"} and str(command.get("name") or "").startswith(".plugin")):
            for plugin in _CATALOG.plugins:
                name = str(plugin.get("name") or "").strip()
                if not name or (partial and not name.lower().startswith(partial.lower())):
                    continue
                yield Completion(
                    name,
                    start_position=start_position,
                    display_meta=str(plugin.get("label") or "plugin"),
                )
            return

        if previous_lower in instance_arg_flags:
            plugin_name = ""
            for index, token in enumerate(stage_tokens):
                if str(token.get("text") or "").lower() in plugin_arg_flags and index + 1 < len(stage_tokens):
                    plugin_name = str(stage_tokens[index + 1].get("text") or "")
            instances: List[Tuple[str, str]] = []
            if plugin_name:
                plugin_meta = _CATALOG.plugin(plugin_name)
                for name in (plugin_meta or {}).get("instances") or []:
                    instances.append((str(name), f"instance ({plugin_name})"))
            else:
                seen_instances: set[str] = set()
                for plugin in _CATALOG.plugins:
                    for name in plugin.get("instances") or []:
                        text_name = str(name)
                        if text_name and text_name not in seen_instances:
                            seen_instances.add(text_name)
                            instances.append((text_name, f"instance ({plugin.get('name') or 'plugin'})"))
            for name, meta in instances:
                if partial and not name.lower().startswith(partial.lower()):
                    continue
                yield Completion(name, start_position=start_position, display_meta=meta)
            return

        if previous_lower.startswith("-"):
            choices = _arg_choices(command, previous_lower)
            if choices:
                for choice in choices:
                    if partial and not choice.lower().startswith(partial.lower()):
                        continue
                    yield Completion(choice, start_position=start_position, display_meta=f"value for {previous_lower}")
                return

        if not partial:
            for flag, description in flags:
                yield Completion(flag, start_position=0, display_meta=description or "option")
            return

        # Match positional value choices for the current argument if available.
        current_arg_choices = _arg_choices(command, previous_lower)
        for choice in current_arg_choices:
            if choice.lower().startswith(partial.lower()):
                yield Completion(choice, start_position=start_position, display_meta="value")


DEFAULT_PROMPT_TEXT = cli_config.DEFAULT_PROMPT_TEXT


def _load_shell_appearance() -> Dict[str, Any]:
    return load_shell_appearance()


_ACTION_FLAGS = {
    "-search", "-add", "-delete", "-merge", "-download", "-convert", "-trim", "-archive",
    "-install", "-uninstall", "-remove", "-update", "-browse", "-choose", "-available",
    "-validate", "-get", "-inspect", "-list", "-start", "-stop", "-restart", "-pause",
    "-resume", "-clear", "-clear-active",
}


def _lex_shell_line(line: str) -> List[Tuple[str, str]]:
    tokens: List[Tuple[str, str]] = []
    is_cmdlet = True
    pattern = re.compile(r"""(\s+)|(\|)|("(?:\\.|[^"])*"?|'(?:\\.|[^'])*'?)|([^\s|]+)""")
    for match in pattern.finditer(str(line or "")):
        whitespace, pipe, quoted, word = match.groups()
        if whitespace:
            tokens.append(("", whitespace))
            continue
        if pipe:
            tokens.append(("class:pipe", pipe))
            is_cmdlet = True
            continue
        if quoted:
            tokens.append(("class:string", quoted))
            is_cmdlet = False
            continue
        if not word:
            continue
        if word.startswith("@"):
            rest = word[1:]
            tokens.append(("class:selection_at", "@"))
            if rest:
                if re.fullmatch(r"\d+(?:-\d+)?(?:,\d+(?:-\d+)?)*", rest):
                    tokens.append(("class:selection_range", rest))
                else:
                    tokens.append(("class:selection_filter", rest))
            is_cmdlet = False
            continue
        if is_cmdlet:
            tokens.append(("class:cmdlet", word))
            is_cmdlet = False
            continue
        if word.startswith("-"):
            flag_class = "class:action" if word.lower() in _ACTION_FLAGS else "class:argument"
            tokens.append((flag_class, word))
            continue
        if word.startswith("#"):
            tokens.append(("class:system_hash", word))
            continue
        if ":" in word and "://" not in word and not re.match(r"^[A-Za-z]:[\\/]", word):
            key_part, sep, rest = word.partition(":")
            if key_part and rest:
                tokens.append(("class:argument", key_part + sep))
                tokens.append(("class:value", rest))
                continue
        tokens.append(("class:value", word))
    return tokens


class _ShellLexer(Lexer):  # type: ignore[misc]
    def lex_document(self, document: Any):
        def get_line(lineno: int) -> List[Tuple[str, str]]:
            try:
                line = document.lines[lineno]
            except Exception:
                line = ""
            return _lex_shell_line(line)

        return get_line


def _build_prompt_session():
    if PromptSession is None or KeyBindings is None or Lexer is object or not sys.stdin.isatty():
        return None
    bindings = KeyBindings()

    @bindings.add("tab")
    def _tab(event: Any) -> None:
        buffer = event.app.current_buffer
        if buffer.complete_state is None:
            buffer.start_completion(select_first=False)
        else:
            buffer.complete_next()

    @bindings.add("c-space")
    def _open_completions(event: Any) -> None:
        event.app.current_buffer.start_completion(select_first=False)

    @bindings.add("enter")
    def _enter(event: Any) -> None:
        buffer = event.app.current_buffer
        if buffer.complete_state is not None and buffer.complete_state.current_completion is not None:
            buffer.apply_completion(buffer.complete_state.current_completion)
            return
        buffer.validate_and_handle()

    appearance = _load_shell_appearance()
    prompt_text = str(appearance.get("prompt_text") or DEFAULT_PROMPT_TEXT)
    style_dict = appearance.get("syntax_style") if isinstance(appearance.get("syntax_style"), dict) else {}
    try:
        style = Style.from_dict(style_dict) if Style is not None else None
    except Exception:
        style = None
    try:
        return PromptSession(
            completer=_ApiCompleter(),
            lexer=_ShellLexer(),
            style=style,
            complete_while_typing=True,
            key_bindings=bindings,
        )
    except Exception:
        return None

def _table_theme_kwargs() -> Dict[str, Any]:
    try:
        appearance = load_shell_appearance()
        theme = cli_config.resolve_table_theme(appearance.get("theme"))
        rows = theme.get("rows") or []
        row_styles = [f"{fg} on {bg}" for fg, bg in rows if fg or bg]
        kwargs: Dict[str, Any] = {}
        if theme.get("header"):
            kwargs["header_style"] = str(theme["header"])
        if theme.get("border"):
            kwargs["border_style"] = str(theme["border"])
        if row_styles:
            kwargs["row_styles"] = row_styles
        return kwargs
    except Exception:
        return {}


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
        theme_kw = _table_theme_kwargs()
        table = RichTable(title=title or None, **theme_kw)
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


def _local_config_menu() -> bool:
    """Edit CLI-owned settings (connection + prompt/syntax colors)."""
    changed = False
    while True:
        config = load_cli_config()
        appearance = config.get("appearance") if isinstance(config.get("appearance"), dict) else {}
        style = appearance.get("syntax_style") if isinstance(appearance.get("syntax_style"), dict) else {}
        _print()
        _print("[bold]CLI Configuration[/bold]")
        if RichTable is not None:
            table = RichTable(title="CLI Settings", **_table_theme_kwargs())
            table.add_column("#", justify="right")
            table.add_column("Title")
            table.add_column("Value")
            table.add_row("1", "API connection", str(config.get("url") or "not set"))
            table.add_row("2", "Prompt", str(appearance.get("prompt_text") or DEFAULT_PROMPT_TEXT))
            table.add_row("3", "Theme", cli_config.normalize_theme_name(appearance.get("theme") or "rainbow"))
            for index, (key, label) in enumerate(cli_config.SYNTAX_LABELS, start=4):
                table.add_row(str(index), f"Syntax: {label}", str(style.get(key) or ""))
            _print(table)
        _print("[dim]Enter a number to edit, 's' for server/API config, or Enter to return.[/dim]")
        try:
            choice = input("config> ").strip()
        except (EOFError, KeyboardInterrupt):
            return changed
        if not choice:
            return changed
        if choice.lower() in {"s", "server"}:
            _run_command(command_text=".config")
            return changed
        try:
            number = int(choice)
        except ValueError:
            _print("[yellow]Enter a number, s, or press Enter.[/yellow]")
            continue
        if number == 1:
            try:
                ensure_connected(force=True)
                changed = True
            except SystemExit:
                return changed
            continue
        if number == 2:
            new_prompt = _ask("Prompt text", default=str(appearance.get("prompt_text") or DEFAULT_PROMPT_TEXT))
            appearance = dict(appearance)
            appearance["prompt_text"] = new_prompt
            config["appearance"] = appearance
            save_cli_config(config)
            changed = True
            _print("[green]Prompt updated.[/green]")
            continue
        if number == 3:
            themes = cli_config.TABLE_THEME_NAMES
            _print("[bold]Themes[/bold]")
            for theme_index, theme_name in enumerate(themes, start=1):
                marker = " (current)" if theme_name == cli_config.normalize_theme_name(appearance.get("theme") or "rainbow") else ""
                _print(f"  {theme_index}. {theme_name}{marker}")
            picked = _ask("Theme name or number", default=cli_config.normalize_theme_name(appearance.get("theme") or "rainbow"))
            chosen = str(picked or "").strip()
            if chosen.isdigit() and 1 <= int(chosen) <= len(themes):
                chosen = themes[int(chosen) - 1]
            normalized = cli_config.normalize_theme_name(chosen)
            appearance = dict(appearance)
            appearance["theme"] = normalized
            config["appearance"] = appearance
            save_cli_config(config)
            changed = True
            _print(f"[green]Theme set to {normalized}.[/green]")
            continue
        if 4 <= number < 4 + len(cli_config.SYNTAX_LABELS):
            key, label = cli_config.SYNTAX_LABELS[number - 4]
            current = str(style.get(key) or "")
            new_value = _ask(f"{label} color (hex or name)", default=current)
            appearance = dict(appearance)
            style_copy = dict(style)
            style_copy[key] = str(new_value or "").strip()
            appearance["syntax_style"] = style_copy
            config["appearance"] = appearance
            save_cli_config(config)
            changed = True
            _print(f"[green]{label} updated.[/green]")
            continue
        _print("[yellow]Unknown setting.[/yellow]")


def run_api_shell() -> int:
    url, _token = ensure_connected()
    render_banner()
    render_startup_status(url)
    _print("[dim]Type a command (e.g. file -search \"...\"), @N to select a row, .config for CLI settings, .connect to change API, or exit.[/dim]")
    _print("[dim]Tab completes commands/options; Ctrl+Space opens completions.[/dim]")
    prompt_session = _build_prompt_session()
    while True:
        try:
            if prompt_session is not None:
                prompt_text = str(_load_shell_appearance().get("prompt_text") or DEFAULT_PROMPT_TEXT)
                line = prompt_session.prompt(prompt_text).strip()
            else:
                line = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            _print()
            print_quote()
            break
        if not line:
            continue
        low = line.lower()
        if low in {"exit", "quit", "q"}:
            print_quote()
            break
        if low in {"help", "?"}:
            _print("Commands are sent to the connected API server.")
            _print("  @N            select / follow up on a numbered result row")
            _print("  .config       edit CLI settings (connection, prompt, theme, syntax colors)")
            _print("  .theme NAME   switch CLI table theme (rainbow, nord, dracula, ...)")
            _print("  .config server  open server/API configuration (sections, plugins, preferences)")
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
        if low in {".config", "config"}:
            try:
                if _local_config_menu():
                    render_banner()
                    prompt_session = _build_prompt_session()
            except Exception as exc:
                _print(f"[red]Config error: {exc}[/red]")
            continue
        if low in {".config server", ".serverconfig"}:
            _run_command(command_text=".config")
            continue
        if low == ".theme" or low.startswith(".theme "):
            parts = line.split(maxsplit=1)
            if len(parts) > 1 and parts[1].strip():
                config = load_cli_config()
                appearance = config.get("appearance") if isinstance(config.get("appearance"), dict) else {}
                appearance["theme"] = cli_config.normalize_theme_name(parts[1].strip())
                config["appearance"] = appearance
                save_cli_config(config)
                _print(f"[green]Theme set to {appearance['theme']}.[/green]")
            else:
                appearance = load_shell_appearance()
                current_theme = cli_config.normalize_theme_name(appearance.get("theme"))
                _print("[bold]Available themes[/bold]")
                for theme_index, theme_name in enumerate(cli_config.TABLE_THEME_NAMES, start=1):
                    marker = " (current)" if theme_name == current_theme else ""
                    _print(f"  {theme_index}. {theme_name}{marker}")
                _print("[dim]Use .theme NAME or .config option 3 to change theme.[/dim]")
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
        rc = _run_command(command_text=line)
        if low.startswith(".plugin"):
            _CATALOG.invalidate()
        _ = rc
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
