"""Команды Undo/Redo для стыков (JointRecord) и ассоциативных ссылок (AssocRef)."""

from __future__ import annotations

import copy
from typing import Any

from app.undo_base import Command
from domain.assoc import AssocRef, apply_assoc_refs
from domain.joint import JointRecord, apply_joints, apply_joints_in_blocks


class PlaceJointFastenerCommand(Command):
    """Ставит отверстия присадки на панелях по стыку и регистрирует JointRecord в block.joints (п. 3.1)."""

    def __init__(
        self,
        panel_a,
        holes_a_old,
        holes_a_new,
        panel_b,
        holes_b_old,
        holes_b_new,
        description: str = "Крепёж по стыку",
        *,
        block=None,
        joint_record=None,
        panel_c=None,
        holes_c_old=None,
        holes_c_new=None,
    ):
        super().__init__(description)
        self.panel_a = panel_a
        self.panel_b = panel_b
        self.panel_c = panel_c
        self.holes_a_old = [tuple(h) for h in holes_a_old]
        self.holes_a_new = [tuple(h) for h in holes_a_new]
        self.holes_b_old = [tuple(h) for h in holes_b_old]
        self.holes_b_new = [tuple(h) for h in holes_b_new]
        self.holes_c_old = [tuple(h) for h in holes_c_old] if holes_c_old is not None else (
            [tuple(h) for h in (getattr(panel_c, "holes", []) or [])] if panel_c is not None else []
        )
        self.holes_c_new = [tuple(h) for h in holes_c_new] if holes_c_new is not None else list(self.holes_c_old)
        self.issues_a_new = list(getattr(panel_a, "fastener_issues", []) or [])
        self.issues_b_new = list(getattr(panel_b, "fastener_issues", []) or [])
        self.issues_a_old = list(self.issues_a_new) if holes_a_old else []
        self.issues_b_old = list(self.issues_b_new) if holes_b_old else []
        self.block = block if block is not None else (
            getattr(panel_a, "_block", None) or getattr(panel_b, "_block", None)
        )
        self.joint_record = joint_record
        self._jmap_a_old = copy.deepcopy(getattr(panel_a, "joint_hole_map", {}) or {})
        self._jmap_b_old = copy.deepcopy(getattr(panel_b, "joint_hole_map", {}) or {})
        self._jmap_c_old = copy.deepcopy(getattr(panel_c, "joint_hole_map", {}) or {}) if panel_c is not None else {}

    def redo(self) -> None:
        if self.joint_record is not None and self.block is not None:

            if not hasattr(self.block, "joints") or self.block.joints is None:
                self.block.joints = []
            rec_uid = str(getattr(self.joint_record, "uid", ""))
            for idx, existing in enumerate(self.block.joints):
                if str(getattr(existing, "uid", "")) == rec_uid:
                    self.block.joints[idx] = self.joint_record
                    break
            else:
                self.block.joints.append(self.joint_record)
            apply_joints(self.block)
            return

        self.panel_a.holes = [tuple(h) for h in self.holes_a_new]
        self.panel_b.holes = [tuple(h) for h in self.holes_b_new]
        if self.panel_c is not None:
            self.panel_c.holes = [tuple(h) for h in self.holes_c_new]
        if hasattr(self.panel_a, "fastener_issues"):
            self.panel_a.fastener_issues = list(self.issues_a_new)
        if hasattr(self.panel_b, "fastener_issues"):
            self.panel_b.fastener_issues = list(self.issues_b_new)
        self.panel_a.rebuild_geometry()
        self.panel_b.rebuild_geometry()
        if self.panel_c is not None:
            self.panel_c.rebuild_geometry()

    def undo(self) -> None:
        if self.joint_record is not None and self.block is not None and hasattr(self.block, "joints"):
            rec_uid = str(getattr(self.joint_record, "uid", ""))
            self.block.joints = [
                jr for jr in self.block.joints if str(getattr(jr, "uid", "")) != rec_uid
            ]
        self.panel_a.holes = [tuple(h) for h in self.holes_a_old]
        self.panel_b.holes = [tuple(h) for h in self.holes_b_old]
        if self.panel_c is not None:
            self.panel_c.holes = [tuple(h) for h in self.holes_c_old]
        if hasattr(self.panel_a, "joint_hole_map"):
            self.panel_a.joint_hole_map = copy.deepcopy(self._jmap_a_old)
        if hasattr(self.panel_b, "joint_hole_map"):
            self.panel_b.joint_hole_map = copy.deepcopy(self._jmap_b_old)
        if self.panel_c is not None and hasattr(self.panel_c, "joint_hole_map"):
            self.panel_c.joint_hole_map = copy.deepcopy(self._jmap_c_old)
        if hasattr(self.panel_a, "fastener_issues"):
            self.panel_a.fastener_issues = list(self.issues_a_old)
        if hasattr(self.panel_b, "fastener_issues"):
            self.panel_b.fastener_issues = list(self.issues_b_old)
        self.panel_a.rebuild_geometry()
        self.panel_b.rebuild_geometry()
        if self.panel_c is not None:
            self.panel_c.rebuild_geometry()


