"""Геометрия присадки и 3D-превью мебельного уголка (2 независимых крыла) на Т-стыке."""

from __future__ import annotations

import math
from typing import Any
import numpy as np

from domain.fastener_corner_bracket import corner_bracket_row_offsets
from domain.joint_geom import (
    Joint,
    _cross3,
    _hole_local_to_world_cylinder,
    _obb_interval,
    _orient_unit_positive,
    _panel_obb_arrays,
    _panel_thickness,
    is_face_drilling,
)
from domain.joint_hinge import _make_blind_face_hole


def _panel_world_center(panel) -> np.ndarray:
    if hasattr(panel, "local_to_world") and getattr(panel, "has_rotation", lambda: False)():
        cx, cy, cz = panel.local_to_world(
            float(panel.width) * 0.5,
            float(panel.height) * 0.5,
            float(panel.depth) * 0.5,
        )
        return np.array([cx, cy, cz], dtype=float)
    return np.array(
        [
            float(getattr(panel, "x", 0.0)) + float(getattr(panel, "width", 0.0)) * 0.5,
            float(getattr(panel, "y", 0.0)) + float(getattr(panel, "height", 0.0)) * 0.5,
            float(getattr(panel, "z", 0.0)) + float(getattr(panel, "depth", 0.0)) * 0.5,
        ],
        dtype=float,
    )


def _panel_interval_along(panel, unit_dir: np.ndarray) -> tuple[float, float]:
    c, axes, half = _panel_obb_arrays(panel)
    return _obb_interval(c, axes, half, unit_dir)


def _wing_tuple(params: dict[str, Any], idx: int) -> tuple[float, float, float, float, int, float]:
    def _f(key: str) -> float:
        try:
            v = float(params.get(key, 0.0) or 0.0)
            return max(0.0, v) if math.isfinite(v) else 0.0
        except (TypeError, ValueError):
            return 0.0

    suf = "1" if idx == 1 else "2"
    return (
        _f(f"d{suf}"),
        _f(f"h{suf}"),
        _f(f"x{suf}"),
        _f(f"a{suf}"),
        int(round(_f(f"n{suf}"))),
        _f(f"b{suf}"),
    )


def corner_bracket_is_asymmetric(bracket_params: dict[str, Any] | None) -> bool:
    """True, если параметры Крыла 1 и Крыла 2 уголка различаются."""
    if not isinstance(bracket_params, dict):
        return False
    w1 = _wing_tuple(bracket_params, 1)
    w2 = _wing_tuple(bracket_params, 2)
    return any(abs(float(a) - float(b)) > 1e-6 for a, b in zip(w1, w2, strict=True))


def next_corner_bracket_orientation(
    bracket_side: int,
    swap_wings: bool,
    bracket_params: dict[str, Any] | None,
) -> tuple[int, bool]:
    """Следующее положение уголка по клавише R: смена стороны угла и обмен крыльев (если несимметричны)."""
    side = 1 if int(bracket_side or -1) > 0 else -1
    if not corner_bracket_is_asymmetric(bracket_params):
        return (-side, False)
    states = [(-1, False), (-1, True), (1, False), (1, True)]
    cur = (side, bool(swap_wings))
    idx = states.index(cur) if cur in states else 0
    return states[(idx + 1) % len(states)]


def _resolve_corner_frame(
    joint: Joint,
    world_pt,
    *,
    bracket_side: int = 0,
) -> dict[str, Any] | None:
    """Строит ортонормированный базис внутреннего угла 90° на Т-стыке ``joint``.

    Возвращает None, если стык не является Т-образным (например, торец-торец или пласть-пласть).
    """
    pa, pb = joint.panel_a, joint.panel_b
    drill_vec = np.asarray(joint.drill_dir, dtype=float)

    def _local_axis_for(panel: Any) -> str:
        if hasattr(panel, "has_rotation") and panel.has_rotation() and hasattr(panel, "rotation_matrix"):
            rot = np.asarray(panel.rotation_matrix(), dtype=float)
            loc = rot.T @ drill_vec
            return ("X", "Y", "Z")[int(np.argmax(np.abs(loc)))]
        return joint.drill_axis

    a_face = is_face_drilling(pa, _local_axis_for(pa))
    b_face = is_face_drilling(pb, _local_axis_for(pb))
    if a_face == b_face:
        return None

    face_is_a = bool(a_face)
    face_panel = pa if face_is_a else pb
    edge_panel = pb if face_is_a else pa

    sdir = np.asarray(joint.slide_dir, dtype=float)
    s_len = float(np.linalg.norm(sdir))
    if s_len < 1e-9:
        return None
    sdir = sdir / s_len

    n_vec = np.asarray(joint.drill_dir, dtype=float)
    n_len = float(np.linalg.norm(n_vec))
    if n_len < 1e-9:
        return None
    n_vec = n_vec / n_len

    face_c = _panel_world_center(face_panel)
    edge_c = _panel_world_center(edge_panel)
    n_to_edge = n_vec if float(np.dot(edge_c - face_c, n_vec)) >= 0.0 else -n_vec

    # Базовый вектор толщины торцевой панели (перпендикулярен n_to_edge и sdir)
    u_raw = np.asarray(joint.slide_dir2, dtype=float)
    u_raw = u_raw - float(np.dot(u_raw, n_to_edge)) * n_to_edge - float(np.dot(u_raw, sdir)) * sdir
    u_len = float(np.linalg.norm(u_raw))
    if u_len < 1e-6:
        u_raw = _cross3(n_to_edge, sdir)
        u_len = float(np.linalg.norm(u_raw))
        if u_len < 1e-9:
            return None
    u_base = _orient_unit_positive(u_raw / u_len)

    side = int(bracket_side or 0)
    if side == 0:
        f_min, f_max = _panel_interval_along(face_panel, u_base)
        e_min, e_max = _panel_interval_along(edge_panel, u_base)
        below_space = e_min - f_min
        above_space = f_max - e_max
        # По умолчанию ставим уголок со стороны -u (под полкой/крышей),
        # но если там нет тела опорной панели (дно), выбираем +u (над дном).
        if below_space < 8.0 and above_space > below_space:
            side = 1
        else:
            side = -1
    else:
        side = 1 if side > 0 else -1

    u_along_face = float(side) * u_base
    u_along_edge = n_to_edge
    drill_into_face = -n_to_edge
    drill_into_edge = -u_along_face

    pt = np.asarray(world_pt, dtype=float)
    edge_t = _panel_thickness(edge_panel)
    p_corner = pt + (0.5 * edge_t) * u_along_face

    return {
        "face_is_a": face_is_a,
        "face_panel": face_panel,
        "edge_panel": edge_panel,
        "sdir": sdir,
        "u_along_face": u_along_face,
        "u_along_edge": u_along_edge,
        "drill_into_face": drill_into_face,
        "drill_into_edge": drill_into_edge,
        "p_corner": p_corner,
        "bracket_side": side,
    }


