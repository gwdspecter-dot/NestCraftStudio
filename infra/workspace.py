"""Управление единой рабочей папкой пользователя («как в Базисе») и настройками приложения.

Разделяет два контура хранения:
1. Системный профиль (`user_data_dir()` в AppData) — `settings.json`, логи,
   PID-автосохранение и история недавних файлов.
2. Единая рабочая папка пользователя (`workspace_dir()`, по умолчанию
   `Документы\\NestCraft`) — подпапки `База данных`, `Текстуры`, `Фурнитура`,
   `Библиотеки`, `Проекты`, `Документы`.
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal

from domain.ports import WORKSPACE_SUBDIRS, register_workspace_dir_provider
from infra.atomic_io import _atomic_write_text
from infra.logging_setup import get_logger, user_data_dir

_log = get_logger("workspace")

SETTINGS_FILENAME = "settings.json"
SETTINGS_VERSION = 1
CATALOG_DB_FILENAME = "nestcraft_catalog.db"

WORKSPACE_SUBDIR_DESCRIPTIONS: tuple[tuple[str, str, str], ...] = (
    ("database", WORKSPACE_SUBDIRS["database"], "База данных материалов, кромок и крепежа (SQLite)"),
    ("textures", WORKSPACE_SUBDIRS["textures"], "Текстуры материалов и кромок"),
    ("fasteners", WORKSPACE_SUBDIRS["fasteners"], "Пользовательский крепёж и схемы стыков"),
    ("libraries", WORKSPACE_SUBDIRS["libraries"], "Обработки, шаблоны, фрагменты и модули"),
    ("projects", WORKSPACE_SUBDIRS["projects"], "Проекты по умолчанию для открытия и сохранения"),
    ("documents", WORKSPACE_SUBDIRS["documents"], "Спецификации, карты раскроя и отчёты"),
    ("backup", WORKSPACE_SUBDIRS["backup"], "Резервные копии настроек приложения"),
)

_LEGACY_FASTENER_FILES: tuple[str, ...] = (
    "fastener_constructor_rows.json",
    "fastener_constructor_eccentric_rows.json",
    "fastener_constructor_dowel_rows.json",
    "fastener_constructor_hinge_rows.json",
    "fastener_constructor_corner_bracket_rows.json",
    "fastener_constructor_double_minifix_rows.json",
    "fastener_constructor_shelf_pin_rows.json",
    "joint_schemes.json",
)

_LEGACY_LIBRARY_FILES: tuple[str, ...] = (
    "machining_constructor_rows.json",
)

_SQLITE_TRANSIENT_SUFFIXES: tuple[str, ...] = (".db-wal", ".db-shm", ".db-journal")


@dataclass(frozen=True)
class WorkspaceSwitchResult:
    """Итог переключения или переноса единой рабочей папки."""

    old_dir: Path
    new_dir: Path
    mode: Literal["move", "connect"]
    copied_files: int = 0
    skipped_files: int = 0
    changed: bool = True
    warnings: list[str] = field(default_factory=list)


def settings_file_path(profile_dir: Path | str | None = None) -> Path:
    """Возвращает путь к файлу настроек `settings.json` в системном профиле."""
    base = Path(profile_dir) if profile_dir is not None else user_data_dir()
    return base / SETTINGS_FILENAME


def default_documents_dir() -> Path:
    """Возвращает пользовательский каталог «Документы» текущей ОС."""
    try:
        from PyQt6.QtCore import QStandardPaths

        loc = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        if loc:
            return Path(loc)
    except (ImportError, RuntimeError) as exc:
        # В чистом Python/консоли без PyQt6 используем стандартный путь
        _log.debug("QStandardPaths.DocumentsLocation недоступен: %s", exc)
    return Path.home() / "Documents"


def default_workspace_dir() -> Path:
    """Путь к единой рабочей папке по умолчанию (`Документы/NestCraft`)."""
    return default_documents_dir() / "NestCraft"


def load_app_settings(profile_dir: Path | str | None = None) -> dict[str, Any]:
    """Читает `settings.json`; при отсутствии или ошибке разбора возвращает пустой словарь."""
    sf = settings_file_path(profile_dir)
    if not sf.is_file():
        return {}
    try:
        raw = json.loads(sf.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return dict(raw)
    except (OSError, json.JSONDecodeError, ValueError, TypeError):
        _log.exception("Не удалось прочитать настройки приложения из %s", sf)
    return {}


def save_app_settings(
    settings: dict[str, Any],
    profile_dir: Path | str | None = None,
) -> Path:
    """Атомарно сохраняет словарь настроек в `settings.json`."""
    sf = settings_file_path(profile_dir)
    if sf.is_file():
        try:
            parsed = json.loads(sf.read_text(encoding="utf-8"))
            if not isinstance(parsed, dict):
                raise ValueError("settings.json root is not a JSON object")
        except (OSError, json.JSONDecodeError, ValueError, TypeError) as exc:
            _log.warning("Повреждённый %s сохраняется в резервную копию перед перезаписью: %s", sf, exc)
            try:
                ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
                backup_path = sf.with_name(f"{sf.name}.corrupt.{ts}.bak")
                shutil.copy2(sf, backup_path)
            except OSError as copy_exc:
                _log.debug("Не удалось сохранить резервную копию повреждённого %s: %s", sf, copy_exc)
    payload = dict(settings)
    payload.setdefault("version", SETTINGS_VERSION)
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    _atomic_write_text(sf, text)
    return sf


def get_configured_workspace_dir(profile_dir: Path | str | None = None) -> Path:
    """Возвращает настроенный путь рабочей папки или путь по умолчанию."""
    settings = load_app_settings(profile_dir)
    raw = str(settings.get("workspace_dir") or "").strip()
    if raw:
        return Path(os.path.expandvars(raw)).expanduser()
    return default_workspace_dir()


def workspace_dir() -> Path:
    """Текущий корень единой рабочей папки пользователя."""
    return get_configured_workspace_dir()


register_workspace_dir_provider(workspace_dir)


def workspace_subdir(key: str, root: Path | str | None = None) -> Path:
    """Возвращает путь к подпапке рабочей папки по ключу из `WORKSPACE_SUBDIRS`."""
    if key not in WORKSPACE_SUBDIRS:
        raise KeyError(f"Неизвестный раздел рабочей папки: {key!r}")
    base = Path(root) if root is not None else workspace_dir()
    return base / WORKSPACE_SUBDIRS[key]


def ensure_workspace_structure(root: Path | str | None = None) -> Path:
    """Создаёт корень рабочей папки и все стандартные подпапки, возвращая путь к корню."""
    base = Path(root) if root is not None else workspace_dir()
    base.mkdir(parents=True, exist_ok=True)
    for folder_name in WORKSPACE_SUBDIRS.values():
        (base / folder_name).mkdir(parents=True, exist_ok=True)
    return base


def _copy_if_target_missing(src: Path, dst: Path, *, allow_empty_overwrite: bool = False) -> bool:
    """Копирует `src` в `dst`, если исходный файл непустой, а целевой отсутствует."""
    try:
        if not src.is_file() or src.stat().st_size <= 0:
            return False
        if dst.exists():
            if not allow_empty_overwrite or dst.stat().st_size > 0:
                return False
        if src.resolve() == dst.resolve():
            return False
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        return True
    except OSError:
        _log.exception("Ошибка миграции файла %s → %s", src, dst)
        return False


def migrate_legacy_user_data(
    *,
    legacy_dir: Path | str | None = None,
    target_workspace: Path | str | None = None,
) -> list[Path]:
    """Переносит существующие данные из старого каталога `AppData` в единую рабочую папку.

    Существующие файлы в целевой рабочей папке не перезаписываются; исходные
    файлы в `AppData` сохраняются как резервная копия.
    """
    src_root = Path(legacy_dir) if legacy_dir is not None else user_data_dir()
    dst_root = ensure_workspace_structure(target_workspace)

    try:
        if src_root.resolve() == dst_root.resolve():
            return []
    except OSError as exc:
        _log.debug("Не удалось сравнить пути при миграции (%s, %s): %s", src_root, dst_root, exc)

    migrated: list[Path] = []

    legacy_db = src_root / "catalog" / CATALOG_DB_FILENAME
    target_db = workspace_subdir("database", dst_root) / CATALOG_DB_FILENAME
    if _copy_if_target_missing(legacy_db, target_db, allow_empty_overwrite=True):
        migrated.append(target_db)

    fasteners_dir = workspace_subdir("fasteners", dst_root)
    for fname in _LEGACY_FASTENER_FILES:
        if _copy_if_target_missing(src_root / fname, fasteners_dir / fname):
            migrated.append(fasteners_dir / fname)

    libraries_dir = workspace_subdir("libraries", dst_root)
    for fname in _LEGACY_LIBRARY_FILES:
        if _copy_if_target_missing(src_root / fname, libraries_dir / fname):
            migrated.append(libraries_dir / fname)

    if migrated:
        _log.info(
            "Перенесено %d файлов из старого каталога %s в %s",
            len(migrated),
            src_root,
            dst_root,
        )
    return migrated


def ensure_workspace_ready(
    *,
    profile_dir: Path | str | None = None,
    root: Path | str | None = None,
) -> Path:
    """Гарантирует создание структуры рабочей папки и перенос legacy-данных при старте."""
    target = Path(root) if root is not None else get_configured_workspace_dir(profile_dir)
    ensure_workspace_structure(target)
    legacy = Path(profile_dir) if profile_dir is not None else user_data_dir()
    migrate_legacy_user_data(legacy_dir=legacy, target_workspace=target)
    return target


def _is_transient_sqlite_file(path: Path) -> bool:
    name_l = path.name.lower()
    return any(name_l.endswith(sfx) for sfx in _SQLITE_TRANSIENT_SUFFIXES)


def _copy_subdir_contents(src_sub: Path, dst_sub: Path) -> tuple[int, int, list[str]]:
    """Копирует файлы из одной подпапки рабочей директории в другую без перезаписи существующих."""
    copied = 0
    skipped = 0
    warnings: list[str] = []
    if not src_sub.is_dir():
        return copied, skipped, warnings

    for item in src_sub.rglob("*"):
        if not item.is_file() or _is_transient_sqlite_file(item):
            continue
        rel = item.relative_to(src_sub)
        dst_file = dst_sub / rel
        if dst_file.exists():
            skipped += 1
            continue
        try:
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, dst_file)
            copied += 1
        except OSError as exc:
            _log.exception("Не удалось скопировать %s → %s", item, dst_file)
            warnings.append(f"{rel}: {exc}")
    return copied, skipped, warnings


def switch_workspace_dir(
    new_root: Path | str | None,
    *,
    mode: Literal["move", "connect"] = "move",
    profile_dir: Path | str | None = None,
    before_switch: Callable[[], None] | None = None,
) -> WorkspaceSwitchResult:
    """Переключает единую рабочую папку на новый путь (или сбрасывает на путь по умолчанию).

    При `mode="move"` переносит файлы подпапок без затирания существующих файлов в новой папке.
    При `mode="connect"` подключает указанную папку и создаёт только недостающие подпапки.
    Передача `new_root=None` или пустой строки сбрасывает настройку на путь по умолчанию.
    """
    if mode not in ("move", "connect"):
        raise ValueError(f"Неизвестный режим смены рабочей папки: {mode!r}")

    old_root = get_configured_workspace_dir(profile_dir)
    reset_to_default = new_root is None or not str(new_root).strip()
    target_root = default_workspace_dir() if reset_to_default else Path(str(new_root).strip()).expanduser()

    try:
        same_dir = old_root.resolve() == target_root.resolve()
    except OSError:
        same_dir = os.path.normcase(os.path.abspath(str(old_root))) == os.path.normcase(
            os.path.abspath(str(target_root))
        )

    if same_dir:
        ensure_workspace_structure(target_root)
        if reset_to_default:
            settings = load_app_settings(profile_dir)
            if settings.get("workspace_dir"):
                settings["workspace_dir"] = ""
                save_app_settings(settings, profile_dir)
        return WorkspaceSwitchResult(
            old_dir=old_root,
            new_dir=target_root,
            mode=mode,
            changed=False,
        )

    if mode == "move":
        try:
            old_check = old_root.resolve()
            target_check = target_root.resolve()
        except OSError as exc:
            _log.debug(
                "Не удалось разрешить пути при проверке вложенности рабочей папки (%s) — "
                "используется лексическая проверка abspath",
                exc,
            )
            old_check = Path(os.path.normcase(os.path.abspath(str(old_root))))
            target_check = Path(os.path.normcase(os.path.abspath(str(target_root))))
        if target_check.is_relative_to(old_check):
            raise ValueError(
                "Нельзя перенести рабочую папку внутрь её собственной подпапки "
                f"({target_check}). Выберите отдельную папку."
            )

    if before_switch is not None:
        before_switch()

    ensure_workspace_structure(target_root)

    copied = 0
    skipped = 0
    warnings: list[str] = []
    if mode == "move":
        for folder_name in WORKSPACE_SUBDIRS.values():
            c, s, w = _copy_subdir_contents(old_root / folder_name, target_root / folder_name)
            copied += c
            skipped += s
            warnings.extend(w)

    settings = load_app_settings(profile_dir)
    settings["workspace_dir"] = "" if reset_to_default else str(target_root.resolve())
    save_app_settings(settings, profile_dir)

    _log.info(
        "Рабочая папка переключена (%s): %s → %s (скопировано: %d, пропущено: %d)",
        mode,
        old_root,
        target_root,
        copied,
        skipped,
    )
    return WorkspaceSwitchResult(
        old_dir=old_root,
        new_dir=target_root,
        mode=mode,
        copied_files=copied,
        skipped_files=skipped,
        changed=True,
        warnings=warnings,
    )


def to_workspace_texture_path(raw_path: str | Path, root: Path | str | None = None) -> str:
    """Преобразует путь к текстуре в относительный к папке `Текстуры`, если файл лежит внутри неё."""
    text = str(raw_path or "").strip()
    if not text:
        return ""
    p = Path(text)
    if not p.is_absolute():
        return p.as_posix()

    textures_root = workspace_subdir("textures", root)
    try:
        rel = p.resolve().relative_to(textures_root.resolve())
        return rel.as_posix()
    except (ValueError, OSError):
        return str(p)


def resolve_texture_path(stored_path: str | Path, root: Path | str | None = None) -> Path | None:
    """Разворачивает сохранённый в БД путь к текстуре (относительный или абсолютный) в `Path`."""
    text = str(stored_path or "").strip()
    if not text:
        return None
    p = Path(text)
    if p.is_absolute():
        return p
    return workspace_subdir("textures", root) / p


__all__ = [
    "CATALOG_DB_FILENAME",
    "SETTINGS_FILENAME",
    "SETTINGS_VERSION",
    "WORKSPACE_SUBDIR_DESCRIPTIONS",
    "WorkspaceSwitchResult",
    "default_documents_dir",
    "default_workspace_dir",
    "ensure_workspace_ready",
    "ensure_workspace_structure",
    "get_configured_workspace_dir",
    "load_app_settings",
    "migrate_legacy_user_data",
    "resolve_texture_path",
    "save_app_settings",
    "settings_file_path",
    "switch_workspace_dir",
    "to_workspace_texture_path",
    "workspace_dir",
    "workspace_subdir",
]
