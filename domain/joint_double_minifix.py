"""Геометрия поиска стыка, присадки и 3D-превью двухсторонней стяжки (торец-торец и сквозь перегородку)."""

from __future__ import annotations

import math
from typing import Any
import numpy as np

from domain.joint_geom import (
    Joint,
    _cross3,
    _hole_local_to_world_cylinder,
    _obb_interval,
    _orient_unit_positive,
    _overlap_1d,
    _panel_local_drill_axis,
    _panel_obb_arrays,
    _panel_thickness,
    find_joint,
    is_face_drilling,
)
from domain.joint_hinge import _make_blind_face_hole


def _safe_pos(params: dict[str, Any], key: str, default: float = 0.0) -> float:
    try:
        v = float(params.get(key, default) or 0.0)
        return max(0.0, v) if math.isfinite(v) else float(default)
    except (TypeError, ValueError):
        return float(default)


def _panel_world_center(panel) -> np.ndarray:
    c, _, _ = _panel_obb_arrays(panel)
    return c


def _panel_interval_along(panel, unit_dir: np.ndarray) -> tuple[float, float]:
    c, axes, half = _panel_obb_arrays(panel)
    return _obb_interval(c, axes, half, unit_dir)


def _aligned_normal(joint: Joint, src_panel, dst_panel) -> np.ndarray | None:
    """Единичная нормаль контакта, направленная от ``src_panel`` к ``dst_panel``."""
    v = np.asarray(joint.drill_dir, dtype=float)
    nlen = float(np.linalg.norm(v))
    if nlen < 1e-9:
        return None
    v = v / nlen
    c_src = _panel_world_center(src_panel)
    c_dst = _panel_world_center(dst_panel)
    if float(np.dot(c_dst - c_src, v)) < 0.0:
        v = -v
    return v


def _build_through_partition_joint(
    shelf_a,
    shelf_b,
    partition,
    j_ap: Joint,
    j_bp: Joint,
) -> Joint | None:
    """Строит 3-панельный стык ``shelf_a | partition | shelf_b`` при контакте с противоположными пластями."""
    if shelf_a is None or shelf_b is None or partition is None:
        return None
    if shelf_a is shelf_b or shelf_a is partition or shelf_b is partition:
        return None

    n_ap = _aligned_normal(j_ap, shelf_a, partition)
    n_bp = _aligned_normal(j_bp, shelf_b, partition)
    if n_ap is None or n_bp is None:
        return None
    # Полки должны примыкать к ПРОТИВОПОЛОЖНЫМ пластям перегородки
    if float(np.dot(n_ap, n_bp)) > -0.95:
        return None

    drill_dir = n_ap.copy()  # из shelf_a → сквозь partition → в shelf_b
    dom_idx = int(np.argmax(np.abs(drill_dir)))
    drill_axis = ("X", "Y", "Z")[dom_idx]

    # Ось скольжения крепежа (вдоль общей линии контакта)
    sdir = np.asarray(j_ap.slide_dir, dtype=float)
    sdir = sdir - float(np.dot(sdir, drill_dir)) * drill_dir
    s_len = float(np.linalg.norm(sdir))
    if s_len < 1e-6:
        return None
    sdir = _orient_unit_positive(sdir / s_len)

    # Поперечная ось (вдоль толщины примыкающих полок)
    u_raw = _cross3(drill_dir, sdir)
    u_len = float(np.linalg.norm(u_raw))
    if u_len < 1e-6:
        return None
    sdir2 = _orient_unit_positive(u_raw / u_len)

    # 3-стороннее перекрытие вдоль линии скольжения
    at0, at1 = _panel_interval_along(shelf_a, sdir)
    bt0, bt1 = _panel_interval_along(shelf_b, sdir)
    pt0, pt1 = _panel_interval_along(partition, sdir)
    t_ab = _overlap_1d(at0, at1, bt0, bt1, min_len=2.0)
    if t_ab is None:
        return None
    t_all = _overlap_1d(t_ab[0], t_ab[1], pt0, pt1, min_len=2.0)
    if t_all is None:
        return None

    # Перекрытие толщин полок (полки должны лежать в общей полосе для сквозного штока)
    as0, as1 = _panel_interval_along(shelf_a, sdir2)
    bs0, bs1 = _panel_interval_along(shelf_b, sdir2)
    ps0, ps1 = _panel_interval_along(partition, sdir2)
    s_ab = _overlap_1d(as0, as1, bs0, bs1, min_len=4.0)
    if s_ab is None:
        return None
    s_all = _overlap_1d(s_ab[0], s_ab[1], ps0, ps1, min_len=4.0)
    if s_all is None:
        return None

    p_lo, p_hi = _panel_interval_along(partition, drill_dir)
    p_mid = 0.5 * (p_lo + p_hi)
    origin = p_mid * drill_dir

    return Joint(
        panel_a=shelf_a,
        panel_b=shelf_b,
        origin=origin,
        slide_dir=sdir,
        slide_dir2=sdir2,
        t_min=float(t_all[0]),
        t_max=float(t_all[1]),
        s_min=float(s_all[0]),
        s_max=float(s_all[1]),
        drill_dir=drill_dir,
        drill_axis=drill_axis,
        partition_panel=partition,
    )


