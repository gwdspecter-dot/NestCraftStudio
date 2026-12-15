"""B-Rep построение параметрических обработок панели (скругления, фаски, пазы, вырезы).

Слой ``cad/`` — использует только ``build123d`` / OpenCASCADE и чистые модели ``models/``.
Все операции применяются в локальных координатах панели ``[0..W, 0..H, 0..D]``
до поворота ``Extrinsic.XYZ`` и переноса в мировые координаты.
"""

from __future__ import annotations

import logging
import math
from typing import Any

from models.panel_modifiers import (
    CORNER_MODIFIER_KINDS,
    PanelModifier,
    default_plate_face,
    face_axes,
    normalize_modifier,
    panel_plane_axes,
)

_log = logging.getLogger("nestcraft.cad_modifiers")

# Анти-копланарный вылет режущего тела на открытых гранях (мм), как у сверления в cad_kernel
_OPEN_FACE_OVERSHOOT_MM = 0.5
_MIN_DIM_MM = 0.1
_FACE_TOL_MM = 1e-3


def _axis_box(
    u0: float,
    v0: float,
    n0: float,
    du: float,
    dv: float,
    dn: float,
    u_ax: int,
    v_ax: int,
    n_ax: int,
):
    from build123d import Align, Box, Pos

    mins = [0.0, 0.0, 0.0]
    spans = [0.0, 0.0, 0.0]
    mins[u_ax], spans[u_ax] = float(u0), float(du)
    mins[v_ax], spans[v_ax] = float(v0), float(dv)
    mins[n_ax], spans[n_ax] = float(n0), float(dn)
    return Pos(mins[0], mins[1], mins[2]) * Box(
        spans[0],
        spans[1],
        spans[2],
        align=(Align.MIN, Align.MIN, Align.MIN),
    )


def _axis_cylinder(
    cu: float,
    cv: float,
    n0: float,
    radius: float,
    length: float,
    u_ax: int,
    v_ax: int,
    n_ax: int,
):
    from build123d import Align, Cylinder, Pos, Rot

    cyl = Cylinder(
        radius=float(radius),
        height=float(length),
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    )
    if n_ax == 0:
        cyl = Rot(0, 90, 0) * cyl
    elif n_ax == 1:
        cyl = Rot(-90, 0, 0) * cyl
    pos = [0.0, 0.0, 0.0]
    pos[u_ax] = float(cu)
    pos[v_ax] = float(cv)
    pos[n_ax] = float(n0)
    return Pos(pos[0], pos[1], pos[2]) * cyl


def _prism_along_axis(
    pts_uv: list[tuple[float, float]],
    n0: float,
    length: float,
    u_ax: int,
    v_ax: int,
    n_ax: int,
):
    """Строит точную B-Rep призму из 2D-полигона в координатах ``(u, v)`` вдоль оси ``n_ax``."""
    from build123d import Edge, Face, Vector, Wire, extrude

    if len(pts_uv) < 3 or length <= _MIN_DIM_MM:
        return None

    def _to_3d(u: float, v: float, n: float) -> tuple[float, float, float]:
        p = [0.0, 0.0, 0.0]
        p[u_ax] = float(u)
        p[v_ax] = float(v)
        p[n_ax] = float(n)
        return (p[0], p[1], p[2])

    edges = []
    count = len(pts_uv)
    for i in range(count):
        p0 = _to_3d(pts_uv[i][0], pts_uv[i][1], n0)
        p1 = _to_3d(pts_uv[(i + 1) % count][0], pts_uv[(i + 1) % count][1], n0)
        if math.dist(p0, p1) > 1e-6:
            edges.append(Edge.make_line(p0, p1))
    if len(edges) < 3:
        return None
    wire = Wire(edges)
    face = Face(wire)
    direction = [0.0, 0.0, 0.0]
    direction[n_ax] = 1.0
    return extrude(face, amount=float(length), dir=Vector(*direction))


def _resolve_anchor_center_uv(
    anchor: str,
    offset_u: float,
    offset_v: float,
    u_span: float,
    v_span: float,
) -> tuple[float, float]:
    """Переводит якорь и смещение ``(offset_u, offset_v)`` в локальный центр ``(cu, cv)`` грани."""
    if anchor == "u0_v0":
        return float(offset_u), float(offset_v)
    if anchor == "u1_v0":
        return float(u_span) - float(offset_u), float(offset_v)
    if anchor == "u0_v1":
        return float(offset_u), float(v_span) - float(offset_v)
    if anchor == "u1_v1":
        return float(u_span) - float(offset_u), float(v_span) - float(offset_v)
    # center
    return float(u_span) * 0.5 + float(offset_u), float(v_span) * 0.5 + float(offset_v)


