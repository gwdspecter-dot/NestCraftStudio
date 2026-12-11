"""Чистая геометрия и параметры интерактивной постановки панелей во вьюпорте.

Слой ``domain/``: только стандартная библиотека, без Qt, OpenGL и I/O.
Координатная система NestCraft Studio (единицы — мм):
- X (ось 0) — ширина слева направо;
- Y (ось 1) — высота снизу вверх;
- Z (ось 2) — глубина сзади вперёд.

Типы панелей и их оси:
- ``vertical``   — толщина по X (0), габариты по Y (высота, dim1) и Z (глубина, dim2);
- ``horizontal`` — толщина по Y (1), габариты по X (ширина, dim1) и Z (глубина, dim2);
- ``frontal``    — толщина по Z (2), габариты по X (ширина, dim1) и Y (высота, dim2).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

PANEL_TYPES: tuple[str, ...] = ("vertical", "horizontal", "frontal")
PLACEMENT_MODES: tuple[str, ...] = ("two_point", "niche", "stamp")
THICKNESS_SIDES: tuple[str, ...] = ("positive", "center", "negative")
# 4 угла плоскости по часовой стрелке + центр (комбинируются с 3 положениями толщины = все 8 вершин + центр)
STAMP_ANCHORS: tuple[str, ...] = ("min", "max_min", "max", "min_max", "center")
NICHE_Z_ALIGNS: tuple[str, ...] = ("front", "overlay", "back", "center")

# Минимально допустимый габарит по рабочим осям при двухточечной постановке (мм)
MIN_PANEL_SPAN_MM: float = 10.0
MIN_PANEL_THICKNESS_MM: float = 1.0
MAX_PANEL_DIM_MM: float = 50000.0
MAX_NICHE_COUNT: int = 20
# Порог косинуса угла между лучом камеры и нормалью плоскости построения
PLANE_RAY_PARALLEL_EPS: float = 0.08
# Порог совпадения координат (мм) при определении вырожденного габарита в 2D-виде
ZERO_SPAN_EPS_MM: float = 1e-3

THICKNESS_AXIS_BY_TYPE: dict[str, int] = {
    "vertical": 0,
    "horizontal": 1,
    "frontal": 2,
}

# Рабочие оси (dim1_axis, dim2_axis) в плоскости панели
SPAN_AXES_BY_TYPE: dict[str, tuple[int, int]] = {
    "vertical": (1, 2),    # Высота (Y), Глубина (Z)
    "horizontal": (0, 2),  # Ширина (X), Глубина (Z)
    "frontal": (0, 1),     # Ширина (X), Высота (Y)
}

DEFAULT_PANEL_NAMES: dict[str, str] = {
    "vertical": "Боковина",
    "horizontal": "Полка",
    "frontal": "Фасад",
}

PANEL_TYPE_TITLES: dict[str, str] = {
    "vertical": "Вертикальная (X)",
    "horizontal": "Горизонтальная (Y)",
    "frontal": "Фронтальная (Z)",
}

SPAN_DIM_LABELS: dict[str, tuple[str, str]] = {
    "vertical": ("Высота (Y), мм", "Глубина (Z), мм"),
    "horizontal": ("Ширина (X), мм", "Глубина (Z), мм"),
    "frontal": ("Ширина (X), мм", "Высота (Y), мм"),
}

_THICKNESS_SIDE_LABELS: dict[str, dict[str, str]] = {
    "vertical": {
        "positive": "Вправо (+X)",
        "center": "По центру (X)",
        "negative": "Влево (−X)",
    },
    "horizontal": {
        "positive": "Вверх (+Y)",
        "center": "По центру (Y)",
        "negative": "Вниз (−Y)",
    },
    "frontal": {
        "positive": "Вперёд (+Z)",
        "center": "По центру (Z)",
        "negative": "Назад (−Z)",
    },
}

_STAMP_ANCHOR_ALIASES: dict[str, str] = {
    "min_min": "min",
    "max_max": "max",
}

# Режим привязки (axis1_mode, axis2_mode) для каждой точки штампа
_STAMP_ANCHOR_AXES: dict[str, tuple[str, str]] = {
    "min": ("min", "min"),
    "max_min": ("max", "min"),
    "max": ("max", "max"),
    "min_max": ("min", "max"),
    "center": ("center", "center"),
}

_STAMP_ANCHOR_LABELS: dict[str, str] = {
    "min": "Угол 1 (min, min)",
    "max_min": "Угол 2 (max, min)",
    "max": "Угол 3 (max, max)",
    "min_max": "Угол 4 (min, max)",
    "center": "Центр плоскости",
}

_STAMP_ANCHOR_LABELS_BY_TYPE: dict[str, dict[str, str]] = {
    "vertical": {
        "min": "Угол: Низ-Зад",
        "max_min": "Угол: Верх-Зад",
        "max": "Угол: Верх-Перед",
        "min_max": "Угол: Низ-Перед",
        "center": "Центр плоскости",
    },
    "horizontal": {
        "min": "Угол: Лево-Зад",
        "max_min": "Угол: Право-Зад",
        "max": "Угол: Право-Перед",
        "min_max": "Угол: Лево-Перед",
        "center": "Центр плоскости",
    },
    "frontal": {
        "min": "Угол: Лево-Низ",
        "max_min": "Угол: Право-Низ",
        "max": "Угол: Право-Верх",
        "min_max": "Угол: Лево-Верх",
        "center": "Центр плоскости",
    },
}

_NICHE_Z_ALIGN_LABELS: dict[str, str] = {
    "front": "Внутри спереди (вкладной)",
    "overlay": "Спереди внакладку",
    "back": "Внутри сзади",
    "center": "По центру глубины",
}


def normalize_panel_type(panel_type: str) -> str:
    """Возвращает корректный идентификатор типа панели (по умолчанию ``vertical``)."""
    val = str(panel_type or "").strip().lower()
    return val if val in PANEL_TYPES else "vertical"


def normalize_placement_mode(mode: str) -> str:
    """Возвращает корректный режим постановки (``two_point``, ``niche`` или ``stamp``)."""
    val = str(mode or "").strip().lower()
    return val if val in PLACEMENT_MODES else "two_point"


def normalize_thickness_side(side: str) -> str:
    """Возвращает корректное направление толщины (``positive`` | ``center`` | ``negative``)."""
    val = str(side or "").strip().lower()
    return val if val in THICKNESS_SIDES else "positive"


def normalize_stamp_anchor(anchor: str) -> str:
    """Возвращает корректную точку привязки штампа (4 угла или центр плоскости)."""
    val = str(anchor or "").strip().lower()
    val = _STAMP_ANCHOR_ALIASES.get(val, val)
    return val if val in STAMP_ANCHORS else "min"


def normalize_niche_z_align(align: str) -> str:
    """Возвращает корректную привязку фронтальной панели в проёме по глубине Z."""
    val = str(align or "").strip().lower()
    return val if val in NICHE_Z_ALIGNS else "front"


def normalize_niche_count(value: int | float | str) -> int:
    """Возвращает корректное число панелей при делении проёма (1..MAX_NICHE_COUNT)."""
    try:
        num = int(round(float(value)))
    except (TypeError, ValueError):
        return 1
    return min(max(num, 1), MAX_NICHE_COUNT)


def default_panel_name(panel_type: str) -> str:
    """Наименование панели по умолчанию для выбранного типа."""
    return DEFAULT_PANEL_NAMES[normalize_panel_type(panel_type)]


def thickness_axis_for_type(panel_type: str) -> int:
    """Индекс оси толщины: 0=X, 1=Y, 2=Z."""
    return THICKNESS_AXIS_BY_TYPE[normalize_panel_type(panel_type)]


def span_axes_for_type(panel_type: str) -> tuple[int, int]:
    """Пара индексов рабочих осей (dim1_axis, dim2_axis) в плоскости панели."""
    return SPAN_AXES_BY_TYPE[normalize_panel_type(panel_type)]


def cycle_thickness_side(side: str, step: int = 1) -> str:
    """Циклически переключает сторону толщины (``positive`` → ``center`` → ``negative``)."""
    cur = normalize_thickness_side(side)
    idx = THICKNESS_SIDES.index(cur)
    return THICKNESS_SIDES[(idx + int(step)) % len(THICKNESS_SIDES)]


def cycle_stamp_anchor(anchor: str, step: int = 1) -> str:
    """Циклически переключает точку привязки штампа (``min`` → ``center`` → ``max``)."""
    cur = normalize_stamp_anchor(anchor)
    idx = STAMP_ANCHORS.index(cur)
    return STAMP_ANCHORS[(idx + int(step)) % len(STAMP_ANCHORS)]


def cycle_niche_z_align(align: str, step: int = 1) -> str:
    """Циклически переключает положение фронтальной панели по Z в проёме."""
    cur = normalize_niche_z_align(align)
    idx = NICHE_Z_ALIGNS.index(cur)
    return NICHE_Z_ALIGNS[(idx + int(step)) % len(NICHE_Z_ALIGNS)]


def thickness_side_label(panel_type: str, side: str) -> str:
    """Человекочитаемая подпись стороны толщины с учётом типа панели."""
    ptype = normalize_panel_type(panel_type)
    norm_side = normalize_thickness_side(side)
    return _THICKNESS_SIDE_LABELS[ptype][norm_side]


def stamp_anchor_label(anchor: str, panel_type: str | None = None) -> str:
    """Человекочитаемая подпись угла или центра привязки в режиме «Штамп»."""
    norm_anc = normalize_stamp_anchor(anchor)
    if panel_type:
        ptype = normalize_panel_type(panel_type)
        return _STAMP_ANCHOR_LABELS_BY_TYPE[ptype][norm_anc]
    return _STAMP_ANCHOR_LABELS[norm_anc]


def niche_z_align_label(align: str) -> str:
    """Человекочитаемая подпись положения фронтальной панели по Z в режиме «В проём»."""
    return _NICHE_Z_ALIGN_LABELS[normalize_niche_z_align(align)]


@dataclass
class PanelPlacementConfig:
    """Параметры активного инструмента интерактивной постановки панели."""

    panel_type: str = "vertical"
    mode: str = "two_point"
    name: str = ""
    material_id: str = ""
    material_name: str = ""
    thickness_mm: float = 16.0
    thickness_side: str = "positive"
    stamp_dim1_mm: float = 720.0
    stamp_dim2_mm: float = 560.0
    stamp_anchor: str = "min"
    niche_clearance_mm: float = 0.0
    niche_front_inset_mm: float = 0.0
    niche_back_inset_mm: float = 0.0
    niche_z_align: str = "front"
    niche_count: int = 1
    has_groove: bool = False
    serial_mode: bool = True

    def __post_init__(self) -> None:
        self.panel_type = normalize_panel_type(self.panel_type)
        self.mode = normalize_placement_mode(self.mode)
        self.thickness_side = normalize_thickness_side(self.thickness_side)
        self.stamp_anchor = normalize_stamp_anchor(self.stamp_anchor)
        self.niche_z_align = normalize_niche_z_align(self.niche_z_align)
        self.niche_count = normalize_niche_count(self.niche_count)
        self.thickness_mm = _clamp_positive(self.thickness_mm, default=16.0, lo=MIN_PANEL_THICKNESS_MM)
        self.stamp_dim1_mm = _clamp_positive(self.stamp_dim1_mm, default=720.0, lo=MIN_PANEL_SPAN_MM)
        self.stamp_dim2_mm = _clamp_positive(self.stamp_dim2_mm, default=560.0, lo=MIN_PANEL_SPAN_MM)
        self.niche_clearance_mm = _clamp_non_negative(self.niche_clearance_mm, hi=500.0)
        self.niche_front_inset_mm = _clamp_non_negative(self.niche_front_inset_mm, hi=2000.0)
        self.niche_back_inset_mm = _clamp_non_negative(self.niche_back_inset_mm, hi=2000.0)
        self.has_groove = bool(self.has_groove)
        self.serial_mode = bool(self.serial_mode)
        self.name = str(self.name or "").strip()
        self.material_id = str(self.material_id or "").strip()
        self.material_name = str(self.material_name or "").strip()

    def clone(self) -> PanelPlacementConfig:
        """Возвращает независимую копию настроек постановки."""
        return PanelPlacementConfig(
            panel_type=self.panel_type,
            mode=self.mode,
            name=self.name,
            material_id=self.material_id,
            material_name=self.material_name,
            thickness_mm=self.thickness_mm,
            thickness_side=self.thickness_side,
            stamp_dim1_mm=self.stamp_dim1_mm,
            stamp_dim2_mm=self.stamp_dim2_mm,
            stamp_anchor=self.stamp_anchor,
            niche_clearance_mm=self.niche_clearance_mm,
            niche_front_inset_mm=self.niche_front_inset_mm,
            niche_back_inset_mm=self.niche_back_inset_mm,
            niche_z_align=self.niche_z_align,
            niche_count=self.niche_count,
            has_groove=self.has_groove,
            serial_mode=self.serial_mode,
        )

    def effective_base_name(self) -> str:
        """Возвращает заданное пользователем имя или имя по умолчанию для типа панели."""
        return self.name if self.name else default_panel_name(self.panel_type)


@dataclass(frozen=True)
class PanelBox:
    """Рассчитанный габаритный бокс будущей панели (все размеры и координаты в мм)."""

    x: float
    y: float
    z: float
    width: float
    height: float
    depth: float
    thickness_axis: int
    valid: bool = True
    reason: str = ""

    def origin(self) -> tuple[float, float, float]:
        return (self.x, self.y, self.z)

    def dims(self) -> tuple[float, float, float]:
        return (self.width, self.height, self.depth)

    def center(self) -> tuple[float, float, float]:
        return (
            self.x + 0.5 * self.width,
            self.y + 0.5 * self.height,
            self.z + 0.5 * self.depth,
        )


def _clamp_positive(value: float, *, default: float, lo: float) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return float(default)
    if not math.isfinite(num):
        return float(default)
    return min(max(num, lo), MAX_PANEL_DIM_MM)


def _clamp_non_negative(value: float, *, hi: float = MAX_PANEL_DIM_MM) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(num):
        return 0.0
    return min(max(num, 0.0), float(hi))


def _thickness_origin(plane_coord: float, thickness: float, side: str) -> float:
    """Вычисляет минимальную координату панели вдоль оси толщины (мм)."""
    norm_side = normalize_thickness_side(side)
    if norm_side == "negative":
        return float(plane_coord) - float(thickness)
    if norm_side == "center":
        return float(plane_coord) - 0.5 * float(thickness)
    return float(plane_coord)


def _anchor_span_origin(anchor_coord: float, span: float, anchor: str) -> float:
    """Вычисляет минимальную координату по рабочей оси в режиме «Штамп» (мм)."""
    norm_anchor = normalize_stamp_anchor(anchor)
    if norm_anchor == "center":
        return float(anchor_coord) - 0.5 * float(span)
    if norm_anchor == "max":
        return float(anchor_coord) - float(span)
    return float(anchor_coord)


def compute_two_point_panel_box(
    p1: tuple[float, float, float],
    p2: tuple[float, float, float],
    config: PanelPlacementConfig,
    *,
    ortho_normal_axis: int | None = None,
    fallback_dim1_mm: float | None = None,
    fallback_dim2_mm: float | None = None,
) -> PanelBox:
    """Рассчитывает 3D-бокс панели по двум точкам ``p1`` и ``p2`` (в мм).

    Опорная плоскость по оси толщины фиксируется по ``p1``.
    Если в 2D ортографическом виде одна из рабочих осей панели перпендикулярна
    экрану (``ortho_normal_axis``) и координаты ``p1`` и ``p2`` по ней совпадают,
    используется заданный размер по умолчанию (``fallback_dim*`` или ``config.stamp_dim*``).
    """
    ptype = normalize_panel_type(config.panel_type)
    t_axis = thickness_axis_for_type(ptype)
    a1, a2 = span_axes_for_type(ptype)
    thickness = _clamp_positive(config.thickness_mm, default=16.0, lo=MIN_PANEL_THICKNESS_MM)

    fb1 = (
        _clamp_positive(fallback_dim1_mm, default=config.stamp_dim1_mm, lo=MIN_PANEL_SPAN_MM)
        if fallback_dim1_mm is not None
        else float(config.stamp_dim1_mm)
    )
    fb2 = (
        _clamp_positive(fallback_dim2_mm, default=config.stamp_dim2_mm, lo=MIN_PANEL_SPAN_MM)
        if fallback_dim2_mm is not None
        else float(config.stamp_dim2_mm)
    )

    origin = [0.0, 0.0, 0.0]
    dims = [0.0, 0.0, 0.0]

    origin[t_axis] = _thickness_origin(float(p1[t_axis]), thickness, config.thickness_side)
    dims[t_axis] = thickness

    for ax, fb_span in ((a1, fb1), (a2, fb2)):
        c1 = float(p1[ax])
        c2 = float(p2[ax])
        span = abs(c2 - c1)
        if ortho_normal_axis == ax and span < ZERO_SPAN_EPS_MM:
            origin[ax] = c1
            dims[ax] = fb_span
        else:
            origin[ax] = min(c1, c2)
            dims[ax] = span

    valid = True
    reason = ""
    for ax in (a1, a2):
        if dims[ax] < MIN_PANEL_SPAN_MM:
            valid = False
            reason = f"Габарит панели меньше минимума {MIN_PANEL_SPAN_MM:g} мм"
            break
        if dims[ax] > MAX_PANEL_DIM_MM:
            valid = False
            reason = f"Габарит панели превышает максимум {MAX_PANEL_DIM_MM:g} мм"
            break

    return PanelBox(
        x=round(origin[0], 3),
        y=round(origin[1], 3),
        z=round(origin[2], 3),
        width=round(dims[0], 3),
        height=round(dims[1], 3),
        depth=round(dims[2], 3),
        thickness_axis=t_axis,
        valid=valid,
        reason=reason,
    )


def compute_stamp_panel_box(
    anchor_pt: tuple[float, float, float],
    config: PanelPlacementConfig,
) -> PanelBox:
    """Рассчитывает 3D-бокс панели по 1 точке привязки в режиме «Штамп» (в мм)."""
    ptype = normalize_panel_type(config.panel_type)
    t_axis = thickness_axis_for_type(ptype)
    a1, a2 = span_axes_for_type(ptype)
    thickness = _clamp_positive(config.thickness_mm, default=16.0, lo=MIN_PANEL_THICKNESS_MM)
    d1 = _clamp_positive(config.stamp_dim1_mm, default=720.0, lo=MIN_PANEL_SPAN_MM)
    d2 = _clamp_positive(config.stamp_dim2_mm, default=560.0, lo=MIN_PANEL_SPAN_MM)

    origin = [0.0, 0.0, 0.0]
    dims = [0.0, 0.0, 0.0]

    origin[t_axis] = _thickness_origin(float(anchor_pt[t_axis]), thickness, config.thickness_side)
    dims[t_axis] = thickness

    a1_mode, a2_mode = _STAMP_ANCHOR_AXES[normalize_stamp_anchor(config.stamp_anchor)]
    origin[a1] = _anchor_span_origin(float(anchor_pt[a1]), d1, a1_mode)
    dims[a1] = d1

    origin[a2] = _anchor_span_origin(float(anchor_pt[a2]), d2, a2_mode)
    dims[a2] = d2

    return PanelBox(
        x=round(origin[0], 3),
        y=round(origin[1], 3),
        z=round(origin[2], 3),
        width=round(dims[0], 3),
        height=round(dims[1], 3),
        depth=round(dims[2], 3),
        thickness_axis=t_axis,
        valid=True,
        reason="",
    )


def intersect_ray_axis_plane(
    ray_origin: tuple[float, float, float],
    ray_dir: tuple[float, float, float],
    plane_axis: int,
    plane_coord: float,
    *,
    min_dir_cos: float = PLANE_RAY_PARALLEL_EPS,
) -> tuple[float, float, float] | None:
    """Пересечение луча с координатной плоскостью ``coord[plane_axis] = plane_coord``.

    Возвращает ``None``, если луч почти параллелен плоскости или пересечение
    лежит строго позади источника луча (``t <= 0``).
    """
    ax = int(plane_axis) % 3
    dx, dy, dz = float(ray_dir[0]), float(ray_dir[1]), float(ray_dir[2])
    length = math.sqrt(dx * dx + dy * dy + dz * dz)
    if length < 1e-12:
        return None
    dir_norm = (dx / length, dy / length, dz / length)
    denom = dir_norm[ax]
    if abs(denom) < float(min_dir_cos):
        return None

    ox, oy, oz = float(ray_origin[0]), float(ray_origin[1]), float(ray_origin[2])
    t = (float(plane_coord) - (ox, oy, oz)[ax]) / denom
    if t <= 0.0 or not math.isfinite(t):
        return None

    hit = [
        ox + t * dir_norm[0],
        oy + t * dir_norm[1],
        oz + t * dir_norm[2],
    ]
    hit[ax] = float(plane_coord)
    return (hit[0], hit[1], hit[2])


def default_span_dims_from_bounding_frame(
    panel_type: str,
    bounding_frame: object | None,
    thickness_mm: float = 16.0,
) -> tuple[float, float]:
    """Подбирает стартовые (dim1, dim2) по габаритной рамке изделия или возвращает стандартные."""
    ptype = normalize_panel_type(panel_type)
    if bounding_frame is not None and hasattr(bounding_frame, "default_panel_geometry"):
        geom = bounding_frame.default_panel_geometry(ptype, thickness_mm)
        if ptype == "frontal":
            # В BoundingFrame.default_panel_geometry для frontal: dim1=высота, dim2=ширина;
            # в нашей канонической паре SPAN_AXES_BY_TYPE["frontal"] = (X=ширина, Y=высота).
            return (float(geom["width"]), float(geom["height"]))
        return (float(geom["dim1"]), float(geom["dim2"]))

    if ptype == "vertical":
        return (720.0, 560.0)
    if ptype == "horizontal":
        return (600.0, 560.0)
    return (600.0, 720.0)


def format_panel_display_name(base_name: str, box: PanelBox) -> str:
    """Формирует имя новой панели в принятом формате «Имя (ШxВxГ)»."""
    clean = str(base_name or "").strip() or "Панель"
    return f"{clean} ({int(round(box.width))}x{int(round(box.height))}x{int(round(box.depth))})"
