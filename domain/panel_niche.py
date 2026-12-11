"""Умное заполнение ниши/проёма панелью в 1 клик (Этап 2).

Слой ``domain/``: только стандартная библиотека, без Qt, OpenGL и I/O.
Все координаты и размеры задаются в миллиметрах (X — ширина, Y — высота, Z — глубина).

Поддерживаются все три типа панелей:
- ``horizontal`` (полка / горизонт): растягивается по X между левой и правой стенками,
  глубина Z наследуется из перекрытия стенок, позиция по Y привязывается к середине
  проёма (``ЦЕНТР``) или шагу сетки, формируются живые выноски просветов сверху/снизу.
- ``vertical`` (перегородка): растягивается по Y между дном и крышкой, глубина Z
  наследуется из перекрытия, позиция по X привязывается к середине проёма или сетке,
  формируются выноски просветов слева/справа.
- ``frontal`` (вкладной/накладной фасад, задняя стенка): заполняет проём сразу по X и Y,
  а положение по Z определяется ``config.niche_z_align`` (``front``, ``overlay``, ``back``,
  ``center``).

При нехватке реальных панелей допускается опора на виртуальные стенки ``BoundingFrame``
(реальные панели всегда имеют приоритет над рамкой).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable

from domain.panel_placement import (
    MIN_PANEL_SPAN_MM,
    MIN_PANEL_THICKNESS_MM,
    PanelBox,
    PanelPlacementConfig,
    intersect_ray_axis_plane,
    normalize_niche_count,
    normalize_niche_z_align,
    normalize_panel_type,
    normalize_thickness_side,
)

# Допуск при проверке граней по оси поиска (мм)
NICHE_FACE_EPS_MM: float = 1.0
# Допуск попадания точки зонда в интервал ортогональных осей стенки (мм)
NICHE_ORTHO_TOL_MM: float = 2.0
# Минимальное перекрытие соседней панели с проёмом по ширине/глубине (мм)
NICHE_BAY_OVERLAP_MIN_MM: float = 10.0
# Радиус автоматического притягивания к точной середине проёма (мм)
DEFAULT_MIDPOINT_SNAP_MM: float = 18.0
# Толщина виртуальных стенок габаритной рамки (мм)
_FRAME_WALL_THICK_MM: float = 1.0
# Отступ внутрь полости при зондировании от прямой грани панели (мм)
_DIRECT_HIT_NUDGE_MM: float = 2.0
# Порог «почти параллельного» луча для переключения на боковые плоскости (cos угла)
_SIDE_VIEW_Z_COS_MIN: float = 0.22


@dataclass(frozen=True)
class PanelBounds:
    """Осевой габаритный бокс панели (или виртуальной стенки рамки) в мм."""

    uid: str
    name: str
    x0: float
    y0: float
    z0: float
    x1: float
    y1: float
    z1: float
    thickness_axis: int = 0
    is_frame: bool = False

    def min_coord(self, axis: int) -> float:
        return (self.x0, self.y0, self.z0)[axis]

    def max_coord(self, axis: int) -> float:
        return (self.x1, self.y1, self.z1)[axis]

    def span(self, axis: int) -> float:
        return max(0.0, self.max_coord(axis) - self.min_coord(axis))

    def mid_coord(self, axis: int) -> float:
        return 0.5 * (self.min_coord(axis) + self.max_coord(axis))


@dataclass(frozen=True)
class ClearanceCallout:
    """Живая размерная выноска просвета (мм) от фантома до соседней стенки."""

    label: str
    axis: int
    start: tuple[float, float, float]
    end: tuple[float, float, float]
    distance_mm: float
    is_midpoint: bool = False


@dataclass(frozen=True)
class NichePlacementResult:
    """Результат расчёта постановки одной или нескольких (N) панелей в проём."""

    box: PanelBox
    callouts: tuple[ClearanceCallout, ...] = ()
    snapped_midpoint: bool = False
    span_desc: str = ""
    boundary_names: tuple[str, ...] = ()
    boxes: tuple[PanelBox, ...] = ()

    @property
    def all_boxes(self) -> tuple[PanelBox, ...]:
        """Возвращает кортеж всех рассчитанных панелей (1 или N при делении проёма)."""
        return self.boxes if self.boxes else (self.box,)


def panel_bounds_from_panel(panel: object) -> PanelBounds | None:
    """Преобразует объект ``Panel`` (или совместимый) в ``PanelBounds``."""
    if panel is None:
        return None
    has_rot = bool(hasattr(panel, "has_rotation") and panel.has_rotation())
    if has_rot and hasattr(panel, "world_aabb"):
        mn, mx = panel.world_aabb()
        x0, y0, z0 = float(mn[0]), float(mn[1]), float(mn[2])
        x1, y1, z1 = float(mx[0]), float(mx[1]), float(mx[2])
    else:
        x0 = float(getattr(panel, "x", 0.0))
        y0 = float(getattr(panel, "y", 0.0))
        z0 = float(getattr(panel, "z", 0.0))
        x1 = x0 + float(getattr(panel, "width", 0.0))
        y1 = y0 + float(getattr(panel, "height", 0.0))
        z1 = z0 + float(getattr(panel, "depth", 0.0))

    if (x1 - x0) <= 1e-6 or (y1 - y0) <= 1e-6 or (z1 - z0) <= 1e-6:
        return None

    uid = str(getattr(panel, "uid", "") or id(panel))
    name = str(getattr(panel, "name", "") or "Панель")
    tax = int(getattr(panel, "thickness_axis", 0)) % 3
    return PanelBounds(
        uid=uid,
        name=name,
        x0=x0,
        y0=y0,
        z0=z0,
        x1=x1,
        y1=y1,
        z1=z1,
        thickness_axis=tax,
        is_frame=False,
    )


def panel_bounds_from_bounding_frame(bounding_frame: object | None) -> tuple[PanelBounds, ...]:
    """Создаёт 6 виртуальных стенок по наружным плоскостям ``BoundingFrame``."""
    if bounding_frame is None:
        return ()
    x0 = float(getattr(bounding_frame, "x", 0.0))
    y0 = float(getattr(bounding_frame, "y", 0.0))
    z0 = float(getattr(bounding_frame, "z", 0.0))
    w = float(getattr(bounding_frame, "width", 0.0))
    h = float(getattr(bounding_frame, "height", 0.0))
    d = float(getattr(bounding_frame, "depth", 0.0))
    if w < MIN_PANEL_SPAN_MM or h < MIN_PANEL_SPAN_MM or d < MIN_PANEL_SPAN_MM:
        return ()
    x1, y1, z1 = x0 + w, y0 + h, z0 + d
    t = _FRAME_WALL_THICK_MM
    return (
        PanelBounds("__bf_left__", "Рамка (лево)", x0 - t, y0, z0, x0, y1, z1, 0, True),
        PanelBounds("__bf_right__", "Рамка (право)", x1, y0, z0, x1 + t, y1, z1, 0, True),
        PanelBounds("__bf_bottom__", "Рамка (низ)", x0, y0 - t, z0, x1, y0, z1, 1, True),
        PanelBounds("__bf_top__", "Рамка (верх)", x0, y1, z0, x1, y1 + t, z1, 1, True),
        PanelBounds("__bf_back__", "Рамка (зад)", x0, y0, z0 - t, x1, y1, z0, 2, True),
        PanelBounds("__bf_front__", "Рамка (перед)", x0, y0, z1, x1, y1, z1 + t, 2, True),
    )


def collect_niche_bounds(
    panels: Iterable[object],
    bounding_frame: object | None = None,
) -> list[PanelBounds]:
    """Собирает список ``PanelBounds`` из панелей сцены и опциональной габаритной рамки."""
    out: list[PanelBounds] = []
    for item in panels:
        if isinstance(item, PanelBounds):
            out.append(item)
        else:
            b = panel_bounds_from_panel(item)
            if b is not None:
                out.append(b)
    out.extend(panel_bounds_from_bounding_frame(bounding_frame))
    return out


def _interval_overlap(a0: float, a1: float, b0: float, b1: float) -> tuple[float, float] | None:
    lo = max(a0, b0)
    hi = min(a1, b1)
    if hi - lo <= 1e-6:
        return None
    return (lo, hi)


def _find_opposing_walls(
    probe_pt: tuple[float, float, float],
    bounds: list[PanelBounds],
    axis: int,
) -> tuple[PanelBounds | None, PanelBounds | None]:
    """Ищет ближайшие левую (−) и правую (+) стенки вдоль ``axis`` относительно ``probe_pt``."""
    o1, o2 = [a for a in (0, 1, 2) if a != axis]
    p_ax = float(probe_pt[axis])
    p_o1 = float(probe_pt[o1])
    p_o2 = float(probe_pt[o2])

    lo_cands: list[tuple[tuple[float, int, int, float], PanelBounds]] = []
    hi_cands: list[tuple[tuple[float, int, int, float], PanelBounds]] = []

    for b in bounds:
        if not (b.min_coord(o1) - NICHE_ORTHO_TOL_MM <= p_o1 <= b.max_coord(o1) + NICHE_ORTHO_TOL_MM):
            continue
        if not (b.min_coord(o2) - NICHE_ORTHO_TOL_MM <= p_o2 <= b.max_coord(o2) + NICHE_ORTHO_TOL_MM):
            continue

        # Точка внутри самой стенки не формирует проём этой стенкой
        if b.min_coord(axis) + NICHE_FACE_EPS_MM < p_ax < b.max_coord(axis) - NICHE_FACE_EPS_MM:
            continue

        frame_rank = 1 if b.is_frame else 0
        # Стенка, перпендикулярная оси поиска, предпочтительнее торца соседней полки
        orient_rank = 0 if b.thickness_axis == axis else 1
        span_neg = -(b.span(o1) * b.span(o2))

        if b.max_coord(axis) <= p_ax + NICHE_FACE_EPS_MM:
            dist = max(0.0, p_ax - b.max_coord(axis))
            # Квантуем расстояние до 0.5 мм, чтобы реальная панель на том же стыке победила рамку
            lo_cands.append(((round(dist * 2.0) * 0.5, frame_rank, orient_rank, span_neg), b))
        elif b.min_coord(axis) >= p_ax - NICHE_FACE_EPS_MM:
            dist = max(0.0, b.min_coord(axis) - p_ax)
            hi_cands.append(((round(dist * 2.0) * 0.5, frame_rank, orient_rank, span_neg), b))

    lo_wall = min(lo_cands, key=lambda item: item[0])[1] if lo_cands else None
    hi_wall = min(hi_cands, key=lambda item: item[0])[1] if hi_cands else None
    return lo_wall, hi_wall


def _find_bay_neighbors(
    probe_coord: float,
    bounds: list[PanelBounds],
    move_axis: int,
    bay_ranges: dict[int, tuple[float, float]],
    exclude_uids: set[str],
) -> tuple[PanelBounds | None, PanelBounds | None]:
    """Ищет ближайших соседей (− и +) вдоль ``move_axis``, перекрывающих сечение проёма."""
    lo_cands: list[tuple[tuple[float, int, int], PanelBounds]] = []
    hi_cands: list[tuple[tuple[float, int, int], PanelBounds]] = []

    for b in bounds:
        if b.uid in exclude_uids:
            continue
        ok = True
        for ax, (r0, r1) in bay_ranges.items():
            ov = _interval_overlap(b.min_coord(ax), b.max_coord(ax), r0, r1)
            min_ov = min(NICHE_BAY_OVERLAP_MIN_MM, 0.5 * max(r1 - r0, 1.0))
            if ov is None or (ov[1] - ov[0]) < min_ov:
                ok = False
                break
        if not ok:
            continue

        frame_rank = 1 if b.is_frame else 0
        orient_rank = 0 if b.thickness_axis == move_axis else 1

        if b.max_coord(move_axis) <= probe_coord + NICHE_FACE_EPS_MM:
            dist = max(0.0, probe_coord - b.max_coord(move_axis))
            lo_cands.append(((round(dist * 2.0) * 0.5, frame_rank, orient_rank), b))
        elif b.min_coord(move_axis) >= probe_coord - NICHE_FACE_EPS_MM:
            dist = max(0.0, b.min_coord(move_axis) - probe_coord)
            hi_cands.append(((round(dist * 2.0) * 0.5, frame_rank, orient_rank), b))

    lo_nb = min(lo_cands, key=lambda item: item[0])[1] if lo_cands else None
    hi_nb = min(hi_cands, key=lambda item: item[0])[1] if hi_cands else None
    return lo_nb, hi_nb


def _place_along_move_axis(
    probe_coord: float,
    thickness: float,
    thickness_side: str,
    lo_face: float | None,
    hi_face: float | None,
    *,
    midpoint_snap_mm: float,
    grid_step_mm: float,
    use_grid_snap: bool,
) -> tuple[float, bool]:
    """Вычисляет нижнюю координату панели вдоль оси толщины с привязкой к центру/сетке."""
    side = normalize_thickness_side(thickness_side)
    if side == "negative":
        raw_pos = probe_coord - thickness
    elif side == "center":
        raw_pos = probe_coord - 0.5 * thickness
    else:
        raw_pos = probe_coord

    snapped_mid = False
    pos = raw_pos

    if lo_face is not None and hi_face is not None and (hi_face - lo_face) >= thickness - 1e-6:
        mid_pos = 0.5 * (lo_face + hi_face) - 0.5 * thickness
        if use_grid_snap and grid_step_mm > 0.0:
            offset = pos - lo_face
            snapped_off = round(offset / grid_step_mm) * grid_step_mm
            pos = lo_face + snapped_off
        elif midpoint_snap_mm > 0.0 and abs(pos - mid_pos) <= midpoint_snap_mm:
            pos = mid_pos
            snapped_mid = True
        pos = min(max(pos, lo_face), hi_face - thickness)
    elif lo_face is not None:
        if use_grid_snap and grid_step_mm > 0.0:
            pos = lo_face + round((pos - lo_face) / grid_step_mm) * grid_step_mm
        pos = max(pos, lo_face)
    elif hi_face is not None:
        if use_grid_snap and grid_step_mm > 0.0:
            pos = hi_face - thickness - round((hi_face - thickness - pos) / grid_step_mm) * grid_step_mm
        pos = min(pos, hi_face - thickness)

    return pos, snapped_mid


def _shared_depth_range(
    walls: Iterable[PanelBounds],
    front_inset_mm: float,
    back_inset_mm: float,
) -> tuple[float, float] | None:
    """Вычисляет общий диапазон по Z для набора ограничивающих стенок с учётом отступов."""
    wall_list = list(walls)
    if not wall_list:
        return None
    z_lo = max(w.z0 for w in wall_list)
    z_hi = min(w.z1 for w in wall_list)
    if z_hi - z_lo < MIN_PANEL_SPAN_MM:
        # Если стенки перекрываются слабо (например, виртуальная рамка), берём минимальный общий охват
        real_walls = [w for w in wall_list if not w.is_frame]
        if real_walls:
            z_lo = max(w.z0 for w in real_walls)
            z_hi = min(w.z1 for w in real_walls)
    if z_hi - z_lo <= 1e-6:
        return None
    return (z_lo + max(0.0, back_inset_mm), z_hi - max(0.0, front_inset_mm))


def _solve_horizontal_or_vertical_niche(
    probe_pt: tuple[float, float, float],
    bounds: list[PanelBounds],
    config: PanelPlacementConfig,
    *,
    midpoint_snap_mm: float,
    grid_step_mm: float,
    use_grid_snap: bool,
    typed_offset_mm: float | None = None,
    typed_offset_from_high: bool = False,
    override_niche_count: int | None = None,
) -> NichePlacementResult | None:
    """Решает постановку одной или N равных горизонтальных/вертикальных панелей в проём."""
    ptype = normalize_panel_type(config.panel_type)
    is_hor = ptype == "horizontal"
    span_axis = 0 if is_hor else 1
    move_axis = 1 if is_hor else 0

    lo_wall, hi_wall = _find_opposing_walls(probe_pt, bounds, span_axis)
    if lo_wall is None or hi_wall is None:
        return None

    raw_s0 = lo_wall.max_coord(span_axis)
    raw_s1 = hi_wall.min_coord(span_axis)
    if raw_s1 - raw_s0 < MIN_PANEL_SPAN_MM:
        return None

    z_range = _shared_depth_range(
        (lo_wall, hi_wall),
        config.niche_front_inset_mm,
        config.niche_back_inset_mm,
    )
    if z_range is None:
        return None
    z0, z1 = z_range
    depth = z1 - z0

    clearance = max(0.0, float(config.niche_clearance_mm))
    s0 = raw_s0 + clearance
    s1 = raw_s1 - clearance
    span_len = s1 - s0

    thickness = max(MIN_PANEL_THICKNESS_MM, float(config.thickness_mm))

    # Ищем ближайшие ограничители вдоль оси перемещения (сверху/снизу или слева/справа)
    bay_ranges = {
        span_axis: (raw_s0, raw_s1),
        2: (max(lo_wall.z0, hi_wall.z0), min(lo_wall.z1, hi_wall.z1)),
    }
    nb_lo, nb_hi = _find_bay_neighbors(
        float(probe_pt[move_axis]),
        bounds,
        move_axis,
        bay_ranges,
        exclude_uids={lo_wall.uid, hi_wall.uid},
    )
    lo_face = nb_lo.max_coord(move_axis) if nb_lo is not None else None
    hi_face = nb_hi.min_coord(move_axis) if nb_hi is not None else None

    base_valid = True
    base_reason = ""
    if span_len < MIN_PANEL_SPAN_MM:
        base_valid = False
        base_reason = f"Проём меньше минимума {MIN_PANEL_SPAN_MM:g} мм"
    elif depth < MIN_PANEL_SPAN_MM:
        base_valid = False
        base_reason = f"Глубина меньше минимума {MIN_PANEL_SPAN_MM:g} мм"

    span_mid = 0.5 * (s0 + s1)
    z_callout = z0 + 0.85 * max(depth, 1.0)
    span_name = "Ширина проёма" if is_hor else "Высота проёма"
    span_desc = f"{span_name} {raw_s1 - raw_s0:.1f} мм"

    def _make_box(pos_val: float, *, valid: bool, reason: str) -> PanelBox:
        origin = [0.0, 0.0, z0]
        dims = [0.0, 0.0, depth]
        origin[span_axis] = s0
        dims[span_axis] = span_len
        origin[move_axis] = pos_val
        dims[move_axis] = thickness
        return PanelBox(
            x=round(origin[0], 3),
            y=round(origin[1], 3),
            z=round(origin[2], 3),
            width=round(dims[0], 3),
            height=round(dims[1], 3),
            depth=round(dims[2], 3),
            thickness_axis=move_axis,
            valid=valid,
            reason=reason,
        )

    def _make_callout(lbl: str, a_val: float, b_val: float, *, is_mid: bool) -> ClearanceCallout:
        p_start = [0.0, 0.0, z_callout]
        p_end = [0.0, 0.0, z_callout]
        p_start[span_axis] = span_mid
        p_end[span_axis] = span_mid
        p_start[move_axis] = a_val
        p_end[move_axis] = b_val
        return ClearanceCallout(
            label=lbl,
            axis=move_axis,
            start=(p_start[0], p_start[1], p_start[2]),
            end=(p_end[0], p_end[1], p_end[2]),
            distance_mm=round(max(0.0, b_val - a_val), 1),
            is_midpoint=is_mid,
        )

    # ── Режим деления проёма на N >= 2 равных полок/перегородок ─────────
    n_count = normalize_niche_count(
        override_niche_count if override_niche_count is not None else config.niche_count
    )
    if n_count >= 2:
        if lo_face is None or hi_face is None:
            bad = _make_box(
                float(probe_pt[move_axis]),
                valid=False,
                reason="Для деления на N равных нужны обе границы (верх/низ или лево/право)",
            )
            return NichePlacementResult(
                box=bad,
                boxes=(bad,),
                callouts=(),
                snapped_midpoint=False,
                span_desc=span_desc,
                boundary_names=(lo_wall.name, hi_wall.name),
            )
        opening = hi_face - lo_face
        clear_total = opening - n_count * thickness
        valid = base_valid
        reason = base_reason
        if clear_total < -1e-3:
            valid = False
            reason = f"В проём {opening:.0f} мм не помещается {n_count} шт. по {thickness:g} мм"
        gap = max(0.0, clear_total / float(n_count + 1))

        div_boxes: list[PanelBox] = []
        div_callouts: list[ClearanceCallout] = []
        prev_face = lo_face
        for i in range(n_count):
            pos_i = lo_face + (i + 1) * gap + i * thickness
            div_boxes.append(_make_box(pos_i, valid=valid, reason=reason))
            div_callouts.append(_make_callout("просвет", prev_face, pos_i, is_mid=valid))
            prev_face = pos_i + thickness
        div_callouts.append(_make_callout("просвет", prev_face, hi_face, is_mid=valid))

        item_lbl = "полок" if is_hor else "перегородок"
        div_desc = f"{n_count} {item_lbl} × просвет {gap:.1f} мм"
        return NichePlacementResult(
            box=div_boxes[0],
            boxes=tuple(div_boxes),
            callouts=tuple(div_callouts),
            snapped_midpoint=valid,
            span_desc=div_desc,
            boundary_names=(lo_wall.name, hi_wall.name),
        )

    # ── Одиночная панель (с опциональным точным отступом с клавиатуры) ──
    valid = base_valid
    reason = base_reason
    snapped_mid = False

    if typed_offset_mm is not None:
        off = max(0.0, float(typed_offset_mm))
        if typed_offset_from_high:
            if hi_face is None:
                move_pos = float(probe_pt[move_axis]) - thickness - off
                valid = False
                reason = "Нет верхней/правой границы для отступа"
            else:
                move_pos = hi_face - thickness - off
        else:
            if lo_face is None:
                move_pos = float(probe_pt[move_axis]) + off
                valid = False
                reason = "Нет нижней/левой границы для отступа"
            else:
                move_pos = lo_face + off
        if valid and lo_face is not None and move_pos < lo_face - 1e-3:
            valid = False
            reason = "Отступ выходит за пределы проёма"
        if valid and hi_face is not None and (move_pos + thickness) > hi_face + 1e-3:
            valid = False
            reason = "Отступ выходит за пределы проёма"
    else:
        move_pos, snapped_mid = _place_along_move_axis(
            float(probe_pt[move_axis]),
            thickness,
            config.thickness_side,
            lo_face,
            hi_face,
            midpoint_snap_mm=midpoint_snap_mm,
            grid_step_mm=grid_step_mm,
            use_grid_snap=use_grid_snap,
        )

    if valid and lo_face is not None and hi_face is not None and (hi_face - lo_face) < thickness - 1e-3:
        valid = False
        reason = "Высота/ширина проёма меньше толщины панели"

    box = _make_box(move_pos, valid=valid, reason=reason)

    callouts: list[ClearanceCallout] = []
    lo_label = "снизу" if is_hor else "слева"
    hi_label = "сверху" if is_hor else "справа"
    if lo_face is not None:
        callouts.append(_make_callout(lo_label, lo_face, move_pos, is_mid=snapped_mid))
    if hi_face is not None:
        callouts.append(_make_callout(hi_label, move_pos + thickness, hi_face, is_mid=snapped_mid))

    return NichePlacementResult(
        box=box,
        boxes=(box,),
        callouts=tuple(callouts),
        snapped_midpoint=snapped_mid,
        span_desc=span_desc,
        boundary_names=(lo_wall.name, hi_wall.name),
    )


def _solve_frontal_niche(
    probe_pt: tuple[float, float, float],
    bounds: list[PanelBounds],
    config: PanelPlacementConfig,
) -> NichePlacementResult | None:
    """Решает заполнение прямоугольного проёма фронтальной панелью (фасад / задняя стенка)."""
    left_w, right_w = _find_opposing_walls(probe_pt, bounds, 0)
    bot_w, top_w = _find_opposing_walls(probe_pt, bounds, 1)
    if left_w is None or right_w is None or bot_w is None or top_w is None:
        return None

    raw_x0, raw_x1 = left_w.x1, right_w.x0
    raw_y0, raw_y1 = bot_w.y1, top_w.y0
    if (raw_x1 - raw_x0) < MIN_PANEL_SPAN_MM or (raw_y1 - raw_y0) < MIN_PANEL_SPAN_MM:
        return None

    z_range = _shared_depth_range((left_w, right_w, bot_w, top_w), 0.0, 0.0)
    if z_range is None:
        return None
    z_lo, z_hi = z_range

    thickness = max(MIN_PANEL_THICKNESS_MM, float(config.thickness_mm))
    clearance = max(0.0, float(config.niche_clearance_mm))
    front_in = max(0.0, float(config.niche_front_inset_mm))
    back_in = max(0.0, float(config.niche_back_inset_mm))
    z_align = normalize_niche_z_align(config.niche_z_align)

    if z_align == "overlay":
        z0 = z_hi - front_in
    elif z_align == "back":
        z0 = z_lo + back_in
    elif z_align == "center":
        z0 = 0.5 * (z_lo + z_hi) - 0.5 * thickness
    else:
        # "front": вкладная панель заподлицо с передним краем внутрь проёма
        z0 = z_hi - front_in - thickness

    x0 = raw_x0 + clearance
    x1 = raw_x1 - clearance
    y0 = raw_y0 + clearance
    y1 = raw_y1 - clearance
    width = x1 - x0
    height = y1 - y0

    valid = True
    reason = ""
    if width < MIN_PANEL_SPAN_MM or height < MIN_PANEL_SPAN_MM:
        valid = False
        reason = f"Проём меньше минимума {MIN_PANEL_SPAN_MM:g} мм"

    box = PanelBox(
        x=round(x0, 3),
        y=round(y0, 3),
        z=round(z0, 3),
        width=round(width, 3),
        height=round(height, 3),
        depth=round(thickness, 3),
        thickness_axis=2,
        valid=valid,
        reason=reason,
    )

    z_label = z0 + thickness + 1.0
    callouts = (
        ClearanceCallout(
            label="проём X",
            axis=0,
            start=(raw_x0, 0.5 * (raw_y0 + raw_y1), z_label),
            end=(raw_x1, 0.5 * (raw_y0 + raw_y1), z_label),
            distance_mm=round(raw_x1 - raw_x0, 1),
            is_midpoint=False,
        ),
        ClearanceCallout(
            label="проём Y",
            axis=1,
            start=(0.5 * (raw_x0 + raw_x1), raw_y0, z_label),
            end=(0.5 * (raw_x0 + raw_x1), raw_y1, z_label),
            distance_mm=round(raw_y1 - raw_y0, 1),
            is_midpoint=False,
        ),
    )

    span_desc = f"Проём {raw_x1 - raw_x0:.1f}×{raw_y1 - raw_y0:.1f} мм"
    return NichePlacementResult(
        box=box,
        callouts=callouts,
        snapped_midpoint=False,
        span_desc=span_desc,
        boundary_names=(left_w.name, right_w.name, bot_w.name, top_w.name),
    )


def solve_niche_placement(
    probe_pt: tuple[float, float, float],
    panels: Iterable[object],
    config: PanelPlacementConfig,
    *,
    bounding_frame: object | None = None,
    midpoint_snap_mm: float = DEFAULT_MIDPOINT_SNAP_MM,
    grid_step_mm: float = 0.0,
    use_grid_snap: bool = False,
    typed_offset_mm: float | None = None,
    typed_offset_from_high: bool = False,
    override_niche_count: int | None = None,
) -> NichePlacementResult | None:
    """Вычисляет посадку одной или N панелей в проём вокруг точки ``probe_pt`` (мм)."""
    bounds = collect_niche_bounds(panels, bounding_frame=bounding_frame)
    if not bounds:
        return None

    ptype = normalize_panel_type(config.panel_type)
    if ptype == "frontal":
        eff_cfg = config
        if typed_offset_mm is not None:
            eff_cfg = config.clone()
            eff_cfg.niche_clearance_mm = max(0.0, float(typed_offset_mm))
        return _solve_frontal_niche(probe_pt, bounds, eff_cfg)
    return _solve_horizontal_or_vertical_niche(
        probe_pt,
        bounds,
        config,
        midpoint_snap_mm=midpoint_snap_mm,
        grid_step_mm=grid_step_mm,
        use_grid_snap=use_grid_snap,
        typed_offset_mm=typed_offset_mm,
        typed_offset_from_high=typed_offset_from_high,
        override_niche_count=override_niche_count,
    )


def _ray_distance(
    ray_origin: tuple[float, float, float],
    ray_dir_norm: tuple[float, float, float],
    pt: tuple[float, float, float],
) -> float:
    return (
        (pt[0] - ray_origin[0]) * ray_dir_norm[0]
        + (pt[1] - ray_origin[1]) * ray_dir_norm[1]
        + (pt[2] - ray_origin[2]) * ray_dir_norm[2]
    )


def _collect_probe_planes(
    bounds: list[PanelBounds],
    panel_type: str,
    niche_z_align: str,
    ray_dir_norm: tuple[float, float, float],
) -> list[tuple[int, float]]:
    """Формирует компактный набор уникальных координатных плоскостей для зондирования проёмов."""
    planes_set: set[tuple[int, float]] = set()
    z_align = normalize_niche_z_align(niche_z_align)

    # Основные Z-плоскости полостей: середина глубины стенок (+ край для фронтального проёма)
    if abs(ray_dir_norm[2]) >= _SIDE_VIEW_Z_COS_MIN:
        for b in bounds:
            if panel_type == "frontal":
                if z_align in ("front", "overlay"):
                    planes_set.add((2, round(b.z1 - 1.0, 2)))
                elif z_align == "back":
                    planes_set.add((2, round(b.z0 + 1.0, 2)))
                planes_set.add((2, round(b.mid_coord(2), 2)))
            else:
                planes_set.add((2, round(b.mid_coord(2), 2)))
    else:
        # Боковой/верхний вид (луч почти параллелен Z): зондируем серединные плоскости X / Y
        fallback_ax = 0 if panel_type == "horizontal" else 1
        coords = sorted({round(b.min_coord(fallback_ax), 2) for b in bounds}
                        | {round(b.max_coord(fallback_ax), 2) for b in bounds})
        for i in range(len(coords) - 1):
            if coords[i + 1] - coords[i] >= MIN_PANEL_SPAN_MM:
                planes_set.add((fallback_ax, round(0.5 * (coords[i] + coords[i + 1]), 2)))

    return list(planes_set)


def find_niche_by_ray(
    ray_origin: tuple[float, float, float],
    ray_dir: tuple[float, float, float],
    panels: Iterable[object],
    config: PanelPlacementConfig,
    *,
    bounding_frame: object | None = None,
    direct_hit_pt: tuple[float, float, float] | None = None,
    direct_hit_normal: tuple[float, float, float] | None = None,
    midpoint_snap_mm: float = DEFAULT_MIDPOINT_SNAP_MM,
    grid_step_mm: float = 0.0,
    use_grid_snap: bool = False,
    typed_offset_mm: float | None = None,
    typed_offset_from_high: bool = False,
    override_niche_count: int | None = None,
) -> tuple[tuple[float, float, float] | None, NichePlacementResult | None]:
    """Ищет ближайший проём вдоль луча камеры (работает даже в пустом корпусе без задней стенки).

    Возвращает ``(probe_pt, NichePlacementResult)`` или ``(None, None)``, если проём не найден.
    """
    dx, dy, dz = float(ray_dir[0]), float(ray_dir[1]), float(ray_dir[2])
    length = math.sqrt(dx * dx + dy * dy + dz * dz)
    if length < 1e-12:
        return None, None
    dir_norm = (dx / length, dy / length, dz / length)
    origin = (float(ray_origin[0]), float(ray_origin[1]), float(ray_origin[2]))

    bounds = collect_niche_bounds(panels, bounding_frame=bounding_frame)
    if not bounds:
        return None, None

    ptype = normalize_panel_type(config.panel_type)
    candidates: list[tuple[float, tuple[float, float, float]]] = []

    # 1. Прямое попадание в внутреннюю грань стенки (с небольшим смещением в полость)
    if direct_hit_pt is not None:
        if direct_hit_normal is not None:
            nx, ny, nz = (
                float(direct_hit_normal[0]),
                float(direct_hit_normal[1]),
                float(direct_hit_normal[2]),
            )
            nudged = (
                float(direct_hit_pt[0]) + _DIRECT_HIT_NUDGE_MM * nx,
                float(direct_hit_pt[1]) + _DIRECT_HIT_NUDGE_MM * ny,
                float(direct_hit_pt[2]) + _DIRECT_HIT_NUDGE_MM * nz,
            )
            t_hit = _ray_distance(origin, dir_norm, nudged)
            if t_hit > 0.0:
                candidates.append((t_hit, nudged))
        else:
            pt = (float(direct_hit_pt[0]), float(direct_hit_pt[1]), float(direct_hit_pt[2]))
            t_hit = _ray_distance(origin, dir_norm, pt)
            if t_hit > 0.0:
                candidates.append((t_hit, pt))

    # 2. Пересечения луча с рабочими плоскостями полостей сцены
    for plane_ax, plane_coord in _collect_probe_planes(bounds, ptype, config.niche_z_align, dir_norm):
        hit = intersect_ray_axis_plane(origin, dir_norm, plane_ax, plane_coord)
        if hit is None:
            continue
        t_val = _ray_distance(origin, dir_norm, hit)
        if t_val > 0.0:
            candidates.append((t_val, hit))

    candidates.sort(key=lambda item: item[0])

    eff_frontal_cfg = config
    if ptype == "frontal" and typed_offset_mm is not None:
        eff_frontal_cfg = config.clone()
        eff_frontal_cfg.niche_clearance_mm = max(0.0, float(typed_offset_mm))

    # Проходим от ближайшего к камере кандидата и берём первый валидный (или первый найденный) проём
    fallback: tuple[tuple[float, float, float], NichePlacementResult] | None = None
    for _t, pt in candidates:
        if ptype == "frontal":
            res = _solve_frontal_niche(pt, bounds, eff_frontal_cfg)
        else:
            res = _solve_horizontal_or_vertical_niche(
                pt,
                bounds,
                config,
                midpoint_snap_mm=midpoint_snap_mm,
                grid_step_mm=grid_step_mm,
                use_grid_snap=use_grid_snap,
                typed_offset_mm=typed_offset_mm,
                typed_offset_from_high=typed_offset_from_high,
                override_niche_count=override_niche_count,
            )
        if res is None:
            continue
        if res.box.valid:
            return pt, res
        if fallback is None:
            fallback = (pt, res)

    if fallback is not None:
        return fallback
    return None, None