def _is_edge_to_face_contact(edge_panel, face_panel, joint: Joint) -> bool:
    loc_e = _panel_local_drill_axis(edge_panel, joint.drill_dir, joint.drill_axis)
    loc_f = _panel_local_drill_axis(face_panel, joint.drill_dir, joint.drill_axis)
    return (not is_face_drilling(edge_panel, loc_e)) and is_face_drilling(face_panel, loc_f)


def find_double_minifix_joint(
    panel_a,
    panel_b,
    *,
    all_panels: list[Any] | None = None,
    partition_uid: str = "",
    tol: float = 3.0,
) -> Joint | None:
    """Находит стык для двухсторонней стяжки: торец-торец ИЛИ сквозь перегородку.

    Поддерживает три сценария выбора панелей пользователем и пересчёта из ``JointRecord``:
    1. Две панели соприкасаются торцами напрямую → стык торец-торец (``partition_panel=None``).
    2. Указаны полка и перегородка (Т-стык) → автоматически ищется ответная полка с обратной
       стороны перегородки среди ``all_panels`` (``partition_panel=перегородка``).
    3. Указаны две полки по разные стороны перегородки → ищется общая перегородка среди
       ``all_panels`` (приоритетно по ``partition_uid``, если задан).
    """
    if panel_a is None or panel_b is None or panel_a is panel_b:
        return None

    j_direct = find_joint(panel_a, panel_b, tol=tol)
    if j_direct is not None:
        loc_a = _panel_local_drill_axis(panel_a, j_direct.drill_dir, j_direct.drill_axis)
        loc_b = _panel_local_drill_axis(panel_b, j_direct.drill_dir, j_direct.drill_axis)
        a_face = is_face_drilling(panel_a, loc_a)
        b_face = is_face_drilling(panel_b, loc_b)

        # Режим 1: прямой стык торец-в-торец
        if (not a_face) and (not b_face):
            j_direct.partition_panel = None
            return j_direct

        # Режим 2: кликнули полку и перегородку (Т-стык) — ищем ответную полку с обратной стороны
        if a_face != b_face and all_panels:
            partition = panel_a if a_face else panel_b
            shelf_1 = panel_b if a_face else panel_a
            best_j: Joint | None = None
            best_len = -1.0
            for cand in all_panels:
                if cand is None or cand is partition or cand is shelf_1:
                    continue
                j_2p = find_joint(cand, partition, tol=tol)
                if j_2p is None or not _is_edge_to_face_contact(cand, partition, j_2p):
                    continue
                built = _build_through_partition_joint(shelf_1, cand, partition, j_direct, j_2p)
                if built is not None:
                    span = float(built.t_max - built.t_min)
                    if span > best_len:
                        best_len = span
                        best_j = built
            if best_j is not None:
                return best_j
        return None

    # Режим 3: две внешние панели по разные стороны от общей перегородки
    if not all_panels:
        return None

    candidates: list[Any] = []
    wanted_uid = str(partition_uid or "").strip()
    if wanted_uid:
        for p in all_panels:
            if p is not None and p is not panel_a and p is not panel_b:
                if str(getattr(p, "uid", "") or "") == wanted_uid:
                    candidates.append(p)
                    break
    for p in all_panels:
        if p is None or p is panel_a or p is panel_b or p in candidates:
            continue
        candidates.append(p)

    best_j = None
    best_len = -1.0
    for part in candidates:
        j_ap = find_joint(panel_a, part, tol=tol)
        if j_ap is None or not _is_edge_to_face_contact(panel_a, part, j_ap):
            continue
        j_bp = find_joint(panel_b, part, tol=tol)
        if j_bp is None or not _is_edge_to_face_contact(panel_b, part, j_bp):
            continue
        built = _build_through_partition_joint(panel_a, panel_b, part, j_ap, j_bp)
        if built is not None:
            if wanted_uid and str(getattr(part, "uid", "") or "") == wanted_uid:
                return built
            span = float(built.t_max - built.t_min)
            if span > best_len:
                best_len = span
                best_j = built
    return best_j


