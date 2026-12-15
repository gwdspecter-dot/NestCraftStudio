"""Тесты параметрического полкодержателя в Конструкторе фурнитуры, схемах стыков и 3D-присадке."""

from __future__ import annotations

import ast
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from domain.fastener_constructor import (
    SHELF_PIN_FORMULA_FIELDS,
    ShelfPinParams,
    apply_shelf_pin_cell_input,
    compute_rows_dirty_state,
    default_shelf_pin_rows,
    list_constructor_fasteners,
    load_shelf_pin_rows,
    recalculate_shelf_pin_row,
    reset_shelf_pin_rows,
    save_shelf_pin_rows,
    validate_shelf_pin_row,
)
from domain.joint import (
    JointRecord,
    apply_joints_in_blocks,
    build_fastener_preview_cylinders,
    build_scheme_joint_commit,
    find_joint,
    find_joint_placement_for_hole,
    hole_joint_uid,
    make_joint_holes,
)
from domain.joint_records import _fastener_display_name
from domain.joint_schemes import (
    FastenerRef,
    JointScheme,
    LengthCountRule,
    evaluate_scheme_fasteners,
    resolve_scheme_fastener_ref,
)
from models.panel import Block, Panel

_ROOT = Path(__file__).resolve().parent.parent


def test_shelf_pin_defaults_match_specification() -> None:
    """Встроенные строки полкодержателя соответствуют таблице параметров (кроме поля «Цвет»)."""
    rows = default_shelf_pin_rows()
    assert len(rows) == 2

    glass, wood = rows
    assert glass.name == "Стеклодержатель"
    assert (glass.d, glass.h, glass.y) == (2.0, 2.0, -3.0)

    assert wood.name == "Полкодержатель для деревянных полок, оцинкованный"
    assert (wood.d, wood.h, wood.y) == (5.0, 8.0, 2.5)

    sel_wood = wood.to_selected_fastener_dict(panel_thickness=16.0)
    assert sel_wood["type"] == "shelf_pin"
    assert sel_wood["fastener_type"] == "shelf_pin"
    assert sel_wood["diameter"] == pytest.approx(5.0)
    assert sel_wood["depth"] == pytest.approx(8.0)
    assert sel_wood["drill_face_diameter"] == pytest.approx(5.0)
    assert sel_wood["drill_face_depth"] == pytest.approx(8.0)
    assert sel_wood["drill_edge_diameter"] == pytest.approx(0.0)
    assert sel_wood["drill_edge_depth"] == pytest.approx(0.0)
    assert sel_wood["drill_through"] is False
    assert sel_wood["shelf_pin_offset_y"] == pytest.approx(2.5)

    sel_glass = glass.to_selected_fastener_dict(panel_thickness=16.0)
    assert sel_glass["shelf_pin_offset_y"] == pytest.approx(-3.0)


