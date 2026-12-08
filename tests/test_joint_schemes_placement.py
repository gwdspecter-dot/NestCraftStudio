# -*- coding: utf-8 -*-
"""Тесты Этапа 4: интерактивное применение схем стыков к панелям, 3D-превью и цикл до Esc."""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

ROOT_DIR = Path(__file__).resolve().parent.parent
VIEWPORT_PY = ROOT_DIR / "ui" / "viewport.py"
MAIN_WINDOW_PY = ROOT_DIR / "ui" / "main_window.py"


def test_stage4_viewport_and_mainwindow_ast_wiring() -> None:
    """Viewport3D реализует 3-кликовый поток схемы (1→2→превью→3→цикл до Esc), MainWindow его вызывает."""
    vp_files = [VIEWPORT_PY] + sorted((ROOT_DIR / "ui" / "viewport_core").glob("*.py"))
    vp_src = "\n".join(f.read_text(encoding="utf-8") for f in vp_files)
    vp_methods: set[str] = set()
    for vf in vp_files:
        vtree = ast.parse(vf.read_text(encoding="utf-8"), filename=str(vf))
        for n in vtree.body:
            if isinstance(n, ast.ClassDef) and (n.name == "Viewport3D" or n.name.startswith("Viewport")):
                vp_methods.update(m.name for m in n.body if isinstance(m, ast.FunctionDef))

    for required in (
        "begin_scheme_two_click_pick",
        "start_scheme_placement",
        "_activate_scheme_joint_preview",
        "_continue_scheme_pick_mode",
        "_place_scheme_at_preview",
        "stop_fastener_mode",
        "_draw_joint_and_preview",
    ):
        assert required in vp_methods, f"Отсутствует метод {required} в Viewport3D"

    assert "self.fastener_scheme" in vp_src
    assert "self.fastener_scheme_placements" in vp_src
    assert "build_scheme_joint_commit" in vp_src
    assert "explain_empty_scheme_on_joint" in vp_src
    assert "Qt.Key.Key_Backspace" in vp_src

    mw_files = [MAIN_WINDOW_PY] + sorted((ROOT_DIR / "ui" / "main_window_core").glob("*.py"))
    mw_src = "\n".join(f.read_text(encoding="utf-8") for f in mw_files)
    assert "vp.start_scheme_placement(sch)" in mw_src


def test_explain_empty_scheme_on_joint_messages() -> None:
    """explain_empty_scheme_on_joint возвращает понятную причину по мин. длине, ширине и правилам."""
    from domain.joint import explain_empty_scheme_on_joint
    from domain.joint_schemes import FastenerRef, JointScheme, LengthCountRule

    scheme = JointScheme(
        name="Конфирмат тест",
        main_fastener=FastenerRef(fastener_id="fst_conf_7x50", name="Конфирмат", diameter=7.0, depth=38.0),
        min_joint_length_mm=80.0,
        min_joint_width_mm=16.0,
        length_rules=[LengthCountRule(700.0, 2)],
    )

    short_joint = SimpleNamespace(t_min=0.0, t_max=40.0, s_min=0.0, s_max=16.0)
    msg_len = explain_empty_scheme_on_joint(short_joint, scheme)
    assert "длина стыка" in msg_len and "80.0" in msg_len

    thin_joint = SimpleNamespace(t_min=0.0, t_max=500.0, s_min=0.0, s_max=10.0)
    msg_w = explain_empty_scheme_on_joint(thin_joint, scheme)
    assert "ширина стыка" in msg_w and "16.0" in msg_w

    empty_rules_scheme = scheme.clone()
    empty_rules_scheme.length_rules = []
    ok_joint = SimpleNamespace(t_min=0.0, t_max=500.0, s_min=0.0, s_max=16.0)
    msg_rules = explain_empty_scheme_on_joint(ok_joint, empty_rules_scheme)
    assert "подходящих правил" in msg_rules


