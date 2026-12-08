"""Модульные тесты одиночного крепежа по стыку (Этап 1)."""

from __future__ import annotations

import ast
from pathlib import Path

import numpy as np

from domain.hole_nav import HoleHit, describe_hole_hit
from domain.joint import (
    FASTENER_PRESET_ORDER,
    FASTENER_PRESETS,
    SINGLE_FASTENER_PRESET_ID,
    JointRecord,
    apply_joints,
    compute_joint_record_points,
    find_joint,
    get_single_fastener_info,
    make_joint_holes,
    project_point_on_joint_axis,
    project_ray_on_joint_axis,
    single_joint_edge_margin,
    tag_joint_hole,
    update_single_joint_position_state,
)
from infra.project_io import load_project, save_project
from app.undo import EditJointCommand, PlaceJointFastenerCommand, UndoStack
from models.panel import Block, Panel
from ui.panels.joints_panel import JointsPanelWidget


def _make_side_bottom_block(depth: float = 500.0) -> tuple[Block, Panel, Panel]:
    """Создаёт блок с касающимися боковиной и дном вдоль оси Z длиной ``depth`` мм."""
    block = Block("Корпус")
    side = Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, depth, rebuild=False)
    bottom = Panel("Дно", 16.0, 0.0, 0.0, 568.0, 16.0, depth, rebuild=False)
    block.add_panel(side)
    block.add_panel(bottom)
    return block, side, bottom


def test_single_fastener_preset_and_centerline_point():
    """Пресет одиночного крепежа ставит 1 точку строго в середине ширины стыка (mid_s)."""
    assert SINGLE_FASTENER_PRESET_ID in FASTENER_PRESETS
    assert FASTENER_PRESET_ORDER[0] == SINGLE_FASTENER_PRESET_ID

    _block, side, bottom = _make_side_bottom_block(depth=500.0)
    joint = find_joint(side, bottom)
    assert joint is not None

    jr = JointRecord(
        panel_a_uid=side.uid,
        panel_b_uid=bottom.uid,
        preset_id=SINGLE_FASTENER_PRESET_ID,
        params={"position_t": 120.0, "diameter": 7.0, "depth": 42.0},
    )
    assert jr.count == 1
    assert jr.pitch is None
    assert jr.params.get("single") is True

    pts = compute_joint_record_points(joint, jr)
    assert len(pts) == 1
    pt = pts[0]
    rel = pt - joint.origin
    t_val = float(np.dot(rel, joint.slide_dir))
    s_val = float(np.dot(rel, joint.slide_dir2))
    mid_s = 0.5 * (float(joint.s_min) + float(joint.s_max))
    assert abs((t_val - float(joint.t_min)) - 120.0) < 1e-6
    assert abs(s_val - mid_s) < 1e-6


def test_project_point_and_ray_lock_transverse_center_and_clamp():
    """Проекция точки и луча всегда фиксирует поперечную координату в центре стыка и зажимает по краям."""
    _block, side, bottom = _make_side_bottom_block(depth=400.0)
    joint = find_joint(side, bottom)
    assert joint is not None

    mid_s = 0.5 * (float(joint.s_min) + float(joint.s_max))
    margin = single_joint_edge_margin(7.0)

    # Сильно смещённая поперёк стыка точка — поперечная координата всё равно фиксируется в mid_s
    off_center = (
        joint.origin
        + (float(joint.t_min) + 185.0) * joint.slide_dir
        + (mid_s + 250.0) * joint.slide_dir2
        + 80.0 * joint.drill_dir
    )
    t_pt, pt = project_point_on_joint_axis(joint, off_center, diameter=7.0)
    rel = pt - joint.origin
    assert abs((t_pt - float(joint.t_min)) - 185.0) < 1e-6
    assert abs(float(np.dot(rel, joint.slide_dir2)) - mid_s) < 1e-6

    # Выход за край зажимается с отступом margin
    beyond_start = joint.origin + (float(joint.t_min) - 100.0) * joint.slide_dir
    t_clamped, _ = project_point_on_joint_axis(joint, beyond_start, diameter=7.0)
    assert abs(t_clamped - (float(joint.t_min) + margin)) < 1e-6

    # Луч под углом к оси стыка находит ближайшую точку на центральной линии стыка
    target_pt = joint.origin + (float(joint.t_min) + 260.0) * joint.slide_dir + mid_s * joint.slide_dir2
    ray_origin = target_pt + np.array([300.0, 200.0, -50.0], dtype=float)
    ray_dir = target_pt - ray_origin
    t_ray, pt_ray = project_ray_on_joint_axis(joint, ray_origin, ray_dir, diameter=7.0)
    rel_ray = pt_ray - joint.origin
    assert abs((t_ray - float(joint.t_min)) - 260.0) < 1e-4
    assert abs(float(np.dot(rel_ray, joint.slide_dir2)) - mid_s) < 1e-6

    # Луч почти параллельный оси стыка (fallback на плоскость стыка) не падает и держит mid_s
    par_origin = target_pt - 200.0 * joint.slide_dir + 50.0 * joint.drill_dir
    par_dir = joint.slide_dir - 0.1 * joint.drill_dir
    t_par, pt_par = project_ray_on_joint_axis(joint, par_origin, par_dir, diameter=7.0)
    rel_par = pt_par - joint.origin
    assert float(joint.t_min) + margin - 1e-6 <= t_par <= float(joint.t_max) - margin + 1e-6
    assert abs(float(np.dot(rel_par, joint.slide_dir2)) - mid_s) < 1e-6


