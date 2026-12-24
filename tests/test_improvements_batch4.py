"""Тесты улучшений производительности, UX и API (Пакет 4)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.geometry_service import GeometryService, PanelSnapshot, RebuildRunnable
from cad.cad_kernel import CADKernel
from domain.auto_fastener import AutoFastenerSession
from domain.guides import GuideManager, compute_divide_span_guides
from domain.joint_schemes import FastenerRef, JointScheme, LengthCountRule
from models.guide import PLANE_XY_FRONT, make_standard_workplane
from models.panel import Block, Panel


def test_rebuild_runnable_skips_stale_generation_before_occ(monkeypatch) -> None:
    """RebuildRunnable должен пропускать устаревшее поколение до захвата OCC и построения B-Rep."""
    svc = GeometryService()
    panel = Panel("P", 0, 0, 0, 400, 300, 16, rebuild=False)
    token = svc._register(panel)
    panel.geometry_generation = 5  # актуальное поколение уже 5

    called = {"n": 0}
    monkeypatch.setattr(
        CADKernel,
        "build_panel_solid_data",
        staticmethod(lambda *a, **kw: called.__setitem__("n", called["n"] + 1)),
    )

    stale_snap = PanelSnapshot(
        panel_id=token,
        generation=2,
        x=panel.x,
        y=panel.y,
        z=panel.z,
        width=panel.width,
        height=panel.height,
        depth=panel.depth,
    )
    RebuildRunnable(stale_snap, svc).run()

    assert called["n"] == 0
    assert svc.take_rebuild_result(token, 2) is None


def test_auto_fastener_rescans_pairs_when_switching_to_hinge_scheme() -> None:
    """Переключение на схему с петлёй находит стык боковина↔фасад с зазором 2 мм без перезапуска."""
    blk = Block("Шкаф")
    side = Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0, rebuild=False)
    # Накладной фасад спереди с зазором 4 мм по Z (конфирмат не находит стык, а петля находит)
    facade = Panel("Фасад", 0.0, 0.0, 504.0, 400.0, 720.0, 16.0, rebuild=False)
    blk.add_panel(side)
    blk.add_panel(facade)

    conf = JointScheme(
        id="sch_conf",
        name="Конфирмат",
        main_fastener=FastenerRef(fastener_id="fst_conf_7x50", name="Конфирмат", diameter=5.0, depth=50.0),
        edge_offset_mm=50.0,
        length_rules=[LengthCountRule(max_length_mm=2000.0, count=2)],
    )
    hinge = JointScheme(
        id="sch_hinge",
        name="Петля",
        main_fastener=FastenerRef(
            fastener_id="ctor_hinge_1",
            name="Петля 35",
            hinge_params={"cup_d": 35.0, "cup_depth": 12.5, "cup_k": 4.0},
        ),
        edge_offset_mm=80.0,
        length_rules=[LengthCountRule(max_length_mm=2000.0, count=2)],
    )

    sess = AutoFastenerSession([side, facade], [blk], scheme=conf)
    assert sess.active_candidates() == []

    sess.set_scheme(hinge)
    assert len(sess.active_candidates()) == 1


def test_divide_span_guides_ignores_non_overlapping_distant_edge() -> None:
    """Деление проёма /N должно игнорировать параллельное ребро чужого модуля далеко вдоль оси."""
    plane = make_standard_workplane(PLANE_XY_FRONT)
    # Базовое ребро X=0, Y in [0, 720]; курсор в (100, 350)
    # Реальный противоположный край проёма: X=500, Y in [0, 720]
    # Чужое ребро верхнего шкафа: X=200, Y in [1500, 2000] (не перекрывается с Y=350)
    segments = [
        ((500.0, 0.0), (500.0, 720.0)),
        ((200.0, 1500.0), (200.0, 2000.0)),
    ]
    created, span = compute_divide_span_guides(
        base_origin=(0.0, 0.0),
        base_direction=(0.0, 1.0),
        side_point=(100.0, 350.0),
        divide_count=2,
        plane=plane,
        candidate_segments_uv=segments,
    )
    assert span == pytest.approx(500.0)
    assert len(created) == 1
    assert created[0].origin[0] == pytest.approx(250.0)


def test_guide_manager_public_plane_visibility_api() -> None:
    """Публичный API plane_visibility_map / load_plane_visibility сохраняет и восстанавливает видимость."""
    gm = GuideManager()
    gm.set_plane_visibility(PLANE_XY_FRONT, False)
    vis = gm.plane_visibility_map()
    assert vis == {PLANE_XY_FRONT: False}

    gm2 = GuideManager()
    gm2.load_plane_visibility(vis)
    assert gm2.is_plane_visible(PLANE_XY_FRONT) is False


@pytest.mark.gui
def test_ctrl_tab_actions_switch_workspace_tabs(qapp, monkeypatch, tmp_path: Path) -> None:
    """Действия file.next_tab (Ctrl+Tab) и file.prev_tab (Ctrl+Shift+Tab) переключают вкладки."""
    from app.context import AppContext
    from ui.main_window import MainWindow

    monkeypatch.setattr(MainWindow, "_check_autosave_recovery", lambda self: False)
    monkeypatch.setattr(MainWindow, "_perform_autosave", lambda self, *, vp=None, async_run=True: None)

    with AppContext.create_isolated(tmp_path / "catalog.db") as ctx:
        win = MainWindow(context=ctx)
        try:
            vp1 = win._create_workspace_viewport("Вкладка 1")
            vp2 = win._create_workspace_viewport("Вкладка 2")
            win.workspace.setCurrentWidget(vp1)
            assert win.workspace.current_viewport() is vp1

            win.act_next_tab.trigger()
            assert win.workspace.current_viewport() is vp2

            win.act_prev_tab.trigger()
            assert win.workspace.current_viewport() is vp1
        finally:
            win._autosave_timer.stop()
            win._autosave_recovery_timer.stop()
            win.close()
