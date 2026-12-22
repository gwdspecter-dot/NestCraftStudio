# -*- coding: utf-8 -*-
"""Интерактивный 3D ViewCube в стиле NestCraft Studio (рендер QPainter + фасад геометрии)."""

from __future__ import annotations

import math
from typing import Any

from ui.theme import current_theme
from ui.viewcube_geometry import (
    ANIM_MS,
    CHAMFER,
    CUBE_MARGIN,
    CUBE_SIZE,
    FACE_CAPTIONS,
    FACE_NORMALS,
    FACE_TARGETS,
    HOME_BTN_SIZE,
    ISO_TARGET,
    ORTHO_HALF_TAN,
    CubeLayout,
    _angles_from_direction,
    _blend_angles,
    _corner_bevel_tri_3d,
    _corner_points,
    _dist_point_to_segment,
    _edge_bevel_quad_3d,
    _edge_definitions,
    _edge_midpoints,
    _face_vertices,
    _point_in_poly,
    _rot_matrix,
    blend_projection_matrices,
    build_drawable,
    face_label_affine_transform,
    hit_test,
    is_in_viewcube_region,
    layout_for_widget,
    pan_for_pivot,
    pivot_from_pan,
    project_point,
    target_for_hit,
)

__all__ = [
    "ANIM_MS",
    "CHAMFER",
    "CUBE_MARGIN",
    "CUBE_SIZE",
    "CubeLayout",
    "FACE_CAPTIONS",
    "FACE_NORMALS",
    "FACE_TARGETS",
    "HOME_BTN_SIZE",
    "ISO_TARGET",
    "ORTHO_HALF_TAN",
    "_angles_from_direction",
    "_blend_angles",
    "_corner_bevel_tri_3d",
    "_corner_points",
    "_dist_point_to_segment",
    "_edge_bevel_quad_3d",
    "_edge_definitions",
    "_edge_midpoints",
    "_face_vertices",
    "_point_in_poly",
    "_rot_matrix",
    "blend_projection_matrices",
    "build_drawable",
    "draw_viewcube",
    "face_label_affine_transform",
    "hit_test",
    "is_in_viewcube_region",
    "layout_for_widget",
    "pan_for_pivot",
    "pivot_from_pan",
    "project_point",
    "target_for_hit",
]


def _is_dark_ui_theme() -> bool:
    try:
        return current_theme().name == "dark"
    except (ImportError, AttributeError, RuntimeError):
        return False


def _shade_slate(shade: float, depth: float, dark_mode: bool, role: str) -> tuple[int, int, int]:
    """Архитектурный сатиновый металл/керамика в духе NestCraft (без «радуги»)."""
    # Комбинируем студийное освещение (shade) и фронтальную глубину (depth)
    k = max(0.0, min(1.0, 0.58 * float(shade) + 0.42 * max(0.0, float(depth))))
    if dark_mode:
        # Благородный тёмно-графитовый алюминий для Dark-темы
        if role == "face":
            base = 64 + int(k * 36)
        elif role == "edge":
            base = 52 + int(k * 30)
        else:
            base = 44 + int(k * 26)
        return max(0, base - 4), base, min(255, base + 7)
    # Чистый архитектурный светло-серый алюминий для Light-темы (как панели NestCraft #eef0f3 / #e4e7ec)
    if role == "face":
        base = 216 + int(k * 32)
    elif role == "edge":
        base = 196 + int(k * 28)
    else:
        base = 178 + int(k * 26)
    return max(0, base - 4), base, min(255, base + 6)


