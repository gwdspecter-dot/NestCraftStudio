"""Тесты параметрической эксцентриковой стяжки в Конструкторе фурнитуры и стыках."""

from __future__ import annotations

import ast
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from domain.fastener_constructor import (
    ECCENTRIC_FORMULA_FIELDS,
    EccentricParams,
    apply_eccentric_cell_input,
    compute_rows_dirty_state,
    default_eccentric_rows,
    list_constructor_fasteners,
    load_eccentric_rows,
    recalculate_eccentric_row,
    save_eccentric_rows,
    validate_eccentric_row,
)
from domain.joint import (
    JointRecord,
    apply_joints_in_blocks,
    find_joint,
    hole_joint_uid,
    make_joint_eccentric_cam_hole,
    make_joint_holes,
)
from domain.joint_schemes import FastenerRef, JointScheme, LengthCountRule
from models.panel import Block, Panel

_ROOT = Path(__file__).resolve().parent.parent


def test_eccentric_defaults_match_specification() -> None:
    """Встроенные строки Rastex (Twister / Rapid S) соответствуют таблице параметров."""
    rows = default_eccentric_rows()
    assert len(rows) == 2

    twister, rapid = rows
    assert twister.name == "Стяжка Rastex (Twister)"
    assert (twister.d1, twister.h1) == (5.0, 13.0)
    assert (twister.d, twister.h) == (8.0, 34.0)
    assert (twister.d2, twister.h2) == (15.0, 13.0)
    assert (twister.x, twister.y, twister.a) == (34.0, 8.0, 0.0)

    assert rapid.name == "Стяжка Rastex (Rapid S)"
    assert (rapid.d1, rapid.h1) == (8.0, 13.0)
    assert (rapid.d, rapid.h) == (8.0, 34.0)
    assert (rapid.d2, rapid.h2) == (15.0, 13.0)
    assert (rapid.x, rapid.y, rapid.a) == (34.0, 8.0, 0.0)


def test_eccentric_formulas_recalc_cycle_and_rollback() -> None:
    """Формулы в ячейках эксцентрика пересчитываются от t и соседних полей, циклы откатываются."""
    row = EccentricParams()

    # Формула Y = t / 2
    ok, err = apply_eccentric_cell_input(row, "y", "=t / 2", panel_thickness=16.0)
    assert ok and err == ""
    assert row.y == pytest.approx(8.0)
    assert row.formula_for("y") == "t / 2"

    # Смена толщины плиты 16 -> 22 пересчитывает Y -> 11
    errs = recalculate_eccentric_row(row, panel_thickness=22.0)
    assert errs == {}
    assert row.y == pytest.approx(11.0)

    # Формула H = X + 4 и изменение X автоматически двигают H
    ok, err = apply_eccentric_cell_input(row, "h", "=X + 4", panel_thickness=16.0)
    assert ok and err == ""
    assert row.h == pytest.approx(38.0)

    ok, err = apply_eccentric_cell_input(row, "x", "24", panel_thickness=16.0)
    assert ok and err == ""
    assert row.x == pytest.approx(24.0)
    assert row.h == pytest.approx(28.0)

    # Попытка создать цикл X = H - 4 откатывается
    ok, err = apply_eccentric_cell_input(row, "x", "=H - 4", panel_thickness=16.0)
    assert not ok
    assert "Цикл" in err or "цикл" in err.lower()
    assert row.x == pytest.approx(24.0)
    assert row.h == pytest.approx(28.0)

    # Проверка знакового смещения A (отрицательные значения допустимы)
    ok, err = apply_eccentric_cell_input(row, "a", "-4.5", panel_thickness=16.0)
    assert ok and err == ""
    assert row.a == pytest.approx(-4.5)


def test_eccentric_validation_warnings_and_dirty_state() -> None:
    """Инженерные предупреждения и расчёт dirty-строк работают для эксцентриковой стяжки."""
    saved = default_eccentric_rows()
    edited = [r.clone() for r in saved]

    dirty, idx_set = compute_rows_dirty_state(edited, saved, panel_thickness=16.0)
    assert not dirty
    assert idx_set == set()

    # Увеличиваем H1 сверх толщины плиты, H2 сверх толщины плиты и X > H + D2/2
    edited[0].h1 = 18.0
    edited[0].h2 = 17.0
    edited[0].x = 45.0  # X - D2/2 = 37.5 > H (34)
    warnings = validate_eccentric_row(edited[0], panel_thickness=16.0)
    assert any("H1" in w for w in warnings)
    assert any("H2" in w for w in warnings)
    assert any("X=" in w for w in warnings)

    dirty, idx_set = compute_rows_dirty_state(edited, saved, panel_thickness=16.0)
    assert dirty
    assert idx_set == {0}


