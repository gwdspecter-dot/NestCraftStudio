"""Меню «Параметры» главного окна: тема, рабочая папка, Backup настроек и окно «Параметры»."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PyQt6.QtGui import QAction, QActionGroup
from PyQt6.QtWidgets import QFileDialog, QMenuBar, QMessageBox

from infra.app_settings import (
    default_settings_backup_path,
    export_settings_backup,
    get_shortcut_overrides,
    get_theme_mode,
    import_settings_backup,
    set_theme_mode,
    settings_backup_dir,
)
from infra.workspace import ensure_workspace_ready
from ui.preferences_dialog import PreferencesDialog
from ui.shortcuts import apply_shortcuts_to_actions
from ui.theme import apply_theme_mode

_THEME_MENU_ITEMS: tuple[tuple[str, str], ...] = (
    ("system", "Системная (по умолчанию)"),
    ("light", "Светлая"),
    ("dark", "Тёмная"),
)


def _sync_theme_checks(window: Any, mode: str) -> None:
    actions: dict[str, QAction] = getattr(window, "_theme_mode_actions", {})
    act = actions.get(mode)
    if act is not None:
        act.setChecked(True)


def set_ui_theme_mode(window: Any, mode: str) -> None:
    """Сохраняет и сразу применяет выбранный режим темы интерфейса."""
    saved = set_theme_mode(mode)
    apply_theme_mode(saved)
    _sync_theme_checks(window, saved)
    labels = dict(_THEME_MENU_ITEMS)
    window.statusBar().showMessage(f"Тема интерфейса: {labels.get(saved, saved)}", 4000)


def register_and_apply_shortcuts(window: Any, mapping: dict[str, QAction]) -> None:
    """Регистрирует действия горячих клавиш главного окна и применяет сохранённые переопределения."""
    actions: dict[str, QAction] = getattr(window, "_shortcut_actions", {})
    actions.update(mapping)
    window._shortcut_actions = actions
    apply_saved_shortcuts(window)


def apply_saved_shortcuts(window: Any) -> None:
    """Применяет сохранённые переопределения горячих клавиш к действиям главного окна."""
    actions: dict[str, QAction] = getattr(window, "_shortcut_actions", {})
    if actions:
        apply_shortcuts_to_actions(actions, get_shortcut_overrides())


def save_settings_backup_action(window: Any) -> None:
    """Сохраняет резервную копию настроек приложения в подпапку `Backup` рабочей папки."""
    ensure_workspace_ready()
    default_path = default_settings_backup_path()
    selected, _ = QFileDialog.getSaveFileName(
        window,
        "Сохранить настройки в Backup",
        str(default_path),
        "Настройки NestCraft (*.json);;Все файлы (*)",
    )
    if not selected:
        return
    try:
        dst = export_settings_backup(Path(selected))
        window.statusBar().showMessage(f"Настройки сохранены: {dst}", 6000)
    except OSError as exc:
        QMessageBox.critical(
            window,
            "Сохранение настроек",
            f"Не удалось сохранить файл настроек:\n{exc}",
        )


def restore_settings_backup_action(window: Any) -> None:
    """Восстанавливает настройки приложения из файла в подпапке `Backup` рабочей папки."""
    ensure_workspace_ready()
    backup_dir = settings_backup_dir()
    backup_dir.mkdir(parents=True, exist_ok=True)
    selected, _ = QFileDialog.getOpenFileName(
        window,
        "Восстановить настройки из Backup",
        str(backup_dir),
        "Настройки NestCraft (*.json);;Все файлы (*)",
    )
    if not selected:
        return
    try:
        merged = import_settings_backup(Path(selected))
    except (OSError, ValueError) as exc:
        QMessageBox.warning(
            window,
            "Восстановление настроек",
            f"Не удалось загрузить файл настроек:\n{exc}",
        )
        return

    mode = str(merged.get("theme_mode") or "system")
    apply_theme_mode(mode)
    _sync_theme_checks(window, mode)
    apply_saved_shortcuts(window)
    window.statusBar().showMessage(f"Настройки восстановлены из: {selected}", 6000)


def open_preferences_dialog_action(window: Any) -> None:
    """Открывает окно гибких параметров приложения."""
    dlg = PreferencesDialog(
        window,
        on_applied=lambda: apply_saved_shortcuts(window),
    )
    dlg.exec()


def build_params_menu(window: Any, menubar: QMenuBar) -> None:
    """Добавляет меню «Параметры» в главное меню (вызывается сразу после «Помещение»)."""
    params_menu = menubar.addMenu("Параметры")

    theme_menu = params_menu.addMenu("Тема интерфейса")
    theme_group = QActionGroup(window)
    theme_group.setExclusive(True)
    current_mode = get_theme_mode()
    window._theme_mode_actions = {}
    for mode, title in _THEME_MENU_ITEMS:
        act = QAction(title, window)
        act.setCheckable(True)
        act.setChecked(mode == current_mode)
        act.triggered.connect(lambda checked=False, m=mode: set_ui_theme_mode(window, m))
        theme_group.addAction(act)
        theme_menu.addAction(act)
        window._theme_mode_actions[mode] = act

    params_menu.addSeparator()
    act_ws_open = QAction("Открыть рабочую папку…", window)
    act_ws_open.triggered.connect(window.open_workspace_folder_action)
    params_menu.addAction(act_ws_open)

    act_ws_settings = QAction("Настройки рабочей папки…", window)
    act_ws_settings.triggered.connect(window.open_workspace_settings_action)
    params_menu.addAction(act_ws_settings)

    params_menu.addSeparator()
    act_backup_save = QAction("Сохранить настройки в Backup…", window)
    act_backup_save.triggered.connect(lambda: save_settings_backup_action(window))
    params_menu.addAction(act_backup_save)

    act_backup_restore = QAction("Восстановить настройки из Backup…", window)
    act_backup_restore.triggered.connect(lambda: restore_settings_backup_action(window))
    params_menu.addAction(act_backup_restore)

    params_menu.addSeparator()
    act_prefs = QAction("Параметры…", window)
    act_prefs.triggered.connect(lambda: open_preferences_dialog_action(window))
    params_menu.addAction(act_prefs)


__all__ = [
    "apply_saved_shortcuts",
    "build_params_menu",
    "open_preferences_dialog_action",
    "restore_settings_backup_action",
    "save_settings_backup_action",
    "set_ui_theme_mode",
]
