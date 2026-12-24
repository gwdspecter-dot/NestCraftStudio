# -*- coding: utf-8 -*-
"""Тесты авторасстановки крепежа по стыкам выделенных панелей."""

from __future__ import annotations

import pytest

from app.undo import BatchPlaceJointsCommand, UndoStack
from domain.auto_fastener import (
    AutoFastenerSession,
    build_effective_scheme,
    find_auto_joint_candidates,
)
from domain.joint import JointRecord, apply_joints_in_blocks
from domain.joint_schemes import (
    FastenerRef,
    JointScheme,
    LengthCountRule,
    evaluate_scheme_fasteners,
)
from models.panel import Block, Panel, bind_scene_blocks


def _make_scheme(
    scheme_id: str,
    name: str,
    *,
    diameter: float = 7.0,
    depth: float = 42.0,
    edge_offset_mm: float = 50.0,
    step_multiple_mm: float = 0.0,
    count: int = 2,
) -> JointScheme:
    return JointScheme(
        id=scheme_id,
        name=name,
        scheme_type="symmetric",
        fix_edge_offset=True,
        edge_offset_mm=edge_offset_mm,
        step_multiple_mm=step_multiple_mm,
        main_fastener=FastenerRef(
            fastener_id=f"fst_{scheme_id}",
            name=name,
            diameter=diameter,
            depth=depth,
        ),
        length_rules=[LengthCountRule(max_length_mm=2000.0, count=count)],
    )


def _make_box_scene() -> tuple[list[Block], Panel, Panel, Panel, Panel]:
    """Короб: левая боковина, правая боковина, дно, крышка (4 стыка)."""
    left = Panel("Боковина левая", 0, 0, 0, 16, 720, 560)
    left.thickness_axis = 0
    right = Panel("Боковина правая", 584, 0, 0, 16, 720, 560)
    right.thickness_axis = 0
    bottom = Panel("Дно", 16, 0, 0, 568, 16, 560)
    bottom.thickness_axis = 1
    top = Panel("Крышка", 16, 704, 0, 568, 16, 560)
    top.thickness_axis = 1

    blk = Block("Корпус", is_root=True)
    blk.panels = [left, right, bottom, top]
    blocks = [blk]
    bind_scene_blocks(blocks)
    return blocks, left, right, bottom, top


def test_find_candidates_single_and_multi_panels_without_duplicates() -> None:
    blocks, left, right, bottom, top = _make_box_scene()

    # Одна боковина касается дна и крышки (2 стыка)
    cands_single = find_auto_joint_candidates([left], blocks)
    assert len(cands_single) == 2

    # Выделены левая боковина и дно:
    # (left-bottom), (left-top), (bottom-right) — 3 уникальных стыка, без дубля (left-bottom)
    cands_two = find_auto_joint_candidates([left, bottom], blocks)
    assert len(cands_two) == 3

    # Все 4 панели — ровно 4 стыка короба
    cands_all = find_auto_joint_candidates([left, right, bottom, top], blocks)
    assert len(cands_all) == 4


def test_find_candidates_skips_joints_with_existing_fastener() -> None:
    blocks, left, _right, bottom, _top = _make_box_scene()
    existing = JointRecord(
        panel_a_uid=left.uid,
        panel_b_uid=bottom.uid,
        preset_id="confirmat_3",
        fastener_id="fst_existing",
    )
    blocks[0].joints.append(existing)

    # У левой боковины стык с дном уже занят — должен найтись только стык с крышкой
    cands = find_auto_joint_candidates([left], blocks)
    assert len(cands) == 1
    pair = {cands[0].panel_a.uid, cands[0].panel_b.uid}
    assert bottom.uid not in pair


