"""Тесты параметрического шканта в Конструкторе фурнитуры, схемах стыков и 3D-присадке."""

from __future__ import annotations

import ast
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from domain.fastener_constructor import (
    DOWEL_FORMULA_FIELDS,
    DowelParams,
    apply_dowel_cell_input,
    compute_rows_dirty_state,
    default_dowel_rows,
    list_constructor_fasteners,
    load_dowel_rows,
    recalculate_dowel_row,
    reset_dowel_rows,
    save_dowel_rows,
    validate_dowel_row,
)
from domain.joint import (
    JointRecord,
    apply_joints_in_blocks,
    build_fastener_preview_cylinders,
    find_joint,
    hole_joint_uid,
    make_joint_holes,
)
from domain.joint_schemes import FastenerRef, JointScheme, LengthCountRule
from models.panel import Block, Panel

_ROOT = Path(__file__).resolve().parent.parent


def test_dowel_defaults_match_specification() -> None:
    """Встроенные строки шканта 8×35 и 10×35 соответствуют таблице параметров."""
    rows = default_dowel_rows()
    assert len(rows) == 2

    d8, d10 = rows
    assert d8.name == "Шкант 8×35 (S=16)"
    assert (d8.d, d8.h, d8.h1, d8.h2, d8.y) == (8.0, 38.0, 12.0, 26.0, 8.0)

    assert d10.name == "Шкант 10×35 (S=16)"
    assert (d10.d, d10.h, d10.h1, d10.h2, d10.y) == (10.0, 38.0, 12.0, 26.0, 8.0)

    sel = d8.to_selected_fastener_dict(panel_thickness=16.0)
    assert sel["type"] == "dowel"
    assert sel["drill_face_diameter"] == pytest.approx(8.0)
    assert sel["drill_face_depth"] == pytest.approx(12.0)
    assert sel["drill_edge_diameter"] == pytest.approx(8.0)
    assert sel["drill_edge_depth"] == pytest.approx(26.0)
    assert sel["drill_butt_depth"] == pytest.approx(19.0)
    assert sel["drill_through"] is False
    assert sel["edge_offset_y"] == pytest.approx(8.0)


def test_dowel_formulas_recalc_cycle_and_rollback() -> None:
    """Формулы в ячейках шканта пересчитываются от t и соседних полей, циклы откатываются."""
    row = DowelParams()

    # Формула Y = t / 2
    ok, err = apply_dowel_cell_input(row, "y", "=t / 2", panel_thickness=16.0)
    assert ok and err == ""
    assert row.y == pytest.approx(8.0)
    assert row.formula_for("y") == "t / 2"

    # Смена толщины плиты 16 -> 22 пересчитывает Y -> 11
    errs = recalculate_dowel_row(row, panel_thickness=22.0)
    assert errs == {}
    assert row.y == pytest.approx(11.0)

    # Формула H2 = H - H1 и изменение H автоматически двигают H2
    ok, err = apply_dowel_cell_input(row, "h2", "=H - H1", panel_thickness=16.0)
    assert ok and err == ""
    assert row.h2 == pytest.approx(26.0)

    ok, err = apply_dowel_cell_input(row, "h", "42", panel_thickness=16.0)
    assert ok and err == ""
    assert row.h == pytest.approx(42.0)
    assert row.h2 == pytest.approx(30.0)

    # Попытка создать цикл H = H1 + H2 откатывается
    ok, err = apply_dowel_cell_input(row, "h", "=H1 + H2", panel_thickness=16.0)
    assert not ok
    assert "цикл" in err.lower()
    assert row.h == pytest.approx(42.0)
    assert row.h2 == pytest.approx(30.0)

    # Относительная правка += и отключение через 0
    ok, err = apply_dowel_cell_input(row, "h1", "+= 2", panel_thickness=16.0)
    assert ok and err == ""
    assert row.h1 == pytest.approx(14.0)
    assert row.h2 == pytest.approx(28.0)

    ok, err = apply_dowel_cell_input(row, "h1", "0", panel_thickness=16.0)
    assert ok and err == ""
    assert row.h1 == pytest.approx(0.0)

    # Отрицательное значение не допускается
    ok, err = apply_dowel_cell_input(row, "d", "-5", panel_thickness=16.0)
    assert not ok
    assert row.d == pytest.approx(8.0)


