"""Диалоги каталога и присадки берут цвета из темы, а не из светлых хардкодов (AGENTS.md §10)."""

import re
from pathlib import Path

import pytest

pytest.importorskip("PyQt6")

ROOT = Path(__file__).resolve().parent.parent
_HEX_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")


@pytest.mark.parametrize(
    "rel",
    [
        "ui/dialogs.py",
        "ui/catalog_browser.py",
        "ui/catalog_browser_actions.py",
        "ui/material_dialog.py",
        "ui/edge_dialog.py",
        "ui/whats_new_dialog.py",
        "ui/main_window_core/menus_toolbars.py",
        "ui/fastener_constructor_dialog.py",
        "ui/machining_constructor_dialog.py",
    ],
)
def test_no_hardcoded_hex_colors(rel):
    src = (ROOT / rel).read_text(encoding="utf-8")
    assert not _HEX_RE.findall(src), f"{rel}: захардкоженные цвета {_HEX_RE.findall(src)}"


@pytest.mark.gui
@pytest.mark.parametrize("theme_name", ["dark", "light"])
def test_catalog_browser_group_panel_follows_theme(qapp, theme_name):
    import ui.theme as theme
    from ui.catalog_browser import CatalogBrowserDialog

    # Предыдущие GUI-тесты не должны оставлять осиротевшие окна в QApplication:
    # иначе setStyleSheet() в apply_theme() обходит тысячи зомби-виджетов.
    assert qapp.topLevelWidgets() == []

    previous = theme.current_theme()
    target = theme.DARK if theme_name == "dark" else theme.LIGHT
    try:
        theme.apply_theme(qapp, target)
        dlg = CatalogBrowserDialog()
        tree_qss = dlg.group_tree.styleSheet()
        assert target.select_bg in tree_qss
        assert target.border in tree_qss
        assert target.bg_alt in dlg._left_title.styleSheet()

        # Смена темы при открытом окне обновляет оформление через refresh_theme()
        other = theme.LIGHT if theme_name == "dark" else theme.DARK
        theme.apply_theme(qapp, other)
        dlg.refresh_theme()
        assert other.select_bg in dlg.group_tree.styleSheet()
        assert other.bg_alt in dlg._left_title.styleSheet()
        dlg.close()
    finally:
        theme.apply_theme(qapp, previous)
