"""Тесты профилей документации, экспорта Excel (.xlsx) с формулами и CSV (infra/docs_*)."""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

from openpyxl import load_workbook

from domain.spec_materials import build_project_spec_bundle
from domain.spec_models import ProductSpecInput
from infra.docs_excel import export_materials_xlsx, export_parts_csv, export_parts_xlsx
from infra.docs_profiles import (
    DocsProfile,
    builtin_docs_profiles,
    export_profile_json,
    format_doc_filename,
    import_profile_json,
    load_docs_profiles,
    save_docs_profiles,
)
from models.cabinet import Block
from models.panel import Panel


def _sample_bundle():
    b1 = Block("Тумба 600", pos_num="1")
    p1 = Panel("Боковина Л", 0, 0, 0, 16, 720, 560, pos_num="1.1", thickness_axis=0, rebuild=False)
    p1.material_id = "mat_1"
    p1.material = "ЛДСП Белый 16 мм"
    p1.set_edge("top", "e2", thickness_mm=2.0)

    p2 = Panel("Полка", 16, 300, 0, 568, 16, 540, pos_num="1.2", thickness_axis=1, rebuild=False)
    p2.material_id = "mat_1"
    p2.material = "ЛДСП Белый 16 мм"
    b1.add_panel(p1)
    b1.add_panel(p2)

    return build_project_spec_bundle(
        [ProductSpecInput(project_name="Кухня", order_number="Z-42", blocks=[b1])]
    )


def test_profiles_save_load_and_export_import(tmp_path: Path) -> None:
    """Профили корректно сохраняются в JSON и переносятся через export/import."""
    store = tmp_path / "docs_profiles.json"
    builtins = builtin_docs_profiles()
    assert len(builtins) == 3

    custom = DocsProfile(
        id="custom_1",
        name="Мой цех",
        company="ООО Мебель",
        designer="Иванов",
        sheet_reserve_pct=20.0,
    )
    save_docs_profiles(builtins + [custom], path=store)

    loaded = load_docs_profiles(path=store)
    names = [p.name for p in loaded]
    assert "Конструктор" in names
    assert "Мой цех" in names
    found = next(p for p in loaded if p.id == "custom_1")
    assert found.company == "ООО Мебель"
    assert found.sheet_reserve_pct == 20.0

    portable = tmp_path / "my_profile.json"
    export_profile_json(found, portable)
    reimported = import_profile_json(portable)
    assert reimported.name == "Мой цех"
    assert reimported.is_builtin is False


def test_format_doc_filename_sanitizes_and_substitutes() -> None:
    name = format_doc_filename(
        "{order}_{project}_{doc}_{date}",
        order_number="Z/42:1",
        project_name="Кухня <Альфа>",
        doc_label="Спецификация",
        ext="xlsx",
        today=date(2026, 12, 30),
    )
    assert name.endswith(".xlsx")
    assert "/" not in name and "<" not in name and ":" not in name
    assert "2026-12-30" in name


def test_export_materials_and_parts_xlsx_with_formulas(tmp_path: Path) -> None:
    """Excel-файлы содержат рабочие формулы =SUM(...) / =ROUND(...) и корректные листы."""
    bundle = _sample_bundle()

    mat_path = export_materials_xlsx(bundle, tmp_path / "materials.xlsx")
    assert mat_path.is_file()
    wb = load_workbook(str(mat_path), data_only=False)
    ws = wb["Сводная"]
    formulas = [
        str(cell.value)
        for row in ws.iter_rows()
        for cell in row
        if isinstance(cell.value, str) and cell.value.startswith("=")
    ]
    assert any("ROUND(" in f for f in formulas)
    assert any("SUM(" in f for f in formulas)

    parts_path = export_parts_xlsx(bundle, tmp_path / "parts.xlsx")
    assert parts_path.is_file()
    wb_p = load_workbook(str(parts_path), data_only=False)
    assert "Деталировка" in wb_p.sheetnames
    assert len(wb_p.sheetnames) >= 2  # Общий лист + лист по материалу


def test_export_parts_csv_format(tmp_path: Path) -> None:
    """CSV использует UTF-8 BOM, разделитель `;`, запятую для дробей и `мм` для кромок (без дат в Excel)."""
    bundle = _sample_bundle()
    # Подставим дробную кромку 1.5 мм, которую Excel в русской локали иначе превратил бы в «01.май»
    bundle.all_part_rows[0].edges["top"] = bundle.all_part_rows[0].edges["top"].__class__(
        edge_id="e15", name="ПВХ 1.5", thickness_mm=1.5
    )
    csv_path = export_parts_csv(bundle, tmp_path / "cutlist.csv")
    raw = csv_path.read_text(encoding="utf-8-sig")
    rows = list(csv.reader(raw.splitlines(), delimiter=";"))
    assert rows[0][0] == "Поз."
    assert len(rows) == 3  # Заголовок + 2 детали
    assert rows[1][9] == "1,5 мм"
