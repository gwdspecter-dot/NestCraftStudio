"""Координаты, обновление структуры, выбор стыков/ассоциаций/отверстий и редактирование свойств."""

from __future__ import annotations

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QMessageBox
from app.undo import (
    CreateBlockCommand,
    DeleteAssocRefCommand,
    DeleteJointCommand,
    EditAssocRefCommand,
    EditJointCommand,
    EditPropertyCommand,
    MovePanelCommand,
    MovePanelsCommand,
    SetPanelModifiersCommand,
)
from cad.guide_math import snap_round
from domain.formula import context_vars_from_object, eval_math_expression
from domain.joint import is_single_joint_record
from models.panel import Panel, bind_scene_blocks
from ui.product_dialogs import CreateBlockDialog


class MainWindowSelectionPropsMixin:
    """Координаты, обновление структуры, выбор стыков/ассоциаций/отверстий и редактирование свойств."""

    def _update_coord_boxes(self, x: float, y: float, z: float):
        """Обновляет поля X, Y, Z на верхней панели при выборе или сдвиге детали"""
        self.coord_edits["X"].setText(f"{x:.1f}")
        self.coord_edits["Y"].setText(f"{y:.1f}")
        self.coord_edits["Z"].setText(f"{z:.1f}")

    def _apply_coord_boxes(self):
        """Позволяет вбить X, Y, Z (или формулу: 600 - 16, += 50) прямо в верхнюю панель и нажать Enter"""
        vp = self.workspace.current_viewport()
        if not vp:
            return
        movable_panels, movable_blocks = (
            vp._collect_movable_selection()
            if hasattr(vp, "_collect_movable_selection")
            else (vp.get_selected_panels(), [])
        )
        if not movable_panels:
            return
        sel = movable_panels[0]
        import math
        try:
            def _coord(s: str, cur_val: float) -> float:
                env = context_vars_from_object(sel, current_value=cur_val)
                v = snap_round(eval_math_expression(s, current_value=cur_val, variables=env))
                if not math.isfinite(v) or v < -50000.0 or v > 50000.0:
                    raise ValueError("coord out of range")
                return v

            nx = _coord(self.coord_edits["X"].text(), float(sel.x))
            ny = _coord(self.coord_edits["Y"].text(), float(sel.y))
            nz = _coord(self.coord_edits["Z"].text(), float(sel.z))
            old_xyz = (float(sel.x), float(sel.y), float(sel.z))
            if (nx, ny, nz) != old_xyz:
                dx, dy, dz = nx - old_xyz[0], ny - old_xyz[1], nz - old_xyz[2]
                if len(movable_panels) == 1 and not movable_blocks:
                    vp.undo_stack.push(MovePanelCommand(sel, old_xyz, (nx, ny, nz)), execute=True)
                else:
                    old_positions = [(float(p.x), float(p.y), float(p.z)) for p in movable_panels]
                    new_positions = [(ox + dx, oy + dy, oz + dz) for ox, oy, oz in old_positions]
                    vp.undo_stack.push(
                        MovePanelsCommand(
                            movable_panels,
                            old_positions,
                            new_positions,
                            moved_blocks=movable_blocks,
                        ),
                        execute=True,
                    )
            self._update_coord_boxes(sel.x, sel.y, sel.z)
            self.properties_dock.show_object_properties(sel)
            vp.update()
        except (ValueError, TypeError, OverflowError):
            # Откат полей к текущим координатам детали
            self._update_coord_boxes(sel.x, sel.y, sel.z)

    def _refresh_structure(self):
        vp = self.workspace.current_viewport()
        if vp:
            bind_scene_blocks(vp.blocks)
            if hasattr(vp, "_rebuild_scene_gpu_ids"):
                vp._rebuild_scene_gpu_ids()
            if getattr(vp, "workspace_mode", "product") == "room" and getattr(vp, "room_workspace", None) is not None:
                self.structure_dock.load_room_structure(
                    vp.title,
                    vp.room_workspace,
                    order_number=self.order_number,
                    blocks=vp.blocks,
                )
            else:
                self.structure_dock.load_structure(
                    vp.title, vp.blocks, order_number=self.order_number
                )
            self.properties_dock.assoc_panel.load_assocs(vp.blocks)
            prop_mode = self.properties_dock.active_mode()
            if prop_mode == "single_fastener":
                sf_target = getattr(self.properties_dock, "_single_fastener_target", None)
                if sf_target is not None:
                    sf_blk, sf_uid = sf_target
                    owner_blk, rec = self._find_joint_record_in_scene(vp.blocks, sf_blk, sf_uid)
                    if owner_blk is not None and rec is not None and is_single_joint_record(rec):
                        self.properties_dock.show_single_fastener_properties(owner_blk, sf_uid, vp.blocks)
                        self.structure_dock.highlight_joint(sf_uid)
                    else:
                        self.properties_dock.show_object_properties(None)
            elif prop_mode == "joints":
                j_blk, j_uid = self.properties_dock.current_joint_ref()
                if j_uid:
                    owner_blk, rec = self._find_joint_record_in_scene(vp.blocks, j_blk, j_uid)
                    if owner_blk is not None and rec is not None and not is_single_joint_record(rec):
                        self.properties_dock.show_joint_properties(owner_blk, j_uid, vp.blocks)
                        self.structure_dock.highlight_joint(j_uid)
                    else:
                        self.properties_dock.show_object_properties(None)
            elif prop_mode == "joint_fastener":
                jf_target = getattr(self.properties_dock, "_joint_fastener_target", None)
                if jf_target is not None:
                    jf_blk, jf_uid, jf_idx = jf_target
                    owner_blk, rec = self._find_joint_record_in_scene(vp.blocks, jf_blk, jf_uid)
                    if owner_blk is not None and rec is not None:
                        self.properties_dock.show_joint_fastener_properties(
                            owner_blk, jf_uid, jf_idx, vp.blocks
                        )
                        self.structure_dock.highlight_joint_fastener(jf_uid, jf_idx)
                    else:
                        self.properties_dock.show_object_properties(None)
            self._refresh_issues_only()
            if hasattr(self, "_update_auto_fastener_action_visibility"):
                self._update_auto_fastener_action_visibility()

    @staticmethod
    def _find_joint_record_in_scene(blocks, block, joint_uid: str):
        """Ищет запись стыка/крепежа ``joint_uid`` в указанном блоке или среди всех блоков сцены."""
        target = str(joint_uid or "").strip()
        if not target:
            return None, None
        candidates = []
        if block is not None:
            candidates.append(block)
        for b in blocks or []:
            if b is not None and b is not block:
                candidates.append(b)
        for blk in candidates:
            if hasattr(blk, "get_joint_by_uid"):
                rec = blk.get_joint_by_uid(target)
                if rec is not None:
                    return blk, rec
            for raw in getattr(blk, "joints", None) or []:
                if str(getattr(raw, "uid", "")) == target:
                    return blk, raw
        return None, None

    def _on_structure_single_fastener_selected(self, block, joint_uid: str) -> None:
        """Клик по одиночному крепежу в структуре или 3D открывает его read-only свойства."""
        vp = self.workspace.current_viewport()
        if not vp or not joint_uid:
            return
        owner_blk, rec = self._find_joint_record_in_scene(vp.blocks, block, joint_uid)
        if owner_blk is None or rec is None:
            return
        for b in vp.blocks:
            b.selected = False
            for p in getattr(b, "panels", []):
                p.selected = False
        if hasattr(vp, "set_assoc_preview_point"):
            vp.set_assoc_preview_point(None)
        if hasattr(vp, "set_active_hole_owner"):
            vp.set_active_hole_owner(owner_blk, "joint", joint_uid)
        self.properties_dock.show()
        self.properties_dock.raise_()
        self.properties_dock.show_single_fastener_properties(owner_blk, joint_uid, vp.blocks)
        self.structure_dock.highlight_joint(joint_uid)
        vp.update()

    def _on_structure_joint_fastener_selected(
        self, block, joint_uid: str, fastener_index: int
    ) -> None:
        """Клик по дочернему крепежу внутри стыка открывает его read-only свойства без выделения панелей."""
        vp = self.workspace.current_viewport()
        if not vp or not joint_uid:
            return
        owner_blk, rec = self._find_joint_record_in_scene(vp.blocks, block, joint_uid)
        if owner_blk is None or rec is None:
            return
        for b in vp.blocks:
            b.selected = False
            for p in getattr(b, "panels", []):
                p.selected = False
        if hasattr(vp, "set_assoc_preview_point"):
            vp.set_assoc_preview_point(None)
        if hasattr(vp, "set_active_hole_owner"):
            vp.set_active_hole_owner(owner_blk, "joint", joint_uid)
        self.properties_dock.show()
        self.properties_dock.raise_()
        self.properties_dock.show_joint_fastener_properties(
            owner_blk, joint_uid, fastener_index, vp.blocks
        )
        self.structure_dock.highlight_joint_fastener(joint_uid, fastener_index)
        vp.update()

    def _on_structure_joint_selected(self, block, joint_uid: str) -> None:
        """Клик по стыку в структуре открывает свойства стыка в стиле БАЗИС (или одиночного крепежа)."""
        vp = self.workspace.current_viewport()
        if not vp or block is None or not joint_uid:
            return
        owner_blk, rec = self._find_joint_record_in_scene(vp.blocks, block, joint_uid)
        if owner_blk is not None and rec is not None and is_single_joint_record(rec):
            self._on_structure_single_fastener_selected(owner_blk, joint_uid)
            return
        if owner_blk is None or rec is None:
            return
        self.properties_dock.show()
        self.properties_dock.raise_()
        self.properties_dock.show_joint_properties(owner_blk, joint_uid, vp.blocks)
        self._on_joint_selected(owner_blk, joint_uid)

    def _on_structure_assoc_selected(self, block, assoc_uid: str) -> None:
        """Клик по ассоциации в структуре открывает панель ассоциаций в «Свойствах»."""
        vp = self.workspace.current_viewport()
        if not vp or block is None or not assoc_uid:
            return
        self.properties_dock.show()
        self.properties_dock.raise_()
        self.properties_dock.show_assoc_panel(vp.blocks, assoc_uid)
        self._on_assoc_selected(block, assoc_uid)

    def _on_multi_panels_selected(self, _panels: list) -> None:
        vp = self.workspace.current_viewport()
        if vp:
            vp.update()
        if hasattr(self, "_update_auto_fastener_action_visibility"):
            self._update_auto_fastener_action_visibility()

    def _on_create_block_requested(self, panels: list) -> None:
        """ПКМ в структуре модели → «Создать блок…»: диалог имени и признака сборочной единицы."""
        vp = self.workspace.current_viewport()
        if not vp or not panels:
            return
        user_blocks_count = sum(
            1 for b in vp.blocks if not getattr(b, "is_root", False)
        )
        dlg = CreateBlockDialog(
            default_name=f"Блок {user_blocks_count + 1}",
            panel_count=len(panels),
            parent=self,
        )
        if not dlg.exec():
            return
        params = dlg.get_block_params()
        cmd = CreateBlockCommand(
            vp.blocks,
            panels,
            params["name"],
            is_assembly=params["is_assembly"],
        )
        vp.undo_stack.push(cmd, execute=True)
        self._refresh_structure()
        if cmd.new_block is not None:
            self.structure_dock.highlight_object(cmd.new_block)
            self.properties_dock.show_object_properties(cmd.new_block)
        vp.update()
        asm_txt = "сборочная единица" if params["is_assembly"] else "без позиций"
        self.statusBar().showMessage(
            f"Создан блок «{params['name']}» ({len(panels)} эл., {asm_txt})",
            5000,
        )

    def _on_joint_selected(self, block, joint_uid: str) -> None:
        vp = self.workspace.current_viewport()
        if not vp or block is None:
            return
        owner_blk, rec = self._find_joint_record_in_scene(vp.blocks, block, joint_uid)
        if owner_blk is None or rec is None:
            return
        # Выделяем только сам стык — панели не выделяем, чтобы Delete удалял только стык.
        for b in vp.blocks:
            b.selected = False
            for p in getattr(b, "panels", []):
                p.selected = False
        if hasattr(vp, "set_assoc_preview_point"):
            vp.set_assoc_preview_point(None)
        if hasattr(vp, "set_active_hole_owner"):
            vp.set_active_hole_owner(owner_blk, "joint", joint_uid)
        self.structure_dock.highlight_joint(joint_uid)
        vp.update()

    def _on_joint_modified(self, block, joint_uid: str, old_state: dict, new_state: dict) -> None:
        vp = self.workspace.current_viewport()
        if not vp or block is None or not joint_uid:
            return
        cmd = EditJointCommand(block, joint_uid, old_state, new_state, "Параметры стыка")
        vp.undo_stack.push(cmd, execute=True, merge=True)
        self._refresh_structure()
        if self.properties_dock.active_mode() == "joints":
            self.properties_dock.show_joint_properties(block, joint_uid, vp.blocks)
            self.structure_dock.highlight_joint(joint_uid)
        vp.update()

    def _on_joint_deleted(self, block, joint_uid: str) -> None:
        vp = self.workspace.current_viewport()
        if not vp or block is None or not joint_uid:
            return
        owner_blk, rec = self._find_joint_record_in_scene(vp.blocks, block, joint_uid)
        target_blk = owner_blk if owner_blk is not None else block
        desc = "Удаление крепежа" if is_single_joint_record(rec) else "Удаление стыка"
        cmd = DeleteJointCommand(target_blk, joint_uid, desc)
        vp.undo_stack.push(cmd, execute=True)
        self._refresh_structure()
        if hasattr(vp, "set_active_hole_owner"):
            vp.set_active_hole_owner(None)
        if self.properties_dock.active_mode() in ("joints", "single_fastener", "joint_fastener"):
            self.properties_dock.show_object_properties(None)
        vp.update()

    def _on_assoc_selected(self, block, assoc_uid: str) -> None:
        vp = self.workspace.current_viewport()
        if not vp or block is None:
            return
        from domain.assoc import AssocRef, resolve_assoc_world_point

        ref = None
        for raw in getattr(block, "assoc_refs", None) or []:
            cand = raw if isinstance(raw, AssocRef) else AssocRef.from_dict(raw)
            if str(getattr(cand, "uid", "")) == str(assoc_uid):
                ref = cand
                break
        if ref is None:
            if hasattr(vp, "set_assoc_preview_point"):
                vp.set_assoc_preview_point(None)
            return
        t_uid = str(ref.target_uid or "")
        s_uid = str(ref.source_uid or "")
        for b in vp.blocks:
            b.selected = False
            for p in getattr(b, "panels", []):
                p.selected = str(getattr(p, "uid", "")) in {t_uid, s_uid}
        if hasattr(vp, "set_assoc_preview_point"):
            vp.set_assoc_preview_point(
                resolve_assoc_world_point(block, ref, all_blocks=vp.blocks)
            )
        if hasattr(vp, "set_active_hole_owner"):
            vp.set_active_hole_owner(block, "assoc", assoc_uid)
        self.structure_dock.highlight_assoc(assoc_uid)
        vp.update()

    def _on_assoc_modified(self, block, assoc_uid: str, old_state: dict, new_state: dict) -> None:
        vp = self.workspace.current_viewport()
        if not vp or block is None or not assoc_uid:
            return
        cmd = EditAssocRefCommand(block, assoc_uid, old_state, new_state, "Параметры ассоциации")
        vp.undo_stack.push(cmd, execute=True, merge=True)
        self._refresh_structure()
        if self.properties_dock.active_mode() == "assoc":
            self.properties_dock.show_assoc_panel(vp.blocks, assoc_uid)
            self.structure_dock.highlight_assoc(assoc_uid)
        vp.update()

    def _on_assoc_deleted(self, block, assoc_uid: str) -> None:
        vp = self.workspace.current_viewport()
        if not vp or block is None or not assoc_uid:
            return
        cmd = DeleteAssocRefCommand(block, assoc_uid, "Удаление ассоциации")
        vp.undo_stack.push(cmd, execute=True)
        self._refresh_structure()
        if hasattr(vp, "set_assoc_preview_point"):
            vp.set_assoc_preview_point(None)
        if hasattr(vp, "set_active_hole_owner"):
            vp.set_active_hole_owner(None)
        if self.properties_dock.active_mode() == "assoc":
            self.properties_dock.show_assoc_panel(vp.blocks)
        vp.update()

    def navigate_to_hole_owner(self, block, kind: str, owner_uid: str, panel=None) -> bool:
        """Переходит от 3D-отверстия к его владельцу в дереве «Структура модели» и панели «Свойства»."""
        vp = self.workspace.current_viewport()
        if vp is None:
            return False

        norm_kind = str(kind or "").strip()
        uid = str(owner_uid or "").strip()

        if norm_kind == "joint" and uid:
            owner_blk, rec = self._find_joint_record_in_scene(vp.blocks, block, uid)
            if owner_blk is not None and rec is not None and is_single_joint_record(rec):
                self._on_structure_single_fastener_selected(owner_blk, uid)
                self._show_status(
                    "Открыты свойства крепежа",
                    4000,
                    icon_name="struct_fastener.svg",
                )
                return True
            if owner_blk is not None and rec is not None:
                self.properties_dock.show()
                self.properties_dock.raise_()
                found = self.properties_dock.show_joint_properties(owner_blk, uid, vp.blocks)
                if found:
                    self._on_joint_selected(owner_blk, uid)
                    self._show_status("Открыты свойства стыка", 4000, icon_name="struct_joint.svg")
                    return True

        if norm_kind == "assoc" and uid:
            self.properties_dock.show()
            self.properties_dock.raise_()
            self.properties_dock.show_assoc_panel(vp.blocks, uid)
            found = self.properties_dock.assoc_panel.select_assoc_by_uid(uid)
            if found:
                self._on_assoc_selected(block, uid)
                self._show_status("Переход к ассоциации в панели «Свойства»", 4000, icon_name="struct_assoc.svg")
                return True

        if panel is not None:
            for b in vp.blocks:
                b.selected = False
                for p in getattr(b, "panels", []):
                    p.selected = p is panel
            if hasattr(vp, "set_assoc_preview_point"):
                vp.set_assoc_preview_point(None)
            if hasattr(vp, "set_active_hole_owner"):
                vp.set_active_hole_owner(None)
            self.properties_dock.show()
            self.properties_dock.raise_()
            self.properties_dock.show_object_properties(panel)
            self.structure_dock.highlight_object(panel)
            self._update_coord_boxes(panel.x, panel.y, panel.z)
            vp.update()
            self._show_status(
                f"Ручное отверстие на детали «{getattr(panel, 'name', 'Панель')}»",
                4000,
                icon_name="status_hole.svg",
            )
            return True
        return False

    def _on_hole_navigated(self, block, kind: str, owner_uid: str, panel=None) -> None:
        self.navigate_to_hole_owner(block, kind, owner_uid, panel=panel)

    def _on_hole_edit_requested(self, block, kind: str, owner_uid: str, panel=None) -> None:
        self.navigate_to_hole_owner(block, kind, owner_uid, panel=panel)
        if str(kind or "") == "assoc" and owner_uid and block is not None:
            self._on_assoc_edit_dialog(block, str(owner_uid))

    def _on_assoc_edit_dialog(self, block, assoc_uid: str) -> None:
        """Полный диалог правки выбранной ассоциации."""
        from domain.assoc import AssocRef
        from ui.assoc_dialog import AssocRefDialog

        vp = self.workspace.current_viewport()
        if not vp or block is None or not assoc_uid:
            return
        ref = None
        for raw in getattr(block, "assoc_refs", None) or []:
            cand = raw if isinstance(raw, AssocRef) else AssocRef.from_dict(raw)
            if str(getattr(cand, "uid", "")) == str(assoc_uid):
                ref = cand
                break
        if ref is None:
            return

        target_panel = None
        for b in vp.blocks:
            for p in getattr(b, "panels", []) or []:
                if str(getattr(p, "uid", "")) == str(ref.target_uid):
                    target_panel = p
                    break
            if target_panel is not None:
                break

        def _preview(pt):
            if hasattr(vp, "set_assoc_preview_point"):
                vp.set_assoc_preview_point(pt)

        dlg = AssocRefDialog(
            block,
            target_panel=target_panel,
            parent=self,
            existing_ref=ref,
            preview_callback=_preview,
            all_blocks=vp.blocks,
        )
        if not dlg.exec():
            return
        try:
            updated = dlg.build_ref()
        except ValueError as exc:
            QMessageBox.warning(self, "Ассоциативное отверстие", str(exc))
            return
        old_state = ref.to_dict()
        new_state = updated.to_dict()
        if old_state == new_state:
            return
        vp.undo_stack.push(
            EditAssocRefCommand(block, assoc_uid, old_state, new_state, "Правка ассоциации"),
            execute=True,
        )
        self.mark_modified()
        self._refresh_structure()
        self.properties_dock.show_assoc_panel(vp.blocks, assoc_uid)
        self.structure_dock.highlight_assoc(assoc_uid)
        vp.update()

    def _on_object_selected(self, obj):
        self.properties_dock.show_object_properties(obj)
        if isinstance(obj, Panel):
            self._update_coord_boxes(obj.x, obj.y, obj.z)
        vp = self.workspace.current_viewport()
        if vp:
            if obj is not None:
                vp.selected_room_object = None
            if hasattr(vp, "set_active_hole_owner"):
                vp.set_active_hole_owner(None)
            if hasattr(vp, "set_assoc_preview_point"):
                vp.set_assoc_preview_point(None)
            if hasattr(vp, "set_highlighted_modifier"):
                vp.set_highlighted_modifier(None, "")
            vp.update()
        if hasattr(self, "_update_auto_fastener_action_visibility"):
            self._update_auto_fastener_action_visibility()

    def _on_viewport_clicked(self, obj):
        vp = self.workspace.current_viewport()
        if vp and obj is not None:
            vp.selected_room_object = None
        if vp and hasattr(vp, "set_highlighted_modifier"):
            vp.set_highlighted_modifier(None, "")
        self.properties_dock.show_object_properties(obj)
        if isinstance(obj, Panel):
            self._update_coord_boxes(obj.x, obj.y, obj.z)
        # Подсвечиваем элемент в дереве структуры без повторного сигнала
        self.structure_dock.highlight_object(obj)
        if hasattr(self, "_update_auto_fastener_action_visibility"):
            self._update_auto_fastener_action_visibility()

    def _on_panel_modifiers_changed(self, panel, new_mods: list, desc: str) -> None:
        """Применяет изменение списка обработок панели через стек отмены (Undo/Redo)."""
        vp = self.workspace.current_viewport()
        if not vp or panel is None:
            return
        old_mods = [m.clone() for m in getattr(panel, "modifiers", None) or []]
        cmd = SetPanelModifiersCommand(panel, old_mods, new_mods, description=desc or "Обработки панели")
        vp.undo_stack.push(cmd, execute=True)
        self.mark_modified()
        self._refresh_structure()
        self.properties_dock.show_object_properties(panel)
        if hasattr(vp, "set_highlighted_modifier"):
            vp.set_highlighted_modifier(None, "")
        vp.update()

    def _on_modifier_highlighted(self, panel, mod_uid: str) -> None:
        vp = self.workspace.current_viewport()
        if vp and hasattr(vp, "set_highlighted_modifier"):
            vp.set_highlighted_modifier(panel, mod_uid)

    def _on_structure_modifier_selected(self, panel, mod_uid: str) -> None:
        vp = self.workspace.current_viewport()
        if not vp or panel is None:
            return
        self.properties_dock.show_object_properties(panel)
        if isinstance(panel, Panel):
            self._update_coord_boxes(panel.x, panel.y, panel.z)
        if hasattr(vp, "set_highlighted_modifier"):
            vp.set_highlighted_modifier(panel, mod_uid)
        vp.update()

    def _on_structure_modifier_deleted(self, panel, mod_uid: str) -> None:
        if panel is None or not mod_uid:
            return
        old_mods = list(getattr(panel, "modifiers", None) or [])
        removed = next((m for m in old_mods if str(getattr(m, "uid", "")) == str(mod_uid)), None)
        if removed is None:
            return
        new_mods = [m.clone() for m in old_mods if str(getattr(m, "uid", "")) != str(mod_uid)]
        self._on_panel_modifiers_changed(panel, new_mods, f"Удаление обработки: {removed.display_title()}")

    def _on_property_changed(self):
        vp = self.workspace.current_viewport()
        if vp:
            vp.update()
            QTimer.singleShot(0, self._refresh_structure)

    def _on_validation_failed(self, message: str) -> None:
        if message:
            self.statusBar().showMessage(message, 8000)

    def _on_property_applied(self, obj, attr_name: str, old_val, new_val):
        vp = self.workspace.current_viewport()
        if not vp:
            return
        from domain.validation import ValidationError

        formula_expr = getattr(self.properties_dock, "_pending_driver_expr", None)
        self.properties_dock._pending_driver_expr = None
        cmd = EditPropertyCommand(
            obj, attr_name, old_val, new_val, formula_expr=formula_expr
        )
        try:
            vp.undo_stack.push(cmd, execute=True)
        except ValidationError as exc:
            self.statusBar().showMessage(str(exc), 8000)
            self.properties_dock.show_object_properties(obj)
            return
        self._refresh_structure()
        self.properties_dock.show_object_properties(obj)
        vp.update()
        if isinstance(obj, Panel):
            self._update_coord_boxes(obj.x, obj.y, obj.z)

    def _on_panel_texture_direction_requested(self, panel, new_direction: str) -> None:
        """Применяет новое направление текстуры панели через UndoStack (по ПКМ в 3D)."""
        if not isinstance(panel, Panel):
            return
        old_dir = str(getattr(panel, "texture_direction", "auto") or "auto")
        if new_direction == old_dir:
            return
        self._on_property_applied(panel, "texture_direction", old_dir, new_direction)
