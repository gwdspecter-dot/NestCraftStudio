# -*- coding: utf-8 -*-
"""Геометрические операции: Зеркальная копия (Mirror) и Линейный массив (Linear Array) деталей.

Поддерживает:
- Отражение панели относительно центра корпуса/блока, собственного торца или произвольной плоскости X/Y/Z
  с автоматическим зеркалированием локальных отверстий (`holes`), пазов (`grooves`), кромок (`edges`) и углов поворота.
- Построение линейного массива деталей вдоль оси X, Y или Z:
  1) с фиксированным шагом (`step`),
  2) с фиксированным зазором в свету (`clear_gap`),
  3) с равномерным делением проёма на равные ниши в свету (`divide_span`).
"""

from __future__ import annotations

import math
import re
from typing import Any

from models.panel import Panel
from models.panel_core import panel_length_width_axes
from models.panel_modifiers import PanelModifier, face_axes, panel_plane_axes


def _clean_copy_base_name(name: str) -> str:
    raw = (name or "Панель").strip()
    m = re.match(r"^(.*?)(?:\s*\((?:Копия|Зеркало|Массив)(?:\s+\d+)?\))+$", raw)
    if m:
        return m.group(1).strip() or raw
    return raw


def next_unique_name(base_name: str, suffix: str, existing_names: set[str]) -> str:
    """Генерирует уникальное имя детали с суффиксом («Зеркало», «Массив 1» и т.д.)."""
    clean = _clean_copy_base_name(base_name)
    cand = f"{clean} ({suffix})"
    if cand not in existing_names:
        existing_names.add(cand)
        return cand
    idx = 2
    while True:
        cand = f"{clean} ({suffix} {idx})"
        if cand not in existing_names:
            existing_names.add(cand)
            return cand
        idx += 1


def compute_mirror_plane_coord(
    panel: Panel,
    axis: str = "X",
    mode: str = "cabinet",
    custom_coord: float | None = None,
    block: Any = None,
) -> float:
    """Вычисляет мировую координату плоскости отражения вдоль оси `X`, `Y` или `Z`.

    Режимы `mode`:
    - `"cabinet"` — плоскость симметрии родительского корпуса / блока (или самой детали, если в блоке 1 деталь);
    - `"self_max"` — правый / верхний / передний торец самой детали (`coord + size`);
    - `"self_min"` — левый / нижний / задний торец самой детали (`coord`);
    - `"custom"` — произвольная координата `custom_coord`.
    """
    ax = str(axis or "X").upper().strip()
    if ax not in ("X", "Y", "Z"):
        ax = "X"
    ax_idx = {"X": 0, "Y": 1, "Z": 2}[ax]

    if hasattr(panel, "world_aabb"):
        a0, a1 = panel.world_aabb()
        p_min = (float(a0[0]), float(a0[1]), float(a0[2]))
        p_max = (float(a1[0]), float(a1[1]), float(a1[2]))
    else:
        p_min = (float(panel.x), float(panel.y), float(panel.z))
        p_max = (
            float(panel.x) + float(panel.width),
            float(panel.y) + float(panel.height),
            float(panel.z) + float(panel.depth),
        )

    if mode == "custom" and custom_coord is not None:
        return float(custom_coord)
    if mode == "self_max":
        return p_max[ax_idx]
    if mode == "self_min":
        return p_min[ax_idx]

    # Режим "cabinet": ищем габариты родительского блока
    parent = block if block is not None else getattr(panel, "_block", None)
    if parent is not None:
        coord_attr = ("x", "y", "z")[ax_idx]
        dim_attr = ("width", "height", "depth")[ax_idx]
        b_dim = float(getattr(parent, dim_attr, 0.0) or 0.0)
        if b_dim > 0.0:
            b_coord = float(getattr(parent, coord_attr, 0.0) or 0.0)
            return b_coord + b_dim * 0.5
        panels_in_block = [
            p for p in (getattr(parent, "panels", None) or [])
            if getattr(p, "visible", True)
        ]
        if len(panels_in_block) >= 2:
            lo = min(
                (float(p.world_aabb()[0][ax_idx]) if hasattr(p, "world_aabb") else (float(p.x), float(p.y), float(p.z))[ax_idx])
                for p in panels_in_block
            )
            hi = max(
                (float(p.world_aabb()[1][ax_idx]) if hasattr(p, "world_aabb") else (float(p.x) + float(p.width), float(p.y) + float(p.height), float(p.z) + float(p.depth))[ax_idx])
                for p in panels_in_block
            )
            if hi > lo:
                return (lo + hi) * 0.5

    # Fallback: отражаем через правый/верхний/передний торец детали (с учётом поворота)
    return p_max[ax_idx]