def test_dowel_validation_warnings_and_dirty_state() -> None:
    """Инженерные предупреждения и расчёт dirty-строк работают для шканта."""
    saved = default_dowel_rows()
    edited = [r.clone() for r in saved]

    assert validate_dowel_row(saved[0], panel_thickness=16.0) == []

    dirty, idx_set = compute_rows_dirty_state(edited, saved, panel_thickness=16.0)
    assert not dirty
    assert idx_set == set()

    # Формула Y = t / 2 на обеих версиях: смена толщины плиты не помечает строку изменённой
    for r in (saved[0], edited[0]):
        apply_dowel_cell_input(r, "y", "=t / 2", panel_thickness=16.0)
    recalculate_dowel_row(edited[0], panel_thickness=22.0)
    dirty_t, idx_t = compute_rows_dirty_state(edited, saved, panel_thickness=22.0)
    assert not dirty_t
    assert idx_t == set()

    # Инженерные предупреждения: H1 >= t, Y слишком близко к краю, H1 + H2 < H
    bad = DowelParams(name="Тест", d=8.0, h=40.0, h1=16.0, h2=14.0, y=2.0)
    warnings = validate_dowel_row(bad, panel_thickness=16.0)
    assert any("H1" in w for w in warnings)
    assert any("Y (" in w for w in warnings)
    assert any("H1+H2" in w for w in warnings)

    # Отключённые все отверстия дают предупреждение
    zero_row = DowelParams(name="Пустой", d=0.0, h=0.0, h1=0.0, h2=0.0, y=8.0)
    zero_warns = validate_dowel_row(zero_row, panel_thickness=16.0)
    assert any("Все отверстия отключены" in w for w in zero_warns)

    edited[1].h2 = 28.0
    dirty, idx_set = compute_rows_dirty_state(edited, saved, panel_thickness=16.0)
    assert dirty
    assert idx_set == {1}


def test_dowel_persistence_roundtrip_and_reset(tmp_path: Path) -> None:
    """Сохранение, загрузка и сброс таблицы шкантов сохраняют значения, формулы и выбор."""
    path = tmp_path / "dowel_rows.json"
    rows = default_dowel_rows()
    apply_dowel_cell_input(rows[0], "y", "=t / 2", panel_thickness=16.0)
    rows.append(DowelParams(name="Шкант 8×30", d=8.0, h=32.0, h1=11.0, h2=21.0, y=8.0))

    save_dowel_rows(rows, selected_index=2, custom_path=path)
    assert path.is_file()

    loaded, sel = load_dowel_rows(custom_path=path)
    assert sel == 2
    assert len(loaded) == 3
    assert loaded[0].formula_for("y") == "t / 2"
    assert loaded[2].name == "Шкант 8×30"
    assert (loaded[2].d, loaded[2].h, loaded[2].h1, loaded[2].h2) == (8.0, 32.0, 11.0, 21.0)

    # Сброс восстанавливает дефолтные 2 строки
    reset_dowel_rows(custom_path=path)
    assert not path.is_file()
    loaded2, sel2 = load_dowel_rows(custom_path=path)
    assert sel2 == 0
    assert len(loaded2) == 2


def test_list_constructor_fasteners_includes_dowel_and_keeps_compat() -> None:
    """list_constructor_fasteners включает шканты и сохраняет обратную совместимость."""
    all_items = list_constructor_fasteners(
        dowel_rows=default_dowel_rows(),
        panel_thickness=16.0,
    )
    dowel_items = [it for it in all_items if it.get("fastener_type") == "dowel"]
    assert len(dowel_items) == 2
    assert dowel_items[0]["fastener_id"] == "ctor_dowel_1"
    assert dowel_items[0]["type_label"] == "Шкант"
    assert dowel_items[0]["drill_face_diameter"] == pytest.approx(8.0)
    assert dowel_items[0]["drill_face_depth"] == pytest.approx(12.0)
    assert dowel_items[0]["drill_edge_diameter"] == pytest.approx(8.0)
    assert dowel_items[0]["drill_edge_depth"] == pytest.approx(26.0)
    assert dowel_items[0]["drill_butt_depth"] == pytest.approx(19.0)

    # Передача только confirmat_rows не подмешивает шканты (обратная совместимость старых тестов)
    only_conf = list_constructor_fasteners(confirmat_rows=[], panel_thickness=16.0)
    assert only_conf
    assert all(it.get("type_label") == "Конфирмат" for it in only_conf)


