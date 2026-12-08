"""Порты инверсии зависимостей доменного слоя (путь данных пользователя и каталог).

Слой `domain/` не импортирует `infra/`. Инфраструктурные адаптеры (`infra.logging_setup`,
`infra.catalog`) регистрируют реализации при импорте, сохраняя чистый направленный граф
зависимостей (`domain` ← `infra`).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable

_data_dir_provider: Callable[[], Path] | None = None
_catalog_provider: Callable[[bool], Any] | None = None


def _default_user_data_dir() -> Path:
    """Чистый stdlib-fallback каталога данных пользователя (без PyQt6/infra)."""
    if sys.platform == "win32":
        return Path.home() / "AppData" / "Local" / "NestCraft"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "NestCraft"
    return Path.home() / ".local" / "share" / "NestCraft"


def register_data_dir_provider(provider: Callable[[], Path] | None) -> None:
    """Регистрирует провайдер каталога пользовательских данных (вызывается слоем infra/)."""
    global _data_dir_provider
    _data_dir_provider = provider


def get_user_data_dir() -> Path:
    """Возвращает каталог пользовательских данных через зарегистрированный провайдер или fallback."""
    if _data_dir_provider is not None:
        return Path(_data_dir_provider())
    return _default_user_data_dir()


def register_catalog_provider(provider: Callable[[bool], Any] | None) -> None:
    """Регистрирует провайдер каталога материалов и крепежа (вызывается слоем infra/)."""
    global _catalog_provider
    _catalog_provider = provider


def get_catalog(*, auto_init: bool = False) -> Any:
    """Возвращает экземпляр каталога (при auto_init=False — только если он уже открыт)."""
    if _catalog_provider is not None:
        return _catalog_provider(bool(auto_init))
    return None