def _corner_signs(corner: str) -> tuple[int, int]:
    """Знаки направления внутрь панели от выбранного угла: ``(+1/-1, +1/-1)``."""
    return (
        1 if corner.startswith("u0") else -1,
        1 if corner.endswith("v0") else -1,
    )


def _build_corner_fillet_cutter(
    mod: PanelModifier,
    dims: tuple[float, float, float],
    thickness_axis: int,
):
    """Точное режущее тело для скругления угла: ``угловой бокс − цилиндр радиуса R``.

    Избегает нестабильности индексов рёбер ``BRepFilletAPI_MakeFillet`` и даёт точный
    цилиндрический B-Rep торец с объёмом вычета ``(4 - π) * R² * T / 4``.
    """
    u_ax, v_ax, t_ax = panel_plane_axes(thickness_axis)
    u_span, v_span, t_span = dims[u_ax], dims[v_ax], dims[t_ax]
    r = float(mod.params.get("radius_mm", 0.0))
    if r <= _MIN_DIM_MM or r >= u_span - _MIN_DIM_MM or r >= v_span - _MIN_DIM_MM:
        return None
    su, sv = _corner_signs(mod.corner)
    ov = _OPEN_FACE_OVERSHOOT_MM

    if su > 0:
        u0, du, cu = -ov, r + ov, r
    else:
        u0, du, cu = u_span - r, r + ov, u_span - r

    if sv > 0:
        v0, dv, cv = -ov, r + ov, r
    else:
        v0, dv, cv = v_span - r, r + ov, v_span - r

    box_cut = _axis_box(u0, v0, -ov, du, dv, t_span + 2.0 * ov, u_ax, v_ax, t_ax)
    keep_cyl = _axis_cylinder(cu, cv, -2.0 * ov, r, t_span + 4.0 * ov, u_ax, v_ax, t_ax)
    return box_cut - keep_cyl


def _build_corner_chamfer_cutter(
    mod: PanelModifier,
    dims: tuple[float, float, float],
    thickness_axis: int,
):
    """Точная треугольная B-Rep призма для скоса/фаски угла ``d_u × d_v``."""
    u_ax, v_ax, t_ax = panel_plane_axes(thickness_axis)
    u_span, v_span, t_span = dims[u_ax], dims[v_ax], dims[t_ax]
    du = float(mod.params.get("d_u_mm", 0.0))
    dv = float(mod.params.get("d_v_mm", 0.0))
    if du <= _MIN_DIM_MM or dv <= _MIN_DIM_MM:
        return None
    if du >= u_span - _MIN_DIM_MM or dv >= v_span - _MIN_DIM_MM:
        return None
    su, sv = _corner_signs(mod.corner)
    ov = _OPEN_FACE_OVERSHOOT_MM
    cu = 0.0 if su > 0 else u_span
    cv = 0.0 if sv > 0 else v_span
    # Расширяем треугольник наружу на ov с сохранением точной гипотенузы (cu + su*du, cv) — (cu, cv + sv*dv)
    # Уравнение линии: (u - cu)/(su*du) + (v - cv)/(sv*dv) = 1
    p_corner = (cu - su * ov, cv - sv * ov)
    p_u = (cu + su * (du * (1.0 + ov / dv)), cv - sv * ov)
    p_v = (cu - su * ov, cv + sv * (dv * (1.0 + ov / du)))
    return _prism_along_axis(
        [p_corner, p_u, p_v],
        -ov,
        t_span + 2.0 * ov,
        u_ax,
        v_ax,
        t_ax,
    )


def _build_rounded_rect_cutter(
    u0: float,
    v0: float,
    size_u: float,
    size_v: float,
    corner_r: float,
    n0: float,
    n_len: float,
    u_ax: int,
    v_ax: int,
    n_ax: int,
):
    """Строит прямоугольный (или со скруглёнными углами) B-Rep резак на заданной грани."""
    r = max(0.0, min(float(corner_r), 0.5 * min(size_u, size_v) - 0.05))
    if r <= _MIN_DIM_MM:
        return _axis_box(u0, v0, n0, size_u, size_v, n_len, u_ax, v_ax, n_ax)

    # Точная объединенная форма: 2 перекрывающихся прямоугольника + 4 угловых цилиндра
    c_u = _axis_box(u0 + r, v0, n0, size_u - 2.0 * r, size_v, n_len, u_ax, v_ax, n_ax)
    c_v = _axis_box(u0, v0 + r, n0, size_u, size_v - 2.0 * r, n_len, u_ax, v_ax, n_ax)
    cutter = c_u + c_v
    for cu, cv in (
        (u0 + r, v0 + r),
        (u0 + size_u - r, v0 + r),
        (u0 + r, v0 + size_v - r),
        (u0 + size_u - r, v0 + size_v - r),
    ):
        cutter = cutter + _axis_cylinder(cu, cv, n0, r, n_len, u_ax, v_ax, n_ax)
    return cutter


