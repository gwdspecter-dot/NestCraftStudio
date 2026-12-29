"""Чистая 2D/3D-геометрия обработок панели: привязка к граням, интерактивное построение и проверки.

Слой ``domain/`` — без Qt и без OpenCASCADE. Работает с любыми ориентациями
``thickness_axis`` (0/1/2) и произвольными поворотами панели ``(rx, ry, rz)``.
"""

from __future__ import annotations

import math
from typing import Any

from domain.formula import eval_math_expression
from models.panel_core import parse_hole_axis
from models.panel_modifiers import (
    CORNER_KEYS,
    FACE_KEYS,
    PanelModifier,
    default_plate_face,
    face_axes,
    groove_modifier_local_box,
    panel_plane_axes,
)

# Минимальная толщина перемычки от стенки отверстия до стенки выреза/скоса, мм
MIN_HOLE_TO_MODIFIER_WALL_MM = 4.0
# Минимальный рекомендуемый радиус скругления для толстой кромки (>= 1.5 мм), мм
MIN_THICK_EDGE_FILLET_RADIUS_MM = 25.0


def panel_dims_tuple(panel: Any) -> tuple[float, float, float]:
    return (
        float(getattr(panel, "width", 0.0)),
        float(getattr(panel, "height", 0.0)),
        float(getattr(panel, "depth", 0.0)),
    )


def panel_thickness_axis(panel: Any) -> int:
    tax = getattr(panel, "thickness_axis", None)
    if tax is not None:
        return int(tax) % 3
    dims = panel_dims_tuple(panel)
    return int(min(range(3), key=lambda i: dims[i]))


def is_plate_face(panel: Any, face: str) -> bool:
    """True, если грань ``face`` является пластью панели (перпендикулярна ``thickness_axis``)."""
    _, _, n_ax, _ = face_axes(face)
    return n_ax == panel_thickness_axis(panel)


def face_spans(panel: Any, face: str) -> tuple[float, float, float]:
    """Возвращает ``(u_span, v_span, n_span)`` выбранной грани панели в мм."""
    dims = panel_dims_tuple(panel)
    u_ax, v_ax, n_ax, _ = face_axes(face)
    return dims[u_ax], dims[v_ax], dims[n_ax]


def uv_to_local_point(
    panel: Any,
    face: str,
    u: float,
    v: float,
    depth_into: float = 0.0,
) -> tuple[float, float, float]:
    """Переводит ``(u, v)`` на грани ``face`` (с углублением ``depth_into`` внутрь) в локальный 3D."""
    dims = panel_dims_tuple(panel)
    u_ax, v_ax, n_ax, sign = face_axes(face)
    n_span = dims[n_ax]
    n_val = (n_span - float(depth_into)) if sign > 0 else float(depth_into)
    pt = [0.0, 0.0, 0.0]
    pt[u_ax] = float(u)
    pt[v_ax] = float(v)
    pt[n_ax] = n_val
    return (pt[0], pt[1], pt[2])


def local_point_to_face_uv(
    panel: Any,
    face: str,
    lx: float,
    ly: float,
    lz: float,
) -> tuple[float, float]:
    """Проецирует локальную точку панели ``(lx, ly, lz)`` на 2D-координаты ``(u, v)`` грани ``face``."""
    u_ax, v_ax, _n_ax, _sign = face_axes(face)
    coords = (float(lx), float(ly), float(lz))
    return coords[u_ax], coords[v_ax]