def test_install_sets_active_and_reactivates_disabled_for_second_scheme() -> None:
    blocks, left, _right, bottom, top = _make_box_scene()
    sch_confirmat = _make_scheme("sch_conf", "Конфирмат 7×50", diameter=7.0, edge_offset_mm=50.0, count=2)
    sch_minifix = _make_scheme("sch_mini", "Эксцентрик", diameter=8.0, edge_offset_mm=64.0, count=3)

    session = AutoFastenerSession([left], blocks, scheme=sch_confirmat)
    assert len(session.candidates) == 2

    # Временно отключаем второй стык
    c0, c1 = session.candidates[0], session.candidates[1]
    assert session.toggle_candidate(c1.uid) is c1
    assert c0.enabled is True
    assert c1.enabled is False

    # Нажимаем «Установить»: ставится только c0, а отключённый c1 становится активным!
    installed_1, _warns = session.apply_active_batch(reactivate_disabled=True)
    assert installed_1 == 1
    assert c0.installed is True
    assert c1.installed is False
    assert c1.enabled is True  # автоматически активирован для следующей схемы
    assert len(blocks[0].joints) == 1

    # Меняем схему на эксцентрик и нажимаем «Установить» повторно
    session.set_scheme(sch_minifix, sync_params_from_scheme=True)
    installed_2, _warns2 = session.apply_active_batch(reactivate_disabled=True)
    assert installed_2 == 1
    assert c1.installed is True
    assert len(blocks[0].joints) == 2
    assert len(session.committed_records) == 2

    # У обеих деталей (дна и крышки) появились отверстия
    assert len(bottom.holes) > 0
    assert len(top.holes) > 0


def test_finish_installs_only_active_and_supports_single_undo() -> None:
    blocks, left, _right, _bottom, _top = _make_box_scene()
    sch = _make_scheme("sch_conf", "Конфирмат", count=2)

    session = AutoFastenerSession([left], blocks, scheme=sch)
    c0, c1 = session.candidates[0], session.candidates[1]
    session.toggle_candidate(c1.uid)  # отключаем c1

    # «Закончить» ставит только активный c0, отключённый c1 НЕ ставится
    records, added_now, _warns = session.finish()
    assert added_now == 1
    assert len(records) == 1
    assert c0.installed is True
    assert c1.installed is False
    assert len(blocks[0].joints) == 1

    # Проверяем единый шаг Undo/Redo через BatchPlaceJointsCommand
    stack = UndoStack()
    cmd = BatchPlaceJointsCommand(blocks, records, "Авторасстановка крепежа")
    stack.push(cmd, execute=False)
    assert len(blocks[0].joints) == 1

    stack.undo()
    assert len(blocks[0].joints) == 0
    assert len(left.holes) == 0

    stack.redo()
    assert len(blocks[0].joints) == 1
    assert len(left.holes) > 0


def test_cancel_reverts_entire_session_including_previous_install_clicks() -> None:
    blocks, left, _right, bottom, top = _make_box_scene()
    sch = _make_scheme("sch_conf", "Конфирмат", count=2)

    session = AutoFastenerSession([left], blocks, scheme=sch)
    c0, c1 = session.candidates[0], session.candidates[1]
    session.toggle_candidate(c1.uid)

    # Сначала нажали «Установить» (1 стык поставился)
    installed_now, _ = session.apply_active_batch(reactivate_disabled=True)
    assert installed_now == 1
    assert len(blocks[0].joints) == 1
    assert len(left.holes) > 0

    # Затем нажали «Отменить» — откатывается ВСЯ сессия целиком
    reverted = session.cancel()
    assert reverted == 1
    assert len(blocks[0].joints) == 0
    assert len(left.holes) == 0
    assert len(bottom.holes) == 0
    assert len(top.holes) == 0
    assert c0.installed is False


def test_edge_offset_and_step_multiple_override_affect_positions() -> None:
    blocks, left, _right, _bottom, _top = _make_box_scene()
    sch = _make_scheme("sch_s32", "Конфирмат", edge_offset_mm=50.0, step_multiple_mm=0.0, count=3)

    session = AutoFastenerSession([left], blocks, scheme=sch)
    cand = session.candidates[0]

    # Базовый расчёт без кратности
    eff_base = build_effective_scheme(sch, edge_offset_mm=50.0, step_multiple_mm=0.0)
    pts_base = evaluate_scheme_fasteners(cand.joint, eff_base)
    assert len(pts_base) == 3

    # Переопределяем отступ 60 мм и кратность шага 32 мм
    session.set_overrides(edge_offset_mm=60.0, step_multiple_mm=32.0)
    pts_s32 = cand.placements
    assert len(pts_s32) == 3
    step_01 = abs(pts_s32[1].t - pts_s32[0].t)
    step_12 = abs(pts_s32[2].t - pts_s32[1].t)
    assert step_01 == pytest.approx(step_12, abs=1e-4)
    assert (step_01 % 32.0) == pytest.approx(0.0, abs=1e-4) or (32.0 - (step_01 % 32.0)) == pytest.approx(0.0, abs=1e-4)
    # И при установке параметры сохраняются в JointRecord и пересчитываются apply_joints_in_blocks
    records, _, _ = session.finish()
    assert len(records) == 2
    apply_joints_in_blocks(blocks)
    assert len(left.holes) > 0


