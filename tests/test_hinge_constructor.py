"""Тесты параметрической фурнитуры «Петля» (90° обычная и 180° терминальная для фальш-панелей)."""

from __future__ import annotations

import ast
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from domain.fastener_constructor import (
    HINGE_FIELD_LABELS,
    HINGE_FORMULA_FIELDS,
    HingeParams,
    apply_hinge_cell_input,
    compute_rows_dirty_state,
    default_hinge_rows,
    list_constructor_fasteners,
    load_hinge_rows,
    recalculate_hinge_row,
    reset_hinge_rows,
    save_hinge_rows,
    validate_hinge_row,
)
from domain.issues import (
    check_broken_joints_in_blocks,
    check_hole_edge_distance_in_blocks,
    check_holes_intersection_in_blocks,
)
from domain.joint import (
    SINGLE_FASTENER_PRESET_ID,
    JointRecord,
    apply_joints_in_blocks,
    build_fastener_preview_cylinders,
    build_hinge_preview_cylinders,
    build_scheme_joint_commit,
    check_hinge_assoc_drift,
    find_hinge_joint,
    find_joint_for_record,
    find_joint_placement_for_hole,
    hole_joint_uid,
    is_hinge_joint_record,
    make_hinge_holes,
)
from domain.joint_schemes import FastenerRef, JointScheme, LengthCountRule
from models.panel import Block, Panel

_ROOT = Path(__file__).resolve().parent.parent


def test_default_hinge_rows_and_serialization() -> None:
    """5 встроенных петель MAKMART Corso (3 обычных 90° + 2 терминальных 180°)."""
    rows = default_hinge_rows()
    assert len(rows) == 5
    assert "вкладная" in rows[0].name
    assert "накладная" in rows[1].name
    assert "полунакладная" in rows[2].name
    assert "терминальная" in rows[3].name
    assert "Евровинт" in rows[4].name

    # Обычные петли: Y=22, X1=20, X3=52, A2=0 -> is_terminal_default == False
    for r in rows[:3]:
        assert r.d == pytest.approx(35.0)
        assert r.h == pytest.approx(14.0)
        assert r.y == pytest.approx(22.0)
        assert r.x1 == pytest.approx(20.0)
        assert r.x3 == pytest.approx(52.0)
        assert r.x2 == pytest.approx(0.0)
        assert r.is_terminal_default() is False

    # Терминальные петли: Y=24, X2=21.5, A2=32 -> is_terminal_default == True
    assert rows[3].y == pytest.approx(24.0)
    assert rows[3].d2 == pytest.approx(3.0)
    assert rows[3].h2 == pytest.approx(1.0)
    assert rows[3].a2 == pytest.approx(32.0)
    assert rows[3].x2 == pytest.approx(21.5)
    assert rows[3].is_terminal_default() is True

    assert rows[4].d2 == pytest.approx(5.0)
    assert rows[4].h2 == pytest.approx(13.0)
    assert rows[4].is_terminal_default() is True

    # Круговая сериализация + clone + selected_fastener_dict
    r = rows[3]
    cloned = r.clone()
    assert cloned == r
    restored = HingeParams.from_dict(r.to_dict())
    assert restored == r

    sel = r.to_selected_fastener_dict(panel_thickness=16.0)
    assert sel["type"] == "hinge"
    assert sel["diameter"] == pytest.approx(35.0)
    assert sel["depth"] == pytest.approx(14.0)
    assert isinstance(sel["hinge_params"], dict)
    assert sel["hinge_params"]["x2"] == pytest.approx(21.5)
    assert sel["hinge_params"]["a2"] == pytest.approx(32.0)