def pick_panel_face_by_ray(
    panel: Any,
    ray_origin: tuple[float, float, float],
    ray_dir: tuple[float, float, float],
) -> tuple[str, float, tuple[float, float, float], tuple[float, float]] | None:
    """Пересекает мировой луч с OBB панели и возвращает ``(face, t, local_pt, (u, v))``."""
    # Переводим луч в локальные координаты панели (учитывая rx/ry/rz)
    if hasattr(panel, "world_to_local") and hasattr(panel, "unrotate_vector"):
        ox, oy, oz = panel.world_to_local(ray_origin[0], ray_origin[1], ray_origin[2])
        dx, dy, dz = panel.unrotate_vector(ray_dir[0], ray_dir[1], ray_dir[2])
    else:
        ox = float(ray_origin[0]) - float(panel.x)
        oy = float(ray_origin[1]) - float(panel.y)
        oz = float(ray_origin[2]) - float(panel.z)
        dx, dy, dz = float(ray_dir[0]), float(ray_dir[1]), float(ray_dir[2])

    w, h, d = panel_dims_tuple(panel)
    bmin = (0.0, 0.0, 0.0)
    bmax = (w, h, d)
    orig = (ox, oy, oz)
    dvec = (dx, dy, dz)

    tmin = -1e18
    tmax = 1e18
    hit_axis = -1
    hit_sign = 1
    for ax in range(3):
        dv = dvec[ax]
        if abs(dv) < 1e-12:
            if orig[ax] < bmin[ax] or orig[ax] > bmax[ax]:
                return None
            continue
        t1 = (bmin[ax] - orig[ax]) / dv
        t2 = (bmax[ax] - orig[ax]) / dv
        s1, s2 = -1, 1
        if t1 > t2:
            t1, t2 = t2, t1
            s1, s2 = s2, s1
        if t1 > tmin:
            tmin = t1
            hit_axis = ax
            hit_sign = s1
        if t2 < tmax:
            tmax = t2
        if tmin > tmax:
            return None

    if tmax < 0.0 or hit_axis < 0:
        return None
    t_hit = tmin if tmin >= 0.0 else tmax
    lx = max(0.0, min(w, ox + dx * t_hit))
    ly = max(0.0, min(h, oy + dy * t_hit))
    lz = max(0.0, min(d, oz + dz * t_hit))
    ax_name = ("X", "Y", "Z")[hit_axis]
    face = f"{ax_name}{'+' if hit_sign > 0 else '-'}"
    if face not in FACE_KEYS:
        return None
    u, v = local_point_to_face_uv(panel, face, lx, ly, lz)
    return face, float(t_hit), (lx, ly, lz), (u, v)


def ray_hit_panel_face_plane(
    panel: Any,
    face: str,
    ray_origin: tuple[float, float, float],
    ray_dir: tuple[float, float, float],
) -> tuple[float, float] | None:
    """Пересекает мировой луч с плоскостью выбранной грани ``face`` и возвращает ``(u, v)``."""
    if hasattr(panel, "world_to_local") and hasattr(panel, "unrotate_vector"):
        ox, oy, oz = panel.world_to_local(ray_origin[0], ray_origin[1], ray_origin[2])
        dx, dy, dz = panel.unrotate_vector(ray_dir[0], ray_dir[1], ray_dir[2])
    else:
        ox = float(ray_origin[0]) - float(panel.x)
        oy = float(ray_origin[1]) - float(panel.y)
        oz = float(ray_origin[2]) - float(panel.z)
        dx, dy, dz = float(ray_dir[0]), float(ray_dir[1]), float(ray_dir[2])

    dims = panel_dims_tuple(panel)
    u_ax, v_ax, n_ax, sign = face_axes(face)
    plane_n = dims[n_ax] if sign > 0 else 0.0
    dn = (dx, dy, dz)[n_ax]
    if abs(dn) < 1e-9:
        return None
    on = (ox, oy, oz)[n_ax]
    t = (plane_n - on) / dn
    if t < 0.0:
        return None
    hit = (ox + dx * t, oy + dy * t, oz + dz * t)
    return float(hit[u_ax]), float(hit[v_ax])


def nearest_corner_key(u: float, v: float, u_span: float, v_span: float) -> str:
    """Выбирает ближайший из 4 углов пласти по координатам курсора ``(u, v)``."""
    u_side = "u0" if float(u) <= float(u_span) * 0.5 else "u1"
    v_side = "v0" if float(v) <= float(v_span) * 0.5 else "v1"
    return f"{u_side}_{v_side}"


def nearest_edge_side(u: float, v: float, u_span: float, v_span: float) -> str:
    """Выбирает ближайшую кромку грани ``u0`` / ``u1`` / ``v0`` / ``v1`` для быстрого паза."""
    dists = {
        "u0": abs(float(u)),
        "u1": abs(float(u_span) - float(u)),
        "v0": abs(float(v)),
        "v1": abs(float(v_span) - float(v)),
    }
    return min(dists, key=lambda k: dists[k])


