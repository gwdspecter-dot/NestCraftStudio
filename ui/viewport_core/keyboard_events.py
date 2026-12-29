"""Обработка paintEvent, клавиатурных команд, Undo/Redo, удаления и закрытия виджета."""

from __future__ import annotations

import math
import numpy as np
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPainter, QPen
from app.geometry_service import GeometryService
from app.undo import DeleteItemsCommand, MovePanelCommand, MovePanelsCommand
from domain.joint import SINGLE_FASTENER_PRESET_ID
from infra.logging_setup import get_logger

_log = get_logger("viewport")


class ViewportKeyboardEventsMixin:
    """Обработка paintEvent, клавиатурных команд, Undo/Redo, удаления и закрытия виджета."""

    def paintEvent(self, event):
        super().paintEvent(event)
        if getattr(self, "_gl_init_error", None):
            return
        has_rect = (
            self.selecting_rect is not None
            and self.selecting_rect.normalized().width() >= 2
            and self.selecting_rect.normalized().height() >= 2
        )
        has_dims = bool(self.dimensions) or self.measure_mode
        has_drag = self.drag_mode
        has_stretch = bool(getattr(self, "stretch_mode", False))
        has_place = bool(getattr(self, "panel_place_mode", False))
        has_machining = bool(getattr(self, "machining_mode", False))
        has_guide = bool(getattr(self, "guide_mode", False))
        has_auto_fastener = bool(getattr(self, "auto_fastener_mode", False))
        has_snap = bool(getattr(self, "ctrl_held", False) and getattr(self, "measure_snap_info", None) is not None)
        has_handles = (
            bool(self.get_selected_panels())
            and not self.drag_mode
            and not has_stretch
            and not has_place
            and not has_machining
            and not has_guide
            and not has_auto_fastener
        )
        # ViewCube всегда рисуем
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        if has_dims or has_snap:
            self._draw_dimensions_overlay(painter)

        if has_drag:
            self._draw_drag_overlay(painter)

        if has_stretch and hasattr(self, "_draw_stretch_overlay"):
            self._draw_stretch_overlay(painter)

        if has_place:
            self._draw_panel_place_overlay(painter)

        if has_machining:
            self._draw_machining_overlay(painter)

        if has_guide and hasattr(self, "_draw_guides_overlay"):
            self._draw_guides_overlay(painter)

        if has_auto_fastener and hasattr(self, "_draw_auto_fastener_overlay"):
            self._draw_auto_fastener_overlay(painter)

        if has_handles:
            self._draw_resize_handles(painter)

        if self._hovered_hole is not None and self._can_pick_hole_in_current_mode():
            self._draw_hole_hover_overlay(painter)

        if self.workspace_mode == "room" and self.room_workspace is not None:
            self._draw_room_hud_overlay(painter)

        try:
            from ui.viewcube import draw_viewcube

            self._viewcube_drawable = draw_viewcube(
                painter,
                float(self.rot_x),
                float(self.rot_y),
                max(1, self.width()),
                max(1, self.height()),
                hover=self._viewcube_hover,
            )
        except Exception as exc:
            _log.debug("ViewCube draw failed: %s", exc)

        if has_rect:
            r = self.selecting_rect.normalized()
            if self.selection_crossing:
                pen = QPen(QColor(0, 160, 0), 2, Qt.PenStyle.DashLine)
                painter.setPen(pen)
                painter.setBrush(QColor(0, 160, 0, 40))
            else:
                pen = QPen(QColor(0, 120, 215), 2, Qt.PenStyle.SolidLine)
                painter.setPen(pen)
                painter.setBrush(QColor(0, 120, 215, 40))
            painter.drawRect(r)

        painter.end()

    def closeEvent(self, event):
        """Вкладка/виджет закрывается — остановить таймеры, отключить сервис и освободить GPU."""
        anim_timer = getattr(self, "_view_anim_timer", None)
        if anim_timer is not None and anim_timer.isActive():
            anim_timer.stop()
        try:
            ctx = getattr(self, "app_context", None)
            svc = ctx.geometry if ctx is not None else GeometryService.instance()
            svc.panel_geometry_updated.disconnect(self._on_panel_geometry_updated)
        except Exception as exc:
            _log.debug("Отключение GeometryService при закрытии вьюпорта пропущено: %s", exc)
        self._free_all_panel_gpu(release_shared=True)
        try:
            super().closeEvent(event)
        except Exception:
            _log.exception("Ошибка в базовом обработчике closeEvent вьюпорта")
            if event is not None:
                event.accept()

    def delete_selected(self) -> bool:
        if getattr(self, "auto_fastener_mode", False) and hasattr(self, "cancel_auto_fastener_mode"):
            self.cancel_auto_fastener_mode(quiet=True)

        cmd = DeleteItemsCommand(self.blocks, "Удаление выделенного")
        if not cmd.capture():
            return False
        # Освобождаем GPU-буферы удаляемых панелей
        for _b, _j, p in cmd.removed_panels:
            self._free_panel_gpu(p)
        for _i, b in cmd.removed_blocks:
            for p in getattr(b, "panels", []):
                self._free_panel_gpu(p)
        self.undo_stack.push(cmd, execute=True)
        self.panel_clicked.emit(None)
        self.scene_structure_changed.emit()
        self.update()
        return True

    def keyPressEvent(self, event):
        if getattr(self, "stretch_mode", False) and self._handle_stretch_key(event):
            return
        if event.key() == Qt.Key.Key_Escape:
            if self.resize_mode and self.resize_panel is not None and self.resize_orig_box is not None:
                box = self.resize_orig_box
                p = self.resize_panel
                p.x, p.y, p.z = box[0], box[1], box[2]
                p.width, p.height, p.depth = box[3], box[4], box[5]
                p.rebuild_geometry()
                self.resize_mode = False
                self.resize_corner = None
                self.resize_face = None
                self.resize_face_snap_desc = ""
                self.resize_orig_box = None
                self.fastener_message.emit("Размер: отменено")
                self.update()
                return
            if getattr(self, "auto_fastener_mode", False):
                self.cancel_auto_fastener_mode()
                return
            if self.machining_mode:
                self._handle_machining_key(event)
                return
            if getattr(self, "guide_mode", False):
                self._handle_guide_escape()
                return
            if self.panel_place_mode:
                self._handle_panel_place_escape()
                return
            if self.paste_mode or self.clipboard_await_anchor:
                self.cancel_paste_mode()
                return
            if self.drag_mode:
                self.cancel_drag_mode()
                return
            if self.measure_mode:
                if self.measure_pt2 is not None:
                    self.measure_pt1 = None
                    self.measure_pt2 = None
                    self.measure_current_pt = None
                    self.measure_target1 = None
                    self.measure_preview_dim = None
                    self.measure_preview_angle = None
                    msg = "Линейный размер сохранен. Выберите точку для нового замера."
                    self.measurement_updated.emit(msg)
                    self.fastener_message.emit(msg)
                    self.update()
                elif self.measure_pt1 is not None:
                    self.measure_pt1 = None
                    self.measure_pt2 = None
                    self.measure_current_pt = None
                    self.measure_target1 = None
                    self.measure_preview_dim = None
                    self.measure_preview_angle = None
                    msg = "Рулетка: измерение сброшено. Выберите первую точку."
                    self.measurement_updated.emit(msg)
                    self.fastener_message.emit(msg)
                    self.update()
                else:
                    self.stop_measure_mode()
                return
            if self._joint_drag_state is not None:
                self._joint_drag_state = None
                try:
                    self.unsetCursor()
                except Exception as exc:
                    _log.debug("Cursor reset failed on Esc during joint drag: %s", exc)
                self.fastener_message.emit("Перемещение крепежа отменено")
                self.update()
                return
            if self.fastener_mode or self.fastener_pick_stage != 0 or self.fastener_pick_second:
                was_scheme = self.fastener_scheme is not None
                self.stop_fastener_mode()
                self.fastener_message.emit(
                    "Режим расстановки схемы стыка завершён"
                    if was_scheme
                    else "Режим крепежа завершён"
                )
                return
        if self.machining_mode:
            if self._handle_machining_key(event):
                return
        if getattr(self, "guide_mode", False):
            if self._handle_guide_key(event):
                return
        if self.panel_place_mode:
            if self._handle_panel_place_key(event):
                return
        if event.key() == Qt.Key.Key_Backspace:
            if self.fastener_scheme is not None and (
                self.fastener_mode or self.fastener_pick_stage == 2
            ):
                self._continue_scheme_pick_mode()
                return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.fastener_mode and self.fastener_scheme is not None and self.fastener_joint is not None:
                self._place_scheme_at_preview()
                return
            if self.measure_mode and self.measure_pt2 is not None:
                self.measure_pt1 = None
                self.measure_pt2 = None
                self.measure_current_pt = None
                self.measure_target1 = None
                self.measure_preview_dim = None
                self.measure_preview_angle = None
                msg = "Линейный размер зафиксирован. Выберите точку для нового замера."
                self.measurement_updated.emit(msg)
                self.fastener_message.emit(msg)
                self.update()
                return
        if not getattr(self, "_shortcuts_managed_by_window", False):
            if event.key() == Qt.Key.Key_M:
                self.toggle_measure_mode()
                return
            if event.key() == Qt.Key.Key_I and not (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
                self.toggle_ghost_others_mode()
                return
            if event.key() == Qt.Key.Key_S and (event.modifiers() & Qt.KeyboardModifier.AltModifier):
                self.toggle_section_mode()
                return
            if event.key() == Qt.Key.Key_C and (event.modifiers() & Qt.KeyboardModifier.AltModifier):
                self.toggle_live_collision_mode()
                return
            if event.key() == Qt.Key.Key_F and not (
                event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
            ):
                self.fit_view(animate=True)
                return
            if event.key() == Qt.Key.Key_G:
                self.start_drag_mode()
                return
            if event.key() == Qt.Key.Key_S and not (
                event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
            ):
                self.start_stretch_mode()
                return
        # Grab: фиксация оси X / Y / Z, Shift — снять
        if self.drag_mode and self.drag_stage == 2:
            if event.key() == Qt.Key.Key_X:
                self.drag_axis_lock = "X"
                self.fastener_message.emit("Ось X (только горизонталь по ширине сцены)")
                self.update()
                return
            if event.key() == Qt.Key.Key_Y:
                self.drag_axis_lock = "Y"
                self.fastener_message.emit("Ось Y (только высота)")
                self.update()
                return
            if event.key() == Qt.Key.Key_Z:
                self.drag_axis_lock = "Z"
                self.fastener_message.emit("Ось Z (только глубина)")
                self.update()
                return
            if event.key() == Qt.Key.Key_Shift:
                self.drag_axis_lock = None
                self.fastener_message.emit("Свободное перемещение (все оси)")
                self.update()
                return
        # Авторасстановка крепежа: R — сменить пласть чашки стяжки
        if getattr(self, "auto_fastener_mode", False) and event.key() == Qt.Key.Key_R:
            if self.flip_auto_fastener_cam_side():
                return
        # Петля / Уголок / Стяжка: R — сменить сторону установки
        if (
            self.fastener_mode
            and self.fastener_joint is not None
            and event.key() == Qt.Key.Key_R
        ):
            if getattr(self.fastener_joint, "hinge_frame", None) is not None:
                self._flip_hinge_facade_side()
                return
            if self._flip_corner_bracket_orientation():
                return
            if self._flip_double_minifix_cam_side():
                return
        # Крепёж: Tab — пресет; 1 — одиночный; 2/3/4 — число точек массива (сбрасывает pitch)
        if self.fastener_mode and self.fastener_joint is not None and self.fastener_scheme is None:
            if event.key() == Qt.Key.Key_Tab:
                self.cycle_fastener_preset(1 if not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier) else -1)
                return
            if event.key() == Qt.Key.Key_1:
                self.apply_fastener_preset(SINGLE_FASTENER_PRESET_ID)
                return
            if event.key() in (Qt.Key.Key_2, Qt.Key.Key_3, Qt.Key.Key_4):
                self.fastener_single_mode = False
                if self.fastener_preset_id == SINGLE_FASTENER_PRESET_ID:
                    self.fastener_preset_id = "confirmat_3"
                    self.fastener_margin = 50.0
                self.fastener_count = int(event.text() or "3")
                self.fastener_pitch = None  # равномерно
                center_t = None
                if self.fastener_preview is not None:
                    j = self.fastener_joint
                    rel = self.fastener_preview - j.origin
                    center_t = float(np.dot(rel, j.slide_dir))
                self._refresh_fastener_preview_points(center_t=center_t)
                self.fastener_message.emit(
                    f"Крепёж: ×{self.fastener_count}, отступ {self.fastener_margin:.0f} мм (равномерно)"
                )
                self.update()
                return
        # Ctrl+C / Ctrl+V и Delete — только в автономном вьюпорте (в MainWindow управляются через QAction)
        if not getattr(self, "_shortcuts_managed_by_window", False):
            mods = event.modifiers()
            if mods & Qt.KeyboardModifier.ControlModifier:
                if event.key() == Qt.Key.Key_C:
                    self.copy_selection()
                    return
                if event.key() == Qt.Key.Key_V:
                    self.begin_paste_mode()
                    return

            if event.key() == Qt.Key.Key_Delete:
                has_selected_items = bool(self.get_selected_panels()) or any(
                    getattr(b, "selected", False) for b in self.blocks
                )
                if not has_selected_items and self._active_hole_owner is not None:
                    owner_blk, owner_kind, owner_uid = self._active_hole_owner
                    if owner_kind == "joint" and owner_blk is not None and owner_uid:
                        self.joint_delete_requested.emit(owner_blk, str(owner_uid))
                        return
                self.delete_selected()
                return

        movable_panels, movable_blocks = (
            self._collect_movable_selection()
            if hasattr(self, "_collect_movable_selection")
            else (self.get_selected_panels(), [])
        )
        if movable_panels:
            sel = movable_panels[0]
            use_grid = self.grid_enabled and self.is_ortho
            dx = dy = dz = 0.0

            def _nudge(value: float, sign: float) -> float:
                if not use_grid:
                    return sign * self.move_step
                step = max(0.1, float(self.grid_step))
                if sign > 0:
                    return math.floor(value / step + 1e-9) * step + step - value
                return math.ceil(value / step - 1e-9) * step - step - value

            if event.key() == Qt.Key.Key_Left:
                dx = _nudge(sel.x, -1)
            elif event.key() == Qt.Key.Key_Right:
                dx = _nudge(sel.x, 1)
            elif event.key() == Qt.Key.Key_Up:
                dy = _nudge(sel.y, 1)
            elif event.key() == Qt.Key.Key_Down:
                dy = _nudge(sel.y, -1)
            elif event.key() == Qt.Key.Key_PageUp:
                dz = _nudge(sel.z, 1)
            elif event.key() == Qt.Key.Key_PageDown:
                dz = _nudge(sel.z, -1)

            if dx or dy or dz:
                if len(movable_panels) == 1 and not movable_blocks:
                    old_xyz = (sel.x, sel.y, sel.z)
                    new_xyz = (sel.x + dx, sel.y + dy, sel.z + dz)
                    # merge=True объединяет серию мелких смещений стрелками в одну операцию отмены
                    self.undo_stack.push(MovePanelCommand(sel, old_xyz, new_xyz), execute=True, merge=True)
                    hits = self._check_panel_collisions(sel)
                    if hits:
                        names = ", ".join(p.name for p, _ in hits[:3])
                        self.fastener_message.emit(f"Пересечение после сдвига: {sel.name} ↔ {names}")
                else:
                    old_positions = [(float(p.x), float(p.y), float(p.z)) for p in movable_panels]
                    new_positions = [(ox + dx, oy + dy, oz + dz) for ox, oy, oz in old_positions]
                    self.undo_stack.push(
                        MovePanelsCommand(
                            movable_panels,
                            old_positions,
                            new_positions,
                            moved_blocks=movable_blocks,
                        ),
                        execute=True,
                        merge=True,
                    )
                    hits = self._check_panels_collisions(movable_panels)
                    if hits:
                        names = ", ".join(p.name for p, _ in hits[:3])
                        self.fastener_message.emit(
                            f"Пересечение после сдвига ({len(movable_panels)} дет.) ↔ {names}"
                        )
                self.coordinates_changed.emit(sel.x, sel.y, sel.z)
                self.panel_clicked.emit(sel)
                self.update()
                return

        if event.key() == Qt.Key.Key_Control:
            self.ctrl_held = True
            if hasattr(self, "last_mouse_pos") and not self.last_mouse_pos.isNull():
                if self.panel_place_mode:
                    self._handle_panel_place_move(self.last_mouse_pos.x(), self.last_mouse_pos.y())
                else:
                    self._update_measure_hover(self.last_mouse_pos.x(), self.last_mouse_pos.y(), ctrl_held=True)
            self.update()
            return

        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Shift and getattr(self, "guide_mode", False):
            self.guide_shift_held = False
            if hasattr(self, "last_mouse_pos") and not self.last_mouse_pos.isNull():
                self._handle_guide_move(self.last_mouse_pos.x(), self.last_mouse_pos.y(), shift_held=False)
            self.update()
            return
        if event.key() == Qt.Key.Key_Control:
            self.ctrl_held = False
            if hasattr(self, "last_mouse_pos") and not self.last_mouse_pos.isNull():
                if self.panel_place_mode:
                    self._handle_panel_place_move(self.last_mouse_pos.x(), self.last_mouse_pos.y())
                elif self.measure_mode:
                    self._update_measure_hover(self.last_mouse_pos.x(), self.last_mouse_pos.y(), ctrl_held=False)
                else:
                    self.measure_snap_info = None
                    self.measure_is_magnetic = False
            self.update()
            return
        super().keyReleaseEvent(event)

    def undo(self) -> str | None:
        if getattr(self, "auto_fastener_mode", False) and hasattr(self, "cancel_auto_fastener_mode"):
            self.cancel_auto_fastener_mode(quiet=True)
        desc = self.undo_stack.undo()
        if desc is not None:
            self.scene_structure_changed.emit()
            self.update()
        return desc

    def redo(self) -> str | None:
        if getattr(self, "auto_fastener_mode", False) and hasattr(self, "cancel_auto_fastener_mode"):
            self.cancel_auto_fastener_mode(quiet=True)
        desc = self.undo_stack.redo()
        if desc is not None:
            self.scene_structure_changed.emit()
            self.update()
        return desc