def _depth_interval(
    n_span: float,
    sign: int,
    through: bool,
    depth_mm: float,
) -> tuple[float, float]:
    """Вычисляет ``(n0, n_len)`` резака с вылетом ``0.5 мм`` ТОЛЬКО на открытых гранях."""
    ov = _OPEN_FACE_OVERSHOOT_MM
    if through or depth_mm <= 0.0 or depth_mm >= n_span - _FACE_TOL_MM:
        return -ov, n_span + 2.0 * ov
    d = max(_MIN_DIM_MM, min(float(depth_mm), n_span - _FACE_TOL_MM))
    if sign > 0:
        # Вход со стороны +n (n = n_span), дно кармана строго на n_span - d
        return n_span - d, d + ov
    # Вход со стороны -n (n = 0), дно кармана строго на d
    return -ov, d + ov


def _build_corner_notch_cutter(
    mod: PanelModifier,
    dims: tuple[float, float, float],
    thickness_axis: int,
):
    """Режущее тело углового L-выреза (сквозного или глухого) с опциональным внутренним радиусом."""
    u_ax, v_ax, t_ax = panel_plane_axes(thickness_axis)
    u_span, v_span, t_span = dims[u_ax], dims[v_ax], dims[t_ax]
    size_u = float(mod.params.get("size_u_mm", 0.0))
    size_v = float(mod.params.get("size_v_mm", 0.0))
    inner_r = float(mod.params.get("inner_radius_mm", 0.0))
    through = bool(mod.params.get("through", True))
    depth_mm = float(mod.params.get("depth_mm", 0.0))
    if size_u <= _MIN_DIM_MM or size_v <= _MIN_DIM_MM:
        return None
    if size_u >= u_span - _MIN_DIM_MM or size_v >= v_span - _MIN_DIM_MM:
        return None

    su, sv = _corner_signs(mod.corner)
    ov = _OPEN_FACE_OVERSHOOT_MM
    sign = -1 if mod.face_side == "-" else 1
    n0, n_len = _depth_interval(t_span, sign, through, depth_mm)

    if su > 0:
        u0, du = -ov, size_u + ov
        inner_u = size_u
    else:
        u0, du = u_span - size_u, size_u + ov
        inner_u = u_span - size_u

    if sv > 0:
        v0, dv = -ov, size_v + ov
        inner_v = size_v
    else:
        v0, dv = v_span - size_v, size_v + ov
        inner_v = v_span - size_v

    cutter = _axis_box(u0, v0, n0, du, dv, n_len, u_ax, v_ax, t_ax)
    r = max(0.0, min(inner_r, min(size_u, size_v) - 0.1))
    if r > _MIN_DIM_MM:
        # Оставляем скругление внутреннего угла (вычитаем из резака квадрат минус цилиндр)
        ru0 = inner_u - r if su > 0 else inner_u
        rv0 = inner_v - r if sv > 0 else inner_v
        cu = inner_u - r if su > 0 else inner_u + r
        cv = inner_v - r if sv > 0 else inner_v + r
        keep_corner = _axis_box(ru0, rv0, n0 - ov, r, r, n_len + 2.0 * ov, u_ax, v_ax, t_ax)
        keep_corner = keep_corner - _axis_cylinder(cu, cv, n0 - 2.0 * ov, r, n_len + 4.0 * ov, u_ax, v_ax, t_ax)
        cutter = cutter - keep_corner
    return cutter