class AddJointCommand(Command):
    """Добавление параметрического стыка JointRecord в блок с поддержкой Undo/Redo (п. 3.1)."""

    def __init__(self, block, joint_record, description: str = "Добавление стыка"):
        super().__init__(description)
        self.block = block
        self.joint_record = joint_record

    def redo(self) -> None:

        if not hasattr(self.block, "joints") or self.block.joints is None:
            self.block.joints = []
        rec_uid = str(getattr(self.joint_record, "uid", ""))
        for idx, existing in enumerate(self.block.joints):
            if str(getattr(existing, "uid", "")) == rec_uid:
                self.block.joints[idx] = self.joint_record
                break
        else:
            self.block.joints.append(self.joint_record)
        apply_joints(self.block)

    def undo(self) -> None:

        if hasattr(self.block, "joints") and self.block.joints is not None:
            rec_uid = str(getattr(self.joint_record, "uid", ""))
            self.block.joints = [
                jr for jr in self.block.joints if str(getattr(jr, "uid", "")) != rec_uid
            ]
        apply_joints(self.block)


class EditJointCommand(Command):
    """Изменение пресета и параметров параметрического стыка с поддержкой Undo/Redo (п. 3.1)."""

    def __init__(
        self,
        block,
        joint_uid: str,
        old_state: dict,
        new_state: dict,
        description: str = "Параметры стыка",
    ):
        super().__init__(description)
        self.block = block
        self.joint_uid = str(joint_uid or "").strip()
        self.old_state = copy.deepcopy(old_state)
        self.new_state = copy.deepcopy(new_state)

    def can_merge_with(self, next_cmd: Command) -> bool:
        return (
            isinstance(next_cmd, EditJointCommand)
            and next_cmd.block is self.block
            and next_cmd.joint_uid == self.joint_uid
        )

    def merge_with(self, next_cmd: Command) -> None:
        if isinstance(next_cmd, EditJointCommand):
            self.new_state = copy.deepcopy(next_cmd.new_state)

    def _apply_state(self, state: dict) -> None:

        joints = getattr(self.block, "joints", None) or []
        for idx, jr in enumerate(joints):
            if str(getattr(jr, "uid", "")) == self.joint_uid:
                updated = JointRecord.from_dict(state)
                updated.uid = self.joint_uid
                joints[idx] = updated
                break
        apply_joints(self.block)

    def redo(self) -> None:
        self._apply_state(self.new_state)

    def undo(self) -> None:
        self._apply_state(self.old_state)


