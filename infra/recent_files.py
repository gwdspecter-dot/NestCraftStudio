"""Хранение и построение списка недавно открытых файлов проекта NestCraft."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from infra.logging_setup import get_logger, user_data_dir
from infra.project_serializer import _atomic_write_text

_log = get_logger("project_io")
MAX_RECENT_FILES = 10


def recent_files_path(base_dir: str | Path | None = None) -> Path:
    """Путь к JSON-файлу со списком недавних проектов."""
    root = Path(base_dir) if base_dir is not None else user_data_dir()
    return root / "recent_files.json"


def load_recent_files(
    *,
    storage_path: str | Path | None = None,
    only_existing: bool = True,
) -> list[str]:
    """Возвращает список путей к недавним файлам (от новых к старым)."""
    sf = Path(storage_path) if storage_path is not None else recent_files_path()
    if not sf.is_file():
        return []
    try:
        raw = json.loads(sf.read_text(encoding="utf-8"))
        items = raw.get("recent_files", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    except Exception:  # noqa: BLE001 — граница файлового ввода-вывода и разбора JSON
        _log.exception("Failed to read recent_files from %s", sf)
        return []

    result: list[str] = []
    seen: set[str] = set()
    for item in items:
        if not item:
            continue
        p_str = str(item).strip()
        if not p_str:
            continue
        norm = os.path.normcase(os.path.abspath(p_str))
        if norm in seen:
            continue
        if only_existing and not Path(p_str).is_file():
            continue
        seen.add(norm)
        result.append(os.path.abspath(p_str))
        if len(result) >= MAX_RECENT_FILES:
            break
    return result


def _save_recent_files_list(paths: list[str], sf: Path) -> None:
    payload = json.dumps({"recent_files": paths[:MAX_RECENT_FILES]}, ensure_ascii=False, indent=2)
    try:
        _atomic_write_text(sf, payload)
    except Exception:  # noqa: BLE001 — граница атомарной записи JSON-файла недавних проектов
        _log.exception("Failed to write recent_files to %s", sf)


def add_recent_file(
    path: str | Path,
    *,
    storage_path: str | Path | None = None,
    max_items: int = MAX_RECENT_FILES,
) -> list[str]:
    """Добавляет путь на первое место в списке недавних файлов (без дублей)."""
    sf = Path(storage_path) if storage_path is not None else recent_files_path()
    target_abs = os.path.abspath(str(path))
    target_norm = os.path.normcase(target_abs)

    existing = load_recent_files(storage_path=sf, only_existing=False)
    updated = [target_abs]
    for p in existing:
        if os.path.normcase(os.path.abspath(p)) != target_norm:
            updated.append(os.path.abspath(p))
        if len(updated) >= max(1, int(max_items)):
            break

    _save_recent_files_list(updated, sf)
    return updated


def remove_recent_file(
    path: str | Path,
    *,
    storage_path: str | Path | None = None,
) -> list[str]:
    """Удаляет указанный путь из списка недавних файлов."""
    sf = Path(storage_path) if storage_path is not None else recent_files_path()
    target_norm = os.path.normcase(os.path.abspath(str(path)))
    existing = load_recent_files(storage_path=sf, only_existing=False)
    updated = [p for p in existing if os.path.normcase(os.path.abspath(p)) != target_norm]
    _save_recent_files_list(updated, sf)
    return updated


def clear_recent_files(*, storage_path: str | Path | None = None) -> None:
    """Очищает список недавних файлов."""
    sf = Path(storage_path) if storage_path is not None else recent_files_path()
    _save_recent_files_list([], sf)


@dataclass(frozen=True)
class RecentFileEntry:
    """Элемент списка «Последние файлы» для домашней страницы и меню."""

    path: str
    name: str
    directory: str
    exists: bool = True


def build_recent_file_entries(
    paths: list[str] | None = None,
    *,
    storage_path: str | Path | None = None,
    only_existing: bool = True,
) -> list[RecentFileEntry]:
    """Формирует упорядоченный список записей «Последние файлы» (от последних открытых к более ранним)."""
    raw_paths = (
        load_recent_files(storage_path=storage_path, only_existing=only_existing)
        if paths is None
        else paths
    )
    entries: list[RecentFileEntry] = []
    seen: set[str] = set()
    for raw in raw_paths:
        p_str = str(raw or "").strip()
        if not p_str:
            continue
        abs_path = os.path.abspath(p_str)
        norm = os.path.normcase(abs_path)
        if norm in seen:
            continue
        p = Path(abs_path)
        exists = p.is_file()
        if only_existing and not exists:
            continue
        seen.add(norm)
        entries.append(
            RecentFileEntry(
                path=abs_path,
                name=p.name or abs_path,
                directory=str(p.parent),
                exists=exists,
            )
        )
        if len(entries) >= MAX_RECENT_FILES:
            break
    return entries
