# -*- coding: utf-8 -*-
"""Регрессионные тесты Захода 2 по итогам аудита коммита 5a3e0a0 (H06–H09).

- H06: взаимные циклы драйверов (`width = h + 1`, `height = w + 1`) отклоняются в `set_driver`
  и игнорируются в `apply_panel_drivers`, а валидная цепочка драйверов (`height = w + 10`,
  `depth = h + 5`) вычисляется в топологическом порядке идемпотентно.
- H07: `EditPropertyCommand` проверяет `formula_expr` до записи свойства, поэтому при
  отказе `set_driver` модель и `UndoStack` остаются неизменными и согласованными.
- H08: старое фоновое автосохранение не может перезаписать более новое по тому же пути.
- H09: `_on_collision_result_ready` отбрасывает устаревший `CollisionAnalysisResult`,
  если текущая `scene_sig` сцены изменилась после запуска анализа.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.background_tasks import (
    BackgroundTaskManager,
    CollisionAnalysisResult,
    CollisionAnalysisSnapshot,
)
from app.undo_base import UndoStack
from app.undo_panel_cmds import EditPropertyCommand
from domain.drivers import apply_panel_drivers, find_driver_cycle, set_driver
from models.panel import Block, Panel
from ui.main_window_core.modeling_tasks import MainWindowModelingTasksMixin


def test_h06_mutual_driver_cycle_rejected_and_chain_is_idempotent() -> None:
    """H06: цикл width=h+1, height=w+1 запрещён; цепочка без цикла идемпотентна."""
    assert find_driver_cycle({"width": "h + 1", "height": "w + 1"}) is not None
    assert find_driver_cycle({"width": "cw - 32", "height": "w + 10"}) is None

    p = Panel("Плита", 0.0, 0.0, 0.0, 100.0, 80.0, 16.0, rebuild=False)
    set_driver(p, "width", "h + 1")
    with pytest.raises(ValueError):
        set_driver(p, "height", "w + 1")

    # Даже если взаимный цикл загружен из старого файла, apply_panel_drivers не растит деталь
    p.drivers = {"width": "h + 1", "height": "w + 1"}
    assert apply_panel_drivers(p) == []
    assert p.width == pytest.approx(100.0)
    assert p.height == pytest.approx(80.0)

    # Ациклическая цепочка: depth зависит от height, height от x (толщина width=16 не трогается)
    p2 = Panel("Цепочка", 10.0, 0.0, 0.0, 16.0, 50.0, 20.0, thickness_axis=0, rebuild=False)
    p2.drivers = {"depth": "h + 5", "height": "x + 100"}
    changed_1 = apply_panel_drivers(p2)
    assert set(changed_1) == {"height", "depth"}
    assert p2.height == pytest.approx(110.0)
    assert p2.depth == pytest.approx(115.0)
    assert apply_panel_drivers(p2) == []


def test_h07_edit_property_command_does_not_mutate_model_when_driver_invalid() -> None:
    """H07: ошибка формулы драйвера в EditPropertyCommand.redo не оставляет изменённую модель."""
    p = Panel("Полка", 0.0, 0.0, 0.0, 100.0, 16.0, 500.0, rebuild=False)
    stack = UndoStack()
    stack.mark_clean()

    cmd = EditPropertyCommand(p, "width", 100.0, 105.0, formula_expr="w + 5")
    with pytest.raises(ValueError):
        stack.push(cmd)

    assert p.width == pytest.approx(100.0)
    assert stack.is_clean() is True
    assert stack.can_undo() is False


def test_h08_stale_autosave_does_not_overwrite_newer_snapshot(tmp_path: Path, monkeypatch) -> None:
    """H08: задержанная фоновая запись снимка A не перезаписывает уже записанный снимок B."""
    import infra.project_io as pio

    target = tmp_path / "autosave_recovery_12345_tab1.ncs"
    orig_write = pio.write_autosave_snapshot

    a_entered = threading.Event()
    allow_a = threading.Event()

    def _delayed_write(snapshot: dict, *, autosave_path=None):
        name = str(snapshot.get("project_name") or "")
        if name == "SnapA":
            a_entered.set()
            allow_a.wait(timeout=3.0)
        return orig_write(snapshot, autosave_path=autosave_path)

    monkeypatch.setattr(pio, "write_autosave_snapshot", _delayed_write)

    blk_a = Block("Блок A")
    blk_a.add_panel(Panel("A", 0.0, 0.0, 0.0, 100.0, 100.0, 16.0, rebuild=False))
    blk_b = Block("Блок B")
    blk_b.add_panel(Panel("B", 0.0, 0.0, 0.0, 200.0, 200.0, 16.0, rebuild=False))

    mgr = BackgroundTaskManager()
    # Подменяем пул на 2 независимых потока, чтобы гарантированно воспроизвести гонку A vs B
    mgr._pool = None
    runnables: list = []

    orig_submit = mgr.submit_task

    def _capture_submit(kind, snapshot, work_fn, *, start_message="", sync=False):
        mgr._seq += 1
        tid = mgr._seq
        mgr._latest_by_kind[kind] = tid
        runnables.append((snapshot, work_fn))
        return tid

    monkeypatch.setattr(mgr, "submit_task", _capture_submit)

    mgr.submit_autosave([blk_a], project_name="SnapA", autosave_path=target, sync=False)
    mgr.submit_autosave([blk_b], project_name="SnapB", autosave_path=target, sync=False)
    monkeypatch.setattr(mgr, "submit_task", orig_submit)

    assert len(runnables) == 2
    snap_a, work_a = runnables[0]
    snap_b, work_b = runnables[1]

    # Запускаем запись B первой, затем A — A устарела и не должна затереть B
    work_b(snap_b, lambda *_a: None)
    allow_a.set()
    work_a(snap_a, lambda *_a: None)

    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["autosave_meta"]["project_name"] == "SnapB"


def test_h09_stale_collision_result_discarded_after_panel_moved() -> None:
    """H09: после переноса детали устаревший CollisionAnalysisResult не применяется к UI."""
    blk = Block("Блок")
    p1 = Panel("Куб 1", 0.0, 0.0, 0.0, 10.0, 10.0, 10.0, rebuild=False)
    p2 = Panel("Куб 2", 5.0, 0.0, 0.0, 10.0, 10.0, 10.0, rebuild=False)
    blk.add_panel(p1)
    blk.add_panel(p2)

    snap_before = CollisionAnalysisSnapshot.from_panels([p1, p2])
    stale_result = CollisionAnalysisResult(
        scene_sig=snap_before.scene_sig,
        hits=[(p1.uid, p2.uid, 500.0)],
    )

    # Разносим детали: пересечения больше нет
    p2.x = 50.0
    p2.invalidate_spatial_caches()

    applied_calls: list = []
    fake_vp = SimpleNamespace(
        blocks=[blk],
        doc_state=SimpleNamespace(
            tab_id="tab_1",
            collision_cache_sig=None,
            collision_cache_hits=None,
        ),
    )

    class _FakeHost(MainWindowModelingTasksMixin):
        def __init__(self) -> None:
            self._collision_task_tabs = {1: "tab_1"}
            self.workspace = SimpleNamespace(
                iter_viewports=lambda: [fake_vp],
                current_viewport=lambda: fake_vp,
            )

        def _apply_collision_results(self, vp, panels, hits) -> None:
            applied_calls.append((vp, hits))

        def _show_status(self, *_a, **_kw) -> None:
            pass

    host = _FakeHost()
    host._on_collision_result_ready(stale_result, task_id=1)

    assert applied_calls == [], "Устаревший результат коллизий не должен применяться после сдвига"
    assert fake_vp.doc_state.collision_cache_hits is None