def test_hinge_formulas_t_cycle_rollback_and_zero_disable() -> None:
    """Формулы во всех 15 числовых полях петли, зависимость от t, защита от циклов и 0."""
    row = default_hinge_rows()[1].clone()
    assert len(HINGE_FORMULA_FIELDS) == 15
    assert set(HINGE_FIELD_LABELS.keys()) == set(HINGE_FORMULA_FIELDS)

    # Формула для Y через D и для H через t
    ok, err = apply_hinge_cell_input(row, "y", "=D / 2 + 4.5", panel_thickness=16.0)
    assert ok and not err
    assert row.y == pytest.approx(22.0)
    assert row.formula_for("y") == "D / 2 + 4.5"

    ok, err = apply_hinge_cell_input(row, "h", "=t - 2", panel_thickness=16.0)
    assert ok and not err
    assert row.h == pytest.approx(14.0)

    # Пересчёт при смене толщины плиты t = 18
    recalculate_hinge_row(row, panel_thickness=18.0)
    assert row.h == pytest.approx(16.0)

    # Защита от циклической ссылки X1 <-> X3 с откатом
    ok, _ = apply_hinge_cell_input(row, "x3", "=X1 + 32", panel_thickness=18.0)
    assert ok and row.x3 == pytest.approx(52.0)
    prev_x1 = row.x1
    ok_cyc, err_cyc = apply_hinge_cell_input(row, "x1", "=X3 - 32", panel_thickness=18.0)
    assert not ok_cyc
    assert "цикл" in err_cyc.lower()
    assert row.x1 == pytest.approx(prev_x1)

    # Отключение отверстий через 0 (например, D1=0, H1=0, X1=0)
    ok_z, err_z = apply_hinge_cell_input(row, "d1", "0", panel_thickness=18.0)
    assert ok_z and not err_z
    assert row.d1 == pytest.approx(0.0)


def test_hinge_validation_and_persistence_roundtrip(tmp_path: Path) -> None:
    """Валидация предупреждений, сохранение/загрузка JSON, dirty-state и list_constructor_fasteners."""
    storage = tmp_path / "hinge_rows.json"
    rows = default_hinge_rows()

    # Стандартные строки без предупреждений при t=16
    assert validate_hinge_row(rows[1], panel_thickness=16.0) == []
    assert validate_hinge_row(rows[3], panel_thickness=16.0) == []

    # Предупреждение при глубине чашки >= t
    bad = rows[1].clone()
    bad.h = 16.5
    warns = validate_hinge_row(bad, panel_thickness=16.0)
    assert any("чашки" in w.lower() for w in warns)

    # Предупреждение при малом остатке стенки до края (Y - D/2 < 2 мм)
    bad_edge = rows[1].clone()
    bad_edge.y = 19.0  # 19 - 17.5 = 1.5 мм < 2 мм
    warns_edge = validate_hinge_row(bad_edge, panel_thickness=16.0)
    assert any("краю" in w.lower() for w in warns_edge)

    # Сохранение и чтение
    modified = [r.clone() for r in rows]
    modified[0].name = "Пользовательская петля 110"
    ok, _ = apply_hinge_cell_input(modified[0], "y", "=D / 2 + 5", panel_thickness=16.0)
    assert ok
    is_dirty, dirty_idx = compute_rows_dirty_state(modified, rows, panel_thickness=16.0)
    assert is_dirty and dirty_idx == {0}

    save_hinge_rows(modified, selected_index=2, custom_path=storage)
    assert storage.is_file()
    loaded, sel = load_hinge_rows(custom_path=storage)
    assert sel == 2
    assert loaded[0].name == "Пользовательская петля 110"
    assert loaded[0].formula_for("y") == "D / 2 + 5"

    # Сброс к умолчаниям
    reset_hinge_rows(custom_path=storage)
    assert not storage.is_file()
    reset_rows, reset_sel = load_hinge_rows(custom_path=storage)
    assert len(reset_rows) == 5
    assert reset_sel == 0
    assert reset_rows[0].name == default_hinge_rows()[0].name

    # list_constructor_fasteners с явным hinge_rows (и обратная совместимость при передаче только confirmat_rows)
    only_conf = list_constructor_fasteners(confirmat_rows=[])
    assert all(item["type"] == "confirmat" for item in only_conf)
    with_hinges = list_constructor_fasteners(hinge_rows=rows, panel_thickness=16.0)
    hinge_items = [item for item in with_hinges if item["type"] == "hinge"]
    assert len(hinge_items) == 5
    assert hinge_items[0]["fastener_id"] == "ctor_hinge_1"
    assert hinge_items[0]["type_label"] == "Петля"


