"""Базовая модель мебельной панели (`Panel`) без прямых зависимостей от сервисов."""

from __future__ import annotations

import logging
import math
from dataclasses import InitVar, dataclass, field
from typing import Any, ClassVar, Optional, Tuple
from uuid import uuid4

from models import hooks as _hooks
from models.panel_modifiers import (
    PanelModifier,
    groove_modifier_local_box,
    normalize_modifiers_list,
)

# Параметры материала по умолчанию (МИСТ VL 16 мм из seed-каталога)
DEFAULT_MATERIAL_ID = "mat_mist_vl_16"
DEFAULT_MATERIAL_NAME = "МИСТ VL 16 мм"
DEFAULT_MATERIAL_COLOR: Tuple[float, float, float] = (0.88, 0.85, 0.80)
TEXTURE_DIRECTION_VALUES: tuple[str, ...] = ("auto", "along", "across")


def normalize_texture_direction(raw: str | None) -> str:
    """Нормализует направление текстуры панели (`auto` | `along` | `across`)."""
    val = str(raw or "auto").strip().lower()
    if val in TEXTURE_DIRECTION_VALUES:
        return val
    return "auto"


def new_uid() -> str:
    """Стабильный идентификатор объекта сцены (Panel / Block)."""
    return str(uuid4())


def parse_hole_axis(axis: object) -> tuple[str, int]:
    """Разбирает ось отверстия в каноническую пару `(ось, направление)`: `('X'|'Y'|'Z', +1|-1)`."""
    raw = str(axis or "Z").strip().upper()
    sign = -1 if raw.startswith("-") else 1
    if raw.startswith(("+", "-")):
        raw = raw[1:].strip()
    if raw in ("X", "Y", "Z"):
        return raw, sign
    return "Z", 1


def panel_length_width_axes(
    width: float,
    height: float,
    depth: float,
    thickness_axis: int | None = None,
) -> tuple[str, str]:
    """Возвращает `(length_axis, width_axis)` детали в плоскости пласти (исключая `thickness_axis`).

    Толщина детали никогда не назначается длиной или шириной, даже на узкой планке
    (например, 16×10×500 с толщиной по X → length='Z', width='Y').
    """
    dims = {"X": float(width), "Y": float(height), "Z": float(depth)}
    if thickness_axis is not None:
        t_axis = ("X", "Y", "Z")[int(thickness_axis) % 3]
        plane_axes = [a for a in ("X", "Y", "Z") if a != t_axis]
        plane_axes.sort(key=lambda a: dims[a], reverse=True)
        return plane_axes[0], plane_axes[1]
    sorted_axes = sorted(dims.keys(), key=lambda a: dims[a], reverse=True)
    return sorted_axes[0], sorted_axes[1]


