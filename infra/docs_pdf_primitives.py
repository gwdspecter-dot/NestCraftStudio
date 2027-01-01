"""Векторные примитивы PDF/предпросмотра: рамка, штамп NestCraft, метки кромок и пиктограммы операций.

Слой ``infra/`` — использует ``PyQt6.QtGui`` (``QPainter``, ``QPdfWriter``, ``QPageLayout``),
без OpenGL и виджетов. Все координаты рисования — в логических миллиметрах листа.
"""

from __future__ import annotations

import math
from datetime import date
from pathlib import Path

from PyQt6.QtCore import QMarginsF, QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QPageLayout,
    QPageSize,
    QPainter,
    QPainterPath,
    QPdfWriter,
    QPen,
    QPolygonF,
)

from domain.spec_models import EdgeSideInfo, OperationFlags
from infra.docs_profiles import DocsProfile

PDF_DPI: int = 300
MM_PER_INCH: float = 25.4


def page_size_mm(size_code: str, *, landscape: bool) -> tuple[float, float]:
    """Возвращает ``(width_mm, height_mm)`` для формата A4 / A3."""
    if str(size_code or "A4").upper() == "A3":
        w, h = 297.0, 420.0
    else:
        w, h = 210.0, 297.0
    return (h, w) if landscape else (w, h)


def configure_pdf_writer(writer: QPdfWriter, size_code: str, *, landscape: bool) -> tuple[float, float]:
    """Настраивает формат страницы, ориентацию, нулевые поля и 300 DPI для ``QPdfWriter``."""
    page_id = QPageSize.PageSizeId.A3 if str(size_code or "A4").upper() == "A3" else QPageSize.PageSizeId.A4
    orient = QPageLayout.Orientation.Landscape if landscape else QPageLayout.Orientation.Portrait
    layout = QPageLayout(
        QPageSize(page_id),
        orient,
        QMarginsF(0.0, 0.0, 0.0, 0.0),
        QPageLayout.Unit.Millimeter,
    )
    writer.setPageLayout(layout)
    writer.setResolution(PDF_DPI)
    return page_size_mm(size_code, landscape=landscape)


def scale_painter_to_mm(painter: QPainter, target_width_px: float, page_w_mm: float) -> float:
    """Масштабирует ``QPainter`` так, чтобы 1 единица координат равнялась 1 мм листа."""
    scale = target_width_px / max(1.0, page_w_mm)
    painter.scale(scale, scale)
    return scale


def _painter_dpi(painter: QPainter | None) -> float:
    """Возвращает вертикальный логический DPI устройства ``QPainter`` (96 для экрана, 300 для PDF)."""
    if painter is None:
        return 96.0
    dev = painter.device()
    if dev is None:
        return 96.0
    dpi = float(dev.logicalDpiY() or 96.0)
    return dpi if dpi > 1.0 else 96.0


_TEXT_METRIC_SCALE: float = 10.0


def mm_font(
    family: str,
    size_mm: float,
    *,
    bold: bool = False,
    painter: QPainter | None = None,
) -> QFont:
    """Шрифт с точным физическим размером ``size_mm`` (мм) и субпиксельным кернингом.

    Размер в пунктах задаётся в ``_TEXT_METRIC_SCALE`` (10×) крупнее, а ``draw_mm_text``
    временно применяет ``painter.scale(0.1, 0.1)`` — это полностью устраняет квантование
    межбуквенных интервалов на малых ``pointSizeF`` при 300 DPI в QPdfWriter.
    """
    dpi = _painter_dpi(painter)
    f = QFont(family)
    f.setPointSizeF(max(1.0, float(size_mm) * _TEXT_METRIC_SCALE * 72.0 / dpi))
    f.setBold(bold)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


def measure_mm_text(painter: QPainter, text: str) -> tuple[float, float]:
    """Возвращает ``(width_mm, height_mm)`` строки для шрифта, созданного через ``mm_font``."""
    fm = QFontMetricsF(painter.font())
    return (
        fm.horizontalAdvance(str(text or "")) / _TEXT_METRIC_SCALE,
        fm.height() / _TEXT_METRIC_SCALE,
    )


