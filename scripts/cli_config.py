"""CLI-owned local settings: API connection + prompt/syntax appearance.

These settings belong to the CLI frontend and live in the user's config file
rather than the Medeia API backend database.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict

DEFAULT_PROMPT_TEXT = "<🜂🜄|🜁🜃>"

DEFAULT_SYNTAX_STYLE: Dict[str, str] = {
    "bottom-toolbar": "noreverse",
    "completion-menu": "bg:#1c1c1c #f2f2f2",
    "completion-menu.completion": "bg:#1c1c1c #f2f2f2",
    "completion-menu.completion.current": "bg:#264f78 #ffffff",
    "completion-menu.meta.completion": "bg:#1c1c1c #d0d0d0",
    "completion-menu.meta.completion.current": "bg:#264f78 #ffffff",
    "completion-menu.multi-column-meta": "bg:#1c1c1c #d0d0d0",
    "cmdlet": "#ffffff",
    "action": "#ffd75f",
    "argument": "#3b8eea",
    "value": "#9a3209",
    "string": "#6d0d93",
    "pipe": "#4caf50",
    "selection_at": "#f1c40f",
    "selection_range": "#4caf50",
    "selection_filter": "#f1c40f",
    "system_hash": "#e5c07b",
    "system_field": "#e06c75",
    "system_op": "#56b6c2",
    "system_number": "#98c379",
    "template_func": "#56b6c2",
    "template_bracket": "#e5c07b",
    "template_or": "#d19a66",
    "template_placeholder": "#98c379",
    "template_field": "#c678dd",
}

TABLE_THEMES: Dict[str, Dict[str, Any]] = {
    "rainbow": {
        "header": "bold #000000 on #ffffff",
        "border": "#000000 on #ffffff",
        "panel": "on #ffffff",
        "rows": [
            ("#ff0000", "#8f00ff"),
            ("#ffa500", "#800080"),
            ("#ffff00", "#0000ff"),
            ("#808080", "#008000"),
            ("#008000", "#808080"),
            ("#0000ff", "#ffff00"),
            ("#800080", "#ffa500"),
            ("#8f00ff", "#ff0000"),
            ("#ffffff", "#000000"),
        ],
    },
    "plain": {
        "header": "bold",
        "border": "",
        "panel": "",
        "rows": [],
    },
    "bw-striped": {
        "header": "bold #000000 on #ffffff",
        "border": "#000000 on #ffffff",
        "panel": "on #ffffff",
        "rows": [("#000000", "#ffffff"), ("#ffffff", "#000000")],
    },
    "dim-striped": {
        "header": "bold",
        "border": "dim",
        "panel": "",
        "rows": [("#d0d0d0", "#1c1c1c"), ("#e8e8e8", "#2a2a2a")],
    },
    "nord": {
        "header": "bold #eceff4 on #3b4252",
        "border": "#81a1c1",
        "panel": "",
        "rows": [("#eceff4", "#2e3440"), ("#d8dee9", "#3b4252")],
    },
    "dracula": {
        "header": "bold #f8f8f2 on #44475a",
        "border": "#bd93f9",
        "panel": "",
        "rows": [("#f8f8f2", "#282a36"), ("#f8f8f2", "#44475a")],
    },
    "solarized-dark": {
        "header": "bold #fdf6e3 on #073642",
        "border": "#268bd2",
        "panel": "",
        "rows": [("#839496", "#002b36"), ("#93a1a1", "#073642")],
    },
    "matrix": {
        "header": "bold #00ff41 on #003b00",
        "border": "#00ff41",
        "panel": "",
        "rows": [("#00ff41", "#0d0d0d"), ("#00cc33", "#001a00")],
    },
    "ocean": {
        "header": "bold #e0f7fa on #006064",
        "border": "#4dd0e1",
        "panel": "",
        "rows": [("#e0f7fa", "#004d40"), ("#b2ebf2", "#00695c")],
    },
    "high-contrast": {
        "header": "bold #ffff00 on #000000",
        "border": "#ffffff",
        "panel": "",
        "rows": [("#ffffff", "#000000"), ("#000000", "#ffff00")],
    },
}

TABLE_THEME_NAMES = list(TABLE_THEMES.keys())

_TABLE_THEME_ALIASES = {
    "": "rainbow",
    "rainbow": "rainbow",
    "default": "rainbow",
    "plain": "plain",
    "none": "plain",
    "bw": "bw-striped",
    "b-w": "bw-striped",
    "b-w-striped": "bw-striped",
    "bw-striped": "bw-striped",
    "b-w-stripes": "bw-striped",
    "bw-stripes": "bw-striped",
    "black-white": "bw-striped",
    "black-white-striped": "bw-striped",
    "black-white-stripes": "bw-striped",
    "black-and-white": "bw-striped",
    "black-and-white-striped": "bw-striped",
    "black-and-white-stripes": "bw-striped",
    "dim": "dim-striped",
    "dim-striped": "dim-striped",
    "dim-stripes": "dim-striped",
    "zebra": "dim-striped",
    "nord": "nord",
    "dracula": "dracula",
    "solarized": "solarized-dark",
    "solarized-dark": "solarized-dark",
    "matrix": "matrix",
    "ocean": "ocean",
    "high-contrast": "high-contrast",
    "highcontrast": "high-contrast",
}


def normalize_theme_name(value: Any) -> str:
    text = str(value or "").strip().lower()
    collapsed = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    if collapsed in TABLE_THEMES:
        return collapsed
    return _TABLE_THEME_ALIASES.get(collapsed, "rainbow")


def resolve_table_theme(theme_name: Any = None) -> Dict[str, Any]:
    mode = normalize_theme_name(theme_name)
    theme = dict(TABLE_THEMES.get(mode) or TABLE_THEMES["rainbow"])
    theme["name"] = mode
    return theme


SYNTAX_LABELS = [
    ("cmdlet", "Cmdlet"),
    ("action", "Verb/Action"),
    ("argument", "Argument"),
    ("value", "Value"),
    ("string", "String"),
    ("pipe", "Pipe"),
    ("selection_at", "Selection @"),
    ("selection_range", "Selection Range"),
    ("system_hash", "System #"),
    ("system_field", "System Field"),
    ("system_op", "System Operator"),
    ("system_number", "System Number"),
]


def cli_config_path() -> Path:
    env_path = str(os.environ.get("MEDEIA_CLI_CONFIG") or "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / ".config" / "medeia-macina" / "connection.json"


def default_cli_config() -> Dict[str, Any]:
    return {
        "url": "",
        "token": "",
        "appearance": {
            "prompt_text": DEFAULT_PROMPT_TEXT,
            "theme": "rainbow",
            "syntax_style": dict(DEFAULT_SYNTAX_STYLE),
        },
    }


def load_cli_config() -> Dict[str, Any]:
    config = default_cli_config()
    try:
        path = cli_config_path()
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                config["url"] = str(data.get("url") or "").strip()
                config["token"] = str(data.get("token") or "").strip()
                appearance = data.get("appearance")
                if isinstance(appearance, dict):
                    prompt = str(appearance.get("prompt_text") or "").strip()
                    if prompt:
                        config["appearance"]["prompt_text"] = prompt
                    if appearance.get("theme"):
                        config["appearance"]["theme"] = normalize_theme_name(appearance.get("theme"))
                    style = appearance.get("syntax_style")
                    if isinstance(style, dict):
                        for key, value in style.items():
                            if isinstance(key, str) and isinstance(value, str):
                                config["appearance"]["syntax_style"][key] = value
    except Exception:
        pass
    env_url = str(os.environ.get("MEDEIA_API_URL") or "").strip()
    env_token = str(os.environ.get("MEDEIA_API_TOKEN") or "").strip()
    if env_url:
        config["url"] = env_url
    if env_token:
        config["token"] = env_token
    return config


def save_cli_config(config: Dict[str, Any]) -> None:
    try:
        path = cli_config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        appearance = config.get("appearance")
        if not isinstance(appearance, dict):
            appearance = default_cli_config()["appearance"]
        payload = {
            "url": str(config.get("url") or "").strip(),
            "token": str(config.get("token") or "").strip(),
            "appearance": appearance,
        }
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(path)
        try:
            os.chmod(path, 0o600)
        except Exception:
            pass
    except Exception as exc:
        print(f"Warning: could not save CLI settings: {exc}", file=sys.stderr)


def load_connection() -> Dict[str, str]:
    config = load_cli_config()
    return {"url": str(config.get("url") or ""), "token": str(config.get("token") or "")}


def save_connection(url: str, token: str) -> None:
    config = load_cli_config()
    config["url"] = str(url or "").strip()
    config["token"] = str(token or "").strip()
    save_cli_config(config)


def load_shell_appearance() -> Dict[str, Any]:
    config = load_cli_config()
    appearance = config.get("appearance") if isinstance(config.get("appearance"), dict) else {}
    prompt_text = str(appearance.get("prompt_text") or DEFAULT_PROMPT_TEXT)
    style = dict(DEFAULT_SYNTAX_STYLE)
    raw_style = appearance.get("syntax_style")
    if isinstance(raw_style, dict):
        for key, value in raw_style.items():
            if isinstance(key, str) and isinstance(value, str):
                style[key] = value
    theme = normalize_theme_name(appearance.get("theme") or "rainbow")
    return {"prompt_text": prompt_text, "theme": theme, "syntax_style": style}