def resolve_double_minifix_dimensions(
    params: dict[str, Any],
    *,
    partition_thickness: float = 0.0,
) -> tuple[float, float]:
    """Вычисляет ``(edge_depth, cam_offset)`` (мм) для режима торец-торец или сквозь перегородку."""
    h_tot = _safe_pos(params, "h", 56.0)
    h2 = _safe_pos(params, "h2", 28.0)
    x_off = _safe_pos(params, "x", 34.0)
    a_span = _safe_pos(params, "a", 68.0)
    t_p = max(0.0, float(partition_thickness or 0.0))

    if t_p > 1e-3:
        edge_depth = (h_tot - t_p) * 0.5 if h_tot > t_p + 1.0 else h2
        cam_offset = (a_span - t_p) * 0.5 if a_span > t_p + 1.0 else x_off
    else:
        edge_depth = h2 if h2 > 1e-6 else h_tot * 0.5
        cam_offset = x_off if x_off > 1e-6 else a_span * 0.5
    return max(0.0, float(edge_depth)), max(0.0, float(cam_offset))


def _resolve_double_minifix_frame(
    joint: Joint,
    world_pt,
    *,
    cam_side: int = 0,
) -> dict[str, Any] | None:
    """Строит ортонормированный базис двухсторонней стяжки для ``joint``."""
    pa, pb = joint.panel_a, joint.panel_b
    if pa is None or pb is None:
        return None

    d_raw = np.asarray(joint.drill_dir, dtype=float)
    d_len = float(np.linalg.norm(d_raw))
    if d_len < 1e-9:
        return None
    d_dir = d_raw / d_len
    if float(np.dot(_panel_world_center(pb) - _panel_world_center(pa), d_dir)) < 0.0:
        d_dir = -d_dir

    s_raw = np.asarray(joint.slide_dir, dtype=float)
    s_raw = s_raw - float(np.dot(s_raw, d_dir)) * d_dir
    s_len = float(np.linalg.norm(s_raw))
    if s_len < 1e-9:
        return None
    s_dir = s_raw / s_len

    u_raw = np.asarray(joint.slide_dir2, dtype=float)
    u_raw = u_raw - float(np.dot(u_raw, d_dir)) * d_dir - float(np.dot(u_raw, s_dir)) * s_dir
    u_len = float(np.linalg.norm(u_raw))
    if u_len < 1e-6:
        u_raw = _cross3(d_dir, s_dir)
        u_len = float(np.linalg.norm(u_raw))
        if u_len < 1e-9:
            return None
    u_base = _orient_unit_positive(u_raw / u_len)

    # По умолчанию чашки ставятся со стороны -u_base (снизу горизонтальной полки); R меняет на +1
    side = 1 if int(cam_side or 0) > 0 else -1
    u_cam = float(side) * u_base

    return {
        "d_dir": d_dir,
        "s_dir": s_dir,
        "u_cam": u_cam,
        "cam_side": side,
        "pt": np.asarray(world_pt, dtype=float),
    }