def snap_uv_on_face(
    u: float,
    v: float,
    u_span: float,
    v_span: float,
    *,
    grid_step: float = 0.0,
    center_tol: float = 10.0,
    edge_tol: float = 8.0,
) -> tuple[float, float, str]:
    """Привязывает ``(u, v)`` на грани к кромкам, центру или шагу сетки."""
    su = max(0.0, min(float(u_span), float(u)))
    sv = max(0.0, min(float(v_span), float(v)))
    tags: list[str] = []

    if grid_step > 1e-6:
        su = max(0.0, min(float(u_span), round(su / grid_step) * grid_step))
        sv = max(0.0, min(float(v_span), round(sv / grid_step) * grid_step))
        tags.append(f"сетка {grid_step:g}")
    else:
        if abs(su - u_span * 0.5) <= center_tol:
            su = u_span * 0.5
            tags.append("ЦЕНТР U")
        elif su <= edge_tol:
            su = 0.0
        elif u_span - su <= edge_tol:
            su = u_span

        if abs(sv - v_span * 0.5) <= center_tol:
            sv = v_span * 0.5
            tags.append("ЦЕНТР V")
        elif sv <= edge_tol:
            sv = 0.0
        elif v_span - sv <= edge_tol:
            sv = v_span

    return round(su, 3), round(sv, 3), ", ".join(tags)


def snap_groove_segment_end(
    start_u: float,
    start_v: float,
    cur_u: float,
    cur_v: float,
    u_span: float,
    v_span: float,
    *,
    ortho_lock: bool = False,
    edge_snap_tol: float = 10.0,
) -> tuple[float, float]:
    """Вычисляет вторую точку траектории паза с ортогональной привязкой и прилипанием к краям."""
    eu = max(0.0, min(float(u_span), float(cur_u)))
    ev = max(0.0, min(float(v_span), float(cur_v)))
    du, dv = eu - start_u, ev - start_v
    # По умолчанию мягкое ортогональное прилипание (угол < 10°) или жёсткое при Shift
    if ortho_lock or (abs(du) > 1e-3 and abs(dv) / max(abs(du), 1e-6) < 0.18):
        if abs(du) >= abs(dv):
            ev = start_v
        else:
            eu = start_u
    elif abs(dv) > 1e-3 and abs(du) / max(abs(dv), 1e-6) < 0.18:
        eu = start_u

    if eu <= edge_snap_tol:
        eu = 0.0
    elif u_span - eu <= edge_snap_tol:
        eu = u_span
    if ev <= edge_snap_tol:
        ev = 0.0
    elif v_span - ev <= edge_snap_tol:
        ev = v_span
    return round(eu, 3), round(ev, 3)


def parse_machining_direct_input(text: str, panel_thickness: float = 16.0) -> tuple[float, float | None] | None:
    """Разбирает прямой клавиатурный ввод во время постановки (``50``, ``150x80``, ``t/2``)."""
    raw = str(text or "").strip().lstrip("=").strip().replace(",", ".")
    if not raw:
        return None
    env = {"t": float(panel_thickness), "T": float(panel_thickness)}
    for sep in ("x", "X", "х", "Х", "*", ";"):
        if sep in raw and sep != "*":
            parts = [p.strip().lstrip("=").strip() for p in raw.split(sep, 1)]
            if len(parts) == 2 and parts[0] and parts[1]:
                try:
                    a = float(eval_math_expression(parts[0], variables=env))
                    b = float(eval_math_expression(parts[1], variables=env))
                    if math.isfinite(a) and math.isfinite(b):
                        return (a, b)
                except (ValueError, TypeError, ArithmeticError):
                    return None
    try:
        val = float(eval_math_expression(raw, variables=env))
        if math.isfinite(val):
            return (val, None)
    except (ValueError, TypeError, ArithmeticError):
        return None
    return None


def resolve_modifier_center_uv(
    mod: PanelModifier,
    u_span: float,
    v_span: float,
) -> tuple[float, float]:
    """Центр выреза ``(cu, cv)`` на рабочей грани с учётом якоря ``mod.anchor``."""
    ou = float(mod.params.get("offset_u_mm", 0.0))
    ov = float(mod.params.get("offset_v_mm", 0.0))
    if mod.anchor == "u0_v0":
        return ou, ov
    if mod.anchor == "u1_v0":
        return u_span - ou, ov
    if mod.anchor == "u0_v1":
        return ou, v_span - ov
    if mod.anchor == "u1_v1":
        return u_span - ou, v_span - ov
    return u_span * 0.5 + ou, v_span * 0.5 + ov


