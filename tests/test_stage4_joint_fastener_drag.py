# -*- coding: utf-8 -*-
"""Тесты этапа 4: независимое перетаскивание любого крепежа внутри стыка по 3D-отверстию."""

from __future__ import annotations

import ast
from pathlib import Path

import numpy as np

from domain.hole_nav import describe_hole_hit, hole_world_segment, pick_hole_at_ray
from domain.joint import (
    JointRecord,
    apply_joints_in_blocks,
    clamp_joint_slot_position,
    compute_joint_record_placements,
    find_joint,
    find_joint_placement_for_hole,
    get_joint_fastener_items,
    project_ray_on_joint_axis,
    single_joint_edge_margin,
    update_joint_fastener_slot_state,
)
from domain.joint_schemes import default_joint_scheme_library
from infra.project_io import load_project, save_project
from app.undo import EditJointCommand, UndoStack
from models.panel import Block, Panel, bind_scene_blocks

ROOT = Path(__file__).resolve().parent.parent


def _make_side_bottom_block(depth: float = 560.0) -> tuple[Block, Panel, Panel]:
    side = Panel(
        name="Боковина Л",
        x=0.0,
        y=0.0,
        z=0.0,
        width=16.0,
        height=720.0,
        depth=depth,
        uid="s4-side",
        rebuild=False,
    )
    bottom = Panel(
        name="Дно",
        x=16.0,
        y=0.0,
        z=0.0,
        width=568.0,
        height=16.0,
        depth=depth,
        uid="s4-bottom",
        rebuild=False,
    )
    blk = Block(name="Корпус", uid="s4-blk")
    blk.add_panel(side)
    blk.add_panel(bottom)
    return blk, side, bottom


def test_clamp_joint_slot_position_respects_edges_and_siblings() -> None:
    """clamp_joint_slot_position удерживает слот в пределах краёв и не даёт наехать на соседний крепёж."""
    _blk, side, bottom = _make_side_bottom_block(depth=500.0)
    joint = find_joint(side, bottom)
    assert joint is not None

    dia = 7.0
    margin = single_joint_edge_margin(diameter=dia)
    t_low, pt_low = clamp_joint_slot_position(joint, joint.t_min - 100.0, diameter=dia)
    assert abs(t_low - (joint.t_min + margin)) < 1e-6

    t_high, pt_high = clamp_joint_slot_position(joint, joint.t_max + 100.0, diameter=dia)
    assert abs(t_high - (joint.t_max - margin)) < 1e-6

    # Поперечная координата строго в середине стыка (s_mid = 8 мм по Y)
    mid_s = 0.5 * (float(joint.s_min) + float(joint.s_max))
    for pt in (pt_low, pt_high):
        s_val = float(np.dot(pt - np.asarray(joint.origin, dtype=float), np.asarray(joint.slide_dir2, dtype=float)))
        assert abs(s_val - mid_s) < 1e-6

    # При наведении прямо в координату соседнего крепежа (t=200, min_sep=10) слот отходит на >= 10 мм
    t_guarded, _ = clamp_joint_slot_position(
        joint,
        202.0,
        diameter=dia,
        other_slots=[(200.0, 10.0)],
        fallback_t=100.0,
    )
    assert abs(t_guarded - 200.0) >= 10.0 - 1e-6