def test_shelf_pin_formulas_signed_y_cycle_and_rollback() -> None:
    """Формулы с t и полями D/H/Y пересчитываются, отрицательный Y разрешён, циклы откатываются."""
    row = ShelfPinParams()

    # Формула Y = D / 2 (верх штифта вровень с низом полки)
    ok, err = apply_shelf_pin_cell_input(row, "y", "=D / 2", panel_thickness=16.0)
    assert ok and err == ""
    assert row.y == pytest.approx(2.5)
    assert row.formula_for("y") == "D / 2"

    # Смена D автоматически пересчитывает Y
    ok, err = apply_shelf_pin_cell_input(row, "d", "6", panel_thickness=16.0)
    assert ok and err == ""
    assert row.d == pytest.approx(6.0)
    assert row.y == pytest.approx(3.0)

    # Формула H = t / 2 зависит от толщины плиты
    ok, err = apply_shelf_pin_cell_input(row, "h", "=t / 2", panel_thickness=16.0)
    assert ok and err == ""
    assert row.h == pytest.approx(8.0)
    errs = recalculate_shelf_pin_row(row, panel_thickness=22.0)
    assert errs == {}
    assert row.h == pytest.approx(11.0)

    # Попытка создать цикл D = Y * 2 откатывается без повреждения строки
    ok, err = apply_shelf_pin_cell_input(row, "d", "=Y * 2", panel_thickness=22.0)
    assert not ok
    assert "цикл" in err.lower()
    assert row.d == pytest.approx(6.0)
    assert row.y == pytest.approx(3.0)

    # Отрицательное значение Y (как у стеклодержателя) и отрицательная формула разрешены
    ok, err = apply_shelf_pin_cell_input(row, "y", "-3", panel_thickness=16.0)
    assert ok and err == ""
    assert row.y == pytest.approx(-3.0)

    ok, err = apply_shelf_pin_cell_input(row, "y", "=-(t / 4)", panel_thickness=16.0)
    assert ok and err == ""
    assert row.y == pytest.approx(-4.0)

    # Относительная правка += и отключение отверстия через 0
    ok, err = apply_shelf_pin_cell_input(row, "y", "+= 1.5", panel_thickness=16.0)
    assert ok and err == ""
    assert row.y == pytest.approx(-2.5)

    ok, err = apply_shelf_pin_cell_input(row, "h", "0", panel_thickness=16.0)
    assert ok and err == ""
    assert row.h == pytest.approx(0.0)

    # Выход за границы (D < 0 или Y < -100) отклоняется с откатом
    ok, err = apply_shelf_pin_cell_input(row, "d", "-2", panel_thickness=16.0)
    assert not ok
    assert row.d == pytest.approx(6.0)

    ok, err = apply_shelf_pin_cell_input(row, "y", "-150", panel_thickness=16.0)
    assert not ok
    assert row.y == pytest.approx(-2.5)


def test_shelf_pin_validation_warnings_and_dirty_state() -> None:
    """Инженерные предупреждения и расчёт dirty-состояния корректны для полкодержателя."""
    saved = default_shelf_pin_rows()
    edited = [r.clone() for r in saved]

    assert validate_shelf_pin_row(saved[0], panel_thickness=16.0) == []
    assert validate_shelf_pin_row(saved[1], panel_thickness=16.0) == []

    dirty, idx_set = compute_rows_dirty_state(edited, saved, panel_thickness=16.0)
    assert not dirty
    assert idx_set == set()

    # Формула H = t / 2 на обеих версиях: смена толщины плиты не помечает строку изменённой
    for r in (saved[1], edited[1]):
        apply_shelf_pin_cell_input(r, "h", "=t / 2", panel_thickness=16.0)
    recalculate_shelf_pin_row(edited[1], panel_thickness=22.0)
    dirty_t, idx_t = compute_rows_dirty_state(edited, saved, panel_thickness=22.0)
    assert not dirty_t
    assert idx_t == set()

    # Предупреждения: отключено (D=0/H=0), сквозной выход (H >= t), тонкий остаток стенки (< 3 мм)
    disabled = ShelfPinParams(name="Выкл", d=5.0, h=0.0, y=2.5)
    assert any("отключено" in w.lower() for w in validate_shelf_pin_row(disabled, panel_thickness=16.0))

    through = ShelfPinParams(name="Сквозной", d=5.0, h=16.0, y=2.5)
    assert any("сквозной" in w.lower() for w in validate_shelf_pin_row(through, panel_thickness=16.0))

    thin_wall = ShelfPinParams(name="Тонкая стенка", d=5.0, h=14.0, y=2.5)
    assert any("меньше 3 мм" in w.lower() for w in validate_shelf_pin_row(thin_wall, panel_thickness=16.0))

    edited[0].y = -2.0
    dirty, idx_set = compute_rows_dirty_state(edited, saved, panel_thickness=16.0)
    assert dirty
    assert idx_set == {0}