def test_dowel_t_joint_drilling_and_preview() -> None:
    """На Т-стыке шкант сверлит глухое ØD×H1 в пласть и ØD×H2 в торец и рисует 2 цилиндра."""
    left = Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0)
    bottom = Panel("Дно", 16.0, 0.0, 0.0, 568.0, 16.0, 500.0)
    j = find_joint(left, bottom)
    assert j is not None

    dowel = default_dowel_rows()[0]
    sel = dowel.to_selected_fastener_dict(panel_thickness=16.0)
    pt = j.origin + 0.5 * (j.t_min + j.t_max) * j.slide_dir + 0.5 * (j.s_min + j.s_max) * j.slide_dir2

    ha, hb = make_joint_holes(
        j,
        pt,
        sel["diameter"],
        sel["depth"],
        face_diameter=sel["drill_face_diameter"],
        face_depth=sel["drill_face_depth"],
        edge_diameter=sel["drill_edge_diameter"],
        edge_depth=sel["drill_edge_depth"],
        butt_edge_depth=sel["drill_butt_depth"],
    )
    assert ha is not None and hb is not None
    # left — пласть (X), r=4.0 (Ø8) × H1=12 мм; bottom — торец (X), r=4.0 (Ø8) × H2=26 мм
    assert ha[3] == pytest.approx(4.0)
    assert ha[4] == pytest.approx(12.0)
    assert hb[3] == pytest.approx(4.0)
    assert hb[4] == pytest.approx(26.0)

    cyls = build_fastener_preview_cylinders(
        j,
        pt,
        diameter=sel["diameter"],
        depth=sel["depth"],
        face_diameter=sel["drill_face_diameter"],
        face_depth=sel["drill_face_depth"],
        edge_diameter=sel["drill_edge_diameter"],
        edge_depth=sel["drill_edge_depth"],
        butt_edge_depth=sel["drill_butt_depth"],
    )
    assert len(cyls) == 2
    by_part = {c["part"]: c for c in cyls}
    assert by_part["face"]["radius"] == pytest.approx(4.0)
    assert by_part["face"]["length"] == pytest.approx(12.0)
    assert by_part["edge"]["radius"] == pytest.approx(4.0)
    assert by_part["edge"]["length"] == pytest.approx(26.0)


def test_dowel_butt_joint_drilling_and_preview() -> None:
    """На стыке торец-торец (Схема 2) обе панели сверлятся на глубину 0,5 H."""
    p_left = Panel("Полка левая", 0.0, 0.0, 0.0, 300.0, 16.0, 500.0)
    p_right = Panel("Полка правая", 300.0, 0.0, 0.0, 300.0, 16.0, 500.0)
    j = find_joint(p_left, p_right)
    assert j is not None

    dowel = default_dowel_rows()[0]  # D=8, H=38 -> 0.5*H = 19
    sel = dowel.to_selected_fastener_dict(panel_thickness=16.0)
    pt = j.origin + 0.5 * (j.t_min + j.t_max) * j.slide_dir + 0.5 * (j.s_min + j.s_max) * j.slide_dir2

    ha, hb = make_joint_holes(
        j,
        pt,
        sel["diameter"],
        sel["depth"],
        face_diameter=sel["drill_face_diameter"],
        face_depth=sel["drill_face_depth"],
        edge_diameter=sel["drill_edge_diameter"],
        edge_depth=sel["drill_edge_depth"],
        butt_edge_depth=sel["drill_butt_depth"],
    )
    assert ha is not None and hb is not None
    assert ha[3] == pytest.approx(4.0)
    assert ha[4] == pytest.approx(19.0)
    assert hb[3] == pytest.approx(4.0)
    assert hb[4] == pytest.approx(19.0)

    cyls = build_fastener_preview_cylinders(
        j,
        pt,
        diameter=sel["diameter"],
        depth=sel["depth"],
        face_diameter=sel["drill_face_diameter"],
        face_depth=sel["drill_face_depth"],
        edge_diameter=sel["drill_edge_diameter"],
        edge_depth=sel["drill_edge_depth"],
        butt_edge_depth=sel["drill_butt_depth"],
    )
    assert len(cyls) == 2
    assert all(c["radius"] == pytest.approx(4.0) for c in cyls)
    assert all(c["length"] == pytest.approx(19.0) for c in cyls)