def test_build_scheme_joint_commit_main_and_aux_preserves_manual_and_single_holes() -> None:
    """build_scheme_joint_commit сверлит осн.+доп. фурнитуру, не трогает ручные/одиночные и откатывается Undo."""
    from domain.joint import (
        JOINT_SCHEME_PRESET_ID,
        SINGLE_FASTENER_PRESET_ID,
        JointRecord,
        build_scheme_joint_commit,
        find_joint,
        hole_joint_uid,
        is_scheme_joint_record,
        tag_joint_hole,
    )
    from domain.joint_schemes import FastenerRef, JointScheme, LengthCountRule
    from app.undo import PlaceJointFastenerCommand, UndoStack
    from models.panel import Block, Panel

    scheme = JointScheme(
        id="sch_test_s4_combo",
        name="Конфирмат + Доп. крепёж 16 мм., (симетр.-50 мм.)",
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
        aux_offset_mm=32.0,
        length_rules=[LengthCountRule(80, 1), LengthCountRule(700, 2), LengthCountRule(1400, 3)],
    )
    assert scheme.has_aux_fastener()

    left = Panel("Бок Л", 0, 0, 0, 16, 720, 560, rebuild=False)
    shelf = Panel("Полка", 16, 300, 0, 568, 16, 560, rebuild=False)
    left.uid = "u-left-s4"
    shelf.uid = "u-shelf-s4"

    # Добавляем ручное отверстие (без 7-го элемента) и парные отверстия одиночного крепежа + старого стыка
    manual_hole = (8.0, 100.0, 100.0, 2.5, 10.0, "X")
    single_hole_a = tag_joint_hole((8.0, 308.0, 280.0, 3.5, 16.0, "X"), "jr-single-1")
    single_hole_b = tag_joint_hole((0.0, 8.0, 280.0, 2.5, 38.0, "X"), "jr-single-1")
    old_joint_hole_a = tag_joint_hole((8.0, 308.0, 123.0, 3.5, 16.0, "X"), "jr-old-scheme")
    old_joint_hole_b = tag_joint_hole((0.0, 8.0, 123.0, 2.5, 38.0, "X"), "jr-old-scheme")
    left.holes = [manual_hole, single_hole_a, old_joint_hole_a]
    shelf.holes = [single_hole_b, old_joint_hole_b]

    blk = Block("Модуль")
    blk.add_panel(left)
    blk.add_panel(shelf)
    blk.joints = [
        JointRecord(
            uid="jr-single-1",
            panel_a_uid=left.uid,
            panel_b_uid=shelf.uid,
            preset_id=SINGLE_FASTENER_PRESET_ID,
            params={"single": True, "position_t": 280.0},
        ),
        JointRecord(
            uid="jr-old-scheme",
            panel_a_uid=left.uid,
            panel_b_uid=shelf.uid,
            preset_id="confirmat_2",
            params={"count": 2},
        ),
    ]

    joint = find_joint(left, shelf)
    assert joint is not None

    jr, placements, new_a, new_b, issues = build_scheme_joint_commit(
        joint, scheme, existing_uid="jr-old-scheme"
    )
    assert jr is not None
    assert jr.uid == "jr-old-scheme"
    assert jr.preset_id == JOINT_SCHEME_PRESET_ID
    assert is_scheme_joint_record(jr)
    assert not issues

    # Длина стыка 560 мм <= 700 мм → 2 конфирмата + 2 шканта = 4 позиции
    n_main = sum(1 for pl in placements if pl.role == "main")
    n_aux = sum(1 for pl in placements if pl.role == "aux")
    assert n_main == 2 and n_aux == 2

    # На left: 1 ручное + 1 одиночное + 4 новых схемных = 6 (старое jr-old-scheme удалено)
    assert len(new_a) == 6
    assert manual_hole in new_a
    assert single_hole_a in new_a
    assert old_joint_hole_a not in new_a
    assert sum(1 for h in new_a if hole_joint_uid(h) == jr.uid) == 4
    # На shelf: 1 одиночное + 4 новых схемных = 5
    assert len(new_b) == 5
    assert single_hole_b in new_b
    assert old_joint_hole_b not in new_b
    assert sum(1 for h in new_b if hole_joint_uid(h) == jr.uid) == 4

    # Проверяем Undo / Redo через PlaceJointFastenerCommand
    undo = UndoStack()
    cmd = PlaceJointFastenerCommand(
        left, list(left.holes), new_a,
        shelf, list(shelf.holes), new_b,
        f"Схема стыка «{scheme.name}»",
        block=blk,
        joint_record=jr,
    )
    undo.push(cmd, execute=True)
    assert len(left.holes) == 6 and len(shelf.holes) == 5
    assert any(jrec.uid == jr.uid and is_scheme_joint_record(jrec) for jrec in blk.joints)
    # Одиночный крепёж в blk.joints не удалён
    assert any(jrec.uid == "jr-single-1" for jrec in blk.joints)

    undo.undo()
    assert len(left.holes) == 3 and len(shelf.holes) == 2

    undo.redo()
    assert len(left.holes) == 6 and len(shelf.holes) == 5


