"""Векторный рендер PDF и предпросмотра для сборочных чертежей, деталировки ОТК и сводной спецификации.

Слой ``infra/`` — использует ``PyQt6.QtGui`` (``QPdfWriter``, ``QPainter``, ``QImage``).
Единые функции отрисовки работают как для экспорта векторного PDF, так и для предпросмотра в UI.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
import tempfile
from typing import Callable

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPen, QPdfWriter

from domain.drawing_callouts import AssemblySheetPlan, Callout2D
from domain.spec_models import MaterialSpecGroup, ProjectSpecBundle
from infra.docs_pdf_primitives import (
    configure_pdf_writer,
    draw_dimension_with_edge_marks,
    draw_elided_text,
    draw_mm_text,
    draw_operation_icons,
    draw_operation_legend,
    draw_sheet_frame_and_stamp,
    measure_mm_text,
    mm_font,
    page_size_mm,
    scale_painter_to_mm,
)
from infra.docs_profiles import DocsProfile


def _atomic_pdf_write(
    target_path: Path,
    size_code: str,
    *,
    landscape: bool,
    render_pages_fn: Callable[[QPdfWriter, QPainter, float, float], None],
) -> Path:
    """Атомарно записывает векторный PDF через временный файл."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".nc_pdf_", suffix=".tmp", dir=str(target_path.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        writer = QPdfWriter(str(tmp_path))
        page_w, page_h = configure_pdf_writer(writer, size_code, landscape=landscape)
        painter = QPainter(writer)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            scale_painter_to_mm(painter, float(writer.width()), page_w)
            render_pages_fn(writer, painter, page_w, page_h)
        finally:
            painter.end()
        os.replace(str(tmp_path), str(target_path))
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
    return target_path


# ── Сборочный чертёж ──────────────────────────────────────────────────────────


def paint_assembly_sheet(
    painter: QPainter,
    sheet: AssemblySheetPlan,
    profile: DocsProfile,
    *,
    order_number: str,
    page_w: float,
    page_h: float,
    page_num: int,
    total_pages: int,
) -> None:
    """Рисует один лист сборочного чертежа (таблица состава + векторный вид + выноски + габариты)."""
    work = draw_sheet_frame_and_stamp(
        painter,
        page_w,
        page_h,
        profile=profile,
        title=sheet.title,
        subtitle=sheet.subtitle,
        sheet_code=sheet.sheet_code,
        order_number=order_number,
        page_num=page_num,
        total_pages=total_pages,
    )

    # Левая колонка — таблица состава (если есть строки), правая — векторный чертёж
    if sheet.table_rows and not sheet.is_overview:
        tbl_w = min(115.0, work.width() * 0.42)
        tbl_rect = QRectF(work.left(), work.top(), tbl_w, work.height())
        draw_rect = QRectF(tbl_rect.right() + 4.0, work.top(), work.width() - tbl_w - 4.0, work.height())
        _draw_assembly_table(painter, tbl_rect, sheet)
    else:
        draw_rect = work

    _draw_projected_view(painter, draw_rect, sheet, profile)