@dataclass(eq=False)
class Panel:
    """Чистая модель мебельной панели (dataclass без прямых обращений к сервисам, ревизия 2, п. 2.1).

    Материалы, кромки и пересборка геометрии управляются через `SceneController`
    (`app.scene_controller.SceneController`), который связывает `Panel` с
    `CatalogService` и `GeometryService`.
    """

    name: str
    x: float
    y: float
    z: float
    width: float
    height: float
    depth: float
    pos_num: str = ""
    code: str = ""
    material: str = ""
    material_id: Optional[str] = None
    rx: float = 0.0
    ry: float = 0.0
    rz: float = 0.0
    edges: Optional[dict[str, str]] = None
    role: str = ""
    uid: str = ""
    rebuild: InitVar[bool] = True
    thickness_axis: Optional[int] = None
    texture_direction: str = "auto"
    color: Tuple[float, float, float] = DEFAULT_MATERIAL_COLOR
    missing_material_id: str = ""
    missing_edges: dict[str, str] = field(default_factory=dict)
    selected: bool = False
    visible: bool = True
    grooves: list[tuple] = field(default_factory=list)
    holes: list[tuple] = field(default_factory=list)
    modifiers: list[PanelModifier] = field(default_factory=list)
    modifier_brep_errors: list[str] = field(default_factory=list, repr=False)
    fastener_issues: list = field(default_factory=list)
    joint_hole_map: dict[str, list[tuple]] = field(default_factory=dict, repr=False)
    assoc_hole_map: dict[str, list[tuple]] = field(default_factory=dict, repr=False)
    # Персистентные формулы: attr -> expression (например width: "cw - 2*ct")
    drivers: dict[str, str] = field(default_factory=dict)
    _block: Any = field(default=None, repr=False)
    solid: object = field(default=None, repr=False)
    mesh_data: object = field(default=None, repr=False)
    edge_data: object = field(default=None, repr=False)
    _gl_arrays: object = field(default=None, repr=False)
    geometry_generation: int = field(default=0, repr=False)
    geometry_pending: bool = field(default=False, repr=False)
    _gpu_id: Optional[int] = field(default=None, repr=False)
    _mesh_pose_key: Optional[tuple] = field(default=None, repr=False)
    _corners_cache_key: Optional[tuple] = field(default=None, repr=False)
    _corners_cache_data: Optional[list[tuple[float, float, float]]] = field(default=None, repr=False)
    _snap_cache_key: Optional[tuple] = field(default=None, repr=False)
    _snap_cache_data: Optional[list[tuple[float, float, float]]] = field(default=None, repr=False)
    material_thickness: float = field(default=0.0, repr=False)
    edge_thicknesses: dict[str, float] = field(default_factory=dict, repr=False)

    # Опциональная ссылка на активный SceneController (устанавливается контроллером сцены)
    _scene_controller: ClassVar[Any] = None
    _controller_unbound: ClassVar[bool] = False

    @classmethod
    def _get_controller(cls):
        if cls._scene_controller is not None:
            return cls._scene_controller
        if cls._controller_unbound:
            return None
        factory = _hooks.get_controller_factory()
        if factory is None:
            return None
        try:
            return factory()
        except Exception:  # noqa: BLE001 — логируем сбой контроллера/каталога
            # Ошибка инициализации (каталог, БД и т.п.) — не маскируем под «нет контроллера»
            logging.getLogger("nestcraft.panel").exception(
                "SceneController.instance() failed; panel runs without controller"
            )
            return None

    @classmethod
    def ensure_controller_bound(cls):
        """Снимает флаг отвязки и привязывает зарегистрированный контроллер сцены (если есть)."""
        cls._controller_unbound = False
        ctrl = cls._get_controller()
        if ctrl is not None and hasattr(ctrl, "bind_to_panel_class"):
            ctrl.bind_to_panel_class()
        return ctrl

    def __post_init__(self, rebuild: bool) -> None:
        self.uid = str(self.uid).strip() if self.uid else new_uid()
        self.name = str(self.name)
        self.pos_num = str(self.pos_num or "")
        self.code = str(self.code or "")
        self.role = str(self.role or "")
        self.x = float(self.x)
        self.y = float(self.y)
        self.z = float(self.z)
        self.rx = float(self.rx)
        self.ry = float(self.ry)
        self.rz = float(self.rz)
        self.width = float(self.width)
        self.height = float(self.height)
        self.depth = float(self.depth)
        for dim_name, dim_val in (
            ("width", self.width),
            ("height", self.height),
            ("depth", self.depth),
        ):
            if not math.isfinite(dim_val) or dim_val <= 0.0:
                raise ValueError(
                    f"Габарит панели '{self.name}' ({dim_name}={dim_val!r}) "
                    "должен быть конечным положительным числом (> 0 мм)"
                )

        raw_edges = self.edges if isinstance(self.edges, dict) else None
        norm_edges: dict[str, str] = {
            "top": "",
            "bottom": "",
            "left": "",
            "right": "",
        }
        if raw_edges:
            for k in ("top", "bottom", "left", "right"):
                if k in raw_edges:
                    norm_edges[k] = str(raw_edges[k] or "")
        self.edges = norm_edges

        requested_material_id = self.material_id
        legacy_material = self.material
        explicit_tax = self.thickness_axis

        self.material_id = str(requested_material_id or DEFAULT_MATERIAL_ID)
        self.material = str(legacy_material or DEFAULT_MATERIAL_NAME)
        self.texture_direction = normalize_texture_direction(self.texture_direction)
        self.color = (
            (float(self.color[0]), float(self.color[1]), float(self.color[2]))
            if (self.color and len(self.color) == 3)
            else DEFAULT_MATERIAL_COLOR
        )

        dims0 = (self.width, self.height, self.depth)
        if explicit_tax is not None:
            self.thickness_axis = int(explicit_tax) % 3
        else:
            self.thickness_axis = int(min(range(3), key=lambda i: dims0[i]))

        if self.modifiers:
            self.modifiers = normalize_modifiers_list(self.modifiers)

        ctrl = self._get_controller()
        if ctrl is not None:
            ctrl.on_panel_created(
                self,
                requested_material_id=requested_material_id,
                legacy_material=legacy_material or None,
                explicit_thickness_axis=explicit_tax,
                rebuild=bool(rebuild),
            )
        elif rebuild:
            self.rebuild_geometry(sync=False)

    # ── ориентация / world-space ──────────────────────────────

    def has_rotation(self, eps: float = 1e-6) -> bool:
        """True, если задан ненулевой поворот."""
        return (
            abs(float(getattr(self, "rx", 0.0))) > eps
            or abs(float(getattr(self, "ry", 0.0))) > eps
            or abs(float(getattr(self, "rz", 0.0))) > eps
        )

    def rotation_matrix(self):
        """3×3 матрица поворота R = Rz @ Ry @ Rx (градусы).

        Соглашение: Extrinsic.XYZ — то же, что CADKernel.build_panel_solid_data
        (Rotation(..., ordering=Extrinsic.XYZ)). Не путать с build123d.Rot(),
        у которого по умолчанию Intrinsic.XYZ.
        """
        import numpy as np
        rx = math.radians(float(getattr(self, "rx", 0.0)))
        ry = math.radians(float(getattr(self, "ry", 0.0)))
        rz = math.radians(float(getattr(self, "rz", 0.0)))
        cx, sx = math.cos(rx), math.sin(rx)
        cy, sy = math.cos(ry), math.sin(ry)
        cz, sz = math.cos(rz), math.sin(rz)
        Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]], dtype=float)
        Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], dtype=float)
        Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]], dtype=float)
        return Rz @ Ry @ Rx

    def local_center(self) -> tuple[float, float, float]:
        return (float(self.width) * 0.5, float(self.height) * 0.5, float(self.depth) * 0.5)

    def world_center(self) -> tuple[float, float, float]:
        """Центр панели в мировых координатах (инвариантен относительно rx/ry/rz)."""
        cx, cy, cz = self.local_center()
        return (float(self.x) + cx, float(self.y) + cy, float(self.z) + cz)

    def rotate_vector(self, vx: float, vy: float, vz: float) -> tuple[float, float, float]:
        """Поворачивает локальный вектор в мировые координаты (R = Rz @ Ry @ Rx)."""
        x, y, z = float(vx), float(vy), float(vz)
        if not self.has_rotation():
            return (x, y, z)
        a = math.radians(float(getattr(self, "rx", 0.0)))
        b = math.radians(float(getattr(self, "ry", 0.0)))
        c = math.radians(float(getattr(self, "rz", 0.0)))
        ca, sa = math.cos(a), math.sin(a)
        cb, sb = math.cos(b), math.sin(b)
        cc, sc = math.cos(c), math.sin(c)
        # Rx
        y, z = ca * y - sa * z, sa * y + ca * z
        # Ry
        x, z = cb * x + sb * z, -sb * x + cb * z
        # Rz
        x, y = cc * x - sc * y, sc * x + cc * y
        return (x, y, z)

    def unrotate_vector(self, wx: float, wy: float, wz: float) -> tuple[float, float, float]:
        """Поворачивает мировой вектор обратно в локальные координаты (R^T = Rx^T @ Ry^T @ Rz^T)."""
        x, y, z = float(wx), float(wy), float(wz)
        if not self.has_rotation():
            return (x, y, z)
        a = math.radians(float(getattr(self, "rx", 0.0)))
        b = math.radians(float(getattr(self, "ry", 0.0)))
        c = math.radians(float(getattr(self, "rz", 0.0)))
        ca, sa = math.cos(a), math.sin(a)
        cb, sb = math.cos(b), math.sin(b)
        cc, sc = math.cos(c), math.sin(c)
        # Rz^T
        x, y = cc * x + sc * y, -sc * x + cc * y
        # Ry^T
        x, z = cb * x - sb * z, sb * x + cb * z
        # Rx^T
        y, z = ca * y + sa * z, -sa * y + ca * z
        return (x, y, z)

    def local_to_world(self, lx: float, ly: float, lz: float) -> tuple[float, float, float]:
        """Локальная точка панели → мир.

        Поворот вокруг геометрического центра панели (не min-corner),
        затем перенос в (x,y,z). Согласовано с CADKernel.build_panel_solid_data.
        """
        cx, cy, cz = self.local_center()
        vx, vy, vz = self.rotate_vector(float(lx) - cx, float(ly) - cy, float(lz) - cz)
        return (
            float(self.x) + cx + vx,
            float(self.y) + cy + vy,
            float(self.z) + cz + vz,
        )

    def world_to_local(self, wx: float, wy: float, wz: float) -> tuple[float, float, float]:
        """Мировая точка → локальные координаты панели [0..width, 0..height, 0..depth]."""
        cx, cy, cz = self.local_center()
        dx = float(wx) - (float(self.x) + cx)
        dy = float(wy) - (float(self.y) + cy)
        dz = float(wz) - (float(self.z) + cz)
        lx, ly, lz = self.unrotate_vector(dx, dy, dz)
        return (cx + lx, cy + ly, cz + lz)

    def obb(self) -> tuple[
        tuple[float, float, float],
        tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]],
        tuple[float, float, float],
    ]:
        """Ориентированный бокс (OBB) панели в мировых координатах (план §1.5).

        Возвращает (center, (axis_x, axis_y, axis_z), (half_w, half_h, half_d)):
        - center: (cx, cy, cz) в мире;
        - axes: три ортонормированных орта локальных осей X, Y, Z в мире;
        - half_extents: половины размеров (width/2, height/2, depth/2).
        """
        center = self.world_center()
        axes = (
            self.rotate_vector(1.0, 0.0, 0.0),
            self.rotate_vector(0.0, 1.0, 0.0),
            self.rotate_vector(0.0, 0.0, 1.0),
        )
        half_extents = self.local_center()
        return center, axes, half_extents

    def pose_key(self) -> tuple:
        """Ключ положения, габаритов и ориентации детали в мировых координатах."""
        return (
            round(float(self.x), 4),
            round(float(self.y), 4),
            round(float(self.z), 4),
            round(float(self.width), 4),
            round(float(self.height), 4),
            round(float(self.depth), 4),
            round(float(getattr(self, "rx", 0.0)), 4),
            round(float(getattr(self, "ry", 0.0)), 4),
            round(float(getattr(self, "rz", 0.0)), 4),
        )

    def snap_cache_token(self, label_prefix: str = "") -> tuple:
        """Ключ актуальности кэша мировых точек привязки детали (поза + отверстия + префикс)."""
        holes_raw = getattr(self, "holes", None) or ()
        holes_key = tuple(tuple(h[:6]) for h in holes_raw if h and len(h) >= 3)
        return (
            self.pose_key(),
            holes_key,
            str(label_prefix or ""),
        )

    def invalidate_spatial_caches(self) -> None:
        """Сбрасывает кэши мировых углов и точек привязки."""
        self._corners_cache_key = None
        self._corners_cache_data = None
        self._snap_cache_key = None
        self._snap_cache_data = None

    def world_corners(self) -> list[tuple[float, float, float]]:
        """8 углов панели в мире (с учётом поворота и кэшированием по pose_key)."""
        pk = self.pose_key()
        if getattr(self, "_corners_cache_key", None) == pk:
            cached = getattr(self, "_corners_cache_data", None)
            if cached is not None:
                return list(cached)
        w, h, d = float(self.width), float(self.height), float(self.depth)
        locals_ = [
            (0.0, 0.0, 0.0), (w, 0.0, 0.0), (w, h, 0.0), (0.0, h, 0.0),
            (0.0, 0.0, d), (w, 0.0, d), (w, h, d), (0.0, h, d),
        ]
        corners = [self.local_to_world(lx, ly, lz) for lx, ly, lz in locals_]
        self._corners_cache_key = pk
        self._corners_cache_data = corners
        return list(corners)

    def world_aabb(self) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        """Ось-выровненный AABB в мире (оболочка OBB при повороте)."""
        if not self.has_rotation():
            return (
                (float(self.x), float(self.y), float(self.z)),
                (float(self.x) + float(self.width),
                 float(self.y) + float(self.height),
                 float(self.z) + float(self.depth)),
            )
        corners = self.world_corners()
        xs = [c[0] for c in corners]
        ys = [c[1] for c in corners]
        zs = [c[2] for c in corners]
        return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))

    def clone(
        self,
        *,
        name: str | None = None,
        x: float | None = None,
        y: float | None = None,
        z: float | None = None,
        pos_num: str | None = None,
        role: str = "",
        keep_relation_tags: bool = True,
        rebuild: bool = True,
    ) -> "Panel":
        """Полная копия панели: геометрия, поворот, кромка, пазы, присадка, материал.

        role по умолчанию пустой — копия не считается структурной деталью корпуса.
        """
        p = Panel(
            name=name if name is not None else self.name,
            x=self.x if x is None else float(x),
            y=self.y if y is None else float(y),
            z=self.z if z is None else float(z),
            width=self.width,
            height=self.height,
            depth=self.depth,
            pos_num=self.pos_num if pos_num is None else pos_num,
            code=self.code,
            material=self.material,
            material_id=getattr(self, "material_id", None),
            rx=float(getattr(self, "rx", 0.0)),
            ry=float(getattr(self, "ry", 0.0)),
            rz=float(getattr(self, "rz", 0.0)),
            edges=dict(getattr(self, "edges", {}) or {}),
            role=role,
            uid="",  # копия — новый uid
            rebuild=False,
        )
        p.color = (
            (float(self.color[0]), float(self.color[1]), float(self.color[2]))
            if (self.color and len(self.color) == 3)
            else p.color
        )
        src_tax = getattr(self, "thickness_axis", None)
        if src_tax is not None:
            p.thickness_axis = int(src_tax)
        p.texture_direction = normalize_texture_direction(getattr(self, "texture_direction", "auto"))
        p.material_thickness = float(getattr(self, "material_thickness", 0.0) or 0.0)
        p.edge_thicknesses = {
            str(k): float(v)
            for k, v in (getattr(self, "edge_thicknesses", None) or {}).items()
            if v is not None
        }
        p.edge_thicknesses = dict(getattr(self, "edge_thicknesses", {}) or {})
        p.missing_material_id = str(getattr(self, "missing_material_id", "") or "")
        if p.missing_material_id:
            # Не подменяем отсутствующий материал каталога значением по умолчанию (AGENTS.md §4.5)
            p.material_id = getattr(self, "material_id", p.missing_material_id)
            p.material = str(getattr(self, "material", "") or p.material)
        p.missing_edges = dict(getattr(self, "missing_edges", {}) or {})
        p.grooves = [tuple(g) for g in getattr(self, "grooves", [])]
        p.holes = [
            tuple(h) if keep_relation_tags else tuple(h[:6])
            for h in getattr(self, "holes", [])
        ]
        p.drivers = dict(getattr(self, "drivers", {}) or {})
        p.modifiers = [
            m.clone(new_uid=True)
            for m in normalize_modifiers_list(getattr(self, "modifiers", []))
        ]
        if rebuild:
            p.rebuild_geometry()
        return p

    # ── Материалы, кромки и геометрия (делегируются в SceneController при наличии) ──

    def set_edge(self, side: str, edge_band_id: Optional[str], thickness_mm: Optional[float] = None) -> bool:
        """Назначает кромку на торец ('top', 'bottom', 'left', 'right')."""
        ctrl = self._get_controller()
        if ctrl is not None and thickness_mm is None:
            return ctrl.set_edge(self, side, edge_band_id)
        if self.edges is not None and side in self.edges:
            eid = str(edge_band_id or "")
            self.edges[side] = eid
            if not eid:
                self.missing_edges.pop(side, None)
                self.edge_thicknesses.pop(side, None)
            elif thickness_mm is not None:
                self.edge_thicknesses[side] = float(thickness_mm)
                self.missing_edges.pop(side, None)
            return True
        return False

    def get_edge_thickness(self, side: str) -> float:
        """Возвращает толщину кромки в мм на указанном торце."""
        edge_id = self.edges.get(side) if self.edges is not None else None
        if not edge_id:
            return 0.0
        if isinstance(self.edge_thicknesses, dict) and side in self.edge_thicknesses:
            return float(self.edge_thicknesses[side])
        ctrl = self._get_controller()
        if ctrl is not None:
            return ctrl.get_edge_thickness(self, side)
        return 0.0

    def get_saw_dimensions(self) -> tuple[float, float, float]:
        """Возвращает технологические пильные размеры детали (габариты под раскрой).

        По отраслевым стандартам (ГОСТ / Базис-Мебельщик):
        Чистовой размер изделия уменьшается на толщину наклеиваемой кромки:
        L_saw = L - T_edge_left - T_edge_right
        W_saw = W - T_edge_top - T_edge_bottom
        """
        dims = {"X": float(self.width), "Y": float(self.height), "Z": float(self.depth)}
        length_axis, width_axis = panel_length_width_axes(
            self.width,
            self.height,
            self.depth,
            getattr(self, "thickness_axis", None),
        )

        t_left = self.get_edge_thickness("left")
        t_right = self.get_edge_thickness("right")
        t_top = self.get_edge_thickness("top")
        t_bottom = self.get_edge_thickness("bottom")

        saw_dims = dict(dims)
        saw_dims[length_axis] = max(1.0, saw_dims[length_axis] - (t_left + t_right))
        saw_dims[width_axis] = max(1.0, saw_dims[width_axis] - (t_top + t_bottom))

        return (saw_dims["X"], saw_dims["Y"], saw_dims["Z"])

    def get_manual_holes(self) -> list[tuple]:
        """Возвращает только ручные отверстия присадки (поставленные без JointRecord, п. 3.1)."""
        return _hooks.extract_panel_manual_holes(self)

    def check_hole_groove_collision(self, hole: tuple) -> bool:
        """Проверяет пересечение цилиндра отверстия с существующими пазами детали.

        Учитывает как классические ``self.grooves``, так и параметрические пазы ``groove``
        из ``self.modifiers``. Предотвращает пробитие крепежом паза ХДФ и других пазов.
        hole: (lx, ly, lz, radius, depth, axis)
        """
        groove_boxes: list[tuple[float, float, float, float, float, float]] = [
            (float(g[0]), float(g[1]), float(g[2]), float(g[3]), float(g[4]), float(g[5]))
            for g in (self.grooves or ())
            if g and len(g) >= 6
        ]
        tax = int(getattr(self, "thickness_axis", 0)) % 3
        for m in getattr(self, "modifiers", None) or ():
            if getattr(m, "enabled", True) and getattr(m, "kind", "") == "groove":
                box = groove_modifier_local_box(m, self.width, self.height, self.depth, tax)
                if box is not None:
                    groove_boxes.append(box)
        if not groove_boxes or len(hole) < 6:
            return False

        hx, hy, hz, radius, length, raw_axis = hole[:6]
        hx, hy, hz = float(hx), float(hy), float(hz)
        radius, length = float(radius), float(length)
        axis, axis_sign = parse_hole_axis(raw_axis)
        if axis == "X":
            x0, x1 = (hx - length, hx) if axis_sign < 0 else (hx, hx + length)
            h_min = (x0, hy - radius, hz - radius)
            h_max = (x1, hy + radius, hz + radius)
        elif axis == "Y":
            y0, y1 = (hy - length, hy) if axis_sign < 0 else (hy, hy + length)
            h_min = (hx - radius, y0, hz - radius)
            h_max = (hx + radius, y1, hz + radius)
        else:
            z0, z1 = (hz - length, hz) if axis_sign < 0 else (hz, hz + length)
            h_min = (hx - radius, hy - radius, z0)
            h_max = (hx + radius, hy + radius, z1)

        for gx, gy, gz, gw, gh, gd in groove_boxes:
            g_max = (gx + gw, gy + gh, gz + gd)

            if (h_min[0] < g_max[0] and h_max[0] > gx and
                h_min[1] < g_max[1] and h_max[1] > gy and
                h_min[2] < g_max[2] and h_max[2] > gz):
                return True

        return False

    def material_thickness_mm(self) -> float:
        """Толщина материала детали (мм). Fallback — локальный кэш или текущий габарит по оси толщины."""
        ctrl = self._get_controller()
        if ctrl is not None:
            return ctrl.material_thickness_mm(self)
        if float(getattr(self, "material_thickness", 0.0) or 0.0) > 0:
            return float(self.material_thickness)
        return self.get_thickness()

    def get_thickness(self) -> float:
        """Актуальная толщина панели по оси thickness_axis."""
        dims = (float(self.width), float(self.height), float(self.depth))
        ax = int(getattr(self, "thickness_axis", 0)) % 3
        return dims[ax]

    def lock_thickness_to_material(self) -> bool:
        """Принудительно выставляет габарит по оси толщины = thickness материала.
        Возвращает True, если значение изменилось.
        """
        ctrl = self._get_controller()
        if ctrl is not None:
            return ctrl.lock_thickness_to_material(self)
        t = float(self.material_thickness_mm())
        if t <= 0:
            return False
        ax = int(getattr(self, "thickness_axis", 0)) % 3
        cur = (self.width, self.height, self.depth)[ax]
        if abs(cur - t) < 1e-9:
            return False
        if ax == 0:
            self.width = t
        elif ax == 1:
            self.height = t
        else:
            self.depth = t
        return True

    def apply_material(self, material_id: str) -> bool:
        """Назначает материал по id (через SceneController или локально в чистом режиме)."""
        ctrl = self._get_controller()
        if ctrl is not None:
            return ctrl.apply_material(self, material_id)
        if not material_id:
            return False
        self.material_id = str(material_id)
        self.lock_thickness_to_material()
        return True

    def add_back_groove(self, offset_z: float = 16.0, groove_w: float = 4.0, groove_depth: float = 6.0, side: str = "right"):
        """Добавляет паз под ХДФ (заднюю стенку) вдоль заднего торца.

        side: "right" | "left" (для вертикальной боковины) или "top" | "bottom" (для горизонтального дна/крышки).
        Ориентация определяется по оси толщины детали.
        """
        self.grooves.clear()
        thickness = self.get_thickness()
        groove_depth = min(groove_depth, max(1.0, thickness - 1.0))
        ax = int(getattr(self, "thickness_axis", 0)) % 3

        if ax == 0 or abs(self.width - thickness) < 1e-6:
            # Вертикальная боковина: толщина по X, паз вдоль высоты Y
            gx = 0.0 if side == "left" else (self.width - groove_depth)
            self.grooves.append((gx, 0, offset_z, groove_depth, self.height, groove_w))
        elif ax == 1 or abs(self.height - thickness) < 1e-6:
            # Горизонтальное дно/крышка: толщина по Y, паз вдоль ширины X
            gy = 0.0 if side == "bottom" else (self.height - groove_depth)
            self.grooves.append((0, gy, offset_z, self.width, groove_depth, groove_w))
        elif ax == 2 or abs(self.depth - thickness) < 1e-6:
            pass
        self.rebuild_geometry()

    def rebuild_geometry(self, sync: bool = False):
        """Запрашивает пересборку геометрии через SceneController (или помечает поколение в чистом режиме)."""
        self.invalidate_spatial_caches()
        ctrl = self._get_controller()
        if ctrl is not None:
            ctrl.rebuild_geometry(self, sync=sync)
            return
        self.geometry_generation = int(getattr(self, "geometry_generation", 0)) + 1
        self.geometry_pending = False
        self._gl_arrays = None

    @classmethod
    def from_dict(cls, d: dict, *, rebuild: bool = True) -> "Panel":
        """Создаёт панель из словаря сериализованного состояния."""
        material_id = d.get("material_id") or None
        legacy_material = d.get("material") or ""
        p = cls(
            name=d.get("name", "Панель"),
            x=d.get("x", 0),
            y=d.get("y", 0),
            z=d.get("z", 0),
            width=d.get("width", 100),
            height=d.get("height", 100),
            depth=d.get("depth", 16),
            pos_num=d.get("pos_num", ""),
            code=d.get("code", ""),
            material=legacy_material,
            material_id=material_id,
            rx=float(d.get("rx", 0.0)),
            ry=float(d.get("ry", 0.0)),
            rz=float(d.get("rz", 0.0)),
            edges=d.get("edges", None),
            role=d.get("role", "") or "",
            uid=str(d.get("uid") or ""),
            texture_direction=normalize_texture_direction(d.get("texture_direction")),
            rebuild=False,
        )
        raw_missing = str(d.get("missing_material_id") or "").strip()
        raw_me_val = d.get("missing_edges")
        raw_missing_edges: dict[str, str] = (
            {str(k): str(v) for k, v in raw_me_val.items()}
            if isinstance(raw_me_val, dict)
            else {}
        )

        ctrl = cls._get_controller()
        if ctrl is not None:
            ctrl.sync_panel_catalog(
                p,
                requested_material_id=material_id,
                raw_missing_material_id=raw_missing,
                raw_missing_edges=raw_missing_edges,
            )
        else:
            p.missing_material_id = raw_missing
            p.missing_edges = dict(raw_missing_edges)

        if "thickness_axis" in d:
            try:
                p.thickness_axis = int(d.get("thickness_axis", 0)) % 3
            except (TypeError, ValueError):
                dims = (p.width, p.height, p.depth)
                p.thickness_axis = int(min(range(3), key=lambda i: dims[i]))
        else:
            dims = (p.width, p.height, p.depth)
            p.thickness_axis = int(min(range(3), key=lambda i: dims[i]))

        col = d.get("color")
        if col and len(col) == 3:
            p.color = (float(col[0]), float(col[1]), float(col[2]))
        p.grooves = [tuple(g) for g in d.get("grooves", [])]
        p.holes = [tuple(h) for h in d.get("holes", [])]
        p.visible = bool(d.get("visible", True))
        p.modifiers = normalize_modifiers_list(d.get("modifiers"))
        raw_jmap = d.get("joint_hole_map")
        if isinstance(raw_jmap, dict):
            p.joint_hole_map = {
                str(k): [tuple(h) for h in (v or [])]
                for k, v in raw_jmap.items()
                if k
            }
        raw_amap = d.get("assoc_hole_map")
        if isinstance(raw_amap, dict):
            p.assoc_hole_map = {
                str(k): [tuple(h) for h in (v or [])]
                for k, v in raw_amap.items()
                if k
            }
        raw_drivers = d.get("drivers")
        if isinstance(raw_drivers, dict):
            p.drivers = {
                str(k): str(v)
                for k, v in raw_drivers.items()
                if k and v is not None and str(v).strip()
            }
        if rebuild:
            p.rebuild_geometry()
        return p
