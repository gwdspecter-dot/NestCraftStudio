"""Управление помещением RoomWorkspace, режимами 3D-вида/сечения и буфером обмена/горячими клавишами."""

from __future__ import annotations

import sys
from pathlib import Path
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QTextEdit,
)
from app.undo import EditRoomWorkspaceCommand
from cad.room_geometry import snap_product_to_wall
from infra.logging_setup import get_logger
from infra.project_io import (
    FORMAT_VERSION,
    ProjectDataSnapshot,
    materialize_project_snapshot,
    migrate_project_dict,
    scene_to_dict,
)
from models.bounding_frame import BoundingFrame
from models.panel import Block, bind_scene_blocks
from models.room_frame import PlacedProduct, RoomWorkspace
from ui.product_dialogs import CreateModelDialog
from ui.room_layout_dialog import RoomLayoutDialog, SnapProductToWallDialog, WallGapReportDialog

_log = get_logger("ui.room_view_controls")


class MainWindowRoomViewControlsMixin:
    """Управление помещением RoomWorkspace, режимами 3D-вида/сечения и буфером обмена/горячими клавишами."""

    def _sync_room_mode_ui(self) -> None:
        """Показывает/скрывает контекстные команды помещения и кнопку возврата из изделия."""
        if not hasattr(self, "_room_toolbar"):
            return
        vp = self.workspace.current_viewport()
        in_room = bool(
            vp is not None
            and getattr(vp, "workspace_mode", "product") == "room"
            and getattr(vp, "room_workspace", None) is not None
        )
        in_sub_product = self._editing_room_context is not None and not in_room
        show_tb = (not getattr(self, "_is_home_mode", False)) and (in_room or in_sub_product)
        self._room_toolbar.setVisible(show_tb)

        self.act_room_return.setVisible(in_sub_product)
        for act in (
            self.act_room_layout,
            self.act_room_2d,
            self.act_room_3d,
            self.act_room_add_product,
            self.act_room_dup_product,
            self.act_room_edit_product,
            self.act_room_snap_wall,
            self.act_room_gap_check,
            self._room_vis_btn_action,
        ):
            act.setVisible(in_room)

        if in_room and vp is not None and vp.room_workspace is not None:
            rf = vp.room_workspace.room_frame
            for key, act in self._room_vis_actions.items():
                act.blockSignals(True)
                act.setChecked(bool(getattr(rf, key, True)))
                act.blockSignals(False)

    def _apply_room_workspace_state(self, vp, ws: RoomWorkspace) -> None:
        if vp is None:
            return
        vp.room_workspace = ws.clone()
        vp.workspace_mode = "room"
        self._sync_room_mode_ui()
        self._refresh_structure()
        sel_k, sel_u = vp.selected_room_object or ("", "")
        self.properties_dock.show_room_object_properties(vp.room_workspace, sel_k, sel_u)
        vp.update()

    def _commit_room_workspace(self, vp, new_ws: RoomWorkspace, description: str) -> None:
        if vp is None or getattr(vp, "room_workspace", None) is None:
            return
        cmd = EditRoomWorkspaceCommand(
            old_workspace=vp.room_workspace,
            new_workspace=new_ws,
            apply_fn=lambda state, v=vp: self._apply_room_workspace_state(v, state),
            description=description,
        )
        vp.undo_stack.push(cmd, execute=True)
        self.mark_modified(True)
        self._refresh_history_dock()

    def _open_room_layout_editor(self) -> None:
        vp = self.workspace.current_viewport()
        if vp is None or vp.workspace_mode != "room" or vp.room_workspace is None:
            QMessageBox.information(
                self,
                "Планировка помещения",
                "Создайте модель в режиме «Габаритная рамка помещения» или откройте проект помещения.",
            )
            return
        dlg = RoomLayoutDialog(vp.room_workspace.room_frame, self)
        if not dlg.exec():
            return
        new_ws = vp.room_workspace.clone()
        new_ws.room_frame = dlg.get_room_frame()
        vp.set_room_gap_overlay(None)
        self._commit_room_workspace(vp, new_ws, "Редактирование планировки помещения")
        self.statusBar().showMessage("Планировка помещения обновлена", 4000)

    def _set_room_view_mode(self, mode: str) -> None:
        vp = self.workspace.current_viewport()
        if vp is not None and vp.workspace_mode == "room":
            vp.set_room_view_mode(mode, animate=True)

    def _selected_room_product_uid(self, explicit_uid: str = "") -> str:
        if explicit_uid:
            return explicit_uid
        vp = self.workspace.current_viewport()
        if vp is None or vp.room_workspace is None:
            return ""
        sel = vp.selected_room_object
        if sel is not None and sel[0] == "product":
            return sel[1]
        if len(vp.room_workspace.products) == 1:
            return vp.room_workspace.products[0].uid
        return ""

    def _add_product_to_room(self) -> None:
        vp = self.workspace.current_viewport()
        if vp is None or vp.workspace_mode != "room" or vp.room_workspace is None:
            return
        dlg = CreateModelDialog(self)
        dlg.mode_tabs.setTabEnabled(1, False)
        dlg.mode_tabs.setCurrentIndex(0)
        dlg.setWindowTitle("Добавить изделие в помещение")
        if not dlg.exec():
            return
        settings = dlg.get_model_settings()
        bf: BoundingFrame = settings["bounding_frame"]
        rf = vp.room_workspace.room_frame
        (x0, y0, z0), (x1, _y1, z1) = rf.world_aabb()
        cx = 0.5 * (x0 + x1) - 0.5 * bf.width
        cz = 0.5 * (z0 + z1) - 0.5 * bf.depth
        prod = PlacedProduct(
            name=settings["name"],
            order_number=settings["order_number"],
            bounding_frame=bf,
            x=round(cx, 1),
            y=float(y0),
            z=round(cz, 1),
        )
        new_ws = vp.room_workspace.clone()
        new_ws.add_product(prod)
        self._commit_room_workspace(vp, new_ws, f"Добавить изделие «{prod.name}»")
        vp.set_room_selection("product", prod.uid)
        self.structure_dock.highlight_room_object("product", prod.uid)
        self.properties_dock.show_room_object_properties(vp.room_workspace, "product", prod.uid)
        self.statusBar().showMessage(
            f"Изделие «{prod.name}» добавлено в помещение (двойной клик для редактирования)",
            5000,
        )

    def _duplicate_selected_room_product(self, product_uid: str = "") -> None:
        vp = self.workspace.current_viewport()
        if vp is None or vp.workspace_mode != "room" or vp.room_workspace is None:
            return
        uid = self._selected_room_product_uid(product_uid)
        if not uid:
            QMessageBox.information(self, "Дублировать изделие", "Выберите изделие в помещении.")
            return
        src = vp.room_workspace.get_product(uid)
        if src is None:
            return
        new_ws = vp.room_workspace.clone()
        dup = new_ws.duplicate_product(uid, offset_x_mm=src.bounding_frame.width + 50.0)
        self._commit_room_workspace(vp, new_ws, f"Дублировать изделие «{src.name}»")
        vp.set_room_selection("product", dup.uid)
        self.structure_dock.highlight_room_object("product", dup.uid)
        self.properties_dock.show_room_object_properties(vp.room_workspace, "product", dup.uid)

    def _delete_selected_room_product(self, product_uid: str = "") -> None:
        vp = self.workspace.current_viewport()
        if vp is None or vp.workspace_mode != "room" or vp.room_workspace is None:
            return
        uid = self._selected_room_product_uid(product_uid)
        if not uid:
            return
        src = vp.room_workspace.get_product(uid)
        if src is None:
            return
        new_ws = vp.room_workspace.clone()
        new_ws.remove_product(uid)
        vp.set_room_selection("", "")
        vp.set_room_gap_overlay(None)
        self._commit_room_workspace(vp, new_ws, f"Удалить изделие «{src.name}»")

    def _snap_selected_room_product_to_wall(self, product_uid: str = "") -> None:
        vp = self.workspace.current_viewport()
        if vp is None or vp.workspace_mode != "room" or vp.room_workspace is None:
            return
        uid = self._selected_room_product_uid(product_uid)
        if not uid:
            QMessageBox.information(self, "Привязка к стене", "Выберите изделие в помещении.")
            return
        prod = vp.room_workspace.get_product(uid)
        if prod is None:
            return
        dlg = SnapProductToWallDialog(vp.room_workspace.room_frame, prod, self)
        if not dlg.exec():
            return
        params = dlg.get_snap_params()
        new_ws = vp.room_workspace.clone()
        new_prod = new_ws.get_product(uid)
        if new_prod is None:
            return
        snap_product_to_wall(
            new_ws.room_frame,
            new_prod,
            params["wall_uid"],
            offset_mm=params["offset_mm"],
            s_position_mm=params["s_position_mm"],
            elevation_y_mm=params["elevation_y_mm"],
        )
        self._commit_room_workspace(vp, new_ws, f"Привязка «{prod.name}» к стене")
        vp.set_room_selection("product", uid)
        self.properties_dock.show_room_object_properties(vp.room_workspace, "product", uid)
        self.statusBar().showMessage(
            f"Изделие «{prod.name}» выровнено по стене с отступом {params['offset_mm']:.1f} мм",
            5000,
        )

    def _analyze_selected_room_product_gaps(self, product_uid: str = "") -> None:
        vp = self.workspace.current_viewport()
        if vp is None or vp.workspace_mode != "room" or vp.room_workspace is None:
            return
        uid = self._selected_room_product_uid(product_uid)
        if not uid:
            QMessageBox.information(self, "Анализ зазоров", "Выберите изделие в помещении.")
            return
        prod = vp.room_workspace.get_product(uid)
        if prod is None:
            return
        dlg = WallGapReportDialog(vp.room_workspace, prod, self)
        if dlg.last_report is not None:
            vp.set_room_gap_overlay(dlg.last_report)
        dlg.exec()
        if dlg.last_report is not None:
            vp.set_room_gap_overlay(dlg.last_report)

    def _toggle_room_visibility(self, flag_name: str, checked: bool) -> None:
        vp = self.workspace.current_viewport()
        if vp is None or vp.workspace_mode != "room" or vp.room_workspace is None:
            return
        rf = vp.room_workspace.room_frame
        if hasattr(rf, flag_name):
            setattr(rf, flag_name, bool(checked))
            self._sync_room_mode_ui()
            vp.update()

    def _toggle_selected_room_wall_visibility(self, wall_uid: str = "") -> None:
        vp = self.workspace.current_viewport()
        if vp is None or vp.workspace_mode != "room" or vp.room_workspace is None:
            return
        uid = wall_uid
        if not uid and vp.selected_room_object is not None and vp.selected_room_object[0] == "wall":
            uid = vp.selected_room_object[1]
        if not uid:
            return
        wall = vp.room_workspace.room_frame.get_wall(uid)
        if wall is None:
            return
        wall.visible = not wall.visible
        self._refresh_structure()
        self.properties_dock.show_room_object_properties(vp.room_workspace, "wall", uid)
        vp.update()

    def _on_room_object_selected_from_vp(self, kind: str, uid: str) -> None:
        vp = self.workspace.current_viewport()
        if vp is None or vp.workspace_mode != "room" or vp.room_workspace is None:
            return
        if kind:
            for b in vp.blocks:
                b.selected = False
                for p in getattr(b, "panels", []) or []:
                    p.selected = False
        self.structure_dock.highlight_room_object(kind, uid)
        self.properties_dock.show_room_object_properties(vp.room_workspace, kind, uid)

    def _on_room_object_selected_from_tree(self, kind: str, uid: str) -> None:
        vp = self.workspace.current_viewport()
        if vp is None or vp.workspace_mode != "room" or vp.room_workspace is None:
            return
        if kind:
            for b in vp.blocks:
                b.selected = False
                for p in getattr(b, "panels", []) or []:
                    p.selected = False
        vp.set_room_selection(kind, uid)
        self.properties_dock.show_room_object_properties(vp.room_workspace, kind, uid)

    def _on_room_tree_action(self, action: str, _kind: str, uid: str) -> None:
        if action == "snap_wall":
            self._snap_selected_room_product_to_wall(uid)
        elif action == "gap_check":
            self._analyze_selected_room_product_gaps(uid)
        elif action == "duplicate_product":
            self._duplicate_selected_room_product(uid)
        elif action == "delete_product":
            self._delete_selected_room_product(uid)
        elif action == "toggle_wall_visible":
            self._toggle_selected_room_wall_visibility(uid)

    def _on_room_property_applied(self, kind: str, uid: str, attr_name: str, new_val) -> None:
        vp = self.workspace.current_viewport()
        if vp is None or vp.workspace_mode != "room" or vp.room_workspace is None:
            return
        new_ws = vp.room_workspace.clone()
        rf = new_ws.room_frame
        try:
            if kind == "wall":
                wall = rf.get_wall(uid)
                if wall is None:
                    return
                if attr_name == "name":
                    wall.name = str(new_val) or wall.name
                elif attr_name == "length_mm":
                    rf.set_wall_length(wall.uid, float(new_val))
                elif attr_name == "start_angle_deg":
                    rf.set_wall_angle_at_start(wall.uid, float(new_val))
                elif attr_name == "thickness_mm":
                    wall.thickness_mm = max(20.0, float(new_val))
                elif attr_name == "height_mm":
                    wall.height_mm = max(200.0, float(new_val))
                elif attr_name == "visible":
                    wall.visible = bool(new_val)
            elif kind == "opening":
                pair = rf.get_opening(uid)
                if pair is None:
                    return
                op = pair[1]
                if attr_name == "name":
                    op.name = str(new_val) or op.name
                elif attr_name in ("offset_s_mm", "width_mm", "height_mm", "sill_height_mm", "swing_angle_deg"):
                    setattr(op, attr_name, float(new_val))
            elif kind == "obstacle":
                obs = rf.get_obstacle(uid)
                if obs is None:
                    return
                if attr_name == "name":
                    obs.name = str(new_val) or obs.name
                elif attr_name in ("x", "y", "z", "width", "height", "depth", "rotation_y_deg", "clearance_mm"):
                    setattr(obs, attr_name, float(new_val))
            elif kind == "product":
                prod = new_ws.get_product(uid)
                if prod is None:
                    return
                if attr_name == "name":
                    prod.name = str(new_val) or prod.name
                elif attr_name == "order_number":
                    prod.order_number = str(new_val)
                elif attr_name in ("x", "y", "z", "rotation_y_deg", "wall_offset_mm"):
                    setattr(prod, attr_name, float(new_val))
            else:
                return
        except Exception as exc:
            _log.warning("Ошибка изменения параметра помещения (%s=%r): %s", attr_name, new_val, exc, exc_info=True)
            self.statusBar().showMessage(f"Ошибка изменения параметра: {exc}", 5000)
            self.properties_dock.show_room_object_properties(vp.room_workspace, kind, uid)
            return

        self._commit_room_workspace(vp, new_ws, f"Изменить {attr_name}")

    def _enter_room_product_edit(self, product_uid: str = "") -> None:
        """Открывает размещённое в помещении изделие в полноценном редакторе NestCraft Studio."""
        vp = self.workspace.current_viewport()
        if vp is None or vp.workspace_mode != "room" or vp.room_workspace is None:
            return
        uid = self._selected_room_product_uid(product_uid)
        if not uid:
            QMessageBox.information(self, "Редактировать изделие", "Выберите изделие в помещении.")
            return
        prod = vp.room_workspace.get_product(uid)
        if prod is None:
            return

        gm = getattr(vp, "guide_manager", None)
        room_guides = gm.all_guides() if gm is not None else []
        room_guide_vis = gm.plane_visibility_map() if gm is not None else {}
        self._editing_room_context: dict | None = {
            "room_workspace": vp.room_workspace.clone(),
            "room_blocks": list(vp.blocks),
            "room_guides": room_guides,
            "room_guide_visibility": room_guide_vis,
            "product_uid": prod.uid,
            "room_project_name": self.project_name,
            "room_order_number": self.order_number,
            "room_project_path": self.project_path,
        }

        # Материализуем локальные блоки изделия в независимой СК (0, 0, 0)
        blocks: list[Block] = []
        if prod.blocks_data:
            raw_payload = {
                "format": "NestCraft",
                "version": FORMAT_VERSION,
                "name": prod.name,
                "order_number": prod.order_number,
                "bounding_frame": prod.bounding_frame.to_dict(),
                "blocks": prod.blocks_data,
            }
            migrated_dict, migrations = migrate_project_dict(raw_payload)
            snap = ProjectDataSnapshot(
                path=Path("room_product.ncs"),
                name=prod.name,
                raw_version=FORMAT_VERSION,
                migrated_dict=migrated_dict,
                warnings=[],
                migrations=migrations,
            )
            res = materialize_project_snapshot(snap)
            blocks = list(res.blocks)
        if not blocks:
            blocks = [Block(prod.name, "", "", is_assembly=False, is_root=True)]

        if hasattr(vp, "_free_all_panel_gpu"):
            vp._free_all_panel_gpu()
        vp.clear_room_workspace()
        vp.blocks[:] = blocks
        bind_scene_blocks(vp.blocks)
        vp.bounding_frame = prod.bounding_frame.clone()
        vp.order_number = prod.order_number
        if gm is not None:
            gm.clear_all()
            gm.load_plane_visibility({})
        vp.undo_stack.clear()

        self.project_name = f"{prod.name} [из помещения]"
        self.order_number = prod.order_number
        self._sync_bounding_frame_action(vp)
        self._sync_room_mode_ui()
        self._update_window_title()
        self._refresh_structure()
        self._refresh_history_dock()
        self.properties_dock.show_object_properties(None)
        if hasattr(vp, "go_home_view"):
            vp.go_home_view(animate=False)
        vp.update()
        self.statusBar().showMessage(
            f"Редактирование изделия «{prod.name}». Нажмите «← Вернуться в помещение» для возврата.",
            7000,
        )

    def _build_synced_room_workspace_from_product_editor(self, vp, ctx: dict | None = None) -> RoomWorkspace:
        """Синхронизирует отредактированное изделие обратно в RoomWorkspace без потери локальной СК."""
        active_ctx = ctx if ctx is not None else (self._editing_room_context or {})
        ws: RoomWorkspace = active_ctx["room_workspace"].clone()
        prod = ws.get_product(active_ctx.get("product_uid", ""))
        if prod is not None and vp is not None:
            raw_prod_dict = scene_to_dict(
                vp.blocks,
                prod.name,
                order_number=vp.order_number,
                bounding_frame=getattr(vp, "bounding_frame", None),
            )
            prod.blocks_data = list(raw_prod_dict.get("blocks", []))
            if getattr(vp, "bounding_frame", None) is not None:
                prod.bounding_frame = vp.bounding_frame.clone()
            prod.order_number = str(getattr(vp, "order_number", prod.order_number) or "")
        return ws

    def _return_to_room_workspace(self) -> None:
        """Возвращает пользователя из редактора изделия обратно в сцену помещения."""
        if self._editing_room_context is None:
            return
        vp = self.workspace.current_viewport()
        if vp is None:
            return
        updated_ws = self._build_synced_room_workspace_from_product_editor(vp)
        ctx = self._editing_room_context
        prod_uid = str(ctx.get("product_uid") or "")
        self._editing_room_context = None

        if hasattr(vp, "_free_all_panel_gpu"):
            vp._free_all_panel_gpu()
        vp.blocks[:] = list(ctx.get("room_blocks") or [])
        bind_scene_blocks(vp.blocks)
        vp.bounding_frame = None
        vp.set_room_workspace(updated_ws)
        vp.order_number = str(ctx.get("room_order_number") or "")
        gm = getattr(vp, "guide_manager", None)
        if gm is not None:
            gm.load_from_list(ctx.get("room_guides") or ())
            gm.load_plane_visibility(ctx.get("room_guide_visibility"))
        vp.undo_stack.clear()
        vp.undo_stack.mark_dirty()

        self.project_name = str(ctx.get("room_project_name") or "Помещение")
        self.order_number = str(ctx.get("room_order_number") or "")
        restored_path = ctx.get("room_project_path")
        if restored_path != self.project_path:
            self._loaded_from_newer_version: str | None = None
        self.project_path = restored_path
        self.mark_modified(True)
        self._sync_bounding_frame_action(vp)
        self._sync_room_mode_ui()
        self._update_window_title()
        self._refresh_structure()
        self._refresh_history_dock()
        if prod_uid:
            vp.set_room_selection("product", prod_uid)
            self.structure_dock.highlight_room_object("product", prod_uid)
            self.properties_dock.show_room_object_properties(vp.room_workspace, "product", prod_uid)
        if hasattr(vp, "go_home_view"):
            vp.go_home_view(animate=False)
        vp.update()
        self.statusBar().showMessage("Изменения изделия применены в сцене помещения", 5000)

    def _set_standard_view(self, view_code: str):
        vp = self.workspace.current_viewport()
        if vp:
            vp.set_Standard_view(view_code)

    def _fit_current_view(self) -> None:
        vp = self.workspace.current_viewport()
        if vp is not None and hasattr(vp, "fit_view"):
            vp.fit_view(animate=True)

    def _toggle_wireframe(self, checked: bool):
        vp = self.workspace.current_viewport()
        if not vp:
            return
        if checked:
            for act in (getattr(self, "act_xray", None), getattr(self, "act_drawing", None)):
                if act is not None:
                    act.blockSignals(True)
                    act.setChecked(False)
                    act.blockSignals(False)
            vp.display_mode = "wireframe"
            vp.wireframe_only = True
        else:
            vp.display_mode = "solid"
            vp.wireframe_only = False
        vp.update()

    def _toggle_xray(self, checked: bool):
        vp = self.workspace.current_viewport()
        if not vp:
            return
        if checked:
            for act in (getattr(self, "act_wireframe", None), getattr(self, "act_drawing", None)):
                if act is not None:
                    act.blockSignals(True)
                    act.setChecked(False)
                    act.blockSignals(False)
            vp.display_mode = "xray"
            vp.wireframe_only = False
        else:
            vp.display_mode = "solid"
            vp.wireframe_only = False
        vp.update()

    def _toggle_drawing(self, checked: bool) -> None:
        """Включает или выключает режим отображения «Чертёж (Ч/Б контур)»."""
        vp = self.workspace.current_viewport()
        if not vp:
            return
        if checked:
            for act in (getattr(self, "act_wireframe", None), getattr(self, "act_xray", None)):
                if act is not None:
                    act.blockSignals(True)
                    act.setChecked(False)
                    act.blockSignals(False)
            vp.display_mode = "drawing"
            vp.wireframe_only = False
        else:
            vp.display_mode = "solid"
            vp.wireframe_only = False
        vp.update()

    def _on_step_changed(self, text: str):
        vp = self.workspace.current_viewport()
        if vp:
            val = float(text.split()[0])
            vp.move_step = val

    def _toggle_grid(self, checked: bool):
        vp = self.workspace.current_viewport()
        if not vp:
            return
        vp.grid_enabled = bool(checked)
        vp.update()

    def _toggle_face_snap(self, checked: bool):
        vp = self.workspace.current_viewport()
        if not vp:
            return
        vp.face_snap_enabled = bool(checked)
        vp.update()

    def _on_grid_step_changed(self, text: str):
        vp = self.workspace.current_viewport()
        if not vp:
            return
        try:
            vp.grid_step = float(text.split()[0])
        except ValueError:
            return
        vp._grid_cache_key = None
        vp.update()

    def _toggle_ghost_others(self, checked: bool):
        vp = self.workspace.current_viewport()
        if not vp:
            return
        state = vp.toggle_ghost_others_mode(bool(checked))
        self.act_ghost_others.blockSignals(True)
        self.act_ghost_others.setChecked(state)
        self.act_ghost_others.blockSignals(False)

    def _hide_selected_panels_action(self) -> None:
        vp = self.workspace.current_viewport()
        if vp is not None and hasattr(vp, "hide_selected_panels"):
            vp.hide_selected_panels()

    def _hide_unselected_panels_action(self) -> None:
        vp = self.workspace.current_viewport()
        if vp is not None and hasattr(vp, "hide_unselected_panels"):
            vp.hide_unselected_panels()

    def _show_all_hidden_panels_action(self) -> None:
        vp = self.workspace.current_viewport()
        if vp is not None and hasattr(vp, "show_all_hidden_panels"):
            vp.show_all_hidden_panels()

    def _on_structure_visibility_action(self, action: str, panels: list) -> None:
        vp = self.workspace.current_viewport()
        if vp is None:
            return
        if action == "hide_selected":
            vp.hide_selected_panels(panels)
        elif action == "hide_unselected":
            vp.hide_unselected_panels(panels)
        elif action == "show_selected":
            vp.show_panels(panels)
        elif action == "show_all":
            vp.show_all_hidden_panels()

    def _toggle_section_mode(self, checked: bool):
        vp = self.workspace.current_viewport()
        if not vp:
            return
        state = vp.toggle_section_mode(bool(checked))
        self.act_section.blockSignals(True)
        self.act_section.setChecked(state)
        self.act_section.blockSignals(False)

    def _toggle_live_collisions(self, checked: bool):
        vp = self.workspace.current_viewport()
        if not vp:
            return
        state = vp.toggle_live_collision_mode(bool(checked))
        self.act_live_collisions.blockSignals(True)
        self.act_live_collisions.setChecked(state)
        self.act_live_collisions.blockSignals(False)

    def _toggle_textures_mode(self, checked: bool) -> None:
        """Переключает отображение текстур материалов в текущем 3D-вьюпорте."""
        vp = self.workspace.current_viewport()
        if not vp or not hasattr(vp, "toggle_textures_mode"):
            return
        state = vp.toggle_textures_mode(bool(checked))
        self.act_textures.blockSignals(True)
        self.act_textures.setChecked(state)
        self.act_textures.blockSignals(False)

    def _on_section_axis_changed(self, _index: int):
        vp = self.workspace.current_viewport()
        if not vp:
            return
        axis = str(self.section_axis_combo.currentData() or "Z")
        vp.set_section_axis(axis)

    def _on_section_flip_toggled(self, checked: bool):
        vp = self.workspace.current_viewport()
        if not vp:
            return
        vp.section_flip = bool(checked)
        if vp.section_enabled:
            vp.set_section_ratio(vp.section_ratio)
        else:
            vp.update()

    def _on_section_cap_toggled(self, checked: bool):
        vp = self.workspace.current_viewport()
        if not vp:
            return
        vp.toggle_section_cap(bool(checked))

    def _on_section_slider_changed(self, value: int):
        vp = self.workspace.current_viewport()
        if not vp:
            return
        vp.set_section_ratio(float(value) / 100.0)
        if not vp.section_enabled:
            state = vp.toggle_section_mode(True)
            self.act_section.blockSignals(True)
            self.act_section.setChecked(state)
            self.act_section.blockSignals(False)

    def _focus_is_text_input(self) -> bool:
        """True, если фокус в поле ввода — Delete не должен сносить деталь."""
        fw = QApplication.focusWidget()
        if fw is None:
            return False
        if isinstance(fw, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)):
            return True
        if isinstance(fw, QComboBox) and fw.isEditable():
            le = fw.lineEdit()
            if le is not None and (le.hasFocus() or fw.hasFocus()):
                return True
        return False

    def copy_selection_action(self) -> None:
        """Копирует выделенные панели/блоки в буфер сцены (Ctrl+C)."""
        if self._focus_is_text_input():
            fw = QApplication.focusWidget()
            if isinstance(fw, QAbstractSpinBox) and fw.lineEdit() is not None:
                fw.lineEdit().copy()
            elif hasattr(fw, "copy") and callable(fw.copy):
                fw.copy()
            return
        vp = self.workspace.current_viewport()
        if not vp:
            return
        vp.copy_selection()
        vp.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def paste_selection_action(self) -> None:
        """Включает режим вставки из буфера сцены (Ctrl+V)."""
        if self._focus_is_text_input():
            fw = QApplication.focusWidget()
            if isinstance(fw, QAbstractSpinBox) and fw.lineEdit() is not None:
                fw.lineEdit().paste()
            elif hasattr(fw, "paste") and callable(fw.paste):
                fw.paste()
            return
        vp = self.workspace.current_viewport()
        if not vp:
            return
        vp.begin_paste_mode()
        vp.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def delete_selection(self) -> bool:
        """Удаляет выделенное в текущем viewport (или выбранный стык/одиночный крепёж). False — ничего не удалено."""
        if self._focus_is_text_input():
            return False
        vp = self.workspace.current_viewport()
        if not vp:
            return False
        mode = self.properties_dock.active_mode()
        if mode == "single_fastener":
            sf_target = getattr(self.properties_dock, "_single_fastener_target", None)
            if sf_target is not None:
                sf_blk, sf_uid = sf_target
                self._on_joint_deleted(sf_blk, sf_uid)
                vp.setFocus(Qt.FocusReason.ShortcutFocusReason)
                return True
        if mode == "joints":
            j_blk, j_uid = self.properties_dock.current_joint_ref()
            if j_blk is not None and j_uid:
                self._on_joint_deleted(j_blk, j_uid)
                vp.setFocus(Qt.FocusReason.ShortcutFocusReason)
                return True
        if mode == "joint_fastener":
            return False
        has_selected_items = bool(vp.get_selected_panels()) or any(
            getattr(b, "selected", False) for b in getattr(vp, "blocks", [])
        )
        if not has_selected_items:
            if (
                getattr(vp, "workspace_mode", "product") == "room"
                and getattr(vp, "room_workspace", None) is not None
            ):
                sel_room = getattr(vp, "selected_room_object", None)
                if isinstance(sel_room, tuple) and len(sel_room) == 2:
                    r_kind, r_uid = sel_room
                    if r_kind == "product" and r_uid:
                        self._delete_selected_room_product(str(r_uid))
                        vp.setFocus(Qt.FocusReason.ShortcutFocusReason)
                        return True
            owner = getattr(vp, "_active_hole_owner", None)
            if isinstance(owner, tuple) and len(owner) == 3:
                o_blk, o_kind, o_uid = owner
                if o_kind == "joint" and o_blk is not None and o_uid:
                    self._on_joint_deleted(o_blk, str(o_uid))
                    vp.setFocus(Qt.FocusReason.ShortcutFocusReason)
                    return True
        if vp.delete_selected():
            self._refresh_structure()
            self.properties_dock.show_object_properties(None)
            # Фокус обратно во viewport, чтобы следующий Delete тоже сработал
            vp.setFocus(Qt.FocusReason.ShortcutFocusReason)
            return True
        return False

    def keyPressEvent(self, event):
        is_del = event.key() == Qt.Key.Key_Delete or (
            sys.platform == "darwin" and event.key() == Qt.Key.Key_Backspace
        )
        if is_del:
            if self._focus_is_text_input():
                super().keyPressEvent(event)
                return
            if self.delete_selection():
                event.accept()
                return
        super().keyPressEvent(event)