def _mirror_panel_holes(holes: list[tuple], axis: str, dims: tuple[float, float, float]) -> list[tuple]:
    """Зеркалит локальные отверстия панели вдоль оси `axis` ('X', 'Y', 'Z')."""
    ax = str(axis or "X").upper()
    w, h, d = dims
    out: list[tuple] = []
    for hole in holes or []:
        if not hole or len(hole) < 6:
            continue
        hx, hy, hz, radius, depth, h_axis = (
            float(hole[0]),
            float(hole[1]),
            float(hole[2]),
            float(hole[3]),
            float(hole[4]),
            str(hole[5] or "X").strip().upper(),
        )
        if ax == "X":
            hx = (w - hx - depth) if h_axis == "X" else (w - hx)
            hx = max(0.0, min(w, hx))
            if h_axis in ("-X", "+X"):
                h_axis = "+X" if h_axis == "-X" else "-X"
        elif ax == "Y":
            hy = (h - hy - depth) if h_axis == "Y" else (h - hy)
            hy = max(0.0, min(h, hy))
            if h_axis in ("-Y", "+Y"):
                h_axis = "+Y" if h_axis == "-Y" else "-Y"
        elif ax == "Z":
            hz = (d - hz - depth) if h_axis == "Z" else (d - hz)
            hz = max(0.0, min(d, hz))
            if h_axis in ("-Z", "+Z"):
                h_axis = "+Z" if h_axis == "-Z" else "-Z"
        # Сохраняем как собственное отверстие детали (6 элементов, без старого joint_uid)
        out.append((round(hx, 4), round(hy, 4), round(hz, 4), radius, depth, h_axis))
    return out


def _mirror_panel_grooves(grooves: list[Any], axis: str, dims: tuple[float, float, float]) -> list[Any]:
    """Зеркалит локальные пазы `(gx, gy, gz, gw, gh, gd)` или словари вдоль оси `axis`."""
    ax = str(axis or "X").upper()
    w, h, d = dims
    out: list[Any] = []
    for g in grooves or []:
        if isinstance(g, dict):
            gd_copy = dict(g)
            face = str(gd_copy.get("face", "") or "").lower()
            if ax == "X" and face in ("left", "right"):
                gd_copy["face"] = "left" if face == "right" else "right"
            elif ax == "Y" and face in ("top", "bottom"):
                gd_copy["face"] = "top" if face == "bottom" else "bottom"
            elif ax == "Z" and face in ("front", "back"):
                gd_copy["face"] = "front" if face == "back" else "back"
            out.append(gd_copy)
            continue
        if not g or len(g) < 6:
            continue
        gx, gy, gz, gw, gh, gd = (
            float(g[0]),
            float(g[1]),
            float(g[2]),
            float(g[3]),
            float(g[4]),
            float(g[5]),
        )
        if ax == "X":
            gx = max(0.0, w - (gx + gw))
        elif ax == "Y":
            gy = max(0.0, h - (gy + gh))
        elif ax == "Z":
            gz = max(0.0, d - (gz + gd))
        out.append((round(gx, 4), round(gy, 4), round(gz, 4), gw, gh, gd))
    return out


