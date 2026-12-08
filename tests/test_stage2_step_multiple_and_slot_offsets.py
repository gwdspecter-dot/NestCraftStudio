# -*- coding: utf-8 -*-
"""Тесты Этапа 2: кратность шага основной фурнитуры и независимые смещения крепежа внутри стыка."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass
class _StubJoint:
    origin: tuple[float, float, float]
    slide_dir: tuple[float, float, float]
    slide_dir2: tuple[float, float, float]
    t_min: float
    t_max: float
    s_min: float
    s_max: float


def _make_stub_joint(length_mm: float = 500.0, width_mm: float = 16.0) -> _StubJoint:
    return _StubJoint(
        origin=(16.0, 0.0, 0.0),
        slide_dir=(0.0, 0.0, 1.0),
        slide_dir2=(0.0, 1.0, 0.0),
        t_min=0.0,
        t_max=float(length_mm),
        s_min=0.0,
        s_max=float(width_mm),
    )


def _make_combo_scheme(*, step_multiple_mm: float = 0.0):
    from domain.joint_schemes import FastenerRef, JointScheme, LengthCountRule

    return JointScheme(
        id="sch_stage2_combo",
        name="Конфирмат + Доп. 16 мм",
        main_fastener=FastenerRef(
            fastener_id="ctor_conf_1",
            name="Конфирмат 7×50 мм, Zn",
            diameter=8.0,
            depth=38.0,
            drill_face_diameter=8.0,
            drill_edge_diameter=5.0,
            drill_edge_depth=38.0,
        ),
        aux_fastener=FastenerRef(
            fastener_id="ctor_aux_1",
            name="Доп. крепёж 8×35",
            diameter=8.0,
            depth=21.0,
            drill_face_diameter=8.0,
            drill_edge_diameter=8.0,
            drill_edge_depth=21.0,
        ),
        save_model_in_scheme=True,
        scheme_type="symmetric",
        edge_offset_mm=50.0,
        fix_edge_offset=True,
        step_multiple_mm=step_multiple_mm,
        aux_offset_mm=32.0,
        min_joint_length_mm=20.0,
        length_rules=[
            LengthCountRule(80, 1),
            LengthCountRule(700, 2),
            LengthCountRule(1400, 3),
            LengthCountRule(2100, 4),
        ],
    )


def test_step_multiple_32mm_symmetric_and_anchored() -> None:
    """Кратность шага 32 мм округляет шаг вниз, сохраняя мин. отступ от краёв и симметрию."""
    from domain.joint_schemes import JointScheme, compute_scheme_main_positions_t, validate_joint_scheme

    # 1. Симметричная, длина 500 мм, отступ 50 мм → базовый шаг 400 → кратный 32 = 384 → [58, 442]
    sch = _make_combo_scheme(step_multiple_mm=32.0)
    assert validate_joint_scheme(sch) == []
    ts_500 = compute_scheme_main_positions_t(0.0, 500.0, sch)
    assert [round(x, 4) for x in ts_500] == [58.0, 442.0]
    assert abs((ts_500[1] - ts_500[0]) - 384.0) < 1e-6
    assert ts_500[0] >= 50.0 and (500.0 - ts_500[1]) >= 50.0

    # 2. Симметричная, длина 1000 мм, 3 шт → базовый шаг 450 → кратный 32 = 448 → [52, 500, 948]
    ts_1000 = compute_scheme_main_positions_t(0.0, 1000.0, sch)
    assert [round(x, 4) for x in ts_1000] == [52.0, 500.0, 948.0]
    assert abs((ts_1000[1] - ts_1000[0]) - 448.0) < 1e-6
    assert abs((ts_1000[2] - ts_1000[1]) - 448.0) < 1e-6

    # 3. От начала: первая точка остаётся на 50 мм, вторая на 50 + 384 = 434 мм
    sch_start = sch.clone()
    sch_start.scheme_type = "from_start"
    ts_start = compute_scheme_main_positions_t(0.0, 500.0, sch_start)
    assert [round(x, 4) for x in ts_start] == [50.0, 434.0]

    # 4. От конца: последняя точка остаётся на 450 мм, первая на 450 - 384 = 66 мм
    sch_end = sch.clone()
    sch_end.scheme_type = "from_end"
    ts_end = compute_scheme_main_positions_t(0.0, 500.0, sch_end)
    assert [round(x, 4) for x in ts_end] == [66.0, 450.0]

    # 5. Сериализация и обратная совместимость (старый dict без step_multiple_mm → 0.0)
    raw = sch.to_dict()
    assert raw["step_multiple_mm"] == 32.0
    restored = JointScheme.from_dict(raw)
    assert restored.step_multiple_mm == 32.0
    raw.pop("step_multiple_mm")
    legacy = JointScheme.from_dict(raw)
    assert legacy.step_multiple_mm == 0.0


def test_independent_slot_overrides_move_only_target_fastener() -> None:
    """Сдвиг основного крепежа не трогает дополнительный (и наоборот); слоты стабильны."""
    from domain.joint_schemes import evaluate_scheme_fasteners

    sch = _make_combo_scheme(step_multiple_mm=0.0)
    joint = _make_stub_joint(length_mm=500.0, width_mm=16.0)

    base = evaluate_scheme_fasteners(joint, sch)
    by_slot = {p.slot_key: p for p in base}
    assert set(by_slot.keys()) == {"main:1", "main:2", "aux:1:1", "aux:2:1"}
    assert round(by_slot["main:1"].t, 3) == 50.0
    assert round(by_slot["aux:1:1"].t, 3) == 82.0
    assert round(by_slot["aux:2:1"].t, 3) == 418.0
    assert round(by_slot["main:2"].t, 3) == 450.0

    # Двигаем только main:1 → aux:1:1 остаётся ровно на 82.0 мм!
    moved_main = evaluate_scheme_fasteners(joint, sch, slot_overrides={"main:1": 150.0})
    m_map = {p.slot_key: p for p in moved_main}
    assert round(m_map["main:1"].t, 3) == 150.0
    assert round(m_map["aux:1:1"].t, 3) == 82.0
    assert round(m_map["aux:2:1"].t, 3) == 418.0
    assert round(m_map["main:2"].t, 3) == 450.0
    # Поперечная координата строго в середине стыка (s_mid = 8.0)
    assert abs(m_map["main:1"].point[1] - 8.0) < 1e-6

    # Двигаем только aux:2:1 → main:2 остаётся ровно на 450.0 мм!
    moved_aux = evaluate_scheme_fasteners(joint, sch, slot_overrides={"aux:2:1": 310.0})
    a_map = {p.slot_key: p for p in moved_aux}
    assert round(a_map["aux:2:1"].t, 3) == 310.0
    assert round(a_map["main:2"].t, 3) == 450.0


def test_update_slot_state_collision_guard_undo_and_b3d_roundtrip(tmp_path: Path) -> None:
    """Перемещение слота через EditJointCommand защищает от наезда, откатывается Undo и сохраняется в .b3d."""
    from domain.joint import (
        JointRecord,
        apply_joints,
        build_joint_property_update_state,
        build_joint_scheme_update_state,
        compute_joint_record_placements,
        find_joint,
        find_joint_placement_for_hole,
        get_joint_fastener_items,
        get_joint_slot_overrides,
        update_joint_fastener_slot_state,
    )
    from domain.joint_schemes import FastenerRef, default_joint_scheme_library
    from infra.project_io import load_project, save_project
    from app.undo import EditJointCommand, UndoStack
    from models.panel import Block, Panel

    left = Panel("Бок Л", 0, 0, 0, 16, 720, 500, rebuild=False)
    bottom = Panel("Дно", 16, 0, 0, 568, 16, 500, rebuild=False)
    blk = Block("Корпус")
    blk.add_panel(left)
    blk.add_panel(bottom)

    sch = _make_combo_scheme(step_multiple_mm=0.0)
    jr = JointRecord.from_scheme(sch, left.uid, bottom.uid)
    blk.add_joint(jr, apply=True)

    joint = find_joint(left, bottom)
    assert joint is not None

    # Поиск слота по отверстию панели
    hole_at_50 = next(h for h in bottom.holes if abs(float(h[2]) - 50.0) < 0.5)
    found_pl = find_joint_placement_for_hole(joint, jr, bottom, hole_at_50)
    assert found_pl is not None
    assert found_pl["slot_key"] == "main:1"

    # Независимое перемещение main:1 на 160 мм через EditJointCommand
    old_state = jr.to_dict()
    new_state = update_joint_fastener_slot_state(jr, joint, "main:1", 160.0)
    undo = UndoStack()
    undo.push(EditJointCommand(blk, jr.uid, old_state, new_state, "Перемещение крепежа в стыке"), execute=True)

    zs = sorted(round(float(h[2]), 2) for h in bottom.holes)
    assert zs == [82.0, 160.0, 418.0, 450.0]

    # Попытка наехать main:1 прямо на aux:1:1 (82.0 мм) отталкивается на min_sep (8 + 2 = 10 мм)
    cur_jr = blk.joints[0]
    collide_state = update_joint_fastener_slot_state(cur_jr, joint, "main:1", 82.0)
    assert abs(collide_state["params"]["fastener_offsets"]["main:1"] - 82.0) >= 9.9

    # Проверяем, что get_joint_fastener_items содержит slot_key и t
    items = get_joint_fastener_items(cur_jr, [blk])
    assert {it["slot_key"] for it in items} == {"main:1", "main:2", "aux:1:1", "aux:2:1"}

    # Roundtrip сохранения и загрузки .b3d сохраняет fastener_offsets
    proj_path = tmp_path / "stage2_offsets.b3d"
    save_project(str(proj_path), [blk])
    loaded_res = load_project(str(proj_path))
    loaded_blocks = loaded_res.blocks
    apply_joints(loaded_blocks[0], rebuild_geometry=False, all_blocks=loaded_blocks)
    loaded_jr = loaded_blocks[0].joints[0]
    assert get_joint_slot_overrides(loaded_jr) == {"main:1": 160.0}
    loaded_bottom = next(p for p in loaded_blocks[0].panels if p.uid == bottom.uid)
    assert sorted(round(float(h[2]), 2) for h in loaded_bottom.holes) == [82.0, 160.0, 418.0, 450.0]

    # Undo возвращает исходную позицию 50.0 мм
    undo.undo()
    assert sorted(round(float(h[2]), 2) for h in bottom.holes) == [50.0, 82.0, 418.0, 450.0]
    undo.redo()
    assert sorted(round(float(h[2]), 2) for h in bottom.holes) == [82.0, 160.0, 418.0, 450.0]

    # Локальная смена основной фурнитуры сохраняет ручное смещение main:1=160.0 и не меняет библиотеку
    cur_jr = blk.joints[0]
    new_main = FastenerRef(
        fastener_id="ctor_conf_2",
        name="Конфирмат 7×70 мм",
        diameter=9.0,
        depth=54.0,
        drill_face_diameter=9.0,
        drill_edge_diameter=6.0,
        drill_edge_depth=54.0,
    )
    prop_state = build_joint_property_update_state(cur_jr, main_fastener=new_main)
    jr_prop = JointRecord.from_dict(prop_state)
    assert get_joint_slot_overrides(jr_prop) == {"main:1": 160.0}
    pls_prop = compute_joint_record_placements(joint, jr_prop)
    main1 = next(pl for pl in pls_prop if pl["slot_key"] == "main:1")
    assert main1["name"] == "Конфирмат 7×70 мм"
    assert abs(main1["t"] - 160.0) < 1e-6

    # Локальное изменение кратности шага (32 мм) сбрасывает ручные смещения и применяет шаг 32 мм
    step_state = build_joint_property_update_state(cur_jr, step_multiple_mm=32.0)
    jr_step = JointRecord.from_dict(step_state)
    assert get_joint_slot_overrides(jr_step) == {}
    pls_step = [pl for pl in compute_joint_record_placements(joint, jr_step) if pl["role"] == "main"]
    assert [round(pl["t"], 2) for pl in pls_step] == [58.0, 442.0]

    # Замена схемы целиком сбрасывает ручные смещения и сохраняет uid/панели
    other_scheme = default_joint_scheme_library().get_scheme("sch_conf_18_sym64")
    assert other_scheme is not None
    rep_state = build_joint_scheme_update_state(cur_jr, other_scheme, reset_offsets=True)
    jr_rep = JointRecord.from_dict(rep_state)
    assert jr_rep.uid == cur_jr.uid
    assert jr_rep.panel_a_uid == cur_jr.panel_a_uid
    assert jr_rep.panel_b_uid == cur_jr.panel_b_uid
    assert get_joint_slot_overrides(jr_rep) == {}
    assert jr_rep.params["scheme_id"] == "sch_conf_18_sym64"
