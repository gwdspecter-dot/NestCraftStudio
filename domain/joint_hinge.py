"""Геометрия, присадка, превью и ассоциативная привязка мебельных петель (90° и 180°)."""

from __future__ import annotations

import logging
import math
from typing import Any
import numpy as np

from domain.joint_geom import (
    HingeFrame,
    Joint,
    _cross3,
    _hole_local_to_world_cylinder,
    _obb_interval,
    _orient_unit_positive,
    _overlap_1d,
    _panel_obb_arrays,
    _panel_thin_axis_index,
    _world_drill_to_local_face,
)

_log = logging.getLogger(__name__)


def _name_score_facade(panel) -> int:
    low = str(getattr(panel, "name", "") or "").lower()
    if any(k in low for k in ("фасад", "двер", "facade", "door")):
        return 10
    if any(k in low for k in ("фальш", "боков", "стойк", "стенк", "side", "false")):
        return -5
    return 0


def _name_score_body(panel) -> int:
    low = str(getattr(panel, "name", "") or "").lower()
    if any(k in low for k in ("фальш", "боков", "стойк", "стенк", "side", "false", "корп")):
        return 6
    if any(k in low for k in ("фасад", "двер", "facade", "door")):
        return -5
    return 0


def find_hinge_joint(
    panel_a,
    panel_b,
    *,
    tol: float = 6.0,
    facade_side: str = "auto",
) -> Joint | None:
    """Находит стык мебельной петли между двумя панелями (90° обычная или 180° терминальная).

    Поддерживает:
    - 90° обычную петлю (накладной, полунакладной и вкладной фасад с зазором до ``tol`` мм);
    - 180° терминальную петлю (компланарные фальш-панель и фасад с зазором по ребру до ``tol`` мм);
    - повёрнутые панели через OBB;
    - явный выбор стороны фасада ``facade_side`` (``"auto"`` | ``"a"`` | ``"b"``).
    """
    if panel_a is None or panel_b is None or panel_a is panel_b:
        return None
    tol_f = max(0.5, float(tol))
    req_side = str(facade_side or "auto").lower().strip()
    if req_side not in ("auto", "a", "b"):
        req_side = "auto"

    ca, ua, ha = _panel_obb_arrays(panel_a)
    cb, ub, hb = _panel_obb_arrays(panel_b)
    ta_i = _panel_thin_axis_index(panel_a)
    tb_i = _panel_thin_axis_index(panel_b)
    na = ua[ta_i] / max(float(np.linalg.norm(ua[ta_i])), 1e-12)
    nb = ub[tb_i] / max(float(np.linalg.norm(ub[tb_i])), 1e-12)
    dot_n = abs(float(np.dot(na, nb)))

    # ── Режим 90°: перпендикулярные панели (фасад ↔ боковина / полка) ─────────
    if dot_n < 0.25:
        slide = _orient_unit_positive(_cross3(na, nb))
        a_s0, a_s1 = _obb_interval(ca, ua, ha, slide)
        b_s0, b_s1 = _obb_interval(cb, ub, hb, slide)
        o_slide = _overlap_1d(a_s0, a_s1, b_s0, b_s1, min_len=5.0)
        if o_slide is None:
            return None

        candidates = []
        if req_side in ("auto", "b"):
            candidates.append(("b", panel_a, ca, ua, ha, na, panel_b, cb, ub, hb, nb))
        if req_side in ("auto", "a"):
            candidates.append(("a", panel_b, cb, ub, hb, nb, panel_a, ca, ua, ha, na))

        best_score = -1e9
        best_joint: Joint | None = None
        for side_code, body, c_b, u_b, h_b, n_b, fac, c_f, u_f, h_f, n_f in candidates:
            # Ортонормируем n_f относительно n_b для точных проекций
            n_b_u = n_b / max(float(np.linalg.norm(n_b)), 1e-12)
            n_f_proj = n_f - float(np.dot(n_f, n_b_u)) * n_b_u
            n_f_norm = float(np.linalg.norm(n_f_proj))
            if n_f_norm < 0.5:
                continue
            n_f_u = n_f_proj / n_f_norm

            b_nb0, b_nb1 = _obb_interval(c_b, u_b, h_b, n_b_u)
            f_nb0, f_nb1 = _obb_interval(c_f, u_f, h_f, n_b_u)
            b_nf0, b_nf1 = _obb_interval(c_b, u_b, h_b, n_f_u)
            f_nf0, f_nf1 = _obb_interval(c_f, u_f, h_f, n_f_u)

            body_thick = b_nb1 - b_nb0
            fac_thick = f_nf1 - f_nf0
            fac_width = f_nb1 - f_nb0
            body_depth = b_nf1 - b_nf0

            if fac_width <= body_thick + 5.0 or body_depth <= fac_thick + 5.0:
                continue

            gap_nb = max(0.0, f_nb0 - b_nb1, b_nb0 - f_nb1)
            gap_nf = max(0.0, f_nf0 - b_nf1, b_nf0 - f_nf1)
            if gap_nb > tol_f or gap_nf > tol_f:
                continue

            # Передний край боковины вдоль n_f_u и внутренняя пласть фасада
            fc_nf = 0.5 * (f_nf0 + f_nf1)
            bc_nf = 0.5 * (b_nf0 + b_nf1)
            if fc_nf >= bc_nf:
                body_front_nf = b_nf1
                body_inward_dir = -n_f_u
                fac_inner_nf = f_nf0
                fac_drill_dir = n_f_u
                # Фасад должен быть вблизи переднего края боковины (накладной или вкладной)
                is_overlay_nf = f_nf0 >= b_nf1 - tol_f
                is_inset_nf = (f_nf1 <= b_nf1 + tol_f) and (f_nf0 >= b_nf1 - fac_thick - tol_f * 2.0)
            else:
                body_front_nf = b_nf0
                body_inward_dir = n_f_u
                fac_inner_nf = f_nf1
                fac_drill_dir = -n_f_u
                is_overlay_nf = f_nf1 <= b_nf0 + tol_f
                is_inset_nf = (f_nf0 >= b_nf0 - tol_f) and (f_nf1 <= b_nf0 + fac_thick + tol_f * 2.0)

            if not (is_overlay_nf or is_inset_nf):
                continue

            # Петельный край фасада и внутренняя пласть боковины вдоль n_b_u
            fc_nb = 0.5 * (f_nb0 + f_nb1)
            bc_nb = 0.5 * (b_nb0 + b_nb1)
            if fc_nb >= bc_nb:
                fac_inward_dir = n_b_u
                fac_hinge_nb = f_nb0
                body_inner_nb = b_nb1
                body_drill_dir = -n_b_u
                if fac_hinge_nb < b_nb0 - tol_f or fac_hinge_nb > b_nb1 + tol_f:
                    continue
            else:
                fac_inward_dir = -n_b_u
                fac_hinge_nb = f_nb1
                body_inner_nb = b_nb0
                body_drill_dir = n_b_u
                if fac_hinge_nb > b_nb1 + tol_f or fac_hinge_nb < b_nb0 - tol_f:
                    continue

            ov_nb = min(b_nb1, f_nb1) - max(b_nb0, f_nb0)
            ov_nf = min(b_nf1, f_nf1) - max(b_nf0, f_nf0)
            score = 0.0
            if is_overlay_nf and ov_nb > 0.5 and ov_nf <= tol_f:
                score += 100.0
            elif is_inset_nf and ov_nf >= fac_thick * 0.5 and ov_nb <= tol_f:
                score += 80.0
            else:
                score += 40.0
            score += float(_name_score_facade(fac) + _name_score_body(body))
            if side_code == "b":
                score += 1.0

            if score > best_score:
                best_score = score
                t0, t1 = float(o_slide[0]), float(o_slide[1])
                # Для накладного/полунакладного фасада X1/X2/X3 отсчитываются от переднего торца боковины,
                # для вкладного — от внутренней плоскости фасада вглубь боковины (X + толщина фасада).
                body_ref_nf = fac_inner_nf if (is_inset_nf and not is_overlay_nf) else body_front_nf
                origin = t0 * slide + body_inner_nb * n_b_u + body_ref_nf * n_f_u
                fac_edge_orig = t0 * slide + fac_hinge_nb * n_b_u + fac_inner_nf * n_f_u
                body_edge_orig = t0 * slide + body_inner_nb * n_b_u + body_ref_nf * n_f_u
                dom_idx = int(np.argmax(np.abs(fac_drill_dir)))
                dom_axis = ("X", "Y", "Z")[dom_idx]
                h_frame = HingeFrame(
                    mode="90",
                    facade_side=side_code,
                    facade_face=_world_drill_to_local_face(fac, fac_drill_dir),
                    body_face=_world_drill_to_local_face(body, body_drill_dir),
                    facade_inward_dir=fac_inward_dir.copy(),
                    body_inward_dir=body_inward_dir.copy(),
                    facade_drill_dir=fac_drill_dir.copy(),
                    body_drill_dir=body_drill_dir.copy(),
                    facade_edge_origin=fac_edge_orig,
                    body_edge_origin=body_edge_orig,
                    gap_mm=float(max(gap_nb, gap_nf)),
                    facade_panel=fac,
                    body_panel=body,
                )
                best_joint = Joint(
                    panel_a=panel_a,
                    panel_b=panel_b,
                    origin=origin,
                    slide_dir=slide.copy(),
                    slide_dir2=n_b_u.copy(),
                    t_min=0.0,
                    t_max=t1 - t0,
                    s_min=-0.5 * float(body_thick),
                    s_max=0.5 * float(body_thick),
                    drill_dir=fac_drill_dir.copy(),
                    drill_axis=dom_axis,
                    hinge_frame=h_frame,
                )
        return best_joint

    # ── Режим 180°: компланарные панели (фальш-панель ↔ фасад) ────────────────
    if dot_n > 0.92:
        n_plane = _orient_unit_positive(na)
        a_n0, a_n1 = _obb_interval(ca, ua, ha, n_plane)
        b_n0, b_n1 = _obb_interval(cb, ub, hb, n_plane)
        # Панели должны лежать в одной плоскости (внутренняя или внешняя пласти в пределах tol)
        if abs(a_n0 - b_n0) > tol_f and abs(a_n1 - b_n1) > tol_f:
            return None
        if min(a_n1, b_n1) - max(a_n0, b_n0) < 2.0:
            return None

        in_plane_axes = [ua[i] for i in range(3) if i != ta_i]
        e1 = in_plane_axes[0] / max(float(np.linalg.norm(in_plane_axes[0])), 1e-12)
        e2 = in_plane_axes[1] / max(float(np.linalg.norm(in_plane_axes[1])), 1e-12)

        a1_0, a1_1 = _obb_interval(ca, ua, ha, e1)
        b1_0, b1_1 = _obb_interval(cb, ub, hb, e1)
        a2_0, a2_1 = _obb_interval(ca, ua, ha, e2)
        b2_0, b2_1 = _obb_interval(cb, ub, hb, e2)

        gap1 = max(0.0, b1_0 - a1_1, a1_0 - b1_1)
        gap2 = max(0.0, b2_0 - a2_1, a2_0 - b2_1)
        ov1 = min(a1_1, b1_1) - max(a1_0, b1_0)
        ov2 = min(a2_1, b2_1) - max(a2_0, b2_0)

        sep_dir: np.ndarray | None = None
        slide_180: np.ndarray | None = None
        o_slide_180: tuple[float, float] | None = None
        if gap1 <= tol_f and ov1 <= 0.5 and ov2 >= 5.0:
            sep_dir = e1
            slide_180 = _orient_unit_positive(e2)
            o_slide_180 = _overlap_1d(
                *_obb_interval(ca, ua, ha, slide_180),
                *_obb_interval(cb, ub, hb, slide_180),
                min_len=5.0,
            )
        elif gap2 <= tol_f and ov2 <= 0.5 and ov1 >= 5.0:
            sep_dir = e2
            slide_180 = _orient_unit_positive(e1)
            o_slide_180 = _overlap_1d(
                *_obb_interval(ca, ua, ha, slide_180),
                *_obb_interval(cb, ub, hb, slide_180),
                min_len=5.0,
            )
        else:
            return None

        if o_slide_180 is None or sep_dir is None or slide_180 is None:
            return None

        # Определяем, какая панель фасад (чашка), а какая фальш-панель (ответная планка)
        if req_side == "a":
            side_code = "a"
        elif req_side == "b":
            side_code = "b"
        else:
            score_b = _name_score_facade(panel_b) + _name_score_body(panel_a)
            score_a = _name_score_facade(panel_a) + _name_score_body(panel_b)
            if score_a != score_b:
                side_code = "a" if score_a > score_b else "b"
            else:
                # Фальш-панель обычно уже фасада по оси разделения; при равенстве — вторая панель фасад
                as0, as1 = _obb_interval(ca, ua, ha, sep_dir)
                bs0, bs1 = _obb_interval(cb, ub, hb, sep_dir)
                wa_sep = as1 - as0
                wb_sep = bs1 - bs0
                if abs(wa_sep - wb_sep) > 10.0:
                    side_code = "a" if wa_sep > wb_sep else "b"
                else:
                    side_code = "b"

        if side_code == "b":
            body, c_b, u_b, h_b = panel_a, ca, ua, ha
            fac, c_f, u_f, h_f = panel_b, cb, ub, hb
        else:
            body, c_b, u_b, h_b = panel_b, cb, ub, hb
            fac, c_f, u_f, h_f = panel_a, ca, ua, ha

        b_sep0, b_sep1 = _obb_interval(c_b, u_b, h_b, sep_dir)
        f_sep0, f_sep1 = _obb_interval(c_f, u_f, h_f, sep_dir)
        if 0.5 * (f_sep0 + f_sep1) >= 0.5 * (b_sep0 + b_sep1):
            fac_inward_dir = sep_dir.copy()
            body_inward_dir = -sep_dir.copy()
            body_edge_sep = b_sep1
            fac_edge_sep = f_sep0
            gap_mm = max(0.0, f_sep0 - b_sep1)
        else:
            fac_inward_dir = -sep_dir.copy()
            body_inward_dir = sep_dir.copy()
            body_edge_sep = b_sep0
            fac_edge_sep = f_sep1
            gap_mm = max(0.0, b_sep0 - f_sep1)

        # Внутренняя пласть (для фронтального фасада по Z это грань -Z -> сверление в +n_plane)
        b_pn0, b_pn1 = _obb_interval(c_b, u_b, h_b, n_plane)
        f_pn0, f_pn1 = _obb_interval(c_f, u_f, h_f, n_plane)
        body_thick = b_pn1 - b_pn0
        drill_dir = n_plane.copy()
        body_inner_n = b_pn0
        fac_inner_n = f_pn0

        t0, t1 = float(o_slide_180[0]), float(o_slide_180[1])
        origin = t0 * slide_180 + 0.5 * (body_edge_sep + fac_edge_sep) * sep_dir + 0.5 * (body_inner_n + fac_inner_n) * n_plane
        fac_edge_orig = t0 * slide_180 + fac_edge_sep * sep_dir + fac_inner_n * n_plane
        body_edge_orig = t0 * slide_180 + body_edge_sep * sep_dir + body_inner_n * n_plane
        dom_idx = int(np.argmax(np.abs(drill_dir)))
        dom_axis = ("X", "Y", "Z")[dom_idx]
        h_frame = HingeFrame(
            mode="180",
            facade_side=side_code,
            facade_face=_world_drill_to_local_face(fac, drill_dir),
            body_face=_world_drill_to_local_face(body, drill_dir),
            facade_inward_dir=fac_inward_dir,
            body_inward_dir=body_inward_dir,
            facade_drill_dir=drill_dir.copy(),
            body_drill_dir=drill_dir.copy(),
            facade_edge_origin=fac_edge_orig,
            body_edge_origin=body_edge_orig,
            gap_mm=float(gap_mm),
            facade_panel=fac,
            body_panel=body,
        )
        return Joint(
            panel_a=panel_a,
            panel_b=panel_b,
            origin=origin,
            slide_dir=slide_180.copy(),
            slide_dir2=n_plane.copy(),
            t_min=0.0,
            t_max=t1 - t0,
            s_min=-0.5 * float(body_thick),
            s_max=0.5 * float(body_thick),
            drill_dir=drill_dir,
            drill_axis=dom_axis,
            hinge_frame=h_frame,
        )

    return None