def _mirror_panel_edges(
    edges: dict[str, str] | None,
    axis: str,
    dims: tuple[float, float, float] | None = None,
    thickness_axis: int | None = None,
) -> dict[str, str]:
    """Меняет местами противоположные кромки при зеркальном отражении.

    Согласовано с `Panel.get_saw_dimensions()` и `panel_length_width_axes()`:
    - `left` / `right` соответствуют торцам вдоль оси длины `length_axis`;
    - `top` / `bottom` соответствуют торцам вдоль оси ширины `width_axis`;
    - отражение вдоль оси толщины (`thickness_axis`) не меняет кромки по периметру.
    """
    base: dict[str, str] = {
        "top": "",
        "bottom": "",
        "left": "",
        "right": "",
    }
    if isinstance(edges, dict):
        for k, v in edges.items():
            base[k] = str(v or "")
    ax = str(axis or "X").upper()
    if dims is not None and len(dims) == 3:
        length_axis, width_axis = panel_length_width_axes(
            dims[0], dims[1], dims[2], thickness_axis
        )
        if ax == length_axis:
            base["left"], base["right"] = base.get("right", ""), base.get("left", "")
        elif ax == width_axis:
            base["top"], base["bottom"] = base.get("bottom", ""), base.get("top", "")
        return base
    if ax == "X":
        base["left"], base["right"] = base.get("right", ""), base.get("left", "")
    elif ax == "Y":
        base["top"], base["bottom"] = base.get("bottom", ""), base.get("top", "")
    return base


def _mirror_edge_thicknesses(
    edge_thicknesses: dict[str, float] | None,
    axis: str,
    dims: tuple[float, float, float] | None = None,
    thickness_axis: int | None = None,
) -> dict[str, float]:
    """Переносит кэш толщин кромок симметрично `_mirror_panel_edges`."""
    if not isinstance(edge_thicknesses, dict) or not edge_thicknesses:
        return {}
    out = {str(k): float(v) for k, v in edge_thicknesses.items() if v is not None}
    ax = str(axis or "X").upper()
    if dims is not None and len(dims) == 3:
        length_axis, width_axis = panel_length_width_axes(
            dims[0], dims[1], dims[2], thickness_axis
        )
        if ax == length_axis:
            l_val = out.pop("left", None)
            r_val = out.pop("right", None)
            if r_val is not None:
                out["left"] = r_val
            if l_val is not None:
                out["right"] = l_val
        elif ax == width_axis:
            t_val = out.pop("top", None)
            b_val = out.pop("bottom", None)
            if b_val is not None:
                out["top"] = b_val
            if t_val is not None:
                out["bottom"] = t_val
        return out
    return out


def _mirror_corner_key(corner: str, flip_u: bool, flip_v: bool) -> str:
    if not corner or "_" not in corner:
        return corner
    u_part, v_part = corner.split("_", 1)
    if flip_u:
        u_part = "u1" if u_part == "u0" else "u0"
    if flip_v:
        v_part = "v1" if v_part == "v0" else "v0"
    return f"{u_part}_{v_part}"


def _mirror_face_key(face: str, ax: str) -> str:
    if len(face) == 2 and face[0].upper() == ax:
        return f"{ax}{'-' if face[1] == '+' else '+'}"
    return face