def test_eccentric_persistence_roundtrip(tmp_path: Path) -> None:
    """Сохранение и загрузка таблицы эксцентриковых стяжек сохраняет значения, формулы и выбор."""
    path = tmp_path / "eccentric_rows.json"
    rows = default_eccentric_rows()
    apply_eccentric_cell_input(rows[1], "y", "=t / 2", panel_thickness=18.0)
    rows.append(
        EccentricParams(
            name="Minifix 24",
            d1=5.0,
            h1=11.0,
            d=8.0,
            h=24.0,
            d2=15.0,
            h2=12.5,
            x=24.0,
            y=8.0,
            a=2.0,
        )
    )
    save_eccentric_rows(rows, selected_index=2, custom_path=path)
    assert path.is_file()
    loaded, sel = load_eccentric_rows(custom_path=path)
    assert sel == 2
    assert len(loaded) == 3
    assert loaded[1].formula_for("y") == "t / 2"
    assert loaded[2].name == "Minifix 24"
    assert loaded[2].x == pytest.approx(24.0)
    assert loaded[2].a == pytest.approx(2.0)


def test_list_constructor_fasteners_includes_eccentric_rows() -> None:
    """list_constructor_fasteners отдаёт конфирматы + эксцентрики с полным набором полей сверления."""
    items = list_constructor_fasteners(
        eccentric_rows=default_eccentric_rows(),
        panel_thickness=16.0,
        include_eccentric=True,
    )
    ecc_items = [it for it in items if it.get("type") == "minifix"]
    assert len(ecc_items) == 2
    twister = ecc_items[0]
    assert twister["fastener_id"] == "ctor_ecc_1"
    assert twister["type_label"] == "Эксцентриковая стяжка"
    assert twister["drill_face_diameter"] == pytest.approx(5.0)
    assert twister["drill_face_depth"] == pytest.approx(13.0)
    assert twister["drill_edge_diameter"] == pytest.approx(8.0)
    assert twister["drill_edge_depth"] == pytest.approx(34.0)
    assert twister["cam_diameter"] == pytest.approx(15.0)
    assert twister["cam_depth"] == pytest.approx(13.0)
    assert twister["cam_offset_x"] == pytest.approx(34.0)
    assert twister["edge_offset_y"] == pytest.approx(8.0)
    assert twister["face_offset_a"] == pytest.approx(0.0)


