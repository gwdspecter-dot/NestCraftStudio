"""Отрисовка 3D-фантомов (1 или N панелей), выносок просветов и HUD ввода в стиле NestCraft."""

from __future__ import annotations

import numpy as np
from OpenGL.GL import (
    GL_BLEND,
    GL_DEPTH_TEST,
    GL_POLYGON_OFFSET_FILL,
    GL_TRUE,
    glDepthMask,
    glDisable,
    glEnable,
)
from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QPolygon
from cad import math3d
from cad.room_geometry import SimpleMesh
from domain.panel_niche import ClearanceCallout, NichePlacementResult
from domain.panel_placement import (
    PANEL_TYPE_TITLES,
    SPAN_DIM_LABELS,
    PanelBox,
    niche_z_align_label,
    stamp_anchor_label,
    thickness_side_label,
)
from domain.panel_placement_input import PlacementInputSpec
from infra.logging_setup import get_logger
from ui.theme import current_theme
from ui.viewport_core.guide_draw import draw_snap_marker_2d

_log = get_logger("viewport")

# Параметры визуализации 3D-фантома новой панели (RGB 0..1)
_GHOST_VALID_FILL: tuple[float, float, float] = (0.14, 0.72, 0.96)
_GHOST_VALID_EDGE: tuple[float, float, float] = (0.04, 0.52, 0.88)
_GHOST_INVALID_FILL: tuple[float, float, float] = (0.94, 0.34, 0.24)
_GHOST_INVALID_EDGE: tuple[float, float, float] = (0.90, 0.16, 0.16)
_GHOST_FILL_ALPHA: float = 0.36
_GHOST_XRAY_ALPHA: float = 0.26

# Цвета 3D-линий просветов (RGB 0..1)
_CALLOUT_LINE_COLOR: tuple[float, float, float] = (0.96, 0.58, 0.14)
_CALLOUT_MID_COLOR: tuple[float, float, float] = (0.18, 0.78, 0.44)
_CALLOUT_TICK_HALF_MM: float = 12.0


def _approx_panel_hit_normal(hit_pt: np.ndarray, panel) -> tuple[float, float, float]:
    """Возвращает приближённую внешнюю нормаль грани панели в точке попадания луча."""
    if hasattr(panel, "has_rotation") and panel.has_rotation() and hasattr(panel, "world_aabb"):
        mn, mx = panel.world_aabb()
        bmin = (float(mn[0]), float(mn[1]), float(mn[2]))
        bmax = (float(mx[0]), float(mx[1]), float(mx[2]))
    else:
        bmin = (float(panel.x), float(panel.y), float(panel.z))
        bmax = (
            float(panel.x + panel.width),
            float(panel.y + panel.height),
            float(panel.z + panel.depth),
        )

    best_dist = float("inf")
    best_normal = (0.0, 0.0, 1.0)
    for ax in range(3):
        d_min = abs(float(hit_pt[ax]) - bmin[ax])
        if d_min < best_dist:
            best_dist = d_min
            n = [0.0, 0.0, 0.0]
            n[ax] = -1.0
            best_normal = (n[0], n[1], n[2])
        d_max = abs(float(hit_pt[ax]) - bmax[ax])
        if d_max < best_dist:
            best_dist = d_max
            n = [0.0, 0.0, 0.0]
            n[ax] = 1.0
            best_normal = (n[0], n[1], n[2])
    return best_normal


def _callout_tick_axis(callout: ClearanceCallout) -> int:
    """Возвращает ось короткой засечки, перпендикулярной линии выноски."""
    return 0 if callout.axis == 1 else 1


def _preview_boxes(vp) -> tuple[PanelBox, ...]:
    """Возвращает все активные 3D-боксы предпросмотра (1 или N при делении проёма)."""
    niche_res: NichePlacementResult | None = getattr(vp, "panel_place_niche_result", None)
    if niche_res is not None:
        return niche_res.all_boxes
    box = getattr(vp, "panel_place_preview_box", None)
    return (box,) if box is not None else ()


def _is_see_through_view(vp) -> bool:
    """Возвращает True для X-Ray и каркасного вида, где фантом должен просвечивать сквозь панели."""
    return getattr(vp, "display_mode", "solid") in ("xray", "wireframe") or bool(
        getattr(vp, "wireframe_only", False)
    )