def _mirror_panel_modifiers(
    modifiers: list[PanelModifier],
    axis: str,
    dims: tuple[float, float, float],
    thickness_axis: int,
) -> list[PanelModifier]:
    """Зеркалит параметрические обработки панели вдоль оси `axis` ('X', 'Y', 'Z')."""
    ax = str(axis or "X").upper()
    ax_idx = {"X": 0, "Y": 1, "Z": 2}.get(ax, 0)
    tax = int(thickness_axis) % 3
    pu_ax, pv_ax, pt_ax = panel_plane_axes(tax)
    out: list[PanelModifier] = []

    for mod in modifiers or []:
        m = mod.clone(new_uid=True) if isinstance(mod, PanelModifier) else PanelModifier.from_dict(mod)
        if m.kind in ("corner_fillet", "corner_chamfer", "corner_notch"):
            m.corner = _mirror_corner_key(m.corner, ax_idx == pu_ax, ax_idx == pv_ax)
            if m.kind == "corner_notch" and ax_idx == pt_ax and m.face_side in ("+", "-"):
                m.face_side = "-" if m.face_side == "+" else "+"
            out.append(m)
            continue

        # Граничные обработки (groove, rect_cutout, circle_cutout)
        old_face = m.face or f"{('X', 'Y', 'Z')[pt_ax]}+"
        u_ax, v_ax, n_ax, _sign = face_axes(old_face)
        u_span, v_span = dims[u_ax], dims[v_ax]
        flip_u = ax_idx == u_ax
        flip_v = ax_idx == v_ax
        flip_n = ax_idx == n_ax
        if flip_n:
            m.face = _mirror_face_key(old_face, ax)
            if m.face_side in ("+", "-"):
                m.face_side = "-" if m.face_side == "+" else "+"

        if m.kind == "groove":
            if m.mode == "edge":
                flipped_side = False
                if flip_u and m.edge_side in ("u0", "u1"):
                    m.edge_side = "u1" if m.edge_side == "u0" else "u0"
                    flipped_side = True
                elif flip_v and m.edge_side in ("v0", "v1"):
                    m.edge_side = "v1" if m.edge_side == "v0" else "v0"
                    flipped_side = True
                if flipped_side and m.align in ("left", "right"):
                    m.align = "right" if m.align == "left" else "left"
                if (flip_u and m.edge_side in ("v0", "v1")) or (flip_v and m.edge_side in ("u0", "u1")):
                    s_off = float(m.params.get("start_offset_mm", 0.0))
                    e_off = float(m.params.get("end_offset_mm", 0.0))
                    m.params["start_offset_mm"] = e_off
                    m.params["end_offset_mm"] = s_off
            else:
                su = float(m.params.get("start_u_mm", 0.0))
                sv = float(m.params.get("start_v_mm", 0.0))
                eu = float(m.params.get("end_u_mm", 0.0))
                ev = float(m.params.get("end_v_mm", 0.0))
                if flip_u:
                    su, eu = u_span - su, u_span - eu
                if flip_v:
                    sv, ev = v_span - sv, v_span - ev
                if flip_u ^ flip_v:
                    if m.align == "left":
                        m.align = "right"
                    elif m.align == "right":
                        m.align = "left"
                m.params["start_u_mm"] = round(su, 4)
                m.params["start_v_mm"] = round(sv, 4)
                m.params["end_u_mm"] = round(eu, 4)
                m.params["end_v_mm"] = round(ev, 4)
        else:
            if m.anchor == "center":
                if flip_u:
                    m.params["offset_u_mm"] = round(-float(m.params.get("offset_u_mm", 0.0)), 4)
                if flip_v:
                    m.params["offset_v_mm"] = round(-float(m.params.get("offset_v_mm", 0.0)), 4)
            else:
                m.anchor = _mirror_corner_key(m.anchor, flip_u, flip_v)
        out.append(m)
    return out


def _mirror_euler_xyz(rx_deg: float, ry_deg: float, rz_deg: float, axis: str) -> tuple[float, float, float]:
    """Отражает составной поворот `Extrinsic.XYZ` (`R = Rz @ Ry @ Rx`) относительно плоскости `axis`.

    Собственное вращение отражённой панели с уже отражёнными локальными фичами:
    `R' = M @ R @ M`, где `M = diag(sx, sy, sz)` имеет `-1` по оси отражения (`det(R') = +1`).
    """
    if abs(rx_deg) < 1e-9 and abs(ry_deg) < 1e-9 and abs(rz_deg) < 1e-9:
        return (0.0, 0.0, 0.0)
    rx = math.radians(rx_deg)
    ry = math.radians(ry_deg)
    rz = math.radians(rz_deg)
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)

    # R = Rz @ Ry @ Rx
    r00 = cz * cy
    r01 = cz * sy * sx - sz * cx
    r02 = cz * sy * cx + sz * sx
    r10 = sz * cy
    r11 = sz * sy * sx + cz * cx
    r12 = sz * sy * cx - cz * sx
    r20 = -sy
    r21 = cy * sx
    r22 = cy * cx

    s = (-1.0, 1.0, 1.0) if axis == "X" else ((1.0, -1.0, 1.0) if axis == "Y" else (1.0, 1.0, -1.0))
    # R'[i, j] = s[i] * R[i, j] * s[j]
    m00, m01, _m02 = s[0] * r00 * s[0], s[0] * r01 * s[1], s[0] * r02 * s[2]
    m10, m11, _m12 = s[1] * r10 * s[0], s[1] * r11 * s[1], s[1] * r12 * s[2]
    m20, m21, m22 = s[2] * r20 * s[0], s[2] * r21 * s[1], s[2] * r22 * s[2]

    sin_y = max(-1.0, min(1.0, -m20))
    new_ry = math.asin(sin_y)
    if abs(math.cos(new_ry)) > 1e-7:
        new_rx = math.atan2(m21, m22)
        new_rz = math.atan2(m10, m00)
    else:
        new_rx = 0.0
        new_rz = math.atan2(-m01, m11)
    return (
        round(math.degrees(new_rx), 6),
        round(math.degrees(new_ry), 6),
        round(math.degrees(new_rz), 6),
    )


