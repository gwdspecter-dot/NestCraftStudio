"""Домашняя страница, вкладки моделей, параметры изделия, габаритная рамка и привязка сигналов вьюпорта."""

from __future__ import annotations

from PyQt6.QtWidgets import QMessageBox
from app.undo import EditProductParamsCommand
from infra.logging_setup import get_logger
from infra.project_io import (
    DEFAULT_PROJECT_NAME,
    SUPPORTED_PROJECT_EXTENSIONS,
    clear_autosave,
    remove_recent_file,
)
from models.bounding_frame import BoundingFrame
from models.panel import Block, bind_scene_blocks
from models.room_frame import RoomFrame, RoomWorkspace
from pathlib import Path
from ui.product_dialogs import CreateModelDialog, ProductParamsDialog

_log = get_logger("ui")


class MainWindowHomeProductMixin:
    """Домашняя страница, вкладки моделей, параметры изделия, габаритная рамка и привязка сигналов вьюпорта."""

    def is_home_page_visible(self) -> bool:
        """True, если сейчас открыта домашняя страница."""
        return bool(getattr(self, "_is_home_mode", False))

    def show_home_page(self) -> None:
        """Переключает главное окно на домашнюю страницу, скрывая панели редактора."""
        was_workspace = not getattr(self, "_is_home_mode", True)
        if was_workspace and self.workspace.count() > 0:
            self._saved_chrome_visibility: dict[object, bool] | None = {
                w: w.isVisible() for w in (*self._editor_toolbars, *self._editor_docks)
            }
        for w in (*self._editor_toolbars, *self._editor_docks):
            w.setVisible(False)
        if hasattr(self, "_room_toolbar") and self._room_toolbar is not None:
            self._room_toolbar.setVisible(False)
        self._central_stack.setCurrentWidget(self.home_page)
        self._is_home_mode = True
        self.home_page.refresh_recent_files()
        if hasattr(self, "act_home_page"):
            self.act_home_page.blockSignals(True)
            self.act_home_page.setChecked(True)
            self.act_home_page.blockSignals(False)
        self._update_window_title()
        if hasattr(self, "_refresh_active_material_button"):
            self._refresh_active_material_button()
        self.statusBar().showMessage("Домашняя страница — выберите действие или откройте недавний файл")

    def show_workspace(self) -> None:
        """Переключает главное окно в режим 3D-редактора и восстанавливает панели."""
        self._central_stack.setCurrentWidget(self.workspace)
        self._is_home_mode = False
        saved = self._saved_chrome_visibility
        for w in (*self._editor_toolbars, *self._editor_docks):
            w.setVisible(saved.get(w, True) if saved is not None else True)
        if hasattr(self, "act_home_page"):
            self.act_home_page.blockSignals(True)
            self.act_home_page.setChecked(False)
            self.act_home_page.blockSignals(False)
        self._sync_room_mode_ui()
        self._update_window_title()
        if hasattr(self, "_refresh_active_material_button"):
            self._refresh_active_material_button()

    def _toggle_home_page(self, checked: bool) -> None:
        if checked or self.workspace.count() == 0:
            self.show_home_page()
        else:
            self.show_workspace()

    def _create_workspace_viewport(self, title: str = DEFAULT_PROJECT_NAME):
        """Создаёт новую вкладку 3D-вьюпорта и переключает окно в рабочую область."""
        vp = self.workspace.add_new_model(title)
        self._bind_viewport_signals(vp)
        self.show_workspace()
        return vp

    def _ensure_workspace_viewport(self, title: str = DEFAULT_PROJECT_NAME):
        """Гарантирует наличие открытого 3D-вьюпорта и переключает окно в рабочую область."""
        vp = self.workspace.current_viewport()
        if vp is None:
            return self._create_workspace_viewport(title)
        self.show_workspace()
        return vp

    def _on_home_create_model(self) -> None:
        """Создать модель: открывает диалог настроек и создаёт новую вкладку."""
        dlg = CreateModelDialog(self)
        if not dlg.exec():
            return
        settings = dlg.get_model_settings()
        if settings.get("mode") == CreateModelDialog.MODE_ROOM_LAYOUT:
            self._create_room_workspace_with_settings(
                name=settings["name"],
                order_number=settings["order_number"],
                room_frame=settings.get("room_frame"),
            )
            return
        self._create_model_with_settings(
            name=settings["name"],
            order_number=settings["order_number"],
            bounding_frame=settings["bounding_frame"],
        )

    def _create_room_workspace_with_settings(
        self,
        *,
        name: str,
        order_number: str = "",
        room_frame: RoomFrame | None = None,
    ) -> None:
        """Создаёт рабочую среду проектирования в режиме «Габаритная рамка помещения»."""
        model_name = (name or "Новое помещение").strip() or "Новое помещение"
        order_num = str(order_number or "").strip()
        rf = room_frame.clone() if room_frame is not None else RoomFrame.create_rectangular()
        ws = RoomWorkspace(room_frame=rf)

        vp = self._create_workspace_viewport(model_name)
        if not vp:
            return
        if hasattr(vp, "_free_all_panel_gpu"):
            vp._free_all_panel_gpu()
        vp.blocks[:] = []
        vp.bounding_frame = None
        if hasattr(vp, "guide_manager"):
            vp.guide_manager.clear_all()
        vp.order_number = order_num
        vp.set_room_workspace(ws)
        vp.undo_stack.clear()
        vp.undo_stack.mark_clean()

        vp.doc_state.editing_room_context = None
        vp.doc_state.project_path = None
        vp.doc_state.loaded_from_newer_version = None
        vp.doc_state.project_name = model_name
        vp.doc_state.order_number = order_num
        self.mark_modified(False, vp=vp)
        clear_autosave(tab_id=vp.doc_state.tab_id)
        self._sync_bounding_frame_action(vp)
        self._sync_room_mode_ui()
        self._update_window_title()
        if hasattr(self, "_refresh_active_material_button"):
            self._refresh_active_material_button()
        self._refresh_structure()
        self._refresh_history_dock()
        self.properties_dock.show_room_object_properties(ws)
        if hasattr(vp, "go_home_view"):
            vp.go_home_view(animate=False)
        vp.update()

        order_part = f" · заказ {order_num}" if order_num else ""
        self.statusBar().showMessage(
            f"Создано помещение «{model_name}»{order_part} · {len(rf.walls)} стен, {rf.floor_area_m2():.1f} м²",
            6000,
        )

    def _create_model_with_settings(
        self,
        *,
        name: str,
        order_number: str = "",
        bounding_frame: BoundingFrame | None = None,
    ) -> None:
        """Создаёт пустую модель изделия с заданными метаданными и габаритной рамкой."""
        model_name = (name or "Новое изделие").strip() or "Новое изделие"
        order_num = str(order_number or "").strip()
        frame = bounding_frame.clone() if bounding_frame is not None else None

        vp = self._create_workspace_viewport(model_name)
        if not vp:
            return
        if hasattr(vp, "_free_all_panel_gpu"):
            vp._free_all_panel_gpu()
        if hasattr(vp, "clear_room_workspace"):
            vp.clear_room_workspace()
        vp.blocks[:] = [Block(model_name, "", "", is_assembly=False, is_root=True)]
        bind_scene_blocks(vp.blocks)
        vp.bounding_frame = frame
        if hasattr(vp, "guide_manager"):
            vp.guide_manager.clear_all()
        vp.order_number = order_num
        vp.undo_stack.clear()
        vp.undo_stack.mark_clean()

        vp.doc_state.editing_room_context = None
        vp.doc_state.project_path = None
        vp.doc_state.loaded_from_newer_version = None
        vp.doc_state.project_name = model_name
        vp.doc_state.order_number = order_num
        self.mark_modified(False, vp=vp)
        clear_autosave(tab_id=vp.doc_state.tab_id)
        self._sync_bounding_frame_action(vp)
        self._sync_room_mode_ui()
        self._update_window_title()
        if hasattr(self, "_refresh_active_material_button"):
            self._refresh_active_material_button()
        self._refresh_structure()
        self._refresh_history_dock()
        self.properties_dock.show_object_properties(None)
        if hasattr(vp, "go_home_view"):
            vp.go_home_view(animate=False)
        vp.update()

        dims_part = (
            f" · рамка {frame.width:g}×{frame.height:g}×{frame.depth:g} мм"
            if frame is not None
            else ""
        )
        order_part = f" · заказ {order_num}" if order_num else ""
        self.statusBar().showMessage(
            f"Создана модель «{model_name}»{order_part}{dims_part}",
            6000,
        )

    def _sync_bounding_frame_action(self, vp=None) -> None:
        if not hasattr(self, "act_bounding_frame_visible"):
            return
        if vp is None:
            vp = self.workspace.current_viewport()
        bf = getattr(vp, "bounding_frame", None) if vp is not None else None
        self.act_bounding_frame_visible.blockSignals(True)
        self.act_bounding_frame_visible.setChecked(bool(bf is not None and bf.visible))
        self.act_bounding_frame_visible.blockSignals(False)

    def _apply_product_params_state(self, vp, state: dict) -> None:
        """Применяет параметры изделия (имя, номер заказа, габаритная рамка) без изменения панелей."""
        if vp is None:
            return
        new_name = str(state.get("name") or "Новое изделие").strip() or "Новое изделие"
        new_order = str(state.get("order_number") or "").strip()
        bf = state.get("bounding_frame")
        vp.bounding_frame = bf.clone() if isinstance(bf, BoundingFrame) else BoundingFrame.from_dict(bf)
        vp.order_number = new_order
        self.project_name = new_name
        self.order_number = new_order
        self._sync_bounding_frame_action(vp)
        self._update_window_title()
        self._refresh_structure()
        vp.update()

    def open_product_params_dialog(self) -> None:
        """Открывает диалог «Изделие → Параметры изделия…» с поддержкой Undo/Redo."""
        vp = self.workspace.current_viewport()
        if vp is None:
            QMessageBox.information(
                self,
                "Параметры изделия",
                "Сначала создайте или откройте модель изделия.",
            )
            return

        current_name = self.project_name
        if self.project_path and current_name.lower().endswith(SUPPORTED_PROJECT_EXTENSIONS):
            current_name = Path(current_name).stem

        dlg = ProductParamsDialog(
            name=current_name,
            order_number=self.order_number,
            bounding_frame=getattr(vp, "bounding_frame", None),
            parent=self,
        )
        if not dlg.exec():
            return

        old_bf = getattr(vp, "bounding_frame", None)
        old_state = {
            "name": self.project_name,
            "order_number": self.order_number,
            "bounding_frame": old_bf.clone() if old_bf is not None else None,
        }
        new_state = dlg.get_product_params()

        cmd = EditProductParamsCommand(
            old_state,
            new_state,
            apply_fn=lambda st, target_vp=vp: self._apply_product_params_state(target_vp, st),
            description="Параметры изделия",
        )
        vp.undo_stack.push(cmd, execute=True)
        bf = new_state.get("bounding_frame")
        if bf is not None:
            self.statusBar().showMessage(
                f"Параметры изделия обновлены · габаритная рамка {bf.width:g}×{bf.height:g}×{bf.depth:g} мм",
                5000,
            )

    def _toggle_bounding_frame_visible(self, checked: bool) -> None:
        """Скрывает или показывает габаритную рамку в 3D без удаления объекта."""
        vp = self.workspace.current_viewport()
        if vp is None or getattr(vp, "bounding_frame", None) is None:
            self._sync_bounding_frame_action(vp)
            self.statusBar().showMessage(
                "Габаритная рамка не задана — настройте её в «Изделие → Параметры изделия…»",
                5000,
            )
            return
        visible = vp.set_bounding_frame_visible(bool(checked))
        self._sync_bounding_frame_action(vp)
        self.mark_modified(True)
        self.statusBar().showMessage(
            "Габаритная рамка показана" if visible else "Габаритная рамка скрыта",
            3000,
        )

    def _on_home_create_fastener(self) -> None:
        """Создать фурнитуру (заглушка)."""
        self.statusBar().showMessage("Функция «Создать фурнитуру» пока в разработке", 3000)

    def _on_home_create_module(self) -> None:
        """Создать модуль (заглушка)."""
        self.statusBar().showMessage("Функция «Создать модуль» пока в разработке", 3000)

    def _on_remove_recent_file(self, path: str) -> None:
        remove_recent_file(path)
        self._rebuild_recent_files_menu()

    def _disconnect_viewport_signals(self, vp) -> None:
        """Отключает слоты MainWindow от неактивного 3D-вьюпорта."""
        if vp is None:
            return
        for sig_name, slot in (
            ("panel_clicked", self._on_viewport_clicked),
            ("coordinates_changed", self._update_coord_boxes),
            ("fastener_message", self._on_fastener_message),
            ("scene_structure_changed", self._refresh_structure),
            ("measurement_updated", self._on_measurement_updated),
            ("hole_navigated", self._on_hole_navigated),
            ("hole_edit_requested", self._on_hole_edit_requested),
            ("joint_delete_requested", self._on_joint_deleted),
            ("room_object_selected", self._on_room_object_selected_from_vp),
            ("room_product_edit_requested", self._enter_room_product_edit),
            ("panel_placement_committed", self._on_panel_placement_committed),
            ("panel_placement_state_changed", self._on_panel_placement_state_changed),
            ("auto_fastener_state_changed", self._on_auto_fastener_state_changed),
            ("guide_mode_changed", self._on_guide_mode_changed),
            ("stretch_mode_changed", self._on_stretch_mode_changed),
            ("panel_texture_direction_requested", self._on_panel_texture_direction_requested),
        ):
            sig = getattr(vp, sig_name, None)
            if sig is None:
                continue
            try:
                sig.disconnect(slot)
            except (TypeError, RuntimeError, AttributeError) as exc:
                _log.debug("Отключение %s у предыдущего вьюпорта пропущено: %s", sig_name, exc)

    def _bind_viewport_signals(self, vp):
        """Подключает сигналы текущего 3D-вьюпорта (безопасно при смене вкладок)."""
        prev_vp = getattr(self, "_bound_viewport", None)
        if prev_vp is not None and prev_vp is not vp:
            self._disconnect_viewport_signals(prev_vp)
        self._bound_viewport = vp
        if vp is None:
            return
        vp._shortcuts_managed_by_window = True
        for sig, slot in (
            (vp.panel_clicked, self._on_viewport_clicked),
            (vp.coordinates_changed, self._update_coord_boxes),
            (vp.fastener_message, self._on_fastener_message),
            (vp.scene_structure_changed, self._refresh_structure),
        ):
            try:
                sig.disconnect(slot)
            except TypeError as exc:
                # PyQt6 выбрасывает TypeError, если слот ещё не был подключён к сигналу
                _log.debug("Сигнал вьюпорта ещё не был подключён (%s): %s", slot.__name__, exc)
            sig.connect(slot)

        for sig_name, slot in (
            ("measurement_updated", self._on_measurement_updated),
            ("hole_navigated", self._on_hole_navigated),
            ("hole_edit_requested", self._on_hole_edit_requested),
            ("joint_delete_requested", self._on_joint_deleted),
            ("room_object_selected", self._on_room_object_selected_from_vp),
            ("room_product_edit_requested", self._enter_room_product_edit),
            ("panel_placement_committed", self._on_panel_placement_committed),
            ("panel_placement_state_changed", self._on_panel_placement_state_changed),
            ("auto_fastener_state_changed", self._on_auto_fastener_state_changed),
            ("guide_mode_changed", self._on_guide_mode_changed),
            ("stretch_mode_changed", self._on_stretch_mode_changed),
            ("panel_texture_direction_requested", self._on_panel_texture_direction_requested),
        ):
            sig = getattr(vp, sig_name, None)
            if sig is None:
                continue
            try:
                sig.disconnect(slot)
            except (TypeError, AttributeError) as exc:
                _log.debug("Отключение %s пропущено: %s", sig_name, exc)
            sig.connect(slot)
        if hasattr(self, "act_measure"):
            self.act_measure.setChecked(vp.measure_mode)
        if hasattr(self, "act_stretch"):
            self.act_stretch.blockSignals(True)
            self.act_stretch.setChecked(bool(getattr(vp, "stretch_mode", False)))
            self.act_stretch.blockSignals(False)
        if hasattr(self, "act_guide"):
            self.act_guide.blockSignals(True)
            self.act_guide.setChecked(bool(getattr(vp, "guide_mode", False)))
            self.act_guide.blockSignals(False)
        if hasattr(self, "act_guides_visible"):
            self.act_guides_visible.blockSignals(True)
            self.act_guides_visible.setChecked(bool(getattr(vp, "guides_visible", True)))
            self.act_guides_visible.blockSignals(False)
        if hasattr(self, "_update_auto_fastener_action_visibility"):
            self._update_auto_fastener_action_visibility()
        if hasattr(self, "act_live_collisions"):
            self.act_live_collisions.blockSignals(True)
            self.act_live_collisions.setChecked(bool(getattr(vp, "live_collision_mode", True)))
            self.act_live_collisions.blockSignals(False)
        if hasattr(self, "act_textures"):
            self.act_textures.blockSignals(True)
            self.act_textures.setChecked(bool(getattr(vp, "textures_enabled", True)))
            self.act_textures.blockSignals(False)
        if hasattr(self, "act_grid"):
            self.act_grid.blockSignals(True)
            self.act_grid.setChecked(bool(getattr(vp, "grid_enabled", True)))
            self.act_grid.blockSignals(False)
            if hasattr(self, "grid_step_combo"):
                step = float(getattr(vp, "grid_step", 50.0))
                label = f"{step:g} мм"
                idx = self.grid_step_combo.findText(label)
                if idx >= 0 and self.grid_step_combo.currentIndex() != idx:
                    self.grid_step_combo.blockSignals(True)
                    self.grid_step_combo.setCurrentIndex(idx)
                    self.grid_step_combo.blockSignals(False)
        if hasattr(self, "act_face_snap"):
            self.act_face_snap.blockSignals(True)
            self.act_face_snap.setChecked(bool(getattr(vp, "face_snap_enabled", True)))
            self.act_face_snap.blockSignals(False)
        display_mode = str(getattr(vp, "display_mode", "solid") or "solid")
        is_wire = display_mode == "wireframe" or bool(getattr(vp, "wireframe_only", False))
        if hasattr(self, "act_wireframe"):
            self.act_wireframe.blockSignals(True)
            self.act_wireframe.setChecked(is_wire)
            self.act_wireframe.blockSignals(False)
        if hasattr(self, "act_xray"):
            self.act_xray.blockSignals(True)
            self.act_xray.setChecked(not is_wire and display_mode == "xray")
            self.act_xray.blockSignals(False)
        if hasattr(self, "act_drawing"):
            self.act_drawing.blockSignals(True)
            self.act_drawing.setChecked(not is_wire and display_mode == "drawing")
            self.act_drawing.blockSignals(False)
        if hasattr(self, "act_ghost_others"):
            self.act_ghost_others.blockSignals(True)
            self.act_ghost_others.setChecked(bool(getattr(vp, "ghost_others_mode", False)))
            self.act_ghost_others.blockSignals(False)
        if hasattr(self, "act_section"):
            self.act_section.blockSignals(True)
            self.act_section.setChecked(bool(getattr(vp, "section_enabled", False)))
            self.act_section.blockSignals(False)
        if hasattr(self, "section_axis_combo"):
            sec_axis = str(getattr(vp, "section_axis", "Z") or "Z")
            s_idx = self.section_axis_combo.findData(sec_axis)
            if s_idx >= 0:
                self.section_axis_combo.blockSignals(True)
                self.section_axis_combo.setCurrentIndex(s_idx)
                self.section_axis_combo.blockSignals(False)
        if hasattr(self, "section_flip_btn"):
            self.section_flip_btn.blockSignals(True)
            self.section_flip_btn.setChecked(bool(getattr(vp, "section_flip", False)))
            self.section_flip_btn.blockSignals(False)
        if hasattr(self, "section_cap_btn"):
            self.section_cap_btn.blockSignals(True)
            self.section_cap_btn.setChecked(bool(getattr(vp, "section_cap_enabled", True)))
            self.section_cap_btn.blockSignals(False)
        if hasattr(self, "section_slider"):
            self.section_slider.blockSignals(True)
            self.section_slider.setValue(int(round(float(getattr(vp, "section_ratio", 0.5)) * 100.0)))
            self.section_slider.blockSignals(False)
        if hasattr(self, "step_combo"):
            move_step = float(getattr(vp, "move_step", 10.0))
            st_idx = self.step_combo.findText(f"{move_step:g} мм")
            if st_idx >= 0:
                self.step_combo.blockSignals(True)
                self.step_combo.setCurrentIndex(st_idx)
                self.step_combo.blockSignals(False)
        if hasattr(self, "_sync_panel_placement_actions"):
            p_active = bool(getattr(vp, "panel_place_mode", False))
            p_cfg = getattr(vp, "panel_place_config", None)
            self._sync_panel_placement_actions(
                p_active,
                p_cfg.panel_type if p_cfg is not None else None,
            )
        self._sync_bounding_frame_action(vp)
        self._bind_undo_listener(vp)
        self._refresh_history_dock()

    def _on_tab_changed(self, index: int):
        vp = self.workspace.current_viewport()
        self._bind_viewport_signals(vp)
        self._sync_room_mode_ui()
        self._update_window_title()
        if hasattr(self, "_refresh_active_material_button"):
            self._refresh_active_material_button()
        self._refresh_structure()
        self._refresh_history_dock()
        if vp:
            sel = vp.get_selected_panel()
            if getattr(vp, "auto_fastener_mode", False) and getattr(vp, "auto_fastener_session", None) is not None:
                if hasattr(self.properties_dock, "show_auto_fastener"):
                    self.properties_dock.show_auto_fastener(vp.auto_fastener_session)
                self._update_coord_boxes(0.0, 0.0, 0.0)
            elif getattr(vp, "panel_place_mode", False) and getattr(vp, "panel_place_config", None) is not None:
                self.properties_dock.show_panel_placement(vp.panel_place_config, reload_materials=True)
                self._update_coord_boxes(0.0, 0.0, 0.0)
            elif (
                getattr(vp, "workspace_mode", "product") == "room"
                and getattr(vp, "room_workspace", None) is not None
                and sel is None
            ):
                sel_k, sel_u = vp.selected_room_object or ("", "")
                self.properties_dock.show_room_object_properties(vp.room_workspace, sel_k, sel_u)
                self._update_coord_boxes(0.0, 0.0, 0.0)
            else:
                self.properties_dock.show_object_properties(sel)
                if sel:
                    self._update_coord_boxes(sel.x, sel.y, sel.z)
                else:
                    self._update_coord_boxes(0.0, 0.0, 0.0)
            if hasattr(self, "act_measure"):
                self.act_measure.setChecked(vp.measure_mode)
            if hasattr(self, "act_guide"):
                self.act_guide.blockSignals(True)
                self.act_guide.setChecked(bool(getattr(vp, "guide_mode", False)))
                self.act_guide.blockSignals(False)
            if hasattr(self, "act_guides_visible"):
                self.act_guides_visible.blockSignals(True)
                self.act_guides_visible.setChecked(bool(getattr(vp, "guides_visible", True)))
                self.act_guides_visible.blockSignals(False)
            if hasattr(self, "act_live_collisions"):
                self.act_live_collisions.blockSignals(True)
                self.act_live_collisions.setChecked(bool(getattr(vp, "live_collision_mode", True)))
                self.act_live_collisions.blockSignals(False)
            if hasattr(self, "act_textures"):
                self.act_textures.blockSignals(True)
                self.act_textures.setChecked(bool(getattr(vp, "textures_enabled", True)))
                self.act_textures.blockSignals(False)
            if hasattr(self, "act_face_snap"):
                self.act_face_snap.blockSignals(True)
                self.act_face_snap.setChecked(bool(getattr(vp, "face_snap_enabled", True)))
                self.act_face_snap.blockSignals(False)

    def _on_undo_stack_changed(self, target_vp=None):
        vp = target_vp if target_vp is not None else self.workspace.current_viewport()
        if vp is self.workspace.current_viewport():
            self._refresh_history_dock()
            self._refresh_issues_only()
        if vp and hasattr(vp, "undo_stack"):
            self.mark_modified(not vp.undo_stack.is_clean(), vp=vp)
        elif vp is not None:
            self.mark_modified(True, vp=vp)

    def _refresh_history_dock(self):
        vp = self.workspace.current_viewport()
        if not vp or not hasattr(vp, "undo_stack"):
            return
        labels = vp.undo_stack.history_labels()
        self.history_dock.set_history(labels)

    def _bind_undo_listener(self, vp):
        if vp is None or not hasattr(vp, "undo_stack"):
            return
        vp.undo_stack.set_on_changed(lambda target_vp=vp: self._on_undo_stack_changed(target_vp))