def test_hinge_90_overlay_half_overlay_and_inset_drilling() -> None:
    """Обычная петля 90°: накладной (зазор 2 мм), полунакладной и вкладной фасад + линейная/крестовая планка."""
    # Боковина левая: x ∈ [0, 16], y ∈ [0, 720], z ∈ [0, 500]
    side = Panel("Боковина левая", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0, rebuild=False)
    # Накладной фасад с зазором 2 мм спереди (z ∈ [502, 518]), перекрывает боковину от x=2 до x=400
    facade = Panel("Фасад накладной", 2.0, 0.0, 502.0, 398.0, 720.0, 16.0, rebuild=False)

    joint = find_hinge_joint(side, facade, tol=6.0)
    assert joint is not None
    assert joint.hinge_frame is not None
    hf = joint.hinge_frame
    assert hf.mode == "90"
    assert hf.facade_panel is facade
    assert hf.body_panel is side
    assert hf.gap_mm == pytest.approx(2.0, abs=0.05)

    # Стандартная линейная планка (X1=20, X3=52, D2=3, H2=1) + чашка Ø35×14 на Y=22
    hp = default_hinge_rows()[1].hinge_params_dict()
    pt = joint.origin + 100.0 * joint.slide_dir
    ha, hb = make_hinge_holes(joint, pt, hp)
    # side = panel_a (2 отверстия планки на X1=20 и X3=52 от переднего торца z=500 -> z=480, z=448)
    # facade = panel_b (1 чашка Ø35×14 на x_local = Y = 22 от левой кромки фасада)
    assert len(ha) == 2
    assert len(hb) == 1

    cup = hb[0]
    assert cup[0] == pytest.approx(22.0, abs=0.1)
    assert cup[1] == pytest.approx(100.0, abs=0.1)
    assert cup[2] == pytest.approx(0.0, abs=0.05)  # внутренняя пласть z_local=0 (глядит на корпус)
    assert cup[3] == pytest.approx(17.5, abs=0.05)
    assert cup[4] == pytest.approx(14.0, abs=0.05)
    assert cup[5] == "Z"

    plate_zs = sorted(h[2] for h in ha)
    assert plate_zs == pytest.approx([448.0, 480.0], abs=0.1)
    # Глухое отверстие глубиной H2=1.0 с грани +X (x=16) начинается в x = 16 - 1 = 15.0
    assert all(h[0] == pytest.approx(15.0, abs=0.05) for h in ha)
    assert all(h[3] == pytest.approx(1.5, abs=0.05) and h[4] == pytest.approx(1.0, abs=0.05) for h in ha)
    assert all(h[5] == "X" for h in ha)

    # Крестовая планка + центральное отверстие D3×H3 + винты чашки D1×H1
    hp_cross = dict(hp)
    hp_cross.update({"d1": 8.0, "h1": 11.0, "y1": 9.5, "a1": 45.0, "x1": 0.0, "x3": 0.0, "x2": 37.0, "a2": 32.0, "d3": 5.0, "h3": 12.0})
    ha_c, hb_c = make_hinge_holes(joint, pt, hp_cross)
    assert len(hb_c) == 3  # чашка + 2 винта чашки на y = 100 ± 22.5, x = 22 + 9.5 = 31.5
    screws = [h for h in hb_c if h[3] < 10.0]
    assert len(screws) == 2
    assert sorted(h[1] for h in screws) == pytest.approx([77.5, 122.5], abs=0.1)
    assert all(h[0] == pytest.approx(31.5, abs=0.1) for h in screws)

    assert len(ha_c) == 3  # 2 отверстия A2=32 на X2=37 (z=463) + 1 центральное D3=5 на X2=37 (y=100)
    assert all(h[2] == pytest.approx(463.0, abs=0.1) for h in ha_c)
    assert sorted(h[1] for h in ha_c) == pytest.approx([84.0, 100.0, 116.0], abs=0.1)

    # Вкладной фасад (с зазором 2 мм сбоку от боковины: x ∈ [18, 418], z ∈ [484, 500])
    inset_facade = Panel("Фасад вкладной", 18.0, 0.0, 484.0, 400.0, 720.0, 16.0, rebuild=False)
    j_inset = find_hinge_joint(side, inset_facade, tol=6.0)
    assert j_inset is not None and j_inset.hinge_frame is not None
    assert j_inset.hinge_frame.mode == "90"
    assert j_inset.hinge_frame.facade_panel is inset_facade
    ha_in, hb_in = make_hinge_holes(j_inset, j_inset.origin + 120.0 * j_inset.slide_dir, hp)
    assert len(ha_in) == 2 and len(hb_in) == 1
    assert hb_in[0][0] == pytest.approx(22.0, abs=0.1)  # Y=22 от левой кромки вкладного фасада
    # Для вкладного фасада X1/X3 отсчитываются от внутренней плоскости фасада (z = 484) вглубь боковины!
    assert sorted(h[2] for h in ha_in) == pytest.approx([432.0, 464.0], abs=0.1)


