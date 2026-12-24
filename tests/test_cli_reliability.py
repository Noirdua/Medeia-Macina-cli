"""Regression tests for CLI REPL auto-connection and CLI-only mpv completion notifications."""

from __future__ import annotations

import io
import json
import socket
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import api_shell, cli_config, cli_entry


def test_api_shell_ensure_connected_auto_probes_local_default_without_tty(monkeypatch, tmp_path: Path) -> None:
    cfg_path = tmp_path / "connection.json"
    monkeypatch.setenv("MEDEIA_CLI_CONFIG", str(cfg_path))
    monkeypatch.delenv("MEDEIA_API_URL", raising=False)
    monkeypatch.delenv("MEDEIA_API_TOKEN", raising=False)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))

    probed: list[dict] = []

    def fake_probe(settings, *, timeout=3.5):
        probed.append(dict(settings))
        if settings.get("url") == "http://127.0.0.1:8765":
            return True, "Connection verified", 200
        return False, "unreachable", 0

    monkeypatch.setattr(api_shell, "_probe_connection", fake_probe)
    url, token = api_shell.ensure_connected()
    assert url == "http://127.0.0.1:8765"
    assert token == ""
    assert probed and probed[0]["url"] == "http://127.0.0.1:8765"


def test_cli_ensure_api_connection_derives_local_url_from_bootstrap_settings(monkeypatch, tmp_path: Path) -> None:
    import CLI as cli_mod
    from medeia_api import client as api_client, server as api_server

    cfg_path = tmp_path / "connection.json"
    monkeypatch.setenv("MEDEIA_CLI_CONFIG", str(cfg_path))
    monkeypatch.delenv("MEDEIA_API_URL", raising=False)
    monkeypatch.delenv("MEDEIA_API_TOKEN", raising=False)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))

    monkeypatch.setattr(
        api_server,
        "read_settings",
        lambda _cfg=None: {"host": "0.0.0.0", "port": 8765, "token": "secret-tok", "url": ""},
    )

    probed: list[dict] = []

    def fake_probe(settings, *, timeout=3.5):
        probed.append(dict(settings))
        if settings.get("url") == "http://127.0.0.1:8765" and settings.get("token") == "secret-tok":
            return True, "Connection verified", 200
        return False, "unreachable", 0

    monkeypatch.setattr(api_client, "probe_connection", fake_probe)
    dummy = SimpleNamespace(_config_loader=SimpleNamespace(load=lambda: {}))
    assert cli_mod.CLI._ensure_api_connection(dummy) is True
    assert any(p.get("url") == "http://127.0.0.1:8765" and p.get("token") == "secret-tok" for p in probed)


def test_cli_ensure_api_connection_checks_connection_json(monkeypatch, tmp_path: Path) -> None:
    import CLI as cli_mod
    from medeia_api import client as api_client, server as api_server

    cfg_path = tmp_path / "connection.json"
    cfg_path.write_text(json.dumps({"url": "http://10.0.0.5:9000", "token": "thin-tok"}), encoding="utf-8")
    monkeypatch.setenv("MEDEIA_CLI_CONFIG", str(cfg_path))
    monkeypatch.delenv("MEDEIA_API_URL", raising=False)
    monkeypatch.delenv("MEDEIA_API_TOKEN", raising=False)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))

    monkeypatch.setattr(
        api_server,
        "read_settings",
        lambda _cfg=None: {"host": "0.0.0.0", "port": 8765, "token": "", "url": ""},
    )

    probed: list[dict] = []

    def fake_probe(settings, *, timeout=3.5):
        probed.append(dict(settings))
        if settings.get("url") == "http://10.0.0.5:9000" and settings.get("token") == "thin-tok":
            return True, "Connection verified", 200
        return False, "unreachable", 0

    monkeypatch.setattr(api_client, "probe_connection", fake_probe)
    dummy = SimpleNamespace(_config_loader=SimpleNamespace(load=lambda: {}))
    assert cli_mod.CLI._ensure_api_connection(dummy) is True
    assert probed[0]["url"] == "http://10.0.0.5:9000"
    assert probed[0]["token"] == "thin-tok"


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="AF_UNIX required")
def test_standalone_mpv_completion_sends_callback_and_osd_without_cli_import(tmp_path: Path) -> None:
    sock_path = tmp_path / "mpv.sock"
    received: list[dict] = []
    ready = threading.Event()

    def _server() -> None:
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(sock_path))
        srv.listen(4)
        srv.settimeout(2.0)
        ready.set()
        try:
            for _ in range(2):
                conn, _ = srv.accept()
                with conn:
                    data = conn.recv(65536).decode("utf-8")
                    for line in data.splitlines():
                        if line.strip():
                            received.append(json.loads(line))
        finally:
            srv.close()

    thread = threading.Thread(target=_server, daemon=True)
    thread.start()
    assert ready.wait(timeout=2.0)

    metadata = {
        "kind": "screenshot",
        "mpv_callback": {
            "script": "medeia",
            "message": "medeia-pipeline-event",
            "ipc_path": str(sock_path),
        },
        "mpv_notify": {
            "success_text": "Saved screenshot",
            "failure_text": "Screenshot failed",
            "duration_ms": 2500,
            "ipc_path": str(sock_path),
        },
    }
    ok = cli_entry._notify_mpv_completion_standalone(
        metadata,
        {"status": "completed", "success": True, "error": "", "command_text": "file -add x"},
    )
    thread.join(timeout=2.0)

    assert ok is True
    assert len(received) == 2
    cb_cmd = received[0]["command"]
    assert cb_cmd[0:3] == ["script-message-to", "medeia", "medeia-pipeline-event"]
    cb_payload = json.loads(cb_cmd[3])
    assert cb_payload["phase"] == "completed"
    assert cb_payload["success"] is True
    assert cb_payload["kind"] == "screenshot"
    assert received[1]["command"] == ["show-text", "Saved screenshot", 2500]