def test_shelf_pin_persistence_roundtrip_and_reset(tmp_path: Path) -> None:
    """Сохранение, загрузка и сброс таблицы полкодержателей сохраняют отрицательный Y и формулы."""
    path = tmp_path / "shelf_pin_rows.json"
    rows = default_shelf_pin_rows()
    apply_shelf_pin_cell_input(rows[1], "y", "=D / 2", panel_thickness=16.0)
    rows.append(ShelfPinParams(name="Полкодержатель 5×10", d=5.0, h=10.0, y=0.0))

    save_shelf_pin_rows(rows, selected_index=2, custom_path=path)
    assert path.is_file()

    loaded, sel = load_shelf_pin_rows(custom_path=path)
    assert sel == 2
    assert len(loaded) == 3
    assert loaded[0].y == pytest.approx(-3.0)
    assert loaded[1].formula_for("y") == "D / 2"
    assert loaded[2].name == "Полкодержатель 5×10"
    assert (loaded[2].d, loaded[2].h, loaded[2].y) == (5.0, 10.0, 0.0)

    reset_shelf_pin_rows(custom_path=path)
    assert not path.is_file()
    loaded2, sel2 = load_shelf_pin_rows(custom_path=path)
    assert sel2 == 0
    assert len(loaded2) == 2


def test_list_constructor_fasteners_includes_shelf_pin_and_keeps_compat() -> None:
    """list_constructor_fasteners включает полкодержатели и сохраняет обратную совместимость."""
    all_items = list_constructor_fasteners(
        shelf_pin_rows=default_shelf_pin_rows(),
        panel_thickness=16.0,
    )
    sp_items = [it for it in all_items if it.get("fastener_type") == "shelf_pin"]
    assert len(sp_items) == 2
    assert sp_items[0]["fastener_id"] == "ctor_shelf_pin_1"
    assert sp_items[0]["type_label"] == "Полкодержатель"
    assert sp_items[0]["shelf_pin_offset_y"] == pytest.approx(-3.0)
    assert sp_items[0]["drill_edge_diameter"] == pytest.approx(0.0)
    assert sp_items[0]["drill_edge_depth"] == pytest.approx(0.0)

    assert sp_items[1]["fastener_id"] == "ctor_shelf_pin_2"
    assert sp_items[1]["drill_face_diameter"] == pytest.approx(5.0)
    assert sp_items[1]["drill_face_depth"] == pytest.approx(8.0)
    assert sp_items[1]["shelf_pin_offset_y"] == pytest.approx(2.5)

    # Передача только confirmat_rows не подмешивает полкодержатели (обратная совместимость)
    only_conf = list_constructor_fasteners(confirmat_rows=[], panel_thickness=16.0)
    assert only_conf
    assert all(it.get("type_label") == "Конфирмат" for it in only_conf)


