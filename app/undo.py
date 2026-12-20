"""Стек отмены/повтора, команды блоков/изделия/помещения и единый фасад app.undo."""

from __future__ import annotations

from typing import Any, Callable

from app.undo_base import Command, UndoStack
from app.undo_guide_cmds import (
    AddGuideCommand,
    AddGuidesBatchCommand,
    ClearAllGuidesCommand,
    ClearPlaneGuidesCommand,
    RemoveGuideCommand,
    UpdateGuideCommand,
)
from app.undo_joint_cmds import (
    AddAssocRefCommand,
    AddJointCommand,
    DeleteAssocRefCommand,
    DeleteJointCommand,
    EditAssocRefCommand,
    EditJointCommand,
    PlaceJointFastenerCommand,
)
from app.undo_panel_cmds import (
    AddPanelCommand,
    DeleteItemsCommand,
    EditPropertyCommand,
    MovePanelCommand,
    ReplaceBlocksCommand,
    ResizePanelCommand,
    SetHolesCommand,
    SetPanelModifiersCommand,
)
from domain.relations import (
    reapply_blocks_relations,
    reapply_panel_block_features as _reapply_panel_block_joints,
)

__all__ = [
    "AddAssocRefCommand", "AddGuideCommand", "AddGuidesBatchCommand",
    "AddJointCommand", "AddMultiplePanelsCommand",
    "AddPanelCommand", "ClearAllGuidesCommand", "ClearPlaneGuidesCommand",
    "Command", "CreateBlockCommand", "DeleteAssocRefCommand",
    "DeleteItemsCommand", "DeleteJointCommand", "EditAssocRefCommand",
    "EditJointCommand", "EditProductParamsCommand", "EditPropertyCommand",
    "EditRoomWorkspaceCommand", "MovePanelCommand", "PasteBlocksCommand",
    "PlaceJointFastenerCommand", "RemoveGuideCommand", "ReplaceBlocksCommand",
    "ResizePanelCommand", "SetHolesCommand", "SetPanelModifiersCommand",
    "UndoStack", "UpdateGuideCommand", "_clone_product_state",
    "_clone_room_workspace_state", "_reapply_panel_block_joints",
]


class PasteBlocksCommand(Command):
    """Вставка клонированных блоков и свободных панелей (Ctrl+V).

    Свободные панели (контейнеры с ``is_root=True``) вставляются напрямую в
    корневой блок сцены без создания отдельного видимого блока «Копия».
    Явные пользовательские блоки (``is_root=False``) добавляются как блоки.
    """

    def __init__(self, blocks: list, new_blocks: list, description: str = "Вставка"):
        super().__init__(description)
        self.blocks = blocks
        self.new_blocks = list(new_blocks)
        self._appended_blocks: list = []
        self._merged_root_block: Any = None
        self._created_root_block: bool = False
        self._merged_panels: list = []
        self._merged_joints: list = []
        self._merged_assocs: list = []

    def redo(self) -> None:
        from models.panel import bind_scene_blocks, ensure_root_block

        self._appended_blocks.clear()
        self._merged_panels.clear()
        self._merged_joints.clear()
        self._merged_assocs.clear()
        self._merged_root_block = None
        self._created_root_block = False

        for b in self.new_blocks:
            if getattr(b, "is_root", False):
                existing_root = next(
                    (x for x in self.blocks if getattr(x, "is_root", False)),
                    None,
                )
                if existing_root is None:
                    root = ensure_root_block(self.blocks)
                    self._created_root_block = True
                else:
                    root = existing_root
                self._merged_root_block = root

                for p in list(getattr(b, "panels", []) or []):
                    p._block = root
                    p.pos_num = ""
                    p.selected = True
                    if p not in root.panels:
                        root.panels.append(p)
                    self._merged_panels.append(p)
                for jr in list(getattr(b, "joints", []) or []):
                    if jr not in root.joints:
                        root.joints.append(jr)
                    self._merged_joints.append(jr)
                for ar in list(getattr(b, "assoc_refs", []) or []):
                    if ar not in root.assoc_refs:
                        root.assoc_refs.append(ar)
                    self._merged_assocs.append(ar)
            else:
                if b not in self.blocks:
                    self.blocks.append(b)
                self._appended_blocks.append(b)
                for p in getattr(b, "panels", []) or []:
                    p._block = b
                    p.selected = True
                b.selected = True

        bind_scene_blocks(self.blocks)
        if any(getattr(b, "joints", None) for b in self.blocks):
            from domain.joint import apply_joints_in_blocks

            apply_joints_in_blocks(self.blocks)
        elif any(getattr(b, "assoc_refs", None) for b in self.blocks):
            from domain.assoc import apply_assoc_refs_in_blocks

            apply_assoc_refs_in_blocks(self.blocks)

    def undo(self) -> None:
        from models.panel import bind_scene_blocks

        for b in self._appended_blocks:
            if b in self.blocks:
                self.blocks.remove(b)
            b.selected = False
            for p in getattr(b, "panels", []) or []:
                p.selected = False

        root = self._merged_root_block
        if root is not None:
            for p in self._merged_panels:
                p.selected = False
                if p in root.panels:
                    root.panels.remove(p)
            for jr in self._merged_joints:
                if jr in getattr(root, "joints", []):
                    root.joints.remove(jr)
            for ar in self._merged_assocs:
                if ar in getattr(root, "assoc_refs", []):
                    root.assoc_refs.remove(ar)
            if (
                self._created_root_block
                and root in self.blocks
                and not root.panels
                and not getattr(root, "joints", None)
                and not getattr(root, "assoc_refs", None)
            ):
                self.blocks.remove(root)

        bind_scene_blocks(self.blocks)


