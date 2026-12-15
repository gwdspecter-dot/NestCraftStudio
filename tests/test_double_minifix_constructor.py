"""Тесты двухсторонней стяжки (double_minifix) в Конструкторе, схемах, 3D-присадке и Undo/буфере."""

from __future__ import annotations

import ast
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from app.clipboard import capture_selection, materialize, set_anchor
from app.undo_joint_cmds import PlaceJointFastenerCommand
from domain.fastener_constructor import (
    DOUBLE_MINIFIX_FORMULA_FIELDS,
    DoubleMinifixParams,
    apply_double_minifix_cell_input,
    compute_rows_dirty_state,
    default_double_minifix_rows,
    list_constructor_fasteners,
    load_double_minifix_rows,
    recalculate_double_minifix_row,
    reset_double_minifix_rows,
    save_double_minifix_rows,
    validate_double_minifix_row,
)
from domain.joint import (
    JointRecord,
    apply_joints_in_blocks,
    build_double_minifix_preview_cylinders,
    build_fastener_preview_cylinders,
    build_scheme_joint_commit,
    find_double_minifix_joint,
    find_joint_for_record,
    find_joint_placement_for_hole,
    hole_joint_uid,
    is_double_minifix_joint_record,
    make_double_minifix_holes,
    resolve_double_minifix_dimensions,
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


def _make_butt_panels() -> tuple[Panel, Panel]:
    """Две горизонтальные полки, стыкующиеся торцами по X=400 (толщина Y=16)."""
    left = Panel("Полка Л", 0.0, 300.0, 0.0, 400.0, 16.0, 400.0)
    right = Panel("Полка П", 400.0, 300.0, 0.0, 400.0, 16.0, 400.0)
    return left, right


def _make_partition_panels() -> tuple[Panel, Panel, Panel]:
    """Левая полка + вертикальная перегородка (t=16 по X=400..416) + правая полка."""
    shelf_l = Panel("Полка Л", 0.0, 300.0, 0.0, 400.0, 16.0, 400.0)
    partition = Panel("Перегородка", 400.0, 0.0, 0.0, 16.0, 720.0, 400.0)
    shelf_r = Panel("Полка П", 416.0, 300.0, 0.0, 400.0, 16.0, 400.0)
    return shelf_l, partition, shelf_r


def test_double_minifix_defaults_and_selected_dict() -> None:
    """Встроенные пресеты FORZA FIX (со скриншота) и Rastex 15, сериализация выбора."""
    rows = default_double_minifix_rows()
    assert len(rows) == 2

    forza, rastex = rows
    assert forza.name == "FORZA FIX Эксцентрик для плит"
    assert (forza.d, forza.h, forza.h2, forza.d1, forza.h1, forza.x, forza.y, forza.a) == (
        8.0, 56.0, 28.0, 15.0, 12.5, 34.0, 8.0, 68.0
    )

    assert "Rastex 15" in rastex.name
    assert (rastex.d, rastex.h, rastex.h2, rastex.d1, rastex.h1, rastex.x, rastex.y, rastex.a) == (
        8.0, 88.0, 36.0, 15.0, 12.5, 34.0, 8.0, 84.0
    )

    sel = forza.to_selected_fastener_dict(panel_thickness=16.0)
    assert sel["type"] == "double_minifix"
    assert sel["fastener_type"] == "double_minifix"
    assert sel["diameter"] == pytest.approx(8.0)
    assert sel["depth"] == pytest.approx(56.0)
    assert sel["drill_edge_depth"] == pytest.approx(28.0)
    assert sel["drill_through"] is False
    dm = sel["double_minifix_params"]
    assert dm["h"] == pytest.approx(56.0)
    assert dm["d1"] == pytest.approx(15.0)
    assert dm["h1"] == pytest.approx(12.5)
    assert dm["x"] == pytest.approx(34.0)
    assert dm["a"] == pytest.approx(68.0)


def test_double_minifix_formulas_cycle_and_rollback() -> None:
    """Формулы (=t/2, =2*X+t, =H/2, +=2), пересчёт от t, откат циклов и выхода за пределы."""
    row = DoubleMinifixParams()

    ok, err = apply_double_minifix_cell_input(row, "y", "=t / 2", panel_thickness=16.0)
    assert ok and err == ""
    assert row.y == pytest.approx(8.0)

    ok, err = apply_double_minifix_cell_input(row, "a", "=2 * X + t", panel_thickness=16.0)
    assert ok and err == ""
    assert row.a == pytest.approx(84.0)

    ok, err = apply_double_minifix_cell_input(row, "h2", "=H / 2", panel_thickness=16.0)
    assert ok and err == ""
    assert row.h2 == pytest.approx(28.0)

    # Относительная правка
    ok, err = apply_double_minifix_cell_input(row, "h", "+= 4", panel_thickness=16.0)
    assert ok and err == ""
    assert row.h == pytest.approx(60.0)
    assert row.h2 == pytest.approx(30.0)

    # Пересчёт при изменении толщины плиты t = 22 мм
    errs = recalculate_double_minifix_row(row, panel_thickness=22.0)
    assert errs == {}
    assert row.y == pytest.approx(11.0)
    assert row.a == pytest.approx(90.0)

    # Цикл X = A - 1 должен откатиться
    ok, err = apply_double_minifix_cell_input(row, "x", "=A - 1", panel_thickness=22.0)
    assert not ok
    assert "цикл" in err.lower()
    assert row.x == pytest.approx(34.0)
    assert row.a == pytest.approx(90.0)

    # Выход за границы диаметра откатывается
    ok, err = apply_double_minifix_cell_input(row, "d", "-5", panel_thickness=22.0)
    assert not ok
    assert row.d == pytest.approx(8.0)


def test_double_minifix_validation_and_dirty_state() -> None:
    """Инженерные предупреждения и инвариантность dirty-флага при смене t."""
    base = DoubleMinifixParams()
    assert validate_double_minifix_row(base, panel_thickness=16.0) == []

    # Глубина чашки H1 >= t
    deep_cam = DoubleMinifixParams(h1=16.0)
    w_deep = validate_double_minifix_row(deep_cam, panel_thickness=16.0)
    assert any("сквозн" in w.lower() for w in w_deep)

    # Тонкая стенка под чашкой (< 3 мм)
    thin_wall = DoubleMinifixParams(h1=14.8)
    w_thin = validate_double_minifix_row(thin_wall, panel_thickness=16.0)
    assert any("стенк" in w.lower() or "h1" in w.lower() for w in w_thin)

    # Y вне диапазона [D/2, t - D/2]
    bad_y = DoubleMinifixParams(d=8.0, y=2.0)
    w_y = validate_double_minifix_row(bad_y, panel_thickness=16.0)
    assert any("ось" in w.lower() for w in w_y)

    # H2 не доходит до чашки эксцентрика
    short_h2 = DoubleMinifixParams(h2=10.0, x=34.0, d1=15.0)
    w_h2 = validate_double_minifix_row(short_h2, panel_thickness=16.0)
    assert any("не доходит" in w.lower() for w in w_h2)

    # A < 2·X
    bad_a = DoubleMinifixParams(x=34.0, a=50.0)
    w_a = validate_double_minifix_row(bad_a, panel_thickness=16.0)
    assert any("межосевое" in w.lower() or "2·x" in w.lower() for w in w_a)

    # Все отверстия отключены
    disabled = DoubleMinifixParams(d=0.0, h=0.0, h2=0.0, d1=0.0, h1=0.0)
    w_dis = validate_double_minifix_row(disabled, panel_thickness=16.0)
    assert any("отключ" in w.lower() for w in w_dis)

    # Dirty-состояние не меняется при смене толщины плиты для строки с формулой
    r1 = DoubleMinifixParams()
    apply_double_minifix_cell_input(r1, "y", "=t / 2", panel_thickness=16.0)
    saved = [r1.clone()]
    cur = [r1.clone()]
    recalculate_double_minifix_row(cur[0], panel_thickness=22.0)
    dirty, indices = compute_rows_dirty_state(cur, saved, panel_thickness=22.0)
    assert not dirty
    assert indices == set()


def test_double_minifix_storage_roundtrip_and_reset(tmp_path: Path) -> None:
    """Сохранение, загрузка и сброс таблицы двойных стяжек в изолированный JSON."""
    p = tmp_path / "fastener_constructor_double_minifix_rows.json"
    rows = default_double_minifix_rows()
    apply_double_minifix_cell_input(rows[0], "y", "=t / 2", panel_thickness=16.0)
    rows.append(
        DoubleMinifixParams(
            name="Тест стяжка 10", d=10.0, h=70.0, h2=35.0, d1=15.0, h1=12.5, x=34.0, y=8.0, a=68.0
        )
    )
    save_double_minifix_rows(rows, selected_index=2, custom_path=p)
    assert p.is_file()

    loaded, sel = load_double_minifix_rows(custom_path=p)
    assert sel == 2
    assert len(loaded) == 3
    assert loaded[0].formula_for("y") == "t / 2"
    assert loaded[2].name == "Тест стяжка 10"
    assert loaded[2].d == pytest.approx(10.0)

    reset_double_minifix_rows(custom_path=p)
    assert not p.is_file()
    reset_rows, reset_sel = load_double_minifix_rows(custom_path=p)
    assert len(reset_rows) == 2
    assert reset_sel == 0


def test_list_constructor_fasteners_includes_double_minifix() -> None:
    """list_constructor_fasteners включает двойные стяжки и поддерживает флаг отключения."""
    items = list_constructor_fasteners(
        double_minifix_rows=default_double_minifix_rows(),
        panel_thickness=16.0,
    )
    dm_items = [it for it in items if it.get("fastener_type") == "double_minifix"]
    assert len(dm_items) == 2
    assert dm_items[0]["fastener_id"] == "ctor_double_minifix_1"
    assert dm_items[0]["type_label"] == "Двухсторонняя стяжка"
    assert dm_items[0]["double_minifix_params"]["h"] == pytest.approx(56.0)

    without = list_constructor_fasteners(
        double_minifix_rows=default_double_minifix_rows(),
        include_double_minifix=False,
    )
    assert not any(it.get("fastener_type") == "double_minifix" for it in without)


def test_double_minifix_butt_joint_drilling_and_cam_flip() -> None:
    """Стык торец-торец: сверление обеих панелей (торец ØD×H2 + чашка ØD1×H1) и переворот R."""
    left, right = _make_butt_panels()
    joint = find_double_minifix_joint(left, right)
    assert joint is not None
    assert joint.partition_panel is None

    forza = default_double_minifix_rows()[0]
    forza_d = forza.double_minifix_params_dict()
    edge_d, cam_off = resolve_double_minifix_dimensions(forza_d, partition_thickness=0.0)
    assert edge_d == pytest.approx(28.0)
    assert cam_off == pytest.approx(34.0)

    mid = (400.0, 308.0, 200.0)
    ha, hb, hp = make_double_minifix_holes(joint, mid, forza_d, cam_side=-1)
    assert hp == []
    assert len(ha) == 2
    assert len(hb) == 2

    # В каждой панели: 1 отверстие в торец Ø8×28 (r=4, ось X) и 1 чашка Ø15×12.5 (r=7.5, ось Y снизу y=0)
    for holes in (ha, hb):
        edge_holes = [h for h in holes if h[3] * 2.0 == pytest.approx(8.0)]
        cam_holes = [h for h in holes if h[3] * 2.0 == pytest.approx(15.0)]
        assert len(edge_holes) == 1
        assert len(cam_holes) == 1
        assert edge_holes[0][4] == pytest.approx(28.0)
        assert edge_holes[0][5] == "X"
        assert cam_holes[0][4] == pytest.approx(12.5)
        assert cam_holes[0][5] == "Y"
        assert cam_holes[0][1] == pytest.approx(0.0)

    # Переворот R (cam_side=+1) переносит обе чашки на верхнюю пласть (y = 16 - 12.5 = 3.5)
    ha_top, hb_top, hp_top = make_double_minifix_holes(joint, mid, forza_d, cam_side=+1)
    assert hp_top == []
    cam_a_top = [h for h in ha_top if h[3] * 2.0 == pytest.approx(15.0)]
    cam_b_top = [h for h in hb_top if h[3] * 2.0 == pytest.approx(15.0)]
    assert len(cam_a_top) == 1 and cam_a_top[0][5] == "Y" and cam_a_top[0][1] == pytest.approx(3.5)
    assert len(cam_b_top) == 1 and cam_b_top[0][5] == "Y" and cam_b_top[0][1] == pytest.approx(3.5)


def test_double_minifix_through_partition_discovery_and_drilling() -> None:
    """Сквозь перегородку: автопоиск (полка+полка и полка+перегородка) и сверление всех 3 панелей."""
    shelf_l, partition, shelf_r = _make_partition_panels()
    all_p = [shelf_l, partition, shelf_r]

    # Вариант А: выбраны две внешние полки через перегородку
    j_outer = find_double_minifix_joint(shelf_l, shelf_r, all_panels=all_p)
    assert j_outer is not None
    assert j_outer.partition_panel is partition

    # Вариант Б: выбраны полка и перегородка — вторая полка находится автоматически
    j_t = find_double_minifix_joint(shelf_l, partition, all_panels=all_p)
    assert j_t is not None
    assert j_t.partition_panel is partition
    assert {j_t.panel_a.uid, j_t.panel_b.uid} == {shelf_l.uid, shelf_r.uid}

    # Проверка размеров FORZA FIX сквозь t_p = 16 мм: edge = (56-16)/2 = 20, cam = (68-16)/2 = 26
    forza, rastex = default_double_minifix_rows()
    forza_d = forza.double_minifix_params_dict()
    rastex_d = rastex.double_minifix_params_dict()
    e_f, c_f = resolve_double_minifix_dimensions(forza_d, partition_thickness=16.0)
    assert e_f == pytest.approx(20.0)
    assert c_f == pytest.approx(26.0)

    # Проверка размеров Rastex 15 сквозь t_p = 16 мм: edge = (88-16)/2 = 36, cam = (84-16)/2 = 34
    e_r, c_r = resolve_double_minifix_dimensions(rastex_d, partition_thickness=16.0)
    assert e_r == pytest.approx(36.0)
    assert c_r == pytest.approx(34.0)

    mid = (408.0, 308.0, 200.0)
    ha, hb, hp = make_double_minifix_holes(j_outer, mid, rastex_d, cam_side=-1)
    assert len(hp) == 1
    assert hp[0][3] * 2.0 == pytest.approx(8.0)
    assert hp[0][4] == pytest.approx(16.0)  # сквозь перегородку 16 мм

    assert len(ha) == 2 and len(hb) == 2
    for holes in (ha, hb):
        edge_h = [h for h in holes if h[3] * 2.0 == pytest.approx(8.0)]
        cam_h = [h for h in holes if h[3] * 2.0 == pytest.approx(15.0)]
        assert len(edge_h) == 1 and edge_h[0][4] == pytest.approx(36.0)
        assert len(cam_h) == 1 and cam_h[0][4] == pytest.approx(12.5)


def test_double_minifix_preview_cylinders_butt_and_partition() -> None:
    """3D-превью цилиндров строит шток(и) + 2 чашки в обоих режимах (торец-торец и перегородка)."""
    forza, rastex = default_double_minifix_rows()
    forza_d = forza.double_minifix_params_dict()
    rastex_d = rastex.double_minifix_params_dict()

    left, right = _make_butt_panels()
    j_butt = find_double_minifix_joint(left, right)
    assert j_butt is not None
    cyls_butt = build_double_minifix_preview_cylinders(j_butt, (400.0, 308.0, 200.0), forza_d)
    parts_b = [c["part"] for c in cyls_butt]
    assert parts_b.count("double_rod") == 2
    assert parts_b.count("cam") == 2

    shelf_l, partition, shelf_r = _make_partition_panels()
    j_part = find_double_minifix_joint(shelf_l, shelf_r, all_panels=[shelf_l, partition, shelf_r])
    assert j_part is not None
    cyls_part = build_fastener_preview_cylinders(
        j_part,
        (408.0, 308.0, 200.0),
        diameter=8.0,
        depth=36.0,
        double_minifix_params=rastex_d,
    )
    parts_p = [c["part"] for c in cyls_part]
    assert parts_p.count("double_rod") == 3  # левый торец + перегородка + правый торец
    assert parts_p.count("cam") == 2


def test_double_minifix_scheme_apply_undo_and_clipboard() -> None:
    """Полный цикл: схема стыка → apply_joints_in_blocks (3 панели) → Undo/Redo → Clipboard."""
    shelf_l, partition, shelf_r = _make_partition_panels()
    block = Block("Секция")
    block.add_panel(shelf_l)
    block.add_panel(partition)
    block.add_panel(shelf_r)

    rastex = default_double_minifix_rows()[1]
    ctor_list = list_constructor_fasteners(double_minifix_rows=[rastex])
    ref = FastenerRef(fastener_id="ctor_double_minifix_1", name=rastex.name)
    resolved = resolve_scheme_fastener_ref(ref, constructor_fasteners=ctor_list)
    assert resolved.is_double_minifix is True
    assert resolved.double_minifix_params is not None
    assert resolved.double_minifix_params["h"] == pytest.approx(88.0)

    scheme = JointScheme(
        id="sch_dm_test",
        name="Стяжка сквозь перегородку",
        main_fastener=resolved,
        edge_offset_mm=60.0,
        length_rules=[LengthCountRule(max_length_mm=2000.0, count=2)],
    )

    j_part = find_double_minifix_joint(shelf_l, shelf_r, all_panels=block.panels)
    assert j_part is not None

    eval_pts = evaluate_scheme_fasteners(j_part, scheme)
    assert len(eval_pts) == 2
    assert all(pt.double_minifix_params is not None for pt in eval_pts)

    jr, _pls, holes_a, holes_b, issues = build_scheme_joint_commit(
        j_part,
        scheme,
        cam_side=-1,
    )
    assert isinstance(jr, JointRecord)
    assert issues == []
    assert len(holes_a) == 4 and len(holes_b) == 4
    assert is_double_minifix_joint_record(jr) is True
    assert _fastener_display_name(jr) == "Двухсторонняя стяжка"
    assert jr.params.get("partition_panel_uid") == partition.uid
    assert jr.params.get("cam_side") == -1

    # Проверка find_joint_for_record с all_panels
    found_j = find_joint_for_record(shelf_l, shelf_r, jr, all_panels=block.panels)
    assert found_j is not None and found_j.partition_panel is partition

    # Применяем через apply_joints_in_blocks — должны просверлиться все 3 панели
    jr_rt = JointRecord.from_dict(jr.to_dict())
    block.add_joint(jr_rt, apply=False)
    apply_joints_in_blocks([block])
    assert len(shelf_l.holes) == 4  # 2 точки × (торец + чашка)
    assert len(shelf_r.holes) == 4
    assert len(partition.holes) == 2  # 2 сквозных отверстия в перегородке
    assert jr_rt.uid in partition.joint_hole_map
    assert all(hole_joint_uid(h) == jr_rt.uid for h in partition.holes)

    # Поиск точки стыка по отверстию в полке
    pl = find_joint_placement_for_hole(j_part, jr_rt, shelf_l, shelf_l.holes[0])
    assert pl is not None

    # Undo/Redo команды PlaceJointFastenerCommand с 3-й панелью (перегородкой)
    old_a, old_b, old_c = [], [], []
    new_a, new_b, new_c = list(shelf_l.holes), list(shelf_r.holes), list(partition.holes)
    cmd = PlaceJointFastenerCommand(
        shelf_l,
        old_a,
        new_a,
        shelf_r,
        old_b,
        new_b,
        "Двухсторонняя стяжка",
        block=block,
        joint_record=jr_rt,
        panel_c=partition,
        holes_c_old=old_c,
        holes_c_new=new_c,
    )
    cmd.undo()
    assert len(partition.holes) == 0
    assert len(shelf_l.holes) == 0
    cmd.redo()
    assert len(partition.holes) == 2
    assert len(shelf_l.holes) == 4
    assert jr_rt.uid in partition.joint_hole_map

    # Копирование/вставка через буфер обмена перенацеливает partition_panel_uid на клон
    block.selected = True
    clip = capture_selection([block])
    assert clip is not None
    set_anchor(clip, 0.0, 0.0, 0.0)
    pasted = materialize(clip, target=(0.0, 0.0, 500.0))
    assert len(pasted) == 1
    pasted_blk = pasted[0]
    assert isinstance(pasted_blk, Block)
    assert len(pasted_blk.joints) == 1
    pasted_jr = pasted_blk.joints[0]
    pasted_part = next(p for p in pasted_blk.panels if p.name == "Перегородка")
    assert pasted_part.uid != partition.uid
    assert pasted_jr.params.get("partition_panel_uid") == pasted_part.uid


def test_double_minifix_svg_and_ui_wiring() -> None:
    """CAD-схема double_minifix_scheme1.svg валидна и содержит все 8 параметров; UI подключён."""
    svg_path = _ROOT / "ui" / "icons" / "fasteners" / "double_minifix_scheme1.svg"
    assert svg_path.is_file()
    raw = svg_path.read_text(encoding="utf-8")
    root = ET.fromstring(raw)
    assert root.tag.endswith("svg")
    texts = {el.text.strip() for el in root.iter() if el.tag.endswith("text") and el.text}
    assert {"H", "H2", "D", "D1", "H1", "Y", "X", "A"} <= texts
    for token in ("#1E293B", "#0F141C", "#E2F1FF", "#F43F5E", "#38BDF8", "#FBBF24"):
        assert token in raw

    # AST-проверка подключения во всех ключевых UI-модулях
    for rel, required in (
        ("ui/fastener_preview3d.py", ("DoubleMinifixParams", "double_minifix_scheme1.svg", "set_double_minifix_mode")),
        ("ui/fastener_preview3d_double.py", ("build_double_minifix_preview_geometry", "is_double_minifix_partition_default")),
        ("ui/fastener_constructor_table.py", ("_DOUBLE_MINIFIX_HEADERS", "_set_double_minifix_preview_mode", "double_minifix")),
        ("ui/fastener_constructor_dialog.py", ("_double_minifix_mode_bar", "btn_dm_mode_butt", "btn_dm_mode_partition")),
        ("ui/joint_schemes_pickers.py", ("double_minifix_params",)),
        ("ui/viewport_core/fastener_mode.py", ("_flip_double_minifix_cam_side", "find_double_minifix_joint")),
        ("ui/viewport_core/fastener_placement.py", ("make_double_minifix_holes", "partition_panel_uid")),
        ("ui/viewport_core/keyboard_events.py", ("_flip_double_minifix_cam_side",)),
    ):
        src = (_ROOT / rel).read_text(encoding="utf-8")
        ast.parse(src)
        for sym in required:
            assert sym in src, f"Отсутствует {sym} в {rel}"

    assert set(DOUBLE_MINIFIX_FORMULA_FIELDS) == {"d", "h", "h2", "d1", "h1", "x", "y", "a"}


@pytest.mark.gui
def test_fastener_constructor_dialog_double_minifix_tab_gui(monkeypatch, tmp_path: Path) -> None:
    """GUI-тест вкладки «Двухсторонняя стяжка» в FastenerConstructorDialog."""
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
        assert dlg._type_buttons["double_minifix"].isEnabled()
        dlg._select_type("double_minifix")

        headers = [dlg.table.horizontalHeaderItem(c).text() for c in range(dlg.table.columnCount())]
        assert headers == ["№", "Наименование", "D", "H", "H2", "D1", "H1", "X", "Y", "A"]
        assert dlg.table.rowCount() == 2
        assert dlg.table.item(0, 1).text() == "FORZA FIX Эксцентрик для плит"
        assert dlg.table.item(0, 2).text() == "8"
        assert dlg.table.item(0, 3).text() == "56"
        assert dlg.table.item(0, 4).text() == "28"
        assert dlg.table.item(0, 5).text() == "15"
        assert dlg.table.item(0, 6).text() == "12.5"
        assert dlg.table.item(0, 7).text() == "34"
        assert dlg.table.item(0, 8).text() == "8"
        assert dlg.table.item(0, 9).text() == "68"

        # Переключатель режима предпросмотра виден и переключает butt ↔ partition
        assert dlg._double_minifix_mode_bar.isHidden() is False
        dlg._set_double_minifix_preview_mode("partition")
        assert dlg.btn_dm_mode_partition.isChecked()
        dlg.preview.repaint()
        dlg._set_double_minifix_preview_mode("butt")
        assert dlg.btn_dm_mode_butt.isChecked()
        dlg.preview.repaint()

        # Формула =t / 2 на Y (колонка 8)
        dlg.table.setCurrentCell(0, 8)
        dlg.formula_edit.setText("=t / 2")
        dlg._apply_formula_bar()
        assert dlg._double_minifix_rows[0].y == pytest.approx(8.0)
        assert dlg._double_minifix_rows[0].formula_for("y") == "t / 2"

        sel = dlg.selected_fastener()
        assert sel is not None
        assert sel["type"] == "double_minifix"
        assert sel["double_minifix_params"]["h"] == pytest.approx(56.0)

        dlg._save_rows()
        assert (tmp_path / "double_minifix.json").is_file()

        apply_theme(app, DARK)
        dlg.refresh_theme()
        dlg.preview.repaint()
        dlg.scheme.repaint()
        apply_theme(app, LIGHT)
        dlg.refresh_theme()
    finally:
        dlg.close()