def test_dowel_in_joint_scheme_as_aux_and_main() -> None:
    """Шкант работает в схеме стыка (как основной и как дополнительный крепёж) с apply_joints_in_blocks."""
    left = Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0)
    bottom = Panel("Дно", 16.0, 0.0, 0.0, 568.0, 16.0, 500.0)
    blk = Block("Корпус")
    blk.panels = [left, bottom]

    main_ref = FastenerRef(
        fastener_id="ctor_confirmat_1",
        name="Конфирмат 7×50",
        diameter=7.0,
        depth=38.0,
        drill_face_diameter=8.0,
        drill_edge_diameter=5.0,
        drill_edge_depth=38.0,
    )
    aux_dowel_ref = FastenerRef(
        fastener_id="ctor_dowel_1",
        name="Шкант 8×35 (S=16)",
        diameter=8.0,
        depth=26.0,
        drill_face_diameter=8.0,
        drill_face_depth=12.0,
        drill_edge_diameter=8.0,
        drill_edge_depth=26.0,
        drill_butt_depth=19.0,
        edge_offset_y=8.0,
    )
    scheme = JointScheme(
        id="sch_dowel_test",
        name="Конфирмат + Шкант 8×35",
        main_fastener=main_ref,
        aux_fastener=aux_dowel_ref,
        aux_offset_mm=32.0,
        aux_symmetric_pair=False,
        edge_offset_mm=50.0,
        length_rules=[LengthCountRule(max_length_mm=600.0, count=2)],
    )
    rec = JointRecord.from_scheme(scheme, left.uid, bottom.uid)
    blk.add_joint(rec, apply=False)

    issues = apply_joints_in_blocks([blk])
    assert issues == []

    # 2 конфирмата + 2 шканта = 4 отверстия в каждой панели
    left_holes = [h for h in left.holes if hole_joint_uid(h) == rec.uid]
    bot_holes = [h for h in bottom.holes if hole_joint_uid(h) == rec.uid]
    assert len(left_holes) == 4
    assert len(bot_holes) == 4

    # Проверяем глубины шкантов: 12 мм в пласть (left) и 26 мм в торец (bottom), r=4.0 (Ø8)
    dowel_left = [h for h in left_holes if h[4] == pytest.approx(12.0)]
    dowel_bot = [h for h in bot_holes if h[4] == pytest.approx(26.0)]
    assert len(dowel_left) == 2
    assert len(dowel_bot) == 2
    assert all(h[3] == pytest.approx(4.0) for h in dowel_left + dowel_bot)


def test_dowel_svg_schemes_valid_and_themeable() -> None:
    """SVG-схемы шканта (Т-стык и торец-торец) валидны и содержат все обозначения размеров."""
    icons_dir = _ROOT / "ui" / "icons" / "fasteners"
    s1 = icons_dir / "dowel_scheme1.svg"
    s2 = icons_dir / "dowel_scheme2.svg"
    assert s1.is_file()
    assert s2.is_file()

    raw1 = s1.read_text(encoding="utf-8")
    raw2 = s2.read_text(encoding="utf-8")
    root1 = ET.fromstring(raw1)
    root2 = ET.fromstring(raw2)
    assert root1.tag.endswith("svg")
    assert root2.tag.endswith("svg")

    for label in ("D", "H1", "H2", "Y"):
        assert f">{label}<" in raw1, f"В dowel_scheme1.svg нет подписи {label}"
    for label in ("D", "H", "0,5 H", "Y"):
        assert f">{label}<" in raw2, f"В dowel_scheme2.svg нет подписи {label}"

    # Схемы используют перекрашиваемую CAD-палитру NestCraft Studio
    for raw in (raw1, raw2):
        assert "#E2F1FF" in raw
        assert "#38BDF8" in raw
        assert "#F43F5E" in raw


def test_dowel_ui_wiring_ast() -> None:
    """Проверка AST-подключения вкладки «Шкант» и butt_edge_depth без запуска GUI."""
    dialog_files = [
        _ROOT / "ui" / "fastener_constructor_dialog.py",
        _ROOT / "ui" / "fastener_constructor_table.py",
        _ROOT / "ui" / "fastener_preview3d.py",
    ]
    dialog_src = "\n".join(f.read_text(encoding="utf-8") for f in dialog_files)
    for df in dialog_files:
        assert ast.parse(df.read_text(encoding="utf-8"), filename=str(df)) is not None
    assert '"dowel"' in dialog_src
    assert "dowel_scheme1.svg" in dialog_src
    assert "dowel_scheme2.svg" in dialog_src
    assert "DowelParams" in dialog_src
    assert "load_dowel_rows" in dialog_src
    assert "save_dowel_rows" in dialog_src
    assert "validate_dowel_row" in dialog_src

    vp_files = [_ROOT / "ui" / "viewport.py"] + sorted((_ROOT / "ui" / "viewport_core").glob("*.py"))
    vp_src = "\n".join(f.read_text(encoding="utf-8") for f in vp_files)
    for vf in vp_files:
        assert ast.parse(vf.read_text(encoding="utf-8"), filename=str(vf)) is not None
    assert "butt_edge_depth" in vp_src
    assert "drill_butt_depth" in vp_src

    assert set(DOWEL_FORMULA_FIELDS) == {"d", "h", "h1", "h2", "y"}