def make_double_minifix_holes(
    joint: Joint,
    world_pt,
    params: dict[str, Any],
    *,
    cam_side: int | None = None,
    issues: list | None = None,
) -> tuple[list[tuple], list[tuple], list[tuple]]:
    """Строит комплект отверстий двухсторонней стяжки: ``(holes_a, holes_b, holes_partition)``.

    В режиме торец-торец (``joint.partition_panel is None``):
    - торцевые отверстия Ø``D``×``edge_depth`` в ``panel_a`` и ``panel_b`` на смещении ``Y``;
    - чашки эксцентриков Ø``D1``×``H1`` в ``panel_a`` и ``panel_b`` на отступе ``cam_offset``.
    В режиме сквозь перегородку (``joint.partition_panel is not None``) дополнительно сверлится
    сквозное отверстие Ø``D`` через всю толщину ``partition_panel``.
    """
    _ = issues
    if joint is None or world_pt is None or not isinstance(params, dict):
        return [], [], []

    eff_side = int(params.get("cam_side", 0) or 0) if cam_side is None else int(cam_side)
    frame = _resolve_double_minifix_frame(joint, world_pt, cam_side=eff_side)
    if frame is None:
        return [], [], []

    pa, pb = joint.panel_a, joint.panel_b
    pp = getattr(joint, "partition_panel", None)
    d_dir = frame["d_dir"]
    u_cam = frame["u_cam"]
    pt = frame["pt"]

    d_rod = _safe_pos(params, "d", 8.0)
    d_cam = _safe_pos(params, "d1", 15.0)
    h_cam = _safe_pos(params, "h1", 12.5)
    t_a = _panel_thickness(pa)
    t_b = _panel_thickness(pb)
    t_ref = 0.5 * (t_a + t_b)
    y_raw = _safe_pos(params, "y", 0.0)
    y_off = y_raw if y_raw > 1e-6 else 0.5 * t_ref

    # Смещаем ось штока от середины толщины к точному расстоянию Y от пласти со стороны чашки
    pt_rod = pt + (0.5 * t_ref - y_off) * u_cam

    t_part = 0.0
    p_lo = p_hi = 0.0
    if pp is not None:
        p_lo, p_hi = _panel_interval_along(pp, d_dir)
        t_part = max(0.0, float(p_hi - p_lo))
    edge_depth, cam_offset = resolve_double_minifix_dimensions(params, partition_thickness=t_part)

    _, a_hi = _panel_interval_along(pa, d_dir)
    b_lo, _ = _panel_interval_along(pb, d_dir)
    p_d = float(np.dot(pt_rod, d_dir))
    edge_pt_a = pt_rod + (a_hi - p_d) * d_dir
    edge_pt_b = pt_rod + (b_lo - p_d) * d_dir

    holes_a: list[tuple] = []
    holes_b: list[tuple] = []
    holes_p: list[tuple] = []

    if d_rod > 1e-6 and edge_depth > 1e-6:
        ha_edge = _make_blind_face_hole(pa, edge_pt_a, -d_dir, d_rod, edge_depth)
        if ha_edge is not None:
            holes_a.append(ha_edge)
        hb_edge = _make_blind_face_hole(pb, edge_pt_b, d_dir, d_rod, edge_depth)
        if hb_edge is not None:
            holes_b.append(hb_edge)

    if d_cam > 1e-6 and h_cam > 1e-6 and cam_offset > 1e-6:
        cam_surf_a = (edge_pt_a - cam_offset * d_dir) + y_off * u_cam
        ha_cam = _make_blind_face_hole(pa, cam_surf_a, -u_cam, d_cam, h_cam)
        if ha_cam is not None:
            holes_a.append(ha_cam)
        cam_surf_b = (edge_pt_b + cam_offset * d_dir) + y_off * u_cam
        hb_cam = _make_blind_face_hole(pb, cam_surf_b, -u_cam, d_cam, h_cam)
        if hb_cam is not None:
            holes_b.append(hb_cam)

    if pp is not None and d_rod > 1e-6 and t_part > 1e-3:
        part_entry = pt_rod + (p_lo - p_d) * d_dir
        hp_thru = _make_blind_face_hole(pp, part_entry, d_dir, d_rod, t_part)
        if hp_thru is not None:
            holes_p.append(hp_thru)

    return holes_a, holes_b, holes_p


def build_double_minifix_preview_cylinders(
    joint: Joint,
    world_pt,
    params: dict[str, Any],
    *,
    cam_side: int | None = None,
) -> list[dict[str, Any]]:
    """Строит 3D-цилиндры превью двухсторонней стяжки (шток в торцах/перегородке и две чашки)."""
    if joint is None or world_pt is None or not isinstance(params, dict):
        return []
    holes_a, holes_b, holes_p = make_double_minifix_holes(
        joint,
        world_pt,
        params,
        cam_side=cam_side,
    )
    pp = getattr(joint, "partition_panel", None)
    d_cam = _safe_pos(params, "d1", 15.0)

    def _part_for(panel, h: tuple) -> str:
        if d_cam > 1e-6 and abs(float(h[3]) * 2.0 - d_cam) <= 0.25 and is_face_drilling(panel, str(h[5])):
            return "cam"
        return "double_rod"

    out: list[dict[str, Any]] = []
    for h in holes_a:
        out.append(_hole_local_to_world_cylinder(joint.panel_a, h, _part_for(joint.panel_a, h)))
    for h in holes_b:
        out.append(_hole_local_to_world_cylinder(joint.panel_b, h, _part_for(joint.panel_b, h)))
    if pp is not None:
        for h in holes_p:
            out.append(_hole_local_to_world_cylinder(pp, h, "double_rod"))
    return out
