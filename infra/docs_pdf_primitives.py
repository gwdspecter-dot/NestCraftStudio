"""Векторные примитивы PDF/предпросмотра: рамка, штамп NestCraft, метки кромок и пиктограммы операций.

Слой ``infra/`` — использует ``PyQt6.QtGui`` (``QPainter``, ``QPdfWriter``, ``QPageLayout``),
без OpenGL и виджетов. Все координаты рисования — в логических миллиметрах листа.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from PyQt6.QtCore import QMarginsF, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPageLayout, QPageSize, QPainter, QPen, QPdfWriter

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


def draw_operation_icons(painter: QPainter, rect: QRectF, ops: OperationFlags) -> None:
    """Рисует компактный ряд векторных пиктограмм технологических операций (6 слотов)."""
    slots = (
        ("face_a", ops.drill_face_a),
        ("face_b", ops.drill_face_b),
        ("edge", ops.drill_edge),
        ("groove", ops.has_groove),
        ("contour", ops.has_contour),
        ("small", ops.is_small_part),
    )
    slot_w = rect.width() / len(slots)
    sz = min(slot_w - 1.2, rect.height() - 1.6, 5.2)

    painter.save()
    for idx, (kind, active) in enumerate(slots):
        if not active:
            continue
        cx = rect.left() + (idx + 0.5) * slot_w
        cy = rect.center().y()
        box = QRectF(cx - 0.5 * sz, cy - 0.5 * sz, sz, sz)
        _draw_single_op_icon(painter, box, kind)
    painter.restore()


def _draw_single_op_icon(painter: QPainter, box: QRectF, kind: str) -> None:
    pen = QPen(QColor("#0F172A"), 0.28)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    if kind == "face_a":
        # Панель + стрелка сверху вниз в пласть А
        painter.drawRect(QRectF(box.left(), box.bottom() - box.height() * 0.38, box.width(), box.height() * 0.38))
        cx = box.center().x()
        painter.drawLine(QPointF(cx, box.top()), QPointF(cx, box.bottom() - box.height() * 0.38))
        painter.drawLine(QPointF(cx - 0.9, box.top() + 1.5), QPointF(cx, box.bottom() - box.height() * 0.38))
        painter.drawLine(QPointF(cx + 0.9, box.top() + 1.5), QPointF(cx, box.bottom() - box.height() * 0.38))
    elif kind == "face_b":
        # Панель + стрелка снизу вверх в обратную пласть Б
        painter.drawRect(QRectF(box.left(), box.top(), box.width(), box.height() * 0.38))
        cx = box.center().x()
        y_hit = box.top() + box.height() * 0.38
        painter.drawLine(QPointF(cx, box.bottom()), QPointF(cx, y_hit))
        painter.drawLine(QPointF(cx - 0.9, box.bottom() - 1.5), QPointF(cx, y_hit))
        painter.drawLine(QPointF(cx + 0.9, box.bottom() - 1.5), QPointF(cx, y_hit))
    elif kind == "edge":
        # Панель + стрелка сбоку в торец
        painter.drawRect(QRectF(box.left() + box.width() * 0.35, box.top() + box.height() * 0.25, box.width() * 0.65, box.height() * 0.5))
        cy = box.center().y()
        x_hit = box.left() + box.width() * 0.35
        painter.drawLine(QPointF(box.left(), cy), QPointF(x_hit, cy))
        painter.drawLine(QPointF(x_hit - 1.0, cy - 0.8), QPointF(x_hit, cy))
        painter.drawLine(QPointF(x_hit - 1.0, cy + 0.8), QPointF(x_hit, cy))
    elif kind == "groove":
        # П-образный профиль паза
        x0, x1 = box.left(), box.right()
        y0, y1 = box.top() + box.height() * 0.25, box.bottom() - box.height() * 0.15
        xm1 = x0 + box.width() * 0.33
        xm2 = x0 + box.width() * 0.67
        ym = y0 + (y1 - y0) * 0.55
        painter.drawLine(QPointF(x0, y0), QPointF(xm1, y0))
        painter.drawLine(QPointF(xm1, y0), QPointF(xm1, ym))
        painter.drawLine(QPointF(xm1, ym), QPointF(xm2, ym))
        painter.drawLine(QPointF(xm2, ym), QPointF(xm2, y0))
        painter.drawLine(QPointF(xm2, y0), QPointF(x1, y0))
        painter.drawLine(QPointF(x0, y1), QPointF(x1, y1))
    elif kind == "contour":
        # Скруглённый/вырезанный контур
        painter.drawRoundedRect(box, 1.4, 1.4)
        painter.drawEllipse(box.center(), box.width() * 0.18, box.height() * 0.18)
    elif kind == "small":
        # Значок упила (ножницы / срез)
        painter.drawRect(box)
        painter.drawLine(box.topLeft(), box.bottomRight())