@pytest.mark.gui
def test_fastener_constructor_dialog_dowel_tab_gui(monkeypatch, tmp_path: Path) -> None:
    """GUI-тест вкладки «Шкант» в FastenerConstructorDialog (колонки, формулы, выбор, темы)."""
    pytest.importorskip("PyQt6")
    from PyQt6.QtWidgets import QApplication
    import domain.fastener_constructor as fc
    import domain.fastener_corner_bracket as fcb
    import domain.fastener_double_minifix as fdm
    import domain.fastener_shelf_pin as fsp
    from ui.fastener_constructor_dialog import FastenerConstructorDialog
    from ui.theme import DARK, LIGHT, apply_theme

    monkeypatch.setattr(fc, "_storage_file", lambda custom_path=None: tmp_path / "confirmat.json")
    monkeypatch.setattr(fc, "_eccentric_storage_file", lambda custom_path=None: tmp_path / "eccentric.json")
    monkeypatch.setattr(fdm, "_double_minifix_storage_file", lambda custom_path=None: tmp_path / "double_minifix.json")
    monkeypatch.setattr(fc, "_dowel_storage_file", lambda custom_path=None: tmp_path / "dowel.json")
    monkeypatch.setattr(fc, "_hinge_storage_file", lambda custom_path=None: tmp_path / "hinge.json")
    monkeypatch.setattr(fsp, "_shelf_pin_storage_file", lambda custom_path=None: tmp_path / "shelf_pin.json")
    monkeypatch.setattr(fcb, "_corner_bracket_storage_file", lambda custom_path=None: tmp_path / "corner_bracket.json")
    monkeypatch.setattr(fc, "_SESSION_ROWS", None)
    monkeypatch.setattr(fc, "_SESSION_ECCENTRIC_ROWS", None)
    monkeypatch.setattr(fdm, "_SESSION_DOUBLE_MINIFIX_ROWS", None)
    monkeypatch.setattr(fc, "_SESSION_DOWEL_ROWS", None)
    monkeypatch.setattr(fc, "_SESSION_HINGE_ROWS", None)
    monkeypatch.setattr(fsp, "_SESSION_SHELF_PIN_ROWS", None)
    monkeypatch.setattr(fcb, "_SESSION_CORNER_BRACKET_ROWS", None)

    app = QApplication.instance() or QApplication([])
    assert app is not None
    apply_theme(app, LIGHT)

    dlg = FastenerConstructorDialog(panel_thickness=16.0)
    try:
        assert dlg._type_buttons["dowel"].isEnabled()
        dlg._select_type("dowel")

        headers = [dlg.table.horizontalHeaderItem(c).text() for c in range(dlg.table.columnCount())]
        assert headers == ["№", "Наименование", "D", "H", "H1", "H2", "Y"]
        assert dlg.table.rowCount() == 2

        # Формула =t / 2 на Y и пересчёт при смене толщины плиты 16 -> 20
        dlg.table.setCurrentCell(0, 6)
        dlg.formula_edit.setText("=t / 2")
        dlg._apply_formula_bar()
        assert dlg._dowel_rows[0].y == pytest.approx(8.0)

        dlg.thickness_spin.setValue(20.0)
        assert dlg._dowel_rows[0].y == pytest.approx(10.0)

        sel = dlg.selected_fastener()
        assert sel is not None
        assert sel["type"] == "dowel"
        assert sel["drill_face_depth"] == pytest.approx(12.0)
        assert sel["drill_edge_depth"] == pytest.approx(26.0)
        assert sel["drill_butt_depth"] == pytest.approx(19.0)

        dlg._save_rows()
        assert (tmp_path / "dowel.json").is_file()

        apply_theme(app, DARK)
        dlg.refresh_theme()
        dlg.preview.repaint()
        dlg.scheme.repaint()
        apply_theme(app, LIGHT)
        dlg.refresh_theme()

        dlg._select_type("confirmat")
        assert dlg.table.columnCount() == 6
    finally:
        dlg.close()
