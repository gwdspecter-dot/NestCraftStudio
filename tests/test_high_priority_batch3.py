"""Регрессионные тесты для Подпакета 2.5 (многовкладочный UI, коллизии, шорткаты, закрытие вкладок)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.background_tasks import CollisionAnalysisResult, TASK_COLLISION
from models.panel import Block, Panel


@pytest.mark.gui
def test_collision_result_writes_to_originating_tab_after_tab_switch(
    qapp, monkeypatch, tmp_path: Path
) -> None:
    """Асинхронный анализ коллизий должен записывать кэш во вкладку-инициатор, а не в активную."""
    from app.context import AppContext
    from ui.main_window import MainWindow

    monkeypatch.setattr(MainWindow, "_check_autosave_recovery", lambda self: False)
    monkeypatch.setattr(MainWindow, "_perform_autosave", lambda self, *, vp=None, async_run=True: None)

    with AppContext.create_isolated(tmp_path / "catalog.db") as ctx:
        win = MainWindow(context=ctx)
        try:
            vp_a = win._create_workspace_viewport("Вкладка A")
            blk_a = Block("Корпус A")
            p1 = Panel("P1", 0, 0, 0, 100, 100, 16, rebuild=False)
            p2 = Panel("P2", 50, 0, 0, 100, 100, 16, rebuild=False)
            blk_a.add_panel(p1)
            blk_a.add_panel(p2)
            vp_a.blocks[:] = [blk_a]

            vp_b = win._create_workspace_viewport("Вкладка B")
            blk_b = Block("Корпус B")
            blk_b.add_panel(Panel("PB", 0, 0, 0, 200, 200, 16, rebuild=False))
            vp_b.blocks[:] = [blk_b]

            # Переключаемся на A и запускаем анализ коллизий
            win.workspace.setCurrentWidget(vp_a)
            fake_task_id = 777
            captured_sig: list[tuple] = []

            def _fake_submit(snap, *, min_volume=0.1, sync=False):
                captured_sig.append(snap.scene_sig)
                return fake_task_id, snap

            monkeypatch.setattr(win.bg_tasks, "submit_collision_analysis", _fake_submit)
            monkeypatch.setattr(win.bg_tasks, "is_latest", lambda tid, kind: tid == fake_task_id)
            win.run_collision_analysis(async_run=True)
            assert len(captured_sig) == 1
            expected_sig = captured_sig[0]

            # Пользователь переключился на вкладку B до завершения фоновой задачи
            win.workspace.setCurrentWidget(vp_b)
            assert win.workspace.current_viewport() is vp_b

            from app.background_tasks import CollisionPanelSnapshot

            res = CollisionAnalysisResult(
                scene_sig=expected_sig,
                hits=[
                    (
                        CollisionPanelSnapshot.from_panel(p1),
                        CollisionPanelSnapshot.from_panel(p2),
                        125.0,
                    )
                ],
            )
            win._on_bg_task_finished(fake_task_id, TASK_COLLISION, res)

            # Кэш должен оказаться у вкладки A, а не у вкладки B
            assert vp_a.doc_state.collision_cache_sig == expected_sig
            assert vp_a.doc_state.collision_cache_hits is not None
            assert len(vp_a.doc_state.collision_cache_hits) == 1
            assert vp_b.doc_state.collision_cache_sig is None
        finally:
            win._autosave_timer.stop()
            win._autosave_recovery_timer.stop()
            win.close()


@pytest.mark.gui
def test_tab_switch_syncs_view_actions_and_disconnects_previous_viewport(
    qapp, monkeypatch, tmp_path: Path
) -> None:
    """Переключение вкладки синхронизирует все кнопки вида и отключает сигналы старого вьюпорта."""
    from app.context import AppContext
    from ui.main_window import MainWindow

    monkeypatch.setattr(MainWindow, "_check_autosave_recovery", lambda self: False)
    monkeypatch.setattr(MainWindow, "_perform_autosave", lambda self, *, vp=None, async_run=True: None)

    with AppContext.create_isolated(tmp_path / "catalog.db") as ctx:
        win = MainWindow(context=ctx)
        try:
            vp_a = win._create_workspace_viewport("Вкладка A")
            vp_a.display_mode = "wireframe"
            vp_a.section_enabled = True
            vp_a.ghost_others_mode = True

            vp_b = win._create_workspace_viewport("Вкладка B")
            vp_b.display_mode = "solid"
            vp_b.section_enabled = False
            vp_b.ghost_others_mode = False

            win.workspace.setCurrentWidget(vp_a)
            assert win.act_wireframe.isChecked() is True
            assert win.act_section.isChecked() is True
            assert win.act_ghost_others.isChecked() is True

            win.workspace.setCurrentWidget(vp_b)
            assert win.act_wireframe.isChecked() is False
            assert win.act_section.isChecked() is False
            assert win.act_ghost_others.isChecked() is False

            # Сигнал от неактивной вкладки A не должен перезаписывать статус-бар активной вкладки B
            win.statusBar().showMessage("Активна B", 5000)
            vp_a.fastener_message.emit("Утечка от A")
            assert "Утечка от A" not in win.statusBar().currentMessage()
        finally:
            win._autosave_timer.stop()
            win._autosave_recovery_timer.stop()
            win.close()


@pytest.mark.gui
def test_viewport_key_press_respects_window_managed_shortcuts_and_close_tab_deletes(
    qapp, monkeypatch, tmp_path: Path
) -> None:
    """Внутри MainWindow keyPressEvent вьюпорта не обходит шорткаты; close_tab вызывает deleteLater()."""
    from PyQt6.QtCore import QEvent, Qt
    from PyQt6.QtGui import QKeyEvent
    from app.context import AppContext
    from ui.main_window import MainWindow

    monkeypatch.setattr(MainWindow, "_check_autosave_recovery", lambda self: False)
    monkeypatch.setattr(MainWindow, "_perform_autosave", lambda self, *, vp=None, async_run=True: None)

    with AppContext.create_isolated(tmp_path / "catalog.db") as ctx:
        win = MainWindow(context=ctx)
        try:
            vp = win._create_workspace_viewport("Тест")
            assert vp.measure_mode is False
            ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_M, Qt.KeyboardModifier.NoModifier, "m")
            vp.keyPressEvent(ev)
            assert vp.measure_mode is False

            # Проверяем, что close_tab вызывает deleteLater() и останавливает таймер анимации
            deleted: list[bool] = []
            orig_delete_later = vp.deleteLater
            vp.deleteLater = lambda: (deleted.append(True), orig_delete_later())  # type: ignore[method-assign]
            if hasattr(vp, "_view_anim_timer"):
                vp._view_anim_timer.start(100)
            assert win.workspace.close_tab(win.workspace.indexOf(vp)) is True
            assert deleted == [True]
            if hasattr(vp, "_view_anim_timer"):
                assert vp._view_anim_timer.isActive() is False
        finally:
            win._autosave_timer.stop()
            win._autosave_recovery_timer.stop()
            win.close()