def _make_blind_face_hole(
    panel,
    world_surface_pt: np.ndarray,
    drill_dir_world: np.ndarray,
    diameter: float,
    depth: float,
) -> tuple | None:
    """Строит глухое отверстие в пласть детали от точки на её внутренней грани (мм)."""
    dia = float(diameter or 0.0)
    dep = float(depth or 0.0)
    if dia <= 1e-6 or dep <= 1e-6:
        return None

    pt = np.asarray(world_surface_pt, dtype=float)
    dvec = np.asarray(drill_dir_world, dtype=float)
    has_rot = hasattr(panel, "has_rotation") and panel.has_rotation()
    if has_rot and hasattr(panel, "world_to_local") and hasattr(panel, "unrotate_vector"):
        lx, ly, lz = panel.world_to_local(float(pt[0]), float(pt[1]), float(pt[2]))
        dlx, dly, dlz = panel.unrotate_vector(float(dvec[0]), float(dvec[1]), float(dvec[2]))
    else:
        lx = float(pt[0] - panel.x)
        ly = float(pt[1] - panel.y)
        lz = float(pt[2] - panel.z)
        dlx, dly, dlz = float(dvec[0]), float(dvec[1]), float(dvec[2])

    d_comp = (dlx, dly, dlz)
    ax_idx = int(np.argmax([abs(dlx), abs(dly), abs(dlz)]))
    loc_axis = ("X", "Y", "Z")[ax_idx]
    dims = {"X": float(panel.width), "Y": float(panel.height), "Z": float(panel.depth)}
    actual_depth = min(dep, max(0.5, dims[loc_axis]))
    radius = dia * 0.5

    coords = {"X": float(lx), "Y": float(ly), "Z": float(lz)}
    if d_comp[ax_idx] >= 0.0:
        coords[loc_axis] = 0.0
    else:
        coords[loc_axis] = max(0.0, dims[loc_axis] - actual_depth)

    # Проверяем попадание центра в габарит детали по двум поперечным осям без искажения точных Y/X1/X2/X3
    for ax in ("X", "Y", "Z"):
        if ax == loc_axis:
            continue
        span = dims[ax]
        if coords[ax] < -1.0 or coords[ax] > span + 1.0:
            return None
        coords[ax] = float(np.clip(coords[ax], 0.5, max(0.5, span - 0.5)))

    return (
        coords["X"],
        coords["Y"],
        coords["Z"],
        float(radius),
        float(actual_depth),
        loc_axis,
    )