class DeleteJointCommand(Command):
    """Удаление параметрического стыка (и его отверстий) с поддержкой Undo/Redo (п. 3.1)."""

    def __init__(self, block, joint_uid: str, description: str = "Удаление стыка"):
        super().__init__(description)
        self.block = block
        self.joint_uid = str(joint_uid or "").strip()
        self._removed_index: int = -1
        self._removed_record = None
        for idx, jr in enumerate(getattr(block, "joints", None) or []):
            if str(getattr(jr, "uid", "")) == self.joint_uid:
                self._removed_index = idx
                self._removed_record = copy.deepcopy(jr)
                break

    def redo(self) -> None:

        if hasattr(self.block, "joints") and self.block.joints is not None:
            for idx, jr in enumerate(self.block.joints):
                if str(getattr(jr, "uid", "")) == self.joint_uid:
                    self._removed_index = idx
                    self._removed_record = copy.deepcopy(jr)
                    break
            self.block.joints = [
                jr for jr in self.block.joints if str(getattr(jr, "uid", "")) != self.joint_uid
            ]
        apply_joints(self.block)

    def undo(self) -> None:

        if self._removed_record is None:
            return
        if not hasattr(self.block, "joints") or self.block.joints is None:
            self.block.joints = []
        rec_copy = copy.deepcopy(self._removed_record)
        if not any(str(getattr(jr, "uid", "")) == self.joint_uid for jr in self.block.joints):
            ins_idx = (
                min(max(0, self._removed_index), len(self.block.joints))
                if self._removed_index >= 0
                else len(self.block.joints)
            )
            self.block.joints.insert(ins_idx, rec_copy)
        apply_joints(self.block)


class AddAssocRefCommand(Command):
    """Добавление ассоциативной ссылки AssocRef в блок с Undo/Redo."""

    def __init__(self, block, assoc_ref, description: str = "Ассоциативная ссылка"):
        super().__init__(description)
        self.block = block
        self.assoc_ref = assoc_ref

    def redo(self) -> None:

        if not hasattr(self.block, "assoc_refs") or self.block.assoc_refs is None:
            self.block.assoc_refs = []
        rec_uid = str(getattr(self.assoc_ref, "uid", ""))
        for idx, existing in enumerate(self.block.assoc_refs):
            if str(getattr(existing, "uid", "")) == rec_uid:
                self.block.assoc_refs[idx] = self.assoc_ref
                break
        else:
            self.block.assoc_refs.append(self.assoc_ref)
        apply_assoc_refs(self.block)

    def undo(self) -> None:

        if hasattr(self.block, "assoc_refs") and self.block.assoc_refs is not None:
            rec_uid = str(getattr(self.assoc_ref, "uid", ""))
            self.block.assoc_refs = [
                r for r in self.block.assoc_refs if str(getattr(r, "uid", "")) != rec_uid
            ]
        apply_assoc_refs(self.block)


class EditAssocRefCommand(Command):
    """Изменение параметров AssocRef (грань, u/v, диаметр…) с Undo/Redo."""

    def __init__(
        self,
        block,
        assoc_uid: str,
        old_state: dict,
        new_state: dict,
        description: str = "Параметры ассоциации",
    ):
        super().__init__(description)
        self.block = block
        self.assoc_uid = str(assoc_uid or "").strip()
        self.old_state = copy.deepcopy(old_state)
        self.new_state = copy.deepcopy(new_state)

    def can_merge_with(self, next_cmd: Command) -> bool:
        return (
            isinstance(next_cmd, EditAssocRefCommand)
            and next_cmd.block is self.block
            and next_cmd.assoc_uid == self.assoc_uid
        )

    def merge_with(self, next_cmd: Command) -> None:
        if isinstance(next_cmd, EditAssocRefCommand):
            self.new_state = copy.deepcopy(next_cmd.new_state)

    def _apply_state(self, state: dict) -> None:

        refs = getattr(self.block, "assoc_refs", None) or []
        for idx, ref in enumerate(refs):
            if str(getattr(ref, "uid", "")) == self.assoc_uid:
                updated = AssocRef.from_dict(state)
                updated.uid = self.assoc_uid
                refs[idx] = updated
                break
        apply_assoc_refs(self.block)

    def redo(self) -> None:
        self._apply_state(self.new_state)

    def undo(self) -> None:
        self._apply_state(self.old_state)


