"""3D-предпросмотр (OpenGL) и 2D-выноски (QPainter) режима постановки обработок панели."""

from __future__ import annotations

import math

import numpy as np
from OpenGL.GL import (
    GL_DEPTH_TEST,
    GL_TRUE,
    glDepthMask,
    glDisable,
    glEnable,
)
from PyQt6.QtCore import QRect
from PyQt6.QtGui import QColor, QFont, QPainter, QPen

from cad import math3d
from cad.room_geometry import SimpleMesh
from domain.machining_geom import (
    face_spans,
    is_plate_face,
    resolve_modifier_center_uv,
    uv_to_local_point,
)
from domain.machining_params import MACHINING_TYPE_TITLES
from infra.logging_setup import get_logger
from models.panel_modifiers import (
    CORNER_MODIFIER_KINDS,
    PanelModifier,
    default_plate_face,
    groove_modifier_local_box,
)
from ui.theme import current_theme

_log = get_logger("viewport")

# Цвета 3D-превью (RGB 0..1)
_FACE_VALID_FILL: tuple[float, float, float] = (0.14, 0.72, 0.96)
_FACE_VALID_EDGE: tuple[float, float, float] = (0.04, 0.56, 0.92)
_FACE_INVALID_FILL: tuple[float, float, float] = (0.94, 0.30, 0.22)
_FACE_INVALID_EDGE: tuple[float, float, float] = (0.90, 0.14, 0.14)
_PREVIEW_VALID_COL: tuple[float, float, float] = (0.08, 0.80, 0.54)
_PREVIEW_INVALID_COL: tuple[float, float, float] = (0.96, 0.24, 0.20)
_HIGHLIGHT_COL: tuple[float, float, float] = (1.0, 0.62, 0.08)
_GUIDE_LINE_COL: tuple[float, float, float] = (0.96, 0.72, 0.14)

_FACE_OFFSET_MM: float = 0.35


def _local_to_world(panel, lx: float, ly: float, lz: float) -> tuple[float, float, float]:
    """Переводит локальную точку панели в мировые координаты с учётом поворота."""
    if hasattr(panel, "local_to_world"):
        return panel.local_to_world(float(lx), float(ly), float(lz))
    return (float(panel.x) + float(lx), float(panel.y) + float(ly), float(panel.z) + float(lz))


def _face_world_pt(
    panel,
    face: str,
    u: float,
    v: float,
    depth_into: float = 0.0,
) -> tuple[float, float, float]:
    lx, ly, lz = uv_to_local_point(panel, face, u, v, depth_into=depth_into)
    return _local_to_world(panel, lx, ly, lz)


def _draw_face_highlight(
    vp,
    panel,
    face: str,
    fill_col: tuple[float, float, float],
    edge_col: tuple[float, float, float],
    *,
    fill_alpha: float = 0.24,
    edge_width: float = 2.0,
) -> None:
    """Рисует полупрозрачную заливку и рамку выбранной/наведённой грани панели."""
    u_span, v_span, _n_span = face_spans(panel, face)
    if u_span <= 1e-3 or v_span <= 1e-3:
        return
    p0 = _face_world_pt(panel, face, 0.0, 0.0, depth_into=-_FACE_OFFSET_MM)
    p1 = _face_world_pt(panel, face, u_span, 0.0, depth_into=-_FACE_OFFSET_MM)
    p2 = _face_world_pt(panel, face, u_span, v_span, depth_into=-_FACE_OFFSET_MM)
    p3 = _face_world_pt(panel, face, 0.0, v_span, depth_into=-_FACE_OFFSET_MM)
    if fill_alpha > 0.01:
        mesh = SimpleMesh()
        mesh.add_quad(p0, p1, p2, p3)
        vp._draw_simple_mesh(mesh, fill_col, alpha=fill_alpha)
    border = np.array([p0, p1, p1, p2, p2, p3, p3, p0], dtype=np.float32)
    vp._draw_lines(border, edge_col, edge_width)


def _loop_to_segments(pts: list[tuple[float, float, float]], *, closed: bool = True) -> list[tuple[float, float, float]]:
    segs: list[tuple[float, float, float]] = []
    n = len(pts)
    if n < 2:
        return segs
    for i in range(n - 1):
        segs.append(pts[i])
        segs.append(pts[i + 1])
    if closed and n >= 3:
        segs.append(pts[-1])
        segs.append(pts[0])
    return segs