def build_modifier_from_interaction(
    spec: dict[str, Any],
    panel: Any,
    face: str,
    *,
    corner: str = "u0_v0",
    edge_side: str = "v0",
    align: str = "center",
    cursor_uv: tuple[float, float] = (0.0, 0.0),
    start_uv: tuple[float, float] | None = None,
    swapped_ab: bool = False,
    stamp_anchor: str = "center",
    override_pair: tuple[float, float | None] | None = None,
) -> PanelModifier:
    """Собирает итоговый ``PanelModifier`` из пресета и текущего состояния 3D-постановки."""
    kind = str(spec["kind"])
    label = str(spec.get("name") or "")
    p = dict(spec.get("params") or {})
    u_span, v_span, _n_span = face_spans(panel, face)
    cu, cv = float(cursor_uv[0]), float(cursor_uv[1])

    if kind == "corner_fillet":
        r = float(override_pair[0]) if override_pair is not None else float(p.get("radius_mm", 20.0))
        return PanelModifier(kind=kind, label=label, corner=corner, params={"radius_mm": max(1.0, r)})

    if kind == "corner_chamfer":
        du = float(p.get("d_u_mm", 30.0))
        dv = float(p.get("d_v_mm", du))
        if override_pair is not None:
            du = float(override_pair[0])
            dv = float(override_pair[1]) if override_pair[1] is not None else du
        if swapped_ab:
            du, dv = dv, du
        return PanelModifier(
            kind=kind,
            label=label,
            corner=corner,
            params={"d_u_mm": max(1.0, du), "d_v_mm": max(1.0, dv)},
        )

    if kind == "corner_notch":
        a = float(p.get("size_u_mm", 80.0))
        b = float(p.get("size_v_mm", 80.0))
        mode = str(spec.get("mode") or p.get("placement_mode") or "fixed")
        if mode == "point":
            su_val = cu if corner.startswith("u0") else (u_span - cu)
            sv_val = cv if corner.endswith("v0") else (v_span - cv)
            a = max(5.0, round(su_val, 2))
            b = max(5.0, round(sv_val, 2))
        if override_pair is not None:
            a = float(override_pair[0])
            b = float(override_pair[1]) if override_pair[1] is not None else a
        if swapped_ab:
            a, b = b, a
        depth_val = float(p.get("depth_mm", 0.0) or 0.0)
        face_side = "-" if face.endswith("-") else "+"
        return PanelModifier(
            kind=kind,
            label=label,
            corner=corner,
            face_side=face_side,
            params={
                "size_u_mm": max(1.0, a),
                "size_v_mm": max(1.0, b),
                "inner_radius_mm": max(0.0, float(p.get("inner_radius_mm", 0.0))),
                "through": depth_val <= 1e-6,
                "depth_mm": depth_val,
            },
        )

    if kind == "groove":
        mode = str(spec.get("mode") or p.get("mode") or "edge")
        off = float(p.get("offset_mm", 16.0))
        if override_pair is not None:
            off = float(override_pair[0])
        gparams: dict[str, Any] = {
            "width_mm": max(0.5, float(p.get("width_mm", 4.0))),
            "depth_mm": max(0.5, float(p.get("depth_mm", 6.0))),
            "offset_mm": max(0.0, off),
            "through_ends": mode == "edge",
        }
        if mode == "segment" and start_uv is not None:
            gparams["start_u_mm"] = round(float(start_uv[0]), 3)
            gparams["start_v_mm"] = round(float(start_uv[1]), 3)
            gparams["end_u_mm"] = round(cu, 3)
            gparams["end_v_mm"] = round(cv, 3)
            gparams["through_ends"] = False
        return PanelModifier(
            kind=kind,
            label=label,
            face=face,
            mode=mode,
            edge_side=edge_side,
            align=align,
            params=gparams,
        )

    if kind == "rect_cutout":
        mode = str(spec.get("mode") or p.get("placement_mode") or "stamp")
        depth_val = float(p.get("depth_mm", 0.0) or 0.0)
        if mode == "two_point" and start_uv is not None:
            su_pt, sv_pt = float(start_uv[0]), float(start_uv[1])
            size_u = max(2.0, abs(cu - su_pt))
            size_v = max(2.0, abs(cv - sv_pt))
            center_u = (su_pt + cu) * 0.5
            center_v = (sv_pt + cv) * 0.5
            if override_pair is not None:
                size_u = max(2.0, float(override_pair[0]))
                size_v = max(2.0, float(override_pair[1]) if override_pair[1] is not None else size_v)
                center_u = su_pt + (size_u * 0.5 if cu >= su_pt else -size_u * 0.5)
                center_v = sv_pt + (size_v * 0.5 if cv >= sv_pt else -size_v * 0.5)
        else:
            size_u = float(p.get("size_u_mm", 200.0))
            size_v = float(p.get("size_v_mm", 150.0))
            if override_pair is not None:
                size_u = max(2.0, float(override_pair[0]))
                if override_pair[1] is not None:
                    size_v = max(2.0, float(override_pair[1]))
            if swapped_ab:
                size_u, size_v = size_v, size_u
            if stamp_anchor == "u0_v0":
                center_u, center_v = cu + size_u * 0.5, cv + size_v * 0.5
            elif stamp_anchor == "u1_v0":
                center_u, center_v = cu - size_u * 0.5, cv + size_v * 0.5
            elif stamp_anchor == "u0_v1":
                center_u, center_v = cu + size_u * 0.5, cv - size_v * 0.5
            elif stamp_anchor == "u1_v1":
                center_u, center_v = cu - size_u * 0.5, cv - size_v * 0.5
            else:
                center_u, center_v = cu, cv

        # Автовыбор ближайшего якоря (центр или угол), чтобы при ресайзе вырез «переезжал» естественно
        anchor, off_u, off_v = _pick_smart_anchor(center_u, center_v, u_span, v_span)
        return PanelModifier(
            kind=kind,
            label=label,
            face=face,
            anchor=anchor,
            params={
                "offset_u_mm": round(off_u, 3),
                "offset_v_mm": round(off_v, 3),
                "size_u_mm": round(max(1.0, size_u), 3),
                "size_v_mm": round(max(1.0, size_v), 3),
                "corner_radius_mm": max(0.0, float(p.get("corner_radius_mm", 0.0))),
                "through": depth_val <= 1e-6,
                "depth_mm": depth_val,
            },
        )

    # circle_cutout
    dia = float(override_pair[0]) if override_pair is not None else float(p.get("diameter_mm", 60.0))
    depth_val = float(p.get("depth_mm", 0.0) or 0.0)
    anchor, off_u, off_v = _pick_smart_anchor(cu, cv, u_span, v_span)
    return PanelModifier(
        kind="circle_cutout",
        label=label,
        face=face,
        anchor=anchor,
        params={
            "offset_u_mm": round(off_u, 3),
            "offset_v_mm": round(off_v, 3),
            "diameter_mm": round(max(2.0, dia), 3),
            "through": depth_val <= 1e-6,
            "depth_mm": depth_val,
        },
    )