def _build_groove_cutter(
    mod: PanelModifier,
    dims: tuple[float, float, float],
    thickness_axis: int,
):
    """Режущее тело паза на любой из 6 граней панели (пласть или торец)."""
    face = mod.face or default_plate_face(thickness_axis)
    u_ax, v_ax, n_ax, sign = face_axes(face)
    u_span, v_span, n_span = dims[u_ax], dims[v_ax], dims[n_ax]

    gw = float(mod.params.get("width_mm", 4.0))
    gd = float(mod.params.get("depth_mm", 6.0))
    if gw <= _MIN_DIM_MM or gd <= _MIN_DIM_MM:
        return None
    n0, n_len = _depth_interval(n_span, sign, through=(gd >= n_span - _FACE_TOL_MM), depth_mm=gd)
    ov = _OPEN_FACE_OVERSHOOT_MM

    if mod.mode == "edge":
        off = float(mod.params.get("offset_mm", 16.0))
        if mod.edge_side in ("v0", "v1"):
            v_ref = off if mod.edge_side == "v0" else (v_span - off)
            if mod.align == "left":
                v0 = v_ref
            elif mod.align == "right":
                v0 = v_ref - gw
            else:
                v0 = v_ref - gw * 0.5
            return _axis_box(-ov, v0, n0, u_span + 2.0 * ov, gw, n_len, u_ax, v_ax, n_ax)
        u_ref = off if mod.edge_side == "u0" else (u_span - off)
        if mod.align == "left":
            u0 = u_ref
        elif mod.align == "right":
            u0 = u_ref - gw
        else:
            u0 = u_ref - gw * 0.5
        return _axis_box(u0, -ov, n0, gw, v_span + 2.0 * ov, n_len, u_ax, v_ax, n_ax)

    # Режим «Траектория (2 точки)» — поддерживает осевые и наклонные пазы
    su = float(mod.params.get("start_u_mm", 0.0))
    sv = float(mod.params.get("start_v_mm", 0.0))
    eu = float(mod.params.get("end_u_mm", 0.0))
    ev = float(mod.params.get("end_v_mm", 0.0))
    du, dv = eu - su, ev - sv
    seg_len = math.hypot(du, dv)
    if seg_len <= _MIN_DIM_MM:
        return None
    tx, ty = du / seg_len, dv / seg_len
    nx, ny = -ty, tx

    # Если концы траектории касаются краёв грани — добавляем анти-копланарный вылет на открытых торцах
    s_on_edge = su <= _FACE_TOL_MM or su >= u_span - _FACE_TOL_MM or sv <= _FACE_TOL_MM or sv >= v_span - _FACE_TOL_MM
    e_on_edge = eu <= _FACE_TOL_MM or eu >= u_span - _FACE_TOL_MM or ev <= _FACE_TOL_MM or ev >= v_span - _FACE_TOL_MM
    ext_s = ov if (s_on_edge or bool(mod.params.get("through_ends", False))) else 0.0
    ext_e = ov if (e_on_edge or bool(mod.params.get("through_ends", False))) else 0.0
    if bool(mod.params.get("through_ends", False)):
        # Проход до краёв для почти осевых траекторий
        if abs(dv) < 1e-4:
            su, eu = 0.0, u_span
            tx, ty = (1.0, 0.0)
            nx, ny = (0.0, 1.0)
            ext_s = ext_e = ov
        elif abs(du) < 1e-4:
            sv, ev = 0.0, v_span
            tx, ty = (0.0, 1.0)
            nx, ny = (-1.0, 0.0)
            ext_s = ext_e = ov

    p0_u, p0_v = su - tx * ext_s, sv - ty * ext_s
    p1_u, p1_v = eu + tx * ext_e, ev + ty * ext_e
    if mod.align == "left":
        lo_s, hi_s = 0.0, gw
    elif mod.align == "right":
        lo_s, hi_s = -gw, 0.0
    else:
        lo_s, hi_s = -gw * 0.5, gw * 0.5

    pts = [
        (p0_u + nx * lo_s, p0_v + ny * lo_s),
        (p1_u + nx * lo_s, p1_v + ny * lo_s),
        (p1_u + nx * hi_s, p1_v + ny * hi_s),
        (p0_u + nx * hi_s, p0_v + ny * hi_s),
    ]
    return _prism_along_axis(pts, n0, n_len, u_ax, v_ax, n_ax)


def _build_rect_cutout_cutter(
    mod: PanelModifier,
    dims: tuple[float, float, float],
    thickness_axis: int,
):
    face = mod.face or default_plate_face(thickness_axis)
    u_ax, v_ax, n_ax, sign = face_axes(face)
    u_span, v_span, n_span = dims[u_ax], dims[v_ax], dims[n_ax]

    size_u = float(mod.params.get("size_u_mm", 0.0))
    size_v = float(mod.params.get("size_v_mm", 0.0))
    if size_u <= _MIN_DIM_MM or size_v <= _MIN_DIM_MM:
        return None
    cu, cv = _resolve_anchor_center_uv(
        mod.anchor,
        float(mod.params.get("offset_u_mm", 0.0)),
        float(mod.params.get("offset_v_mm", 0.0)),
        u_span,
        v_span,
    )
    u0 = cu - size_u * 0.5
    v0 = cv - size_v * 0.5
    n0, n_len = _depth_interval(
        n_span,
        sign,
        bool(mod.params.get("through", True)),
        float(mod.params.get("depth_mm", 0.0)),
    )
    return _build_rounded_rect_cutter(
        u0,
        v0,
        size_u,
        size_v,
        float(mod.params.get("corner_radius_mm", 0.0)),
        n0,
        n_len,
        u_ax,
        v_ax,
        n_ax,
    )