class DeleteAssocRefCommand(Command):
    """Удаление ассоциативной ссылки и её отверстий с Undo/Redo."""

    def __init__(self, block, assoc_uid: str, description: str = "Удаление ассоциации"):
        super().__init__(description)
        self.block = block
        self.assoc_uid = str(assoc_uid or "").strip()
        self._removed_index: int = -1
        self._removed_record = None
        for idx, ref in enumerate(getattr(block, "assoc_refs", None) or []):
            if str(getattr(ref, "uid", "")) == self.assoc_uid:
                self._removed_index = idx
                # Снимок через to_dict, чтобы не делить мутабельный params

                if isinstance(ref, AssocRef):
                    self._removed_record = AssocRef.from_dict(ref.to_dict())
                elif isinstance(ref, dict):
                    self._removed_record = AssocRef.from_dict(ref)
                else:
                    self._removed_record = copy.deepcopy(ref)
                break

    def redo(self) -> None:

        if hasattr(self.block, "assoc_refs") and self.block.assoc_refs is not None:
            for idx, ref in enumerate(self.block.assoc_refs):
                if str(getattr(ref, "uid", "")) == self.assoc_uid:
                    self._removed_index = idx
                    if isinstance(ref, AssocRef):
                        self._removed_record = AssocRef.from_dict(ref.to_dict())
                    elif isinstance(ref, dict):
                        self._removed_record = AssocRef.from_dict(ref)
                    else:
                        self._removed_record = copy.deepcopy(ref)
                    break
            self.block.assoc_refs = [
                r for r in self.block.assoc_refs if str(getattr(r, "uid", "")) != self.assoc_uid
            ]
        apply_assoc_refs(self.block)

    def undo(self) -> None:

        if self._removed_record is None:
            return
        if not hasattr(self.block, "assoc_refs") or self.block.assoc_refs is None:
            self.block.assoc_refs = []
        if isinstance(self._removed_record, AssocRef):
            rec_copy = AssocRef.from_dict(self._removed_record.to_dict())
        elif isinstance(self._removed_record, dict):
            rec_copy = AssocRef.from_dict(self._removed_record)
        else:
            rec_copy = copy.deepcopy(self._removed_record)
        if not any(str(getattr(r, "uid", "")) == self.assoc_uid for r in self.block.assoc_refs):
            ins_idx = (
                min(max(0, self._removed_index), len(self.block.assoc_refs))
                if self._removed_index >= 0
                else len(self.block.assoc_refs)
            )
            self.block.assoc_refs.insert(ins_idx, rec_copy)
        apply_assoc_refs(self.block)


class BatchPlaceJointsCommand(Command):
    """Пакетная установка стыков (авторасстановка крепежа) одним шагом Undo/Redo."""

    def __init__(
        self,
        blocks: list[Any],
        records: list[tuple[Any, JointRecord]],
        description: str = "Авторасстановка крепежа",
    ):
        super().__init__(description)
        self.blocks = blocks
        self.records: list[tuple[Any, JointRecord]] = [
            (
                blk,
                JointRecord.from_dict(copy.deepcopy(rec.to_dict()))
                if isinstance(rec, JointRecord)
                else JointRecord.from_dict(copy.deepcopy(rec)),
            )
            for blk, rec in (records or [])
            if blk is not None and rec is not None
        ]

    def redo(self) -> None:
        for blk, rec in self.records:
            if not hasattr(blk, "joints") or blk.joints is None:
                blk.joints = []
            rec_uid = str(getattr(rec, "uid", ""))
            rec_copy = JointRecord.from_dict(copy.deepcopy(rec.to_dict()))
            for idx, existing in enumerate(blk.joints):
                if str(getattr(existing, "uid", "")) == rec_uid:
                    blk.joints[idx] = rec_copy
                    break
            else:
                blk.joints.append(rec_copy)
        apply_joints_in_blocks(self.blocks)

    def undo(self) -> None:
        uids_by_block: dict[int, set[str]] = {}
        blocks_by_id: dict[int, Any] = {}
        for blk, rec in self.records:
            bid = id(blk)
            blocks_by_id[bid] = blk
            uids_by_block.setdefault(bid, set()).add(str(getattr(rec, "uid", "")))
        for bid, uids in uids_by_block.items():
            blk = blocks_by_id[bid]
            if hasattr(blk, "joints") and blk.joints is not None:
                blk.joints = [
                    jr for jr in blk.joints if str(getattr(jr, "uid", "")) not in uids
                ]
        apply_joints_in_blocks(self.blocks)