def _pick_smart_anchor(
    cu: float,
    cv: float,
    u_span: float,
    v_span: float,
    center_tol: float = 1.0,
) -> tuple[str, float, float]:
    if abs(cu - u_span * 0.5) <= center_tol and abs(cv - v_span * 0.5) <= center_tol:
        return "center", cu - u_span * 0.5, cv - v_span * 0.5
    if cu <= u_span * 0.5 and cv <= v_span * 0.5:
        return "u0_v0", cu, cv
    if cu > u_span * 0.5 and cv <= v_span * 0.5:
        return "u1_v0", u_span - cu, cv
    if cu <= u_span * 0.5 and cv > v_span * 0.5:
        return "u0_v1", cu, v_span - cv
    return "u1_v1", u_span - cu, v_span - cv


# ── Диагностика технологичности и совместимости со стыками/отверстиями ──


def _corner_removed_distance_uv(
    mod: PanelModifier,
    u: float,
    v: float,
    u_span: float,
    v_span: float,
) -> float:
    """Знаковое расстояние от точки ``(u, v)`` до удалённой зоны угла.

    ``<= 0`` — точка внутри удалённого материала (в пустоте), ``> 0`` — расстояние до новой стенки.
    """
    su = 1 if mod.corner.startswith("u0") else -1
    sv = 1 if mod.corner.endswith("v0") else -1
    du_from_corner = u if su > 0 else (u_span - u)
    dv_from_corner = v if sv > 0 else (v_span - v)

    if mod.kind == "corner_fillet":
        r = float(mod.params.get("radius_mm", 0.0))
        if r <= 0.0:
            return 1e9
        if du_from_corner <= r and dv_from_corner <= r:
            dist_from_center = math.hypot(r - du_from_corner, r - dv_from_corner)
            return r - dist_from_center
        return 1e9

    if mod.kind == "corner_chamfer":
        d_u = float(mod.params.get("d_u_mm", 0.0))
        d_v = float(mod.params.get("d_v_mm", 0.0))
        if d_u <= 0.0 or d_v <= 0.0:
            return 1e9
        hyp = math.hypot(d_u, d_v)
        # Положительное расстояние внутрь панели от линии скоса du/d_u + dv/d_v = 1
        return (du_from_corner * d_v + dv_from_corner * d_u - d_u * d_v) / hyp

    if mod.kind == "corner_notch":
        size_u = float(mod.params.get("size_u_mm", 0.0))
        size_v = float(mod.params.get("size_v_mm", 0.0))
        if size_u <= 0.0 or size_v <= 0.0:
            return 1e9
        if du_from_corner < size_u and dv_from_corner < size_v:
            return -min(size_u - du_from_corner, size_v - dv_from_corner)
        dx = max(0.0, du_from_corner - size_u)
        dy = max(0.0, dv_from_corner - size_v)
        return math.hypot(dx, dy)

    return 1e9


