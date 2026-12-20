"""Модели данных вспомогательных направляющих (Guide Lines) и рабочих плоскостей (WorkPlane).

Чистый слой ``models/``: только стандартная библиотека, без I/O, Qt, OpenGL и сервисов.
Направляющие не являются B-Rep телами и не участвуют в спецификации, раскрое и коллизиях.

Система координат NestCraft Studio (мм):
- X (ось 0) — ширина слева направо;
- Y (ось 1) — высота снизу вверх;
- Z (ось 2) — глубина сзади вперёд.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Literal
from uuid import uuid4

GuideKind = Literal["infinite", "segment", "angle"]

PLANE_XY_FRONT: str = "XY_front"
PLANE_XZ_TOP: str = "XZ_top"
PLANE_ZY_RIGHT: str = "ZY_right"
STANDARD_PLANE_IDS: tuple[str, ...] = (PLANE_XY_FRONT, PLANE_XZ_TOP, PLANE_ZY_RIGHT)

_DIR_EPS: float = 1e-12


def _clean_float(val: Any, default: float = 0.0) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return float(default)
    if not math.isfinite(num):
        return float(default)
    return 0.0 if abs(num) < 1e-12 else num


def _norm_vec2(du: float, dv: float) -> tuple[float, float]:
    x = float(du)
    y = float(dv)
    ln = math.hypot(x, y)
    if ln < _DIR_EPS:
        return (1.0, 0.0)
    nx = x / ln
    ny = y / ln
    if abs(nx) < 1e-12:
        nx = 0.0
    if abs(ny) < 1e-12:
        ny = 0.0
    return (nx, ny)


def _norm_vec3(v: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = float(v[0]), float(v[1]), float(v[2])
    ln = math.sqrt(x * x + y * y + z * z)
    if ln < _DIR_EPS:
        return (0.0, 0.0, 1.0)
    return (x / ln, y / ln, z / ln)


@dataclass(slots=True)
class GuideLine:
    """Вспомогательная линия разметки на 2D-плоскости ``WorkPlane`` (координаты в мм)."""

    id: str
    plane_id: str
    origin: tuple[float, float]
    direction: tuple[float, float]
    kind: GuideKind = "infinite"
    source_id: str | None = None
    offset_mm: float = 0.0
    locked: bool = False
    visible: bool = True
    end_point: tuple[float, float] | None = None

    def __post_init__(self) -> None:
        self.id = str(self.id or "").strip() or uuid4().hex[:12]
        self.plane_id = str(self.plane_id or PLANE_XY_FRONT).strip() or PLANE_XY_FRONT
        self.origin = (_clean_float(self.origin[0]), _clean_float(self.origin[1]))
        self.direction = _norm_vec2(
            _clean_float(self.direction[0], 1.0),
            _clean_float(self.direction[1], 0.0),
        )
        raw_kind = str(self.kind or "infinite").strip().lower()
        if raw_kind not in ("infinite", "segment", "angle"):
            raw_kind = "infinite"
        self.kind = raw_kind  # type: ignore[assignment]
        self.source_id = str(self.source_id).strip() if self.source_id else None
        self.offset_mm = _clean_float(self.offset_mm, 0.0)
        self.locked = bool(self.locked)
        self.visible = bool(self.visible)
        if self.end_point is not None:
            self.end_point = (_clean_float(self.end_point[0]), _clean_float(self.end_point[1]))

    def clone(self) -> GuideLine:
        """Возвращает независимую копию направляющей."""
        return GuideLine(
            id=self.id,
            plane_id=self.plane_id,
            origin=(self.origin[0], self.origin[1]),
            direction=(self.direction[0], self.direction[1]),
            kind=self.kind,
            source_id=self.source_id,
            offset_mm=self.offset_mm,
            locked=self.locked,
            visible=self.visible,
            end_point=(self.end_point[0], self.end_point[1]) if self.end_point is not None else None,
        )

    def to_dict(self) -> dict[str, Any]:
        """Сериализует направляющую в JSON-совместимый словарь."""
        out: dict[str, Any] = {
            "id": self.id,
            "plane_id": self.plane_id,
            "origin": [self.origin[0], self.origin[1]],
            "direction": [self.direction[0], self.direction[1]],
            "kind": self.kind,
            "source_id": self.source_id,
            "offset_mm": self.offset_mm,
            "locked": self.locked,
            "visible": self.visible,
        }
        if self.end_point is not None:
            out["end_point"] = [self.end_point[0], self.end_point[1]]
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GuideLine:
        """Восстанавливает направляющую из словаря проекта."""
        if not isinstance(data, dict):
            raise ValueError("Некорректная запись направляющей")
        raw_orig = data.get("origin") or (0.0, 0.0)
        raw_dir = data.get("direction") or (1.0, 0.0)
        if not isinstance(raw_orig, (list, tuple)) or len(raw_orig) < 2:
            raw_orig = (0.0, 0.0)
        if not isinstance(raw_dir, (list, tuple)) or len(raw_dir) < 2:
            raw_dir = (1.0, 0.0)
        raw_end = data.get("end_point")
        end_pt: tuple[float, float] | None = None
        if isinstance(raw_end, (list, tuple)) and len(raw_end) >= 2:
            end_pt = (_clean_float(raw_end[0]), _clean_float(raw_end[1]))
        return cls(
            id=str(data.get("id") or "").strip() or uuid4().hex[:12],
            plane_id=str(data.get("plane_id") or PLANE_XY_FRONT),
            origin=(_clean_float(raw_orig[0]), _clean_float(raw_orig[1])),
            direction=(_clean_float(raw_dir[0], 1.0), _clean_float(raw_dir[1], 0.0)),
            kind=data.get("kind", "infinite"),
            source_id=data.get("source_id"),
            offset_mm=_clean_float(data.get("offset_mm", 0.0)),
            locked=bool(data.get("locked", False)),
            visible=bool(data.get("visible", True)),
            end_point=end_pt,
        )


@dataclass(frozen=True, slots=True)
class WorkPlane:
    """Локальная рабочая плоскость для разметки направляющими (мм)."""

    plane_id: str
    origin: tuple[float, float, float]
    u_axis: tuple[float, float, float]
    v_axis: tuple[float, float, float]
    normal: tuple[float, float, float]
    label: str = ""

    def local_to_world(self, u: float, v: float) -> tuple[float, float, float]:
        """Преобразует локальные координаты ``(u, v)`` плоскости в мировые ``(x, y, z)``."""
        ox, oy, oz = self.origin
        ux, uy, uz = self.u_axis
        vx, vy, vz = self.v_axis
        fu, fv = float(u), float(v)
        return (
            ox + fu * ux + fv * vx,
            oy + fu * uy + fv * vy,
            oz + fu * uz + fv * vz,
        )

    def world_to_local(self, x: float, y: float, z: float) -> tuple[float, float]:
        """Проецирует мировую точку ``(x, y, z)`` на локальные оси ``(u, v)`` плоскости."""
        dx = float(x) - self.origin[0]
        dy = float(y) - self.origin[1]
        dz = float(z) - self.origin[2]
        u = dx * self.u_axis[0] + dy * self.u_axis[1] + dz * self.u_axis[2]
        v = dx * self.v_axis[0] + dy * self.v_axis[1] + dz * self.v_axis[2]
        return (u, v)

    def signed_distance(self, x: float, y: float, z: float) -> float:
        """Расстояние со знаком от мировой точки до плоскости вдоль нормали (мм)."""
        dx = float(x) - self.origin[0]
        dy = float(y) - self.origin[1]
        dz = float(z) - self.origin[2]
        return dx * self.normal[0] + dy * self.normal[1] + dz * self.normal[2]

    def project_world_point(self, x: float, y: float, z: float) -> tuple[float, float, float]:
        """Ортогонально проецирует мировую точку на плоскость."""
        u, v = self.world_to_local(x, y, z)
        return self.local_to_world(u, v)


def make_standard_workplane(plane_id: str, bounding_frame: Any = None) -> WorkPlane:
    """Создаёт стандартную рабочую плоскость сцены (XY_front / XZ_top / ZY_right).

    Начало координат ``origin`` выбирается по плоскости ``(0, 0, bf.z)`` / ``(0, bf.y, 0)`` /
    ``(bf.x, 0, 0)``, чтобы локальные ``(u, v)`` совпадали с мировыми координатами осей.
    """
    pid = str(plane_id or PLANE_XY_FRONT).strip()
    bf_x = float(getattr(bounding_frame, "x", 0.0) or 0.0) if bounding_frame is not None else 0.0
    bf_y = float(getattr(bounding_frame, "y", 0.0) or 0.0) if bounding_frame is not None else 0.0
    bf_z = float(getattr(bounding_frame, "z", 0.0) or 0.0) if bounding_frame is not None else 0.0

    if pid == PLANE_XZ_TOP:
        return WorkPlane(
            plane_id=PLANE_XZ_TOP,
            origin=(0.0, bf_y, 0.0),
            u_axis=(1.0, 0.0, 0.0),
            v_axis=(0.0, 0.0, 1.0),
            normal=_norm_vec3((0.0, 1.0, 0.0)),
            label="План (XZ)",
        )
    if pid == PLANE_ZY_RIGHT:
        return WorkPlane(
            plane_id=PLANE_ZY_RIGHT,
            origin=(bf_x, 0.0, 0.0),
            u_axis=(0.0, 0.0, 1.0),
            v_axis=(0.0, 1.0, 0.0),
            normal=_norm_vec3((1.0, 0.0, 0.0)),
            label="Бок (ZY)",
        )
    return WorkPlane(
        plane_id=PLANE_XY_FRONT,
        origin=(0.0, 0.0, bf_z),
        u_axis=(1.0, 0.0, 0.0),
        v_axis=(0.0, 1.0, 0.0),
        normal=_norm_vec3((0.0, 0.0, 1.0)),
        label="Фронт (XY)",
    )


def plane_id_for_view(view_name: str, fallback: str = PLANE_XY_FRONT) -> str:
    """Возвращает стандартный ``plane_id`` для ортогонального вида или ``fallback``."""
    v = str(view_name or "").strip().lower()
    if v in ("front", "back"):
        return PLANE_XY_FRONT
    if v in ("top", "bottom"):
        return PLANE_XZ_TOP
    if v in ("left", "right"):
        return PLANE_ZY_RIGHT
    return fallback if fallback in STANDARD_PLANE_IDS else PLANE_XY_FRONT