def _build_circle_cutout_cutter(
    mod: PanelModifier,
    dims: tuple[float, float, float],
    thickness_axis: int,
):
    face = mod.face or default_plate_face(thickness_axis)
    u_ax, v_ax, n_ax, sign = face_axes(face)
    u_span, v_span, n_span = dims[u_ax], dims[v_ax], dims[n_ax]

    dia = float(mod.params.get("diameter_mm", 0.0))
    if dia <= _MIN_DIM_MM:
        return None
    cu, cv = _resolve_anchor_center_uv(
        mod.anchor,
        float(mod.params.get("offset_u_mm", 0.0)),
        float(mod.params.get("offset_v_mm", 0.0)),
        u_span,
        v_span,
    )
    n0, n_len = _depth_interval(
        n_span,
        sign,
        bool(mod.params.get("through", True)),
        float(mod.params.get("depth_mm", 0.0)),
    )
    return _axis_cylinder(cu, cv, n0, dia * 0.5, n_len, u_ax, v_ax, n_ax)


def apply_panel_modifiers_brep(
    solid: Any,
    width: float,
    height: float,
    depth: float,
    thickness_axis: int,
    modifiers: list[Any] | tuple[Any, ...] | None,
) -> tuple[Any, list[str]]:
    """Применяет все активные модификаторы к локальному B-Rep телу панели.

    Порядок строго детерминирован:
    1. Внешний контур (``corner_fillet``, ``corner_chamfer``, ``corner_notch``)
    2. Пазы и вырезы на гранях (``groove``, ``rect_cutout``, ``circle_cutout``)

    Возвращает ``(resulting_solid, error_messages)``. При сбое модификатора ошибка
    логируется с ``exc_info`` и возвращается в ``error_messages`` — без тихого скрытия.
    """
    if not modifiers:
        return solid, []

    dims = (float(width), float(height), float(depth))
    t_ax = int(thickness_axis) % 3
    parsed: list[PanelModifier] = []
    for raw in modifiers:
        m = normalize_modifier(raw)
        if m is not None and m.enabled:
            parsed.append(m)
    if not parsed:
        return solid, []

    ordered = [m for m in parsed if m.kind in CORNER_MODIFIER_KINDS] + [
        m for m in parsed if m.kind not in CORNER_MODIFIER_KINDS
    ]

    errors: list[str] = []
    cur = solid
    for mod in ordered:
        try:
            if mod.kind == "corner_fillet":
                cutter = _build_corner_fillet_cutter(mod, dims, t_ax)
            elif mod.kind == "corner_chamfer":
                cutter = _build_corner_chamfer_cutter(mod, dims, t_ax)
            elif mod.kind == "corner_notch":
                cutter = _build_corner_notch_cutter(mod, dims, t_ax)
            elif mod.kind == "groove":
                cutter = _build_groove_cutter(mod, dims, t_ax)
            elif mod.kind == "rect_cutout":
                cutter = _build_rect_cutout_cutter(mod, dims, t_ax)
            elif mod.kind == "circle_cutout":
                cutter = _build_circle_cutout_cutter(mod, dims, t_ax)
            else:
                cutter = None

            if cutter is None:
                errors.append(f"Обработка «{mod.display_title()}»: некорректные параметры для габаритов панели")
                continue

            next_solid = cur - cutter
            vol = float(getattr(next_solid, "volume", 1.0))
            if next_solid is None or not math.isfinite(vol) or vol <= 1e-3:
                errors.append(f"Обработка «{mod.display_title()}» привела к пустой B-Rep геометрии")
                continue
            cur = next_solid
        except Exception as exc:  # noqa: BLE001 — граница OpenCASCADE / build123d
            _log.exception("B-Rep modifier failed kind=%s uid=%s", mod.kind, mod.uid)
            errors.append(f"Сбой B-Rep для «{mod.display_title()}»: {exc}")

    return cur, errors