def test_shelf_pin_t_joint_drilling_signed_y_and_gap() -> None:
    """Сверление полкодержателя: только глухое отверстие в боковине с точным смещением Y (+/0/-) и с зазором."""
    side = Panel("Боковина левая", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0)
    # Полка на высоте y=300..316 (нижняя пласть y=300), с зазором 1.5 мм от боковины (x=17.5)
    shelf = Panel("Полка", 17.5, 300.0, 0.0, 565.0, 16.0, 500.0)
    j = find_joint(side, shelf, tol=3.0)
    assert j is not None

    pt = j.origin + 0.5 * (j.t_min + j.t_max) * j.slide_dir + 0.5 * (j.s_min + j.s_max) * j.slide_dir2

    # 1) Стандартный полкодержатель Ø5×8, Y = +2.5 мм -> ось на 2.5 мм ниже нижней пласти полки (y = 297.5)
    ha, hb = make_joint_holes(
        j,
        pt,
        5.0,
        8.0,
        face_diameter=5.0,
        face_depth=8.0,
        edge_diameter=0.0,
        edge_depth=0.0,
        shelf_pin_offset_y=2.5,
    )
    assert ha is not None
    assert hb is None  # полка не сверлится
    # У вертикальной боковины (size_x=16) локальный (lx, ly, lz) совпадает с мировым (x, y, z)
    assert ha[1] == pytest.approx(297.5)
    assert ha[3] == pytest.approx(2.5)   # радиус Ø5/2
    assert ha[4] == pytest.approx(8.0)   # глубина H=8 мм
    assert ha[5] == "X"

    # 2) Y = 0.0 -> ось точно в плоскости нижней пласти полки (y = 300.0)
    ha0, hb0 = make_joint_holes(
        j,
        pt,
        5.0,
        8.0,
        face_diameter=5.0,
        face_depth=8.0,
        edge_diameter=0.0,
        edge_depth=0.0,
        shelf_pin_offset_y=0.0,
    )
    assert ha0 is not None and hb0 is None
    assert ha0[1] == pytest.approx(300.0)

    # 3) Стеклодержатель Ø2×2, Y = -3.0 мм -> ось на 3 мм выше нижней пласти полки (y = 303.0)
    ha_neg, hb_neg = make_joint_holes(
        j,
        pt,
        2.0,
        2.0,
        face_diameter=2.0,
        face_depth=2.0,
        edge_diameter=0.0,
        edge_depth=0.0,
        shelf_pin_offset_y=-3.0,
    )
    assert ha_neg is not None and hb_neg is None
    assert ha_neg[1] == pytest.approx(303.0)
    assert ha_neg[3] == pytest.approx(1.0)
    assert ha_neg[4] == pytest.approx(2.0)


def test_shelf_pin_preview_cylinders_both_sides() -> None:
    """3D-превью полкодержателя строит 3 сегмента (штифт, буртик, опора) для левой и правой боковины."""
    left = Panel("Боковина левая", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0)
    right = Panel("Боковина правая", 584.0, 0.0, 0.0, 16.0, 720.0, 500.0)
    shelf = Panel("Полка", 16.0, 300.0, 0.0, 568.0, 16.0, 500.0)

    for side, expected_dir_x in ((left, 1.0), (right, -1.0)):
        j = find_joint(side, shelf)
        assert j is not None
        pt = j.origin + 0.5 * (j.t_min + j.t_max) * j.slide_dir + 0.5 * (j.s_min + j.s_max) * j.slide_dir2
        cyls = build_fastener_preview_cylinders(
            j,
            pt,
            diameter=5.0,
            depth=8.0,
            face_diameter=5.0,
            face_depth=8.0,
            edge_diameter=0.0,
            edge_depth=0.0,
            shelf_pin_offset_y=2.5,
        )
        assert len(cyls) == 3
        by_part = {c["part"]: c for c in cyls}
        assert set(by_part.keys()) == {"face", "collar", "pin_support"}
        # Штифт в боковине Ø5 × 8 мм, на высоте y = 297.5
        assert by_part["face"]["radius"] == pytest.approx(2.5)
        assert by_part["face"]["length"] == pytest.approx(8.0)
        assert float(by_part["face"]["start"][1]) == pytest.approx(297.5)
        # Буртик толще штифта и выступает в сторону полки
        assert by_part["collar"]["radius"] > by_part["face"]["radius"]
        assert by_part["pin_support"]["radius"] == pytest.approx(2.5)
        assert float(by_part["pin_support"]["axis_vec"][0]) == pytest.approx(expected_dir_x)


