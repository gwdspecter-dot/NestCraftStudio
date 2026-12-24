"""Отрисовка вспомогательных направляющих в PyOpenGL (overlay) и 2D-маркеров привязки (QPainter)."""

from __future__ import annotations

import math

import numpy as np
from OpenGL.GL import (
    GL_ALWAYS,
    GL_BLEND,
    GL_CLIP_DISTANCE0,
    GL_FALSE,
    GL_LESS,
    GL_ONE_MINUS_SRC_ALPHA,
    GL_SRC_ALPHA,
    GL_TRUE,
    glBlendFunc,
    glDepthFunc,
    glDepthMask,
    glDisable,
    glEnable,
)
from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QPolygon
from cad.guide_math import clip_infinite_line_to_rect_2d
from domain.snap_engine import SnapResult, SnapType
from models.guide import STANDARD_PLANE_IDS, GuideLine, WorkPlane, make_standard_workplane, plane_id_for_view
from ui.theme import current_theme

# Отступ обрезки бесконечных линий от габарита сцены (мм)
_GUIDE_CLIP_PAD_MM: float = 300.0
# Цвета направляющих в GL (RGBA 0..1)
_COLOR_ACTIVE_GUIDE: tuple[float, float, float, float] = (0.0, 0.902, 0.463, 0.95)
_COLOR_INACTIVE_GUIDE: tuple[float, float, float, float] = (0.0, 0.902, 0.463, 0.25)
_COLOR_PREVIEW_GUIDE: tuple[float, float, float, float] = (0.149, 0.776, 0.855, 0.95)
_COLOR_HOVER_EDGE: tuple[float, float, float, float] = (0.94, 0.24, 0.56, 0.95)


