"""Константы, валидаторы и базовые элементы геометрии помещения (узлы, стены, проёмы, препятствия)."""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from typing import Any

# ── Константы и допуски помещения ─────────────────────────────

DEFAULT_ROOM_WIDTH_MM: float = 3600.0
DEFAULT_ROOM_DEPTH_MM: float = 3000.0
DEFAULT_ROOM_HEIGHT_MM: float = 2700.0
DEFAULT_WALL_THICKNESS_MM: float = 120.0

MIN_WALL_LENGTH_MM: float = 50.0
MAX_WALL_LENGTH_MM: float = 100000.0
MIN_WALL_THICKNESS_MM: float = 10.0
MAX_WALL_THICKNESS_MM: float = 2000.0
MIN_WALL_HEIGHT_MM: float = 300.0
MAX_WALL_HEIGHT_MM: float = 20000.0
MAX_WALL_DEVIATION_MM: float = 500.0
WALL_DEVIATION_TOLERANCE_MM: float = 0.05

DEFAULT_ALLOWED_GAP_MM: float = 10.0
DEFAULT_COLLISION_TOLERANCE_MM: float = 0.5

OPENING_KINDS: tuple[str, ...] = ("door", "window", "passage")
OPENING_KIND_LABELS: dict[str, str] = {
    "door": "Дверь",
    "window": "Окно",
    "passage": "Проход",
}

SWING_DIRECTIONS: tuple[str, ...] = ("in_left", "in_right", "out_left", "out_right")
SWING_DIRECTION_LABELS: dict[str, str] = {
    "in_left": "Внутрь (левая)",
    "in_right": "Внутрь (правая)",
    "out_left": "Наружу (левая)",
    "out_right": "Наружу (правая)",
}

OBSTACLE_KINDS: tuple[str, ...] = (
    "column",
    "duct",
    "radiator",
    "pipe",
    "vent",
    "cabinet_tech",
    "ceiling_drop",
    "other",
)
OBSTACLE_KIND_LABELS: dict[str, str] = {
    "column": "Колонна",
    "duct": "Короб",
    "radiator": "Радиатор",
    "pipe": "Труба",
    "vent": "Вентиляция",
    "cabinet_tech": "Технический шкаф",
    "ceiling_drop": "Понижение потолка",
    "other": "Препятствие",
}


def new_room_uid(prefix: str = "rm") -> str:
    """Генерирует стабильный короткий уникальный идентификатор элемента помещения."""
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def _finite_float(value: Any, label: str) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Поле «{label}» должно быть числом.") from exc
    if not math.isfinite(num):
        raise ValueError(f"Поле «{label}» должно быть конечным числом.")
    return num


def _bounded_float(
    value: Any,
    label: str,
    *,
    min_val: float | None = None,
    max_val: float | None = None,
) -> float:
    num = _finite_float(value, label)
    if min_val is not None and num < min_val:
        raise ValueError(f"Поле «{label}» не может быть меньше {min_val:g}.")
    if max_val is not None and num > max_val:
        raise ValueError(f"Поле «{label}» не может превышать {max_val:g}.")
    return num


# ── Элементы геометрии помещения ──────────────────────────────


