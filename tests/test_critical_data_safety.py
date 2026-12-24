"""Регрессионные тесты для критических ошибок сохранности данных (автосохранение, Undo, направляющие)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from app.undo_base import Command, UndoStack
from infra import project_io
from infra.project_io import (
    clear_autosave,
    create_autosave_snapshot,
    is_same_process,
    load_project,
    process_start_time,
    scene_to_dict,
)
from models.bounding_frame import BoundingFrame
from models.guide import GuideLine, PLANE_XY_FRONT
from models.panel import Block, Panel
from models.room_workspace import PlacedProduct, RoomFrame, RoomWorkspace


class _NoopCmd(Command):
    def __init__(self, label: str = "noop") -> None:
        super().__init__(label)

    def redo(self) -> None:
        return None

    def undo(self) -> None:
        return None


def test_process_start_time_own_pid_protects_live_autosave(tmp_path: Path) -> None:
    """Собственный PID должен записывать реальное время старта, чтобы второй экземпляр не удалял его автосохранение."""
    own_pid = os.getpid()
    if sys.platform == "win32" or sys.platform.startswith("linux"):
        start = process_start_time(own_pid)
        assert start is not None

    blk = Block("Блок")
    blk.add_panel(Panel("Панель", 0, 0, 0, 400, 300, 16, rebuild=False))
    snap = create_autosave_snapshot([blk], project_name="Живой проект", base_dir=tmp_path, pid=own_pid)
    recorded_start = snap["autosave_meta"]["process_start"]

    assert is_same_process(own_pid, recorded_start) is True

    target = Path(snap["autosave_meta"]["target_path"])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")

    # Имитируем проверку из другого запущенного экземпляра
    other_pid = own_pid + 99999
    assert project_io._inspect_autosave_candidate(target, current_pid=other_pid) is None


def test_find_all_recoverable_autosaves_and_empty_tab_id_safety(tmp_path: Path, monkeypatch) -> None:
    """find_all_recoverable_autosaves возвращает все вкладки упавшего процесса; пустой tab_id не сносит чужие файлы."""
    dead_pid = 999991
    cur_pid = os.getpid()
    monkeypatch.setattr(project_io, "_PID_ALIVE_CHECKER", lambda pid: pid == cur_pid)

    p1 = tmp_path / f"autosave_recovery_{dead_pid}_tab1.ncs"
    p2 = tmp_path / f"autosave_recovery_{dead_pid}_tab2.ncs"
    for idx, p in enumerate((p1, p2), start=1):
        payload = {
            "format": "NestCraft",
            "version": project_io.FORMAT_VERSION,
            "name": f"Вкладка {idx}",
            "blocks": [],
            "autosave_meta": {
                "pid": dead_pid,
                "process_start": 1000.0,
                "project_name": f"Вкладка {idx}",
                "tab_id": f"tab{idx}",
            },
        }
        p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    found = project_io.find_all_recoverable_autosaves(base_dir=tmp_path, current_pid=cur_pid)
    assert set(found) == {p1, p2}

    # Передача пустого/невалидного tab_id не должна проваливаться в удаление всех автосохранений
    clear_autosave(base_dir=tmp_path, pid=cur_pid, tab_id="   ", clear_orphaned=True)
    assert p1.exists() and p2.exists()

    # Удаление одного конкретного файла не трогает второй
    clear_autosave(autosave_path=p1)
    assert not p1.exists()
    assert p2.exists()


def test_undo_stack_mark_dirty_prevents_false_clean_after_undo() -> None:
    """UndoStack.mark_dirty() гарантирует is_clean()==False после отмены правок до пустого стека."""
    stack = UndoStack()
    assert stack.is_clean() is True

    stack.clear()
    stack.mark_dirty()
    assert stack.is_clean() is False

    stack.push(_NoopCmd("Правка 1"))
    assert stack.is_clean() is False

    stack.undo()
    assert stack.can_undo() is False
    assert stack.is_clean() is False

    stack.mark_clean()
    assert stack.is_clean() is True


@pytest.mark.gui
def test_room_product_edit_preserves_room_guides_autosave_and_dirty_flag(
    qapp, monkeypatch, tmp_path: Path
) -> None:
    """Редактирование изделия в помещении сохраняет направляющие комнаты при Save/Autosave и не теряет is_modified."""
    from app.context import AppContext
    from ui.main_window import MainWindow

    monkeypatch.setattr(MainWindow, "_check_autosave_recovery", lambda self: False)
    captured_snapshots: list[dict] = []

    with AppContext.create_isolated(tmp_path / "catalog.db") as ctx:
        win = MainWindow(context=ctx)
        monkeypatch.setattr(
            win.bg_tasks,
            "submit_autosave",
            lambda snapshot, *, sync=False: captured_snapshots.append(snapshot) or "task_1",
        )
        try:
            vp = win._ensure_workspace_viewport("Кухня")
            assert vp is not None

            prod_blk = Block("Тумба")
            prod_blk.add_panel(Panel("Дно", 0.0, 0.0, 0.0, 600.0, 16.0, 500.0, rebuild=False))
            payload = scene_to_dict(
                [prod_blk],
                "Тумба",
                bounding_frame=BoundingFrame(600.0, 720.0, 500.0, visible=False),
            )
            prod = PlacedProduct(
                name="Тумба 600",
                bounding_frame=BoundingFrame(600.0, 720.0, 500.0, visible=False),
                blocks_data=list(payload["blocks"]),
            )
            ws = RoomWorkspace(
                room_frame=RoomFrame.create_rectangular(3000.0, 2500.0),
                products=[prod],
            )
            vp.set_room_workspace(ws)
            vp.set_room_selection("product", prod.uid)

            room_guide = GuideLine(
                id="g_room_1",
                plane_id=PLANE_XY_FRONT,
                origin=(1200.0, 0.0),
                direction=(0.0, 1.0),
            )
            vp.guide_manager.add_guide(room_guide)
            assert len(vp.guide_manager.all_guides()) == 1

            # Вход в редактирование изделия: направляющая помещения не должна утечь в редактор изделия
            win._enter_room_product_edit(prod.uid)
            assert vp.workspace_mode == "product"
            assert vp.guide_manager.all_guides() == []

            # Добавим правку в изделии и проверим автосохранение: должен сохраниться режим room с направляющей комнаты
            win.mark_modified(True, vp=vp)
            assert captured_snapshots, "Автосохранение не сформировало снимок"
            last_snap = captured_snapshots[-1]
            assert last_snap.get("workspace_mode") == "room"
            assert last_snap.get("room_workspace") is not None
            assert any(g.get("id") == "g_room_1" for g in last_snap.get("guides", []))

            # Сохранение проекта во время редактирования изделия не должно стирать направляющую помещения
            out_file = tmp_path / "kitchen.ncs"
            win._write_project(str(out_file))
            loaded = load_project(out_file)
            assert loaded.workspace_mode == "room"
            assert any(g.id == "g_room_1" for g in loaded.guides)

            # Возврат в помещение: направляющая комнаты возвращается, а отмена 1 правки не сбрасывает is_modified
            win._return_to_room_workspace()
            assert vp.workspace_mode == "room"
            assert any(g.id == "g_room_1" for g in vp.guide_manager.all_guides())
            assert win.is_modified is True

            vp.undo_stack.push(_NoopCmd("Мелкая правка"))
            vp.undo_stack.undo()
            assert vp.doc_state.is_modified is True
        finally:
            win._autosave_timer.stop()
            win._autosave_recovery_timer.stop()
            win.is_modified = False
            win.close()