def draw_mm_text(
    painter: QPainter,
    rect: QRectF,
    alignment: Qt.AlignmentFlag,
    text: str,
    *,
    elide: bool = False,
) -> None:
    """Рисует текст в логических мм без искажения межбуквенных расстояний."""
    s = _TEXT_METRIC_SCALE
    scaled_rect = QRectF(rect.x() * s, rect.y() * s, rect.width() * s, rect.height() * s)
    out_text = str(text or "")
    if elide:
        fm = QFontMetricsF(painter.font())
        out_text = fm.elidedText(out_text, Qt.TextElideMode.ElideRight, max(1.0, scaled_rect.width()))
    painter.save()
    painter.scale(1.0 / s, 1.0 / s)
    painter.drawText(scaled_rect, alignment, out_text)
    painter.restore()


def draw_elided_text(
    painter: QPainter,
    rect: QRectF,
    alignment: Qt.AlignmentFlag,
    text: str,
) -> None:
    """Рисует однострочный текст с аккуратным усечением ``…`` по ширине прямоугольника."""
    draw_mm_text(painter, rect, alignment, text, elide=True)


def draw_sheet_frame_and_stamp(
    painter: QPainter,
    page_w: float,
    page_h: float,
    *,
    profile: DocsProfile,
    title: str,
    subtitle: str,
    sheet_code: str,
    order_number: str,
    page_num: int,
    total_pages: int,
) -> QRectF:
    """Рисует рамку листа и минималистичный фирменный штамп NestCraft, возвращает рабочую область."""
    margin_l = 12.0
    margin_r = 8.0
    margin_t = 8.0
    margin_b = 8.0
    frame = QRectF(margin_l, margin_t, page_w - margin_l - margin_r, page_h - margin_t - margin_b)

    painter.save()
    painter.fillRect(QRectF(0.0, 0.0, page_w, page_h), QColor("#FFFFFF"))
    painter.setPen(QPen(QColor("#1E293B"), 0.45))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRect(frame)

    # Минималистичный штамп внизу справа
    stamp_w = min(138.0, frame.width() * 0.58)
    stamp_h = 20.0
    stamp_rect = QRectF(frame.right() - stamp_w, frame.bottom() - stamp_h, stamp_w, stamp_h)

    painter.fillRect(stamp_rect, QColor("#F8FAFC"))
    painter.setPen(QPen(QColor("#1E293B"), 0.35))
    painter.drawRect(stamp_rect)

    # Колонка логотипа / кода справа
    code_w = 28.0
    code_rect = QRectF(stamp_rect.right() - code_w, stamp_rect.top(), code_w, stamp_h)
    painter.drawLine(QPointF(code_rect.left(), code_rect.top()), QPointF(code_rect.left(), code_rect.bottom()))

    # Горизонтальные линии внутри основной части штампа
    main_w = stamp_w - code_w
    row1_h = 7.5
    row2_h = 6.5
    y1 = stamp_rect.top() + row1_h
    y2 = y1 + row2_h
    painter.setPen(QPen(QColor("#94A3B8"), 0.2))
    painter.drawLine(QPointF(stamp_rect.left(), y1), QPointF(code_rect.left(), y1))
    painter.drawLine(QPointF(stamp_rect.left(), y2), QPointF(code_rect.left(), y2))

    # Заголовок листа
    painter.setPen(QColor("#0F172A"))
    painter.setFont(mm_font("Segoe UI", 3.4, bold=True, painter=painter))
    draw_elided_text(
        painter,
        QRectF(stamp_rect.left() + 2.0, stamp_rect.top() + 0.5, main_w - 4.0, row1_h - 1.0),
        Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
        title,
    )

    # Подзаголовок / Заказ (без дублирования, если subtitle уже содержит номер заказа)
    painter.setFont(mm_font("Segoe UI", 2.7, painter=painter))
    painter.setPen(QColor("#334155"))
    ord_clean = str(order_number or "").strip()
    sub_clean = str(subtitle or "").strip()
    if ord_clean and ord_clean not in sub_clean:
        order_txt = f"Заказ: {ord_clean} · {sub_clean}" if sub_clean else f"Заказ: {ord_clean}"
    else:
        order_txt = sub_clean or (f"Заказ: {ord_clean}" if ord_clean else "")
    draw_elided_text(
        painter,
        QRectF(stamp_rect.left() + 2.0, y1 + 0.4, main_w - 4.0, row2_h - 0.8),
        Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
        order_txt,
    )

    # Нижняя строка: Компания, Конструктор, Дата
    today_s = date.today().strftime("%d.%m.%Y")
    meta_parts = [p for p in (profile.company.strip(), profile.designer.strip(), today_s) if p]
    painter.setFont(mm_font("Segoe UI", 2.3, painter=painter))
    painter.setPen(QColor("#64748B"))
    draw_elided_text(
        painter,
        QRectF(stamp_rect.left() + 2.0, y2 + 0.3, main_w - 4.0, stamp_h - row1_h - row2_h - 0.6),
        Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
        " · ".join(meta_parts),
    )

    # Правая ячейка штампа: код блока / листа + номер страницы
    painter.setPen(QColor("#0F172A"))
    painter.setFont(mm_font("Segoe UI", 4.2, bold=True, painter=painter))
    draw_elided_text(
        painter,
        QRectF(code_rect.left() + 1.0, code_rect.top() + 1.0, code_w - 2.0, 11.5),
        Qt.AlignmentFlag.AlignCenter,
        sheet_code or "СБ",
    )
    painter.setFont(mm_font("Segoe UI", 2.3, painter=painter))
    painter.setPen(QColor("#475569"))
    draw_mm_text(
        painter,
        QRectF(code_rect.left() + 1.0, code_rect.bottom() - 6.5, code_w - 2.0, 5.5),
        Qt.AlignmentFlag.AlignCenter,
        f"Лист {page_num}/{total_pages}",
    )

    # Опциональный логотип слева от штампа
    if profile.logo_path:
        lp = Path(profile.logo_path)
        if lp.is_file():
            img = QImage(str(lp))
            if not img.isNull():
                logo_rect = QRectF(frame.left() + 2.0, frame.bottom() - 16.0, 26.0, 14.0)
                scaled = img.scaled(
                    int(logo_rect.width() * 12),
                    int(logo_rect.height() * 12),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                painter.drawImage(logo_rect, scaled)

    # Нижняя подпись слева
    painter.setFont(mm_font("Segoe UI", 2.2, painter=painter))
    painter.setPen(QColor("#94A3B8"))
    draw_mm_text(
        painter,
        QRectF(frame.left() + 2.0, frame.bottom() - 5.5, frame.width() - stamp_w - 4.0, 4.5),
        Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
        profile.footer_note or "NestCraft Studio",
    )

    painter.restore()
    return QRectF(frame.left() + 2.0, frame.top() + 2.0, frame.width() - 4.0, frame.height() - stamp_h - 4.0)


def draw_dimension_with_edge_marks(
    painter: QPainter,
    rect: QRectF,
    saw_val: float,
    full_val: float,
    edge_a: EdgeSideInfo | None,
    edge_b: EdgeSideInfo | None,
) -> None:
    """Рисует число размера (пильный / габаритный) с графическими линиями кромок сверху/снизу."""
    painter.save()
    has_diff = abs(full_val - saw_val) >= 0.05
    main_txt = f"{saw_val:g}"
    sub_txt = f"({full_val:g})" if has_diff else ""

    painter.setPen(QColor("#0F172A"))
    painter.setFont(mm_font("Segoe UI", 2.5, bold=True, painter=painter))
    if sub_txt:
        draw_mm_text(
            painter,
            QRectF(rect.left(), rect.top() + 0.5, rect.width(), rect.height() * 0.56),
            Qt.AlignmentFlag.AlignCenter,
            main_txt,
        )
        painter.setFont(mm_font("Segoe UI", 1.85, painter=painter))
        painter.setPen(QColor("#64748B"))
        draw_mm_text(
            painter,
            QRectF(rect.left(), rect.top() + rect.height() * 0.48, rect.width(), rect.height() * 0.46),
            Qt.AlignmentFlag.AlignCenter,
            sub_txt,
        )
    else:
        draw_mm_text(painter, rect, Qt.AlignmentFlag.AlignCenter, main_txt)

    # Графические метки кромок: сплошная (>= 1 мм) или пунктирная (< 1 мм)
    pad_x = 2.0
    if edge_a is not None and edge_a.edge_id:
        pen = _edge_mark_pen(edge_a.thickness_mm)
        painter.setPen(pen)
        painter.drawLine(QPointF(rect.left() + pad_x, rect.top() + 0.7), QPointF(rect.right() - pad_x, rect.top() + 0.7))
    if edge_b is not None and edge_b.edge_id:
        pen = _edge_mark_pen(edge_b.thickness_mm)
        painter.setPen(pen)
        painter.drawLine(QPointF(rect.left() + pad_x, rect.bottom() - 0.7), QPointF(rect.right() - pad_x, rect.bottom() - 0.7))

    painter.restore()


def _edge_mark_pen(thickness_mm: float) -> QPen:
    style = Qt.PenStyle.SolidLine if thickness_mm >= 1.0 else Qt.PenStyle.DashLine
    pen = QPen(QColor("#0F172A"), 0.42 if thickness_mm >= 1.0 else 0.30, style)
    return pen


OPERATION_SLOTS: tuple[tuple[str, str], ...] = (
    ("face_a", "Пласть А"),
    ("face_b", "Пласть Б"),
    ("edge", "Торец"),
    ("groove", "Паз"),
    ("contour", "Вырез/контур"),
    ("small", "Упил"),
)


def draw_operation_icons(
    painter: QPainter,
    rect: QRectF,
    ops: OperationFlags,
    *,
    draw_grid: bool = True,
) -> None:
    """Рисует компактный ряд векторных пиктограмм технологических операций (6 слотов)."""
    slots = (
        ("face_a", ops.drill_face_a),
        ("face_b", ops.drill_face_b),
        ("edge", ops.drill_edge),
        ("groove", ops.has_groove),
        ("contour", ops.has_contour),
        ("small", ops.is_small_part),
    )
    n_slots = len(slots)
    slot_w = rect.width() / n_slots
    sz = min(slot_w - 0.9, rect.height() - 1.2, 5.4)

    painter.save()
    if draw_grid:
        painter.setPen(QPen(QColor("#CBD5E1"), 0.16))
        for idx in range(1, n_slots):
            gx = rect.left() + idx * slot_w
            painter.drawLine(QPointF(gx, rect.top()), QPointF(gx, rect.bottom()))

    for idx, (kind, active) in enumerate(slots):
        if not active:
            continue
        cx = rect.left() + (idx + 0.5) * slot_w
        cy = rect.center().y()
        box = QRectF(cx - 0.5 * sz, cy - 0.5 * sz, sz, sz)
        _draw_single_op_icon(painter, box, kind)
    painter.restore()


def draw_operation_legend(painter: QPainter, rect: QRectF) -> None:
    """Рисует компактную полосу-легенду пиктограмм операций внизу листа деталировки."""
    painter.save()
    n = len(OPERATION_SLOTS)
    item_w = rect.width() / n
    icon_sz = min(rect.height() - 0.8, 4.2)
    painter.setFont(mm_font("Segoe UI", 2.0, painter=painter))

    for idx, (kind, label) in enumerate(OPERATION_SLOTS):
        x0 = rect.left() + idx * item_w
        cy = rect.center().y()
        box = QRectF(x0 + 0.6, cy - 0.5 * icon_sz, icon_sz, icon_sz)
        _draw_single_op_icon(painter, box, kind)
        painter.setPen(QColor("#334155"))
        txt_rect = QRectF(box.right() + 1.0, rect.top(), max(4.0, item_w - icon_sz - 1.8), rect.height())
        draw_elided_text(painter, txt_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
    painter.restore()


def _draw_board_texture_dots(painter: QPainter, rect: QRectF, *, skip_rect: QRectF | None = None) -> None:
    """Добавляет лёгкую текстуру ДСП (микро-точки) внутрь сечения плиты."""
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(QColor("#64748B")))
    r = max(0.11, min(rect.width(), rect.height()) * 0.055)
    pts = (
        (0.16, 0.35), (0.30, 0.70), (0.48, 0.45),
        (0.68, 0.68), (0.84, 0.36), (0.22, 0.74), (0.78, 0.74),
    )
    for fx, fy in pts:
        pt = QPointF(rect.left() + rect.width() * fx, rect.top() + rect.height() * fy)
        if skip_rect is not None and skip_rect.contains(pt):
            continue
        painter.drawEllipse(pt, r, r)
    painter.restore()


def _draw_spiral_drill_vertical(
    painter: QPainter,
    cx: float,
    y_top: float,
    y_tip: float,
    half_w: float,
) -> None:
    """Рисует вертикальное спиральное сверло остриём вниз."""
    h = y_tip - y_top
    shank_h = h * 0.22
    tip_h = h * 0.24
    y_flute_top = y_top + shank_h
    y_flute_bot = y_tip - tip_h

    # Хвостовик сверху
    painter.setPen(QPen(QColor("#0F172A"), 0.22))
    painter.setBrush(QBrush(QColor("#334155")))
    painter.drawRect(QRectF(cx - half_w * 0.78, y_top, half_w * 1.56, shank_h))

    # Спиральная часть: белое тело + тёмные косые канавки
    body = QRectF(cx - half_w, y_flute_top, half_w * 2.0, y_flute_bot - y_flute_top)
    painter.setBrush(QBrush(QColor("#FFFFFF")))
    painter.drawRect(body)

    flute_h = y_flute_bot - y_flute_top
    painter.setPen(QPen(QColor("#0F172A"), max(0.24, half_w * 0.42)))
    for k in range(3):
        ya = y_flute_top + flute_h * (0.12 + k * 0.30)
        yb = min(y_flute_bot, ya + flute_h * 0.24)
        painter.drawLine(QPointF(cx - half_w * 0.85, ya), QPointF(cx + half_w * 0.85, yb))

    # Коническое остриё
    painter.setPen(QPen(QColor("#0F172A"), 0.22))
    painter.setBrush(QBrush(QColor("#0F172A")))
    tip = QPolygonF([
        QPointF(cx - half_w, y_flute_bot),
        QPointF(cx + half_w, y_flute_bot),
        QPointF(cx, y_tip),
    ])
    painter.drawPolygon(tip)


def _draw_spiral_drill_horizontal(
    painter: QPainter,
    x_base: float,
    x_tip: float,
    cy: float,
    half_h: float,
) -> None:
    """Рисует горизонтальное спиральное сверло остриём вправо."""
    w = x_tip - x_base
    shank_w = w * 0.22
    tip_w = w * 0.24
    x_flute_l = x_base + shank_w
    x_flute_r = x_tip - tip_w

    painter.setPen(QPen(QColor("#0F172A"), 0.22))
    painter.setBrush(QBrush(QColor("#334155")))
    painter.drawRect(QRectF(x_base, cy - half_h * 0.78, shank_w, half_h * 1.56))

    body = QRectF(x_flute_l, cy - half_h, x_flute_r - x_flute_l, half_h * 2.0)
    painter.setBrush(QBrush(QColor("#FFFFFF")))
    painter.drawRect(body)

    flute_w = x_flute_r - x_flute_l
    painter.setPen(QPen(QColor("#0F172A"), max(0.24, half_h * 0.42)))
    for k in range(3):
        xa = x_flute_l + flute_w * (0.12 + k * 0.30)
        xb = min(x_flute_r, xa + flute_w * 0.24)
        painter.drawLine(QPointF(xa, cy - half_h * 0.85), QPointF(xb, cy + half_h * 0.85))

    painter.setPen(QPen(QColor("#0F172A"), 0.22))
    painter.setBrush(QBrush(QColor("#0F172A")))
    tip = QPolygonF([
        QPointF(x_flute_r, cy - half_h),
        QPointF(x_flute_r, cy + half_h),
        QPointF(x_tip, cy),
    ])
    painter.drawPolygon(tip)


def _draw_small_arrow(painter: QPainter, p0: QPointF, p1: QPointF, head: float) -> None:
    """Рисует компактную стрелку направления подачи от ``p0`` к ``p1``."""
    dx = p1.x() - p0.x()
    dy = p1.y() - p0.y()
    ln = math.hypot(dx, dy)
    if ln < 1e-6:
        return
    ux, uy = dx / ln, dy / ln
    px, py = -uy, ux
    painter.setPen(QPen(QColor("#334155"), 0.22))
    painter.drawLine(p0, p1)
    painter.drawLine(p1, QPointF(p1.x() - ux * head + px * head * 0.65, p1.y() - uy * head + py * head * 0.65))
    painter.drawLine(p1, QPointF(p1.x() - ux * head - px * head * 0.65, p1.y() - uy * head - py * head * 0.65))


def _draw_single_op_icon(painter: QPainter, box: QRectF, kind: str) -> None:
    x0, y0 = box.left(), box.top()
    w, h = box.width(), box.height()

    painter.save()
    painter.setPen(QPen(QColor("#0F172A"), 0.26))
    painter.setBrush(Qt.BrushStyle.NoBrush)

    if kind in ("face_a", "face_b"):
        if kind == "face_b":
            # Зеркалим по вертикали: плита сверху, сверло входит снизу в обратную пласть
            painter.translate(0.0, y0 + box.bottom())
            painter.scale(1.0, -1.0)

        board = QRectF(x0, y0 + h * 0.62, w, h * 0.36)
        cx_drill = x0 + w * 0.42
        hole_w = w * 0.24
        hole = QRectF(cx_drill - hole_w * 0.5, board.top(), hole_w, board.height() * 0.68)

        painter.setBrush(QBrush(QColor("#E2E8F0")))
        painter.drawRect(board)
        _draw_board_texture_dots(painter, board, skip_rect=hole)

        # Канал глухого отверстия в плите
        painter.setPen(QPen(QColor("#0F172A"), 0.20, Qt.PenStyle.DotLine))
        painter.setBrush(QBrush(QColor("#FFFFFF")))
        painter.drawRect(hole)

        # Спиральное сверло сверху вниз
        _draw_spiral_drill_vertical(painter, cx_drill, y0 + h * 0.02, board.top() + h * 0.04, w * 0.13)

        # Стрелка направления подачи справа от сверла
        ax = x0 + w * 0.82
        _draw_small_arrow(painter, QPointF(ax, y0 + h * 0.08), QPointF(ax, y0 + h * 0.52), min(w, h) * 0.14)

    elif kind == "edge":
        board = QRectF(x0 + w * 0.48, y0 + h * 0.30, w * 0.50, h * 0.40)
        cy_drill = board.center().y()
        hole_h = board.height() * 0.52
        hole = QRectF(board.left(), cy_drill - hole_h * 0.5, board.width() * 0.60, hole_h)

        painter.setBrush(QBrush(QColor("#E2E8F0")))
        painter.drawRect(board)
        _draw_board_texture_dots(painter, board, skip_rect=hole)

        # Канал торцевого отверстия
        painter.setPen(QPen(QColor("#0F172A"), 0.20, Qt.PenStyle.DotLine))
        painter.setBrush(QBrush(QColor("#FFFFFF")))
        painter.drawRect(hole)

        # Горизонтальное спиральное сверло в торец слева
        _draw_spiral_drill_horizontal(painter, x0 + w * 0.02, board.left() + w * 0.04, cy_drill, h * 0.12)

        # Стрелка направления подачи сверху
        ay = y0 + h * 0.16
        _draw_small_arrow(painter, QPointF(x0 + w * 0.08, ay), QPointF(x0 + w * 0.42, ay), min(w, h) * 0.13)

    elif kind == "groove":
        # Массивное сечение плиты с глубоким П-образным пазом
        y_top = y0 + h * 0.32
        y_bot = y0 + h * 0.88
        gx1 = x0 + w * 0.31
        gx2 = x0 + w * 0.69
        gy = y_top + (y_bot - y_top) * 0.58

        poly = QPolygonF([
            QPointF(x0 + w * 0.04, y_top),
            QPointF(gx1, y_top),
            QPointF(gx1, gy),
            QPointF(gx2, gy),
            QPointF(gx2, y_top),
            QPointF(x0 + w * 0.96, y_top),
            QPointF(x0 + w * 0.96, y_bot),
            QPointF(x0 + w * 0.04, y_bot),
        ])
        painter.setBrush(QBrush(QColor("#CBD5E1")))
        painter.setPen(QPen(QColor("#0F172A"), 0.28))
        painter.drawPolygon(poly)

        # Маленькая стрелка сверху прямо в паз
        _draw_small_arrow(
            painter,
            QPointF(box.center().x(), y0 + h * 0.06),
            QPointF(box.center().x(), gy - h * 0.06),
            min(w, h) * 0.13,
        )

    elif kind == "contour":
        # Деталь с фигурным (дуговым) вырезом + концевая фреза на линии реза
        p_top = y0 + h * 0.30
        p_bot = y0 + h * 0.94
        p_left = x0 + w * 0.06
        p_right = x0 + w * 0.94
        cut_x = x0 + w * 0.48
        cut_y = y0 + h * 0.68

        path = QPainterPath()
        path.moveTo(p_left, p_top)
        path.lineTo(cut_x, p_top)
        # Вогнутая дуга выреза в правом верхнем углу детали
        path.cubicTo(
            cut_x, cut_y,
            cut_x + (p_right - cut_x) * 0.25, cut_y,
            p_right, cut_y,
        )
        path.lineTo(p_right, p_bot)
        path.lineTo(p_left, p_bot)
        path.closeSubpath()

        painter.setBrush(QBrush(QColor("#E2E8F0")))
        painter.setPen(QPen(QColor("#0F172A"), 0.26))
        painter.drawPath(path)

        # Концевая фреза (ЧПУ) на линии выреза
        fx = x0 + w * 0.72
        fw = w * 0.13
        # Хвостовик
        painter.setBrush(QBrush(QColor("#334155")))
        painter.setPen(QPen(QColor("#0F172A"), 0.22))
        painter.drawRect(QRectF(fx - fw * 0.65, y0 + h * 0.04, fw * 1.30, h * 0.18))
        # Режущая часть фрезы с косыми канавками
        cutter = QRectF(fx - fw, y0 + h * 0.22, fw * 2.0, h * 0.40)
        painter.setBrush(QBrush(QColor("#FFFFFF")))
        painter.drawRect(cutter)
        painter.setPen(QPen(QColor("#0F172A"), max(0.24, fw * 0.42)))
        for k in range(3):
            ya = cutter.top() + cutter.height() * (0.14 + k * 0.28)
            yb = min(cutter.bottom(), ya + cutter.height() * 0.22)
            painter.drawLine(QPointF(fx - fw * 0.85, ya), QPointF(fx + fw * 0.85, yb))

    elif kind == "small":
        # Зубчатый диск циркулярной пилы + линия упила малой детали
        cx = box.center().x()
        cy = y0 + h * 0.46
        r_outer = min(w, h) * 0.40
        r_inner = r_outer * 0.73
        n_teeth = 10

        pts: list[QPointF] = []
        step = 2.0 * math.pi / n_teeth
        for i in range(n_teeth):
            a0 = i * step
            a1 = a0 + step * 0.32
            a2 = a0 + step * 0.76
            pts.append(QPointF(cx + r_inner * math.cos(a0), cy + r_inner * math.sin(a0)))
            pts.append(QPointF(cx + r_outer * math.cos(a1), cy + r_outer * math.sin(a1)))
            pts.append(QPointF(cx + r_inner * math.cos(a2), cy + r_inner * math.sin(a2)))

        painter.setBrush(QBrush(QColor("#CBD5E1")))
        painter.setPen(QPen(QColor("#0F172A"), 0.24))
        painter.drawPolygon(QPolygonF(pts))

        # Посадочное отверстие пильного диска
        painter.setBrush(QBrush(QColor("#FFFFFF")))
        painter.drawEllipse(QPointF(cx, cy), r_outer * 0.26, r_outer * 0.26)

        # Тонкая линия детали / пропила внизу
        y_cut = y0 + h * 0.92
        painter.setPen(QPen(QColor("#0F172A"), 0.32))
        painter.drawLine(QPointF(x0 + w * 0.06, y_cut), QPointF(cx - w * 0.12, y_cut))
        painter.drawLine(QPointF(cx + w * 0.12, y_cut), QPointF(x0 + w * 0.94, y_cut))

    painter.restore()
