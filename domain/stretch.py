"""Доменная логика инструмента «Резиновая нить» (Stretch) без зависимостей от Qt и OpenGL.

Классифицирует видимые панели сцены относительно области выделения (рамки):
- панели, все 8 углов которых попали в рамку, переносятся целиком (`mode="move"`);
- панели, пересечённые рамкой (один торец внутри, другой снаружи по не-толщинной оси),
  растягиваются/сжимаются по соответствующему торцу с сохранением толщины материала
  (`thickness_axis`) и корректным переносом ручных отверстий (`mode="stretch"`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Callable, Iterable, Literal

from domain.hole_utils import extract_manual_holes
from domain.panel_placement import MIN_PANEL_SPAN_MM
from domain.visibility import panel_is_visible

AxisMode = Literal["none", "move", "stretch_min", "stretch_max"]
StretchItemMode = Literal["move", "stretch"]

# Порядок 8 локальных углов панели: (sx, sy, sz) ∈ {0, 1}³
LOCAL_CORNER_SIGNS: tuple[tuple[int, int, int], ...] = (
    (0, 0, 0),
    (1, 0, 0),
    (1, 1, 0),
    (0, 1, 0),
    (0, 0, 1),
    (1, 0, 1),
    (1, 1, 1),
    (0, 1, 1),
)

DEFAULT_MIN_STRETCH_SIZE_MM: float = float(MIN_PANEL_SPAN_MM)


@dataclass(frozen=True)
class StretchPlanItem:
    """Описание участия одной панели в операции «Резиновая нить»."""

    panel: Any
    mode: StretchItemMode
    axis_modes: tuple[AxisMode, AxisMode, AxisMode]
    orig_box: tuple[float, float, float, float, float, float]
    orig_manual_holes: tuple[tuple, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class StretchPlan:
    """Полный план операции «Резиновая нить» для сцены."""

    items: tuple[StretchPlanItem, ...]
    whole_moved_blocks: tuple[Any, ...] = field(default_factory=tuple)

    @property
    def move_count(self) -> int:
        return sum(1 for it in self.items if it.mode == "move")

    @property
    def stretch_count(self) -> int:
        return sum(1 for it in self.items if it.mode == "stretch")

    def is_empty(self) -> bool:
        return len(self.items) == 0


def panel_world_corners_ordered(panel: Any) -> list[tuple[float, float, float]]:
    """Возвращает 8 мировых углов панели в каноническом порядке `LOCAL_CORNER_SIGNS`."""
    w = float(panel.width)
    h = float(panel.height)
    d = float(panel.depth)
    has_ltw = hasattr(panel, "local_to_world")
    px, py, pz = float(panel.x), float(panel.y), float(panel.z)
    out: list[tuple[float, float, float]] = []
    for sx, sy, sz in LOCAL_CORNER_SIGNS:
        lx, ly, lz = sx * w, sy * h, sz * d
        if has_ltw:
            wx, wy, wz = panel.local_to_world(lx, ly, lz)
            out.append((float(wx), float(wy), float(wz)))
        else:
            out.append((px + lx, py + ly, pz + lz))
    return out


def classify_panel_for_stretch(
    panel: Any,
    inside_flags: Iterable[bool],
) -> StretchPlanItem | None:
    """Классифицирует одну панель по 8 флагам попадания её углов в рамку.

    Порядок флагов соответствует `LOCAL_CORNER_SIGNS`.
    Возвращает `None`, если ни один угол панели не попал в рамку.
    """
    flags = tuple(bool(v) for v in inside_flags)
    if len(flags) != 8:
        raise ValueError("inside_flags must have exactly 8 boolean entries")

    if not any(flags):
        return None

    orig_box = (
        float(panel.x),
        float(panel.y),
        float(panel.z),
        float(panel.width),
        float(panel.height),
        float(panel.depth),
    )
    manual_holes = tuple(extract_manual_holes(panel))

    if all(flags):
        return StretchPlanItem(
            panel=panel,
            mode="move",
            axis_modes=("move", "move", "move"),
            orig_box=orig_box,
            orig_manual_holes=manual_holes,
        )

    raw_tax = getattr(panel, "thickness_axis", None)
    if raw_tax is None:
        dims = (orig_box[3], orig_box[4], orig_box[5])
        tax = int(min(range(3), key=lambda i: dims[i]))
    else:
        tax = int(raw_tax) % 3

    axis_modes: list[AxisMode] = []
    for ax in range(3):
        min_in = any(flags[i] for i, c in enumerate(LOCAL_CORNER_SIGNS) if c[ax] == 0)
        max_in = any(flags[i] for i, c in enumerate(LOCAL_CORNER_SIGNS) if c[ax] == 1)
        if ax == tax:
            # Ось толщины материала никогда не растягиваем — только перенос или покой
            axis_modes.append("move" if (min_in or max_in) else "none")
        elif min_in and max_in:
            axis_modes.append("move")
        elif max_in and not min_in:
            axis_modes.append("stretch_max")
        elif min_in and not max_in:
            axis_modes.append("stretch_min")
        else:
            axis_modes.append("none")

    modes_tuple: tuple[AxisMode, AxisMode, AxisMode] = (
        axis_modes[0],
        axis_modes[1],
        axis_modes[2],
    )
    is_stretch = any(m in ("stretch_min", "stretch_max") for m in modes_tuple)
    item_mode: StretchItemMode = "stretch" if is_stretch else "move"
    return StretchPlanItem(
        panel=panel,
        mode=item_mode,
        axis_modes=modes_tuple,
        orig_box=orig_box,
        orig_manual_holes=manual_holes,
    )


def build_stretch_plan(
    blocks: Iterable[Any],
    point_inside_fn: Callable[[float, float, float], bool],
) -> StretchPlan:
    """Строит план «Резиновой нити» для всех видимых панелей сцены.

    `point_inside_fn(wx, wy, wz)` возвращает True, если мировая точка попадает в область рамки.
    """
    items: list[StretchPlanItem] = []
    moved_panel_ids: set[int] = set()
    block_list = list(blocks or [])

    for block in block_list:
        for panel in getattr(block, "panels", None) or []:
            if panel is None or not panel_is_visible(panel):
                continue
            corners = panel_world_corners_ordered(panel)
            flags = [bool(point_inside_fn(cx, cy, cz)) for cx, cy, cz in corners]
            item = classify_panel_for_stretch(panel, flags)
            if item is not None:
                items.append(item)
                if item.mode == "move":
                    moved_panel_ids.add(id(panel))

    whole_moved_blocks: list[Any] = []
    for block in block_list:
        if bool(getattr(block, "is_root", False)):
            continue
        b_panels = getattr(block, "panels", None) or []
        if b_panels and all(id(p) in moved_panel_ids for p in b_panels):
            whole_moved_blocks.append(block)

    return StretchPlan(
        items=tuple(items),
        whole_moved_blocks=tuple(whole_moved_blocks),
    )


def compute_stretched_box(
    item: StretchPlanItem,
    delta_xyz: tuple[float, float, float],
    *,
    min_size_mm: float = DEFAULT_MIN_STRETCH_SIZE_MM,
) -> tuple[float, float, float, float, float, float]:
    """Вычисляет новый габаритный бокс `(x, y, z, width, height, depth)` для элемента плана.

    Поддерживает как неповёрнутые, так и повёрнутые (`rx/ry/rz`) панели.
    """
    ox, oy, oz, ow, oh, od = item.orig_box
    dx, dy, dz = float(delta_xyz[0]), float(delta_xyz[1]), float(delta_xyz[2])

    if abs(dx) < 1e-12 and abs(dy) < 1e-12 and abs(dz) < 1e-12:
        return item.orig_box

    if item.mode == "move":
        return (ox + dx, oy + dy, oz + dz, ow, oh, od)

    panel = item.panel
    has_rot = (
        hasattr(panel, "has_rotation")
        and panel.has_rotation()
        and hasattr(panel, "unrotate_vector")
        and hasattr(panel, "rotate_vector")
    )
    if has_rot:
        ldx, ldy, ldz = panel.unrotate_vector(dx, dy, dz)
        local_delta = (float(ldx), float(ldy), float(ldz))
    else:
        local_delta = (dx, dy, dz)

    old_dims = (ow, oh, od)
    new_dims = [ow, oh, od]
    d_min = [0.0, 0.0, 0.0]
    d_max = [0.0, 0.0, 0.0]
    min_span = max(1.0, float(min_size_mm))

    for ax in range(3):
        am = item.axis_modes[ax]
        step = local_delta[ax]
        if am == "move":
            d_min[ax] = step
            d_max[ax] = step
        elif am == "stretch_max":
            target = max(min_span, old_dims[ax] + step)
            new_dims[ax] = target
            d_min[ax] = 0.0
            d_max[ax] = target - old_dims[ax]
        elif am == "stretch_min":
            target = max(min_span, old_dims[ax] - step)
            new_dims[ax] = target
            d_min[ax] = old_dims[ax] - target
            d_max[ax] = 0.0

    dc_local = (
        0.5 * (d_min[0] + d_max[0]),
        0.5 * (d_min[1] + d_max[1]),
        0.5 * (d_min[2] + d_max[2]),
    )
    if has_rot:
        dc_wx, dc_wy, dc_wz = panel.rotate_vector(*dc_local)
    else:
        dc_wx, dc_wy, dc_wz = dc_local

    old_cx = ox + 0.5 * ow
    old_cy = oy + 0.5 * oh
    old_cz = oz + 0.5 * od
    nw, nh, nd = float(new_dims[0]), float(new_dims[1]), float(new_dims[2])
    nx = old_cx + float(dc_wx) - 0.5 * nw
    ny = old_cy + float(dc_wy) - 0.5 * nh
    nz = old_cz + float(dc_wz) - 0.5 * nd
    return (nx, ny, nz, nw, nh, nd)


def remap_manual_holes_for_stretch(
    manual_holes: Iterable[tuple],
    old_dims: tuple[float, float, float],
    new_dims: tuple[float, float, float],
    axis_modes: tuple[AxisMode, AxisMode, AxisMode],
) -> list[tuple]:
    """Пересчитывает локальные координаты ручных отверстий при растяжении панели.

    - При растяжении `max`-торца (`stretch_max`): отверстия в дальней половине
      (`coord > old_dim / 2`) переезжают вместе с `max`-торцом, ближние остаются на месте.
    - При растяжении `min`-торца (`stretch_min`): отверстия в ближней половине
      сохраняют отступ от `min`-торца, дальние сохраняют отступ от `max`-торца.
    """
    remapped: list[tuple] = []
    for hole in manual_holes or ():
        if len(hole) < 6:
            remapped.append(tuple(hole))
            continue
        coords = [float(hole[0]), float(hole[1]), float(hole[2])]
        for ax in range(3):
            old_d = float(old_dims[ax])
            new_d = float(new_dims[ax])
            delta_d = new_d - old_d
            if abs(delta_d) < 1e-9:
                continue
            am = axis_modes[ax]
            if am in ("stretch_max", "stretch_min") and coords[ax] > 0.5 * old_d:
                coords[ax] += delta_d
            coords[ax] = max(0.0, min(coords[ax], max(0.0, new_d)))
        remapped.append((coords[0], coords[1], coords[2]) + tuple(hole[3:]))
    return remapped


def preview_stretched_corners(
    item: StretchPlanItem,
    delta_xyz: tuple[float, float, float],
    *,
    min_size_mm: float = DEFAULT_MIN_STRETCH_SIZE_MM,
) -> list[tuple[float, float, float]]:
    """Возвращает 8 мировых углов панели в состоянии предпросмотра без мутации `item.panel`."""
    nx, ny, nz, nw, nh, nd = compute_stretched_box(item, delta_xyz, min_size_mm=min_size_mm)
    panel = item.panel
    has_rot = (
        hasattr(panel, "has_rotation")
        and panel.has_rotation()
        and hasattr(panel, "rotate_vector")
    )
    cx, cy, cz = nx + 0.5 * nw, ny + 0.5 * nh, nz + 0.5 * nd
    out: list[tuple[float, float, float]] = []
    for sx, sy, sz in LOCAL_CORNER_SIGNS:
        rx_l = (sx - 0.5) * nw
        ry_l = (sy - 0.5) * nh
        rz_l = (sz - 0.5) * nd
        if has_rot:
            wx, wy, wz = panel.rotate_vector(rx_l, ry_l, rz_l)
            out.append((cx + float(wx), cy + float(wy), cz + float(wz)))
        else:
            out.append((cx + rx_l, cy + ry_l, cz + rz_l))
    return out


def apply_ortho_snap(
    delta_xyz: tuple[float, float, float],
    *,
    angle_deg: float = 12.0,
) -> tuple[float, float, float]:
    """Прилипает вектор смещения к ближайшей координатной оси X/Y/Z, если отклонение <= `angle_deg`.

    Поведение аналогично ортогональному ведению в БАЗИС-Мебельщик: при почти горизонтальном
    или почти вертикальном движении мыши малая паразитная компонента обнуляется.
    """
    dx, dy, dz = float(delta_xyz[0]), float(delta_xyz[1]), float(delta_xyz[2])
    length = math.sqrt(dx * dx + dy * dy + dz * dz)
    if length < 1e-9:
        return (0.0, 0.0, 0.0)
    comps = (dx, dy, dz)
    abs_comps = (abs(dx), abs(dy), abs(dz))
    major_idx = int(max(range(3), key=lambda i: abs_comps[i]))
    major_val = abs_comps[major_idx]
    perp_sq = sum(
        abs_comps[i] * abs_comps[i] for i in range(3) if i != major_idx
    )
    tan_limit = math.tan(math.radians(max(0.0, min(44.0, float(angle_deg)))))
    if math.sqrt(perp_sq) <= major_val * tan_limit:
        out = [0.0, 0.0, 0.0]
        out[major_idx] = comps[major_idx]
        return (out[0], out[1], out[2])
    return (dx, dy, dz)