def _wing_row_distances(x_off: float, b_off: float) -> list[float]:
    rows: list[float] = []
    if x_off > 1e-6:
        rows.append(float(x_off))
    if b_off > 1e-6 and (not rows or abs(float(b_off) - rows[0]) > 1e-4):
        rows.append(float(b_off))
    return rows


def make_corner_bracket_holes(
    joint: Joint,
    world_pt,
    bracket_params: dict[str, Any],
    *,
    bracket_side: int | None = None,
    swap_wings: bool | None = None,
    issues: list | None = None,
) -> tuple[list[tuple], list[tuple]]:
    """Строит комплект глухих отверстий мебельного уголка для обеих панелей Т-стыка.

    Возвращает ``(holes_a, holes_b)`` — списки локальных кортежей ``(lx, ly, lz, radius, depth, axis)``.
    Крыло 1 по умолчанию ставится на пласть (боковину), Крыло 2 — на примыкающую панель (полку);
    при ``swap_wings=True`` крылья меняются местами.
    """
    _ = issues
    if joint is None or world_pt is None or not isinstance(bracket_params, dict):
        return [], []

    eff_side = int(bracket_params.get("bracket_side", 0) or 0) if bracket_side is None else int(bracket_side)
    eff_swap = bool(bracket_params.get("swap_wings", False)) if swap_wings is None else bool(swap_wings)

    frame = _resolve_corner_frame(joint, world_pt, bracket_side=eff_side)
    if frame is None:
        return [], []

    w1 = _wing_tuple(bracket_params, 1)
    w2 = _wing_tuple(bracket_params, 2)
    face_wing, edge_wing = (w2, w1) if eff_swap else (w1, w2)

    p_corner = frame["p_corner"]
    sdir = frame["sdir"]

    def _drill_wing(panel, along_vec: np.ndarray, drill_vec: np.ndarray, wing: tuple) -> list[tuple]:
        dia, dep, x_off, pitch, count, b_off = wing
        if dia <= 1e-6 or dep <= 1e-6 or count <= 0:
            return []
        row_dists = _wing_row_distances(x_off, b_off)
        t_offsets = corner_bracket_row_offsets(count, pitch)
        holes: list[tuple] = []
        for dist in row_dists:
            for dt in t_offsets:
                surf_pt = p_corner + dist * along_vec + dt * sdir
                h_raw = _make_blind_face_hole(panel, surf_pt, drill_vec, dia, dep)
                if h_raw is not None:
                    holes.append(h_raw)
        return holes

    face_holes = _drill_wing(
        frame["face_panel"],
        frame["u_along_face"],
        frame["drill_into_face"],
        face_wing,
    )
    edge_holes = _drill_wing(
        frame["edge_panel"],
        frame["u_along_edge"],
        frame["drill_into_edge"],
        edge_wing,
    )

    if frame["face_is_a"]:
        return face_holes, edge_holes
    return edge_holes, face_holes


def build_corner_bracket_preview_cylinders(
    joint: Joint,
    world_pt,
    bracket_params: dict[str, Any],
    *,
    bracket_side: int | None = None,
    swap_wings: bool | None = None,
) -> list[dict[str, Any]]:
    """Строит 3D-цилиндры превью всех отверстий уголка (Крыло 1 и Крыло 2 с разными ролями)."""
    if joint is None or world_pt is None or not isinstance(bracket_params, dict):
        return []
    eff_side = int(bracket_params.get("bracket_side", 0) or 0) if bracket_side is None else int(bracket_side)
    eff_swap = bool(bracket_params.get("swap_wings", False)) if swap_wings is None else bool(swap_wings)
    frame = _resolve_corner_frame(joint, world_pt, bracket_side=eff_side)
    if frame is None:
        return []

    holes_a, holes_b = make_corner_bracket_holes(
        joint,
        world_pt,
        bracket_params,
        bracket_side=eff_side,
        swap_wings=eff_swap,
    )
    face_part = "bracket_wing2" if eff_swap else "bracket_wing1"
    edge_part = "bracket_wing1" if eff_swap else "bracket_wing2"

    part_a = face_part if frame["face_is_a"] else edge_part
    part_b = edge_part if frame["face_is_a"] else face_part

    out: list[dict[str, Any]] = []
    for panel, hlist, part in (
        (joint.panel_a, holes_a, part_a),
        (joint.panel_b, holes_b, part_b),
    ):
        for h in hlist:
            out.append(_hole_local_to_world_cylinder(panel, h, part))
    return out