def test_eccentric_joint_drills_three_holes_and_persists_in_scheme() -> None:
    """Эксцентриковая стяжка сверлит 3 отверстия: глухое D1×H1 в пласть, D×H в торец и чашку D2×H2 на X."""
    left = Panel("Бок Л", 0, 0, 0, 16, 720, 500, rebuild=False)
    bottom = Panel("Дно", 16, 0, 0, 568, 16, 500, rebuild=False)
    blk = Block("Корпус")
    blk.add_panel(left)
    blk.add_panel(bottom)

    joint = find_joint(left, bottom)
    assert joint is not None
    pt = (16.0, 8.0, 100.0)

    # 1) Прямая проверка make_joint_holes + make_joint_eccentric_cam_hole
    # Формат отверстия в CADKernel: (lx, ly, lz, radius, depth, axis)
    ha, hb = make_joint_holes(
        joint,
        pt,
        5.0,
        34.0,
        face_diameter=5.0,
        face_depth=13.0,
        edge_diameter=8.0,
        edge_depth=34.0,
    )
    # В пласть боковины (толщина 16) должно быть глухое Ø5×13 (r=2.5, не сквозное 16!)
    assert ha[3] == pytest.approx(2.5)
    assert ha[4] == pytest.approx(13.0)
    assert ha[5] == "X"
    # В торец дна: Ø8×34 (r=4.0)
    assert hb[3] == pytest.approx(4.0)
    assert hb[4] == pytest.approx(34.0)
    assert hb[5] == "X"

    cam_side, cam_hole = make_joint_eccentric_cam_hole(
        joint,
        pt,
        cam_diameter=15.0,
        cam_depth=13.0,
        cam_offset_x=34.0,
    )
    assert cam_side == "b"
    assert cam_hole is not None
    assert cam_hole[0] == pytest.approx(34.0)  # X от торца стыка внутрь дна
    assert cam_hole[2] == pytest.approx(100.0)
    assert cam_hole[3] == pytest.approx(7.5)   # Ø15 -> r=7.5
    assert cam_hole[4] == pytest.approx(13.0)  # H2=13
    assert cam_hole[5] == "Y"                  # перпендикулярно пласти дна

    # 2) Проверка через схему стыка и apply_joints_in_blocks (2 стяжки -> 2 отверстия в боке, 4 в дне)
    ecc_ref = FastenerRef(
        fastener_id="ctor_ecc_1",
        name="Стяжка Rastex (Twister)",
        diameter=5.0,
        depth=34.0,
        drill_face_diameter=5.0,
        drill_face_depth=13.0,
        drill_edge_diameter=8.0,
        drill_edge_depth=34.0,
        cam_diameter=15.0,
        cam_depth=13.0,
        cam_offset_x=34.0,
        edge_offset_y=8.0,
        face_offset_a=0.0,
    )
    scheme = JointScheme(
        id="sch_ecc_test",
        name="Эксцентрик 16мм тест",
        main_fastener=ecc_ref,
        edge_offset_mm=50.0,
        length_rules=[LengthCountRule(max_length_mm=600.0, count=2)],
    )
    jr = JointRecord.from_scheme(scheme, left.uid, bottom.uid)
    blk.add_joint(jr, apply=False)
    apply_joints_in_blocks([blk])

    left_holes = [h for h in left.holes if hole_joint_uid(h) == jr.uid]
    bottom_holes = [h for h in bottom.holes if hole_joint_uid(h) == jr.uid]
    assert len(left_holes) == 2
    assert all(h[3] == pytest.approx(2.5) and h[4] == pytest.approx(13.0) for h in left_holes)

    # В дне: 2 торцевых Ø8×34 (r=4.0) + 2 чашки эксцентрика Ø15×13 (r=7.5) на X=34
    assert len(bottom_holes) == 4
    edge_holes = [h for h in bottom_holes if h[3] == pytest.approx(4.0)]
    cam_holes = [h for h in bottom_holes if h[3] == pytest.approx(7.5)]
    assert len(edge_holes) == 2
    assert len(cam_holes) == 2
    assert all(
        h[4] == pytest.approx(13.0) and h[0] == pytest.approx(34.0) and h[5] == "Y"
        for h in cam_holes
    )


def test_minifix_svg_schematics_valid_and_labeled() -> None:
    """Обе SVG-схемы эксцентриковой стяжки валидны и содержат все размерные обозначения."""
    icons_dir = _ROOT / "ui" / "icons" / "fasteners"
    s1 = icons_dir / "minifix_scheme1.svg"
    s2 = icons_dir / "minifix_scheme2.svg"
    assert s1.is_file() and s2.is_file()

    txt1 = s1.read_text(encoding="utf-8")
    txt2 = s2.read_text(encoding="utf-8")
    for name, raw in (("minifix_scheme1.svg", txt1), ("minifix_scheme2.svg", txt2)):
        root = ET.fromstring(raw)
        assert root.tag.endswith("svg"), f"{name}: корень не <svg>"
        assert root.attrib.get("viewBox"), f"{name}: отсутствует viewBox"

    for label in ("D1", "H1", "D", "H", "D2", "H2", "X", "Y"):
        assert f">{label}<" in txt1, f"В minifix_scheme1.svg отсутствует подпись {label}"
    for label in ("D1", "H1", "D", "H", "A", "Y"):
        assert f">{label}<" in txt2, f"В minifix_scheme2.svg отсутствует подпись {label}"


def test_dialog_and_viewport_ast_wiring_for_eccentric() -> None:
    """AST-проверка: minifix включён в конструкторе, все 9 полей описаны, viewport сверлит чашку."""
    dlg_files = [
        _ROOT / "ui" / "fastener_constructor_dialog.py",
        _ROOT / "ui" / "fastener_constructor_table.py",
        _ROOT / "ui" / "fastener_preview3d.py",
    ]
    dlg_src = "\n".join(f.read_text(encoding="utf-8") for f in dlg_files)
    cls_names: set[str] = set()
    for df in dlg_files:
        tree = ast.parse(df.read_text(encoding="utf-8"), filename=str(df))
        cls_names.update(n.name for n in ast.walk(tree) if isinstance(n, ast.ClassDef))
    assert '"minifix"' in dlg_src
    assert '"minifix_scheme1.svg"' in dlg_src
    assert '"minifix_scheme2.svg"' in dlg_src
    assert "load_eccentric_rows" in dlg_src
    assert "save_eccentric_rows" in dlg_src
    assert "add_cylinder_y" in dlg_src

    # Проверка порядка заголовков таблицы эксцентрика (без поля "Цвет")
    assert '"Цвет"' not in dlg_src
    for expected in ('"D1"', '"H1"', '"D"', '"H"', '"D2"', '"H2"', '"X"', '"Y"', '"A"'):
        assert expected in dlg_src

    assert {"_SchemeWidget", "ConfirmatPreview3D", "FastenerConstructorDialog"} <= cls_names

    vp_files = [_ROOT / "ui" / "viewport.py"] + sorted((_ROOT / "ui" / "viewport_core").glob("*.py"))
    vp_src = "\n".join(f.read_text(encoding="utf-8") for f in vp_files)
    assert "make_joint_eccentric_cam_hole" in vp_src
    assert "build_fastener_preview_cylinders" in vp_src
    assert "_draw_fastener_preview_parts" in vp_src
    assert "drill_face_depth" in vp_src
    assert len(ECCENTRIC_FORMULA_FIELDS) == 9