def test_shelf_pin_in_joint_scheme_commit_apply_and_drag_lookup() -> None:
    """Полкодержатель работает в схемах стыков, сохраняет Y в JointRecord и находится при перетаскивании."""
    side = Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0)
    shelf = Panel("Полка", 16.0, 350.0, 0.0, 568.0, 16.0, 500.0)
    blk = Block("Шкаф")
    blk.panels = [side, shelf]

    pin_ref = FastenerRef(
        fastener_id="ctor_shelf_pin_2",
        name="Полкодержатель для деревянных полок, оцинкованный",
        diameter=5.0,
        depth=8.0,
        drill_face_diameter=5.0,
        drill_face_depth=8.0,
        drill_edge_diameter=0.0,
        drill_edge_depth=0.0,
        shelf_pin_offset_y=2.5,
    )
    assert pin_ref.is_shelf_pin is True
    # Проверяем резолвинг из списка Конструктора (в т.ч. сохранение отрицательного и нулевого Y)
    ctor_list = list_constructor_fasteners(shelf_pin_rows=default_shelf_pin_rows(), panel_thickness=16.0)
    resolved_glass = resolve_scheme_fastener_ref(
        FastenerRef(fastener_id="ctor_shelf_pin_1", name="Стеклодержатель"),
        constructor_fasteners=ctor_list,
    )
    assert resolved_glass is not None
    assert resolved_glass.shelf_pin_offset_y == pytest.approx(-3.0)
    assert resolved_glass.drill_face_depth == pytest.approx(2.0)

    scheme = JointScheme(
        id="sch_shelf_pin_test",
        name="Полкодержатели (2 шт.)",
        main_fastener=pin_ref,
        edge_offset_mm=50.0,
        length_rules=[LengthCountRule(max_length_mm=600.0, count=2)],
    )
    j = find_joint(side, shelf)
    assert j is not None
    placements = evaluate_scheme_fasteners(j, scheme)
    assert len(placements) == 2
    assert all(p.shelf_pin_offset_y == pytest.approx(2.5) for p in placements)

    rec = JointRecord.from_scheme(scheme, side.uid, shelf.uid)
    assert rec.params.get("shelf_pin_offset_y") == pytest.approx(2.5)
    assert _fastener_display_name(rec) == "Полкодержатель"

    # Круговой тест build_scheme_joint_commit + apply_joints_in_blocks
    commit_rec, commit_pls, commit_holes_a, commit_holes_b, commit_issues = build_scheme_joint_commit(
        j,
        scheme,
    )
    assert commit_rec is not None
    assert len(commit_pls) == 2
    assert len(commit_holes_a) == 2
    assert commit_holes_b == []
    assert commit_issues == []

    blk.add_joint(rec, apply=False)
    issues = apply_joints_in_blocks([blk])
    assert issues == []

    side_holes = [h for h in side.holes if hole_joint_uid(h) == rec.uid]
    shelf_holes = [h for h in shelf.holes if hole_joint_uid(h) == rec.uid]
    assert len(side_holes) == 2
    assert len(shelf_holes) == 0
    assert all(h[1] == pytest.approx(347.5) for h in side_holes)
    assert all(h[3] == pytest.approx(2.5) and h[4] == pytest.approx(8.0) for h in side_holes)

    # Поиск слота для перетаскивания по 3D-отверстию находит нужный слот
    hit = find_joint_placement_for_hole(j, rec, side, side_holes[0])
    assert hit is not None
    assert hit["slot_key"] in ("main:1", "main:2")
    assert hit["shelf_pin_offset_y"] == pytest.approx(2.5)


def test_shelf_pin_svg_scheme_valid_and_themeable() -> None:
    """CAD-схема полкодержателя валидна, содержит D/H/Y и перекрашивается под темы."""
    s1 = _ROOT / "ui" / "icons" / "fasteners" / "shelf_pin_scheme1.svg"
    assert s1.is_file()

    raw = s1.read_text(encoding="utf-8")
    root = ET.fromstring(raw)
    assert root.tag.endswith("svg")

    for label in ("D", "H", "Y"):
        assert f">{label}<" in raw, f"В shelf_pin_scheme1.svg нет подписи {label}"

    for token in ("#1E293B", "#0F141C", "#787880", "#E2F1FF", "#F43F5E", "#38BDF8", "#FBBF24"):
        assert token in raw, f"В shelf_pin_scheme1.svg отсутствует токен палитры {token}"