def _scene_world_bounds(vp) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Возвращает AABB сцены с запасом для обрезки бесконечных направляющих."""
    xs: list[float] = []
    ys: list[float] = []
    zs: list[float] = []
    for blk in getattr(vp, "blocks", None) or ():
        for p in getattr(blk, "panels", None) or ():
            if hasattr(p, "world_aabb"):
                mn, mx = p.world_aabb()
                xs.extend((float(mn[0]), float(mx[0])))
                ys.extend((float(mn[1]), float(mx[1])))
                zs.extend((float(mn[2]), float(mx[2])))
            else:
                xs.extend((float(p.x), float(p.x) + float(p.width)))
                ys.extend((float(p.y), float(p.y) + float(p.height)))
                zs.extend((float(p.z), float(p.z) + float(p.depth)))
    bf = getattr(vp, "bounding_frame", None)
    if bf is not None:
        mn, mx = bf.world_aabb()
        xs.extend((float(mn[0]), float(mx[0])))
        ys.extend((float(mn[1]), float(mx[1])))
        zs.extend((float(mn[2]), float(mx[2])))
    rw = getattr(vp, "room_workspace", None)
    if rw is not None:
        rf = getattr(rw, "room_frame", None)
        if rf is not None:
            for vtx in getattr(rf, "vertices", None) or ():
                xs.append(float(vtx.x))
                zs.append(float(vtx.z))
            if getattr(rf, "vertices", None):
                ys.append(float(getattr(rf, "floor_elevation_mm", 0.0)))
                ys.append(float(getattr(rf, "ceiling_height_mm", 2700.0)))

    if not xs:
        return (
            (-_GUIDE_CLIP_PAD_MM, -_GUIDE_CLIP_PAD_MM, -_GUIDE_CLIP_PAD_MM),
            (1200.0 + _GUIDE_CLIP_PAD_MM, 2200.0 + _GUIDE_CLIP_PAD_MM, 800.0 + _GUIDE_CLIP_PAD_MM),
        )
    return (
        (min(xs) - _GUIDE_CLIP_PAD_MM, min(ys) - _GUIDE_CLIP_PAD_MM, min(zs) - _GUIDE_CLIP_PAD_MM),
        (max(xs) + _GUIDE_CLIP_PAD_MM, max(ys) + _GUIDE_CLIP_PAD_MM, max(zs) + _GUIDE_CLIP_PAD_MM),
    )


def _plane_uv_clip_rect(
    plane: WorkPlane,
    bmin: tuple[float, float, float],
    bmax: tuple[float, float, float],
    *,
    guides: list[GuideLine] | tuple[GuideLine, ...] | None = None,
) -> tuple[float, float, float, float]:
    """Проецирует 8 углов AABB сцены в локальные ``(u, v)`` рабочей плоскости с учётом направляющих."""
    us: list[float] = []
    vs: list[float] = []
    for x in (bmin[0], bmax[0]):
        for y in (bmin[1], bmax[1]):
            for z in (bmin[2], bmax[2]):
                u, v = plane.world_to_local(x, y, z)
                us.append(u)
                vs.append(v)
    for g in guides or ():
        ou, ov = float(g.origin[0]), float(g.origin[1])
        us.extend((ou - _GUIDE_CLIP_PAD_MM, ou + _GUIDE_CLIP_PAD_MM))
        vs.extend((ov - _GUIDE_CLIP_PAD_MM, ov + _GUIDE_CLIP_PAD_MM))
        if g.end_point is not None:
            eu, ev = float(g.end_point[0]), float(g.end_point[1])
            us.extend((eu - _GUIDE_CLIP_PAD_MM, eu + _GUIDE_CLIP_PAD_MM))
            vs.extend((ev - _GUIDE_CLIP_PAD_MM, ev + _GUIDE_CLIP_PAD_MM))
    return (min(us), min(vs), max(us), max(vs))


def _dashed_segment_vertices_3d(
    p1: tuple[float, float, float],
    p2: tuple[float, float, float],
    dash_mm: float,
    gap_mm: float,
) -> list[tuple[float, float, float]]:
    """Разбивает 3D-отрезок на последовательность штрихов для GL_LINES."""
    dx = p2[0] - p1[0]
    dy = p2[1] - p1[1]
    dz = p2[2] - p1[2]
    total = math.sqrt(dx * dx + dy * dy + dz * dz)
    if total < 1e-4:
        return []
    step = max(2.0, dash_mm + gap_mm)
    # Ограничиваем число штрихов на одну линию, чтобы не нагружать CPU при сильном зуме
    max_dashes = 180
    if total / step > max_dashes:
        step = total / max_dashes
        dash_mm = step * 0.65
    ux, uy, uz = dx / total, dy / total, dz / total
    pts: list[tuple[float, float, float]] = []
    dist = 0.0
    while dist < total:
        d_end = min(total, dist + dash_mm)
        pts.append((p1[0] + ux * dist, p1[1] + uy * dist, p1[2] + uz * dist))
        pts.append((p1[0] + ux * d_end, p1[1] + uy * d_end, p1[2] + uz * d_end))
        dist += step
    return pts


def _guide_world_endpoints(
    guide: GuideLine,
    plane: WorkPlane,
    clip_rect: tuple[float, float, float, float],
) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
    if guide.kind == "segment" and guide.end_point is not None:
        return (
            plane.local_to_world(guide.origin[0], guide.origin[1]),
            plane.local_to_world(guide.end_point[0], guide.end_point[1]),
        )
    clipped = clip_infinite_line_to_rect_2d(
        guide.origin,
        guide.direction,
        clip_rect[0],
        clip_rect[1],
        clip_rect[2],
        clip_rect[3],
    )
    if clipped is None:
        return None
    return (
        plane.local_to_world(clipped[0][0], clipped[0][1]),
        plane.local_to_world(clipped[1][0], clipped[1][1]),
    )


def _active_plane_id_for_draw(vp) -> str:
    mgr = getattr(vp, "guide_manager", None)
    fallback = getattr(mgr, "active_plane_id", "XY_front") if mgr is not None else "XY_front"
    if getattr(vp, "is_ortho", False):
        return plane_id_for_view(getattr(vp, "view_name", "iso"), fallback=fallback)
    return fallback


def draw_guides_3d(vp) -> None:
    """Overlay-проход OpenGL для направляющих, подсветки базовой линии и ghost-предпросмотра."""
    mgr = getattr(vp, "guide_manager", None)
    if mgr is None:
        return
    guides_visible = bool(getattr(vp, "guides_visible", True))
    in_guide_mode = bool(getattr(vp, "guide_mode", False))
    preview_lines: list[GuideLine] = list(getattr(vp, "guide_preview_lines", None) or ())
    hover_edge = getattr(vp, "guide_hover_edge", None) if in_guide_mode else None

    if not guides_visible and not (in_guide_mode and (preview_lines or hover_edge is not None)):
        return

    bmin, bmax = _scene_world_bounds(vp)
    bf = getattr(vp, "bounding_frame", None)
    active_pid = _active_plane_id_for_draw(vp)
    cam_dist = max(200.0, float(getattr(vp, "camera_distance", 1800.0) or 1800.0))
    dash_mm = max(6.0, cam_dist * 0.011)
    gap_mm = max(4.0, cam_dist * 0.007)

    glDisable(GL_CLIP_DISTANCE0)
    glDepthMask(GL_FALSE)
    glDepthFunc(GL_ALWAYS)
    glEnable(GL_BLEND)
    glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
    try:
        vp._begin_line_batch()
        try:
            if guides_visible:
                plane_ids = list(dict.fromkeys(list(STANDARD_PLANE_IDS) + mgr.plane_ids()))
                for pid in plane_ids:
                    if not mgr.is_plane_visible(pid):
                        continue
                    guides = mgr.guides_for_plane(pid, only_visible=True)
                    if not guides:
                        continue
                    plane = make_standard_workplane(pid, bf)
                    clip_rect = _plane_uv_clip_rect(plane, bmin, bmax, guides=guides)
                    color = _COLOR_ACTIVE_GUIDE if pid == active_pid else _COLOR_INACTIVE_GUIDE
                    pts: list[tuple[float, float, float]] = []
                    for g in guides:
                        seg = _guide_world_endpoints(g, plane, clip_rect)
                        if seg is None:
                            continue
                        pts.extend(_dashed_segment_vertices_3d(seg[0], seg[1], dash_mm, gap_mm))
                    if pts:
                        vp._draw_lines(np.array(pts, dtype=np.float32), color)

            if in_guide_mode:
                active_plane = make_standard_workplane(active_pid, bf)
                active_clip = _plane_uv_clip_rect(active_plane, bmin, bmax, guides=preview_lines)

                if hover_edge is not None and getattr(vp, "guide_state", "IDLE") == "IDLE":
                    h_orig, h_dir, _sid, _desc = hover_edge
                    clipped = clip_infinite_line_to_rect_2d(
                        h_orig, h_dir, active_clip[0], active_clip[1], active_clip[2], active_clip[3]
                    )
                    if clipped is not None:
                        w1 = active_plane.local_to_world(clipped[0][0], clipped[0][1])
                        w2 = active_plane.local_to_world(clipped[1][0], clipped[1][1])
                        vp._draw_lines(np.array([w1, w2], dtype=np.float32), _COLOR_HOVER_EDGE)

                if preview_lines:
                    p_pts: list[tuple[float, float, float]] = []
                    for pg in preview_lines:
                        seg = _guide_world_endpoints(pg, active_plane, active_clip)
                        if seg is None:
                            continue
                        p_pts.extend(
                            _dashed_segment_vertices_3d(
                                seg[0], seg[1], dash_mm * 0.75, gap_mm * 0.55
                            )
                        )
                    if p_pts:
                        vp._draw_lines(np.array(p_pts, dtype=np.float32), _COLOR_PREVIEW_GUIDE)
        finally:
            vp._flush_line_batch()
    finally:
        glDisable(GL_BLEND)
        glDepthMask(GL_TRUE)
        glDepthFunc(GL_LESS)


def draw_snap_marker_2d(painter: QPainter, snap: SnapResult) -> None:
    """Рисует экранный маркер привязки фиксированного размера 9 px по типу ``SnapType``."""
    sx = int(round(float(snap.screen_pos[0])))
    sy = int(round(float(snap.screen_pos[1])))
    r = 5

    if snap.snap_type == SnapType.INTERSECTION:
        col = QColor(245, 70, 50)
        painter.setPen(QPen(col, 2.0))
        painter.drawLine(sx - r, sy - r, sx + r, sy + r)
        painter.drawLine(sx - r, sy + r, sx + r, sy - r)
        return

    if snap.snap_type == SnapType.VERTEX:
        col = QColor(255, 175, 25)
        painter.setPen(QPen(col, 2.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(sx - r + 1, sy - r + 1, (r - 1) * 2, (r - 1) * 2)
        return

    if snap.snap_type == SnapType.MIDPOINT:
        col = QColor(38, 198, 218)
        painter.setPen(QPen(col, 2.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        poly = QPolygon([QPoint(sx, sy - r), QPoint(sx + r, sy + r - 1), QPoint(sx - r, sy + r - 1)])
        painter.drawPolygon(poly)
        return

    if snap.snap_type == SnapType.PERPENDICULAR:
        col = QColor(175, 110, 255)
        painter.setPen(QPen(col, 2.0))
        painter.drawLine(sx - r, sy + r - 1, sx + r, sy + r - 1)
        painter.drawLine(sx, sy - r + 1, sx, sy + r - 1)
        painter.drawLine(sx, sy, sx + r - 1, sy)
        painter.drawLine(sx + r - 1, sy, sx + r - 1, sy + r - 1)
        return

    if snap.snap_type == SnapType.GUIDE_EDGE:
        col = QColor(0, 230, 118)
        painter.setPen(QPen(col, 2.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        poly = QPolygon([QPoint(sx, sy - r), QPoint(sx + r, sy), QPoint(sx, sy + r), QPoint(sx - r, sy)])
        painter.drawPolygon(poly)
        return

    # GRID
    col = QColor(140, 150, 165)
    painter.setPen(QPen(col, 1.5))
    painter.setBrush(col)
    painter.drawEllipse(QPoint(sx, sy), 2, 2)


def draw_guides_overlay(vp, painter: QPainter) -> None:
    """Рисует 2D-маркер привязки и компактный тултип у курсора в ``paintEvent``."""
    if not getattr(vp, "guide_mode", False):
        return

    snap: SnapResult | None = getattr(vp, "guide_snap_result", None)
    if snap is not None:
        draw_snap_marker_2d(painter, snap)

    state = getattr(vp, "guide_state", "IDLE")
    buf = str(getattr(vp, "guide_input_buf", "") or "")
    off_mm = float(getattr(vp, "guide_preview_offset_mm", 0.0) or 0.0)
    last_pos = getattr(vp, "last_mouse_pos", None)
    if last_pos is None or last_pos.isNull():
        return

    lines: list[str] = []
    if state == "DRAG_PARALLEL":
        if buf:
            spec = getattr(vp, "guide_input_spec", None)
            if spec is not None and spec.kind == "offset" and spec.value_mm is not None:
                lines.append(f"{buf} = {spec.value_mm:g} мм")
            elif spec is not None and spec.kind == "divide" and spec.divide_count is not None:
                lines.append(f"Деление {buf} ({spec.divide_count - 1} лин.)")
            elif spec is not None and spec.kind == "invalid":
                lines.append(f"{buf} ({spec.error})")
            else:
                lines.append(buf)
        else:
            lines.append(f"{off_mm:.1f} мм")
    elif state == "DRAG_ANGLE" and snap is not None:
        lines.append(f"Точка 2: {snap.label}" if snap.label else "Точка 2")
    elif snap is not None and snap.label:
        lines.append(snap.label)
    elif getattr(vp, "guide_hover_edge", None) is not None:
        lines.append(str(vp.guide_hover_edge[3] or "Базовая линия"))

    if not lines:
        return

    theme = current_theme()
    text = " | ".join(lines)
    font = QFont("Segoe UI", 9)
    painter.setFont(font)
    fm = painter.fontMetrics()
    pad_x, pad_y = 8, 4
    tw = fm.horizontalAdvance(text) + pad_x * 2
    th = fm.height() + pad_y * 2

    tx = min(max(8, last_pos.x() + 16), max(8, vp.width() - tw - 8))
    ty = min(max(8, last_pos.y() + 18), max(8, vp.height() - th - 8))
    rect = QRect(tx, ty, tw, th)

    bg = QColor(theme.bg_panel)
    bg.setAlpha(232)
    border = QColor(theme.accent)
    painter.setPen(QPen(border, 1.0))
    painter.setBrush(bg)
    painter.drawRoundedRect(rect, 4, 4)

    painter.setPen(QColor(theme.text))
    painter.drawText(rect.adjusted(pad_x, 0, -pad_x, 0), Qt.AlignmentFlag.AlignVCenter, text)