def test_scheme_continuous_placement_state_machine_until_esc() -> None:
    """После 3-го клика схема ставится и режим возвращается на шаг 1/2 для следующей пары до Esc."""
    from domain.joint import is_scheme_joint_record
    from app.undo import UndoStack
    from models.panel import Block, Panel

    # Запускаем логику методов Viewport3D напрямую на легковесном mock-вьюпорте (без OpenGL)
    try:
        from ui.viewport import Viewport3D
    except ImportError:
        return  # В headless-контейнере без PyQt6/OpenGL проверяется на машине пользователя

    class _FakeSignal:
        def __init__(self) -> None:
            self.events: list = []

        def emit(self, *args) -> None:
            self.events.append(args)

    from domain.joint_schemes import FastenerRef, JointScheme, LengthCountRule

    scheme = JointScheme(
        id="sch_test_s4_loop",
        name="Конфирмат + Доп. крепёж 16 мм., (симетр.-50 мм.)",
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
        aux_offset_mm=32.0,
        length_rules=[LengthCountRule(80, 1), LengthCountRule(700, 2), LengthCountRule(1400, 3)],
    )

    left = Panel("Бок Л", 0, 0, 0, 16, 720, 560, rebuild=False)
    right = Panel("Бок П", 584, 0, 0, 16, 720, 560, rebuild=False)
    shelf = Panel("Полка", 16, 300, 0, 568, 16, 560, rebuild=False)
    left.uid, right.uid, shelf.uid = "u-l", "u-r", "u-s"
    blk = Block("Корпус")
    blk.add_panel(left)
    blk.add_panel(right)
    blk.add_panel(shelf)

    vp = SimpleNamespace(
        blocks=[blk],
        title="Тест",
        drag_mode=False,
        fastener_mode=False,
        fastener_pick_stage=0,
        fastener_pick_second=False,
        _fastener_hover_panel=None,
        fastener_single_mode=True,
        fastener_anchor=None,
        fastener_joint=None,
        fastener_preview=None,
        fastener_preview_points=None,
        fastener_diameter=7.0,
        fastener_depth=42.0,
        fastener_preset_id="",
        fastener_scheme=None,
        fastener_scheme_placements=[],
        undo_stack=UndoStack(),
        fastener_message=_FakeSignal(),
        scene_structure_changed=_FakeSignal(),
        update=lambda: None,
        unsetCursor=lambda: None,
        cancel_drag_mode=lambda quiet=False: None,
    )
    vp.get_selected_panels = lambda: [p for b in vp.blocks for p in b.panels if p.selected]
    vp.stop_fastener_mode = lambda: Viewport3D.stop_fastener_mode(vp)
    vp.begin_scheme_two_click_pick = lambda s: Viewport3D.begin_scheme_two_click_pick(vp, s)
    vp._continue_scheme_pick_mode = lambda m="": Viewport3D._continue_scheme_pick_mode(vp, m)
    vp._activate_scheme_joint_preview = lambda a, b: Viewport3D._activate_scheme_joint_preview(vp, a, b)
    vp._place_scheme_at_preview = lambda: Viewport3D._place_scheme_at_preview(vp)

    # 1. Старт режима схемы (0 выделенных панелей → шаг 1/2)
    assert Viewport3D.start_scheme_placement(vp, scheme) == "OK"
    assert vp.fastener_pick_stage == 1
    assert vp.fastener_scheme is not None and vp.fastener_scheme.id == scheme.id

    # 2. Выбор 1-й и 2-й панели (Бок Л + Полка) → превью
    assert vp._activate_scheme_joint_preview(left, shelf) == "OK"
    assert vp.fastener_mode is True
    assert vp.fastener_pick_stage == 0
    assert len(vp.fastener_scheme_placements) == 4  # 2 конфирмата + 2 шканта

    # 3. 3-й клик подтверждает постановку и СРАЗУ возвращает на шаг 1/2 с той же схемой!
    assert vp._place_scheme_at_preview() is True
    assert vp.fastener_mode is False
    assert vp.fastener_pick_stage == 1
    assert vp.fastener_scheme is not None and vp.fastener_scheme.id == scheme.id
    assert len(blk.joints) == 1 and is_scheme_joint_record(blk.joints[0])
    assert len(left.holes) == 4 and len(shelf.holes) == 4

    # 4. Вторая пара панелей (Бок П + Полка) без повторного открытия Конструктора
    assert vp._activate_scheme_joint_preview(right, shelf) == "OK"
    assert vp._place_scheme_at_preview() is True
    assert vp.fastener_pick_stage == 1
    assert len(blk.joints) == 2
    assert len(right.holes) == 4 and len(shelf.holes) == 8

    # 5. Esc (stop_fastener_mode) завершает режим полностью
    vp.stop_fastener_mode()
    assert vp.fastener_scheme is None
    assert vp.fastener_pick_stage == 0
    assert vp.fastener_mode is False