def test_zero_disabled_holes_vb20_table_validation_and_drilling() -> None:
    """Ввод 0 отключает отверстие (VB20: D=0, H=0, X=9.5, D1=5, H1=13, D2=20, H2=13)."""
    from domain.joint import (
        JointRecord,
        apply_joints_in_blocks,
        find_joint,
        hole_joint_uid,
        make_joint_eccentric_cam_hole,
        make_joint_holes,
    )
    from domain.joint_schemes import FastenerRef, JointScheme, LengthCountRule
    from models.panel import Block, Panel

    vb20 = EccentricParams(
        name="Стяжка VB20, белая",
        d1=5.0,
        h1=13.0,
        d=8.0,
        h=34.0,
        d2=20.0,
        h2=13.0,
        x=9.5,
        y=8.0,
        a=0.0,
    )
    ok_d, err_d = apply_eccentric_cell_input(vb20, "d", "0")
    ok_h, err_h = apply_eccentric_cell_input(vb20, "h", "0")
    assert ok_d and not err_d and vb20.d == pytest.approx(0.0)
    assert ok_h and not err_h and vb20.h == pytest.approx(0.0)
    assert validate_eccentric_row(vb20, panel_thickness=16.0) == []

    # Если отключены вообще все отверстия — выдаётся предупреждение
    all_zero = EccentricParams(name="Пусто", d1=0.0, h1=0.0, d=0.0, h=0.0, d2=0.0, h2=0.0, x=0.0, y=8.0, a=0.0)
    assert any("отключены" in w for w in validate_eccentric_row(all_zero, panel_thickness=16.0))

    # Проверяем selected_fastener: diameter не падает в 0, но drill_edge_* = 0.0
    sel = vb20.to_selected_fastener_dict(panel_thickness=16.0)
    assert sel["diameter"] == pytest.approx(5.0)
    assert sel["drill_face_diameter"] == pytest.approx(5.0)
    assert sel["drill_face_depth"] == pytest.approx(13.0)
    assert sel["drill_edge_diameter"] == pytest.approx(0.0)
    assert sel["drill_edge_depth"] == pytest.approx(0.0)
    assert sel["cam_diameter"] == pytest.approx(20.0)
    assert sel["cam_depth"] == pytest.approx(13.0)
    assert sel["cam_offset_x"] == pytest.approx(9.5)

    # Сверление на стыке: в боковине только Ø5×13, в торце дна отверстия НЕТ, а чашка Ø20×13 ровно на X=9.5
    left = Panel("Бок Л", 0, 0, 0, 16, 720, 500, rebuild=False)
    bottom = Panel("Дно", 16, 0, 0, 568, 16, 500, rebuild=False)
    j = find_joint(left, bottom)
    assert j is not None
    pt = (16.0, 8.0, 250.0)

    ha, hb = make_joint_holes(
        j,
        pt,
        diameter=sel["diameter"],
        depth=sel["depth"],
        face_diameter=sel["drill_face_diameter"],
        face_depth=sel["drill_face_depth"],
        edge_diameter=sel["drill_edge_diameter"],
        edge_depth=sel["drill_edge_depth"],
    )
    assert ha is not None
    assert ha[3] == pytest.approx(2.5) and ha[4] == pytest.approx(13.0)
    assert hb is None

    cam_side, cam_hole = make_joint_eccentric_cam_hole(
        j,
        pt,
        cam_diameter=20.0,
        cam_depth=13.0,
        cam_offset_x=9.5,
    )
    assert cam_side == "b"
    assert cam_hole is not None
    # Важно: X=9.5 не должно сдвигаться внутрь до radius + 1.0 = 11.0!
    assert cam_hole[0] == pytest.approx(9.5)
    assert cam_hole[1] == pytest.approx(0.0)
    assert cam_hole[3] == pytest.approx(10.0)
    assert cam_hole[4] == pytest.approx(13.0)
    assert cam_hole[5] == "Y"

    # Проверка через схему стыка и apply_joints_in_blocks
    blk = Block("Корпус VB20")
    blk.add_panel(left)
    blk.add_panel(bottom)
    ref = FastenerRef(
        fastener_id="ctor_ecc_vb20",
        name="Стяжка VB20, белая",
        diameter=5.0,
        depth=13.0,
        drill_face_diameter=5.0,
        drill_face_depth=13.0,
        drill_edge_diameter=0.0,
        drill_edge_depth=0.0,
        cam_diameter=20.0,
        cam_depth=13.0,
        cam_offset_x=9.5,
    )
    scheme = JointScheme(
        id="sch_vb20_test",
        name="VB20 тест",
        main_fastener=ref,
        edge_offset_mm=50.0,
        length_rules=[LengthCountRule(max_length_mm=600.0, count=2)],
    )
    jr = JointRecord.from_scheme(scheme, left.uid, bottom.uid)
    blk.add_joint(jr, apply=False)
    apply_joints_in_blocks([blk])

    left_holes = [h for h in left.holes if hole_joint_uid(h) == jr.uid]
    bottom_holes = [h for h in bottom.holes if hole_joint_uid(h) == jr.uid]
    assert len(left_holes) == 2
    assert len(bottom_holes) == 2  # только 2 чашки Ø20×13, ни одного торцевого!
    assert all(
        h[0] == pytest.approx(9.5) and h[3] == pytest.approx(10.0) and h[4] == pytest.approx(13.0) and h[5] == "Y"
        for h in bottom_holes
    )