def make_hinge_holes(
    joint: Joint,
    world_pt,
    hinge_params: dict[str, Any],
    *,
    issues: list | None = None,
) -> tuple[list[tuple], list[tuple]]:
    """Строит полный комплект отверстий мебельной петли (90° обычной или 180° терминальной).

    Возвращает ``(holes_a, holes_b)`` — списки локальных кортежей ``(lx, ly, lz, radius, depth, axis)``.
    Отверстия с нулевым диаметром или глубиной автоматически пропускаются.
    """
    _ = issues  # зарезервировано для диагностики совместимости толщины
    if joint is None or world_pt is None or not isinstance(hinge_params, dict):
        return [], []
    hf: HingeFrame | None = getattr(joint, "hinge_frame", None)
    if hf is None:
        return [], []

    def _p(key: str) -> float:
        try:
            v = float(hinge_params.get(key, 0.0) or 0.0)
            return max(0.0, v) if math.isfinite(v) else 0.0
        except (TypeError, ValueError):
            return 0.0

    d_cup, h_cup, y_cup = _p("d"), _p("h"), _p("y")
    d1, h1, y1, a1 = _p("d1"), _p("h1"), _p("y1"), _p("a1")
    d2, h2, a2 = _p("d2"), _p("h2"), _p("a2")
    x1, x2, x3 = _p("x1"), _p("x2"), _p("x3")
    d3, h3 = _p("d3"), _p("h3")

    pt = np.asarray(world_pt, dtype=float)
    sdir = np.asarray(joint.slide_dir, dtype=float)
    t_val = float(np.dot(pt - np.asarray(joint.origin, dtype=float), sdir))

    fac_panel = joint.panel_b if hf.facade_side == "b" else joint.panel_a
    body_panel = joint.panel_a if hf.facade_side == "b" else joint.panel_b

    fac_holes: list[tuple] = []
    body_holes: list[tuple] = []

    # В режиме 180° размер Y отсчитывается от края фальш-панели через зазор;
    # в режиме 90° — от собственного петельного края фасада.
    if hf.mode == "180":
        eff_y = max(0.0, y_cup - float(hf.gap_mm))
    else:
        eff_y = y_cup

    fac_base = hf.facade_edge_origin + t_val * sdir
    body_base = hf.body_edge_origin + t_val * sdir

    # 1. Чашка на фасаде: ØD × H на расстоянии Y
    if d_cup > 1e-6 and h_cup > 1e-6:
        cup_pt = fac_base + eff_y * hf.facade_inward_dir
        h_raw = _make_blind_face_hole(fac_panel, cup_pt, hf.facade_drill_dir, d_cup, h_cup)
        if h_raw is not None:
            fac_holes.append(h_raw)

    # 2. Винты фланца чашки на фасаде: 2 × ØD1 × H1 на (Y + Y1, ±A1/2)
    if d1 > 1e-6 and h1 > 1e-6:
        screw_depth_y = eff_y + y1
        t_offsets = (-0.5 * a1, 0.5 * a1) if a1 > 1e-6 else (0.0,)
        for dt in t_offsets:
            sp = fac_base + screw_depth_y * hf.facade_inward_dir + dt * sdir
            h_raw = _make_blind_face_hole(fac_panel, sp, hf.facade_drill_dir, d1, h1)
            if h_raw is not None:
                fac_holes.append(h_raw)

    # 3. Отверстия ответной планки на боковине / фальш-панели: ØD2 × H2 на X1, X2 (±A2/2), X3
    if d2 > 1e-6 and h2 > 1e-6:
        if x1 > 1e-6:
            p_x1 = body_base + x1 * hf.body_inward_dir
            h_raw = _make_blind_face_hole(body_panel, p_x1, hf.body_drill_dir, d2, h2)
            if h_raw is not None:
                body_holes.append(h_raw)
        if x2 > 1e-6:
            if a2 > 1e-6:
                for dt in (-0.5 * a2, 0.5 * a2):
                    p_x2 = body_base + x2 * hf.body_inward_dir + dt * sdir
                    h_raw = _make_blind_face_hole(body_panel, p_x2, hf.body_drill_dir, d2, h2)
                    if h_raw is not None:
                        body_holes.append(h_raw)
            elif not (d3 > 1e-6 and h3 > 1e-6):
                p_x2 = body_base + x2 * hf.body_inward_dir
                h_raw = _make_blind_face_hole(body_panel, p_x2, hf.body_drill_dir, d2, h2)
                if h_raw is not None:
                    body_holes.append(h_raw)
        if x3 > 1e-6:
            p_x3 = body_base + x3 * hf.body_inward_dir
            h_raw = _make_blind_face_hole(body_panel, p_x3, hf.body_drill_dir, d2, h2)
            if h_raw is not None:
                body_holes.append(h_raw)

    # 4. Центральное отверстие ответной планки: ØD3 × H3 на X2
    if d3 > 1e-6 and h3 > 1e-6 and x2 > 1e-6:
        p_c = body_base + x2 * hf.body_inward_dir
        h_raw = _make_blind_face_hole(body_panel, p_c, hf.body_drill_dir, d3, h3)
        if h_raw is not None:
            body_holes.append(h_raw)

    if hf.facade_side == "b":
        return body_holes, fac_holes
    return fac_holes, body_holes


