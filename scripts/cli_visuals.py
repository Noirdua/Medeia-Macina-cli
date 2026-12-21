"""CLI-owned visual helpers: banner, startup status, and closing quote."""

from __future__ import annotations

from typing import Any, List

try:
    from rich.console import Console
    from rich.layout import Layout
    from rich.markdown import Markdown
    from rich.panel import Panel
    from rich.bar import Bar
    from rich.table import Table as RichTable
except Exception:  # pragma: no cover
    Console = None  # type: ignore
    Layout = None  # type: ignore
    Markdown = None  # type: ignore
    Panel = None  # type: ignore
    Bar = None  # type: ignore
    RichTable = None  # type: ignore

_CONSOLE = Console() if Console is not None else None


def _print(*args: Any, **kwargs: Any) -> None:
    if _CONSOLE is not None:
        _CONSOLE.print(*args, **kwargs)
    else:
        print(*args, **kwargs)


def render_banner() -> None:
    if _CONSOLE is None or Layout is None or Panel is None or Markdown is None or Bar is None or RichTable is None:
        return
    try:
        from scripts.cli_design import load_kappa

        kappa = load_kappa()
        rainbow = list(kappa.get("colors") or []) or [
            "red", "dark_orange", "yellow", "green", "blue", "purple", "magenta",
        ]
        pillar_height = int(kappa.get("height") or 21)
        bar_width = int(kappa.get("bar_width") or 36)

        def rainbow_pillar(colors: List[str], height: int = 21, width: int = 36) -> Any:
            table = RichTable.grid(padding=0)
            table.add_column(no_wrap=True)
            for index in range(height):
                color = colors[index % len(colors)]
                table.add_row(Bar(size=1, begin=0, end=1, width=width, color=color))
            return table

        root = Layout(name="root")
        root.split_row(
            Layout(name="left", ratio=int(kappa.get("left_ratio") or 2)),
            Layout(name="center", ratio=int(kappa.get("center_ratio") or 8)),
            Layout(name="right", ratio=int(kappa.get("right_ratio") or 2)),
        )
        root["left"].update(Panel(
            rainbow_pillar(rainbow, pillar_height, bar_width),
            title=str(kappa.get("title_left") or "DELTA"),
        ))
        root["right"].update(Panel(
            rainbow_pillar(list(reversed(rainbow)), pillar_height, bar_width),
            title=str(kappa.get("title_right") or "LAMBDA"),
        ))
        root["center"].update(Panel(
            Markdown(str(kappa.get("markdown") or "")),
            title=str(kappa.get("title_center") or "KAPPA"),
            height=pillar_height,
        ))
        _CONSOLE.print(root)
    except Exception:
        pass


def render_startup_status(url: str) -> None:
    if RichTable is None:
        return
    try:
        theme_kwargs: dict = {}
        try:
            from scripts.cli_config import load_shell_appearance, resolve_table_theme

            theme = resolve_table_theme(load_shell_appearance().get("theme"))
            if theme.get("header"):
                theme_kwargs["header_style"] = str(theme["header"])
            if theme.get("border"):
                theme_kwargs["border_style"] = str(theme["border"])
            rows = theme.get("rows") or []
            row_styles = [f"{fg} on {bg}" for fg, bg in rows if fg or bg]
            if row_styles:
                theme_kwargs["row_styles"] = row_styles
        except Exception:
            theme_kwargs = {}
        table = RichTable(
            title="*********<IGNITIO>*********<NOUSEMPEH>*********<RUGRAPOG>*********<OMEGHAU>*********",
            **theme_kwargs,
        )
        table.add_column("#", justify="right", no_wrap=True)
        table.add_column("STATUS")
        table.add_column("TITLE")
        table.add_column("DETAIL")
        table.add_row("1", "CONNECTED", "API", url)
        table.add_row("2", "READY", "API SHELL", "Commands connect to the API server")
        _CONSOLE.print(table)
    except Exception:
        pass


def print_quote() -> None:
    try:
        from scripts.cli_design import load_quote

        quote = load_quote()
        if quote:
            _print(f"[dim]{quote}[/dim]")
    except Exception:
        pass