def test_vb20_cam_hole_does_not_trigger_near_edge_warning() -> None:
    """Штатная чашка VB20 (Ø20 на X=9.5, остаток −0.5 мм) не даёт ложный hole_near_edge.

    При этом ручное отверстие с теми же координатами и чашка VB20, придвинутая к
    продольному краю детали, по-прежнему выдают предупреждение.
    """
    from domain.issues import check_hole_edge_distance_in_blocks
    from domain.joint import JointRecord, apply_joints_in_blocks
    from domain.joint_schemes import FastenerRef, JointScheme, LengthCountRule
    from models.panel import Block, Panel

    # 1) VB20 через схему стыка — предупреждений нет
    left = Panel("Боковина", 0, 0, 0, 16, 720, 484, rebuild=False)
    shelf = Panel("Полка", 16, 300, 0, 384, 16, 468, rebuild=False)
    blk = Block("Секция VB20")
    blk.add_panel(left)
    blk.add_panel(shelf)

    ref = FastenerRef(
        fastener_id="ctor_ecc_vb20",
        name="Стяжка VB20",
        diameter=5.0,
        depth=13.0,
        drill_face_diameter=5.0,
        drill_face_depth=13.0,
        drill_edge_diameter=0.0,
        drill_edge_depth=0.0,
        cam_diameter=20.0,
        cam_depth=13.0,
        cam_offset_x=9.5,
    )
    scheme = JointScheme(
        id="sch_vb20_issues",
        name="VB20",
        main_fastener=ref,
        edge_offset_mm=50.0,
        length_rules=[LengthCountRule(max_length_mm=600.0, count=2)],
    )
    blk.add_joint(JointRecord.from_scheme(scheme, left.uid, shelf.uid), apply=False)
    apply_joints_in_blocks([blk])
    assert check_hole_edge_distance_in_blocks([blk]) == []

    # 2) Одиночная VB20 через прямые params — предупреждений нет
    vb20 = EccentricParams(
        name="Стяжка VB20", d1=5.0, h1=13.0, d=0.0, h=0.0, d2=20.0, h2=13.0, x=9.5, y=8.0, a=0.0
    )
    left2 = Panel("Боковина 2", 0, 0, 0, 16, 720, 484, rebuild=False)
    shelf2 = Panel("Полка 2", 16, 300, 0, 384, 16, 468, rebuild=False)
    blk2 = Block("Секция VB20 direct")
    blk2.add_panel(left2)
    blk2.add_panel(shelf2)
    sel = vb20.to_selected_fastener_dict(panel_thickness=16.0)
    sel["margin"] = 50.0
    sel["count"] = 2
    blk2.add_joint(JointRecord(left2.uid, shelf2.uid, fastener_id="ctor_ecc_vb20", params=sel), apply=False)
    apply_joints_in_blocks([blk2])
    assert check_hole_edge_distance_in_blocks([blk2]) == []

    # 3) Продольный край (edge_offset_mm=11 → стенка по Z всего 1 мм < 4 мм) по-прежнему ловится
    left3 = Panel("Боковина 3", 0, 0, 0, 16, 720, 484, rebuild=False)
    shelf3 = Panel("Полка 3", 16, 300, 0, 384, 16, 468, rebuild=False)
    blk3 = Block("Секция VB20 near Z")
    blk3.add_panel(left3)
    blk3.add_panel(shelf3)
    scheme_near = JointScheme(
        id="sch_vb20_near_z",
        name="VB20 near Z",
        main_fastener=ref,
        edge_offset_mm=11.0,
        length_rules=[LengthCountRule(max_length_mm=600.0, count=2)],
    )
    blk3.add_joint(JointRecord.from_scheme(scheme_near, left3.uid, shelf3.uid), apply=False)
    apply_joints_in_blocks([blk3])
    issues_near = check_hole_edge_distance_in_blocks([blk3])
    assert any(iss.code == "hole_near_edge" and iss.panel_uid == shelf3.uid for iss in issues_near)

    # 4) Ручное отверстие Ø20 на X=9.5 (без joint_uid) по-прежнему ловится
    manual_panel = Panel("Полка ручная", 0, 0, 0, 384, 16, 468, rebuild=False)
    manual_panel.holes.append((9.5, 0.0, 200.0, 10.0, 13.0, "Y"))
    blk_manual = Block("Ручная")
    blk_manual.add_panel(manual_panel)
    issues_manual = check_hole_edge_distance_in_blocks([blk_manual])
    assert any(iss.code == "hole_near_edge" for iss in issues_manual)


