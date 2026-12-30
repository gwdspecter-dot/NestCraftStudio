"""Экспорт спецификаций в Excel (.xlsx через openpyxl) и CSV для программ раскроя.

Слой ``infra/`` — без Qt и OpenGL. Запись файлов выполняется атомарно через временный файл.
"""

from __future__ import annotations

import csv
import io
import os
from pathlib import Path
import tempfile
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from domain.spec_models import (
    EdgeSummaryRow,
    FastenerSummaryRow,
    MaterialSummaryRow,
    PartSpecRow,
    ProjectSpecBundle,
)

_THIN = Side(style="thin", color="CBD5E1")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_HEADER_FILL = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
_SECTION_FILL = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
_TOTAL_FILL = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
_WARN_ZERO_FILL = PatternFill(start_color="FEF9C3", end_color="FEF9C3", fill_type="solid")
_WARN_MISS_FILL = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")

_TITLE_FONT = Font(name="Calibri", size=13, bold=True, color="0F172A")
_HEADER_FONT = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
_SECTION_FONT = Font(name="Calibri", size=10, bold=True, color="0F172A")
_BODY_FONT = Font(name="Calibri", size=10, color="1E293B")
_BOLD_FONT = Font(name="Calibri", size=10, bold=True, color="0F172A")


def _atomic_save_workbook(wb: Workbook, target_path: Path) -> Path:
    """Атомарно сохраняет Excel-книгу через временный файл в той же папке."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=".nc_xlsx_",
        suffix=".tmp",
        dir=str(target_path.parent),
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        wb.save(str(tmp_path))
        os.replace(str(tmp_path), str(target_path))
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
    return target_path


def _autofit_columns(ws: Any, min_width: float = 8.0, max_width: float = 52.0) -> None:
    for col in ws.columns:
        col_idx = col[0].column
        max_len = 0
        for cell in col:
            val = cell.value
            if val is None or str(val).startswith("="):
                continue
            max_len = max(max_len, len(str(val)))
        ws.column_dimensions[get_column_letter(col_idx)].width = max(
            min_width, min(max_width, max_len + 3.5)
        )


def _safe_sheet_title(raw: str, existing: set[str]) -> str:
    """Нормализует имя листа Excel (≤ 31 символ, без спецсимволов, уникальное)."""
    cleaned = "".join(ch if ch not in r"[]:*?/\\" else "_" for ch in str(raw or "Лист")).strip()
    base = (cleaned or "Лист")[:28]
    title = base
    idx = 2
    while title in existing:
        title = f"{base[:25]}_{idx}"
        idx += 1
    existing.add(title)
    return title


def _write_summary_sheet(
    ws: Any,
    title: str,
    materials: list[MaterialSummaryRow],
    edges: list[EdgeSummaryRow],
    fasteners: list[FastenerSummaryRow],
    *,
    fasteners_only: bool = False,
) -> None:
    ws["A1"] = title
    ws["A1"].font = _TITLE_FONT
    ws.merge_cells("A1:G1")

    headers = ["№", "Артикул", "Наименование", "Кол-во", "Ед.", "Цена", "Сумма"]
    header_row = 3
    for col_idx, h in enumerate(headers, start=1):
        c = ws.cell(row=header_row, column=col_idx, value=h)
        c.font = _HEADER_FONT
        c.fill = _HEADER_FILL
        c.border = _BORDER
        c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[header_row].height = 22
    ws.freeze_panes = "A4"

    row_idx = 4
    section_total_cells: list[str] = []

    def _add_section(sec_title: str, rows_data: list[tuple[str, str, float, str, float, bool, bool]]) -> None:
        nonlocal row_idx
        if not rows_data:
            return
        ws.cell(row=row_idx, column=1, value=sec_title).font = _SECTION_FONT
        ws.merge_cells(start_row=row_idx, start_column=1, end_row=row_idx, end_column=7)
        for ci in range(1, 8):
            c = ws.cell(row=row_idx, column=ci)
            c.fill = _SECTION_FILL
            c.border = _BORDER
        row_idx += 1

        start_row = row_idx
        for num, (sku, name, qty, unit, price, missing, zero_p) in enumerate(rows_data, start=1):
            ws.cell(row=row_idx, column=1, value=num).alignment = Alignment(horizontal="center")
            ws.cell(row=row_idx, column=2, value=sku)
            ws.cell(row=row_idx, column=3, value=name)
            q_cell = ws.cell(row=row_idx, column=4, value=qty)
            q_cell.number_format = "#,##0.###"
            ws.cell(row=row_idx, column=5, value=unit).alignment = Alignment(horizontal="center")
            p_cell = ws.cell(row=row_idx, column=6, value=price)
            p_cell.number_format = "#,##0.00"
            t_cell = ws.cell(row=row_idx, column=7, value=f"=ROUND(D{row_idx}*F{row_idx},2)")
            t_cell.number_format = "#,##0.00"

            fill = _WARN_MISS_FILL if missing else (_WARN_ZERO_FILL if zero_p else None)
            for ci in range(1, 8):
                c = ws.cell(row=row_idx, column=ci)
                c.font = _BODY_FONT
                c.border = _BORDER
                if fill is not None:
                    c.fill = fill
            row_idx += 1

        end_row = row_idx - 1
        ws.cell(row=row_idx, column=3, value=f"Итого — {sec_title}:").font = _BOLD_FONT
        tot_cell = ws.cell(row=row_idx, column=7, value=f"=SUM(G{start_row}:G{end_row})")
        tot_cell.font = _BOLD_FONT
        tot_cell.number_format = "#,##0.00"
        for ci in range(1, 8):
            c = ws.cell(row=row_idx, column=ci)
            c.fill = _TOTAL_FILL
            c.border = _BORDER
        section_total_cells.append(f"G{row_idx}")
        row_idx += 2

    if not fasteners_only:
        mat_items = [
            (r.sku, r.name, r.qty, r.unit, r.price, r.missing_in_catalog, r.zero_price)
            for r in materials
            if r.included
        ]
        edge_items = [
            (r.sku, r.name, r.qty, r.unit, r.price, r.missing_in_catalog, r.zero_price)
            for r in edges
            if r.included
        ]
        _add_section("Листовые материалы", mat_items)
        _add_section("Кромочные материалы", edge_items)

    fst_items = [
        (r.sku, r.name, r.qty, r.unit, r.price, r.missing_in_catalog, r.zero_price)
        for r in fasteners
        if r.included
    ]
    _add_section("Крепёж и фурнитура", fst_items)

    if section_total_cells:
        ws.cell(row=row_idx, column=3, value="ВСЕГО ПО СПЕЦИФИКАЦИИ:").font = _TITLE_FONT
        grand = ws.cell(row=row_idx, column=7, value=f"={'+'.join(section_total_cells)}")
        grand.font = _TITLE_FONT
        grand.number_format = "#,##0.00"
        for ci in range(1, 8):
            c = ws.cell(row=row_idx, column=ci)
            c.fill = _SECTION_FILL
            c.border = _BORDER

    _autofit_columns(ws)


def export_materials_xlsx(
    bundle: ProjectSpecBundle,
    target_path: str | Path,
    *,
    fasteners_only: bool = False,
) -> Path:
    """Экспортирует сводную спецификацию материалов, кромок и крепежа в `.xlsx`."""
    wb = Workbook()
    used_titles: set[str] = set()
    ws = wb.active
    ws.title = _safe_sheet_title("Сводная", used_titles)

    prefix = "Спецификация крепежа и фурнитуры" if fasteners_only else "Сводная спецификация материалов"
    order_part = f" (Заказ {bundle.order_number})" if bundle.order_number else ""
    _write_summary_sheet(
        ws,
        f"{prefix} — {bundle.project_name}{order_part}",
        bundle.all_materials,
        bundle.all_edges,
        bundle.all_fasteners,
        fasteners_only=fasteners_only,
    )

    if len(bundle.products) > 1:
        for prod in bundle.products:
            p_ws = wb.create_sheet(title=_safe_sheet_title(prod.project_name, used_titles))
            _write_summary_sheet(
                p_ws,
                f"{prefix} — {prod.project_name}",
                prod.materials,
                prod.edges,
                prod.fasteners,
                fasteners_only=fasteners_only,
            )

    return _atomic_save_workbook(wb, Path(target_path))


def _edge_label(row: PartSpecRow, side: str) -> str:
    info = (row.edges or {}).get(side)
    if info is None or not info.edge_id:
        return ""
    if info.thickness_mm > 0:
        return f"{info.thickness_mm:g} мм".replace(".", ",")
    return info.name


def _csv_num(val: float) -> str:
    """Форматирует число с русской запятой, чтобы Excel не превращал 1.5 в дату 01.май."""
    return f"{val:g}".replace(".", ",")


def _ops_text(row: PartSpecRow) -> str:
    ops = row.operations
    tags: list[str] = []
    if ops.drill_face_a:
        tags.append("Пласть А")
    if ops.drill_face_b:
        tags.append("Пласть Б")
    if ops.drill_edge:
        tags.append("Торец")
    if ops.has_groove:
        tags.append("Паз")
    if ops.has_contour:
        tags.append("Вырез/фаска")
    if ops.is_small_part:
        tags.append("Упил")
    return ", ".join(tags)


def _texture_label(raw: str) -> str:
    return {"along": "По длине", "across": "По ширине", "auto": "Авто"}.get(raw, raw)


def export_parts_xlsx(bundle: ProjectSpecBundle, target_path: str | Path) -> Path:
    """Экспортирует деталировку в `.xlsx` (общий лист + листы по материалам)."""
    wb = Workbook()
    used_titles: set[str] = set()
    ws = wb.active
    ws.title = _safe_sheet_title("Деталировка", used_titles)

    headers = [
        "№", "Поз.", "Наименование", "Материал", "Толщ., мм", "Кол-во",
        "Длина пил.", "Ширина пил.", "Длина габ.", "Ширина габ.",
        "Кр. Верх", "Кр. Низ", "Кр. Лево", "Кр. Право", "Текстура", "Обработки",
    ]

    def _fill_parts_sheet(sheet: Any, title: str, rows: list[PartSpecRow]) -> None:
        sheet["A1"] = title
        sheet["A1"].font = _TITLE_FONT
        sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
        for ci, h in enumerate(headers, start=1):
            c = sheet.cell(row=3, column=ci, value=h)
            c.font = _HEADER_FONT
            c.fill = _HEADER_FILL
            c.border = _BORDER
            c.alignment = Alignment(horizontal="center", vertical="center")
        sheet.freeze_panes = "A4"

        r_idx = 4
        for num, row in enumerate(rows, start=1):
            vals = [
                num, row.pos_num, row.name, row.material_name, row.thickness_mm, row.qty,
                row.saw_length_mm, row.saw_width_mm, row.length_mm, row.width_mm,
                _edge_label(row, "top"), _edge_label(row, "bottom"),
                _edge_label(row, "left"), _edge_label(row, "right"),
                _texture_label(row.texture_direction), _ops_text(row),
            ]
            for ci, v in enumerate(vals, start=1):
                c = sheet.cell(row=r_idx, column=ci, value=v)
                c.font = _BODY_FONT
                c.border = _BORDER
                if ci in (1, 2):
                    c.alignment = Alignment(horizontal="center")
                elif ci in (5, 6, 7, 8, 9, 10):
                    c.alignment = Alignment(horizontal="right")
                elif ci in (11, 12, 13, 14, 15):
                    c.alignment = Alignment(horizontal="center")
                if row.missing_material:
                    c.fill = _WARN_MISS_FILL
            r_idx += 1

        if rows:
            sheet.cell(row=r_idx, column=3, value="Итого деталей:").font = _BOLD_FONT
            tot = sheet.cell(row=r_idx, column=6, value=f"=SUM(F4:F{r_idx - 1})")
            tot.font = _BOLD_FONT
            for ci in range(1, len(headers) + 1):
                c = sheet.cell(row=r_idx, column=ci)
                c.fill = _TOTAL_FILL
                c.border = _BORDER
        _autofit_columns(sheet)

    _fill_parts_sheet(ws, f"Деталировка — {bundle.project_name}", bundle.all_part_rows)
    for grp in bundle.all_part_groups:
        g_ws = wb.create_sheet(title=_safe_sheet_title(grp.material_name, used_titles))
        _fill_parts_sheet(g_ws, f"Деталировка: {grp.material_name}", grp.rows)

    return _atomic_save_workbook(wb, Path(target_path))


def export_parts_csv(bundle: ProjectSpecBundle, target_path: str | Path) -> Path:
    """Экспортирует плоскую таблицу деталировки в CSV (UTF-8 BOM, разделитель `;`) для раскроя."""
    dst = Path(target_path)
    dst.parent.mkdir(parents=True, exist_ok=True)

    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\n")
    writer.writerow([
        "Поз.", "Наименование", "Материал", "Толщина_мм", "Кол-во",
        "Длина_пил_мм", "Ширина_пил_мм", "Длина_габ_мм", "Ширина_габ_мм",
        "Кромка_Верх", "Кромка_Низ", "Кромка_Лево", "Кромка_Право",
        "Текстура", "Обработки",
    ])
    for row in bundle.all_part_rows:
        writer.writerow([
            row.pos_num,
            row.name,
            row.material_name,
            _csv_num(row.thickness_mm),
            row.qty,
            _csv_num(row.saw_length_mm),
            _csv_num(row.saw_width_mm),
            _csv_num(row.length_mm),
            _csv_num(row.width_mm),
            _edge_label(row, "top"),
            _edge_label(row, "bottom"),
            _edge_label(row, "left"),
            _edge_label(row, "right"),
            _texture_label(row.texture_direction),
            _ops_text(row),
        ])

    # Атомарная запись с UTF-8 BOM для корректного открытия в русском Excel
    fd, tmp_name = tempfile.mkstemp(prefix=".nc_csv_", suffix=".tmp", dir=str(dst.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        tmp_path.write_text(buf.getvalue(), encoding="utf-8-sig")
        os.replace(str(tmp_path), str(dst))
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
    return dst