@pytest.mark.gui
def test_auto_fastener_panel_widget_controls_and_signals() -> None:
    from PyQt6.QtWidgets import QApplication
    from ui.panels.auto_fastener_panel import AutoFastenerPanelWidget

    app = QApplication.instance() or QApplication([])
    assert app is not None

    blocks, left, _right, _bottom, _top = _make_box_scene()
    sch = _make_scheme("sch_gui", "Конфирмат GUI", edge_offset_mm=45.0, step_multiple_mm=32.0, count=2)
    session = AutoFastenerSession([left], blocks, scheme=sch)

    panel = AutoFastenerPanelWidget()
    panel.sync_from_session(session, reload_schemes=True)

    assert panel.edge_offset_spin.value() == pytest.approx(45.0)
    assert panel.step_multiple_spin.value() == pytest.approx(32.0)
    assert panel.btn_install.isEnabled() is True
    assert panel.btn_finish.isEnabled() is True

    events: list[str] = []
    panel.install_requested.connect(lambda: events.append("install"))
    panel.finish_requested.connect(lambda: events.append("finish"))
    panel.cancel_requested.connect(lambda: events.append("cancel"))
    params_seen: list[tuple[float, float]] = []
    panel.params_changed.connect(lambda off, mult: params_seen.append((off, mult)))

    panel.edge_offset_spin.setValue(60.0)
    panel.step_multiple_spin.setValue(16.0)
    assert params_seen[-1] == pytest.approx((60.0, 16.0))

    panel.btn_install.click()
    panel.btn_finish.click()
    panel.btn_cancel.click()
    assert events == ["install", "finish", "cancel"]


@pytest.mark.gui
def test_viewport_auto_fastener_projection_and_pick() -> None:
    from PyQt6.QtGui import QImage, QPainter
    from PyQt6.QtWidgets import QApplication
    from ui.viewport import Viewport3D

    app = QApplication.instance() or QApplication([])
    assert app is not None

    vp = Viewport3D("Тест")
    vp.resize(800, 600)
    blocks, left, _right, _bottom, _top = _make_box_scene()
    vp.blocks = blocks
    left.selected = True

    sch = _make_scheme("sch_vp", "Конфирмат VP", count=2)
    ok, _msg = vp.start_auto_fastener_mode(scheme=sch)
    assert ok is True
    assert vp.auto_fastener_session is not None

    vp._sync_viewport_matrices()
    cand = vp.auto_fastener_session.candidates[0]
    proj = vp._project_auto_joint_segment(cand)
    assert proj is not None
    _x0, _y0, _x1, _y1, mx, my, _depth = proj

    # Клик в центр маркера стыка должен отключить, а повторный — включить обратно
    assert vp._handle_auto_fastener_click(mx, my) is True
    assert cand.enabled is False
    assert vp._handle_auto_fastener_click(mx, my) is True
    assert cand.enabled is True

    # 2D-оверлей рисуется без исключений и не оставляет сохранённых состояний QPainter
    img = QImage(800, 600, QImage.Format.Format_ARGB32)
    painter = QPainter(img)
    vp._draw_auto_fastener_overlay(painter)
    assert painter.end() is True

    vp.cancel_auto_fastener_mode(quiet=True)
    assert vp.auto_fastener_mode is False


