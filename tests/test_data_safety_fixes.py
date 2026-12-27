# -*- coding: utf-8 -*-
"""Тесты защиты данных (Пакет А: C2, NC-03, C5, H5).

- C2: `UndoStack.is_clean()` не становится True после вытеснения команд по лимиту и полного отката.
- NC-03: исключение внутри `cmd.undo()` / `cmd.redo()` не теряет команду из исходного стека.
- C5: повреждённый файл автосохранения переименовывается в `.broken` (`quarantine_autosave`),
  а не удаляется.
- H5: пустой `ParametricCabinet` (`panels=[]`) после save → load остаётся пустым.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.undo_base import Command, UndoStack
from infra.project_io import (
    find_all_recoverable_autosaves,
    load_project,
    quarantine_autosave,
    save_project,
)
from infra.project_serializer import _block_from_dict
from models.panel import ParametricCabinet


class _IncCommand(Command):
    def __init__(self, state: list[int], idx: int) -> None:
        self.description = f"Правка {idx}"
        self._state = state
        self._idx = idx

    def redo(self) -> None:
        self._state.append(self._idx)

    def undo(self) -> None:
        if self._state and self._state[-1] == self._idx:
            self._state.pop()


class _FailingCommand(Command):
    def __init__(self, *, fail_undo: bool = False, fail_redo: bool = False) -> None:
        self.description = "Сбойная команда"
        self._fail_undo = fail_undo
        self._fail_redo = fail_redo

    def redo(self) -> None:
        if self._fail_redo:
            raise RuntimeError("redo failed")

    def undo(self) -> None:
        if self._fail_undo:
            raise RuntimeError("undo failed")


def test_undo_stack_not_clean_after_evicting_past_empty_clean_point() -> None:
    """C2: сохранить на пустом стеке → limit+1 правок → откатить всё → is_clean() == False."""
    state: list[int] = []
    stack = UndoStack(limit=5)
    stack.mark_clean()
    assert stack.is_clean() is True

    for i in range(6):
        stack.push(_IncCommand(state, i))

    assert len(state) == 6
    assert stack.is_clean() is False

    # Откатываем все 5 доступных команд — 1-я правка (0) остаётся в модели
    undone = 0
    while stack.can_undo():
        stack.undo()
        undone += 1

    assert undone == 5
    assert state == [0]
    assert stack.is_clean() is False, "Несохранённая 1-я правка осталась — документ не может быть чистым"


def test_undo_stack_not_clean_after_evicting_non_empty_clean_point() -> None:
    """C2: точка сохранения была на 1-й команде, потом её вытеснили по лимиту → is_clean() == False."""
    state: list[int] = []
    stack = UndoStack(limit=3)
    stack.push(_IncCommand(state, 0))
    stack.mark_clean()
    assert stack.is_clean() is True

    for i in range(1, 4):
        stack.push(_IncCommand(state, i))

    while stack.can_undo():
        stack.undo()

    assert stack.is_clean() is False


def test_undo_stack_preserves_command_when_undo_or_redo_raises() -> None:
    """NC-03: исключение в cmd.undo()/cmd.redo() возвращает команду в исходный стек."""
    stack = UndoStack(limit=10)
    cmd_u = _FailingCommand(fail_undo=True)
    stack.push(cmd_u, execute=False)

    with pytest.raises(RuntimeError, match="undo failed"):
        stack.undo()

    assert stack.can_undo() is True
    assert stack.can_redo() is False
    assert stack.history_labels() == ["Сбойная команда"]

    # То же для redo
    stack2 = UndoStack(limit=10)
    cmd_r = _FailingCommand(fail_redo=False)
    stack2.push(cmd_r, execute=False)
    stack2.undo()
    cmd_r._fail_redo = True

    with pytest.raises(RuntimeError, match="redo failed"):
        stack2.redo()

    assert stack2.can_redo() is True
    assert stack2.can_undo() is False


def test_quarantine_autosave_preserves_broken_file_without_deleting(tmp_path: Path) -> None:
    """C5: повреждённый файл автосохранения переименовывается в .broken и не удаляется."""
    broken_file = tmp_path / "autosave_recovery_99999_tab1.ncs"
    broken_file.write_text("{broken json", encoding="utf-8")

    quarantined = quarantine_autosave(broken_file)
    assert quarantined is not None
    q_path = Path(quarantined)
    assert q_path.exists()
    assert q_path.name == "autosave_recovery_99999_tab1.ncs.broken"
    assert q_path.read_text(encoding="utf-8") == "{broken json"
    assert not broken_file.exists()

    # Повторный карантин не затирает предыдущий .broken
    broken_file.write_text("{broken json 2", encoding="utf-8")
    quarantined2 = quarantine_autosave(broken_file)
    assert quarantined2 is not None
    q_path2 = Path(quarantined2)
    assert q_path2.exists()
    assert q_path2 != q_path
    assert q_path.read_text(encoding="utf-8") == "{broken json"
    assert q_path2.read_text(encoding="utf-8") == "{broken json 2"

    # Карантинные файлы .broken не попадают в список recoverable autosaves
    assert find_all_recoverable_autosaves(base_dir=tmp_path, current_pid=1) == []


def test_empty_parametric_cabinet_stays_empty_after_save_and_load(tmp_path: Path) -> None:
    """H5: пустой ParametricCabinet (panels=[]) после save → load не пересоздаёт 7 панелей."""
    cab = ParametricCabinet(
        name="Пустой корпус",
        x=0.0,
        y=0.0,
        z=0.0,
        width=600.0,
        height=720.0,
        depth=500.0,
        thickness=16.0,
    )
    assert len(cab.panels) > 0
    cab.panels.clear()
    assert cab.panels == []

    proj_path = tmp_path / "empty_cabinet.ncs"
    save_project(str(proj_path), [cab], project_name="EmptyCab")
    loaded = load_project(str(proj_path))

    assert len(loaded.blocks) == 1
    loaded_cab = loaded.blocks[0]
    assert isinstance(loaded_cab, ParametricCabinet)
    assert loaded_cab.panels == []


def test_legacy_cabinet_without_panels_key_still_rebuilds_from_params() -> None:
    """H5 обратная совместимость: словарь корпуса без ключа 'panels' пересобирается по params."""
    legacy_dict = {
        "type": "cabinet",
        "name": "Старый корпус",
        "params": {
            "x": 0.0,
            "y": 0.0,
            "z": 0.0,
            "width": 600.0,
            "height": 720.0,
            "depth": 500.0,
            "thickness": 16.0,
            "shelves_count": 1,
            "has_facade": False,
            "is_upper": False,
            "has_groove": False,
        },
    }
    cab = _block_from_dict(legacy_dict)
    assert isinstance(cab, ParametricCabinet)
    assert len(cab.panels) >= 5