def test_hinge_180_terminal_false_panel_and_facade_flip() -> None:
    """Терминальная петля 180° (компланарные фальш-панель + фасад с зазором 2 мм) и переключение R."""
    # Фальш-панель слева: x ∈ [0, 100], y ∈ [0, 720], z ∈ [500, 516]
    false_panel = Panel("Фальш-панель", 0.0, 0.0, 500.0, 100.0, 720.0, 16.0, rebuild=False)
    # Фасад справа в той же плоскости с технологическим зазором 2 мм: x ∈ [102, 502], z ∈ [500, 516]
    facade = Panel("Фасад", 102.0, 0.0, 500.0, 400.0, 720.0, 16.0, rebuild=False)

    joint = find_hinge_joint(false_panel, facade, tol=6.0, facade_side="auto")
    assert joint is not None and joint.hinge_frame is not None
    hf = joint.hinge_frame
    assert hf.mode == "180"
    assert hf.gap_mm == pytest.approx(2.0, abs=0.05)
    # Автовыбор: более широкая панель (400 > 100) — фасад, узкая — фальш-панель
    assert hf.facade_panel is facade
    assert hf.body_panel is false_panel

    # Терминальная петля (Y=24 от кромки фальш-панели через зазор 2 мм -> 22 мм от кромки фасада; X2=21.5, A2=32)
    hp = default_hinge_rows()[3].hinge_params_dict()
    pt = joint.origin + 100.0 * joint.slide_dir
    ha, hb = make_hinge_holes(joint, pt, hp)

    # false_panel = panel_a (2 отверстия планки на x = 100 - 21.5 = 78.5, y = 100 ± 16)
    assert len(ha) == 2
    assert all(h[0] == pytest.approx(78.5, abs=0.1) for h in ha)
    assert sorted(h[1] for h in ha) == pytest.approx([84.0, 116.0], abs=0.1)
    assert all(h[5] == "Z" and h[2] == pytest.approx(0.0, abs=0.05) for h in ha)

    # facade = panel_b (чашка на x_world = 100 + 24 = 124 -> x_local = 124 - 102 = 22.0)
    assert len(hb) == 1
    assert hb[0][0] == pytest.approx(22.0, abs=0.1)
    assert hb[0][1] == pytest.approx(100.0, abs=0.1)
    assert hb[0][3] == pytest.approx(17.5, abs=0.05)
    assert hb[0][4] == pytest.approx(14.0, abs=0.05)
    assert hb[0][5] == "Z"

    # Инверсия стороны (клавиша R): facade_side='a' -> чашка переходит на false_panel
    j_flipped = find_hinge_joint(false_panel, facade, tol=6.0, facade_side="a")
    assert j_flipped is not None and j_flipped.hinge_frame is not None
    assert j_flipped.hinge_frame.facade_panel is false_panel
    assert j_flipped.hinge_frame.body_panel is facade