def test_build_fastener_preview_cylinders_confirmat_rastex_vb20() -> None:
    """Превью-геометрия строит реальные ступенчатые цилиндры крепежа (без фиктивных 2*depth)."""
    from domain.joint import build_fastener_preview_cylinders, find_joint
    from models.panel import Panel

    left = Panel("Бок Л", 0, 0, 0, 16, 720, 500, rebuild=False)
    bottom = Panel("Дно", 16, 0, 0, 568, 16, 500, rebuild=False)
    j = find_joint(left, bottom)
    assert j is not None
    pt = (16.0, 8.0, 250.0)

    # 1) Конфирмат Ø8 в пласть (t=16) + Ø5×38 в торец
    conf_cyls = build_fastener_preview_cylinders(
        j,
        pt,
        diameter=8.0,
        depth=38.0,
        face_diameter=8.0,
        edge_diameter=5.0,
        edge_depth=38.0,
    )
    assert len(conf_cyls) == 2
    by_part = {c["part"]: c for c in conf_cyls}
    assert set(by_part.keys()) == {"face", "edge"}
    assert by_part["face"]["radius"] == pytest.approx(4.0)
    assert by_part["face"]["length"] == pytest.approx(16.0)
    assert by_part["edge"]["radius"] == pytest.approx(2.5)
    assert by_part["edge"]["length"] == pytest.approx(38.0)

    # 2) Стяжка Rastex: шпилька Ø5×13 + шток Ø8×34 + перпендикулярная чашка Ø15×13 на X=34
    rastex_cyls = build_fastener_preview_cylinders(
        j,
        pt,
        diameter=5.0,
        depth=34.0,
        face_diameter=5.0,
        face_depth=13.0,
        edge_diameter=8.0,
        edge_depth=34.0,
        cam_diameter=15.0,
        cam_depth=13.0,
        cam_offset_x=34.0,
    )
    assert len(rastex_cyls) == 3
    r_by_part = {c["part"]: c for c in rastex_cyls}
    assert set(r_by_part.keys()) == {"face", "edge", "cam"}
    assert r_by_part["face"]["radius"] == pytest.approx(2.5)
    assert r_by_part["face"]["length"] == pytest.approx(13.0)
    assert r_by_part["edge"]["radius"] == pytest.approx(4.0)
    assert r_by_part["edge"]["length"] == pytest.approx(34.0)
    assert r_by_part["cam"]["radius"] == pytest.approx(7.5)
    assert r_by_part["cam"]["length"] == pytest.approx(13.0)
    assert r_by_part["cam"]["axis"] == "Y"
    assert float(r_by_part["cam"]["start"][0]) == pytest.approx(16.0 + 34.0)

    # 3) VB20 (D=0, H=0): только шпилька Ø5×13 и чашка Ø20×13 на X=9.5, БЕЗ торцевого штока
    vb20_cyls = build_fastener_preview_cylinders(
        j,
        pt,
        diameter=5.0,
        depth=13.0,
        face_diameter=5.0,
        face_depth=13.0,
        edge_diameter=0.0,
        edge_depth=0.0,
        cam_diameter=20.0,
        cam_depth=13.0,
        cam_offset_x=9.5,
    )
    assert len(vb20_cyls) == 2
    v_by_part = {c["part"]: c for c in vb20_cyls}
    assert set(v_by_part.keys()) == {"face", "cam"}
    assert "edge" not in v_by_part
    assert float(v_by_part["cam"]["start"][0]) == pytest.approx(16.0 + 9.5)


