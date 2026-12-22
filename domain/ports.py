"""Порты инверсии зависимостей доменного слоя (пути данных, рабочая папка и каталог).

Слой `domain/` не импортирует `infra/`. Инфраструктурные адаптеры (`infra.logging_setup`,
`infra.workspace`, `infra.catalog`) регистрируют реализации при импорте, сохраняя чистый
направленный граф зависимостей (`domain` ← `infra`).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable

# Фиксированная структура подпапок единой рабочей папки пользователя
WORKSPACE_SUBDIRS: dict[str, str] = {
    "database": "База данных",
    "textures": "Текстуры",
    "fasteners": "Фурнитура",
    "libraries": "Библиотеки",
    "projects": "Проекты",
    "documents": "Документы",
    "backup": "Backup",
}

_data_dir_provider: Callable[[], Path] | None = None
_workspace_dir_provider: Callable[[], Path] | None = None
_catalog_provider: Callable[[bool], Any] | None = None
_assoc_reapply_hook: Callable[..., Any] | None = None


def _default_user_data_dir() -> Path:
    """Чистый stdlib-fallback каталога данных пользователя (без PyQt6/infra)."""
    if sys.platform == "win32":
        return Path.home() / "AppData" / "Local" / "NestCraft"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "NestCraft"
    return Path.home() / ".local" / "share" / "NestCraft"


def _default_workspace_dir() -> Path:
    """Чистый stdlib-fallback единой рабочей папки пользователя (Документы/NestCraft)."""
    return Path.home() / "Documents" / "NestCraft"


def register_data_dir_provider(provider: Callable[[], Path] | None) -> None:
    """Регистрирует провайдер каталога пользовательских данных (вызывается слоем infra/)."""
    global _data_dir_provider
    _data_dir_provider = provider


def get_user_data_dir() -> Path:
    """Возвращает каталог пользовательских данных через зарегистрированный провайдер или fallback."""
    if _data_dir_provider is not None:
        return Path(_data_dir_provider())
    return _default_user_data_dir()


def register_workspace_dir_provider(provider: Callable[[], Path] | None) -> None:
    """Регистрирует провайдер единой рабочей папки пользователя (вызывается слоем infra/)."""
    global _workspace_dir_provider
    _workspace_dir_provider = provider


def get_workspace_dir() -> Path:
    """Возвращает корень единой рабочей папки через провайдер или fallback."""
    if _workspace_dir_provider is not None:
        return Path(_workspace_dir_provider())
    return _default_workspace_dir()


def get_workspace_subdir(key: str) -> Path:
    """Возвращает путь к стандартной подпапке рабочей папки по ключу из `WORKSPACE_SUBDIRS`."""
    if key not in WORKSPACE_SUBDIRS:
        raise KeyError(f"Неизвестный раздел рабочей папки: {key!r}")
    return get_workspace_dir() / WORKSPACE_SUBDIRS[key]


def register_catalog_provider(provider: Callable[[bool], Any] | None) -> None:
    """Регистрирует провайдер каталога материалов и крепежа (вызывается слоем infra/)."""
    global _catalog_provider
    _catalog_provider = provider


def get_catalog(*, auto_init: bool = False) -> Any:
    """Возвращает экземпляр каталога (при auto_init=False — только если он уже открыт)."""
    if _catalog_provider is not None:
        return _catalog_provider(bool(auto_init))
    return None


def register_assoc_reapply_hook(hook: Callable[..., Any] | None) -> None:
    """Регистрирует обработчик пересчёта ассоциативных ссылок после пересчёта стыков."""
    global _assoc_reapply_hook
    _assoc_reapply_hook = hook


def reapply_assocs_in_blocks(blocks: list[Any], *, rebuild_geometry: bool = True) -> Any:
    """Вызывает зарегистрированный пересчёт ассоциативных ссылок для списка блоков."""
    if _assoc_reapply_hook is not None:
        return _assoc_reapply_hook(blocks, rebuild_geometry=rebuild_geometry)
    return []