def draw_panel_place_preview(vp) -> None:
    """Рисует полупрозрачные 3D-фантомы (1 или N панелей), линию построения и 3D-выноски просветов."""
    if not getattr(vp, "panel_place_mode", False):
        return

    see_through = _is_see_through_view(vp)
    fill_alpha = _GHOST_XRAY_ALPHA if see_through else _GHOST_FILL_ALPHA
    wire_width = 1.8 if see_through else 1.6

    # На видах X-Ray и «Каркас» depth-prepass заполняет Z-буфер передними панелями,
    # поэтому фантом в глубине проёма рисуем поверх глубины, чтобы он был виден сквозь стенки.
    if see_through:
        glDisable(GL_DEPTH_TEST)
    try:
        # Направляющая линия от 1-й точки к курсору на 2-м шаге
        if (
            vp.panel_place_stage == 2
            and vp.panel_place_p1 is not None
            and vp.panel_place_cursor is not None
        ):
            line_pts = np.array(
                [vp.panel_place_p1, vp.panel_place_cursor],
                dtype=np.float32,
            )
            vp._draw_lines(line_pts, _GHOST_VALID_EDGE, 1.5)

        boxes = _preview_boxes(vp)
        for box in boxes:
            w = max(float(box.width), 0.5)
            h = max(float(box.height), 0.5)
            d = max(float(box.depth), 0.5)
            fill_col = _GHOST_VALID_FILL if box.valid else _GHOST_INVALID_FILL
            edge_col = _GHOST_VALID_EDGE if box.valid else _GHOST_INVALID_EDGE

            mesh = SimpleMesh()
            mesh.add_box(float(box.x), float(box.y), float(box.z), w, h, d)
            vp._draw_simple_mesh(mesh, fill_col, alpha=fill_alpha)
            vp._draw_box_wireframe(float(box.x), float(box.y), float(box.z), w, h, d, edge_col, wire_width)
    finally:
        glDisable(GL_POLYGON_OFFSET_FILL)
        glDisable(GL_BLEND)
        glDepthMask(GL_TRUE)
        if see_through:
            glEnable(GL_DEPTH_TEST)

    # 3D-линии выносок просветов в режиме «В проём» — поверх глубины, как у 3D-рулетки
    niche_res: NichePlacementResult | None = getattr(vp, "panel_place_niche_result", None)
    if niche_res is None or not niche_res.callouts:
        return

    glDisable(GL_DEPTH_TEST)
    try:
        for callout in niche_res.callouts:
            if callout.distance_mm < 0.5:
                continue
            p0 = np.array(callout.start, dtype=np.float32)
            p1 = np.array(callout.end, dtype=np.float32)
            t_ax = _callout_tick_axis(callout)
            tick = np.zeros(3, dtype=np.float32)
            tick[t_ax] = _CALLOUT_TICK_HALF_MM
            segs = np.array(
                [
                    p0,
                    p1,
                    p0 - tick,
                    p0 + tick,
                    p1 - tick,
                    p1 + tick,
                ],
                dtype=np.float32,
            )
            col = _CALLOUT_MID_COLOR if callout.is_midpoint else _CALLOUT_LINE_COLOR
            vp._draw_lines(segs, col, 1.8)
    finally:
        glEnable(GL_DEPTH_TEST)


def _get_overlay_colors(vp) -> tuple[QColor, QColor, QColor, QColor, QColor, QColor, QColor, QColor]:
    """Возвращает стандартную палитру 2D-оверлеев NestCraft из текущей темы."""
    c = current_theme()
    if hasattr(vp, "_overlay_palette"):
        bg, border, text_col, text_dim, accent, warn = vp._overlay_palette()
    else:
        bg = QColor(c.bg_panel)
        bg.setAlpha(242)
        border = QColor(c.border)
        text_col = QColor(c.text)
        text_dim = QColor(c.text_dim)
        accent = QColor(c.accent)
        warn = QColor(c.warning)
    return bg, border, text_col, text_dim, accent, warn, QColor(c.success), QColor(c.error)