def draw_viewcube(
    painter,
    rot_x: float,
    rot_y: float,
    width: int,
    height: int,
    hover: tuple[str, str] | None = None,
) -> dict[str, Any]:
    """Рисует современный фасочный 3D ViewCube в едином стиле NestCraft Studio."""
    from PyQt6.QtCore import QPointF, Qt
    from PyQt6.QtGui import (
        QBrush,
        QColor,
        QFont,
        QLinearGradient,
        QPainterPath,
        QPen,
        QRadialGradient,
    )

    layout = layout_for_widget(width, height)
    drawable = build_drawable(rot_x, rot_y, layout)
    dark_mode = _is_dark_ui_theme()

    # 1. Мягкая радиальная тень под кубом — без громоздкой прямоугольной карточки
    shadow_r = layout.half * 1.48
    shadow_grad = QRadialGradient(layout.cx, layout.cy + 4.0, shadow_r)
    shadow_grad.setColorAt(0.0, QColor(15, 23, 42, 34))
    shadow_grad.setColorAt(0.68, QColor(15, 23, 42, 14))
    shadow_grad.setColorAt(1.0, QColor(15, 23, 42, 0))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(shadow_grad))
    painter.drawEllipse(
        QPointF(layout.cx, layout.cy + 4.0),
        shadow_r,
        shadow_r,
    )

    # 2. Тонкое архитектурное кольцо компаса с 4 рисками
    ring_r = layout.half + 10.5
    ring_col = QColor(100, 116, 139, 92) if not dark_mode else QColor(148, 163, 184, 80)
    painter.setPen(QPen(ring_col, 1.0))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(QPointF(layout.cx, layout.cy), ring_r, ring_r)
    for deg in (0, 90, 180, 270):
        rad = math.radians(deg + float(rot_y))
        rx_u, ry_u = math.cos(rad), math.sin(rad)
        p1 = QPointF(layout.cx + rx_u * (ring_r - 3.0), layout.cy + ry_u * (ring_r - 3.0))
        p2 = QPointF(layout.cx + rx_u * (ring_r + 2.5), layout.cy + ry_u * (ring_r + 2.5))
        painter.drawLine(p1, p2)

    # 3. Собираем все видимые фасеты (6 граней + 12 фасок рёбер + 8 фасок углов)
    #    в единый список без взаимного перекрытия.
    seam_col = QColor(100, 116, 139, 170) if not dark_mode else QColor(71, 85, 105, 220)
    hover_face_pen = QPen(QColor(0, 120, 212), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    hover_bevel_pen = QPen(QColor(249, 115, 22), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    idle_pen = QPen(seam_col, 1.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)

    facets_to_draw: list[tuple[float, str, dict[str, Any]]] = []
    for f in drawable["faces"]:
        if f.get("visible", f["depth"] > 0.02):
            facets_to_draw.append((float(f["depth"]), "face", f))
    for e in drawable["edges"]:
        if e.get("visible", e["depth"] > 0.015):
            facets_to_draw.append((float(e["depth"]), "edge", e))
    for c in drawable["corners"]:
        if c.get("visible", c["depth"] > 0.015):
            facets_to_draw.append((float(c["depth"]), "corner", c))

    facets_to_draw.sort(key=lambda item: item[0])

    for _depth, role, item in facets_to_draw:
        poly = item["poly"]
        if len(poly) < 3:
            continue
        path = QPainterPath()
        path.moveTo(poly[0][0], poly[0][1])
        for p in poly[1:]:
            path.lineTo(p[0], p[1])
        path.closeSubpath()

        is_hover = hover == (role, item["id"])
        ys = [p[1] for p in poly]
        xs = [p[0] for p in poly]
        gx0, gy0 = 0.5 * (min(xs) + max(xs)), min(ys)
        gx1, gy1 = gx0, max(ys)

        if is_hover and role == "face":
            # Фирменный синий акцент NestCraft (#38bdf8 -> #0078d4)
            grad = QLinearGradient(gx0, gy0, gx1, gy1)
            grad.setColorAt(0.0, QColor(56, 189, 248, 245))
            grad.setColorAt(1.0, QColor(0, 120, 212, 245))
            painter.setBrush(QBrush(grad))
            painter.setPen(hover_face_pen)
            painter.drawPath(path)
        elif is_hover and role in ("edge", "corner"):
            # Фирменный тёпло-оранжевый акцент NestCraft (logo #f9984f / push-pull #f97316)
            grad = QLinearGradient(gx0, gy0, gx1, gy1)
            grad.setColorAt(0.0, QColor(251, 146, 60, 245))
            grad.setColorAt(1.0, QColor(249, 115, 22, 245))
            painter.setBrush(QBrush(grad))
            painter.setPen(hover_bevel_pen)
            painter.drawPath(path)
        else:
            r, g, b = _shade_slate(item.get("shade", 0.5), item["depth"], dark_mode, role)
            grad = QLinearGradient(gx0, gy0, gx1, gy1)
            grad.setColorAt(0.0, QColor(min(255, r + 9), min(255, g + 9), min(255, b + 9), 246))
            grad.setColorAt(1.0, QColor(max(0, r - 8), max(0, g - 8), max(0, b - 8), 246))
            painter.setBrush(QBrush(grad))
            painter.setPen(idle_pen)
            painter.drawPath(path)

    # 4. Подписи видимых граней, жёстко привязанные к 3D-плоскости каждой грани
    qtransform_cls: Any = None
    try:
        from PyQt6.QtGui import QTransform as _QTransform

        qtransform_cls = _QTransform
    except ImportError:
        qtransform_cls = None
    can_plane_text = (
        qtransform_cls is not None
        and hasattr(painter, "save")
        and hasattr(painter, "restore")
        and hasattr(painter, "setTransform")
        and hasattr(painter, "scale")
        and hasattr(painter, "translate")
        and hasattr(QPainterPath, "addText")
    )
    face_half_extent = 64.0
    max_label_w = 108.0
    max_label_h = 44.0

    for f in drawable["faces"]:
        if not f.get("visible", f["depth"] > 0.02):
            continue
        depth = float(f["depth"])
        if depth < 0.14:
            continue
        is_hover = hover == ("face", f["id"])
        alpha = 250 if is_hover else max(0, min(238, int(250 * (depth - 0.12) / 0.34)))
        if alpha < 30:
            continue
        caption = f.get("caption", f["label"].upper())
        if is_hover:
            text_col = QColor(255, 255, 255, alpha)
        elif dark_mode:
            text_col = QColor(226, 232, 240, alpha)
        else:
            text_col = QColor(30, 41, 59, alpha)

        poly = f["poly"]
        mat = face_label_affine_transform(poly, face_half_extent) if can_plane_text else None
        if mat is not None:
            font = QFont()
            font.setPixelSize(20)
            font.setBold(True)
            text_path = QPainterPath()
            text_path.addText(0.0, 0.0, font, caption)
            br = text_path.boundingRect()
            if br.width() > 1e-3 and br.height() > 1e-3:
                clip_path = QPainterPath()
                clip_path.moveTo(poly[0][0], poly[0][1])
                for p in poly[1:]:
                    clip_path.lineTo(p[0], p[1])
                clip_path.closeSubpath()

                fit = min(1.0, max_label_w / br.width(), max_label_h / br.height())
                painter.save()
                if hasattr(painter, "setClipPath"):
                    painter.setClipPath(clip_path)
                painter.setTransform(qtransform_cls(*mat), True)
                painter.scale(fit, fit)
                painter.translate(-br.center().x(), -br.center().y())
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(text_col))
                painter.drawPath(text_path)
                painter.restore()
                continue

        # Совместимый фолбэк для упрощённых тестовых painter-заглушек без QTransform
        font = QFont()
        font.setPointSize(7 if len(caption) >= 6 else 8)
        font.setBold(True)
        painter.setFont(font)
        cx_f, cy_f = f["center"]
        painter.setPen(text_col)
        painter.drawText(
            int(round(cx_f - 26)),
            int(round(cy_f - 8)),
            52,
            16,
            int(Qt.AlignmentFlag.AlignCenter),
            caption,
        )

    # 5. Синхронизированная 3D-триада осей X / Y / Z (слева-снизу от куба)
    axis_font = QFont()
    axis_font.setPointSize(7)
    axis_font.setBold(True)
    painter.setFont(axis_font)
    axes_list = drawable.get("axes", ())
    if axes_list:
        ox0, oy0 = axes_list[0]["start"]
        painter.setBrush(QBrush(QColor(15, 23, 42, 200) if not dark_mode else QColor(226, 232, 240, 220)))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(ox0, oy0), 2.3, 2.3)

    for ax in axes_list:
        sx, sy = ax["start"]
        ex, ey = ax["end"]
        r, g, b = ax["rgb"]
        depth = float(ax["depth"])
        alpha = 165 if depth < -0.15 else 245
        col = QColor(r, g, b, alpha)
        painter.setPen(QPen(col, 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(sx, sy), QPointF(ex, ey))
        # Мини-точка на конце оси и аккуратная буква
        painter.setBrush(QBrush(col))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(ex, ey), 2.0, 2.0)

        dx, dy = ex - sx, ey - sy
        norm = max(math.hypot(dx, dy), 1e-3)
        lx = ex + (dx / norm) * 6.5
        ly = ey + (dy / norm) * 6.5
        painter.setPen(col.darker(115) if not dark_mode else col.lighter(115))
        painter.drawText(
            int(round(lx - 6)),
            int(round(ly - 6)),
            12,
            12,
            int(Qt.AlignmentFlag.AlignCenter),
            ax["axis"],
        )

    # 6. Кнопка «Домой» с векторной иконкой домика (в стиле ui/icons/*.svg)
    hx, hy, hw, hh = layout.home_rect
    is_home = hover == ("home", "home")
    if is_home:
        home_bg = QColor(0, 120, 212, 240)
        home_border = QColor(14, 165, 233)
        icon_col = QColor(255, 255, 255)
    elif dark_mode:
        home_bg = QColor(45, 45, 45, 228)
        home_border = QColor(71, 85, 105, 220)
        icon_col = QColor(226, 232, 240)
    else:
        home_bg = QColor(247, 248, 250, 235)
        home_border = QColor(197, 202, 211, 235)
        icon_col = QColor(51, 65, 85)

    painter.setBrush(QBrush(home_bg))
    painter.setPen(QPen(home_border, 1.1))
    painter.drawRoundedRect(int(round(hx)), int(round(hy)), int(round(hw)), int(round(hh)), 7, 7)

    # Векторный контур домика внутри home_rect
    hcx = hx + hw * 0.5
    hcy = hy + hh * 0.5
    house_pen = QPen(icon_col, 1.55, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(house_pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    roof = QPainterPath()
    roof.moveTo(hcx - 6.0, hcy - 0.5)
    roof.lineTo(hcx, hcy - 6.0)
    roof.lineTo(hcx + 6.0, hcy - 0.5)
    painter.drawPath(roof)
    walls = QPainterPath()
    walls.moveTo(hcx - 4.4, hcy - 1.5)
    walls.lineTo(hcx - 4.4, hcy + 5.2)
    walls.lineTo(hcx - 1.4, hcy + 5.2)
    walls.lineTo(hcx - 1.4, hcy + 2.0)
    walls.lineTo(hcx + 1.4, hcy + 2.0)
    walls.lineTo(hcx + 1.4, hcy + 5.2)
    walls.lineTo(hcx + 4.4, hcy + 5.2)
    walls.lineTo(hcx + 4.4, hcy - 1.5)
    painter.drawPath(walls)

    drawable["layout"] = layout
    return drawable