def check_hole_against_modifier(
    panel: Any,
    hole: tuple,
    mod: PanelModifier,
    min_wall_mm: float = MIN_HOLE_TO_MODIFIER_WALL_MM,
) -> tuple[str, float] | None:
    """Проверяет конфликт одного отверстия ``hole`` с обработкой ``mod``.

    Возвращает ``("inside" | "near_edge", wall_mm)`` либо ``None``.
    """
    if not mod.enabled or len(hole) < 6:
        return None
    hx, hy, hz, h_rad, h_len, h_ax_raw = hole[:6]
    hx, hy, hz = float(hx), float(hy), float(hz)
    h_rad = max(0.0, float(h_rad))
    h_len = max(0.0, float(h_len))
    h_ax, h_sign = parse_hole_axis(h_ax_raw)
    dims = panel_dims_tuple(panel)
    tax = panel_thickness_axis(panel)

    # Средняя точка оси отверстия с учётом знака направления
    mid = [hx, hy, hz]
    if h_ax == "X":
        mid[0] += (h_len * 0.5) * h_sign
    elif h_ax == "Y":
        mid[1] += (h_len * 0.5) * h_sign
    else:
        mid[2] += (h_len * 0.5) * h_sign

    if mod.kind in ("corner_fillet", "corner_chamfer", "corner_notch"):
        u_ax, v_ax, _t_ax = panel_plane_axes(tax)
        dist = _corner_removed_distance_uv(mod, mid[u_ax], mid[v_ax], dims[u_ax], dims[v_ax])
        wall = dist - h_rad
        if wall <= 0.0:
            return ("inside", wall)
        if wall < float(min_wall_mm):
            return ("near_edge", wall)
        return None

    if mod.kind == "groove":
        box = groove_modifier_local_box(mod, dims[0], dims[1], dims[2], tax)
        if box is None:
            return None
        gx, gy, gz, gw, gh, gd = box
        if h_ax == "X":
            x0, x1 = (hx - h_len, hx) if h_sign < 0 else (hx, hx + h_len)
            mn, mx = (x0, hy - h_rad, hz - h_rad), (x1, hy + h_rad, hz + h_rad)
        elif h_ax == "Y":
            y0, y1 = (hy - h_len, hy) if h_sign < 0 else (hy, hy + h_len)
            mn, mx = (hx - h_rad, y0, hz - h_rad), (hx + h_rad, y1, hz + h_rad)
        else:
            z0, z1 = (hz - h_len, hz) if h_sign < 0 else (hz, hz + h_len)
            mn, mx = (hx - h_rad, hy - h_rad, z0), (hx + h_rad, hy + h_rad, z1)
        if (
            mn[0] < gx + gw and mx[0] > gx
            and mn[1] < gy + gh and mx[1] > gy
            and mn[2] < gz + gd and mx[2] > gz
        ):
            return ("inside", 0.0)
        return None

    face = mod.face or default_plate_face(tax)
    u_ax, v_ax, n_ax, sign = face_axes(face)
    u_span, v_span, n_span = dims[u_ax], dims[v_ax], dims[n_ax]

    # Проверка перекрытия по глубине нормали n_ax
    through = bool(mod.params.get("through", True))
    dep = float(mod.params.get("depth_mm", 0.0))
    if through or dep <= 0.0 or dep >= n_span:
        cut_n0, cut_n1 = 0.0, n_span
    elif sign > 0:
        cut_n0, cut_n1 = n_span - dep, n_span
    else:
        cut_n0, cut_n1 = 0.0, dep

    h_n0 = (hx, hy, hz)[n_ax]
    if ("X", "Y", "Z")[n_ax] == h_ax:
        h_n0_eff, h_n1 = (h_n0 - h_len, h_n0) if h_sign < 0 else (h_n0, h_n0 + h_len)
    else:
        h_n0_eff, h_n1 = h_n0 - h_rad, h_n0 + h_rad
    if h_n1 <= cut_n0 + 1e-6 or h_n0_eff >= cut_n1 - 1e-6:
        return None

    cu, cv = resolve_modifier_center_uv(mod, u_span, v_span)
    pu, pv = mid[u_ax], mid[v_ax]

    if mod.kind == "circle_cutout":
        cut_r = float(mod.params.get("diameter_mm", 0.0)) * 0.5
        wall = math.hypot(pu - cu, pv - cv) - cut_r - h_rad
        if wall <= 0.0:
            return ("inside", wall)
        if wall < float(min_wall_mm):
            return ("near_edge", wall)
        return None

    if mod.kind == "rect_cutout":
        hu = float(mod.params.get("size_u_mm", 0.0)) * 0.5
        hv = float(mod.params.get("size_v_mm", 0.0)) * 0.5
        dx = abs(pu - cu) - hu
        dy = abs(pv - cv) - hv
        if dx <= 0.0 and dy <= 0.0:
            return ("inside", max(dx, dy) - h_rad)
        dist = math.hypot(max(dx, 0.0), max(dy, 0.0))
        wall = dist - h_rad
        if wall <= 0.0:
            return ("inside", wall)
        if wall < float(min_wall_mm):
            return ("near_edge", wall)
        return None

    return None