def test_eccentric_issues_ignore_intentional_orthogonal_pair_but_catch_real_collisions() -> None:
    """Штатная пара шток+чашка одной стяжки не даёт ложного предупреждения, а реальные пересечения ловятся."""
    from domain.issues import check_holes_intersection_in_blocks
    from domain.joint import JointRecord, apply_joints_in_blocks, tag_joint_hole
    from domain.joint_schemes import FastenerRef, JointScheme, LengthCountRule
    from models.panel import Block, Panel

    # 1) 4-крепежная схема Rastex (как в реальной полке/дне): 0 ложных предупреждений
    left = Panel("Бок Л", 0, 0, 0, 16, 720, 560, rebuild=False)
    bottom = Panel("Дно вкладное 568x560x16", 16, 0, 0, 568, 16, 560, rebuild=False)
    blk = Block("Корпус")
    blk.add_panel(left)
    blk.add_panel(bottom)

    ecc_ref = FastenerRef(
        fastener_id="ctor_ecc_1",
        name="Стяжка Rastex (Twister)",
        diameter=5.0,
        depth=34.0,
        drill_face_diameter=5.0,
        drill_face_depth=13.0,
        drill_edge_diameter=8.0,
        drill_edge_depth=34.0,
        cam_diameter=15.0,
        cam_depth=13.0,
        cam_offset_x=34.0,
    )
    scheme = JointScheme(
        id="sch_rastex_4",
        name="Rastex 4 шт",
        main_fastener=ecc_ref,
        edge_offset_mm=50.0,
        length_rules=[LengthCountRule(max_length_mm=600.0, count=4)],
    )
    jr = JointRecord.from_scheme(scheme, left.uid, bottom.uid)
    blk.add_joint(jr, apply=False)
    apply_joints_in_blocks([blk])

    assert len(bottom.holes) == 8  # 4 штока + 4 чашки
    issues = [iss for iss in check_holes_intersection_in_blocks([blk]) if iss.code == "holes_intersect"]
    assert issues == []

    # 2) Одиночный крепёж (single) также даёт 0 ложных предупреждений
    p_single = Panel("Полка", 0, 0, 0, 500, 16, 400, rebuild=False)
    p_single.holes = [
        tag_joint_hole((0.0, 8.0, 100.0, 4.0, 34.0, "X"), "j_single_1"),
        tag_joint_hole((34.0, 0.0, 100.0, 7.5, 13.0, "Y"), "j_single_1"),
    ]
    blk_s = Block("Одиночный")
    blk_s.add_panel(p_single)
    assert check_holes_intersection_in_blocks([blk_s]) == []

    # 3) Параллельные пересекающиеся отверстия того же стыка (два штока рядом) -> ДОЛЖНО быть предупреждение!
    p_par = Panel("Параллель", 0, 0, 0, 500, 16, 400, rebuild=False)
    p_par.holes = [
        tag_joint_hole((0.0, 8.0, 100.0, 4.0, 34.0, "X"), "j_par"),
        tag_joint_hole((0.0, 8.0, 103.0, 4.0, 34.0, "X"), "j_par"),
    ]
    blk_par = Block("Параллель")
    blk_par.add_panel(p_par)
    assert len(check_holes_intersection_in_blocks([blk_par])) == 1

    # 4) Смещённый по продольной оси шкант/шток того же стыка, задевающий чашку (z=100 vs z=108) -> ПРЕДУПРЕЖДЕНИЕ!
    p_off = Panel("Смещённый шкант", 0, 0, 0, 500, 16, 400, rebuild=False)
    p_off.holes = [
        tag_joint_hole((34.0, 0.0, 100.0, 7.5, 13.0, "Y"), "j_off"),
        tag_joint_hole((0.0, 8.0, 108.0, 4.0, 38.0, "X"), "j_off"),
    ]
    blk_off = Block("Смещённый")
    blk_off.add_panel(p_off)
    assert len(check_holes_intersection_in_blocks([blk_off])) == 1

    # 5) Ручное отверстие или отверстие другого стыка, попавшее в чашку -> ПРЕДУПРЕЖДЕНИЕ!
    p_other = Panel("Другой стык", 0, 0, 0, 500, 16, 400, rebuild=False)
    p_other.holes = [
        tag_joint_hole((34.0, 0.0, 100.0, 7.5, 13.0, "Y"), "j_one"),
        tag_joint_hole((0.0, 8.0, 100.0, 4.0, 38.0, "X"), "j_two"),
    ]
    blk_other = Block("Другой")
    blk_other.add_panel(p_other)
    assert len(check_holes_intersection_in_blocks([blk_other])) == 1

    p_manual = Panel("Ручное", 0, 0, 0, 500, 16, 400, rebuild=False)
    p_manual.holes = [
        tag_joint_hole((34.0, 0.0, 100.0, 7.5, 13.0, "Y"), "j_one"),
        (0.0, 8.0, 100.0, 4.0, 38.0, "X"),
    ]
    blk_manual = Block("Ручное")
    blk_manual.add_panel(p_manual)
    assert len(check_holes_intersection_in_blocks([blk_manual])) == 1



