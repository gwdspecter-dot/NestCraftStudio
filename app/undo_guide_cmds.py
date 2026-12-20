"""Команды Undo/Redo для вспомогательных направляющих (Guide Lines).

Слой ``app/``: оркестрация операций ``GuideManager`` через ``UndoStack``.
"""

from __future__ import annotations

from app.undo_base import Command
from domain.guides import GuideManager
from models.guide import GuideLine


class AddGuideCommand(Command):
    """Добавление одной направляющей с поддержкой отмены и повтора."""

    def __init__(
        self,
        manager: GuideManager,
        guide: GuideLine,
        description: str = "Добавить направляющую",
    ) -> None:
        super().__init__(description)
        self.manager = manager
        self.guide = guide.clone()
        self._saved: GuideLine | None = None

    def redo(self) -> None:
        self._saved = self.manager.add_guide(self.guide)

    def undo(self) -> None:
        gid = self._saved.id if self._saved is not None else self.guide.id
        self.manager.remove_guide(gid)


class AddGuidesBatchCommand(Command):
    """Пакетное добавление группы направляющих (например, команда ``/N``) одной записью в истории."""

    def __init__(
        self,
        manager: GuideManager,
        guides: list[GuideLine],
        description: str = "Добавить направляющие",
    ) -> None:
        super().__init__(description)
        self.manager = manager
        self.guides = [g.clone() for g in guides]
        self._added_ids: list[str] = []

    def redo(self) -> None:
        added = self.manager.add_guides_batch(self.guides)
        self._added_ids = [g.id for g in added]

    def undo(self) -> None:
        for gid in self._added_ids or [g.id for g in self.guides]:
            self.manager.remove_guide(gid)


class RemoveGuideCommand(Command):
    """Удаление одной направляющей по идентификатору."""

    def __init__(
        self,
        manager: GuideManager,
        guide_id: str,
        description: str = "Удалить направляющую",
    ) -> None:
        super().__init__(description)
        self.manager = manager
        self.guide_id = str(guide_id)
        self._removed: GuideLine | None = None

    def redo(self) -> None:
        removed = self.manager.remove_guide(self.guide_id)
        if removed is not None:
            self._removed = removed

    def undo(self) -> None:
        if self._removed is not None:
            self.manager.add_guide(self._removed, quantize_angle=False)


class UpdateGuideCommand(Command):
    """Изменение параметров существующей направляющей."""

    def __init__(
        self,
        manager: GuideManager,
        old_guide: GuideLine,
        new_guide: GuideLine,
        description: str = "Изменить направляющую",
    ) -> None:
        super().__init__(description)
        self.manager = manager
        self.old_guide = old_guide.clone()
        self.new_guide = new_guide.clone()

    def redo(self) -> None:
        self.manager.remove_guide(self.old_guide.id)
        self.manager.add_guide(self.new_guide)

    def undo(self) -> None:
        self.manager.remove_guide(self.new_guide.id)
        self.manager.add_guide(self.old_guide, quantize_angle=False)


class ClearPlaneGuidesCommand(Command):
    """Удаление всех направляющих текущей плоскости ``plane_id`` одной записью Undo/Redo."""

    def __init__(
        self,
        manager: GuideManager,
        plane_id: str,
        description: str = "Очистить направляющие плоскости",
    ) -> None:
        super().__init__(description)
        self.manager = manager
        self.plane_id = str(plane_id)
        self._removed: list[GuideLine] = []

    def redo(self) -> None:
        removed = self.manager.clear_plane(self.plane_id)
        if removed:
            self._removed = removed

    def undo(self) -> None:
        if self._removed:
            self.manager.add_guides_batch(self._removed, quantize_angle=False)


class ClearAllGuidesCommand(Command):
    """Очистка всех направляющих во всех плоскостях одной записью Undo/Redo."""

    def __init__(
        self,
        manager: GuideManager,
        description: str = "Очистить все направляющие",
    ) -> None:
        super().__init__(description)
        self.manager = manager
        self._removed: list[GuideLine] = []

    def redo(self) -> None:
        removed = self.manager.clear_all()
        if removed:
            self._removed = removed

    def undo(self) -> None:
        if self._removed:
            self.manager.add_guides_batch(self._removed, quantize_angle=False)
