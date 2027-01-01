"""GUI/offscreen тесты векторного PDF-рендера и предпросмотра (infra/docs_pdf, docs_export)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from domain.drawing_callouts import build_assembly_sheet_plans
from domain.spec_materials import build_project_spec_bundle
from domain.spec_models import ProductSpecInput
from infra.docs_export import export_docs_package
from infra.docs_pdf import render_assembly_preview_image, render_parts_preview_image
from infra.docs_profiles import DocsProfile
from models.cabinet import Block
from models.panel import Panel


@pytest.mark.gui
def test_export_full_docs_package_pdf_xlsx_csv(qapp, tmp_path: Path) -> None:
    """Пакетная выгрузка создаёт валидные PDF (%PDF-), XLSX и CSV в правильной структуре папок."""
    _ = qapp
    blk = Block("Тумба 600", pos_num="1", drawing_view_angles=(22.0, -32.0))
    p1 = Panel("Боковина Л", 0, 0, 0, 16, 720, 560, pos_num="1.1", thickness_axis=0, rebuild=False)
    p1.material_id = "mat_1"
    p1.material = "ЛДСП Белый 16 мм"
    p1.set_edge("top", "edge_2", thickness_mm=2.0)
    p1.holes = [(16.0, 100.0, 50.0, 2.5, 10.0, "-X")]

    p2 = Panel("Полка", 16, 300, 0, 568, 16, 540, pos_num="1.2", thickness_axis=1, rebuild=False)
    p2.material_id = "mat_1"
    p2.material = "ЛДСП Белый 16 мм"
    blk.add_panel(p1)
    blk.add_panel(p2)

    bundle = build_project_spec_bundle(
        [ProductSpecInput(project_name="Кухня", order_number="105", blocks=[blk])]
    )
    sheets = build_assembly_sheet_plans([blk], project_name="Кухня", order_number="105")

    profile = DocsProfile(
        id="test_all",
        name="Тест все",
        company="NestCraft Lab",
        designer="Тестер",
        hidden_edges_mode="xray",
        export_assembly_pdf=True,
        export_parts_pdf=True,
        export_parts_xlsx=True,
        export_parts_csv=True,
        export_materials_xlsx=True,
        export_materials_pdf=True,
        export_fasteners_xlsx=True,
    )

    res = export_docs_package(bundle, sheets, profile, tmp_path, today=date(2026, 12, 30))
    assert len(res.created_files) == 7
    assert (res.output_root / "Чертежи").is_dir()
    assert (res.output_root / "Спецификации").is_dir()

    pdfs = [p for p in res.created_files if p.suffix.lower() == ".pdf"]
    assert len(pdfs) == 3
    for pdf in pdfs:
        header = pdf.read_bytes()[:5]
        assert header == b"%PDF-", f"Некорректный PDF-заголовок в {pdf.name}"
        assert pdf.stat().st_size > 1024

    # Проверяем также рендер QImage для живого предпросмотра
    asm_img = render_assembly_preview_image(sheets[0], profile, order_number="105", width_px=600)
    assert not asm_img.isNull()
    assert asm_img.width() == 600

    parts_img, total_pages = render_parts_preview_image(bundle, profile, page_index=0, width_px=500)
    assert total_pages >= 1
    assert not parts_img.isNull()


@pytest.mark.gui
def test_docs_center_window_opens_and_populates_tables(qapp) -> None:
    """Немодальное окно DocsCenterWindow открывается, заполняет таблицы и переключает вкладки."""
    _ = qapp
    from ui.docs import DocsCenterWindow

    blk = Block("Шкаф 600", pos_num="1")
    p = Panel("Боковина", 0, 0, 0, 16, 720, 560, pos_num="1.1", thickness_axis=0, rebuild=False)
    p.material_id = "mat_1"
    p.material = "ЛДСП 16 мм"
    blk.add_panel(p)

    class _FakeViewport:
        def __init__(self) -> None:
            self.blocks = [blk]
            self.rot_x = 30.0
            self.rot_y = -45.0

    class _FakeWorkspace:
        def __init__(self, vp) -> None:
            self._vp = vp

        def current_viewport(self):
            return self._vp

        def count(self) -> int:
            return 1

        def widget(self, _idx: int):
            return self._vp

    class _FakeMainWindow:
        def __init__(self) -> None:
            self.viewport = _FakeViewport()
            self.workspace = _FakeWorkspace(self.viewport)
            self.project_name = "Тест-шкаф"
            self.order_number = "77"
            self.project_path = None
            self.is_modified = False

    mw = _FakeMainWindow()
    win = DocsCenterWindow(mw, parent=None)
    try:
        assert win.parts_table.rowCount() == 1
        assert win.summary_table.rowCount() >= 1
        win._capture_angles_for_block_uid(blk.uid)
        assert blk.drawing_view_angles == (30.0, -45.0)
        assert mw.is_modified is True
    finally:
        win.close()


@pytest.mark.gui
def test_operation_icons_and_legend_render_distinct_visuals(qapp) -> None:
    """Каждая из 6 пиктограмм операций и полоса легенды рисуются корректно и визуально различимы."""
    _ = qapp
    from PyQt6.QtCore import QRectF
    from PyQt6.QtGui import QColor, QImage, QPainter

    from domain.spec_models import OperationFlags
    from infra.docs_pdf_primitives import draw_operation_icons, draw_operation_legend, scale_painter_to_mm

    def _render_ops(ops: OperationFlags) -> bytes:
        img = QImage(360, 72, QImage.Format.Format_ARGB32)
        img.fill(QColor("#FFFFFF"))
        p = QPainter(img)
        try:
            scale_painter_to_mm(p, 360.0, 36.0)
            draw_operation_icons(p, QRectF(0.0, 0.0, 36.0, 7.2), ops, draw_grid=False)
        finally:
            p.end()
        ptr = img.bits()
        assert ptr is not None
        ptr.setsize(img.sizeInBytes())
        return bytes(ptr)

    blank = _render_ops(OperationFlags())
    renders = {
        "face_a": _render_ops(OperationFlags(drill_face_a=True)),
        "face_b": _render_ops(OperationFlags(drill_face_b=True)),
        "edge": _render_ops(OperationFlags(drill_edge=True)),
        "groove": _render_ops(OperationFlags(has_groove=True)),
        "contour": _render_ops(OperationFlags(has_contour=True)),
        "small": _render_ops(OperationFlags(is_small_part=True)),
    }
    for name, raw in renders.items():
        assert raw != blank, f"Пиктограмма операции {name} не отрисована"
    assert len(set(renders.values())) == 6, "Все 6 пиктограмм операций должны быть уникальными"

    # Проверяем полосу легенды
    leg_img = QImage(800, 40, QImage.Format.Format_ARGB32)
    leg_img.fill(QColor("#FFFFFF"))
    lp = QPainter(leg_img)
    try:
        scale_painter_to_mm(lp, 800.0, 180.0)
        draw_operation_legend(lp, QRectF(0.0, 0.0, 180.0, 5.0))
    finally:
        lp.end()
    lptr = leg_img.bits()
    assert lptr is not None
    lptr.setsize(leg_img.sizeInBytes())
    assert any(b != 255 for b in bytes(lptr)), "Легенда операций не отрисована"