def test_scheme_joint_independent_drag_main_and_aux_with_undo_and_save(tmp_path: Path) -> None:
    """Сквозная проверка перетаскивания main и aux крепежа в схеме стыка + Undo/Redo + .b3d."""
    blk, side, bottom = _make_side_bottom_block(depth=560.0)
    bind_scene_blocks([blk])
    joint = find_joint(side, bottom)
    assert joint is not None

    lib = default_joint_scheme_library()
    base_scheme = lib.get_scheme("sch_conf_16_sym50")
    assert base_scheme is not None
    scheme = base_scheme.clone(new_id=False)
    assert scheme.main_fastener is not None
    scheme.aux_fastener = scheme.main_fastener.clone()
    scheme.aux_offset_mm = 32.0
    assert scheme.aux_fastener is not None

    jr = JointRecord.from_scheme(scheme, side.uid, bottom.uid)
    blk.add_joint(jr, apply=True)

    initial_placements = compute_joint_record_placements(joint, jr)
    by_slot = {str(pl["slot_key"]): float(pl["t"]) for pl in initial_placements}
    assert "main:1" in by_slot
    assert "main:2" in by_slot
    aux_keys = [k for k in by_slot if k.startswith("aux:")]
    assert len(aux_keys) >= 2
    target_aux = aux_keys[-1]

    # 1. Ищем 3D-отверстие для main:1 через pick_hole_at_ray и проверяем подсказку drag
    main1_pl = next(pl for pl in initial_placements if pl["slot_key"] == "main:1")
    main1_pt = np.asarray(main1_pl["point"], dtype=float)
    hit = pick_hole_at_ray(
        [blk],
        main1_pt + np.array([0.0, 200.0, 0.0]),
        np.array([0.0, -1.0, 0.0]),
    )
    assert hit is not None
    assert hit.kind == "joint"
    assert hit.owner_uid == jr.uid
    hint = describe_hole_hit(hit, include_hint=True, blocks=[blk])
    assert "ЛКМ-тянуть" in hint

    found = find_joint_placement_for_hole(joint, jr, hit.panel, hit.hole)
    assert found is not None
    assert found["slot_key"] == "main:1"

    # 2. Симулируем перетаскивание main:1 лучом к t = t_min + 140 мм и коммитим через EditJointCommand
    undo = UndoStack()
    desired_pt = np.asarray(joint.origin, dtype=float) + (float(joint.t_min) + 140.0) * np.asarray(
        joint.slide_dir, dtype=float
    )
    raw_t, _ = project_ray_on_joint_axis(
        joint,
        desired_pt + np.array([0.0, 300.0, 0.0]),
        np.array([0.0, -1.0, 0.0]),
        diameter=float(found["diameter"]),
    )
    other_slots = [
        (float(pl["t"]), 0.5 * (float(found["diameter"]) + float(pl["diameter"])) + 2.0)
        for pl in initial_placements
        if pl["slot_key"] != "main:1"
    ]
    clamped_t, _ = clamp_joint_slot_position(
        joint,
        raw_t,
        diameter=float(found["diameter"]),
        other_slots=other_slots,
        fallback_t=float(found["t"]),
    )
    old_state = jr.to_dict()
    new_state = update_joint_fastener_slot_state(jr, joint, "main:1", clamped_t)
    undo.push(EditJointCommand(blk, jr.uid, old_state, new_state, "Перемещение крепежа по стыку"), execute=True)

    cur_jr = blk.joints[0]
    after_main = {str(pl["slot_key"]): float(pl["t"]) for pl in compute_joint_record_placements(joint, cur_jr)}
    assert abs(after_main["main:1"] - (float(joint.t_min) + 140.0)) < 0.05
    # Все остальные крепежи (включая aux!) НЕ сдвинулись
    for k, old_t in by_slot.items():
        if k != "main:1":
            assert abs(after_main[k] - old_t) < 1e-4, f"Слот {k} сдвинулся при перетаскивании main:1"

    # 3. Теперь независимо перетаскиваем дополнительный крепёж (target_aux) к t = t_min + 330 мм
    old_state2 = cur_jr.to_dict()
    new_state2 = update_joint_fastener_slot_state(cur_jr, joint, target_aux, float(joint.t_min) + 330.0)
    undo.push(EditJointCommand(blk, cur_jr.uid, old_state2, new_state2, "Перемещение крепежа по стыку"), execute=True)

    cur_jr2 = blk.joints[0]
    after_aux = {str(pl["slot_key"]): float(pl["t"]) for pl in compute_joint_record_placements(joint, cur_jr2)}
    assert abs(after_aux["main:1"] - (float(joint.t_min) + 140.0)) < 0.05
    assert abs(after_aux[target_aux] - (float(joint.t_min) + 330.0)) < 0.05
    for k, old_t in by_slot.items():
        if k not in ("main:1", target_aux):
            assert abs(after_aux[k] - old_t) < 1e-4

    # 4. get_joint_fastener_items возвращает обновлённые мировые координаты для свойств дочернего элемента
    items = get_joint_fastener_items(cur_jr2, [blk])
    item_aux = next(it for it in items if it.get("slot_key") == target_aux)
    assert abs(float(item_aux["point"][2]) - 330.0) < 0.05

    # 5. Сохранение и загрузка .b3d сохраняет оба независимых смещения
    proj_path = tmp_path / "stage4_drag.b3d"
    save_project(str(proj_path), [blk])
    loaded = load_project(str(proj_path))
    assert len(loaded.blocks) == 1
    l_blk = loaded.blocks[0]
    l_jr = l_blk.joints[0]
    l_joint = find_joint(l_blk.panels[0], l_blk.panels[1])
    assert l_joint is not None
    loaded_pos = {str(pl["slot_key"]): float(pl["t"]) for pl in compute_joint_record_placements(l_joint, l_jr)}
    assert abs(loaded_pos["main:1"] - (float(l_joint.t_min) + 140.0)) < 0.05
    assert abs(loaded_pos[target_aux] - (float(l_joint.t_min) + 330.0)) < 0.05

    # 6. Undo откатывает перемещения (с защитой от слияния — тестируем undo до исходного состояния)
    while undo.can_undo():
        undo.undo()
    restored = {str(pl["slot_key"]): float(pl["t"]) for pl in compute_joint_record_placements(joint, blk.joints[0])}
    for k, old_t in by_slot.items():
        assert abs(restored[k] - old_t) < 1e-4

    while undo.can_redo():
        undo.redo()
    redone = {str(pl["slot_key"]): float(pl["t"]) for pl in compute_joint_record_placements(joint, blk.joints[0])}
    assert abs(redone["main:1"] - (float(joint.t_min) + 140.0)) < 0.05
    assert abs(redone[target_aux] - (float(joint.t_min) + 330.0)) < 0.05