def test_eccentric_cam_side_flips_hole_to_opposite_face() -> None:
    from domain.joint import (
        build_fastener_preview_cylinders,
        find_joint,
        make_joint_eccentric_cam_hole,
    )

    blocks, left, _right, bottom, _top = _make_box_scene()
    joint = find_joint(left, bottom)
    assert joint is not None
    pt = 0.5 * (
        joint.origin + joint.t_min * joint.slide_dir + joint.origin + joint.t_max * joint.slide_dir
    )

    # По умолчанию / cam_side = -1: чашка с базовой пласти (y = 0.0) внутрь полки 16 мм на 12.5 мм
    side_neg, h_neg = make_joint_eccentric_cam_hole(
        joint, pt, cam_diameter=15.0, cam_depth=12.5, cam_offset_x=34.0, cam_side=-1
    )
    assert side_neg == "b"
    assert h_neg is not None
    assert h_neg[1] == pytest.approx(0.0, abs=1e-6)
    assert h_neg[4] == pytest.approx(12.5, abs=1e-6)
    assert h_neg[5] == "Y"

    # cam_side = +1: чашка с противоположной пласти (y = 16 - 12.5 = 3.5 .. 16.0)
    side_pos, h_pos = make_joint_eccentric_cam_hole(
        joint, pt, cam_diameter=15.0, cam_depth=12.5, cam_offset_x=34.0, cam_side=1
    )
    assert side_pos == "b"
    assert h_pos is not None
    assert h_pos[1] == pytest.approx(3.5, abs=1e-6)
    assert h_pos[4] == pytest.approx(12.5, abs=1e-6)
    assert h_pos[5] == "Y"

    # 3D-превью цилиндра чашки также переносится на противоположную пласть
    cyls_neg = build_fastener_preview_cylinders(
        joint, pt, diameter=8.0, depth=34.0, cam_diameter=15.0, cam_depth=12.5, cam_offset_x=34.0, cam_side=-1
    )
    cyls_pos = build_fastener_preview_cylinders(
        joint, pt, diameter=8.0, depth=34.0, cam_diameter=15.0, cam_depth=12.5, cam_offset_x=34.0, cam_side=1
    )
    cam_c_neg = next(c for c in cyls_neg if c.get("part") == "cam")
    cam_c_pos = next(c for c in cyls_pos if c.get("part") == "cam")
    assert cam_c_neg["start"][1] == pytest.approx(0.0, abs=1e-4)
    assert cam_c_pos["start"][1] == pytest.approx(3.5, abs=1e-4)

    # Сквозная проверка через AutoFastenerSession и apply_joints_in_blocks
    sch_ecc = JointScheme(
        id="sch_ecc_flip",
        name="Эксцентрик 15",
        scheme_type="symmetric",
        fix_edge_offset=True,
        edge_offset_mm=50.0,
        main_fastener=FastenerRef(
            fastener_id="fst_ecc",
            name="Эксцентрик",
            diameter=8.0,
            depth=34.0,
            drill_face_diameter=5.0,
            drill_face_depth=11.0,
            drill_edge_diameter=8.0,
            drill_edge_depth=34.0,
            cam_diameter=15.0,
            cam_depth=12.5,
            cam_offset_x=34.0,
        ),
        length_rules=[LengthCountRule(max_length_mm=2000.0, count=2)],
    )
    session = AutoFastenerSession([bottom], blocks, scheme=sch_ecc)
    assert session.has_cam_fastener() is True
    assert session.flip_cam_side() == 1
    records, _added, _warns = session.finish()
    assert len(records) == 2

    cam_holes_pos = [h for h in bottom.holes if abs(h[3] - 7.5) < 1e-4 and h[5] == "Y"]
    assert len(cam_holes_pos) == 4
    assert all(abs(h[1] - 3.5) < 1e-4 for h in cam_holes_pos)

    # Переключение cam_side обратно в JointRecord (как из панели «Свойства») возвращает чашки на базовую пласть
    for _blk, rec in records:
        rec.params["cam_side"] = -1
    apply_joints_in_blocks(blocks)
    cam_holes_neg = [h for h in bottom.holes if abs(h[3] - 7.5) < 1e-4 and h[5] == "Y"]
    assert len(cam_holes_neg) == 4
    assert all(abs(h[1] - 0.0) < 1e-4 for h in cam_holes_neg)


def test_scheme_has_cam_fastener_detects_ctor_ecc_ref_without_embedded_cam_fields() -> None:
    from domain.joint_schemes import scheme_has_cam_fastener

    # В сохранённых схемах часто лежит только fastener_id="ctor_ecc_1" без cam_diameter/cam_depth/cam_offset_x
    sch_ref_only = JointScheme(
        id="sch_minifix_ref",
        name="Минификс 15",
        main_fastener=FastenerRef(fastener_id="ctor_ecc_1", name="Минификс 15"),
        length_rules=[LengthCountRule(max_length_mm=2000.0, count=2)],
    )
    assert scheme_has_cam_fastener(sch_ref_only) is True

    sch_conf = JointScheme(
        id="sch_conf_ref",
        name="Конфирмат",
        main_fastener=FastenerRef(fastener_id="fst_conf_7x50", name="Конфирмат"),
        length_rules=[LengthCountRule(max_length_mm=2000.0, count=2)],
    )
    assert scheme_has_cam_fastener(sch_conf) is False