@dataclass
class RoomVertex:
    """Узел (вершина) контура помещения в 2D-плане XZ (мм)."""

    x: float
    z: float
    uid: str = field(default_factory=lambda: new_room_uid("vtx"))

    def __post_init__(self) -> None:
        self.x = _finite_float(self.x, "Координата X узла")
        self.z = _finite_float(self.z, "Координата Z узла")
        self.uid = str(self.uid or "").strip() or new_room_uid("vtx")

    def clone(self) -> "RoomVertex":
        return RoomVertex(x=self.x, z=self.z, uid=self.uid)

    def to_dict(self) -> dict[str, Any]:
        return {"uid": self.uid, "x": float(self.x), "z": float(self.z)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RoomVertex":
        return cls(
            x=data.get("x", 0.0),
            z=data.get("z", 0.0),
            uid=str(data.get("uid") or new_room_uid("vtx")),
        )


@dataclass
class WallDeviationStation:
    """Контрольная точка (станция замера) отклонения внутренней поверхности стены.

    - `s_mm` — расстояние от начала стены вдоль её базовой линии (мм);
    - `height_mm` — высота точки замера от уровня пола (мм);
    - `offset_mm` — смещение поверхности вдоль внутренней нормали стены (мм):
      `> 0` — выпуклость / завал внутрь помещения, `< 0` — вогнутость / отклонение наружу.
    """

    s_mm: float
    height_mm: float
    offset_mm: float
    uid: str = field(default_factory=lambda: new_room_uid("dev"))

    def __post_init__(self) -> None:
        self.s_mm = _bounded_float(self.s_mm, "Позиция вдоль стены (s)", min_val=0.0)
        self.height_mm = _bounded_float(self.height_mm, "Высота замера", min_val=0.0)
        self.offset_mm = _bounded_float(
            self.offset_mm,
            "Отклонение поверхности",
            min_val=-MAX_WALL_DEVIATION_MM,
            max_val=MAX_WALL_DEVIATION_MM,
        )
        self.uid = str(self.uid or "").strip() or new_room_uid("dev")

    def clone(self) -> "WallDeviationStation":
        return WallDeviationStation(
            s_mm=self.s_mm,
            height_mm=self.height_mm,
            offset_mm=self.offset_mm,
            uid=self.uid,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "uid": self.uid,
            "s_mm": float(self.s_mm),
            "height_mm": float(self.height_mm),
            "offset_mm": float(self.offset_mm),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "WallDeviationStation":
        return cls(
            s_mm=data.get("s_mm", 0.0),
            height_mm=data.get("height_mm", 0.0),
            offset_mm=data.get("offset_mm", 0.0),
            uid=str(data.get("uid") or new_room_uid("dev")),
        )


@dataclass
class WallOpening:
    """Проём в стене: дверь, окно или проход без двери."""

    kind: str = "door"  # "door" | "window" | "passage"
    offset_s_mm: float = 500.0
    width_mm: float = 900.0
    height_mm: float = 2050.0
    sill_height_mm: float = 0.0
    swing_dir: str = "in_left"
    swing_angle_deg: float = 90.0
    sill_depth_mm: float = 60.0
    name: str = ""
    uid: str = field(default_factory=lambda: new_room_uid("opn"))

    def __post_init__(self) -> None:
        self.kind = str(self.kind or "door").strip().lower()
        if self.kind not in OPENING_KINDS:
            raise ValueError(
                f"Недопустимый тип проёма «{self.kind}». Доступно: {', '.join(OPENING_KINDS)}."
            )
        self.offset_s_mm = _bounded_float(self.offset_s_mm, "Положение проёма вдоль стены", min_val=0.0)
        self.width_mm = _bounded_float(self.width_mm, "Ширина проёма", min_val=50.0, max_val=20000.0)
        self.height_mm = _bounded_float(self.height_mm, "Высота проёма", min_val=50.0, max_val=15000.0)
        self.sill_height_mm = _bounded_float(
            self.sill_height_mm, "Высота от пола / подоконника", min_val=0.0, max_val=15000.0
        )
        self.swing_dir = str(self.swing_dir or "in_left").strip().lower()
        if self.swing_dir not in SWING_DIRECTIONS:
            self.swing_dir = "in_left"
        self.swing_angle_deg = _bounded_float(
            self.swing_angle_deg, "Угол открывания двери", min_val=0.0, max_val=180.0
        )
        self.sill_depth_mm = _bounded_float(
            self.sill_depth_mm, "Выступ подоконника", min_val=0.0, max_val=1000.0
        )
        self.uid = str(self.uid or "").strip() or new_room_uid("opn")
        self.name = str(self.name or "").strip() or OPENING_KIND_LABELS.get(self.kind, "Проём")

    def clone(self) -> "WallOpening":
        return WallOpening(
            kind=self.kind,
            offset_s_mm=self.offset_s_mm,
            width_mm=self.width_mm,
            height_mm=self.height_mm,
            sill_height_mm=self.sill_height_mm,
            swing_dir=self.swing_dir,
            swing_angle_deg=self.swing_angle_deg,
            sill_depth_mm=self.sill_depth_mm,
            name=self.name,
            uid=self.uid,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "uid": self.uid,
            "kind": self.kind,
            "name": self.name,
            "offset_s_mm": float(self.offset_s_mm),
            "width_mm": float(self.width_mm),
            "height_mm": float(self.height_mm),
            "sill_height_mm": float(self.sill_height_mm),
            "swing_dir": self.swing_dir,
            "swing_angle_deg": float(self.swing_angle_deg),
            "sill_depth_mm": float(self.sill_depth_mm),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "WallOpening":
        return cls(
            kind=data.get("kind", "door"),
            offset_s_mm=data.get("offset_s_mm", 500.0),
            width_mm=data.get("width_mm", 900.0),
            height_mm=data.get("height_mm", 2050.0),
            sill_height_mm=data.get("sill_height_mm", 0.0),
            swing_dir=data.get("swing_dir", "in_left"),
            swing_angle_deg=data.get("swing_angle_deg", 90.0),
            sill_depth_mm=data.get("sill_depth_mm", 60.0),
            name=str(data.get("name") or ""),
            uid=str(data.get("uid") or new_room_uid("opn")),
        )


@dataclass
class RoomWall:
    """Стена контура помещения между двумя вершинами `start_vertex_uid → end_vertex_uid`."""

    start_vertex_uid: str
    end_vertex_uid: str
    name: str = "Стена"
    thickness_mm: float = DEFAULT_WALL_THICKNESS_MM
    height_mm: float = DEFAULT_ROOM_HEIGHT_MM
    visible: bool = True
    deviation_stations: list[WallDeviationStation] = field(default_factory=list)
    openings: list[WallOpening] = field(default_factory=list)
    uid: str = field(default_factory=lambda: new_room_uid("wall"))

    def __post_init__(self) -> None:
        self.start_vertex_uid = str(self.start_vertex_uid or "").strip()
        self.end_vertex_uid = str(self.end_vertex_uid or "").strip()
        if not self.start_vertex_uid or not self.end_vertex_uid:
            raise ValueError("Стена должна ссылаться на начальный и конечный узлы.")
        if self.start_vertex_uid == self.end_vertex_uid:
            raise ValueError("Начальный и конечный узлы стены не могут совпадать.")
        self.name = str(self.name or "").strip() or "Стена"
        self.thickness_mm = _bounded_float(
            self.thickness_mm,
            "Толщина стены",
            min_val=MIN_WALL_THICKNESS_MM,
            max_val=MAX_WALL_THICKNESS_MM,
        )
        self.height_mm = _bounded_float(
            self.height_mm,
            "Высота стены",
            min_val=MIN_WALL_HEIGHT_MM,
            max_val=MAX_WALL_HEIGHT_MM,
        )
        self.visible = bool(self.visible)
        self.deviation_stations = [
            st if isinstance(st, WallDeviationStation) else WallDeviationStation.from_dict(st)
            for st in (self.deviation_stations or [])
        ]
        self.openings = [
            op if isinstance(op, WallOpening) else WallOpening.from_dict(op)
            for op in (self.openings or [])
        ]
        self.uid = str(self.uid or "").strip() or new_room_uid("wall")

    def clone(self) -> "RoomWall":
        return RoomWall(
            start_vertex_uid=self.start_vertex_uid,
            end_vertex_uid=self.end_vertex_uid,
            name=self.name,
            thickness_mm=self.thickness_mm,
            height_mm=self.height_mm,
            visible=self.visible,
            deviation_stations=[st.clone() for st in self.deviation_stations],
            openings=[op.clone() for op in self.openings],
            uid=self.uid,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "uid": self.uid,
            "start_vertex_uid": self.start_vertex_uid,
            "end_vertex_uid": self.end_vertex_uid,
            "name": self.name,
            "thickness_mm": float(self.thickness_mm),
            "height_mm": float(self.height_mm),
            "visible": bool(self.visible),
            "deviation_stations": [st.to_dict() for st in self.deviation_stations],
            "openings": [op.to_dict() for op in self.openings],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RoomWall":
        return cls(
            start_vertex_uid=str(data.get("start_vertex_uid") or ""),
            end_vertex_uid=str(data.get("end_vertex_uid") or ""),
            name=str(data.get("name") or "Стена"),
            thickness_mm=data.get("thickness_mm", DEFAULT_WALL_THICKNESS_MM),
            height_mm=data.get("height_mm", DEFAULT_ROOM_HEIGHT_MM),
            visible=bool(data.get("visible", True)),
            deviation_stations=[
                WallDeviationStation.from_dict(st)
                for st in (data.get("deviation_stations") or [])
                if isinstance(st, dict)
            ],
            openings=[
                WallOpening.from_dict(op)
                for op in (data.get("openings") or [])
                if isinstance(op, dict)
            ],
            uid=str(data.get("uid") or new_room_uid("wall")),
        )


@dataclass
class RoomObstacle:
    """Универсальное препятствие / инженерный элемент в помещении."""

    kind: str = "column"
    name: str = ""
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    width: float = 300.0
    height: float = 2700.0
    depth: float = 300.0
    rotation_y_deg: float = 0.0
    clearance_mm: float = 0.0
    visible: bool = True
    uid: str = field(default_factory=lambda: new_room_uid("obs"))

    def __post_init__(self) -> None:
        self.kind = str(self.kind or "other").strip().lower()
        if self.kind not in OBSTACLE_KINDS:
            self.kind = "other"
        self.name = str(self.name or "").strip() or OBSTACLE_KIND_LABELS.get(self.kind, "Препятствие")
        self.x = _finite_float(self.x, "Позиция X препятствия")
        self.y = _finite_float(self.y, "Позиция Y препятствия")
        self.z = _finite_float(self.z, "Позиция Z препятствия")
        self.width = _bounded_float(self.width, "Ширина препятствия", min_val=10.0, max_val=50000.0)
        self.height = _bounded_float(self.height, "Высота препятствия", min_val=10.0, max_val=20000.0)
        self.depth = _bounded_float(self.depth, "Глубина препятствия", min_val=10.0, max_val=50000.0)
        self.rotation_y_deg = _finite_float(self.rotation_y_deg, "Поворот препятствия")
        self.clearance_mm = _bounded_float(self.clearance_mm, "Зона запрета / зазор", min_val=0.0, max_val=5000.0)
        self.visible = bool(self.visible)
        self.uid = str(self.uid or "").strip() or new_room_uid("obs")

    def clone(self) -> "RoomObstacle":
        return RoomObstacle(
            kind=self.kind,
            name=self.name,
            x=self.x,
            y=self.y,
            z=self.z,
            width=self.width,
            height=self.height,
            depth=self.depth,
            rotation_y_deg=self.rotation_y_deg,
            clearance_mm=self.clearance_mm,
            visible=self.visible,
            uid=self.uid,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "uid": self.uid,
            "kind": self.kind,
            "name": self.name,
            "x": float(self.x),
            "y": float(self.y),
            "z": float(self.z),
            "width": float(self.width),
            "height": float(self.height),
            "depth": float(self.depth),
            "rotation_y_deg": float(self.rotation_y_deg),
            "clearance_mm": float(self.clearance_mm),
            "visible": bool(self.visible),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RoomObstacle":
        return cls(
            kind=data.get("kind", "column"),
            name=str(data.get("name") or ""),
            x=data.get("x", 0.0),
            y=data.get("y", 0.0),
            z=data.get("z", 0.0),
            width=data.get("width", 300.0),
            height=data.get("height", DEFAULT_ROOM_HEIGHT_MM),
            depth=data.get("depth", 300.0),
            rotation_y_deg=data.get("rotation_y_deg", 0.0),
            clearance_mm=data.get("clearance_mm", 0.0),
            visible=bool(data.get("visible", True)),
            uid=str(data.get("uid") or new_room_uid("obs")),
        )


@dataclass
class WallGeometryInfo:
    """Вычисленная геометрия отдельной стены в координатах плана XZ."""

    wall_uid: str
    start_xz: tuple[float, float]
    end_xz: tuple[float, float]
    length_mm: float
    tangent_xz: tuple[float, float]
    inward_normal_xz: tuple[float, float]
    outward_normal_xz: tuple[float, float]
    angle_deg: float
    interior_angle_start_deg: float
    interior_angle_end_deg: float
