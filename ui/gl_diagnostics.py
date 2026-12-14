"""Чистые функции диагностики и форматирования ошибок OpenGL 3.3 Core (без импорта GL/Qt)."""

from __future__ import annotations

import re
from typing import Any

MIN_OPENGL_VERSION: tuple[int, int] = (3, 3)

_GL_VERSION_RE = re.compile(r"^\s*(\d+)\.(\d+)")


def decode_gl_string(raw: Any) -> str:
    """Безопасно преобразует ответ ``glGetString`` (``bytes``/``str``/``None``) в строку."""
    if raw is None:
        return ""
    if isinstance(raw, (bytes, bytearray)):
        return raw.decode("utf-8", errors="replace").strip()
    return str(raw).strip()


def parse_opengl_version(version_str: str | None) -> tuple[int, int] | None:
    """Извлекает ``(major, minor)`` из строки ``GL_VERSION`` или возвращает ``None``."""
    text = decode_gl_string(version_str)
    if not text:
        return None
    m = _GL_VERSION_RE.match(text)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def is_opengl_version_supported(
    version_str: str | None,
    min_version: tuple[int, int] = MIN_OPENGL_VERSION,
) -> bool | None:
    """Проверяет, удовлетворяет ли ``GL_VERSION`` минимальному требованию.

    Возвращает ``True`` / ``False`` при распознанной версии, либо ``None``, если строку
    не удалось разобрать.
    """
    parsed = parse_opengl_version(version_str)
    if parsed is None:
        return None
    return parsed >= min_version


def format_opengl_init_error(
    *,
    gl_version: str | None = None,
    gl_renderer: str | None = None,
    gl_vendor: str | None = None,
    exc: BaseException | None = None,
) -> str:
    """Формирует понятное сообщение пользователю при ошибке инициализации OpenGL 3.3 Core."""
    min_major, min_minor = MIN_OPENGL_VERSION
    lines = [
        f"Не удалось инициализировать 3D-вьюпорт: нужна видеокарта с поддержкой "
        f"OpenGL {min_major}.{min_minor} Core; обновите драйвер видеокарты.",
    ]

    ver_text = decode_gl_string(gl_version)
    ren_text = decode_gl_string(gl_renderer)
    ven_text = decode_gl_string(gl_vendor)

    hw_lines: list[str] = []
    if ver_text:
        hw_lines.append(f"Обнаружен OpenGL: {ver_text}")
    if ren_text:
        hw_lines.append(f"Графический адаптер: {ren_text}")
    if ven_text:
        hw_lines.append(f"Производитель драйвера: {ven_text}")
    if hw_lines:
        lines.append("\n" + "\n".join(hw_lines))

    if exc is not None:
        lines.append(f"\nТехнические детали: {exc}")

    return "\n".join(lines)


__all__ = [
    "MIN_OPENGL_VERSION",
    "decode_gl_string",
    "parse_opengl_version",
    "is_opengl_version_supported",
    "format_opengl_init_error",
]
