"""Настройки приложения (тема, горячие клавиши) и резервное копирование в папку `Backup`.

Хранит рабочие параметры в `settings.json` системного профиля (рядом с `workspace_dir`),
а экспорт/импорт выполняет в подпапку `Backup` единой рабочей папки пользователя.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from infra.atomic_io import _atomic_write_text
from infra.logging_setup import get_logger
from infra.workspace import (
    SETTINGS_VERSION,
    ensure_workspace_structure,
    load_app_settings,
    save_app_settings,
    workspace_subdir,
)

_log = get_logger("app_settings")

THEME_MODES: tuple[str, ...] = ("system", "light", "dark")
DEFAULT_THEME_MODE = "system"
DEFAULT_BACKUP_FILENAME = "nestcraft_settings.json"
BACKUP_FORMAT_KIND = "nestcraft_settings_backup"
BACKUP_FORMAT_VERSION = 1

# Ключи настроек, которые переносятся при экспорте/импорте резервной копии
_PORTABLE_KEYS: tuple[str, ...] = (
    "theme_mode",
    "shortcuts",
)


def normalize_theme_mode(raw: Any) -> str:
    """Приводит значение режима темы к одному из допустимых: `system`, `light`, `dark`."""
    value = str(raw or "").strip().lower()
    if value in THEME_MODES:
        return value
    return DEFAULT_THEME_MODE


def get_theme_mode(profile_dir: Path | str | None = None) -> str:
    """Возвращает сохранённый режим темы интерфейса (`system` по умолчанию)."""
    settings = load_app_settings(profile_dir)
    return normalize_theme_mode(settings.get("theme_mode"))


def set_theme_mode(mode: str, profile_dir: Path | str | None = None) -> str:
    """Сохраняет выбранный режим темы интерфейса в `settings.json`."""
    normalized = normalize_theme_mode(mode)
    settings = load_app_settings(profile_dir)
    settings["theme_mode"] = normalized
    save_app_settings(settings, profile_dir)
    return normalized


def _sanitize_shortcuts(raw: Any) -> dict[str, str]:
    """Фильтрует словарь переопределений горячих клавиш, оставляя только строковые пары."""
    if not isinstance(raw, dict):
        return {}
    cleaned: dict[str, str] = {}
    for key, value in raw.items():
        action_id = str(key).strip()
        if not action_id:
            continue
        if isinstance(value, str):
            cleaned[action_id] = value.strip()
    return cleaned


def get_shortcut_overrides(profile_dir: Path | str | None = None) -> dict[str, str]:
    """Возвращает словарь переопределённых горячих клавиш `{action_id: sequence}`."""
    settings = load_app_settings(profile_dir)
    return _sanitize_shortcuts(settings.get("shortcuts"))


def set_shortcut_overrides(
    overrides: dict[str, str],
    profile_dir: Path | str | None = None,
) -> dict[str, str]:
    """Сохраняет словарь переопределённых горячих клавиш в `settings.json`."""
    cleaned = _sanitize_shortcuts(overrides)
    settings = load_app_settings(profile_dir)
    if cleaned:
        settings["shortcuts"] = cleaned
    else:
        settings.pop("shortcuts", None)
    save_app_settings(settings, profile_dir)
    return cleaned


def settings_backup_dir(root: Path | str | None = None) -> Path:
    """Возвращает путь к папке `Backup` внутри единой рабочей папки."""
    return workspace_subdir("backup", root=root)


def default_settings_backup_path(root: Path | str | None = None) -> Path:
    """Возвращает путь по умолчанию для файла резервной копии настроек."""
    return settings_backup_dir(root=root) / DEFAULT_BACKUP_FILENAME


def export_settings_backup(
    target_path: Path | str | None = None,
    *,
    profile_dir: Path | str | None = None,
    workspace_root: Path | str | None = None,
) -> Path:
    """Сохраняет настройки приложения в JSON-файл резервной копии (атомарно).

    Если `target_path` не указан, файл создаётся в `<рабочая папка>/Backup/nestcraft_settings.json`.
    """
    if target_path is None:
        ensure_workspace_structure(workspace_root)
        dst = default_settings_backup_path(workspace_root)
    else:
        dst = Path(target_path)
        dst.parent.mkdir(parents=True, exist_ok=True)

    current = load_app_settings(profile_dir)
    settings_payload: dict[str, Any] = {
        "theme_mode": normalize_theme_mode(current.get("theme_mode")),
        "shortcuts": _sanitize_shortcuts(current.get("shortcuts")),
    }
    for key, value in current.items():
        if key not in settings_payload and key not in ("version",):
            settings_payload[key] = value

    envelope: dict[str, Any] = {
        "format": BACKUP_FORMAT_KIND,
        "format_version": BACKUP_FORMAT_VERSION,
        "settings_version": current.get("version", SETTINGS_VERSION),
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "settings": settings_payload,
    }
    _atomic_write_text(dst, json.dumps(envelope, ensure_ascii=False, indent=2))
    _log.info("Настройки сохранены в резервную копию: %s", dst)
    return dst


def import_settings_backup(
    source_path: Path | str,
    *,
    profile_dir: Path | str | None = None,
    restore_workspace_dir: bool = False,
) -> dict[str, Any]:
    """Восстанавливает настройки приложения из JSON-файла резервной копии.

    По умолчанию сохраняет текущий `workspace_dir`, чтобы восстановление бэкапа на
    другом компьютере не ломало путь к рабочей папке. Поддерживаются как файлы
    формата `nestcraft_settings_backup`, так и прямой словарь `settings.json`.
    """
    src = Path(source_path)
    if not src.is_file():
        raise FileNotFoundError(f"Файл настроек не найден: {src}")

    raw_text = src.read_text(encoding="utf-8")
    data = json.loads(raw_text)
    if not isinstance(data, dict):
        raise ValueError("Файл резервной копии настроек должен содержать JSON-объект.")

    if data.get("format") == BACKUP_FORMAT_KIND:
        incoming = data.get("settings")
        if not isinstance(incoming, dict):
            raise ValueError("Некорректная структура резервной копии: отсутствует объект 'settings'.")
    else:
        incoming = data

    merged = load_app_settings(profile_dir)
    if "theme_mode" in incoming:
        merged["theme_mode"] = normalize_theme_mode(incoming.get("theme_mode"))
    if "shortcuts" in incoming:
        cleaned_shortcuts = _sanitize_shortcuts(incoming.get("shortcuts"))
        if cleaned_shortcuts:
            merged["shortcuts"] = cleaned_shortcuts
        else:
            merged.pop("shortcuts", None)
    if restore_workspace_dir and "workspace_dir" in incoming:
        ws_raw = str(incoming.get("workspace_dir") or "").strip()
        if ws_raw:
            merged["workspace_dir"] = ws_raw

    save_app_settings(merged, profile_dir)
    _log.info("Настройки восстановлены из резервной копии: %s", src)
    return merged


__all__ = [
    "BACKUP_FORMAT_KIND",
    "BACKUP_FORMAT_VERSION",
    "DEFAULT_BACKUP_FILENAME",
    "DEFAULT_THEME_MODE",
    "THEME_MODES",
    "default_settings_backup_path",
    "export_settings_backup",
    "get_shortcut_overrides",
    "get_theme_mode",
    "import_settings_backup",
    "normalize_theme_mode",
    "set_shortcut_overrides",
    "set_theme_mode",
    "settings_backup_dir",
]