def test_legacy_array_joint_independent_slot_drag() -> None:
    """В обычном стыке-массиве (confirmat_3) можно перетащить один крепёж независимо от остальных."""
    blk, side, bottom = _make_side_bottom_block(depth=500.0)
    bind_scene_blocks([blk])
    joint = find_joint(side, bottom)
    assert joint is not None

    jr = JointRecord(panel_a_uid=side.uid, panel_b_uid=bottom.uid, preset_id="confirmat_3")
    blk.add_joint(jr, apply=True)

    before = {str(pl["slot_key"]): float(pl["t"]) for pl in compute_joint_record_placements(joint, jr)}
    assert set(before.keys()) == {"main:1", "main:2", "main:3"}

    new_state = update_joint_fastener_slot_state(jr, joint, "main:2", float(joint.t_min) + 210.0)
    undo = UndoStack()
    undo.push(EditJointCommand(blk, jr.uid, jr.to_dict(), new_state, "Перемещение крепежа по стыку"), execute=True)

    after = {str(pl["slot_key"]): float(pl["t"]) for pl in compute_joint_record_placements(joint, blk.joints[0])}
    assert abs(after["main:2"] - (float(joint.t_min) + 210.0)) < 0.05
    assert abs(after["main:1"] - before["main:1"]) < 1e-4
    assert abs(after["main:3"] - before["main:3"]) < 1e-4


def test_cross_block_joint_fastener_drag_and_undo() -> None:
    """Межблочный стык: отверстие находится на панели из другого блока, перетаскивание и Undo работают."""
    side = Panel(
        name="Бок",
        x=0.0,
        y=0.0,
        z=0.0,
        width=16.0,
        height=720.0,
        depth=500.0,
        uid="xb-side",
        rebuild=False,
    )
    bottom = Panel(
        name="Дно",
        x=16.0,
        y=0.0,
        z=0.0,
        width=568.0,
        height=16.0,
        depth=500.0,
        uid="xb-bottom",
        rebuild=False,
    )
    b1 = Block(name="Блок 1", uid="xb-b1")
    b1.add_panel(side)
    b2 = Block(name="Блок 2", uid="xb-b2")
    b2.add_panel(bottom)
    bind_scene_blocks([b1, b2])

    lib = default_joint_scheme_library()
    sch = lib.get_scheme("sch_conf_16_sym50")
    assert sch is not None
    jr = JointRecord.from_scheme(sch, side.uid, bottom.uid)
    b1.joints.append(jr)
    apply_joints_in_blocks([b1, b2], rebuild_geometry=False)

    assert len(bottom.holes) == 2
    p0, p1, _ = hole_world_segment(bottom, bottom.holes[0])
    mid = 0.5 * (p0 + p1)
    hit = pick_hole_at_ray([b1, b2], mid + np.array([0.0, 200.0, 0.0]), np.array([0.0, -1.0, 0.0]))
    assert hit is not None
    assert hit.block is b2
    assert hit.owner_uid == jr.uid

    joint = find_joint(side, bottom)
    assert joint is not None
    pl = find_joint_placement_for_hole(joint, jr, hit.panel, hit.hole)
    assert pl is not None
    slot_key = str(pl["slot_key"])

    new_state = update_joint_fastener_slot_state(jr, joint, slot_key, float(joint.t_min) + 180.0)
    undo = UndoStack()
    undo.push(EditJointCommand(b1, jr.uid, jr.to_dict(), new_state, "Перемещение крепежа по стыку"), execute=True)

    # Проверяем, что отверстия на обеих панелях из разных блоков обновились
    bottom_zs = sorted(float(h[2]) for h in bottom.holes)
    assert any(abs(z - 180.0) < 0.1 for z in bottom_zs)

    undo.undo()
    bottom_zs_back = sorted(float(h[2]) for h in bottom.holes)
    assert all(abs(z - 180.0) > 10.0 for z in bottom_zs_back)


def test_viewport_stage4_drag_wiring_ast() -> None:
    """AST-проверка подключения независимого перетаскивания крепежа стыка в Viewport3D."""
    vp_files = [ROOT / "ui" / "viewport.py"] + sorted((ROOT / "ui" / "viewport_core").glob("*.py"))
    vp_src = "\n".join(f.read_text(encoding="utf-8") for f in vp_files)
    fn_names: set[str] = set()
    for vf in vp_files:
        tree = ast.parse(vf.read_text(encoding="utf-8"), filename=str(vf))
        fn_names.update(n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef))

    assert "_find_draggable_joint_fastener" in fn_names
    assert "_find_draggable_single_joint" in fn_names
    assert "_draw_joint_drag_preview" in fn_names

    for symbol in (
        "find_joint_placement_for_hole",
        "clamp_joint_slot_position",
        "update_joint_fastener_slot_state",
        "OpenHandCursor",
        "ClosedHandCursor",
        "EditJointCommand",
        "Key_Escape",
    ):
        assert symbol in vp_src, f"ui/viewport* missing {symbol}"
