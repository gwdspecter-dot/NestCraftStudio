# -*- coding: utf-8 -*-
"""Единый загрузчик и кеш тематических SVG-иконок из ``ui/icons/``.

Все иконки используют ``currentColor`` и перекрашиваются под текущую тему
приложения (``ui/theme.py``) с HiDPI-рендерингом (DPR 2.0). Безопасно работает
и в headless-тестах без графического контекста Qt.
"""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from infra.logging_setup import get_logger

_log = get_logger("icon_utils")

ICONS_DIR = Path(__file__).resolve().parent / "icons"

_ICON_CACHE: dict[tuple[str, str, int], Any] = {}
_PIXMAP_CACHE: dict[tuple[str, str, int], Any] = {}


def clear_icon_cache() -> None:
    """Сбрасывает кеш отрендеренных иконок (например, при смене темы)."""
    _ICON_CACHE.clear()
    _PIXMAP_CACHE.clear()


def _resolve_color(color_hex: str | None) -> str:
    if color_hex:
        return str(color_hex)
    try:
        from ui.theme import current_theme

        return str(current_theme().text)
    except Exception:
        _log.debug("Fallback to neutral icon color outside theme context", exc_info=True)
        return "#d4d4d4"


def render_svg_pixmap(
    icon_name: str,
    color_hex: str | None = None,
    size: int = 16,
) -> Any:
    """Рендерит SVG из ``ui/icons/<icon_name>`` в ``QPixmap`` нужного цвета и размера."""
    try:
        from PyQt6.QtCore import QByteArray, QRectF, Qt
        from PyQt6.QtGui import QPainter, QPixmap
        from PyQt6.QtSvg import QSvgRenderer
    except Exception:
        _log.debug("PyQt6.QtSvg unavailable; returning None pixmap for %s", icon_name)
        return None

    svg_path = ICONS_DIR / icon_name
    if not svg_path.is_file():
        _log.warning("SVG icon not found: %s", svg_path)
        return QPixmap()

    color = _resolve_color(color_hex)
    key = (icon_name, color, int(size))
    cached = _PIXMAP_CACHE.get(key)
    if cached is not None:
        return cached

    try:
        raw = svg_path.read_text(encoding="utf-8")
        tinted = raw.replace("currentColor", color).encode("utf-8")
        renderer = QSvgRenderer(QByteArray(tinted))
        if not renderer.isValid():
            return QPixmap(str(svg_path))
        dpr = 2.0
        px = max(1, int(round(size * dpr)))
        pm = QPixmap(px, px)
        pm.fill(Qt.GlobalColor.transparent)
        pm.setDevicePixelRatio(dpr)
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        renderer.render(painter, QRectF(0.0, 0.0, float(size), float(size)))
        painter.end()
        _PIXMAP_CACHE[key] = pm
        return pm
    except Exception:
        # Headless-тесты без QGuiApplication не могут создать QPixmap
        _log.debug("Failed to render SVG pixmap %s", svg_path, exc_info=True)
        return QPixmap()


def render_svg_icon(
    icon_name: str,
    color_hex: str | None = None,
    size: int = 16,
) -> Any:
    """Рендерит SVG из ``ui/icons/<icon_name>`` в ``QIcon`` с цветом текущей темы."""
    try:
        from PyQt6.QtGui import QIcon
    except Exception:
        _log.debug("PyQt6.QtGui unavailable; returning None icon for %s", icon_name)
        return None

    svg_path = ICONS_DIR / icon_name
    if not svg_path.is_file():
        _log.warning("SVG icon not found: %s", svg_path)
        return QIcon()

    color = _resolve_color(color_hex)
    key = (icon_name, color, int(size))
    cached = _ICON_CACHE.get(key)
    if cached is not None:
        return cached

    pm = render_svg_pixmap(icon_name, color, size=size)
    if pm is None or (hasattr(pm, "isNull") and pm.isNull()):
        return QIcon()
    icon = QIcon(pm)
    _ICON_CACHE[key] = icon
    return icon


_CONSTRUCTOR_SVG_HEX_RE = re.compile(r"#[0-9a-fA-F]{6}(?![0-9a-fA-F])")

_CONSTRUCTOR_DARK_MAP: dict[str, str] = {
    # монохромные иконки типов: инверсия серой шкалы под тёмный фон
    "#0c0e12": "#e9edf3",
    "#4e535c": "#cfd6e0",
    "#7b828e": "#a8b0bc",
    "#a8b0bc": "#7b828e",
    "#cfd6e0": "#4e535c",
    "#e9edf3": "#2a2e36",
    "#ffffff": "#1a1d22",
    # схемы: почти чёрные тела панелей и вспомогательные линии
    "#0f141c": "#334155",
    "#1e293b": "#475569",
    "#787880": "#94a3b8",
}

_CONSTRUCTOR_LIGHT_MAP: dict[str, str] = {
    # схемы: светлая CAD-палитра на белом фоне (монохром остаётся тёмным)
    "#0f141c": "#94a3b8",
    "#1e293b": "#cbd5e1",
    "#787880": "#64748b",
    "#e2f1ff": "#1e293b",
    "#f43f5e": "#e11d48",
    "#38bdf8": "#0284c7",
    "#7dd3fc": "#0369a1",
    "#fbbf24": "#d97706",
    "#fde68a": "#b45309",
}

MACHINING_LIGHT_SVG_OVERRIDES: dict[str, str] = {"#787880": "#475569"}


def recolor_constructor_svg(
    raw: str,
    *,
    for_dark: bool,
    extra_map: dict[str, str] | None = None,
) -> str:
    """Перекрашивает SVG иконок и CAD-схем конструкторов за один проход под тему."""
    mapping = dict(_CONSTRUCTOR_DARK_MAP if for_dark else _CONSTRUCTOR_LIGHT_MAP)
    if extra_map:
        for old_hex, new_hex in extra_map.items():
            mapping[old_hex.lower()] = new_hex
    return _CONSTRUCTOR_SVG_HEX_RE.sub(
        lambda m: mapping.get(m.group(0).lower(), m.group(0)),
        raw,
    )


def render_themed_svg_file_icon(
    svg_path: Path,
    *,
    for_dark: bool,
    size: int = 48,
    extra_map: dict[str, str] | None = None,
) -> Any:
    """Читает SVG-файл, перекрашивает под тему и рендерит в ``QIcon`` с внутренним отступом."""
    try:
        from PyQt6.QtCore import QByteArray, QRectF, Qt
        from PyQt6.QtGui import QIcon, QPainter, QPixmap
        from PyQt6.QtSvg import QSvgRenderer
    except Exception:
        _log.debug("PyQt6.QtSvg unavailable; returning None icon for %s", svg_path)
        return None

    if not svg_path.is_file():
        return QIcon()
    try:
        raw = svg_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return QIcon(str(svg_path))

    recolored = recolor_constructor_svg(raw, for_dark=for_dark, extra_map=extra_map)
    renderer = QSvgRenderer(QByteArray(recolored.encode("utf-8")))
    if not renderer.isValid():
        return QIcon(str(svg_path))

    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    margin = max(2, size // 14)
    renderer.render(painter, QRectF(margin, margin, size - 2 * margin, size - 2 * margin))
    painter.end()
    return QIcon(pm)