def _rounded_rect_uv_loop(
    cu: float,
    cv: float,
    su: float,
    sv: float,
    radius: float,
    arc_steps: int = 6,
) -> list[tuple[float, float]]:
    """Возвращает 2D-контур прямоугольника со скруглёнными углами в координатах (u, v)."""
    hu, hv = su * 0.5, sv * 0.5
    r = max(0.0, min(float(radius), hu - 0.1, hv - 0.1))
    if r <= 0.2:
        return [
            (cu - hu, cv - hv),
            (cu + hu, cv - hv),
            (cu + hu, cv + hv),
            (cu - hu, cv + hv),
        ]
    corners = [
        (cu + hu - r, cv - hv + r, -math.pi * 0.5, 0.0),
        (cu + hu - r, cv + hv - r, 0.0, math.pi * 0.5),
        (cu - hu + r, cv + hv - r, math.pi * 0.5, math.pi),
        (cu - hu + r, cv - hv + r, math.pi, math.pi * 1.5),
    ]
    pts: list[tuple[float, float]] = []
    for cx, cy, a0, a1 in corners:
        for i in range(arc_steps + 1):
            ang = a0 + (a1 - a0) * (i / float(arc_steps))
            pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    return pts


def _build_modifier_wire_segments(panel, mod: PanelModifier) -> list[tuple[float, float, float]]:
    """Строит список вершин отрезков (попарно) 3D-фантома обработки на панели."""
    kind = str(mod.kind or "")
    p = mod.params or {}
    face = (
        mod.face
        if mod.face
        else default_plate_face(int(getattr(panel, "thickness_axis", 0)), mod.face_side)
    )
    u_span, v_span, n_span = face_spans(panel, face)
    segs: list[tuple[float, float, float]] = []

    if kind == "corner_fillet":
        r = max(1.0, float(p.get("radius_mm", 20.0)))
        u0 = 0.0 if mod.corner.startswith("u0") else u_span
        v0 = 0.0 if mod.corner.endswith("v0") else v_span
        du_sign = 1.0 if mod.corner.startswith("u0") else -1.0
        dv_sign = 1.0 if mod.corner.endswith("v0") else -1.0
        center_u = u0 + du_sign * r
        center_v = v0 + dv_sign * r
        # Дуга от точки на ребре v0 к точке на ребре u0
        a_u = math.atan2(v0 - center_v, (u0 + du_sign * r) - center_u)
        a_v = math.atan2((v0 + dv_sign * r) - center_v, u0 - center_u)
        diff = a_v - a_u
        if diff > math.pi:
            diff -= 2.0 * math.pi
        elif diff < -math.pi:
            diff += 2.0 * math.pi
        steps = 14
        arc_uv = [
            (center_u + r * math.cos(a_u + diff * (i / steps)), center_v + r * math.sin(a_u + diff * (i / steps)))
            for i in range(steps + 1)
        ]
        front_arc = [_face_world_pt(panel, face, u, v, -0.25) for u, v in arc_uv]
        back_arc = [_face_world_pt(panel, face, u, v, n_span + 0.25) for u, v in arc_uv]
        segs.extend(_loop_to_segments(front_arc, closed=False))
        segs.extend(_loop_to_segments(back_arc, closed=False))
        # Удаляемый угол + ребра глубины
        c_front = _face_world_pt(panel, face, u0, v0, -0.25)
        segs.extend([front_arc[0], c_front, c_front, front_arc[-1]])
        for idx in (0, steps // 2, steps):
            segs.extend([front_arc[idx], back_arc[idx]])
        return segs

    if kind == "corner_chamfer":
        du = max(1.0, float(p.get("d_u_mm", 30.0)))
        dv = max(1.0, float(p.get("d_v_mm", du)))
        u0 = 0.0 if mod.corner.startswith("u0") else u_span
        v0 = 0.0 if mod.corner.endswith("v0") else v_span
        du_sign = 1.0 if mod.corner.startswith("u0") else -1.0
        dv_sign = 1.0 if mod.corner.endswith("v0") else -1.0
        pu = (u0 + du_sign * du, v0)
        pv = (u0, v0 + dv_sign * dv)
        f_u = _face_world_pt(panel, face, pu[0], pu[1], -0.25)
        f_v = _face_world_pt(panel, face, pv[0], pv[1], -0.25)
        f_c = _face_world_pt(panel, face, u0, v0, -0.25)
        b_u = _face_world_pt(panel, face, pu[0], pu[1], n_span + 0.25)
        b_v = _face_world_pt(panel, face, pv[0], pv[1], n_span + 0.25)
        segs.extend([f_u, f_v, b_u, b_v, f_u, b_u, f_v, b_v, f_u, f_c, f_c, f_v])
        return segs

    if kind == "corner_notch":
        su = max(1.0, float(p.get("size_u_mm", 80.0)))
        sv = max(1.0, float(p.get("size_v_mm", 80.0)))
        through = bool(p.get("through", True))
        depth_mm = n_span if through else max(0.5, min(n_span, float(p.get("depth_mm", n_span))))
        u0 = 0.0 if mod.corner.startswith("u0") else u_span
        v0 = 0.0 if mod.corner.endswith("v0") else v_span
        du_sign = 1.0 if mod.corner.startswith("u0") else -1.0
        dv_sign = 1.0 if mod.corner.endswith("v0") else -1.0
        u1 = u0 + du_sign * su
        v1 = v0 + dv_sign * sv
        loop_uv = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
        top_pts = [_face_world_pt(panel, face, u, v, -0.25) for u, v in loop_uv]
        bot_pts = [_face_world_pt(panel, face, u, v, depth_mm) for u, v in loop_uv]
        segs.extend(_loop_to_segments(top_pts, closed=True))
        segs.extend(_loop_to_segments(bot_pts, closed=True))
        for a, b in zip(top_pts, bot_pts, strict=True):
            segs.extend([a, b])
        return segs

    if kind == "groove":
        if mod.mode == "edge":
            box = groove_modifier_local_box(
                mod,
                float(panel.width),
                float(panel.height),
                float(panel.depth),
                int(getattr(panel, "thickness_axis", 0)),
            )
            if box is not None:
                x0, y0, z0, gw, gh, gd = box
                x1, y1, z1 = x0 + gw, y0 + gh, z0 + gd
                c = [
                    _local_to_world(panel, x0, y0, z0),
                    _local_to_world(panel, x1, y0, z0),
                    _local_to_world(panel, x1, y1, z0),
                    _local_to_world(panel, x0, y1, z0),
                    _local_to_world(panel, x0, y0, z1),
                    _local_to_world(panel, x1, y0, z1),
                    _local_to_world(panel, x1, y1, z1),
                    _local_to_world(panel, x0, y1, z1),
                ]
                edges = [
                    (0, 1), (1, 2), (2, 3), (3, 0),
                    (4, 5), (5, 6), (6, 7), (7, 4),
                    (0, 4), (1, 5), (2, 6), (3, 7),
                ]
                for i, j in edges:
                    segs.extend([c[i], c[j]])
                return segs
        # Произвольный (в том числе наклонный) отрезок паза в 2D на рабочей грани
        su = float(p.get("start_u_mm", 0.0))
        sv = float(p.get("start_v_mm", 0.0))
        eu = float(p.get("end_u_mm", u_span))
        ev = float(p.get("end_v_mm", sv))
        du, dv = eu - su, ev - sv
        length = math.hypot(du, dv)
        if length < 1e-3:
            return segs
        w = max(0.5, float(p.get("width_mm", 4.0)))
        dep = max(0.5, min(n_span, float(p.get("depth_mm", 6.0))))
        px, py = -dv / length, du / length
        if mod.align == "left":
            o0, o1 = 0.0, w
        elif mod.align == "right":
            o0, o1 = -w, 0.0
        else:
            o0, o1 = -w * 0.5, w * 0.5
        loop_uv = [
            (su + px * o0, sv + py * o0),
            (eu + px * o0, ev + py * o0),
            (eu + px * o1, ev + py * o1),
            (su + px * o1, sv + py * o1),
        ]
        top_pts = [_face_world_pt(panel, face, u, v, -0.25) for u, v in loop_uv]
        bot_pts = [_face_world_pt(panel, face, u, v, dep) for u, v in loop_uv]
        segs.extend(_loop_to_segments(top_pts, closed=True))
        segs.extend(_loop_to_segments(bot_pts, closed=True))
        for a, b in zip(top_pts, bot_pts, strict=True):
            segs.extend([a, b])
        return segs

    if kind == "rect_cutout":
        cu, cv = resolve_modifier_center_uv(mod, u_span, v_span)
        su = max(1.0, float(p.get("size_u_mm", 100.0)))
        sv = max(1.0, float(p.get("size_v_mm", 80.0)))
        r = max(0.0, float(p.get("corner_radius_mm", 0.0)))
        through = bool(p.get("through", True))
        dep = n_span if through else max(0.5, min(n_span, float(p.get("depth_mm", n_span))))
        loop_uv = _rounded_rect_uv_loop(cu, cv, su, sv, r)
        top_pts = [_face_world_pt(panel, face, u, v, -0.25) for u, v in loop_uv]
        bot_pts = [_face_world_pt(panel, face, u, v, dep) for u, v in loop_uv]
        segs.extend(_loop_to_segments(top_pts, closed=True))
        segs.extend(_loop_to_segments(bot_pts, closed=True))
        step = max(1, len(top_pts) // 4)
        for i in range(0, len(top_pts), step):
            segs.extend([top_pts[i], bot_pts[i]])
        return segs

    if kind == "circle_cutout":
        cu, cv = resolve_modifier_center_uv(mod, u_span, v_span)
        rad = max(0.5, float(p.get("diameter_mm", 60.0)) * 0.5)
        through = bool(p.get("through", True))
        dep = n_span if through else max(0.5, min(n_span, float(p.get("depth_mm", n_span))))
        steps = 24
        loop_uv = [
            (cu + rad * math.cos(2.0 * math.pi * i / steps), cv + rad * math.sin(2.0 * math.pi * i / steps))
            for i in range(steps)
        ]
        top_pts = [_face_world_pt(panel, face, u, v, -0.25) for u, v in loop_uv]
        bot_pts = [_face_world_pt(panel, face, u, v, dep) for u, v in loop_uv]
        segs.extend(_loop_to_segments(top_pts, closed=True))
        segs.extend(_loop_to_segments(bot_pts, closed=True))
        for i in range(0, steps, 6):
            segs.extend([top_pts[i], bot_pts[i]])
        return segs

    return segs


def draw_machining_preview(vp) -> None:
    """Рисует 3D-фантом активной обработки, подсветку грани и выделенную обработку из свойств."""
    # 1. Подсветка обработки, выбранной в панели «Свойства» / «Структура»
    hl_panel = getattr(vp, "highlighted_modifier_panel", None)
    hl_uid = str(getattr(vp, "highlighted_modifier_uid", "") or "")
    if hl_panel is not None and hl_uid:
        for mod in getattr(hl_panel, "modifiers", None) or []:
            if str(getattr(mod, "uid", "")) == hl_uid:
                segs = _build_modifier_wire_segments(hl_panel, mod)
                if len(segs) >= 2:
                    glDisable(GL_DEPTH_TEST)
                    try:
                        vp._draw_lines(np.asarray(segs, dtype=np.float32), _HIGHLIGHT_COL, 2.8)
                    finally:
                        glEnable(GL_DEPTH_TEST)
                break

    if not getattr(vp, "machining_mode", False):
        return

    spec = getattr(vp, "machining_spec", None) or {}
    kind = str(spec.get("kind") or "")
    stage = int(getattr(vp, "machining_stage", 0) or 0)

    try:
        if stage == 1:
            h_panel = getattr(vp, "machining_hover_panel", None)
            h_face = str(getattr(vp, "machining_hover_face", "") or "")
            if h_panel is not None and h_face:
                valid_face = True
                if kind in CORNER_MODIFIER_KINDS and not is_plate_face(h_panel, h_face):
                    valid_face = False
                fill_c = _FACE_VALID_FILL if valid_face else _FACE_INVALID_FILL
                edge_c = _FACE_VALID_EDGE if valid_face else _FACE_INVALID_EDGE
                _draw_face_highlight(vp, h_panel, h_face, fill_c, edge_c, fill_alpha=0.26, edge_width=2.4)
            return

        panel = getattr(vp, "machining_panel", None)
        face = str(getattr(vp, "machining_face", "") or "")
        if panel is None or not face:
            return

        # Тонкая подсветка рабочей грани
        _draw_face_highlight(vp, panel, face, _FACE_VALID_FILL, _FACE_VALID_EDGE, fill_alpha=0.08, edge_width=1.6)

        glDisable(GL_DEPTH_TEST)
        try:
            # Направляющая траектории (2-точечный паз / вырез)
            start_uv = getattr(vp, "machining_start_uv", None)
            cur_uv = getattr(vp, "machining_cursor_uv", None)
            if start_uv is not None and cur_uv is not None:
                p_start = _face_world_pt(panel, face, start_uv[0], start_uv[1], -0.4)
                p_cur = _face_world_pt(panel, face, cur_uv[0], cur_uv[1], -0.4)
                vp._draw_lines(np.array([p_start, p_cur], dtype=np.float32), _GUIDE_LINE_COL, 2.2)

            mod = getattr(vp, "machining_preview_mod", None)
            if mod is not None:
                valid = bool(getattr(vp, "machining_preview_valid", True))
                col = _PREVIEW_VALID_COL if valid else _PREVIEW_INVALID_COL
                segs = _build_modifier_wire_segments(panel, mod)
                if len(segs) >= 2:
                    vp._draw_lines(np.asarray(segs, dtype=np.float32), col, 2.6)
        finally:
            glEnable(GL_DEPTH_TEST)
            glDepthMask(GL_TRUE)
    except Exception as exc:
        _log.debug("Ошибка отрисовки 3D-превью обработки панели: %s", exc)


def _format_mod_callout(mod: PanelModifier) -> str:
    """Короткая подпись параметров предпросмотра для 2D-выноски возле курсора."""
    p = mod.params or {}
    if mod.kind == "corner_fillet":
        return f"R = {float(p.get('radius_mm', 0)):g} мм"
    if mod.kind == "corner_chamfer":
        return f"D1 = {float(p.get('d_u_mm', 0)):g} × D2 = {float(p.get('d_v_mm', 0)):g} мм"
    if mod.kind == "corner_notch":
        dep = "насквозь" if p.get("through", True) else f"h={float(p.get('depth_mm', 0)):g}"
        return f"{float(p.get('size_u_mm', 0)):g} × {float(p.get('size_v_mm', 0)):g} мм ({dep})"
    if mod.kind == "groove":
        w = float(p.get("width_mm", 0))
        d = float(p.get("depth_mm", 0))
        if mod.mode == "segment":
            length = math.hypot(
                float(p.get("end_u_mm", 0)) - float(p.get("start_u_mm", 0)),
                float(p.get("end_v_mm", 0)) - float(p.get("start_v_mm", 0)),
            )
            return f"Паз {w:g}×{d:g} мм • L={length:.1f} мм • {mod.align}"
        return f"Паз {w:g}×{d:g} мм • отступ {float(p.get('offset_mm', 0)):g} мм"
    if mod.kind == "rect_cutout":
        dep = "насквозь" if p.get("through", True) else f"h={float(p.get('depth_mm', 0)):g}"
        return f"{float(p.get('size_u_mm', 0)):g} × {float(p.get('size_v_mm', 0)):g} мм ({dep})"
    if mod.kind == "circle_cutout":
        dep = "насквозь" if p.get("through", True) else f"h={float(p.get('depth_mm', 0)):g}"
        return f"Ø{float(p.get('diameter_mm', 0)):g} мм ({dep})"
    return mod.display_title()


def _draw_badge(
    painter: QPainter,
    x: int,
    y: int,
    line1: str,
    line2: str,
    accent: QColor,
    bg: QColor,
    border: QColor,
    text_col: QColor,
    dim_col: QColor,
) -> None:
    font1 = QFont(painter.font())
    font1.setPointSize(9)
    font1.setWeight(QFont.Weight.DemiBold)
    painter.setFont(font1)
    fm1 = painter.fontMetrics()
    w1, h1 = fm1.horizontalAdvance(line1), fm1.height()

    font2 = QFont(painter.font())
    font2.setPointSize(8)
    font2.setWeight(QFont.Weight.Normal)
    painter.setFont(font2)
    fm2 = painter.fontMetrics()
    w2 = fm2.horizontalAdvance(line2) if line2 else 0
    h2 = fm2.height() if line2 else 0

    pad_x, pad_y, stripe = 8, 5, 3
    bw = max(w1, w2) + pad_x * 2 + stripe
    bh = h1 + (h2 + 2 if line2 else 0) + pad_y * 2
    rect = QRect(x, y, bw, bh)

    painter.save()
    painter.setPen(QPen(border, 1))
    painter.setBrush(bg)
    painter.drawRoundedRect(rect, 4, 4)
    painter.fillRect(QRect(x + 1, y + 1, stripe, bh - 2), accent)

    painter.setFont(font1)
    painter.setPen(text_col)
    painter.drawText(x + stripe + pad_x, y + pad_y + fm1.ascent(), line1)
    if line2:
        painter.setFont(font2)
        painter.setPen(dim_col)
        painter.drawText(x + stripe + pad_x, y + pad_y + h1 + 2 + fm2.ascent(), line2)
    painter.restore()


def draw_machining_overlay(vp, painter: QPainter) -> None:
    """Рисует 2D-выноску у курсора и нижнюю HUD-строку режима обработки панели."""
    if not getattr(vp, "machining_mode", False):
        return
    c = current_theme()
    bg = QColor(c.bg_panel)
    bg.setAlpha(235)
    border = QColor(c.border)
    text_col = QColor(c.text)
    dim_col = QColor(c.text_dim)
    accent = QColor(c.accent)
    ok_col = QColor(c.success)
    err_col = QColor(c.error)

    spec = getattr(vp, "machining_spec", None) or {}
    kind = str(spec.get("kind") or "")
    scheme_name = str(spec.get("name") or MACHINING_TYPE_TITLES.get(kind, "Обработка"))
    stage = int(getattr(vp, "machining_stage", 0) or 0)
    vw = max(1, vp.width())
    vh = max(1, vp.height())

    # 1. Выноска у курсора на шаге 2
    mod = getattr(vp, "machining_preview_mod", None)
    panel = getattr(vp, "machining_panel", None)
    face = str(getattr(vp, "machining_face", "") or "")
    cur_uv = getattr(vp, "machining_cursor_uv", None)
    if stage == 2 and mod is not None and panel is not None and face and cur_uv is not None:
        wpt = _face_world_pt(panel, face, cur_uv[0], cur_uv[1], 0.0)
        try:
            dpr = float(vp.devicePixelRatioF())
            wx, wy, wz = math3d.project(wpt[0], wpt[1], wpt[2], vp._mvp, vp._vp_size)
            if 0.0 <= wz <= 1.0:
                sx = int(wx / dpr) + 16
                sy = int((vp._vp_size[3] - wy) / dpr) - 48
                valid = bool(getattr(vp, "machining_preview_valid", True))
                reason = str(getattr(vp, "machining_preview_reason", "") or "")
                snap_desc = str(getattr(vp, "machining_snap_desc", "") or "")
                line1 = _format_mod_callout(mod)
                line2 = reason if not valid else (snap_desc or f"Грань {face} • ЛКМ — применить")
                sx = max(8, min(vw - 220, sx))
                sy = max(8, min(vh - 76, sy))
                _draw_badge(
                    painter,
                    sx,
                    sy,
                    line1,
                    line2,
                    ok_col if valid else err_col,
                    bg,
                    border,
                    text_col,
                    dim_col if valid else err_col,
                )
        except Exception as exc:
            _log.debug("Не удалось спроецировать выноску обработки панели: %s", exc)

    # 2. Нижняя строка HUD (текущий шаг + горячие клавиши + прямой ввод)
    if stage == 1:
        need = "пласть детали" if kind in CORNER_MODIFIER_KINDS else "пласть или торец детали"
        hud_line1 = f"Обработка: {scheme_name} — Шаг 1/2: выберите {need}"
        hud_line2 = "ЛКМ — выбрать грань • Esc / ПКМ — выход"
    else:
        mode = str(spec.get("mode") or "")
        tips = ["ЛКМ — применить"]
        if kind in ("corner_chamfer", "corner_notch", "rect_cutout"):
            tips.append("R — поменять A↔B")
        if kind == "groove":
            tips.append("Tab — от кромки / по 2 точкам")
            if mode == "segment":
                tips.append("Space — выравнивание • Shift — орто")
        elif kind == "rect_cutout":
            tips.append("Tab — штамп / по 2 точкам • Q — якорь")
        elif kind == "corner_notch":
            tips.append("Tab — фикс. / точкой")
        tips.append("0-9 — ввод размера • Backspace — грань • Esc — выход")
        hud_line1 = f"Обработка: {scheme_name} — Шаг 2/2 ({getattr(panel, 'name', '')}, грань {face})"
        hud_line2 = " • ".join(tips)

    input_buf = str(getattr(vp, "machining_input_buf", "") or "")
    if input_buf:
        hud_line1 = f"Ввод: {input_buf}_   ({scheme_name})"
        hud_line2 = "Enter — применить • Backspace — стереть • Esc — сброс"

    _draw_badge(
        painter,
        14,
        max(8, vh - 56),
        hud_line1,
        hud_line2,
        accent if not input_buf else ok_col,
        bg,
        border,
        text_col,
        dim_col,
    )
