"""Регрессии: перекраска SVG тёмной темы, токен рамки инпута, уникальность шорткатов."""

import ast
import re
from collections import defaultdict
from pathlib import Path

import pytest

pytest.importorskip("PyQt6")

from ui.fastener_constructor_dialog import _recolor_svg  # noqa: E402
from ui.theme import DARK, LIGHT, build_stylesheet  # noqa: E402

_ROOT = Path(__file__).resolve().parent.parent


def _recolor_one(color: str, *, for_dark: bool) -> str:
    out = _recolor_svg(f'<path fill="{color}"/>', for_dark=for_dark)
    return re.search(r'fill="([^"]+)"', out).group(1)


@pytest.mark.parametrize(
    ("src", "expected"),
    [
        ("#0c0e12", "#e9edf3"),
        ("#4e535c", "#cfd6e0"),
        ("#7b828e", "#a8b0bc"),
        ("#a8b0bc", "#7b828e"),
        ("#cfd6e0", "#4e535c"),
        ("#e9edf3", "#2a2e36"),
        ("#ffffff", "#1a1d22"),
        ("#0C0E12", "#e9edf3"),
        ("#FFFFFF", "#1a1d22"),
        ("#0F141C", "#334155"),
    ],
)
def test_recolor_svg_dark_is_single_pass(src, expected):
    """Замены не должны цепляться друг за друга (результат одной не перекрашивается второй)."""
    assert _recolor_one(src, for_dark=True) == expected


def test_recolor_svg_light_unchanged_for_monochrome():
    assert _recolor_one("#0c0e12", for_dark=False) == "#0c0e12"
    assert _recolor_one("#38BDF8", for_dark=False) == "#0284c7"


def test_recolor_svg_replaces_all_occurrences():
    raw = '<g stroke="#0c0e12" fill="#ffffff"><i fill="#0c0e12"/></g>'
    out = _recolor_svg(raw, for_dark=True)
    assert out.count("#e9edf3") == 2
    assert "#1a1d22" in out


def test_input_border_is_theme_token():
    assert DARK.input_border != DARK.bg_input
    assert LIGHT.input_border == LIGHT.border
    assert DARK.input_border in build_stylesheet(DARK)


def test_joint_schemes_tab_uses_theme_input_border():
    tab_files = [
        _ROOT / "ui" / "joint_schemes_tab.py",
        _ROOT / "ui" / "joint_schemes_pickers.py",
        _ROOT / "ui" / "joint_schemes_editor.py",
    ]
    src = "\n".join(f.read_text(encoding="utf-8") for f in tab_files)
    assert "c.input_border" in src
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", src)


def test_no_duplicate_shortcuts_in_main_window():
    """Один шорткат — одно QAction (AGENTS.md §4.6): иначе Qt считает его неоднозначным."""
    mw_files = [_ROOT / "ui" / "main_window.py"] + sorted((_ROOT / "ui" / "main_window_core").glob("*.py"))
    seen: dict[str, list[str]] = defaultdict(list)
    for mf in mw_files:
        tree = ast.parse(mf.read_text(encoding="utf-8"), filename=str(mf))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "setShortcut"
                and node.args
            ):
                arg = node.args[0]
                if isinstance(arg, ast.Call) and arg.args:
                    arg = arg.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    seen[arg.value].append(f"{mf.name}:{node.lineno}")
    dups = {k: v for k, v in seen.items() if len(v) > 1}
    assert not dups, f"Повторяющиеся шорткаты: {dups}"