def test_shelf_pin_ui_wiring_ast() -> None:
    """AST-проверка подключения вкладки «Полкодержатель» и shelf_pin_offset_y без GUI."""
    dialog_files = [
        _ROOT / "ui" / "fastener_constructor_dialog.py",
        _ROOT / "ui" / "fastener_constructor_table.py",
        _ROOT / "ui" / "fastener_preview3d.py",
        _ROOT / "ui" / "joint_schemes_pickers.py",
    ]
    dialog_src = "\n".join(f.read_text(encoding="utf-8") for f in dialog_files)
    for df in dialog_files:
        assert ast.parse(df.read_text(encoding="utf-8"), filename=str(df)) is not None
    assert '"shelf_pin"' in dialog_src
    assert "shelf_pin_scheme1.svg" in dialog_src
    assert "ShelfPinParams" in dialog_src
    assert "load_shelf_pin_rows" in dialog_src
    assert "save_shelf_pin_rows" in dialog_src
    assert "validate_shelf_pin_row" in dialog_src
    assert "shelf_pin_offset_y" in dialog_src

    vp_files = [_ROOT / "ui" / "viewport.py"] + sorted((_ROOT / "ui" / "viewport_core").glob("*.py"))
    vp_src = "\n".join(f.read_text(encoding="utf-8") for f in vp_files)
    for vf in vp_files:
        assert ast.parse(vf.read_text(encoding="utf-8"), filename=str(vf)) is not None
    assert "shelf_pin_offset_y" in vp_src
    assert '"collar"' in vp_src
    assert '"pin_support"' in vp_src

    assert set(SHELF_PIN_FORMULA_FIELDS) == {"d", "h", "y"}


@pytest.mark.gui
def test_fastener_constructor_dialog_shelf_pin_tab_gui(monkeypatch, tmp_path: Path) -> None:
    """GUI-тест вкладки «Полкодержатель» в FastenerConstructorDialog (колонки, формулы, -Y, темы)."""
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
        assert dlg._type_buttons["shelf_pin"].isEnabled()
        dlg._select_type("shelf_pin")

        headers = [dlg.table.horizontalHeaderItem(c).text() for c in range(dlg.table.columnCount())]
        assert headers == ["№", "Наименование", "D", "H", "Y"]
        assert dlg.table.rowCount() == 2
        assert dlg.table.item(0, 1).text() == "Стеклодержатель"
        assert dlg.table.item(0, 4).text() == "-3"
        assert dlg.table.item(1, 1).text() == "Полкодержатель для деревянных полок, оцинкованный"
        assert dlg.table.item(1, 4).text() == "2.5"

        # Формула =D / 2 в колонке Y (индекс 4) на 2-й строке и пересчёт при смене D
        dlg.table.setCurrentCell(1, 4)
        dlg.formula_edit.setText("=D / 2")
        dlg._apply_formula_bar()
        assert dlg._shelf_pin_rows[1].y == pytest.approx(2.5)

        sel = dlg.selected_fastener()
        assert sel is not None
        assert sel["type"] == "shelf_pin"
        assert sel["drill_face_diameter"] == pytest.approx(5.0)
        assert sel["drill_face_depth"] == pytest.approx(8.0)
        assert sel["drill_edge_diameter"] == pytest.approx(0.0)
        assert sel["shelf_pin_offset_y"] == pytest.approx(2.5)

        dlg._save_rows()
        assert (tmp_path / "shelf_pin.json").is_file()

        apply_theme(app, DARK)
        dlg.refresh_theme()
        dlg.preview.repaint()
        dlg.scheme.repaint()
        apply_theme(app, LIGHT)
        dlg.refresh_theme()
    finally:
        dlg.close()