class CreateBlockCommand(Command):
    """Объединение выбранных панелей в новый пользовательский блок с Undo/Redo."""

    def __init__(
        self,
        blocks: list,
        panels: list,
        name: str,
        *,
        is_assembly: bool = False,
        description: str | None = None,
    ):
        clean_name = (name or "Новый блок").strip() or "Новый блок"
        super().__init__(description or f"Создать блок: {clean_name}")
        self.blocks = blocks
        self.name = clean_name
        self.is_assembly = bool(is_assembly)
        self.new_block: Any = None

        # Фиксируем исходное положение каждой панели (блок, индекс, pos_num)
        self._records: list[tuple[Any, int, Any, str]] = []
        seen_ids: set[int] = set()
        for p in panels or []:
            if p is None or id(p) in seen_ids:
                continue
            owner = None
            idx = -1
            for b in self.blocks:
                b_panels = getattr(b, "panels", []) or []
                if p in b_panels:
                    owner = b
                    idx = b_panels.index(p)
                    break
            if owner is not None:
                seen_ids.add(id(p))
                self._records.append((owner, idx, p, str(getattr(p, "pos_num", "") or "")))

    def redo(self) -> None:
        from models.panel import Block, assign_block_positions, bind_scene_blocks

        if not self._records:
            return
        if self.new_block is None:
            self.new_block = Block(
                self.name,
                pos_num="",
                code="",
                is_assembly=self.is_assembly,
                is_root=False,
            )
        else:
            self.new_block.panels.clear()
            self.new_block.is_assembly = self.is_assembly

        for b in self.blocks:
            b.selected = False
            for existing in getattr(b, "panels", []) or []:
                existing.selected = False

        for owner, _idx, p, _old_pos in self._records:
            if p in owner.panels:
                owner.panels.remove(p)
            p._block = self.new_block
            p.selected = False
            self.new_block.panels.append(p)

        if self.new_block not in self.blocks:
            self.blocks.append(self.new_block)

        assign_block_positions(self.new_block, self.blocks)
        self.new_block.selected = True
        bind_scene_blocks(self.blocks)

    def undo(self) -> None:
        from models.panel import bind_scene_blocks

        if self.new_block is None or not self._records:
            return
        self.new_block.selected = False
        if self.new_block in self.blocks:
            self.blocks.remove(self.new_block)
        self.new_block.panels.clear()

        for b in self.blocks:
            b.selected = False
            for existing in getattr(b, "panels", []) or []:
                existing.selected = False

        # Возвращаем панели в исходные блоки в порядке исходных индексов
        for owner, idx, p, old_pos in sorted(self._records, key=lambda rec: rec[1]):
            if owner not in self.blocks:
                self.blocks.append(owner)
            p._block = owner
            p.pos_num = old_pos
            p.selected = True
            if p not in owner.panels:
                owner.panels.insert(min(max(0, idx), len(owner.panels)), p)

        bind_scene_blocks(self.blocks)


