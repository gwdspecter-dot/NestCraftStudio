"""Загрузка, кэширование и проекция текстур материалов в OpenGL 3.3 Core."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PyQt6.QtGui import QImage

from infra.logging_setup import get_logger
from infra.workspace import resolve_texture_path
from models.panel_core import normalize_texture_direction

_log = get_logger("viewport.textures")

# Стандартный шаг тайлинга текстуры по длинной стороне картинки (мм), как OffsetX/OffsetY в БАЗИСе
DEFAULT_TEXTURE_TILE_MM = 1000.0

_Vec3 = tuple[float, float, float]


@dataclass(frozen=True)
class GLTextureInfo:
    """Параметры загруженной в OpenGL 2D-текстуры с учётом пропорций картинки."""

    tex_id: int
    tile_x_mm: float
    tile_y_mm: float
    swap_uv: int  # 1 — длинная сторона текстуры по uv.y (вертикаль), 0 — по uv.x


def texture_direction_options_for_panel(panel: Any) -> list[tuple[str, str]]:
    """Возвращает понятные подписи выбора направления текстуры с учётом ориентации панели."""
    tax = int(getattr(panel, "thickness_axis", 0)) % 3
    if tax == 0:
        return [
            ("По умолчанию (вертикально)", "auto"),
            ("Вертикально (вдоль Y)", "along"),
            ("Горизонтально (вдоль Z)", "across"),
        ]
    if tax == 1:
        return [
            ("По умолчанию (вдоль X)", "auto"),
            ("Горизонтально (вдоль X)", "along"),
            ("По глубине (вдоль Z)", "across"),
        ]
    return [
        ("По умолчанию (вертикально)", "auto"),
        ("Вертикально (вдоль Y)", "along"),
        ("Горизонтально (вдоль X)", "across"),
    ]


def is_panel_texture_rotated(panel: Any, grain_direction: str = "none") -> bool:
    """True, если текстура панели фактически повёрнута поперёк базовой оси."""
    p_dir = normalize_texture_direction(getattr(panel, "texture_direction", "auto"))
    if p_dir == "across":
        return True
    if p_dir == "along":
        return False
    return str(grain_direction or "none").strip().lower() == "width"


def next_rotated_texture_direction(panel: Any, grain_direction: str = "none") -> str:
    """Возвращает следующее значение `texture_direction` при повороте текстуры на 90°."""
    return "along" if is_panel_texture_rotated(panel, grain_direction) else "across"


def compute_panel_texture_basis(
    panel: Any,
    grain_direction: str = "none",
) -> tuple[_Vec3, _Vec3, _Vec3, _Vec3]:
    """Возвращает `(center, axis_u, axis_v, axis_n)` в мире с учётом поворота и направления текстуры.

    - `center`: мировой центр панели (`world_center()`), инвариантный относительно `rx/ry/rz`.
    - `axis_u`: основная ось направления текстуры детали (верт./фронт. → Y, гориз. → X).
    - `axis_v`: перпендикулярная ось на пласти детали.
    - `axis_n`: нормаль к пласти детали (ось `thickness_axis`).
    """
    center = panel.world_center()
    _c, (ax_x, ax_y, ax_z), _half = panel.obb()
    tax = int(getattr(panel, "thickness_axis", 0)) % 3

    if tax == 0:
        # Вертикальная панель (толщина X): по умолчанию волокна вертикально (вдоль Y)
        u_axis, v_axis, n_axis = ax_y, ax_z, ax_x
    elif tax == 1:
        # Горизонтальная панель (толщина Y): по умолчанию волокна горизонтально (вдоль X)
        u_axis, v_axis, n_axis = ax_x, ax_z, ax_y
    else:
        # Фронтальная панель (толщина Z): по умолчанию волокна вертикально (вдоль Y)
        u_axis, v_axis, n_axis = ax_y, ax_x, ax_z

    if is_panel_texture_rotated(panel, grain_direction):
        u_axis, v_axis = v_axis, u_axis

    return (
        (float(center[0]), float(center[1]), float(center[2])),
        (float(u_axis[0]), float(u_axis[1]), float(u_axis[2])),
        (float(v_axis[0]), float(v_axis[1]), float(v_axis[2])),
        (float(n_axis[0]), float(n_axis[1]), float(n_axis[2])),
    )


def resolve_panel_material_texture(panel: Any, catalog: Any) -> tuple[str, str]:
    """Возвращает `(texture_path, grain_direction)` для материала панели или `('', 'none')`."""
    if panel is None or catalog is None:
        return "", "none"
    mid = str(getattr(panel, "material_id", "") or "").strip()
    if not mid:
        return "", "none"
    try:
        mat = catalog.get_material(mid)
    except Exception as exc:  # noqa: BLE001 — граница SQLite при отрисовке кадра
        _log.debug("Не удалось получить материал %s для текстуры: %s", mid, exc)
        return "", "none"
    if mat is None:
        return "", "none"
    tex_path = str(getattr(mat, "texture_path", "") or "").strip()
    grain = str(getattr(mat, "grain_direction", "none") or "none").strip()
    return tex_path, grain


def compute_texture_tile_and_swap(img_width: int, img_height: int) -> tuple[float, float, int]:
    """Вычисляет `(tile_x_mm, tile_y_mm, swap_uv)` по размерам изображения текстуры."""
    w = max(1, int(img_width))
    h = max(1, int(img_height))
    if h >= w:
        # Вертикальная текстура (например, 685×1475 в паках EGGER): волокна вдоль uv.y
        return (DEFAULT_TEXTURE_TILE_MM * (w / float(h)), DEFAULT_TEXTURE_TILE_MM, 1)
    # Горизонтальная текстура: волокна вдоль uv.x
    return (DEFAULT_TEXTURE_TILE_MM, DEFAULT_TEXTURE_TILE_MM * (h / float(w)), 0)


class GLTextureCache:
    """Кэш OpenGL-текстур (`GL_TEXTURE_2D`) в рамках одного `QOpenGLWidget`-контекста."""

    def __init__(self) -> None:
        self._textures: dict[str, GLTextureInfo] = {}
        self._missing: set[str] = set()

    def invalidate_missing(self) -> None:
        """Сбрасывает список ненайденных путей (например, после импорта или смены папки)."""
        self._missing.clear()

    def get_or_load_info(self, stored_path: str) -> GLTextureInfo | None:
        """Загружает текстуру (или берёт из кэша) и возвращает `GLTextureInfo` или `None`.

        Должен вызываться только при активном OpenGL-контексте.
        """
        raw = str(stored_path or "").strip()
        if not raw:
            return None
        resolved: Path | None = resolve_texture_path(raw)
        if resolved is None:
            return None
        key = str(resolved)
        if key in self._textures:
            return self._textures[key]
        if key in self._missing:
            return None
        if not resolved.is_file():
            self._missing.add(key)
            return None

        img = QImage(key)
        if img.isNull():
            self._missing.add(key)
            return None

        rgba = img.convertToFormat(QImage.Format.Format_RGBA8888).mirrored(False, True)
        w, h = int(rgba.width()), int(rgba.height())
        if w <= 0 or h <= 0:
            self._missing.add(key)
            return None

        ptr = rgba.constBits()
        if ptr is None:
            self._missing.add(key)
            return None
        ptr.setsize(rgba.sizeInBytes())
        raw_bytes = ptr.asstring(rgba.sizeInBytes())

        from OpenGL.GL import (
            GL_LINEAR,
            GL_LINEAR_MIPMAP_LINEAR,
            GL_REPEAT,
            GL_RGBA,
            GL_RGBA8,
            GL_TEXTURE_2D,
            GL_TEXTURE_MAG_FILTER,
            GL_TEXTURE_MIN_FILTER,
            GL_TEXTURE_WRAP_S,
            GL_TEXTURE_WRAP_T,
            GL_UNPACK_ALIGNMENT,
            GL_UNSIGNED_BYTE,
            glBindTexture,
            glGenTextures,
            glGenerateMipmap,
            glGetIntegerv,
            glPixelStorei,
            glTexImage2D,
            glTexParameteri,
        )

        prev_align = 4
        try:
            prev_align = int(glGetIntegerv(GL_UNPACK_ALIGNMENT))
        except Exception as exc:  # noqa: BLE001 — граница OpenGL-драйвера
            _log.debug("Не удалось прочитать GL_UNPACK_ALIGNMENT: %s", exc)

        tex_id = int(glGenTextures(1))
        glBindTexture(GL_TEXTURE_2D, tex_id)
        try:
            glPixelStorei(GL_UNPACK_ALIGNMENT, 1)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_REPEAT)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_REPEAT)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
            glTexImage2D(
                GL_TEXTURE_2D,
                0,
                GL_RGBA8,
                w,
                h,
                0,
                GL_RGBA,
                GL_UNSIGNED_BYTE,
                raw_bytes,
            )
            glGenerateMipmap(GL_TEXTURE_2D)
        finally:
            glPixelStorei(GL_UNPACK_ALIGNMENT, prev_align)
            glBindTexture(GL_TEXTURE_2D, 0)

        tile_x, tile_y, swap_uv = compute_texture_tile_and_swap(w, h)
        info = GLTextureInfo(tex_id=tex_id, tile_x_mm=tile_x, tile_y_mm=tile_y, swap_uv=swap_uv)
        self._textures[key] = info
        return info

    def get_or_load(self, stored_path: str) -> int:
        """Возвращает `GLuint` текстуры (или 0, если файл отсутствует/не загрузился)."""
        info = self.get_or_load_info(stored_path)
        return info.tex_id if info is not None else 0

    def clear_gl(self) -> None:
        """Удаляет все загруженные GL-текстуры. Вызывать только при текущем GL-контексте."""
        self._missing.clear()
        if not self._textures:
            return
        from OpenGL.GL import glDeleteTextures

        ids = [info.tex_id for info in self._textures.values()]
        self._textures.clear()
        try:
            glDeleteTextures(len(ids), ids)
        except Exception as exc:  # noqa: BLE001 — граница OpenGL-драйвера при очистке текстур
            _log.debug("Не удалось удалить GL-текстуры: %s", exc)