def validate_panel_modifiers_geometry(
    panel: Any,
    *,
    extra_modifiers: list[PanelModifier] | None = None,
) -> list[tuple[str, str, str]]:
    """Проверяет геометрическую корректность модификаторов панели.

    Возвращает список ``(severity, code, message)``.
    """
    raw_mods = list(getattr(panel, "modifiers", None) or ())
    if extra_modifiers:
        raw_mods.extend(extra_modifiers)
    mods = [m for m in raw_mods if getattr(m, "enabled", True)]
    if not mods:
        return []
    dims = panel_dims_tuple(panel)
    tax = panel_thickness_axis(panel)
    u_ax, v_ax, t_ax = panel_plane_axes(tax)
    u_span, v_span, t_span = dims[u_ax], dims[v_ax], dims[t_ax]
    pname = str(getattr(panel, "name", "") or "Панель")
    issues: list[tuple[str, str, str]] = []

    # Вклад каждого угла вдоль ребра u и ребра v для выявления перекрытия соседних углов
    corner_u_span: dict[str, float] = {}
    corner_v_span: dict[str, float] = {}
    seen_corners: dict[str, PanelModifier] = {}

    for mod in mods:
        if mod.kind in ("corner_fillet", "corner_chamfer", "corner_notch"):
            if mod.corner in seen_corners:
                issues.append((
                    "warning",
                    "modifier_conflict",
                    f"Деталь «{pname}»: на угле {mod.corner} задано несколько обработок одновременно",
                ))
            seen_corners[mod.corner] = mod

            if mod.kind == "corner_fillet":
                r = float(mod.params.get("radius_mm", 0.0))
                corner_u_span[mod.corner] = max(corner_u_span.get(mod.corner, 0.0), r)
                corner_v_span[mod.corner] = max(corner_v_span.get(mod.corner, 0.0), r)
                if r >= min(u_span, v_span) - 0.5:
                    issues.append((
                        "error",
                        "modifier_out_of_bounds",
                        f"Деталь «{pname}»: радиус скругления R{r:g} мм превышает габарит пласти",
                    ))
            elif mod.kind == "corner_chamfer":
                du = float(mod.params.get("d_u_mm", 0.0))
                dv = float(mod.params.get("d_v_mm", 0.0))
                corner_u_span[mod.corner] = max(corner_u_span.get(mod.corner, 0.0), du)
                corner_v_span[mod.corner] = max(corner_v_span.get(mod.corner, 0.0), dv)
                if du >= u_span - 0.5 or dv >= v_span - 0.5:
                    issues.append((
                        "error",
                        "modifier_out_of_bounds",
                        f"Деталь «{pname}»: скос {du:g}×{dv:g} мм выходит за габариты детали",
                    ))
            else:
                su = float(mod.params.get("size_u_mm", 0.0))
                sv = float(mod.params.get("size_v_mm", 0.0))
                corner_u_span[mod.corner] = max(corner_u_span.get(mod.corner, 0.0), su)
                corner_v_span[mod.corner] = max(corner_v_span.get(mod.corner, 0.0), sv)
                if su >= u_span - 0.5 or sv >= v_span - 0.5:
                    issues.append((
                        "error",
                        "modifier_out_of_bounds",
                        f"Деталь «{pname}»: угловой вырез {su:g}×{sv:g} мм превышает габариты детали",
                    ))
        else:
            face = mod.face or default_plate_face(tax)
            fu, fv, fn = face_spans(panel, face)
            if mod.kind == "groove":
                gw = float(mod.params.get("width_mm", 0.0))
                gd = float(mod.params.get("depth_mm", 0.0))
                if gd >= fn - 0.5:
                    issues.append((
                        "warning",
                        "modifier_out_of_bounds",
                        f"Деталь «{pname}»: паз «{mod.display_title()}» пробивает толщину ({gd:g} >= {fn:g} мм)",
                    ))
                if mod.mode == "edge":
                    off = float(mod.params.get("offset_mm", 0.0))
                    lim = fv if mod.edge_side in ("v0", "v1") else fu
                    if off < 0.0 or off + gw * 0.5 > lim + 0.1:
                        issues.append((
                            "error",
                            "modifier_out_of_bounds",
                            f"Деталь «{pname}»: паз «{mod.display_title()}» выходит за край грани",
                        ))
            elif mod.kind == "rect_cutout":
                cu, cv = resolve_modifier_center_uv(mod, fu, fv)
                hu = float(mod.params.get("size_u_mm", 0.0)) * 0.5
                hv = float(mod.params.get("size_v_mm", 0.0)) * 0.5
                if cu - hu < -0.1 or cu + hu > fu + 0.1 or cv - hv < -0.1 or cv + hv > fv + 0.1:
                    issues.append((
                        "error",
                        "modifier_out_of_bounds",
                        f"Деталь «{pname}»: вырез «{mod.display_title()}» выходит за пределы грани",
                    ))
            elif mod.kind == "circle_cutout":
                cu, cv = resolve_modifier_center_uv(mod, fu, fv)
                r = float(mod.params.get("diameter_mm", 0.0)) * 0.5
                if cu - r < -0.1 or cu + r > fu + 0.1 or cv - r < -0.1 or cv + r > fv + 0.1:
                    issues.append((
                        "error",
                        "modifier_out_of_bounds",
                        f"Деталь «{pname}»: круглый вырез «{mod.display_title()}» выходит за пределы грани",
                    ))

    # Проверка перекрытия соседних угловых обработок вдоль рёбер
    for c1, c2, span, edge_label in (
        ("u0_v0", "u1_v0", u_span, "ребре v0"),
        ("u0_v1", "u1_v1", u_span, "ребре v1"),
        ("u0_v0", "u0_v1", v_span, "ребре u0"),
        ("u1_v0", "u1_v1", v_span, "ребре u1"),
    ):
        table = corner_u_span if edge_label.startswith("ребре v") else corner_v_span
        a_val = table.get(c1, 0.0)
        b_val = table.get(c2, 0.0)
        if a_val > 0.0 and b_val > 0.0 and (a_val + b_val) >= span - 0.5:
            issues.append((
                "error",
                "modifier_conflict",
                f"Деталь «{pname}»: угловые обработки на {edge_label} перекрываются "
                f"({a_val:g} + {b_val:g} >= {span:g} мм)",
            ))

    # Информационная проверка толстой кромки на скруглённом угле
    edges = getattr(panel, "edges", None) or {}
    if isinstance(edges, dict) and any(str(v or "").strip() for v in edges.values()):
        for mod in mods:
            if mod.kind == "corner_fillet":
                r = float(mod.params.get("radius_mm", 0.0))
                max_edge_t = max(
                    (
                        float(panel.get_edge_thickness(s))
                        if hasattr(panel, "get_edge_thickness")
                        else 0.0
                    )
                    for s in ("top", "bottom", "left", "right")
                )
                if max_edge_t >= 1.5 and r < MIN_THICK_EDGE_FILLET_RADIUS_MM:
                    issues.append((
                        "warning",
                        "curved_edge_band_radius",
                        f"Деталь «{pname}»: скругление R{r:g} мм меньше рекомендуемого "
                        f"{MIN_THICK_EDGE_FILLET_RADIUS_MM:g} мм для толстой кромки {max_edge_t:g} мм",
                    ))
                    break

    _ = (t_span, CORNER_KEYS)
    return issues