def _draw_nestcraft_badge(
    painter: QPainter,
    rect: QRect,
    bg: QColor,
    border: QColor,
    stripe_col: QColor,
) -> None:
    """Рисует плашку в едином стиле оверлеев NestCraft: фон темы, рамка 1px, левый акцент 2px."""
    painter.setPen(QPen(border, 1.0))
    painter.setBrush(bg)
    painter.drawRoundedRect(rect, 3, 3)
    painter.fillRect(
        QRect(rect.x() + 1, rect.y() + 2, 2, max(1, rect.height() - 4)),
        stripe_col,
    )


def draw_panel_place_overlay(vp, painter: QPainter) -> None:
    """Рисует 2D-маркеры привязки, подписи просветов, выноску габаритов и HUD прямого ввода."""
    if not getattr(vp, "panel_place_mode", False) or vp.panel_place_config is None:
        return

    bg, border, text_col, text_dim, accent, warn, ok_col, err = _get_overlay_colors(vp)
    c = current_theme()

    dpr = float(vp.devicePixelRatioF())
    vp_size = vp._vp_size
    mvp = vp._mvp

    def _project_pt(pt: np.ndarray | tuple[float, float, float]) -> tuple[int, int] | None:
        try:
            wx, wy, wz = math3d.project(float(pt[0]), float(pt[1]), float(pt[2]), mvp, vp_size)
            if 0.0 <= wz <= 1.0:
                return int(wx / dpr), int((vp_size[3] - wy) / dpr)
        except Exception as exc:
            _log.debug("Ошибка проекции маркера постановки панели: %s", exc)
        return None

    # Маркер 1-й зафиксированной точки (в режиме «По 2 точкам»)
    if vp.panel_place_stage == 2 and vp.panel_place_p1 is not None:
        p1_scr = _project_pt(vp.panel_place_p1)
        if p1_scr is not None:
            px, py = p1_scr
            painter.setPen(QPen(warn, 2.0))
            fill_p1 = QColor(warn)
            fill_p1.setAlpha(60)
            painter.setBrush(fill_p1)
            painter.drawEllipse(QPoint(px, py), 6, 6)
            painter.setBrush(QColor(c.bg))
            painter.drawEllipse(QPoint(px, py), 2, 2)

    # Маркер текущей точки под курсором (единый стиль с drag_paste + маркер SnapEngine)
    cur_scr: tuple[int, int] | None = None
    snap_res = getattr(vp, "panel_place_snap_result", None)
    if snap_res is not None:
        draw_snap_marker_2d(painter, snap_res)
        cur_scr = (int(round(snap_res.screen_pos[0])), int(round(snap_res.screen_pos[1])))
    elif vp.panel_place_cursor is not None:
        cur_scr = _project_pt(vp.panel_place_cursor)
        if cur_scr is not None:
            cx, cy = cur_scr
            is_mag = bool(vp.panel_place_cursor_desc.startswith("Магнит"))
            col = warn if is_mag else accent
            painter.setPen(QPen(col, 1.8))
            fill_cur = QColor(col)
            fill_cur.setAlpha(50)
            painter.setBrush(fill_cur)
            if is_mag:
                poly = [
                    QPoint(cx, cy - 8),
                    QPoint(cx + 8, cy),
                    QPoint(cx, cy + 8),
                    QPoint(cx - 8, cy),
                ]
                painter.drawPolygon(QPolygon(poly))
            else:
                painter.drawEllipse(QPoint(cx, cy), 6, 6)
                painter.drawLine(cx - 10, cy, cx + 10, cy)
                painter.drawLine(cx, cy - 10, cx, cy + 10)

    # 2D-подписи живых выносок просветов (в режиме «В проём»)
    niche_res: NichePlacementResult | None = getattr(vp, "panel_place_niche_result", None)
    if niche_res is not None and niche_res.callouts:
        _draw_callout_badges(vp, painter, niche_res.callouts, _project_pt, bg, border, warn, ok_col, text_col)

    # Компактная выноска с габаритами будущего бокса (или пачки N панелей)
    box = vp.panel_place_preview_box
    if box is not None:
        boxes = _preview_boxes(vp)
        anchor_3d = boxes[len(boxes) // 2].center() if boxes else box.center()
        anchor_scr = _project_pt(anchor_3d) or cur_scr
        if anchor_scr is not None:
            _draw_box_tooltip(
                vp, painter, box, boxes, niche_res, anchor_scr,
                bg, border, text_col, text_dim, accent, ok_col, err,
            )

    # Строка прямого клавиатурного ввода (показывается при наборе или на шаге 2 ввода размеров)
    raw_input = str(getattr(vp, "panel_place_input_text", "") or "")
    dim_step = int(getattr(vp, "panel_place_dim_step", 0) or 0)
    locked_d1 = getattr(vp, "panel_place_locked_dim1", None)
    if raw_input or (dim_step == 1 and locked_d1 is not None):
        spec: PlacementInputSpec | None = getattr(vp, "panel_place_input_spec", None)
        _draw_direct_input_hud(
            vp, painter, raw_input, spec, dim_step, locked_d1,
            bg, border, text_col, text_dim, accent, ok_col, err,
        )


def _draw_box_tooltip(
    vp,
    painter: QPainter,
    box: PanelBox,
    boxes: tuple[PanelBox, ...],
    niche_res: NichePlacementResult | None,
    anchor_scr: tuple[int, int],
    bg: QColor,
    border: QColor,
    text_col: QColor,
    text_dim: QColor,
    accent: QColor,
    ok_col: QColor,
    err: QColor,
) -> None:
    cfg = vp.panel_place_config
    side_lbl = thickness_side_label(cfg.panel_type, cfg.thickness_side)
    count_prefix = f"{len(boxes)} шт. × " if len(boxes) >= 2 else ""
    line1 = f"{count_prefix}{box.width:.1f} × {box.height:.1f} × {box.depth:.1f} мм"
    is_mid = bool(niche_res is not None and niche_res.snapped_midpoint and box.valid)
    if not box.valid:
        line2 = box.reason or "Слишком малый размер"
    elif cfg.mode == "niche" and niche_res is not None:
        if len(boxes) >= 2:
            line2 = f"Равное деление • {niche_res.span_desc}"
        elif is_mid:
            line2 = f"ЦЕНТР проёма • {niche_res.span_desc}"
        elif cfg.panel_type == "frontal":
            line2 = f"{niche_z_align_label(cfg.niche_z_align)} • {niche_res.span_desc}"
        else:
            line2 = f"{niche_res.span_desc} • {side_lbl}"
    elif cfg.mode == "stamp":
        anc_lbl = stamp_anchor_label(cfg.stamp_anchor, cfg.panel_type)
        line2 = f"{anc_lbl} • {side_lbl}"
    else:
        line2 = side_lbl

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
    w2, h2 = fm2.horizontalAdvance(line2), fm2.height()

    stripe_w = 3
    pad_x, pad_y = 8, 4
    bw = max(w1, w2) + pad_x * 2 + stripe_w
    bh = h1 + h2 + pad_y * 2 + 2

    vw = max(1, vp.width())
    vh = max(1, vp.height())
    off_x = 16 if (niche_res is not None and niche_res.callouts) else 14
    bx = int(anchor_scr[0] + off_x)
    by = int(anchor_scr[1] - bh - 10)
    if bx + bw > vw - 8:
        bx = max(8, int(anchor_scr[0] - bw - off_x))
    if by < 8:
        by = min(vh - bh - 8, int(anchor_scr[1] + 16))
    bx = max(8, min(vw - bw - 8, bx))
    by = max(8, min(vh - bh - 8, by))

    rect = QRect(bx, by, bw, bh)
    stripe_col = err if not box.valid else (ok_col if is_mid else accent)
    _draw_nestcraft_badge(painter, rect, bg, border, stripe_col)

    tx = bx + stripe_w + pad_x
    painter.setFont(font1)
    painter.setPen(text_col if box.valid else err)
    painter.drawText(tx, by + pad_y + fm1.ascent(), line1)

    painter.setFont(font2)
    painter.setPen(err if not box.valid else text_dim)
    painter.drawText(tx, by + pad_y + h1 + 2 + fm2.ascent(), line2)


def _draw_callout_badges(
    vp,
    painter: QPainter,
    callouts: tuple[ClearanceCallout, ...],
    project_fn,
    bg: QColor,
    border: QColor,
    warn_col: QColor,
    ok_col: QColor,
    text_col: QColor,
) -> None:
    """Рисует экранные подписи просветов в едином стиле бейджей рулетки NestCraft."""
    font = QFont(painter.font())
    font.setPointSize(8)
    font.setWeight(QFont.Weight.DemiBold)
    painter.setFont(font)
    fm = painter.fontMetrics()

    compact = len(callouts) > 4
    stripe_w = 3
    pad_x, pad_y = 7, 3
    vw = max(1, vp.width())
    vh = max(1, vp.height())

    for callout in callouts:
        mid_3d = (
            0.5 * (callout.start[0] + callout.end[0]),
            0.5 * (callout.start[1] + callout.end[1]),
            0.5 * (callout.start[2] + callout.end[2]),
        )
        scr = project_fn(mid_3d)
        if scr is None:
            continue
        txt = f"{callout.distance_mm:g} мм" if compact else f"{callout.label}: {callout.distance_mm:g} мм"
        tw = fm.horizontalAdvance(txt)
        th = fm.height()
        bw = tw + pad_x * 2 + stripe_w
        bh = th + pad_y * 2
        bx = max(6, min(vw - bw - 6, scr[0] - bw // 2))
        by = max(6, min(vh - bh - 6, scr[1] - bh // 2))

        rect = QRect(bx, by, bw, bh)
        stripe_col = ok_col if callout.is_midpoint else warn_col
        _draw_nestcraft_badge(painter, rect, bg, border, stripe_col)

        painter.setPen(text_col)
        painter.drawText(
            rect.adjusted(pad_x + stripe_w, 0, -pad_x, 0),
            Qt.AlignmentFlag.AlignVCenter,
            txt,
        )


def _draw_direct_input_hud(
    vp,
    painter: QPainter,
    raw_input: str,
    spec: PlacementInputSpec | None,
    dim_step: int,
    locked_d1: float | None,
    bg: QColor,
    border: QColor,
    text_col: QColor,
    text_dim: QColor,
    accent: QColor,
    ok_col: QColor,
    err: QColor,
) -> None:
    """Рисует компактную панель прямого ввода внизу вьюпорта в стиле NestCraft."""
    cfg = vp.panel_place_config
    lbl1, lbl2 = SPAN_DIM_LABELS.get(cfg.panel_type, ("Размер 1, мм", "Размер 2, мм"))
    short1 = lbl1.split(",")[0]
    short2 = lbl2.split(",")[0]

    is_valid = bool(spec is not None and spec.is_valid)
    is_invalid = bool(spec is not None and spec.kind == "invalid")

    if dim_step == 1 and locked_d1 is not None and cfg.mode in ("two_point", "stamp"):
        line1 = f"{short1}: {locked_d1:g} мм  •  {short2}: {raw_input}_"
        action_hint = "Enter — поставить" if cfg.mode == "two_point" else "Enter — готово (затем ЛКМ)"
        if is_invalid and spec is not None and spec.error:
            line2 = f"{spec.error}  •  Esc — шаг назад"
        elif is_valid and spec is not None and spec.hint:
            line2 = f"{spec.hint}  •  {action_hint}  •  Esc — шаг назад"
        else:
            line2 = f"Введите 2-й размер (мм)  •  {action_hint}  •  Esc — шаг назад"
    else:
        if cfg.mode in ("two_point", "stamp"):
            line1 = f"{short1}: {raw_input}_"
            enter_hint = "Enter — далее ко 2-му размеру"
        else:
            line1 = f"Ввод: {raw_input}_"
            enter_hint = "Enter — применить"
        if is_valid and spec is not None:
            if cfg.mode in ("two_point", "stamp") and spec.dim2_mm is not None:
                enter_hint = "Enter — поставить" if cfg.mode == "two_point" else "Enter — задать размеры"
            line2 = f"{spec.hint}  •  {enter_hint}  •  Esc — очистить"
        elif is_invalid and spec is not None and spec.error:
            line2 = f"{spec.error}  •  Esc — очистить"
        else:
            line2 = f"{enter_hint}  •  Esc — очистить"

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
    w2, h2 = fm2.horizontalAdvance(line2), fm2.height()

    stripe_w = 3
    pad_x, pad_y = 10, 5
    bw = max(w1, w2) + pad_x * 2 + stripe_w
    bh = h1 + h2 + pad_y * 2 + 2
    bx = max(8, (vp.width() - bw) // 2)
    by = max(8, vp.height() - bh - 14)

    rect = QRect(bx, by, bw, bh)
    stripe_col = err if is_invalid else (ok_col if is_valid else accent)
    _draw_nestcraft_badge(painter, rect, bg, border, stripe_col)

    tx = bx + stripe_w + pad_x
    painter.setFont(font1)
    painter.setPen(text_col)
    painter.drawText(tx, by + pad_y + fm1.ascent(), line1)

    painter.setFont(font2)
    painter.setPen(err if is_invalid else text_dim)
    painter.drawText(tx, by + pad_y + h1 + 2 + fm2.ascent(), line2)


def format_panel_place_status(vp) -> str:
    """Формирует компактную строку подсказки в статусной строке вьюпорта."""
    cfg = vp.panel_place_config
    if not getattr(vp, "panel_place_mode", False) or cfg is None:
        return ""
    title = PANEL_TYPE_TITLES.get(cfg.panel_type, "Панель")
    side_lbl = thickness_side_label(cfg.panel_type, cfg.thickness_side)
    snap_part = f" | {vp.panel_place_cursor_desc}" if vp.panel_place_cursor_desc else ""
    raw_buf = str(getattr(vp, "panel_place_input_text", "") or "")
    input_part = f" | Ввод: {raw_buf}" if raw_buf else ""

    if cfg.mode == "niche":
        niche_res = vp.panel_place_niche_result
        if niche_res is not None:
            b = niche_res.box
            count_str = f"{len(niche_res.all_boxes)}× " if len(niche_res.all_boxes) >= 2 else ""
            dim_str = f"{count_str}{b.width:.1f}×{b.height:.1f}×{b.depth:.1f} мм"
            if cfg.panel_type == "frontal":
                extra = f"Положение Z: {niche_z_align_label(cfg.niche_z_align)} (Tab)"
            else:
                extra = f"Толщина: {side_lbl} (Space) | [ / ] — N шт. | Ввод: число / -число / /N"
            mid_tag = " | ЦЕНТР" if (niche_res.snapped_midpoint and len(niche_res.all_boxes) == 1) else ""
            return (
                f"В проём [{title}] {dim_str}{mid_tag}{input_part} | {extra}{snap_part} | "
                "ЛКМ/Enter — поставить | Esc — выход"
            )
        return (
            f"В проём [{title}]{input_part}: наведите курсор внутрь проёма | "
            "[ / ] или /N — деление на N равных | Esc — выход"
        )

    if cfg.mode == "stamp":
        anc_lbl = stamp_anchor_label(cfg.stamp_anchor, cfg.panel_type)
        box = vp.panel_place_preview_box
        dim_str = (
            f"{box.width:.0f}×{box.height:.0f}×{box.depth:.0f} мм"
            if box is not None
            else f"{cfg.stamp_dim1_mm:.0f}×{cfg.stamp_dim2_mm:.0f} мм"
        )
        return (
            f"Штамп [{title}] {dim_str}{input_part} | Толщина: {side_lbl} (Space) | "
            f"Угол: {anc_lbl} (Q / Tab){snap_part} | Ввод: размер1 → Enter → размер2 → Enter | Esc — выход"
        )

    if vp.panel_place_stage == 1:
        return (
            f"Постановка [{title}] (1/2): кликните 1-й угол | "
            f"Толщина: {side_lbl} (Space){snap_part} | Esc — выход"
        )

    box = vp.panel_place_preview_box
    step_hint = (
        "Ввод 2-го размера → Enter"
        if getattr(vp, "panel_place_dim_step", 0) == 1
        else "Ввод: размер1 → Enter → размер2 → Enter"
    )
    if box is not None:
        dim_str = f"{box.width:.1f} × {box.height:.1f} × {box.depth:.1f} мм"
        warn = f" ({box.reason})" if not box.valid and box.reason else ""
        return (
            f"Постановка [{title}] (2/2): {dim_str}{warn}{input_part} | "
            f"Толщина: {side_lbl} (Space) | {step_hint}{snap_part} | ПКМ/Esc — назад"
        )
    return (
        f"Постановка [{title}] (2/2): укажите 2-й угол или введите размер (Enter) | "
        f"Толщина: {side_lbl} (Space){snap_part} | ПКМ/Esc — назад"
    )