def test_hinge_scheme_associative_recalc_drag_drift_and_issues() -> None:
    """Схема стыка с 2/3 петлями, пересчёт при росте высоты, drag-поиск, дрейф ассоциации и проверки issues."""
    side = Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0, rebuild=False)
    facade = Panel("Фасад", 2.0, 0.0, 502.0, 398.0, 720.0, 16.0, rebuild=False)
    blk = Block("Шкаф с петлями")
    blk.add_panel(side)
    blk.add_panel(facade)

    hp = default_hinge_rows()[1].hinge_params_dict()
    ref = FastenerRef(
        fastener_id="ctor_hinge_2",
        name=default_hinge_rows()[1].name,
        diameter=35.0,
        depth=14.0,
        drill_face_diameter=35.0,
        drill_face_depth=14.0,
        hinge_params=hp,
    )
    scheme = JointScheme(
        id="sch_hinges_std",
        name="Петли по высоте",
        main_fastener=ref,
        edge_offset_mm=100.0,
        length_rules=[
            LengthCountRule(max_length_mm=900.0, count=2),
            LengthCountRule(max_length_mm=1600.0, count=3),
        ],
    )

    joint = find_hinge_joint(side, facade, tol=6.0)
    assert joint is not None
    jr, placements, ha, hb, j_issues = build_scheme_joint_commit(joint, scheme)
    assert jr is not None
    assert len(placements) == 2
    assert is_hinge_joint_record(jr) is True
    assert jr.params.get("hinge_assoc") is not None
    assert len(ha) == 4  # 2 петли × 2 отверстия планки
    assert len(hb) == 2  # 2 петли × 1 чашка

    # Применение через apply_joints_in_blocks
    blk.add_joint(jr, apply=False)
    apply_joints_in_blocks([blk])
    assert len([h for h in side.holes if hole_joint_uid(h) == jr.uid]) == 4
    assert len([h for h in facade.holes if hole_joint_uid(h) == jr.uid]) == 2

    # Поиск слота для перетаскивания по ЛЮБОМУ отверстию петли (как чашки, так и планки)
    found_by_cup = find_joint_placement_for_hole(joint, jr, facade, facade.holes[0])
    assert found_by_cup is not None
    assert found_by_cup["slot_key"] in ("main:1", "main:2")
    found_by_plate = find_joint_placement_for_hole(joint, jr, side, side.holes[0])
    assert found_by_plate is not None
    assert found_by_plate["slot_key"] in ("main:1", "main:2")

    # 3D-превью цилиндры петли (чашка + 2 отверстия планки = 3 цилиндра)
    cyls = build_hinge_preview_cylinders(joint, placements[0].point, hp)
    assert len(cyls) == 3
    assert {c["part"] for c in cyls} == {"cup", "plate"}
    cyls_via_main = build_fastener_preview_cylinders(
        joint, placements[0].point, diameter=35.0, depth=14.0, hinge_params=hp
    )
    assert len(cyls_via_main) == 3

    # Контроль качества (core/issues.py): штатная чашка Ø35 на Y=22 (остаток 4.5 мм) -> 0 ложных предупреждений!
    assert check_hole_edge_distance_in_blocks([blk]) == []
    assert check_holes_intersection_in_blocks([blk]) == []
    assert check_broken_joints_in_blocks([blk]) == []

    # Но стороннее отверстие, пересекающее чашку -> предупреждение сохраняется!
    facade.holes.append((25.0, 100.0, 0.0, 4.0, 12.0, "Z"))
    assert len(check_holes_intersection_in_blocks([blk])) == 1
    facade.holes.pop()

    # Ассоциативный пересчёт при росте высоты шкафа 720 -> 1200 мм (2 петли -> 3 петли)
    side.height = 1200.0
    facade.height = 1200.0
    apply_joints_in_blocks([blk])
    assert len([h for h in facade.holes if hole_joint_uid(h) == jr.uid]) == 3
    assert len([h for h in side.holes if hole_joint_uid(h) == jr.uid]) == 6

    # Снимок ассоциации граней: без дрейфа в исходном положении, дрейф при смене опорной грани
    j_cur = find_joint_for_record(side, facade, jr)
    assert j_cur is not None
    assert check_hinge_assoc_drift(j_cur, jr) is None
    # Имитация дрейфа сохранённой грани и поворота нормали
    saved_assoc = dict(jr.params["hinge_assoc"])
    jr.params["hinge_assoc"] = {**saved_assoc, "facade_face": "+Z"}
    assert check_hinge_assoc_drift(j_cur, jr) is not None
    # Проверка issue hinge_face_drift в check_broken_joints_in_blocks
    drift_issues = check_broken_joints_in_blocks([blk])
    assert any(iss.code == "hinge_face_drift" for iss in drift_issues)
    # Имитация поворота нормали при той же грани (ранее молча проглатывалась из-за распаковки 6 значений)
    jr.params["hinge_assoc"] = {
        **saved_assoc,
        "facade_hint": {"normal": [1.0, 0.0, 0.0]},
    }
    rot_msg = check_hinge_assoc_drift(j_cur, jr)
    assert rot_msg is not None and "повернулась" in rot_msg
    jr.params["hinge_assoc"] = saved_assoc

    # Разрыв петлевого стыка при отодвигании фасада дальше 6 мм -> joint_broken и снятие присадки
    facade.z = 530.0
    apply_joints_in_blocks([blk])
    assert len([h for h in facade.holes if hole_joint_uid(h) == jr.uid]) == 0
    broken = check_broken_joints_in_blocks([blk])
    assert any(iss.code == "joint_broken" for iss in broken)

    # Возврат фасада -> присадка автоматически возвращается
    facade.z = 502.0
    apply_joints_in_blocks([blk])
    assert len([h for h in facade.holes if hole_joint_uid(h) == jr.uid]) == 3
    assert check_broken_joints_in_blocks([blk]) == []


