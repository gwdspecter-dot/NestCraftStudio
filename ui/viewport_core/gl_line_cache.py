"""Кэш статических VBO для пакетной отрисовки линий рёбер и каркаса отверстий.

Хранит по одному VAO+VBO на именованный проход (``solid``, ``xray_hidden``,
``xray_visible``) и список цветовых диапазонов ``(color, offset, count)``.
При вращении и зуме камеры, когда состав, позы, поколения геометрии и цвета
панелей не меняются, кадр рисуется без Python-цикла по отверстиям, без
``np.concatenate`` и без перезаливки буфера ``glBufferData``.
"""

from __future__ import annotations

import ctypes
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np
from OpenGL.GL import (
    GL_ARRAY_BUFFER,
    GL_FALSE,
    GL_FLOAT,
    GL_LINES,
    GL_STATIC_DRAW,
    glBindBuffer,
    glBindVertexArray,
    glBufferData,
    glDrawArrays,
    glEnableVertexAttribArray,
    glGenBuffers,
    glGenVertexArrays,
    glVertexAttribPointer,
)


def normalize_line_color(color: tuple[float, ...]) -> tuple[float, ...]:
    """Нормализует RGB/RGBA цвет для стабильного ключа батча."""
    r_val = round(float(color[0]), 4)
    g_val = round(float(color[1]), 4)
    b_val = round(float(color[2]), 4)
    if len(color) > 3 and abs(float(color[3]) - 1.0) > 1e-4:
        return (r_val, g_val, b_val, round(float(color[3]), 4))
    return (r_val, g_val, b_val)


def build_panel_edges_cache_key(
    items: list[tuple[Any, tuple[float, ...], bool]],
    panel_key_fn: Callable[[Any], int],
) -> tuple[Any, ...]:
    """Строит легковесный ключ кэша линий рёбер по списку (panel, color, include_features)."""
    return tuple(
        (
            panel_key_fn(p),
            p.pose_key() if hasattr(p, "pose_key") else (p.x, p.y, p.z, p.width, p.height, p.depth),
            int(getattr(p, "geometry_generation", 0)),
            id(getattr(p, "edge_data", None)),
            len(getattr(p, "holes", ())),
            len(getattr(p, "grooves", ())),
            normalize_line_color(col),
            bool(inc),
        )
        for p, col, inc in items
    )


def pack_line_batches(
    batches: dict[tuple[float, ...], list[np.ndarray]],
) -> tuple[np.ndarray, list[tuple[tuple[float, ...], int, int]]]:
    """Упаковывает словарь цветовых батчей в единый float32 массив и диапазоны (color, offset, count)."""
    ordered_chunks: list[np.ndarray] = []
    ranges: list[tuple[tuple[float, ...], int, int]] = []
    offset = 0
    for color_key, chunks in batches.items():
        if not chunks:
            continue
        valid = [c for c in chunks if c is not None and len(c) >= 2]
        if not valid:
            continue
        merged = valid[0] if len(valid) == 1 else np.concatenate(valid, axis=0)
        merged = np.ascontiguousarray(merged, dtype=np.float32).reshape(-1, 3)
        count = int(len(merged))
        if count < 2:
            continue
        ordered_chunks.append(merged)
        ranges.append((color_key, offset, count))
        offset += count
    if not ordered_chunks:
        return np.zeros((0, 3), dtype=np.float32), []
    packed = (
        ordered_chunks[0]
        if len(ordered_chunks) == 1
        else np.ascontiguousarray(np.concatenate(ordered_chunks, axis=0), dtype=np.float32)
    )
    return packed, ranges


@dataclass
class _LineSlot:
    key: Any = None
    vao: int = 0
    vbo: int = 0
    ranges: list[tuple[tuple[float, ...], int, int]] = field(default_factory=list)


class StaticLineBatchCache:
    """Кэш статических VBO линий по именованным проходам сцены."""

    def __init__(self) -> None:
        self._slots: dict[str, _LineSlot] = {}

    def invalidate_all(self) -> None:
        """Сбрасывает ключи всех слотов (VBO переиспользуются при следующей отрисовке)."""
        for slot in self._slots.values():
            slot.key = None
            slot.ranges = []

    def reset_without_gl(self) -> None:
        """Очищает словарь слотов после пересоздания GL-контекста (initializeGL)."""
        self._slots.clear()

    def drain_gl_entries(self) -> list[dict[str, int]]:
        """Извлекает VAO/VBO всех слотов для безопасного удаления в GL-контексте."""
        entries: list[dict[str, int]] = []
        for slot in self._slots.values():
            if slot.vao or slot.vbo:
                entries.append({"vao": int(slot.vao), "vbo": int(slot.vbo), "ebo": 0})
        self._slots.clear()
        return entries

    def has_valid_slot(self, slot_name: str, key: Any) -> bool:
        """True, если слот уже содержит актуальные GPU-данные для данного ключа."""
        slot = self._slots.get(slot_name)
        return slot is not None and slot.key == key

    def update_slot(
        self,
        slot_name: str,
        key: Any,
        batches: dict[tuple[float, ...], list[np.ndarray]],
    ) -> _LineSlot:
        """Переупаковывает батчи и заливает их в статический VBO слота (требуется GL-контекст)."""
        packed, ranges = pack_line_batches(batches)
        slot = self._slots.get(slot_name)
        if slot is None:
            slot = _LineSlot()
            self._slots[slot_name] = slot

        if ranges and len(packed) >= 2:
            if not slot.vao:
                slot.vao = int(glGenVertexArrays(1))
            if not slot.vbo:
                slot.vbo = int(glGenBuffers(1))
            glBindVertexArray(slot.vao)
            glBindBuffer(GL_ARRAY_BUFFER, slot.vbo)
            glBufferData(GL_ARRAY_BUFFER, packed.nbytes, packed, GL_STATIC_DRAW)
            glEnableVertexAttribArray(0)
            glVertexAttribPointer(0, 3, GL_FLOAT, GL_FALSE, 0, ctypes.c_void_p(0))
            glBindBuffer(GL_ARRAY_BUFFER, 0)
            glBindVertexArray(0)

        slot.key = key
        slot.ranges = ranges
        return slot

    def draw_slot(
        self,
        slot_name: str,
        set_color_fn: Callable[..., None],
    ) -> int:
        """Рисует все цветовые диапазоны слота из его VAO. Возвращает число draw-вызовов."""
        slot = self._slots.get(slot_name)
        if slot is None or not slot.ranges or not slot.vao:
            return 0
        glBindVertexArray(slot.vao)
        draws = 0
        for color_key, offset, count in slot.ranges:
            set_color_fn(*color_key)
            glDrawArrays(GL_LINES, offset, count)
            draws += 1
        glBindVertexArray(0)
        return draws