def build_mirror_panel(
    panel: Panel,
    *,
    axis: str = "X",
    mode: str = "cabinet",
    custom_coord: float | None = None,
    plane_coord: float | None = None,
    mirror_features: bool = True,
    existing_names: set[str] | None = None,
    new_name: str = "",
    pos_num: str = "",
    new_pos_num: str = "",
    block: Any = None,
    rebuild: bool = True,
) -> Panel:
    """Создаёт зеркальную копию `panel` относительно выбранной плоскости отражения."""
    ax = str(axis or "X").upper().strip()
    if ax not in ("X", "Y", "Z"):
        ax = "X"

    if plane_coord is not None:
        plane_val = float(plane_coord)
    else:
        plane_val = compute_mirror_plane_coord(
            panel,
            axis=ax,
            mode=mode,
            custom_coord=custom_coord,
            block=block,
        )

    x, y, z = float(panel.x), float(panel.y), float(panel.z)
    w, h, d = float(panel.width), float(panel.height), float(panel.depth)
    if ax == "X":
        x = 2.0 * plane_val - (x + w)
    elif ax == "Y":
        y = 2.0 * plane_val - (y + h)
    else:
        z = 2.0 * plane_val - (z + d)

    names_pool = existing_names if existing_names is not None else {str(panel.name)}
    final_name = new_name or next_unique_name(panel.name, f"Зеркало {ax}", names_pool)
    final_pos = new_pos_num or pos_num

    clone = panel.clone(
        name=final_name,
        x=round(x, 4),
        y=round(y, 4),
        z=round(z, 4),
        pos_num=final_pos,
        role="",
        rebuild=False,
    )
    # Отвязываем от чужих параметрических стыков
    clone.joint_hole_map = {}

    if mirror_features:
        dims = (w, h, d)
        clone.holes = _mirror_panel_holes(list(getattr(panel, "holes", []) or []), ax, dims)
        clone.grooves = _mirror_panel_grooves(list(getattr(panel, "grooves", []) or []), ax, dims)
        clone.modifiers = _mirror_panel_modifiers(
            list(getattr(panel, "modifiers", []) or []),
            ax,
            dims,
            int(getattr(panel, "thickness_axis", 0)),
        )
        tax_val = int(getattr(panel, "thickness_axis", 0))
        clone.edges = _mirror_panel_edges(
            getattr(panel, "edges", None),
            ax,
            dims=dims,
            thickness_axis=tax_val,
        )
        clone.edge_thicknesses = _mirror_edge_thicknesses(
            getattr(panel, "edge_thicknesses", None),
            ax,
            dims=dims,
            thickness_axis=tax_val,
        )
        # Матричное отражение углов Эйлера Extrinsic.XYZ (R' = M @ R @ M) для наклонной детали
        rx = float(getattr(panel, "rx", 0.0))
        ry = float(getattr(panel, "ry", 0.0))
        rz = float(getattr(panel, "rz", 0.0))
        clone.rx, clone.ry, clone.rz = _mirror_euler_xyz(rx, ry, rz, ax)
    else:
        clone.holes = [tuple(h[:6]) for h in (getattr(panel, "holes", []) or []) if h and len(h) >= 6]

    if rebuild:
        clone.rebuild_geometry()
    return clone