def _draw_assembly_table(painter: QPainter, rect: QRectF, sheet: AssemblySheetPlan) -> None:
    cols = [
        ("Поз.", 13.0),
        ("Наименование", rect.width() - 62.0),
        ("Кол", 9.0),
        ("Размер, мм", 20.0),
        ("Материал", 20.0),
    ]
    header_h = 6.5
    row_h = 5.2

    painter.save()
    y = rect.top()
    # Шапка таблицы
    x = rect.left()
    painter.fillRect(QRectF(x, y, rect.width(), header_h), QColor("#1E293B"))
    painter.setPen(QPen(QColor("#CBD5E1"), 0.2))
    painter.setFont(mm_font("Segoe UI", 2.3, bold=True, painter=painter))
    for label, cw in cols:
        cell = QRectF(x, y, cw, header_h)
        painter.drawRect(cell)
        painter.setPen(QColor("#FFFFFF"))
        draw_elided_text(painter, cell.adjusted(0.8, 0.0, -0.8, 0.0), Qt.AlignmentFlag.AlignCenter, label)
        painter.setPen(QPen(QColor("#CBD5E1"), 0.2))
        x += cw
    y += header_h

    last_mat = ""
    painter.setFont(mm_font("Segoe UI", 2.1, painter=painter))
    for row in sheet.table_rows:
        if y + row_h > rect.bottom():
            break
        size_txt = f"{row.length_mm:g}×{row.width_mm:g}" if row.length_mm > 0 else "—"
        mat_txt = "" if (row.material_name == last_mat and row.kind == "part") else row.material_name
        if row.kind == "part":
            last_mat = row.material_name

        vals = [row.pos_num, row.name, str(row.qty), size_txt, mat_txt]
        x = rect.left()
        bg = QColor("#F5F3FF") if row.kind == "subassembly" else QColor("#FFFFFF")
        painter.fillRect(QRectF(x, y, rect.width(), row_h), bg)
        for ci, (val, (_, cw)) in enumerate(zip(vals, cols, strict=True)):
            cell = QRectF(x, y, cw, row_h)
            painter.setPen(QPen(QColor("#CBD5E1"), 0.18))
            painter.drawRect(cell)
            painter.setPen(QColor("#5B21B6") if row.kind == "subassembly" else QColor("#0F172A"))
            align = Qt.AlignmentFlag.AlignCenter if ci in (0, 2, 3) else (Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            draw_elided_text(painter, cell.adjusted(0.8, 0.0, -0.8, 0.0), align, val)
            x += cw
        y += row_h
    painter.restore()


def _draw_projected_view(
    painter: QPainter,
    rect: QRectF,
    sheet: AssemblySheetPlan,
    profile: DocsProfile,
) -> None:
    proj = sheet.projection
    if not proj.segments:
        return

    # Вычисляем общий bounding box проекции + полок выносок
    u_min, v_min, u_max, v_max = proj.bounds_2d
    for co in sheet.callouts:
        u_min = min(u_min, co.shelf_u)
        u_max = max(u_max, co.shelf_u)
        v_min = min(v_min, co.shelf_v)
        v_max = max(v_max, co.shelf_v)

    span_u = max(10.0, u_max - u_min)
    span_v = max(10.0, v_max - v_min)
    pad = 12.0
    avail_w = max(10.0, rect.width() - 2.0 * pad)
    avail_h = max(10.0, rect.height() - 2.0 * pad)
    scale = min(avail_w / span_u, avail_h / span_v)

    cx_u = 0.5 * (u_min + u_max)
    cy_v = 0.5 * (v_min + v_max)
    cx_r = rect.center().x()
    cy_r = rect.center().y()

    def to_pt(u: float, v: float) -> QPointF:
        # В PDF ось Y направлена вниз, а в 2D-проекции V вверх → инвертируем V
        return QPointF(cx_r + (u - cx_u) * scale, cy_r - (v - cy_v) * scale)

    painter.save()

    # 1. Скрытые рёбра (пунктир или сплошной X-Ray, как в 3D-вьюпорте)
    if profile.hidden_edges_mode == "dashed":
        hidden_pen = QPen(QColor("#94A3B8"), 0.18, Qt.PenStyle.DashLine)
        painter.setPen(hidden_pen)
        for seg in proj.segments:
            if not seg.visible:
                painter.drawLine(to_pt(seg.u0, seg.v0), to_pt(seg.u1, seg.v1))
    elif profile.hidden_edges_mode == "xray":
        xray_pen = QPen(QColor("#8C96A5"), 0.22, Qt.PenStyle.SolidLine)
        painter.setPen(xray_pen)
        for seg in proj.segments:
            if not seg.visible:
                painter.drawLine(to_pt(seg.u0, seg.v0), to_pt(seg.u1, seg.v1))

    # 2. Видимые рёбра
    vis_pen = QPen(QColor("#0F172A"), 0.34, Qt.PenStyle.SolidLine)
    painter.setPen(vis_pen)
    for seg in proj.segments:
        if seg.visible:
            painter.drawLine(to_pt(seg.u0, seg.v0), to_pt(seg.u1, seg.v1))

    # 3. Габаритные размеры Ш×В×Г
    if profile.show_overall_dims and proj.overall_dims:
        _draw_overall_dims(painter, proj.overall_dims, to_pt)

    # 4. Выноски позиций
    part_color = QColor(profile.part_callout_color or "#111827")
    sub_color = QColor(profile.subassembly_callout_color or "#7C3AED")
    for co in sheet.callouts:
        _draw_single_callout(painter, co, to_pt, part_color, sub_color)

    painter.restore()


def _draw_overall_dims(painter: QPainter, dims: list, to_pt: Callable[[float, float], QPointF]) -> None:
    dim_pen = QPen(QColor("#475569"), 0.22)
    painter.setPen(dim_pen)
    painter.setFont(mm_font("Segoe UI", 2.5, painter=painter))
    for d in dims:
        p0 = to_pt(d.u0, d.v0)
        p1 = to_pt(d.u1, d.v1)
        ox = d.offset_dir[0] * 6.5
        oy = -d.offset_dir[1] * 6.5
        q0 = QPointF(p0.x() + ox, p0.y() + oy)
        q1 = QPointF(p1.x() + ox, p1.y() + oy)
        painter.drawLine(p0, q0)
        painter.drawLine(p1, q1)
        painter.drawLine(q0, q1)
        mid = QPointF(0.5 * (q0.x() + q1.x()), 0.5 * (q0.y() + q1.y()))
        txt = f"{d.value_mm:g}"
        raw_w, raw_h = measure_mm_text(painter, txt)
        tw = max(10.0, raw_w + 3.0)
        th = max(3.6, raw_h + 0.8)
        box = QRectF(mid.x() - 0.5 * tw, mid.y() - 0.5 * th, tw, th)
        painter.fillRect(box, QColor("#FFFFFF"))
        draw_mm_text(painter, box, Qt.AlignmentFlag.AlignCenter, txt)


def _draw_single_callout(
    painter: QPainter,
    co: Callout2D,
    to_pt: Callable[[float, float], QPointF],
    part_color: QColor,
    sub_color: QColor,
) -> None:
    is_sub = co.kind == "subassembly"
    col = sub_color if is_sub else part_color
    a_pt = to_pt(co.anchor_u, co.anchor_v)
    s_pt = to_pt(co.shelf_u, co.shelf_v)

    painter.setFont(mm_font("Segoe UI", 2.6, bold=is_sub, painter=painter))
    raw_w, raw_h = measure_mm_text(painter, co.label)
    shelf_len = max(7.5, raw_w + 3.2)
    txt_h = max(3.8, raw_h + 0.8)

    painter.setPen(QPen(col, 0.24))
    painter.setBrush(col)
    painter.drawEllipse(a_pt, 0.75, 0.75)
    painter.drawLine(a_pt, s_pt)

    if co.side == "left":
        end_pt = QPointF(s_pt.x() - shelf_len, s_pt.y())
        txt_rect = QRectF(end_pt.x(), s_pt.y() - txt_h - 0.2, shelf_len, txt_h)
    else:
        end_pt = QPointF(s_pt.x() + shelf_len, s_pt.y())
        txt_rect = QRectF(s_pt.x(), s_pt.y() - txt_h - 0.2, shelf_len, txt_h)

    painter.drawLine(s_pt, end_pt)
    if is_sub:
        painter.setBrush(QColor("#F5F3FF"))
        painter.drawRoundedRect(txt_rect.adjusted(-0.4, -0.2, 0.4, 0.2), 0.8, 0.8)

    painter.setPen(col)
    draw_mm_text(painter, txt_rect, Qt.AlignmentFlag.AlignCenter, co.label)


def export_assembly_pdf(
    sheets: list[AssemblySheetPlan],
    profile: DocsProfile,
    target_path: str | Path,
    *,
    order_number: str = "",
) -> Path:
    """Экспортирует все листы сборочного чертежа в один векторный PDF (альбомный A4/A3)."""
    total = max(1, len(sheets))

    def _render(writer: QPdfWriter, painter: QPainter, pw: float, ph: float) -> None:
        for idx, sh in enumerate(sheets, start=1):
            if idx > 1:
                writer.newPage()
            paint_assembly_sheet(
                painter,
                sh,
                profile,
                order_number=order_number,
                page_w=pw,
                page_h=ph,
                page_num=idx,
                total_pages=total,
            )

    return _atomic_pdf_write(Path(target_path), profile.drawing_page_size, landscape=True, render_pages_fn=_render)


# ── Деталировка (Спецификация деталей для цеха / ОТК) ─────────────────────────


def _paginate_parts_groups(
    groups: list[MaterialSpecGroup],
    rows_per_page: int,
) -> list[tuple[MaterialSpecGroup, int, int, bool]]:
    """Разбивает группы материалов на страницы (новый материал всегда с нового листа)."""
    pages: list[tuple[MaterialSpecGroup, int, int, bool]] = []
    for grp in groups:
        if not grp.rows:
            continue
        start = 0
        is_cont = False
        while start < len(grp.rows):
            end = min(len(grp.rows), start + rows_per_page)
            pages.append((grp, start, end, is_cont))
            start = end
            is_cont = True
    return pages


def paint_parts_spec_page(
    painter: QPainter,
    grp: MaterialSpecGroup,
    start_idx: int,
    end_idx: int,
    is_cont: bool,
    profile: DocsProfile,
    *,
    project_name: str,
    order_number: str,
    page_w: float,
    page_h: float,
    page_num: int,
    total_pages: int,
) -> None:
    """Рисует одну страницу деталировки ОТК для конкретного материала."""
    cont_s = " (продолжение)" if is_cont else ""
    work = draw_sheet_frame_and_stamp(
        painter,
        page_w,
        page_h,
        profile=profile,
        title="Спецификация на детали (ОТК)",
        subtitle=project_name,
        sheet_code="ДЕТ",
        order_number=order_number,
        page_num=page_num,
        total_pages=total_pages,
    )

    painter.save()
    y = work.top()
    # Заголовок материала
    painter.setPen(QColor("#0F172A"))
    painter.setFont(mm_font("Segoe UI", 3.3, bold=True, painter=painter))
    mat_hdr = f"Материал: {grp.material_name}{cont_s}"
    draw_elided_text(
        painter,
        QRectF(work.left(), y, work.width(), 7.0),
        Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
        mat_hdr,
    )
    y += 8.0

    # Колонки таблицы
    w = work.width()
    fixed_w = 8.0 + 18.0 + 9.0 + 20.0 + 20.0 + 10.0 + 36.0 + 16.0
    name_w = max(28.0, w - fixed_w)
    cols = [
        ("№", 8.0),
        ("Поз.", 18.0),
        ("Наименование", name_w),
        ("Кол", 9.0),
        ("Длина, мм", 20.0),
        ("Ширина, мм", 20.0),
        ("Тек.", 10.0),
        ("Обработки", 36.0),
        ("ОТК", 16.0),
    ]

    header_h = 6.8
    row_h = 7.2
    x = work.left()
    painter.fillRect(QRectF(x, y, w, header_h), QColor("#1E293B"))
    painter.setFont(mm_font("Segoe UI", 2.4, bold=True, painter=painter))
    for lbl, cw in cols:
        cell = QRectF(x, y, cw, header_h)
        painter.setPen(QPen(QColor("#CBD5E1"), 0.2))
        painter.drawRect(cell)
        painter.setPen(QColor("#FFFFFF"))
        draw_elided_text(painter, cell.adjusted(0.4, 0, -0.4, 0), Qt.AlignmentFlag.AlignCenter, lbl)
        x += cw
    y += header_h

    for local_i, row in enumerate(grp.rows[start_idx:end_idx], start=start_idx + 1):
        x = work.left()
        bg = QColor("#FFF1F2") if row.missing_material else QColor("#FFFFFF")
        painter.fillRect(QRectF(x, y, w, row_h), bg)
        for ci, (_, cw) in enumerate(cols):
            cell = QRectF(x, y, cw, row_h)
            painter.setPen(QPen(QColor("#CBD5E1"), 0.2))
            painter.drawRect(cell)
            painter.setPen(QColor("#0F172A"))
            painter.setFont(mm_font("Segoe UI", 2.3, painter=painter))
            if ci == 0:
                draw_mm_text(painter, cell, Qt.AlignmentFlag.AlignCenter, str(local_i))
            elif ci == 1:
                draw_elided_text(painter, cell.adjusted(0.6, 0, -0.6, 0), Qt.AlignmentFlag.AlignCenter, row.pos_num)
            elif ci == 2:
                draw_elided_text(
                    painter,
                    cell.adjusted(1.0, 0, -1.0, 0),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    row.name,
                )
            elif ci == 3:
                draw_mm_text(painter, cell, Qt.AlignmentFlag.AlignCenter, str(row.qty))
            elif ci == 4:
                draw_dimension_with_edge_marks(
                    painter, cell, row.saw_length_mm, row.length_mm,
                    row.edges.get("top"), row.edges.get("bottom"),
                )
            elif ci == 5:
                draw_dimension_with_edge_marks(
                    painter, cell, row.saw_width_mm, row.width_mm,
                    row.edges.get("left"), row.edges.get("right"),
                )
            elif ci == 6:
                tex = {"along": "↕", "across": "↔", "auto": "—"}.get(row.texture_direction, "—")
                draw_mm_text(painter, cell, Qt.AlignmentFlag.AlignCenter, tex)
            elif ci == 7:
                draw_operation_icons(painter, cell, row.operations)
            x += cw
        y += row_h

    # Итого на последнем листе материала
    if end_idx >= len(grp.rows):
        painter.fillRect(QRectF(work.left(), y, w, 6.5), QColor("#F1F5F9"))
        painter.setPen(QPen(QColor("#94A3B8"), 0.25))
        painter.drawRect(QRectF(work.left(), y, w, 6.5))
        painter.setPen(QColor("#0F172A"))
        painter.setFont(mm_font("Segoe UI", 2.6, bold=True, painter=painter))
        draw_mm_text(
            painter,
            QRectF(work.left() + 2.0, y, w - 4.0, 6.5),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            f"Итого по материалу: {grp.total_qty} дет.",
        )

    # Компактная легенда пиктограмм обработок внизу рабочей области
    legend_rect = QRectF(work.left(), work.bottom() - 5.2, w, 5.0)
    painter.fillRect(legend_rect, QColor("#F8FAFC"))
    painter.setPen(QPen(QColor("#CBD5E1"), 0.2))
    painter.drawRect(legend_rect)
    draw_operation_legend(painter, legend_rect)

    painter.restore()


def export_parts_pdf(
    bundle: ProjectSpecBundle,
    profile: DocsProfile,
    target_path: str | Path,
) -> Path:
    """Экспортирует деталировку в векторный PDF (книжный A4/A3, каждый материал с нового листа)."""
    pw, ph = page_size_mm(profile.spec_page_size, landscape=False)
    rows_per_page = max(12, int((ph - 62.0) / 7.4))
    pages = _paginate_parts_groups(bundle.all_part_groups, rows_per_page)
    total = max(1, len(pages))

    def _render(writer: QPdfWriter, painter: QPainter, page_w: float, page_h: float) -> None:
        for idx, (grp, s_i, e_i, is_cont) in enumerate(pages, start=1):
            if idx > 1:
                writer.newPage()
            paint_parts_spec_page(
                painter,
                grp,
                s_i,
                e_i,
                is_cont,
                profile,
                project_name=bundle.project_name,
                order_number=bundle.order_number,
                page_w=page_w,
                page_h=page_h,
                page_num=idx,
                total_pages=total,
            )

    return _atomic_pdf_write(Path(target_path), profile.spec_page_size, landscape=False, render_pages_fn=_render)


# ── Сводная спецификация материалов и крепежа в PDF ───────────────────────────


def export_materials_pdf(
    bundle: ProjectSpecBundle,
    profile: DocsProfile,
    target_path: str | Path,
) -> Path:
    """Экспортирует сводную спецификацию материалов, кромок и крепежа в векторный PDF."""
    flat_rows: list[tuple[str, str, str, str, str, str, bool, bool]] = []

    def _push(sec: str, items: list) -> None:
        active = [r for r in items if r.included]
        if not active:
            return
        flat_rows.append(("SECTION", sec, "", "", "", "", False, False))
        for r in active:
            flat_rows.append(
                (
                    "ITEM",
                    r.sku,
                    r.name,
                    f"{r.qty:g} {r.unit}",
                    f"{r.price:,.2f}",
                    f"{r.total:,.2f}",
                    r.missing_in_catalog,
                    r.zero_price,
                )
            )

    _push("Листовые материалы", bundle.all_materials)
    _push("Кромочные материалы", bundle.all_edges)
    _push("Крепёж и фурнитура", bundle.all_fasteners)

    pw, ph = page_size_mm(profile.spec_page_size, landscape=False)
    rows_per_page = max(14, int((ph - 60.0) / 6.4))
    total_pages = max(1, int(math.ceil(max(1, len(flat_rows)) / rows_per_page)))

    def _render(writer: QPdfWriter, painter: QPainter, page_w: float, page_h: float) -> None:
        for p_idx in range(total_pages):
            if p_idx > 0:
                writer.newPage()
            work = draw_sheet_frame_and_stamp(
                painter,
                page_w,
                page_h,
                profile=profile,
                title="Сводная спецификация материалов и крепежа",
                subtitle=bundle.project_name,
                sheet_code="СП",
                order_number=bundle.order_number,
                page_num=p_idx + 1,
                total_pages=total_pages,
            )
            w = work.width()
            cols = [("Артикул", 26.0), ("Наименование", w - 92.0), ("Кол-во", 22.0), ("Цена", 22.0), ("Сумма", 22.0)]
            y = work.top()
            x = work.left()
            painter.fillRect(QRectF(x, y, w, 7.0), QColor("#1E293B"))
            painter.setFont(mm_font("Segoe UI", 2.4, bold=True, painter=painter))
            for lbl, cw in cols:
                cell = QRectF(x, y, cw, 7.0)
                painter.setPen(QPen(QColor("#CBD5E1"), 0.2))
                painter.drawRect(cell)
                painter.setPen(QColor("#FFFFFF"))
                draw_elided_text(painter, cell, Qt.AlignmentFlag.AlignCenter, lbl)
                x += cw
            y += 7.0

            chunk = flat_rows[p_idx * rows_per_page : (p_idx + 1) * rows_per_page]
            for kind, c1, c2, c3, c4, c5, miss, zprice in chunk:
                if kind == "SECTION":
                    painter.fillRect(QRectF(work.left(), y, w, 6.2), QColor("#E2E8F0"))
                    painter.setPen(QPen(QColor("#CBD5E1"), 0.2))
                    painter.drawRect(QRectF(work.left(), y, w, 6.2))
                    painter.setPen(QColor("#0F172A"))
                    painter.setFont(mm_font("Segoe UI", 2.5, bold=True, painter=painter))
                    draw_elided_text(painter, QRectF(work.left() + 2.0, y, w - 4.0, 6.2), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, c1)
                else:
                    bg = QColor("#FEE2E2") if miss else (QColor("#FEF9C3") if zprice else QColor("#FFFFFF"))
                    painter.fillRect(QRectF(work.left(), y, w, 6.2), bg)
                    x = work.left()
                    painter.setFont(mm_font("Segoe UI", 2.3, painter=painter))
                    for ci, (val, (_, cw)) in enumerate(zip((c1, c2, c3, c4, c5), cols, strict=True)):
                        cell = QRectF(x, y, cw, 6.2)
                        painter.setPen(QPen(QColor("#CBD5E1"), 0.2))
                        painter.drawRect(cell)
                        painter.setPen(QColor("#0F172A"))
                        align = (Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight) if ci >= 2 else (Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                        draw_elided_text(painter, cell.adjusted(1.0, 0, -1.0, 0), align, val)
                        x += cw
                y += 6.2

            if p_idx == total_pages - 1:
                painter.fillRect(QRectF(work.left(), y + 1.0, w, 7.0), QColor("#F1F5F9"))
                painter.setPen(QPen(QColor("#94A3B8"), 0.25))
                painter.drawRect(QRectF(work.left(), y + 1.0, w, 7.0))
                painter.setPen(QColor("#0F172A"))
                painter.setFont(mm_font("Segoe UI", 2.8, bold=True, painter=painter))
                draw_mm_text(
                    painter,
                    QRectF(work.left() + 2.0, y + 1.0, w - 4.0, 7.0),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                    f"ВСЕГО: {bundle.total_cost:,.2f}",
                )

    return _atomic_pdf_write(Path(target_path), profile.spec_page_size, landscape=False, render_pages_fn=_render)


# ── Рендер страницы в QImage для живого предпросмотра в UI ────────────────────


def render_assembly_preview_image(
    sheet: AssemblySheetPlan,
    profile: DocsProfile,
    *,
    order_number: str = "",
    page_num: int = 1,
    total_pages: int = 1,
    width_px: int = 1100,
) -> QImage:
    """Рендерит лист сборочного чертежа в ``QImage`` для живого предпросмотра."""
    pw, ph = page_size_mm(profile.drawing_page_size, landscape=True)
    height_px = max(200, int(round(width_px * (ph / pw))))
    img = QImage(width_px, height_px, QImage.Format.Format_ARGB32)
    img.fill(QColor("#FFFFFF"))
    painter = QPainter(img)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        scale_painter_to_mm(painter, float(width_px), pw)
        paint_assembly_sheet(
            painter,
            sheet,
            profile,
            order_number=order_number,
            page_w=pw,
            page_h=ph,
            page_num=page_num,
            total_pages=total_pages,
        )
    finally:
        painter.end()
    return img


def render_parts_preview_image(
    bundle: ProjectSpecBundle,
    profile: DocsProfile,
    *,
    page_index: int = 0,
    width_px: int = 860,
) -> tuple[QImage, int]:
    """Рендерит выбранную страницу деталировки ОТК в ``QImage``, возвращает ``(img, total_pages)``."""
    pw, ph = page_size_mm(profile.spec_page_size, landscape=False)
    rows_per_page = max(12, int((ph - 62.0) / 7.4))
    pages = _paginate_parts_groups(bundle.all_part_groups, rows_per_page)
    total = max(1, len(pages))
    height_px = max(200, int(round(width_px * (ph / pw))))
    img = QImage(width_px, height_px, QImage.Format.Format_ARGB32)
    img.fill(QColor("#FFFFFF"))
    if not pages:
        return img, 0

    idx = max(0, min(page_index, len(pages) - 1))
    grp, s_i, e_i, is_cont = pages[idx]
    painter = QPainter(img)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        scale_painter_to_mm(painter, float(width_px), pw)
        paint_parts_spec_page(
            painter,
            grp,
            s_i,
            e_i,
            is_cont,
            profile,
            project_name=bundle.project_name,
            order_number=bundle.order_number,
            page_w=pw,
            page_h=ph,
            page_num=idx + 1,
            total_pages=total,
        )
    finally:
        painter.end()
    return img, total