def build_hinge_preview_cylinders(
    joint: Joint,
    world_pt,
    hinge_params: dict[str, Any],
) -> list[dict[str, Any]]:
    """Строит 3D-цилиндры превью всех отверстий мебельной петли (чашка, винты, планка)."""
    if joint is None or world_pt is None or not isinstance(hinge_params, dict):
        return []
    hf: HingeFrame | None = getattr(joint, "hinge_frame", None)
    if hf is None:
        return []
    holes_a, holes_b = make_hinge_holes(joint, world_pt, hinge_params)
    cup_r = float(hinge_params.get("d", 0.0) or 0.0) * 0.5
    out: list[dict[str, Any]] = []
    for side, panel, hlist in (("a", joint.panel_a, holes_a), ("b", joint.panel_b, holes_b)):
        is_fac = side == hf.facade_side
        for h in hlist:
            if is_fac:
                part = "cup" if (cup_r > 1e-6 and abs(float(h[3]) - cup_r) < 0.25) else "cup_screw"
            else:
                part = "plate"
            out.append(_hole_local_to_world_cylinder(panel, h, part))
    return out


def capture_hinge_assoc(joint: Joint) -> dict[str, Any]:
    """Сохраняет ассоциативный снимок опорных граней фасада и боковины/фальш-панели."""
    hf: HingeFrame | None = getattr(joint, "hinge_frame", None)
    if hf is None:
        return {}
    from domain.assoc import capture_face_hint

    fac_panel = joint.panel_b if hf.facade_side == "b" else joint.panel_a
    body_panel = joint.panel_a if hf.facade_side == "b" else joint.panel_b
    return {
        "mode": str(hf.mode),
        "facade_side": str(hf.facade_side),
        "facade_face": str(hf.facade_face),
        "body_face": str(hf.body_face),
        "facade_hint": capture_face_hint(fac_panel, hf.facade_face),
        "body_hint": capture_face_hint(body_panel, hf.body_face),
    }