def compute_linear_array_offsets(
    panel: Panel,
    *,
    axis: str = "Y",
    count: int = 3,
    spacing_mode: str = "step",
    value_mm: float = 320.0,
) -> list[float]:
    """Вычисляет список координат (по оси `axis`) для `count` элементов линейного массива.

    Режимы `spacing_mode`:
    - `"step"` — фиксированный шаг между копиями (`coord_0 + i * value_mm`, `i = 1..count`);
    - `"clear_gap"` — фиксированный зазор в свету между деталями:
      `step = sign * (size_along_axis + abs(value_mm))`;
    - `"divide_span"` — равномерно делит проём длиной `value_mm` (от начала базовой детали
      или внутри секции) на `count + 1` равных просветов:
      шаг между деталями равен `(value_mm - count * size_along_axis) / (count + 1) + size_along_axis`.
    """
    ax = str(axis or "Y").upper().strip()
    if ax not in ("X", "Y", "Z"):
        ax = "Y"
    ax_idx = {"X": 0, "Y": 1, "Z": 2}[ax]
    n = max(1, min(int(count), 50))

    base_coord = (float(panel.x), float(panel.y), float(panel.z))[ax_idx]
    panel_span = (float(panel.width), float(panel.height), float(panel.depth))[ax_idx]
    val = float(value_mm)

    if spacing_mode == "clear_gap":
        sign = -1.0 if val < 0.0 else 1.0
        step = sign * (panel_span + abs(val))
        return [round(base_coord + i * step, 4) for i in range(1, n + 1)]

    if spacing_mode == "divide_span":
        # Равномерное распределение n деталей внутри проёма длиной abs(val), начиная от base_coord
        span = abs(val)
        if span < n * panel_span - 1e-6:
            raise ValueError(
                f"Проём ({span:g} мм) меньше суммарного габарита {n} деталей ({n * panel_span:g} мм)"
            )
        sign = -1.0 if val < 0.0 else 1.0
        clear_each = max(0.0, (span - n * panel_span) / float(n + 1))
        pitch = clear_each + panel_span
        return [
            round(base_coord + sign * (clear_each + (i - 1) * pitch), 4)
            for i in range(1, n + 1)
        ]

    # По умолчанию: "step"
    return [round(base_coord + i * val, 4) for i in range(1, n + 1)]


def build_linear_array_panels(
    panel: Panel,
    *,
    axis: str = "Y",
    count: int = 3,
    spacing_mode: str = "step",
    mode: str = "",
    value_mm: float = 320.0,
    value: float | None = None,
    include_ends: bool = False,
    existing_names: set[str] | None = None,
    pos_prefix: str = "1",
    start_pos_index: int = 1,
    rebuild: bool = True,
) -> list[Panel]:
    """Создаёт список из `count` новых панелей линейного массива вдоль оси `axis`."""
    _ = include_ends
    ax = str(axis or "Y").upper().strip()
    if ax not in ("X", "Y", "Z"):
        ax = "Y"

    eff_mode = mode or spacing_mode
    eff_val = float(value) if value is not None else float(value_mm)

    coords = compute_linear_array_offsets(
        panel,
        axis=ax,
        count=count,
        spacing_mode=eff_mode,
        value_mm=eff_val,
    )
    names_pool = existing_names if existing_names is not None else {str(panel.name)}
    out: list[Panel] = []

    for idx, target_c in enumerate(coords, start=1):
        nx, ny, nz = float(panel.x), float(panel.y), float(panel.z)
        if ax == "X":
            nx = target_c
        elif ax == "Y":
            ny = target_c
        else:
            nz = target_c

        new_name = next_unique_name(panel.name, f"Массив {idx}", names_pool)
        pos_str = f"{pos_prefix}.{start_pos_index + idx - 1}" if pos_prefix else ""
        clone = panel.clone(
            name=new_name,
            x=nx,
            y=ny,
            z=nz,
            pos_num=pos_str,
            role="",
            rebuild=False,
        )
        clone.joint_hole_map = {}
        clone.holes = [tuple(h[:6]) for h in (getattr(panel, "holes", []) or []) if h and len(h) >= 6]
        if rebuild:
            clone.rebuild_geometry()
        out.append(clone)

    return out

