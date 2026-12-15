"""Тесты параметрического уголка (Вариант 1) в Конструкторе фурнитуры, схемах стыков и 3D-присадке."""

from __future__ import annotations

import ast
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from domain.fastener_constructor import (
    CORNER_BRACKET_FORMULA_FIELDS,
    CornerBracketParams,
    apply_corner_bracket_cell_input,
    compute_rows_dirty_state,
    corner_bracket_row_offsets,
    default_corner_bracket_rows,
    list_constructor_fasteners,
    load_corner_bracket_rows,
    recalculate_corner_bracket_row,
    reset_corner_bracket_rows,
    save_corner_bracket_rows,
    validate_corner_bracket_row,
)
from domain.joint import (
    JointRecord,
    apply_joints_in_blocks,
    build_corner_bracket_preview_cylinders,
    build_fastener_preview_cylinders,
    build_scheme_joint_commit,
    corner_bracket_is_asymmetric,
    find_joint,
    find_joint_placement_for_hole,
    hole_joint_uid,
    is_corner_bracket_joint_record,
    make_corner_bracket_holes,
    next_corner_bracket_orientation,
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


def test_corner_bracket_defaults_and_row_offsets() -> None:
    """Встроенные пресеты уголка (1+1, 2+2, 2×2+2×2) и расчёт шага отверстий в ряду."""
    rows = default_corner_bracket_rows()
    assert len(rows) == 3

    simple, euro, reinf = rows
    assert (simple.d1, simple.h1, simple.x1, simple.a1, simple.n1, simple.b1) == (3.0, 1.0, 11.0, 0.0, 1, 0.0)
    assert (simple.d2, simple.h2, simple.x2, simple.a2, simple.n2, simple.b2) == (3.0, 1.0, 11.0, 0.0, 1, 0.0)

    assert (euro.d1, euro.h1, euro.x1, euro.a1, euro.n1, euro.b1) == (5.0, 12.0, 12.0, 32.0, 2, 0.0)
    assert (euro.d2, euro.h2, euro.x2, euro.a2, euro.n2, euro.b2) == (5.0, 12.0, 12.0, 32.0, 2, 0.0)

    assert (reinf.d1, reinf.h1, reinf.x1, reinf.a1, reinf.n1, reinf.b1) == (4.0, 10.0, 14.0, 20.0, 2, 30.0)
    assert (reinf.d2, reinf.h2, reinf.x2, reinf.a2, reinf.n2, reinf.b2) == (4.0, 10.0, 14.0, 20.0, 2, 30.0)

    # Расчёт координат вдоль линии стыка
    assert corner_bracket_row_offsets(0, 32.0) == []
    assert corner_bracket_row_offsets(1, 32.0) == [0.0]
    assert corner_bracket_row_offsets(2, 32.0) == [-16.0, 16.0]
    assert corner_bracket_row_offsets(3, 16.0) == [-16.0, 0.0, 16.0]

    sel = reinf.to_selected_fastener_dict(panel_thickness=16.0)
    assert sel["type"] == "corner_bracket"
    assert sel["fastener_type"] == "corner_bracket"
    assert sel["diameter"] == pytest.approx(4.0)
    assert sel["depth"] == pytest.approx(10.0)
    assert sel["drill_through"] is False
    cb = sel["corner_bracket_params"]
    assert cb["n1"] == 2 and cb["b1"] == pytest.approx(30.0)
    assert cb["n2"] == 2 and cb["b2"] == pytest.approx(30.0)


def test_corner_bracket_formulas_cycle_and_rollback() -> None:
    """Формулы между крыльями (=D1, =X1+16, =t-4), целочисленность N1/N2 и откат циклов."""
    row = CornerBracketParams()

    # Связываем крыло 2 с крылом 1 формулами
    ok, err = apply_corner_bracket_cell_input(row, "d2", "=D1", panel_thickness=16.0)
    assert ok and err == ""
    assert row.d2 == pytest.approx(3.0)

    ok, err = apply_corner_bracket_cell_input(row, "h1", "=t - 4", panel_thickness=16.0)
    assert ok and err == ""
    assert row.h1 == pytest.approx(12.0)

    ok, err = apply_corner_bracket_cell_input(row, "b1", "=X1 + 16", panel_thickness=16.0)
    assert ok and err == ""
    assert row.b1 == pytest.approx(27.0)

    # Изменение D1 и толщины t автоматически пересчитывает зависимые поля
    ok, err = apply_corner_bracket_cell_input(row, "d1", "5", panel_thickness=16.0)
    assert ok and err == ""
    assert row.d2 == pytest.approx(5.0)

    errs = recalculate_corner_bracket_row(row, panel_thickness=22.0)
    assert errs == {}
    assert row.h1 == pytest.approx(18.0)

    # Попытка создать цикл D1 = D2 + 1 откатывается
    ok, err = apply_corner_bracket_cell_input(row, "d1", "=D2 + 1", panel_thickness=22.0)
    assert not ok
    assert "цикл" in err.lower()
    assert row.d1 == pytest.approx(5.0)
    assert row.d2 == pytest.approx(5.0)

    # Количество отверстий N1 округляется до целого и ограничивается диапазоном [0..10]
    ok, err = apply_corner_bracket_cell_input(row, "n1", "3", panel_thickness=16.0)
    assert ok and err == ""
    assert row.n1 == 3

    ok, err = apply_corner_bracket_cell_input(row, "n1", "+= 1", panel_thickness=16.0)
    assert ok and err == ""
    assert row.n1 == 4

    ok, err = apply_corner_bracket_cell_input(row, "n1", "15", panel_thickness=16.0)
    assert not ok
    assert row.n1 == 4

    # 0 отключает крыло или 2-й ряд
    ok, err = apply_corner_bracket_cell_input(row, "b1", "0", panel_thickness=16.0)
    assert ok and err == ""
    assert row.b1 == pytest.approx(0.0)


def test_corner_bracket_validation_and_dirty_state() -> None:
    """Инженерные предупреждения и расчёт dirty-состояния для CornerBracketParams."""
    saved = default_corner_bracket_rows()
    edited = [r.clone() for r in saved]

    for r in saved:
        assert validate_corner_bracket_row(r, panel_thickness=16.0) == []

    dirty, idx = compute_rows_dirty_state(edited, saved, panel_thickness=16.0)
    assert not dirty and idx == set()

    # Формула H1 = t - 4 на обеих копиях не даёт ложного dirty при смене толщины
    for r in (saved[1], edited[1]):
        apply_corner_bracket_cell_input(r, "h1", "=t - 4", panel_thickness=16.0)
    recalculate_corner_bracket_row(edited[1], panel_thickness=22.0)
    dirty_t, idx_t = compute_rows_dirty_state(edited, saved, panel_thickness=22.0)
    assert not dirty_t and idx_t == set()

    # Предупреждения
    all_off = CornerBracketParams(d1=0.0, h1=0.0, n1=0, d2=0.0, h2=0.0, n2=0)
    assert any("отключены" in w.lower() for w in validate_corner_bracket_row(all_off, panel_thickness=16.0))

    bad_pitch = CornerBracketParams(d1=5.0, h1=10.0, x1=12.0, a1=0.0, n1=2, b1=0.0, d2=0.0, h2=0.0, n2=0)
    assert any("шаг a1" in w.lower() for w in validate_corner_bracket_row(bad_pitch, panel_thickness=16.0))

    overlap_rows = CornerBracketParams(d1=5.0, h1=10.0, x1=14.0, a1=0.0, n1=1, b1=16.0, d2=0.0, h2=0.0, n2=0)
    assert any("перекрываются" in w.lower() for w in validate_corner_bracket_row(overlap_rows, panel_thickness=16.0))

    through = CornerBracketParams(d1=5.0, h1=16.0, x1=12.0, a1=0.0, n1=1, b1=0.0, d2=0.0, h2=0.0, n2=0)
    assert any("сквозной" in w.lower() for w in validate_corner_bracket_row(through, panel_thickness=16.0))

    edited[0].x2 = 15.0
    dirty, idx = compute_rows_dirty_state(edited, saved, panel_thickness=16.0)
    assert dirty and idx == {0}


def test_corner_bracket_persistence_roundtrip_and_reset(tmp_path: Path) -> None:
    """Сохранение, загрузка и сброс таблицы уголков сохраняют все 12 полей и формулы."""
    path = tmp_path / "corner_bracket_rows.json"
    rows = default_corner_bracket_rows()
    apply_corner_bracket_cell_input(rows[1], "d2", "=D1", panel_thickness=16.0)
    rows.append(
        CornerBracketParams(
            name="Уголок асимметричный 3+1",
            d1=5.0, h1=12.0, x1=12.0, a1=16.0, n1=3, b1=0.0,
            d2=3.0, h2=1.0, x2=10.0, a2=0.0, n2=1, b2=0.0,
        )
    )

    save_corner_bracket_rows(rows, selected_index=3, custom_path=path)
    assert path.is_file()

    loaded, sel = load_corner_bracket_rows(custom_path=path)
    assert sel == 3
    assert len(loaded) == 4
    assert loaded[1].formula_for("d2") == "D1"
    assert loaded[3].name == "Уголок асимметричный 3+1"
    assert loaded[3].n1 == 3 and loaded[3].a1 == pytest.approx(16.0)
    assert loaded[3].n2 == 1 and loaded[3].d2 == pytest.approx(3.0)

    reset_corner_bracket_rows(custom_path=path)
    assert not path.is_file()
    loaded2, sel2 = load_corner_bracket_rows(custom_path=path)
    assert sel2 == 0
    assert len(loaded2) == 3


def test_list_constructor_fasteners_includes_corner_bracket_and_keeps_compat() -> None:
    """list_constructor_fasteners возвращает уголки и не ломает обратную совместимость."""
    all_items = list_constructor_fasteners(
        corner_bracket_rows=default_corner_bracket_rows(),
        panel_thickness=16.0,
    )
    cb_items = [it for it in all_items if it.get("fastener_type") == "corner_bracket"]
    assert len(cb_items) == 3
    assert cb_items[0]["fastener_id"] == "ctor_corner_bracket_1"
    assert cb_items[0]["type_label"] == "Уголок"
    assert cb_items[2]["fastener_id"] == "ctor_corner_bracket_3"
    assert cb_items[2]["corner_bracket_params"]["b1"] == pytest.approx(30.0)

    only_conf = list_constructor_fasteners(confirmat_rows=[], panel_thickness=16.0)
    assert only_conf
    assert all(it.get("type_label") == "Конфирмат" for it in only_conf)


def test_corner_bracket_3d_drilling_symmetric_reinforced_asymmetric_and_flip() -> None:
    """3D-присадка уголка: 1+1, 2×2 усиленный, 3 в ряду, swap_wings и переключение стороны R."""
    side = Panel("Боковина Л", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0)
    shelf = Panel("Полка", 16.0, 300.0, 0.0, 568.0, 16.0, 500.0)
    bottom = Panel("Дно", 16.0, 0.0, 0.0, 568.0, 16.0, 500.0)

    # 1) Полка в середине (y=300..316): по умолчанию уголок ставится ПОД полкой (side=-1)
    j_shelf = find_joint(side, shelf)
    assert j_shelf is not None
    pt_s = j_shelf.origin + 0.5 * (j_shelf.t_min + j_shelf.t_max) * j_shelf.slide_dir + 0.5 * (j_shelf.s_min + j_shelf.s_max) * j_shelf.slide_dir2
    simple = default_corner_bracket_rows()[0].corner_bracket_params_dict()
    ha, hb = make_corner_bracket_holes(j_shelf, pt_s, simple)
    assert len(ha) == 1 and len(hb) == 1
    # В боковине: y = 300 - 11 = 289, z = 250, ось X, Ø3 (r=1.5), H=1
    assert ha[0][1] == pytest.approx(289.0)
    assert ha[0][2] == pytest.approx(250.0)
    assert ha[0][3] == pytest.approx(1.5)
    assert ha[0][4] == pytest.approx(1.0)
    assert ha[0][5] == "X"
    # В полке: локальный lx = 11 мм от левого торца, глубина 1 мм снизу (ly = 0.0 -> 1.0), ось Y
    assert hb[0][0] == pytest.approx(11.0)
    assert hb[0][1] == pytest.approx(0.0)
    assert hb[0][2] == pytest.approx(250.0)
    assert hb[0][5] == "Y"

    # 2) Дно (y=0..16): под дном места нет -> автовыбор НАД дном (side=+1)
    j_bot = find_joint(side, bottom)
    assert j_bot is not None
    pt_b = j_bot.origin + 0.5 * (j_bot.t_min + j_bot.t_max) * j_bot.slide_dir + 0.5 * (j_bot.s_min + j_bot.s_max) * j_bot.slide_dir2
    ha_b, hb_b = make_corner_bracket_holes(j_bot, pt_b, simple)
    assert len(ha_b) == 1 and len(hb_b) == 1
    # Над дном: y = 16 + 11 = 27
    assert ha_b[0][1] == pytest.approx(27.0)
    # В дне: сверху (ly = 16 - 1 = 15.0 -> 16.0)
    assert hb_b[0][1] == pytest.approx(15.0)

    # 3) Усиленный 2×2 + 2×2 (4 отверстия в боковине + 4 отверстия в полке)
    reinf = default_corner_bracket_rows()[2].corner_bracket_params_dict()
    ha_r, hb_r = make_corner_bracket_holes(j_shelf, pt_s, reinf)
    assert len(ha_r) == 4 and len(hb_r) == 4
    ys_side = sorted({round(h[1], 3) for h in ha_r})
    zs_side = sorted({round(h[2], 3) for h in ha_r})
    assert ys_side == [270.0, 286.0]  # 300 - 30 и 300 - 14
    assert zs_side == [240.0, 260.0]  # 250 ± 20/2
    xs_shelf = sorted({round(h[0], 3) for h in hb_r})
    assert xs_shelf == [14.0, 30.0]

    # 4) Асимметричный уголок (К1: 3×Ø5 в ряд, К2: 1×Ø3) + swap_wings=True меняет крылья местами!
    asym = CornerBracketParams(
        name="Асимметричный",
        d1=5.0, h1=12.0, x1=12.0, a1=16.0, n1=3, b1=0.0,
        d2=3.0, h2=1.0, x2=10.0, a2=0.0, n2=1, b2=0.0,
    ).corner_bracket_params_dict()
    assert corner_bracket_is_asymmetric(asym) is True
    assert corner_bracket_is_asymmetric(simple) is False

    ha_a1, hb_a1 = make_corner_bracket_holes(j_shelf, pt_s, asym, swap_wings=False)
    assert len(ha_a1) == 3 and len(hb_a1) == 1
    assert sorted(round(h[2], 2) for h in ha_a1) == [234.0, 250.0, 266.0]

    ha_a2, hb_a2 = make_corner_bracket_holes(j_shelf, pt_s, asym, swap_wings=True)
    assert len(ha_a2) == 1 and len(hb_a2) == 3
    assert ha_a2[0][3] == pytest.approx(1.5)  # теперь Ø3 в боковине
    assert all(h[3] == pytest.approx(2.5) for h in hb_a2)  # Ø5 в полке

    # 5) Цикл клавиши R: 2 состояния для симметричного и 4 состояния для асимметричного
    s1 = next_corner_bracket_orientation(-1, False, simple)
    assert s1 == (1, False)
    s2 = next_corner_bracket_orientation(*s1, simple)
    assert s2 == (-1, False)

    a_states = [(-1, False)]
    for _ in range(4):
        a_states.append(next_corner_bracket_orientation(*a_states[-1], asym))
    assert a_states == [(-1, False), (-1, True), (1, False), (1, True), (-1, False)]

    # 6) Отключённое крыло 2 (N2=0) сверлит только крыло 1
    one_wing = CornerBracketParams(
        d1=5.0, h1=10.0, x1=12.0, a1=0.0, n1=1, b1=0.0,
        d2=0.0, h2=0.0, x2=0.0, a2=0.0, n2=0, b2=0.0,
    ).corner_bracket_params_dict()
    ha_1w, hb_1w = make_corner_bracket_holes(j_shelf, pt_s, one_wing)
    assert len(ha_1w) == 1 and len(hb_1w) == 0


def test_corner_bracket_preview_cylinders_and_joint_scheme_workflow() -> None:
    """3D-превью цилиндров, схема стыка, JointRecord, apply_joints_in_blocks и поиск кликом."""
    side = Panel("Боковина Л", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0)
    shelf = Panel("Полка", 16.0, 300.0, 0.0, 568.0, 16.0, 500.0)
    blk = Block("Корпус")
    blk.add_panel(side)
    blk.add_panel(shelf)

    j = find_joint(side, shelf)
    assert j is not None
    pt = j.origin + 0.5 * (j.t_min + j.t_max) * j.slide_dir + 0.5 * (j.s_min + j.s_max) * j.slide_dir2

    euro_row = default_corner_bracket_rows()[1]
    euro_dict = euro_row.corner_bracket_params_dict()
    cyls = build_corner_bracket_preview_cylinders(j, pt, euro_dict)
    assert len(cyls) == 4  # 2 на крыле 1 + 2 на крыле 2
    assert sum(1 for c in cyls if c["part"] == "bracket_wing1") == 2
    assert sum(1 for c in cyls if c["part"] == "bracket_wing2") == 2

    via_generic = build_fastener_preview_cylinders(
        j, pt, diameter=5.0, depth=12.0, corner_bracket_params=euro_dict
    )
    assert len(via_generic) == 4

    # Схема стыка с уголком (2 уголка по длине 500 мм -> 2×(2+2) = 4 отв. в боковине + 4 в полке)
    fasteners = list_constructor_fasteners(corner_bracket_rows=default_corner_bracket_rows())
    ref = FastenerRef(fastener_id="ctor_corner_bracket_2", name=euro_row.name)
    resolved = resolve_scheme_fastener_ref(ref, constructor_fasteners=fasteners)
    assert resolved.is_corner_bracket is True
    assert resolved.corner_bracket_params is not None
    assert resolved.corner_bracket_params["a1"] == pytest.approx(32.0)

    scheme = JointScheme(
        id="sch_cb_test",
        name="Уголок под евровинт",
        main_fastener=resolved,
        edge_offset_mm=60.0,
        length_rules=[LengthCountRule(max_length_mm=800.0, count=2)],
    )
    placements = evaluate_scheme_fasteners(j, scheme)
    assert len(placements) == 2
    assert all(pl.corner_bracket_params is not None for pl in placements)

    rec, _pls, holes_a, holes_b, issues = build_scheme_joint_commit(
        j, scheme, bracket_side=1, swap_wings=False
    )
    assert is_corner_bracket_joint_record(rec) is True
    assert _fastener_display_name(rec) == "Уголок"
    assert len(holes_a) == 4 and len(holes_b) == 4
    assert issues == []
    assert rec.to_dict()["params"]["bracket_side"] == 1

    # Круговая сериализация JointRecord и применение через apply_joints_in_blocks
    rec_rt = JointRecord.from_dict(rec.to_dict())
    assert is_corner_bracket_joint_record(rec_rt) is True
    blk.add_joint(rec_rt, apply=False)
    apply_joints_in_blocks([blk])

    side_holes = [h for h in side.holes if hole_joint_uid(h) == rec_rt.uid]
    shelf_holes = [h for h in shelf.holes if hole_joint_uid(h) == rec_rt.uid]
    assert len(side_holes) == 4 and len(shelf_holes) == 4
    # bracket_side=+1 -> над полкой (y = 316 + 12 = 328)
    assert all(h[1] == pytest.approx(328.0) for h in side_holes)

    # Клик по смещённому на ±A/2 (±16 мм) отверстию находит нужный узел раскладки
    found = find_joint_placement_for_hole(j, rec_rt, side, side_holes[0])
    assert found is not None
    assert found["corner_bracket_params"] is not None


def test_corner_bracket_svg_schematics_and_ui_wiring_ast() -> None:
    """Обе SVG-схемы уголка валидны, в CAD-палитре NestCraft, а UI-файлы корректно подключены."""
    s1 = _ROOT / "ui" / "icons" / "fasteners" / "corner_bracket_scheme1.svg"
    s2 = _ROOT / "ui" / "icons" / "fasteners" / "corner_bracket_scheme2.svg"
    for svg_path in (s1, s2):
        assert svg_path.is_file()
        raw = svg_path.read_text(encoding="utf-8")
        root = ET.fromstring(raw)
        assert root.tag.endswith("svg")
        for color in ("#1E293B", "#0F141C", "#E2F1FF", "#F43F5E", "#38BDF8", "#FBBF24"):
            assert color in raw

    raw1 = s1.read_text(encoding="utf-8")
    for lbl in ("D1", "H1", "X1", "B1", "D2", "H2", "X2", "B2"):
        assert lbl in raw1

    raw2 = s2.read_text(encoding="utf-8")
    for lbl in ("A1 / A2", "N1 / N2", "D1 / D2"):
        assert lbl in raw2

    ui_files = [
        _ROOT / "ui" / "fastener_constructor_dialog.py",
        _ROOT / "ui" / "fastener_constructor_table.py",
        _ROOT / "ui" / "fastener_preview3d.py",
        _ROOT / "ui" / "joint_schemes_pickers.py",
    ]
    ui_src = "\n".join(f.read_text(encoding="utf-8") for f in ui_files)
    for uf in ui_files:
        assert ast.parse(uf.read_text(encoding="utf-8"), filename=str(uf)) is not None
    assert "corner_bracket_scheme1.svg" in ui_src
    assert "corner_bracket_scheme2.svg" in ui_src
    assert "CornerBracketParams" in ui_src
    assert "load_corner_bracket_rows" in ui_src
    assert "save_corner_bracket_rows" in ui_src
    assert "validate_corner_bracket_row" in ui_src

    vp_files = [_ROOT / "ui" / "viewport.py"] + sorted((_ROOT / "ui" / "viewport_core").glob("*.py"))
    vp_src = "\n".join(f.read_text(encoding="utf-8") for f in vp_files)
    for vf in vp_files:
        assert ast.parse(vf.read_text(encoding="utf-8"), filename=str(vf)) is not None
    assert "_flip_corner_bracket_orientation" in vp_src
    assert "bracket_wing1" in vp_src
    assert "bracket_wing2" in vp_src

    assert set(CORNER_BRACKET_FORMULA_FIELDS) == {
        "d1", "h1", "x1", "a1", "n1", "b1",
        "d2", "h2", "x2", "a2", "n2", "b2",
    }


@pytest.mark.gui
def test_fastener_constructor_dialog_corner_bracket_tab_gui(monkeypatch, tmp_path: Path) -> None:
    """GUI-тест вкладки «Уголок» в FastenerConstructorDialog (14 колонок, 3 пресета, формулы, темы)."""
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
        assert dlg._type_buttons["corner_bracket"].isEnabled()
        dlg._select_type("corner_bracket")

        headers = [dlg.table.horizontalHeaderItem(c).text() for c in range(dlg.table.columnCount())]
        assert headers == [
            "№", "Наименование",
            "D1", "H1", "X1", "A1", "N1", "B1",
            "D2", "H2", "X2", "A2", "N2", "B2",
        ]
        assert dlg.table.rowCount() == 3

        # Формула =D1 на D2 (колонка 8) в строке 1
        dlg.table.setCurrentCell(1, 8)
        dlg.formula_edit.setText("=D1")
        dlg._apply_formula_bar()
        assert dlg._corner_bracket_rows[1].d2 == pytest.approx(5.0)
        assert dlg._corner_bracket_rows[1].formula_for("d2") == "D1"

        sel = dlg.selected_fastener()
        assert sel is not None
        assert sel["type"] == "corner_bracket"
        assert sel["corner_bracket_params"]["n1"] == 2

        dlg._save_rows()
        assert (tmp_path / "corner_bracket.json").is_file()

        apply_theme(app, DARK)
        dlg.refresh_theme()
        dlg.preview.repaint()
        dlg.scheme.repaint()
        apply_theme(app, LIGHT)
        dlg.refresh_theme()
    finally:
        dlg.close()