def test_hinge_edge_distance_threshold_and_single_record() -> None:
    """Порог кромки для чашки Ø35 = 3.0 мм; одиночная запись петли корректно пересчитывается."""
    side = Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0, rebuild=False)
    facade = Panel("Фасад", 2.0, 0.0, 502.0, 398.0, 720.0, 16.0, rebuild=False)
    blk = Block("Одиночная петля")
    blk.add_panel(side)
    blk.add_panel(facade)

    hp = default_hinge_rows()[1].hinge_params_dict()
    hp["y"] = 19.0  # 19 - 17.5 = 1.5 мм < 3.0 мм -> должно выдать предупреждение hole_near_edge!
    jr = JointRecord(
        panel_a_uid=side.uid,
        panel_b_uid=facade.uid,
        preset_id=SINGLE_FASTENER_PRESET_ID,
        fastener_id="ctor_hinge_2",
        params={
            "single": True,
            "position_t": 120.0,
            "diameter": 35.0,
            "depth": 14.0,
            "fastener_type": "hinge",
            "hinge_params": hp,
            "facade_side": "b",
            "hinge_mode": "90",
        },
    )
    blk.add_joint(jr, apply=False)
    apply_joints_in_blocks([blk])
    assert len([h for h in facade.holes if hole_joint_uid(h) == jr.uid]) == 1
    edge_issues = check_hole_edge_distance_in_blocks([blk])
    assert any(iss.code == "hole_near_edge" for iss in edge_issues)