def check_hinge_assoc_drift(
    joint: Joint | None,
    record: Any,
    *,
    normal_cos_tol: float = 0.96,
) -> str | None:
    """Проверяет дрейф опорных граней петли относительно сохранённой ассоциации.

    Возвращает текст предупреждения на русском при повороте/смене опорной грани или ``None``.
    """
    if joint is None or record is None:
        return None
    params = record.params if isinstance(record.params, dict) else {}
    assoc = params.get("hinge_assoc")
    hf: HingeFrame | None = getattr(joint, "hinge_frame", None)
    if not isinstance(assoc, dict) or hf is None:
        return None

    from domain.assoc import panel_face_frame

    fac_panel = joint.panel_b if hf.facade_side == "b" else joint.panel_a
    body_panel = joint.panel_a if hf.facade_side == "b" else joint.panel_b

    for role_label, panel, cur_face, key_face, key_hint in (
        ("фасада", fac_panel, hf.facade_face, "facade_face", "facade_hint"),
        ("боковины/фальш-панели", body_panel, hf.body_face, "body_face", "body_hint"),
    ):
        saved_face = str(assoc.get(key_face) or "")
        saved_hint = assoc.get(key_hint)
        if saved_face and cur_face and saved_face != cur_face:
            return (
                f"Опорная грань {role_label} «{getattr(panel, 'name', '')}» изменилась "
                f"({saved_face} → {cur_face})"
            )
        if isinstance(saved_hint, dict) and isinstance(saved_hint.get("normal"), (list, tuple)):
            try:
                old_n = np.asarray(saved_hint["normal"], dtype=float)
                old_len = float(np.linalg.norm(old_n))
                if old_len > 1e-6:
                    old_n = old_n / old_len
                    _o, cur_n, _u, _v = panel_face_frame(panel, cur_face)
                    if float(np.dot(old_n, cur_n)) < float(normal_cos_tol):
                        return (
                            f"Опорная грань {role_label} «{getattr(panel, 'name', '')}» "
                            f"повернулась относительно сохранённой привязки петли"
                        )
            except Exception as exc:  # noqa: BLE001 — диагностика assoc
                _log.debug("check_hinge_assoc_drift check failed: %s", exc)
    return None
