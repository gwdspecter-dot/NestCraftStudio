"""Базовый интерфейс обратимой команды и стек UndoStack с точкой сохранения."""

from __future__ import annotations

from typing import Callable


class Command:
    """Одна обратимая операция."""

    def __init__(self, description: str):
        self.description = description

    def undo(self) -> None:
        raise NotImplementedError

    def redo(self) -> None:
        raise NotImplementedError

    def can_merge_with(self, next_cmd: "Command") -> bool:
        return False

    def merge_with(self, next_cmd: "Command") -> None:
        pass


class CompositeCommand(Command):
    """Групповая команда, объединяющая несколько команд в один шаг Undo/Redo."""

    def __init__(self, commands: list[Command], description: str):
        super().__init__(description)
        self.commands: list[Command] = list(commands)

    def redo(self) -> None:
        done: list[Command] = []
        try:
            for cmd in self.commands:
                cmd.redo()
                done.append(cmd)
        except Exception:
            for prev in reversed(done):
                prev.undo()
            raise

    def undo(self) -> None:
        undone: list[Command] = []
        try:
            for cmd in reversed(self.commands):
                cmd.undo()
                undone.append(cmd)
        except Exception:
            for prev in reversed(undone):
                prev.redo()
            raise


class UndoStack:
    """Стек undo/redo с ограничением глубины и поддержкой объединения шагов.

    «Чистая точка» (_clean): вершина стека на момент последнего Save / Open / New.
    is_clean() == True → документ совпадает с сохранённым состоянием.
    """

    def __init__(self, limit: int = 50):
        self._undo: list[Command] = []
        self._redo: list[Command] = []
        self._limit = limit
        self._on_changed: Callable[[], None] | None = None
        # None = пустой стек как clean; иначе id() верхней команды на момент clean
        self._clean_top: object | None = None

    def set_on_changed(self, callback: Callable[[], None] | None) -> None:
        self._on_changed = callback

    def _notify(self) -> None:
        if self._on_changed:
            self._on_changed()

    def mark_clean(self) -> None:
        """Запомнить текущую вершину undo как «сохранено»."""
        self._clean_top = self._undo[-1] if self._undo else None

    def mark_dirty(self) -> None:
        """Пометить состояние как несохранённое (даже при пустом стеке Undo)."""
        self._clean_top = object()

    def is_clean(self) -> bool:
        top = self._undo[-1] if self._undo else None
        return top is self._clean_top

    def push(self, command: Command, execute: bool = True, merge: bool = False) -> None:
        if execute:
            command.redo()
        top = self._undo[-1] if self._undo else None
        if (
            merge
            and top is not None
            and top is not self._clean_top
            and top.can_merge_with(command)
        ):
            top.merge_with(command)
        else:
            self._undo.append(command)
            if len(self._undo) > self._limit:
                evicted = self._undo.pop(0)
                if self._clean_top is None or self._clean_top is evicted:
                    # Точка сохранения ушла за пределы лимита истории — откатом её не достичь
                    self._clean_top = object()
        self._redo.clear()
        self._notify()

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self) -> str | None:
        if not self._undo:
            return None
        cmd = self._undo.pop()
        try:
            cmd.undo()
        except Exception:
            self._undo.append(cmd)
            raise
        self._redo.append(cmd)
        self._notify()
        return cmd.description

    def redo(self) -> str | None:
        if not self._redo:
            return None
        cmd = self._redo.pop()
        try:
            cmd.redo()
        except Exception:
            self._redo.append(cmd)
            raise
        self._undo.append(cmd)
        self._notify()
        return cmd.description

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()
        self._clean_top = None  # пустой стек = clean
        self._notify()

    def history_labels(self) -> list[str]:
        """Список описаний для UI (от старых к новым)."""
        return [c.description for c in self._undo]