def test_multiple_single_fasteners_on_same_joint_with_undo_and_manual_holes():
    """На одном стыке можно поставить несколько одиночных крепежей без перезаписи и потери ручных отверстий."""
    block, side, bottom = _make_side_bottom_block(depth=500.0)
    joint = find_joint(side, bottom)
    assert joint is not None

    manual_hole = (0.0, 300.0, 100.0, 2.5, 12.0, "X")
    side.holes.append(manual_hole)

    stack = UndoStack()
    positions = [60.0, 250.0, 440.0]
    for pos in positions:
        jr = JointRecord(
            panel_a_uid=side.uid,
            panel_b_uid=bottom.uid,
            preset_id=SINGLE_FASTENER_PRESET_ID,
            params={"single": True, "position_t": pos, "diameter": 7.0, "depth": 42.0},
        )
        pt = compute_joint_record_points(joint, jr)[0]
        ha, hb = make_joint_holes(joint, pt, 7.0, 42.0)
        holes_a_new = list(side.holes) + [tag_joint_hole(ha, jr.uid)]
        holes_b_new = list(bottom.holes) + [tag_joint_hole(hb, jr.uid)]
        cmd = PlaceJointFastenerCommand(
            side,
            list(side.holes),
            holes_a_new,
            bottom,
            list(bottom.holes),
            holes_b_new,
            f"Одиночный крепёж ({pos:.0f} мм)",
            block=block,
            joint_record=jr,
        )
        stack.push(cmd, execute=True)

    assert len(block.joints) == 3
    assert len(side.holes) == 4  # 1 ручное + 3 одиночных
    assert len(bottom.holes) == 3
    assert side.get_manual_holes() == [manual_hole]
    zs = sorted(round(float(h[2]), 2) for h in bottom.holes)
    assert zs == [60.0, 250.0, 440.0]

    # Undo снимает только 3-й одиночный крепёж
    stack.undo()
    assert len(block.joints) == 2
    assert len(bottom.holes) == 2
    assert sorted(round(float(h[2]), 2) for h in bottom.holes) == [60.0, 250.0]
    assert side.get_manual_holes() == [manual_hole]

    # Redo возвращает 3-й крепёж
    stack.redo()
    assert len(block.joints) == 3
    assert sorted(round(float(h[2]), 2) for h in bottom.holes) == [60.0, 250.0, 440.0]


