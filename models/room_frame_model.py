"""Параметрическая модель габаритной рамки помещения (`RoomFrame`)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from models.room_elements import (
    DEFAULT_ROOM_DEPTH_MM,
    DEFAULT_ROOM_HEIGHT_MM,
    DEFAULT_ROOM_WIDTH_MM,
    DEFAULT_WALL_THICKNESS_MM,
    MAX_WALL_HEIGHT_MM,
    MAX_WALL_LENGTH_MM,
    MAX_WALL_THICKNESS_MM,
    MIN_WALL_HEIGHT_MM,
    MIN_WALL_LENGTH_MM,
    MIN_WALL_THICKNESS_MM,
    RoomObstacle,
    RoomVertex,
    RoomWall,
    WallDeviationStation,
    WallGeometryInfo,
    WallOpening,
    _bounded_float,
    _finite_float,
    new_room_uid,
)
from models.room_frame_ops import (
    apply_delete_vertex,
    apply_insert_niche_or_protrusion,
    apply_split_wall,
    apply_vertex_angle,
    build_ordered_vertex_chain,
    compute_interior_angle_at_vertex,
    compute_signed_area_mm2,
    evaluate_wall_deviation_offset,
    is_contour_closed,
)


@dataclass
class RoomFrame:
    """Габаритная рамка помещения: замкнутый контур стен, пол, потолок, проёмы и препятствия."""

    name: str = "Помещение"
    floor_elevation_mm: float = 0.0
    ceiling_height_mm: float = DEFAULT_ROOM_HEIGHT_MM
    default_wall_thickness_mm: float = DEFAULT_WALL_THICKNESS_MM
    vertices: list[RoomVertex] = field(default_factory=list)
    walls: list[RoomWall] = field(default_factory=list)
    obstacles: list[RoomObstacle] = field(default_factory=list)
    show_walls: bool = True
    show_floor: bool = True
    show_ceiling: bool = False
    show_openings: bool = True
    show_obstacles: bool = True
    show_furniture: bool = True
    walls_translucent: bool = False
    walls_alpha: float = 0.38
    auto_hide_front_walls: bool = True
    orientation_sign: int = 1
    uid: str = field(default_factory=lambda: new_room_uid("room"))

    def __post_init__(self) -> None:
        self.name = str(self.name or "").strip() or "Помещение"
        self.floor_elevation_mm = _finite_float(self.floor_elevation_mm, "Отметка пола")
        self.ceiling_height_mm = _bounded_float(
            self.ceiling_height_mm,
            "Высота потолка",
            min_val=MIN_WALL_HEIGHT_MM,
            max_val=MAX_WALL_HEIGHT_MM,
        )
        self.default_wall_thickness_mm = _bounded_float(
            self.default_wall_thickness_mm,
            "Толщина стен по умолчанию",
            min_val=MIN_WALL_THICKNESS_MM,
            max_val=MAX_WALL_THICKNESS_MM,
        )
        self.walls_alpha = _bounded_float(self.walls_alpha, "Прозрачность стен", min_val=0.05, max_val=1.0)
        self.vertices = [
            v if isinstance(v, RoomVertex) else RoomVertex.from_dict(v)
            for v in (self.vertices or [])
        ]
        self.walls = [
            w if isinstance(w, RoomWall) else RoomWall.from_dict(w)
            for w in (self.walls or [])
        ]
        self.obstacles = [
            o if isinstance(o, RoomObstacle) else RoomObstacle.from_dict(o)
            for o in (self.obstacles or [])
        ]
        self.walls_translucent = bool(self.walls_translucent)
        self.auto_hide_front_walls = bool(self.auto_hide_front_walls)
        self.orientation_sign = -1 if int(self.orientation_sign) < 0 else 1
        self.uid = str(self.uid or "").strip() or new_room_uid("room")

    # ── Фабрики ───────────────────────────────────────────────

    @classmethod
    def create_rectangular(
        cls,
        width_mm: float = DEFAULT_ROOM_WIDTH_MM,
        depth_mm: float = DEFAULT_ROOM_DEPTH_MM,
        height_mm: float = DEFAULT_ROOM_HEIGHT_MM,
        wall_thickness_mm: float = DEFAULT_WALL_THICKNESS_MM,
        name: str = "Помещение",
    ) -> "RoomFrame":
        """Создаёт базовое прямоугольное помещение шириной `width_mm` (X) × глубиной `depth_mm` (Z)."""
        w = _bounded_float(width_mm, "Ширина помещения", min_val=MIN_WALL_LENGTH_MM, max_val=MAX_WALL_LENGTH_MM)
        d = _bounded_float(depth_mm, "Глубина помещения", min_val=MIN_WALL_LENGTH_MM, max_val=MAX_WALL_LENGTH_MM)
        h = _bounded_float(height_mm, "Высота помещения", min_val=MIN_WALL_HEIGHT_MM, max_val=MAX_WALL_HEIGHT_MM)
        t = _bounded_float(
            wall_thickness_mm, "Толщина стен", min_val=MIN_WALL_THICKNESS_MM, max_val=MAX_WALL_THICKNESS_MM
        )
        return cls.from_polygon(
            [(0.0, 0.0), (w, 0.0), (w, d), (0.0, d)],
            height_mm=h,
            wall_thickness_mm=t,
            name=name,
        )

    @classmethod
    def from_polygon(
        cls,
        points_xz: list[tuple[float, float]],
        *,
        height_mm: float = DEFAULT_ROOM_HEIGHT_MM,
        wall_thickness_mm: float = DEFAULT_WALL_THICKNESS_MM,
        name: str = "Помещение",
    ) -> "RoomFrame":
        """Создаёт замкнутый контур помещения из произвольного списка вершин `(x, z)` (>= 3)."""
        if len(points_xz) < 3:
            raise ValueError("Контур помещения должен содержать минимум 3 вершины.")
        verts = [RoomVertex(x=float(px), z=float(pz)) for px, pz in points_xz]
        n = len(verts)
        walls: list[RoomWall] = []
        for idx in range(n):
            v0 = verts[idx]
            v1 = verts[(idx + 1) % n]
            seg_len = math.hypot(v1.x - v0.x, v1.z - v0.z)
            if seg_len < MIN_WALL_LENGTH_MM:
                raise ValueError(
                    f"Длина стены {idx + 1} ({seg_len:.1f} мм) меньше минимально допустимой ({MIN_WALL_LENGTH_MM:g} мм)."
                )
            walls.append(
                RoomWall(
                    start_vertex_uid=v0.uid,
                    end_vertex_uid=v1.uid,
                    name=f"Стена {idx + 1}",
                    thickness_mm=wall_thickness_mm,
                    height_mm=height_mm,
                )
            )
        rf = cls(
            name=name,
            ceiling_height_mm=height_mm,
            default_wall_thickness_mm=wall_thickness_mm,
            vertices=verts,
            walls=walls,
        )
        area = rf.signed_area_mm2()
        rf.orientation_sign = -1 if area < 0.0 else 1
        return rf

    # ── Поиск и геометрические запросы ────────────────────────

    def vertex_map(self) -> dict[str, RoomVertex]:
        return {v.uid: v for v in self.vertices}

    def get_vertex(self, uid: str) -> RoomVertex | None:
        for v in self.vertices:
            if v.uid == uid:
                return v
        return None

    def get_wall(self, uid: str) -> RoomWall | None:
        for w in self.walls:
            if w.uid == uid:
                return w
        return None

    def get_opening(self, opening_uid: str) -> tuple[RoomWall, WallOpening] | None:
        for w in self.walls:
            for op in w.openings:
                if op.uid == opening_uid:
                    return w, op
        return None

    def get_obstacle(self, uid: str) -> RoomObstacle | None:
        for o in self.obstacles:
            if o.uid == uid:
                return o
        return None

    def is_closed(self) -> bool:
        """True, если стены образуют один замкнутый контур (минимум 3 стены)."""
        return is_contour_closed(self.vertices, self.walls)

    def has_corner_angle(self, vertex_uid: str) -> bool:
        """True, если в вершине сходятся входящая и исходящая стены (есть внутренний угол)."""
        has_in = any(w.end_vertex_uid == vertex_uid for w in self.walls)
        has_out = any(w.start_vertex_uid == vertex_uid for w in self.walls)
        return has_in and has_out

    def ordered_vertex_chain(self) -> list[RoomVertex]:
        """Упорядоченная цепочка вершин по связям стен (корректно работает и для незамкнутых контуров)."""
        return build_ordered_vertex_chain(self.vertices, self.walls)

    def ordered_polygon_xz(self) -> list[tuple[float, float]]:
        """Упорядоченный контур вершин `(x, z)` по цепочке стен (включая конечную вершину незамкнутого контура)."""
        return [(v.x, v.z) for v in self.ordered_vertex_chain()]

    def signed_area_mm2(self) -> float:
        """Знаковая площадь контура в плоскости XZ (мм²)."""
        return compute_signed_area_mm2(self.ordered_polygon_xz())

    def _effective_orientation_sign(self) -> int:
        area = self.signed_area_mm2()
        if abs(area) > 100.0:
            return 1 if area > 0.0 else -1
        return -1 if self.orientation_sign < 0 else 1

    def floor_area_m2(self) -> float:
        """Площадь помещения по внутреннему контуру, м²."""
        return abs(self.signed_area_mm2()) / 1_000_000.0

    def perimeter_mm(self) -> float:
        """Суммарная длина стен по внутреннему контуру, мм."""
        return sum(self.wall_length(w) for w in self.walls)

    def wall_length(self, wall: RoomWall) -> float:
        vmap = self.vertex_map()
        v0 = vmap.get(wall.start_vertex_uid)
        v1 = vmap.get(wall.end_vertex_uid)
        if v0 is None or v1 is None:
            return 0.0
        return math.hypot(v1.x - v0.x, v1.z - v0.z)

    def _inward_normal_for_tangent(self, tx: float, tz: float) -> tuple[float, float]:
        if self._effective_orientation_sign() >= 0:
            return (-tz, tx)
        return (tz, -tx)

    def interior_angle_at_vertex(self, vertex_uid: str) -> float:
        """Фактический внутренний угол между смежными стенами в вершине (градусы, 0..360)."""
        return compute_interior_angle_at_vertex(
            self.vertices,
            self.walls,
            vertex_uid,
            self._effective_orientation_sign(),
        )

    def wall_geometry(self, wall: RoomWall | str) -> WallGeometryInfo:
        """Возвращает полную геометрию стены (координаты, длина, касательная, нормали, углы)."""
        w = self.get_wall(wall) if isinstance(wall, str) else wall
        if w is None:
            raise ValueError(f"Стена «{wall}» не найдена.")
        vmap = self.vertex_map()
        v0 = vmap.get(w.start_vertex_uid)
        v1 = vmap.get(w.end_vertex_uid)
        if v0 is None or v1 is None:
            raise ValueError(f"У стены «{w.name}» отсутствуют конечные узлы.")
        dx = v1.x - v0.x
        dz = v1.z - v0.z
        length = math.hypot(dx, dz)
        if length < 1e-9:
            tx, tz = 1.0, 0.0
        else:
            tx, tz = dx / length, dz / length
        nx, nz = self._inward_normal_for_tangent(tx, tz)
        return WallGeometryInfo(
            wall_uid=w.uid,
            start_xz=(v0.x, v0.z),
            end_xz=(v1.x, v1.z),
            length_mm=length,
            tangent_xz=(tx, tz),
            inward_normal_xz=(nx, nz),
            outward_normal_xz=(-nx, -nz),
            angle_deg=math.degrees(math.atan2(dz, dx)),
            interior_angle_start_deg=self.interior_angle_at_vertex(w.start_vertex_uid),
            interior_angle_end_deg=self.interior_angle_at_vertex(w.end_vertex_uid),
        )

    def evaluate_wall_offset(self, wall: RoomWall | str, s_mm: float, y_mm: float) -> float:
        """Интерполирует фактическое отклонение поверхности стены (мм) в точке `(s_mm, y_mm)`."""
        w = self.get_wall(wall) if isinstance(wall, str) else wall
        if w is None or not w.deviation_stations:
            return 0.0
        return evaluate_wall_deviation_offset(
            w.deviation_stations,
            self.wall_length(w),
            float(w.height_mm),
            s_mm,
            y_mm,
        )

    def world_aabb(self) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        """Мировой ограничивающий бокс всего помещения `((x0, y0, z0), (x1, y1, z1))`."""
        xs: list[float] = []
        zs: list[float] = []
        max_h = float(self.ceiling_height_mm)
        for v in self.vertices:
            xs.append(v.x)
            zs.append(v.z)
        for w in self.walls:
            max_h = max(max_h, float(w.height_mm))
            try:
                info = self.wall_geometry(w)
                ox, oz = info.outward_normal_xz
                t = float(w.thickness_mm)
                xs.extend([info.start_xz[0] + ox * t, info.end_xz[0] + ox * t])
                zs.extend([info.start_xz[1] + oz * t, info.end_xz[1] + oz * t])
            except ValueError:
                continue
        if not xs or not zs:
            return ((0.0, self.floor_elevation_mm, 0.0), (DEFAULT_ROOM_WIDTH_MM, max_h, DEFAULT_ROOM_DEPTH_MM))
        y0 = float(self.floor_elevation_mm)
        return ((min(xs), y0, min(zs)), (max(xs), y0 + max_h, max(zs)))

    # ── Редактирование геометрии контура ──────────────────────

    def move_vertex(self, vertex_uid: str, x: float, z: float) -> None:
        v = self.get_vertex(vertex_uid)
        if v is None:
            raise ValueError("Указанный узел помещения не найден.")
        nx = _finite_float(x, "Координата X узла")
        nz = _finite_float(z, "Координата Z узла")
        old_x, old_z = v.x, v.z
        v.x, v.z = nx, nz
        for w in self.walls:
            if w.start_vertex_uid == vertex_uid or w.end_vertex_uid == vertex_uid:
                if self.wall_length(w) < MIN_WALL_LENGTH_MM:
                    v.x, v.z = old_x, old_z
                    raise ValueError(
                        f"Длина смежной стены «{w.name}» не может быть меньше {MIN_WALL_LENGTH_MM:g} мм."
                    )

    def set_wall_length(self, wall_uid: str, new_length_mm: float) -> None:
        """Изменяет длину стены, перемещая её конечный узел вдоль текущего направления стены."""
        w = self.get_wall(wall_uid)
        if w is None:
            raise ValueError("Стена не найдена.")
        target = _bounded_float(
            new_length_mm, "Длина стены", min_val=MIN_WALL_LENGTH_MM, max_val=MAX_WALL_LENGTH_MM
        )
        info = self.wall_geometry(w)
        tx, tz = info.tangent_xz
        nx = info.start_xz[0] + tx * target
        nz = info.start_xz[1] + tz * target
        self.move_vertex(w.end_vertex_uid, nx, nz)

    def set_vertex_angle(self, vertex_uid: str, target_interior_angle_deg: float) -> None:
        """Задаёт внутренний угол в вершине `vertex_uid`, подстраивая исходящую стену без искажения остальных углов."""
        apply_vertex_angle(self, vertex_uid, target_interior_angle_deg)

    def set_wall_angle_at_start(self, wall_uid: str, target_interior_angle_deg: float) -> None:
        """Поворачивает стену вокруг начального узла для получения заданного внутреннего угла."""
        w = self.get_wall(wall_uid)
        if w is None:
            raise ValueError("Стена не найдена.")
        self.set_vertex_angle(w.start_vertex_uid, target_interior_angle_deg)

    def split_wall(self, wall_uid: str, ratio: float = 0.5) -> tuple[RoomVertex, RoomWall, RoomWall]:
        """Разбивает стену на два последовательных сегмента, добавляя новый узел."""
        return apply_split_wall(self, wall_uid, ratio=ratio)

    def insert_niche_or_protrusion(
        self,
        wall_uid: str,
        start_s_mm: float,
        width_mm: float,
        depth_mm: float,
    ) -> list[RoomWall]:
        """Врезает нишу (`depth_mm < 0`, наружу) или выступ (`depth_mm > 0`, внутрь комнаты) в стену."""
        return apply_insert_niche_or_protrusion(self, wall_uid, start_s_mm, width_mm, depth_mm)

    def delete_wall(self, wall_uid: str) -> None:
        """Удаляет одну стену и оставляет контур помещения незамкнутым (минимум 1 стена сохраняется)."""
        if len(self.walls) <= 1:
            raise ValueError("Нельзя удалить последнюю стену помещения.")
        idx = next((i for i, w in enumerate(self.walls) if w.uid == wall_uid), -1)
        if idx < 0:
            raise ValueError("Стена для удаления не найдена.")
        self.orientation_sign = self._effective_orientation_sign()
        self.walls.pop(idx)
        referenced = {w.start_vertex_uid for w in self.walls} | {w.end_vertex_uid for w in self.walls}
        self.vertices = [v for v in self.vertices if v.uid in referenced]

    def delete_vertex(self, vertex_uid: str) -> RoomWall:
        """Удаляет узел контура: для внутреннего угла объединяет смежные стены, для свободного края удаляет стену."""
        return apply_delete_vertex(self, vertex_uid)

    def add_opening(self, wall_uid: str, opening: WallOpening) -> WallOpening:
        """Добавляет и валидирует проём (дверь / окно / проход) на указанной стене."""
        w = self.get_wall(wall_uid)
        if w is None:
            raise ValueError("Стена для проёма не найдена.")
        length = self.wall_length(w)
        if opening.offset_s_mm + opening.width_mm > length + 1e-6:
            raise ValueError(
                f"Проём ({opening.offset_s_mm:g} + {opening.width_mm:g} мм) выходит за длину стены ({length:.0f} мм)."
            )
        if opening.sill_height_mm + opening.height_mm > w.height_mm + 1e-6:
            raise ValueError(
                f"Проём ({opening.sill_height_mm:g} + {opening.height_mm:g} мм) превышает высоту стены ({w.height_mm:.0f} мм)."
            )
        for other in w.openings:
            if other.uid == opening.uid:
                continue
            ov_s = opening.offset_s_mm < other.offset_s_mm + other.width_mm - 1.0 and (
                opening.offset_s_mm + opening.width_mm > other.offset_s_mm + 1.0
            )
            ov_y = opening.sill_height_mm < other.sill_height_mm + other.height_mm - 1.0 and (
                opening.sill_height_mm + opening.height_mm > other.sill_height_mm + 1.0
            )
            if ov_s and ov_y:
                raise ValueError(f"Проём пересекается с существующим проёмом «{other.name}».")
        w.openings.append(opening)
        return opening

    def remove_opening(self, opening_uid: str) -> bool:
        for w in self.walls:
            before = len(w.openings)
            w.openings = [op for op in w.openings if op.uid != opening_uid]
            if len(w.openings) != before:
                return True
        return False

    def add_deviation_station(self, wall_uid: str, station: WallDeviationStation) -> WallDeviationStation:
        """Добавляет контрольную точку отклонения поверхности на указанную стену."""
        w = self.get_wall(wall_uid)
        if w is None:
            raise ValueError("Стена для замера отклонения не найдена.")
        length = self.wall_length(w)
        if station.s_mm > length + 1e-6:
            raise ValueError(
                f"Позиция замера ({station.s_mm:g} мм) превышает длину стены ({length:.0f} мм)."
            )
        if station.height_mm > w.height_mm + 1e-6:
            raise ValueError(
                f"Высота замера ({station.height_mm:g} мм) превышает высоту стены ({w.height_mm:.0f} мм)."
            )
        w.deviation_stations.append(station)
        return station

    def remove_deviation_station(self, wall_uid: str, station_uid: str) -> bool:
        w = self.get_wall(wall_uid)
        if w is None:
            return False
        before = len(w.deviation_stations)
        w.deviation_stations = [st for st in w.deviation_stations if st.uid != station_uid]
        return len(w.deviation_stations) != before

    def add_obstacle(self, obstacle: RoomObstacle) -> RoomObstacle:
        self.obstacles.append(obstacle)
        return obstacle

    def remove_obstacle(self, obstacle_uid: str) -> bool:
        before = len(self.obstacles)
        self.obstacles = [o for o in self.obstacles if o.uid != obstacle_uid]
        return len(self.obstacles) != before

    def validate(self) -> None:
        """Проверяет целостность контура помещения (допускаются как замкнутые, так и незамкнутые контуры)."""
        if len(self.vertices) < 2 or len(self.walls) < 1:
            raise ValueError("Помещение должно содержать минимум 1 стену и 2 узла.")
        vmap = self.vertex_map()
        for w in self.walls:
            if w.start_vertex_uid not in vmap or w.end_vertex_uid not in vmap:
                raise ValueError(f"Стена «{w.name}» ссылается на несуществующий узел.")
            if self.wall_length(w) < MIN_WALL_LENGTH_MM:
                raise ValueError(f"Длина стены «{w.name}» меньше {MIN_WALL_LENGTH_MM:g} мм.")
        if self.is_closed() and abs(self.signed_area_mm2()) < 1000.0:
            raise ValueError("Площадь помещения слишком мала или контур вырожден.")

    def clone(self) -> "RoomFrame":
        return RoomFrame(
            name=self.name,
            floor_elevation_mm=self.floor_elevation_mm,
            ceiling_height_mm=self.ceiling_height_mm,
            default_wall_thickness_mm=self.default_wall_thickness_mm,
            vertices=[v.clone() for v in self.vertices],
            walls=[w.clone() for w in self.walls],
            obstacles=[o.clone() for o in self.obstacles],
            show_walls=self.show_walls,
            show_floor=self.show_floor,
            show_ceiling=self.show_ceiling,
            show_openings=self.show_openings,
            show_obstacles=self.show_obstacles,
            show_furniture=self.show_furniture,
            walls_translucent=self.walls_translucent,
            walls_alpha=self.walls_alpha,
            auto_hide_front_walls=self.auto_hide_front_walls,
            orientation_sign=self.orientation_sign,
            uid=self.uid,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "uid": self.uid,
            "name": self.name,
            "floor_elevation_mm": float(self.floor_elevation_mm),
            "ceiling_height_mm": float(self.ceiling_height_mm),
            "default_wall_thickness_mm": float(self.default_wall_thickness_mm),
            "vertices": [v.to_dict() for v in self.vertices],
            "walls": [w.to_dict() for w in self.walls],
            "obstacles": [o.to_dict() for o in self.obstacles],
            "show_walls": bool(self.show_walls),
            "show_floor": bool(self.show_floor),
            "show_ceiling": bool(self.show_ceiling),
            "show_openings": bool(self.show_openings),
            "show_obstacles": bool(self.show_obstacles),
            "show_furniture": bool(self.show_furniture),
            "walls_translucent": bool(self.walls_translucent),
            "walls_alpha": float(self.walls_alpha),
            "auto_hide_front_walls": bool(self.auto_hide_front_walls),
            "orientation_sign": int(self.orientation_sign),
        }

    @classmethod
    def from_dict(cls, data: Any) -> "RoomFrame | None":
        if data is None:
            return None
        if isinstance(data, cls):
            return data.clone()
        if not isinstance(data, dict):
            return None
        return cls(
            name=str(data.get("name") or "Помещение"),
            floor_elevation_mm=data.get("floor_elevation_mm", 0.0),
            ceiling_height_mm=data.get("ceiling_height_mm", DEFAULT_ROOM_HEIGHT_MM),
            default_wall_thickness_mm=data.get("default_wall_thickness_mm", DEFAULT_WALL_THICKNESS_MM),
            vertices=[RoomVertex.from_dict(v) for v in (data.get("vertices") or []) if isinstance(v, dict)],
            walls=[RoomWall.from_dict(w) for w in (data.get("walls") or []) if isinstance(w, dict)],
            obstacles=[RoomObstacle.from_dict(o) for o in (data.get("obstacles") or []) if isinstance(o, dict)],
            show_walls=bool(data.get("show_walls", True)),
            show_floor=bool(data.get("show_floor", True)),
            show_ceiling=bool(data.get("show_ceiling", False)),
            show_openings=bool(data.get("show_openings", True)),
            show_obstacles=bool(data.get("show_obstacles", True)),
            show_furniture=bool(data.get("show_furniture", True)),
            walls_translucent=bool(data.get("walls_translucent", False)),
            walls_alpha=data.get("walls_alpha", 0.38),
            auto_hide_front_walls=bool(data.get("auto_hide_front_walls", True)),
            orientation_sign=int(data.get("orientation_sign", 1)),
            uid=str(data.get("uid") or new_room_uid("room")),
        )