@pytest.mark.gui
def test_fastener_constructor_dialog_minifix_tab_gui(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """GUI-проверка переключения на «Эксцентриковая стяжка», таблицы, формул и 3D-превью."""
    pytest.importorskip("PyQt6")
    from PyQt6.QtWidgets import QApplication

    import domain.fastener_constructor as fc
    import domain.fastener_corner_bracket as fcb
    import domain.fastener_double_minifix as fdm
    import domain.fastener_shelf_pin as fsp
    from ui.fastener_constructor_dialog import FastenerConstructorDialog
    from ui.theme import DARK, LIGHT, apply_theme

    monkeypatch.setattr(fc, "_storage_file", lambda custom_path=None: tmp_path / "conf.json")
    monkeypatch.setattr(fc, "_eccentric_storage_file", lambda custom_path=None: tmp_path / "ecc.json")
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
    apply_theme(app, LIGHT)

    dlg = FastenerConstructorDialog(panel_thickness=16.0)
    assert dlg._type_buttons["minifix"].isEnabled() is True

    # Переключаемся на Эксцентриковую стяжку
    dlg._select_type("minifix")
    assert dlg._current_type == "minifix"
    assert dlg.table.columnCount() == 11
    headers = [dlg.table.horizontalHeaderItem(c).text() for c in range(dlg.table.columnCount())]
    assert headers == ["№", "Наименование", "D1", "H1", "D", "H", "D2", "H2", "X", "Y", "A"]
    assert dlg.table.rowCount() == 2
    assert dlg.table.item(0, 1).text() == "Стяжка Rastex (Twister)"
    assert dlg.table.item(1, 1).text() == "Стяжка Rastex (Rapid S)"

    # Проверка формулы через строку fx (колонка Y = 9)
    dlg.table.setCurrentCell(0, 9)
    dlg.formula_edit.setText("=t / 2")
    dlg._apply_formula_bar()
    assert dlg._eccentric_rows[0].formula_for("y") == "t / 2"
    assert dlg.table.item(0, 9).text() == "8"
    assert dlg.btn_save.isEnabled() is True

    # Смена толщины плиты пересчитывает формулу
    dlg.thickness_spin.setValue(20.0)
    assert dlg._eccentric_rows[0].y == pytest.approx(10.0)
    assert dlg.table.item(0, 9).text() == "10"

    # Проверка selected_fastener и сохранения
    chosen = dlg.selected_fastener()
    assert chosen is not None
    assert chosen["type"] == "minifix"
    assert chosen["cam_diameter"] == pytest.approx(15.0)
    assert chosen["drill_face_depth"] == pytest.approx(13.0)

    dlg._save_rows()
    assert dlg.btn_save.isEnabled() is False

    # Проверка переключения темы на DARK без ошибок
    apply_theme(app, DARK)
    dlg.refresh_theme()
    dlg.preview.repaint()
    dlg.scheme.repaint()

    # Переключение обратно на Конфирмат возвращает 6 колонок
    dlg._select_type("confirmat")
    assert dlg.table.columnCount() == 6
    dlg.close()