def test_drag_single_fastener_along_joint_with_undo_redo():
    """Перемещение одного одиночного крепежа вдоль стыка обновляет только его и обратимо через Undo/Redo."""
    block, side, bottom = _make_side_bottom_block(depth=500.0)
    joint = find_joint(side, bottom)
    assert joint is not None

    jr1 = JointRecord(
        panel_a_uid=side.uid,
        panel_b_uid=bottom.uid,
        preset_id=SINGLE_FASTENER_PRESET_ID,
        params={"single": True, "position_t": 80.0, "diameter": 7.0, "depth": 42.0},
    )
    jr2 = JointRecord(
        panel_a_uid=side.uid,
        panel_b_uid=bottom.uid,
        preset_id=SINGLE_FASTENER_PRESET_ID,
        params={"single": True, "position_t": 400.0, "diameter": 7.0, "depth": 42.0},
    )
    block.add_joint(jr1, apply=False)
    block.add_joint(jr2, apply=True)

    assert sorted(round(float(h[2]), 2) for h in bottom.holes) == [80.0, 400.0]

    old_state = jr1.to_dict()
    new_t = float(joint.t_min) + 215.0
    new_state = update_single_joint_position_state(jr1, joint, new_t)

    stack = UndoStack()
    stack.push(
        EditJointCommand(block, jr1.uid, old_state, new_state, "Перемещение крепежа по стыку"),
        execute=True,
    )

    assert sorted(round(float(h[2]), 2) for h in bottom.holes) == [215.0, 400.0]
    assert sorted(round(float(h[2]), 2) for h in side.holes) == [215.0, 400.0]
    # Поперечная координата (Y для дна толщиной 16 мм -> центр 8 мм) остаётся строго посередине
    for h in bottom.holes:
        assert abs(float(h[1]) - 8.0) < 1e-6

    stack.undo()
    assert sorted(round(float(h[2]), 2) for h in bottom.holes) == [80.0, 400.0]

    stack.redo()
    assert sorted(round(float(h[2]), 2) for h in bottom.holes) == [215.0, 400.0]


def test_single_fastener_save_load_roundtrip_and_resize_clamp(tmp_path: Path):
    """Сохранение и загрузка .b3d сохраняют одиночные крепежи, а уменьшение панели безопасно зажимает их."""
    block, side, bottom = _make_side_bottom_block(depth=500.0)
    jr = JointRecord(
        panel_a_uid=side.uid,
        panel_b_uid=bottom.uid,
        preset_id=SINGLE_FASTENER_PRESET_ID,
        params={"single": True, "position_t": 420.0, "diameter": 7.0, "depth": 42.0},
    )
    block.add_joint(jr, apply=True)

    proj_file = tmp_path / "single_fastener.b3d"
    save_project(proj_file, [block], project_name="single_fastener")
    loaded = load_project(proj_file)

    assert len(loaded.blocks) == 1
    lb = loaded.blocks[0]
    assert len(lb.joints) == 1
    loaded_jr = lb.joints[0]
    assert loaded_jr.preset_id == SINGLE_FASTENER_PRESET_ID
    assert loaded_jr.params.get("single") is True
    assert abs(float(loaded_jr.params.get("position_t")) - 420.0) < 1e-6

    loaded_bottom = [p for p in lb.panels if p.name == "Дно"][0]
    loaded_side = [p for p in lb.panels if p.name == "Боковина"][0]
    assert len(loaded_bottom.holes) == 1
    assert abs(float(loaded_bottom.holes[0][2]) - 420.0) < 1e-4

    # Уменьшаем глубину обеих панелей до 300 мм -> отверстие безопасно зажимается внутри [margin, 300 - margin]
    loaded_side.depth = 300.0
    loaded_bottom.depth = 300.0
    apply_joints(lb, rebuild_geometry=False)
    margin = single_joint_edge_margin(7.0)
    assert len(loaded_bottom.holes) == 1
    assert abs(float(loaded_bottom.holes[0][2]) - (300.0 - margin)) < 1e-4


def test_switch_preset_single_to_array_and_back():
    """Переключение пресета между одиночным и массивом корректно очищает и восстанавливает параметры."""
    _block, side, bottom = _make_side_bottom_block(depth=500.0)
    joint = find_joint(side, bottom)
    assert joint is not None

    jr = JointRecord(
        panel_a_uid=side.uid,
        panel_b_uid=bottom.uid,
        preset_id=SINGLE_FASTENER_PRESET_ID,
        params={"single": True, "position_t": 150.0},
    )
    assert len(compute_joint_record_points(joint, jr)) == 1

    assert jr.apply_preset("confirmat_3") is True
    assert "single" not in jr.params
    assert "position_t" not in jr.params
    assert len(compute_joint_record_points(joint, jr)) == 3

    assert jr.apply_preset(SINGLE_FASTENER_PRESET_ID) is True
    assert jr.params.get("single") is True
    assert len(compute_joint_record_points(joint, jr)) == 1