def test_hinge_svg_schematics_and_ui_wiring_ast() -> None:
    """CAD SVG-схемы петли (90° и 180°) валидны, содержат подписи и подключены в UI без хардкода."""
    icons_dir = _ROOT / "ui" / "icons" / "fasteners"
    for fname in ("hinge_scheme1.svg", "hinge_scheme2.svg"):
        p = icons_dir / fname
        assert p.is_file(), f"Не найдена схема {fname}"
        raw = p.read_text(encoding="utf-8")
        root = ET.fromstring(raw)
        assert root.tag.endswith("svg")
        for label in ("D × H", "D1 × H1", "D2 × H2", "D3 × H3", "A1", "A2", "X1", "X2", "X3", "Y", "Y1"):
            assert label in raw, f"В {fname} отсутствует подпись {label}"

    # AST-проверка подключения в FastenerConstructorDialog, JointSchemesTab и Viewport3D
    dlg_files = [
        _ROOT / "ui" / "fastener_constructor_dialog.py",
        _ROOT / "ui" / "fastener_constructor_table.py",
        _ROOT / "ui" / "fastener_preview3d.py",
    ]
    dlg_src = "\n".join(f.read_text(encoding="utf-8") for f in dlg_files)
    for df in dlg_files:
        ast.parse(df.read_text(encoding="utf-8"), filename=str(df))
    assert '"hinge": ("hinge_scheme1.svg", "hinge_scheme2.svg")' in dlg_src
    assert '"hinge"' in dlg_src
    assert "HingeParams" in dlg_src
    assert "set_hinge_mode" in dlg_src

    tab_files = [
        _ROOT / "ui" / "joint_schemes_tab.py",
        _ROOT / "ui" / "joint_schemes_pickers.py",
        _ROOT / "ui" / "joint_schemes_editor.py",
    ]
    tab_src = "\n".join(f.read_text(encoding="utf-8") for f in tab_files)
    for tf in tab_files:
        ast.parse(tf.read_text(encoding="utf-8"), filename=str(tf))
    assert "hinge_params" in tab_src

    vp_files = [_ROOT / "ui" / "viewport.py"] + sorted((_ROOT / "ui" / "viewport_core").glob("*.py"))
    vp_src = "\n".join(f.read_text(encoding="utf-8") for f in vp_files)
    for vf in vp_files:
        ast.parse(vf.read_text(encoding="utf-8"), filename=str(vf))
    assert "find_hinge_joint" in vp_src
    assert "make_hinge_holes" in vp_src
    assert "_flip_hinge_facade_side" in vp_src
    assert "find_joint_for_record" in vp_src


@pytest.mark.gui
def test_fastener_constructor_dialog_hinge_tab_gui(monkeypatch, tmp_path: Path) -> None:
    """GUI-тест вкладки «Петля» в FastenerConstructorDialog (17 колонок, 90°/180°, формулы, темы)."""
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
        assert dlg._type_buttons["hinge"].isEnabled()
        dlg._select_type("hinge")

        headers = [dlg.table.horizontalHeaderItem(c).text() for c in range(dlg.table.columnCount())]
        assert headers == [
            "№", "Наименование", "D", "H", "Y", "D1", "H1", "Y1", "A1",
            "D2", "H2", "A2", "X1", "X2", "X3", "D3", "H3",
        ]
        assert dlg.table.rowCount() == 5
        assert dlg._hinge_mode_bar.isVisible() or not dlg.isVisible()

        # Строка 0 (обычная) -> 90°; строка 3 (терминальная) -> автопереключение на 180°
        assert dlg.preview._hinge_preview_mode == "90"
        dlg.table.selectRow(3)
        dlg._sync_preview()
        assert dlg.preview._hinge_preview_mode == "180"

        # Ручное переключение 90° <-> 180°
        dlg._set_hinge_preview_mode("90")
        assert dlg.preview._hinge_preview_mode == "90"
        dlg._set_hinge_preview_mode("180")
        assert dlg.preview._hinge_preview_mode == "180"

        # Формула =t - 2 на H (колонка 3) и пересчёт при t = 18
        dlg.table.setCurrentCell(3, 3)
        dlg.formula_edit.setText("=t - 2")
        dlg._apply_formula_bar()
        assert dlg._hinge_rows[3].h == pytest.approx(14.0)

        dlg.thickness_spin.setValue(18.0)
        assert dlg._hinge_rows[3].h == pytest.approx(16.0)

        sel = dlg.selected_fastener()
        assert sel is not None
        assert sel["type"] == "hinge"
        assert sel["hinge_params"]["h"] == pytest.approx(16.0)
        assert sel["hinge_params"]["x2"] == pytest.approx(21.5)

        dlg._save_rows()
        assert (tmp_path / "hinge.json").is_file()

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