class AddMultiplePanelsCommand(Command):
    """Добавление пачки панелей (Зеркальная копия / Линейный массив) за один шаг Undo/Redo."""

    def __init__(self, blocks: list, block, panels: list, description: str = "Массив деталей"):
        super().__init__(description)
        self.blocks = blocks
        self.block = block
        self.panels = list(panels)
        self._block_was_missing = False

    def redo(self) -> None:
        from models.panel import bind_scene_blocks

        if self.block not in self.blocks:
            self.blocks.append(self.block)
            self._block_was_missing = True
        for b in self.blocks:
            b.selected = False
            for existing in getattr(b, "panels", []) or []:
                existing.selected = False
        for p in self.panels:
            p._block = self.block
            if p not in self.block.panels:
                self.block.panels.append(p)
            p.selected = True
        bind_scene_blocks(self.blocks)
        reapply_blocks_relations(self.blocks)

    def undo(self) -> None:
        from models.panel import bind_scene_blocks

        for p in self.panels:
            p.selected = False
            if p in self.block.panels:
                self.block.panels.remove(p)
        if self._block_was_missing and self.block in self.blocks and not self.block.panels:
            self.blocks.remove(self.block)
        bind_scene_blocks(self.blocks)
        reapply_blocks_relations(self.blocks)


def _clone_product_state(state: dict) -> dict:
    """Глубокая копия параметров изделия (наименование, номер заказа, габаритная рамка)."""
    from models.bounding_frame import BoundingFrame

    out: dict[str, Any] = {
        "name": str(state.get("name", "") or ""),
        "order_number": str(state.get("order_number", "") or ""),
    }
    bf = state.get("bounding_frame")
    if isinstance(bf, BoundingFrame):
        out["bounding_frame"] = bf.clone()
    elif isinstance(bf, dict):
        out["bounding_frame"] = BoundingFrame.from_dict(bf)
    else:
        out["bounding_frame"] = None
    return out


class EditProductParamsCommand(Command):
    """Изменение параметров изделия (наименование, номер заказа, габаритная рамка).

    Гарантирует инвариант: существующие панели и блоки сцены НЕ перемещаются,
    НЕ масштабируются и НЕ перестраиваются.
    """

    def __init__(
        self,
        old_state: dict,
        new_state: dict,
        apply_fn: Callable[[dict], None],
        description: str = "Параметры изделия",
    ):
        super().__init__(description)
        self._old_state = _clone_product_state(old_state)
        self._new_state = _clone_product_state(new_state)
        self._apply_fn = apply_fn

    def redo(self) -> None:
        self._apply_fn(_clone_product_state(self._new_state))

    def undo(self) -> None:
        self._apply_fn(_clone_product_state(self._old_state))


def _clone_room_workspace_state(ws):
    """Глубокая копия состояния рабочего пространства помещения."""
    from models.room_frame import RoomWorkspace

    if isinstance(ws, RoomWorkspace):
        return ws.clone()
    if isinstance(ws, dict):
        return RoomWorkspace.from_dict(ws)
    return None


class EditRoomWorkspaceCommand(Command):
    """Обратимое изменение геометрии помещения, проёмов, препятствий или расстановки мебели."""

    def __init__(
        self,
        old_workspace,
        new_workspace,
        apply_fn: Callable[[object], None],
        description: str = "Изменение помещения",
    ):
        super().__init__(description)
        self._old_ws = _clone_room_workspace_state(old_workspace)
        self._new_ws = _clone_room_workspace_state(new_workspace)
        self._apply_fn = apply_fn

    def redo(self) -> None:
        self._apply_fn(_clone_room_workspace_state(self._new_ws))

    def undo(self) -> None:
        self._apply_fn(_clone_room_workspace_state(self._old_ws))