def test_joints_panel_format_and_hole_nav_drag_hint():
    """Панель «Стыки» и подсказка 3D-отверстия корректно оформляют одиночный крепёж."""
    block, side, bottom = _make_side_bottom_block(depth=500.0)
    jr = JointRecord(
        panel_a_uid=side.uid,
        panel_b_uid=bottom.uid,
        preset_id=SINGLE_FASTENER_PRESET_ID,
        params={"single": True, "position_t": 125.0, "custom_name": "Конфирмат 7×50"},
    )
    block.add_joint(jr, apply=True)

    txt = JointsPanelWidget._format_joint_item(block, jr)
    assert "Конфирмат 7×50" in txt
    assert "поз. 125 мм" in txt

    hit = HoleHit(
        block=block,
        panel=bottom,
        hole_index=0,
        hole=tuple(bottom.holes[0]),
        kind="joint",
        owner_uid=jr.uid,
        world_p0=(16.0, 8.0, 125.0),
        world_p1=(58.0, 8.0, 125.0),
        world_mid=(37.0, 8.0, 125.0),
        ray_t=100.0,
        screen_dist_px=1.0,
    )
    hint_txt = describe_hole_hit(hit, include_hint=True, blocks=[block])
    assert "ЛКМ-тянуть" in hint_txt
    assert not hint_txt.startswith("Стык:")
    assert "Конфирмат 7×50" in hint_txt


def test_single_fastener_info_and_excluded_from_joints_list():
    """Одиночный крепёж возвращает имя, артикул и мировые X/Y/Z и не попадает в список «Стыки»."""
    block, side, bottom = _make_side_bottom_block(depth=500.0)
    single_jr = JointRecord(
        panel_a_uid=side.uid,
        panel_b_uid=bottom.uid,
        preset_id=SINGLE_FASTENER_PRESET_ID,
        params={
            "single": True,
            "position_t": 140.0,
            "custom_name": "Конфирмат 7×50 мм, Zn",
            "article": "CONF-7x50",
        },
    )
    array_jr = JointRecord(
        panel_a_uid=side.uid,
        panel_b_uid=bottom.uid,
        preset_id="confirmat_3",
    )
    block.add_joint(single_jr, apply=False)
    block.add_joint(array_jr, apply=True)

    info = get_single_fastener_info(single_jr, [block])
    assert info["name"] == "Конфирмат 7×50 мм, Zn"
    assert info["article"] == "CONF-7x50"
    pt = info["point"]
    assert pt is not None
    assert abs(pt[0] - 16.0) < 1e-6
    assert abs(pt[1] - 8.0) < 1e-6
    assert abs(pt[2] - 140.0) < 1e-6

    panel = JointsPanelWidget()
    panel.load_joints([block])
    # В списке «Стыки» остаётся только многоточечный стык, одиночный крепёж туда не попадает
    assert panel.list_widget.count() == 1
    assert panel.current_joint_ref()[1] == array_jr.uid


def test_structure_and_properties_single_fastener_contract():
    """AST-контракт: StructureDock рисует одиночный крепёж листом, PropertiesDock показывает read-only поля."""
    root = Path(__file__).resolve().parent.parent
    struct_src = (root / "ui" / "panels" / "structure_panel.py").read_text(encoding="utf-8")
    props_files = [
        root / "ui" / "panels" / "properties_panel.py",
        root / "ui" / "panels" / "properties_joint_views.py",
    ]
    props_src = "\n".join(f.read_text(encoding="utf-8") for f in props_files)
    mw_files = [root / "ui" / "main_window.py"] + sorted((root / "ui" / "main_window_core").glob("*.py"))
    mw_src = "\n".join(f.read_text(encoding="utf-8") for f in mw_files)

    # Проверяем, что файлы корректно парсятся и содержат нужные сигналы/методы
    struct_tree = ast.parse(struct_src)

    assert '"single_fastener"' in struct_src
    assert "single_fastener_selected" in struct_src
    assert "joint_delete_requested" in struct_src

    props_methods: set[str] = set()
    for pf in props_files:
        ptree = ast.parse(pf.read_text(encoding="utf-8"), filename=str(pf))
        props_methods.update(n.name for n in ast.walk(ptree) if isinstance(n, ast.FunctionDef))
    assert "show_single_fastener_properties" in props_methods
    assert '"Имя"' in props_src
    assert '"Артикул"' in props_src
    assert '"Положение X, мм"' in props_src
    assert '"Положение Y, мм"' in props_src
    assert '"Положение Z, мм"' in props_src

    mw_methods: set[str] = set()
    for mf in mw_files:
        mtree = ast.parse(mf.read_text(encoding="utf-8"), filename=str(mf))
        mw_methods.update(n.name for n in ast.walk(mtree) if isinstance(n, ast.FunctionDef))
    assert "_on_structure_single_fastener_selected" in mw_methods
    assert "single_fastener_selected.connect" in mw_src
    assert struct_tree is not None

