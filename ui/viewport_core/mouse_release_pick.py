"""Завершение операций по отпусканию мыши, двойной клик, рамка и raycast-выбор."""

from __future__ import annotations

import math
import numpy as np
from PyQt6.QtCore import QRect, Qt
from PyQt6.QtWidgets import QMenu
from app.undo import (
    EditJointCommand,
    MovePanelCommand,
    MovePanelsCommand,
    ResizePanelCommand,
    _reapply_panel_block_joints,
)
from cad import math3d
from domain.joint import update_joint_fastener_slot_state
from infra.logging_setup import get_logger
from models.panel import Panel, normalize_texture_direction
from ui.viewport_core.gl_textures import (
    next_rotated_texture_direction,
    resolve_panel_material_texture,
    texture_direction_options_for_panel,
)

_log = get_logger("viewport")

# Параметры выбора панели по рёбрам на прозрачных видах (X-Ray / Каркас)
_EDGE_PICK_RADIUS_PX: float = 9.0
_EDGE_PICK_TIE_PX: float = 2.0
_BOX_EDGE_PAIRS: tuple[tuple[int, int], ...] = (
    (0, 1), (1, 2), (2, 3), (3, 0),
    (4, 5), (5, 6), (6, 7), (7, 4),
    (0, 4), (1, 5), (2, 6), (3, 7),
)


class ViewportMouseReleasePickMixin:
    """Завершение операций по отпусканию мыши, двойной клик, рамка и raycast-выбор."""

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._vc_press_pos is not None:
            was_drag = self._vc_dragging
            hit = self._vc_press_hit
            self._vc_press_pos = None
            self._vc_press_hit = None
            self._vc_dragging = False
            self._vc_pivot = None
            try:
                if self._viewcube_hover is not None:
                    self.setCursor(Qt.CursorShape.PointingHandCursor)
                else:
                    self.unsetCursor()
            except Exception as exc:
                _log.debug("Cursor restore failed: %s", exc)
            if not was_drag and hit is not None:
                self._apply_viewcube_hit(hit)
            self.is_dragging = False
            return

        if event.button() == Qt.MouseButton.LeftButton and self._joint_drag_state is not None:
            st = self._joint_drag_state
            self._joint_drag_state = None
            try:
                self.unsetCursor()
            except Exception as exc:
                _log.debug("Cursor restore failed on joint drag release: %s", exc)
            if st.get("moved"):
                slot_key = str(st.get("slot_key") or "main:1")
                new_state = update_joint_fastener_slot_state(
                    st["record"], st["joint"], slot_key, float(st["current_t"])
                )
                if new_state != st["old_state"]:
                    cmd = EditJointCommand(
                        st["block"],
                        st["record"].uid,
                        st["old_state"],
                        new_state,
                        "Перемещение крепежа по стыку",
                    )
                    self.undo_stack.push(cmd, execute=True)
                    self.scene_structure_changed.emit()
                    new_params = new_state.get("params") or {}
                    if st.get("is_single"):
                        pos_mm = float(new_params.get("position_t", 0.0))
                    else:
                        pos_mm = float((new_params.get("fastener_offsets") or {}).get(slot_key, 0.0))
                    fname = str(st.get("name") or "Крепёж")
                    self.fastener_message.emit(
                        f"«{fname}» перемещён по стыку ({pos_mm:.1f} мм от начала)"
                    )
            self.is_dragging = False
            self.update()
            return

        if event.button() == Qt.MouseButton.MiddleButton:
            # Короткий клик СКМ — плавный фокус на точку детали (или плоскости сцены) под курсором
            if self._middle_press_pos is not None and not self._middle_did_drag:
                click_dist = math.hypot(
                    event.pos().x() - self._middle_press_pos.x(),
                    event.pos().y() - self._middle_press_pos.y(),
                )
                if click_dist < 8.0:
                    try:
                        self._sync_viewport_matrices()
                        pt = self._cursor_focus_point(event.pos().x(), event.pos().y())
                        piv = (float(pt[0]), float(pt[1]), float(pt[2]))
                        self.animate_camera_to(
                            float(self.rot_x),
                            float(self.rot_y),
                            is_ortho=self.is_ortho,
                            target_pivot=piv,
                        )
                        self.fastener_message.emit(
                            f"Фокус на точку ({piv[0]:.0f}, {piv[1]:.0f}, {piv[2]:.0f}) мм"
                        )
                    except Exception as exc:
                        _log.debug("Middle-click focus failed: %s", exc)
            self._middle_press_pos = None
            self._middle_did_drag = False

        if event.button() == Qt.MouseButton.RightButton:
            if self.drag_mode:
                self.cancel_drag_mode()
                self.is_dragging = False
                self._right_press_pos = None
                self._right_did_drag = False
                return
            if self.machining_mode and self._right_press_pos is not None and not self._right_did_drag:
                rdist = math.hypot(
                    event.pos().x() - self._right_press_pos.x(),
                    event.pos().y() - self._right_press_pos.y(),
                )
                if rdist < 6.0:
                    self._handle_machining_right_click()
                    self.is_dragging = False
                    self._right_press_pos = None
                    self._right_did_drag = False
                    return
            if self.panel_place_mode and self._right_press_pos is not None and not self._right_did_drag:
                rdist = math.hypot(
                    event.pos().x() - self._right_press_pos.x(),
                    event.pos().y() - self._right_press_pos.y(),
                )
                if rdist < 6.0:
                    self._handle_panel_place_right_click()
                    self.is_dragging = False
                    self._right_press_pos = None
                    self._right_did_drag = False
                    return
            if getattr(self, "guide_mode", False) and self._right_press_pos is not None and not self._right_did_drag:
                rdist = math.hypot(
                    event.pos().x() - self._right_press_pos.x(),
                    event.pos().y() - self._right_press_pos.y(),
                )
                if rdist < 6.0:
                    self._handle_guide_right_click()
                    self.is_dragging = False
                    self._right_press_pos = None
                    self._right_did_drag = False
                    return
            # Короткий ПКМ без перетаскивания по отверстию или панели -> контекстное меню
            if (
                self._right_press_pos is not None
                and not self._right_did_drag
            ):
                rdist = math.hypot(
                    event.pos().x() - self._right_press_pos.x(),
                    event.pos().y() - self._right_press_pos.y(),
                )
                if rdist < 6.0 and self._can_pick_hole_in_current_mode():
                    hit = self.pick_hole_at_screen(event.pos().x(), event.pos().y())
                    if hit is not None:
                        self._right_press_pos = None
                        self._right_did_drag = False
                        self.is_dragging = False
                        self._show_hole_context_menu(hit, event.globalPosition().toPoint())
                        return
                if (
                    rdist < 6.0
                    and getattr(self, "workspace_mode", "product") != "room"
                    and not getattr(self, "fastener_mode", False)
                    and not getattr(self, "measure_mode", False)
                    and not getattr(self, "paste_mode", False)
                ):
                    picked_panel = self._pick_panel_raycast(event.pos().x(), event.pos().y())
                    if picked_panel is not None:
                        self._right_press_pos = None
                        self._right_did_drag = False
                        self.is_dragging = False
                        self._show_panel_context_menu(picked_panel, event.globalPosition().toPoint())
                        return
            self._right_press_pos = None
            self._right_did_drag = False

        if event.button() == Qt.MouseButton.LeftButton:
            was_orbit = bool(getattr(self, "_orbit_active", False))
            self._end_orbit()
            click_dist = math.hypot(event.pos().x() - self.press_pos.x(), event.pos().y() - self.press_pos.y())
            is_click = (click_dist < 8.0) and not was_orbit

            if self.resize_mode and self.resize_panel is not None:
                p = self.resize_panel
                old_box = self.resize_orig_box
                new_box = (
                    float(p.x), float(p.y), float(p.z),
                    float(p.width), float(p.height), float(p.depth),
                )
                self.resize_mode = False
                self.resize_corner = None
                self.resize_face = None
                self.resize_face_snap_desc = ""
                self.resize_orig_box = None
                if old_box is not None and any(abs(a - b) > 1e-6 for a, b in zip(old_box, new_box, strict=True)):
                    # уже применено live — только записать в undo
                    cmd = ResizePanelCommand(p, old_box, new_box)
                    self.undo_stack.push(cmd, execute=False)
                    p.rebuild_geometry()
                    _reapply_panel_block_joints(p)
                    self.coordinates_changed.emit(p.x, p.y, p.z)
                    self.scene_structure_changed.emit()
                    self.panel_clicked.emit(p)
                    self.fastener_message.emit(
                        f"Размер [{p.name}]: {p.width:.1f} × {p.height:.1f} × {p.depth:.1f} мм"
                    )
                self.update()
                self.is_dragging = False
                return

            if getattr(self, "auto_fastener_mode", False):
                if is_click:
                    self._handle_auto_fastener_click(event.pos().x(), event.pos().y())
                self.is_dragging = False
                return

            if self.machining_mode:
                if is_click:
                    self._handle_machining_click(event.pos().x(), event.pos().y(), mods=event.modifiers())
                self.is_dragging = False
                return

            if getattr(self, "guide_mode", False):
                if is_click:
                    shift_held = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                    self._handle_guide_click(event.pos().x(), event.pos().y(), shift_held=shift_held)
                self.is_dragging = False
                return

            if self.panel_place_mode:
                if is_click:
                    self.ctrl_held = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
                    self._handle_panel_place_click(event.pos().x(), event.pos().y())
                self.is_dragging = False
                return

            if self.drag_mode:
                drag_panels = self._active_drag_panels()
                if self.drag_stage == 1 and is_click:
                    # ОДНОКРАТНЫЙ КЛИК ЛКМ по точке за которую тащим детали:
                    if self.drag_hover_point is not None:
                        self.drag_base_point = np.copy(self.drag_hover_point)
                        self.drag_base_desc = self.drag_hover_desc
                    else:
                        base_pt, base_desc = self._find_base_snap_point(event.pos().x(), event.pos().y())
                        self.drag_base_point = np.copy(base_pt)
                        self.drag_base_desc = base_desc

                    self.drag_target_point = np.copy(self.drag_base_point)
                    self.drag_target_desc = "Начальное положение"
                    self.drag_stage = 2  # ПОСЛЕ ОДНОКРАТНОГО КЛИКА ДЕТАЛИ СРАЗУ СЛЕДУЮТ ЗА КУРСОРОМ!

                    if len(drag_panels) == 1:
                        label = f"[{drag_panels[0].name}]"
                    else:
                        label = f"[Деталей: {len(drag_panels)}]"
                    msg = (
                        f"{label} перемещение (зацеп: {self.drag_base_desc}) | "
                        "ЛКМ — зафиксировать | [Ctrl] — магнит | Esc/ПКМ — отмена"
                    )
                    self.fastener_message.emit(msg)
                    self.update()
                    self.is_dragging = False
                    return
                elif self.drag_stage == 2 and is_click:
                    # ВТОРОЙ ОДНОКРАТНЫЙ КЛИК ЛКМ: фиксируем с учётом оси + проверка коллизий
                    if self.drag_base_point is not None and self.drag_target_point is not None and drag_panels:
                        delta = self._apply_axis_lock(self.drag_target_point - self.drag_base_point)
                        dx, dy, dz = float(delta[0]), float(delta[1]), float(delta[2])
                        drag_blocks = list(getattr(self, "drag_blocks", []) or [])
                        orig_positions = list(getattr(self, "drag_orig_positions", []) or [])
                        if len(orig_positions) != len(drag_panels):
                            orig_positions = [
                                (float(p.x), float(p.y), float(p.z)) for p in drag_panels
                            ]
                        if len(drag_panels) == 1 and not drag_blocks:
                            moved = drag_panels[0]
                            old_xyz = orig_positions[0]
                            new_xyz = (old_xyz[0] + dx, old_xyz[1] + dy, old_xyz[2] + dz)
                            cmd = MovePanelCommand(moved, old_xyz, new_xyz)
                            self.undo_stack.push(cmd, execute=True)
                            self.coordinates_changed.emit(moved.x, moved.y, moved.z)
                            self.scene_structure_changed.emit()
                            self.panel_clicked.emit(moved)
                            hits = self._check_panel_collisions(moved)
                            if hits:
                                names = ", ".join(f"{p.name} ({int(v)} мм³)" for p, v in hits[:4])
                                msg = f"'{moved.name}' на ({new_xyz[0]:.1f}, {new_xyz[1]:.1f}, {new_xyz[2]:.1f}) — пересечение: {names}"
                                for p, _v in hits:
                                    p.selected = True
                                moved.selected = True
                            else:
                                msg = f"'{moved.name}' зафиксирована: ({new_xyz[0]:.1f}, {new_xyz[1]:.1f}, {new_xyz[2]:.1f})"
                        else:
                            new_positions = [
                                (ox + dx, oy + dy, oz + dz) for ox, oy, oz in orig_positions
                            ]
                            cmd = MovePanelsCommand(
                                drag_panels,
                                orig_positions,
                                new_positions,
                                moved_blocks=drag_blocks,
                            )
                            self.undo_stack.push(cmd, execute=True)
                            primary = drag_panels[0]
                            self.coordinates_changed.emit(primary.x, primary.y, primary.z)
                            self.scene_structure_changed.emit()
                            self.panel_clicked.emit(primary)
                            hits = self._check_panels_collisions(drag_panels)
                            if hits:
                                names = ", ".join(f"{p.name} ({int(v)} мм³)" for p, v in hits[:4])
                                msg = (
                                    f"Перемещено деталей: {len(drag_panels)} "
                                    f"(ΔX={dx:+.1f}, ΔY={dy:+.1f}, ΔZ={dz:+.1f}) — пересечение: {names}"
                                )
                                for p, _v in hits:
                                    p.selected = True
                            else:
                                msg = (
                                    f"Перемещено деталей: {len(drag_panels)} "
                                    f"(ΔX={dx:+.1f}, ΔY={dy:+.1f}, ΔZ={dz:+.1f})"
                                )
                        self.fastener_message.emit(msg)
                        self.cancel_drag_mode(quiet=True)
                        self.update()
                        self.is_dragging = False
                        return

            if self.ctrl_held and not self.measure_mode and not self.is_dragging and getattr(self, "measure_snap_panel", None) is not None:
                snap_panel = self.measure_snap_panel
                shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                if not shift:
                    for b in self.blocks:
                        b.selected = False
                        for p in b.panels:
                            p.selected = False
                snap_panel.selected = True
                self.coordinates_changed.emit(snap_panel.x, snap_panel.y, snap_panel.z)
                self.panel_clicked.emit(snap_panel)
                self.update()
                self.is_dragging = False
                return

            if self.measure_mode and not self.is_dragging:
                ctrl_held = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier) or self.ctrl_held
                self._handle_measure_click(event.pos().x(), event.pos().y(), ctrl_held=ctrl_held)
                self.is_dragging = False
                return

            if self.fastener_mode and self.fastener_joint is not None:
                if self.fastener_scheme is None or is_click or not self.is_dragging:
                    self._place_fastener_at_preview()
                self.is_dragging = False
                return

            if self.is_ortho and self.selecting_rect is not None and self.fastener_pick_stage == 0 and not self.fastener_pick_second:
                r = self.selecting_rect.normalized()
                # Рамка ≥ 8px — рамочное выделение; иначе обычный клик
                if not is_click and (r.width() >= 8 or r.height() >= 8):
                    self._select_panels_in_rect(r)
                    self.selecting_rect = None
                    self.selection_crossing = False
                    self.update()
                    self.is_dragging = False
                    return
                self.selecting_rect = None
                self.selection_crossing = False

            # is_click: даже если is_dragging=True из-за дрожания мыши — выделяем кликом
            if is_click or not self.is_dragging:
                # Alt+клик ЛКМ по отверстию — мгновенный переход к стыку / ассоциации
                if (
                    is_click
                    and bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
                    and self._can_pick_hole_in_current_mode()
                ):
                    hit = self.pick_hole_at_screen(event.pos().x(), event.pos().y())
                    if hit is not None:
                        self._navigate_to_hole_hit(hit)
                        self.is_dragging = False
                        return

                self._sync_viewport_matrices()
                clicked_panel = self._pick_panel_raycast(event.pos().x(), event.pos().y())

                # Двухкликовый выбор панелей для крепежа / схемы стыка (без Shift)
                if self.fastener_pick_stage == 1:
                    if clicked_panel is not None:
                        for b in self.blocks:
                            b.selected = False
                            for p in b.panels:
                                p.selected = p is clicked_panel
                        clicked_panel.selected = True
                        self.fastener_anchor = clicked_panel
                        self.fastener_pick_stage = 2
                        self.fastener_pick_second = True
                        self._fastener_hover_panel = None
                        self.panel_clicked.emit(clicked_panel)
                        if self.fastener_scheme is not None:
                            self.fastener_message.emit(
                                f"Схема «{self.fastener_scheme.name}» (2/2): панель 1 «{clicked_panel.name}» — "
                                "наведите и кликните вторую панель (Esc — выход)"
                            )
                        else:
                            self.fastener_message.emit(
                                f"Панель 1: {clicked_panel.name} — "
                                "наведите и кликните вторую панель на стыке (Esc — отмена)"
                            )
                        self.is_dragging = False
                        self.update()
                        return
                    self.is_dragging = False
                    return

                if (
                    (self.fastener_pick_stage == 2 or self.fastener_pick_second)
                    and self.fastener_anchor is not None
                ):
                    if clicked_panel is self.fastener_anchor and self.fastener_scheme is not None:
                        self._continue_scheme_pick_mode(
                            f"Схема «{self.fastener_scheme.name}» (1/2): выберите первую панель (Esc — выход)"
                        )
                        self.is_dragging = False
                        return
                    if clicked_panel is not None and clicked_panel is not self.fastener_anchor:
                        if self.fastener_scheme is not None:
                            msg = self._activate_scheme_joint_preview(
                                self.fastener_anchor,
                                clicked_panel,
                            )
                        else:
                            msg = self._activate_joint_mode(
                                self.fastener_anchor,
                                clicked_panel,
                                self.fastener_diameter,
                                self.fastener_depth,
                                single_mode=self.fastener_single_mode,
                            )
                        if msg != "OK":
                            self.fastener_message.emit(msg)
                        self.panel_clicked.emit(clicked_panel)
                        self.is_dragging = False
                        self.update()
                        return
                    self.is_dragging = False
                    return

                # В режиме помещения можно напрямую конструировать и выделять панели,
                # а если клик не попал по панели — выделяем объект помещения (изделие/препятствие/стену)
                if (
                    self.workspace_mode == "room"
                    and self.room_workspace is not None
                    and clicked_panel is None
                ):
                    for b in self.blocks:
                        b.selected = False
                        for p in b.panels:
                            p.selected = False
                    self._active_hole_owner = None
                    room_hit = self._pick_room_object_raycast(event.pos().x(), event.pos().y())
                    self.selected_room_object = room_hit
                    if room_hit is not None:
                        self.room_object_selected.emit(room_hit[0], room_hit[1])
                    else:
                        self.room_object_selected.emit("", "")
                    self.is_dragging = False
                    self.update()
                    return

                self.selected_room_object = None
                self._active_hole_owner = None
                shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)

                if not shift:
                    for b in self.blocks:
                        b.selected = False
                        for p in b.panels:
                            p.selected = False

                if clicked_panel:
                    if shift and clicked_panel.selected:
                        clicked_panel.selected = False
                    else:
                        clicked_panel.selected = True
                    self.coordinates_changed.emit(clicked_panel.x, clicked_panel.y, clicked_panel.z)

                self.panel_clicked.emit(clicked_panel)
                self.update()

        self.is_dragging = False

    def mouseDoubleClickEvent(self, event):
        """Двойной клик СКМ — вписать выделение/сцену в экран; ЛКМ — отверстие или изделие в помещении."""
        if event.button() == Qt.MouseButton.MiddleButton:
            # Блокируем последующий mouseReleaseEvent СКМ, чтобы не перебить анимацию fit_view одиночным фокусом
            self._middle_press_pos = None
            self._middle_did_drag = True
            self.fit_view(animate=True)
            return
        if event.button() == Qt.MouseButton.LeftButton and self._viewcube_hover is None:
            if self._can_pick_hole_in_current_mode():
                hole_hit = self.pick_hole_at_screen(event.pos().x(), event.pos().y())
                if hole_hit is not None:
                    self._navigate_to_hole_hit(hole_hit)
                    return
            if self.workspace_mode == "room" and self.room_workspace is not None:
                self._sync_viewport_matrices()
                hit = self._pick_room_object_raycast(event.pos().x(), event.pos().y())
                if hit is not None and hit[0] == "product":
                    self.selected_room_object = hit
                    self.room_object_selected.emit(hit[0], hit[1])
                    self.room_product_edit_requested.emit(hit[1])
                    self.update()
                    return
        super().mouseDoubleClickEvent(event)

    def _select_panels_in_rect(self, rect: QRect):
        """
        Рамковое выделение:
        - слева направо: полное вхождение;
        - справа налево: пересечение.
        """
        dpr = float(self.devicePixelRatioF())
        vp = self._vp_size
        is_crossing = self.selection_crossing
        mvp = self._mvp

        for b in self.blocks:
            b.selected = False
            for p in b.panels:
                p.selected = False

        found_any = None
        for block in self.blocks:
            for p in block.panels:
                if hasattr(p, "world_corners"):
                    corners = p.world_corners()
                else:
                    x2, y2, z2 = p.x + p.width, p.y + p.height, p.z + p.depth
                    corners = [
                        (p.x, p.y, p.z), (x2, p.y, p.z), (x2, y2, p.z), (p.x, y2, p.z),
                        (p.x, p.y, z2), (x2, p.y, z2), (x2, y2, z2), (p.x, y2, z2)
                    ]
                inside_count = 0
                total_corners = len(corners)
                for cx, cy, cz in corners:
                    try:
                        wx, wy, _wz = math3d.project(cx, cy, cz, mvp, vp)
                        screen_x = wx / dpr
                        screen_y = (vp[3] - wy) / dpr
                        if rect.contains(int(screen_x), int(screen_y)):
                            inside_count += 1
                    except Exception as exc:
                        _log.debug("Ошибка проекции вершины при выделении рамкой: %s", exc)

                if is_crossing:
                    selected_condition = inside_count > 0
                else:
                    selected_condition = inside_count == total_corners

                if selected_condition:
                    p.selected = True
                    found_any = p

        self.panel_clicked.emit(found_any)

    def _show_panel_context_menu(self, panel: Panel, global_pos) -> None:
        """Контекстное меню по короткому ПКМ на панели в 3D (поворот/направление текстуры)."""
        if not getattr(panel, "selected", False):
            for blk in self.blocks:
                blk.selected = False
                for p in blk.panels:
                    p.selected = (p is panel)
            self.panel_clicked.emit(panel)
            self.update()

        menu = QMenu(self)
        title_act = menu.addAction(f"Деталь: {panel.name}")
        title_act.setEnabled(False)
        menu.addSeparator()

        ctx = getattr(self, "app_context", None)
        catalog = getattr(ctx, "catalog", None) if ctx is not None else None
        _tex_path, grain_dir = resolve_panel_material_texture(panel, catalog)
        next_dir = next_rotated_texture_direction(panel, grain_dir)
        act_rotate = menu.addAction("Повернуть текстуру на 90°")

        dir_menu = menu.addMenu("Направление текстуры")
        cur_dir = normalize_texture_direction(getattr(panel, "texture_direction", "auto"))
        dir_actions: dict = {}
        for label, code in texture_direction_options_for_panel(panel):
            act = dir_menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(cur_dir == code)
            dir_actions[act] = code

        chosen = menu.exec(global_pos)
        if chosen is None:
            return
        if chosen is act_rotate:
            self.panel_texture_direction_requested.emit(panel, next_dir)
        elif chosen in dir_actions:
            new_code = dir_actions[chosen]
            if new_code != cur_dir:
                self.panel_texture_direction_requested.emit(panel, new_code)

    def _is_transparent_pick_mode(self) -> bool:
        """True в режимах X-Ray / Каркас, где нужно выбирать детали внутри корпуса по рёбрам."""
        return getattr(self, "display_mode", "solid") in ("xray", "wireframe") or bool(
            getattr(self, "wireframe_only", False)
        )

    @staticmethod
    def _panel_pick_edge_segments(p: Panel) -> np.ndarray | None:
        """Возвращает 3D-сегменты рёбер панели ``(2*K, 3)``: B-Rep ``edge_data`` или 12 рёбер OBB."""
        edge_data = getattr(p, "edge_data", None)
        if edge_data is not None and len(edge_data) >= 2:
            return np.asarray(edge_data, dtype=np.float64)
        if hasattr(p, "world_corners"):
            corners = p.world_corners()
        else:
            x2, y2, z2 = p.x + p.width, p.y + p.height, p.z + p.depth
            corners = [
                (p.x, p.y, p.z), (x2, p.y, p.z), (x2, y2, p.z), (p.x, y2, p.z),
                (p.x, p.y, z2), (x2, p.y, z2), (x2, y2, z2), (p.x, y2, z2),
            ]
        pts = []
        for a, b in _BOX_EDGE_PAIRS:
            pts.append(corners[a])
            pts.append(corners[b])
        return np.asarray(pts, dtype=np.float64)

    def _pick_panel_by_edge_screen(
        self,
        mouse_x: int,
        mouse_y: int,
        *,
        plane=None,
        focus_set: set | None = None,
        has_ghosts: bool = False,
        max_dist_px: float = _EDGE_PICK_RADIUS_PX,
    ):
        """Выбирает панель по ближайшему к курсору ребру в экранных координатах (как в БАЗИСе)."""
        mvp = getattr(self, "_mvp", None)
        vp = getattr(self, "_vp_size", None)
        if mvp is None or vp is None:
            return None
        dpr = float(self.devicePixelRatioF())
        allow_ghost_direct = bool(
            getattr(self, "fastener_pick_stage", 0) != 0
            or getattr(self, "fastener_pick_second", False)
        )

        best_opaque = None
        best_opaque_key: tuple[float, float] = (float("inf"), float("inf"))
        best_ghost = None
        best_ghost_key: tuple[float, float] = (float("inf"), float("inf"))

        def _is_better(cand: tuple[float, float], cur: tuple[float, float]) -> bool:
            if cur[0] == float("inf"):
                return True
            if abs(cand[0] - cur[0]) <= _EDGE_PICK_TIE_PX:
                return cand[1] < cur[1]
            return cand[0] < cur[0]

        for block in self.blocks:
            for p in block.panels:
                if not getattr(p, "visible", True):
                    continue
                segs = self._panel_pick_edge_segments(p)
                if segs is None:
                    continue
                hit = math3d.nearest_screen_segment_hit(
                    (float(mouse_x), float(mouse_y)),
                    segs,
                    mvp,
                    vp,
                    dpr,
                    section_plane=plane,
                    max_dist_px=max_dist_px,
                )
                if hit is None:
                    continue
                if has_ghosts and focus_set is not None and p not in focus_set and not allow_ghost_direct:
                    if _is_better(hit, best_ghost_key):
                        best_ghost_key = hit
                        best_ghost = p
                else:
                    if _is_better(hit, best_opaque_key):
                        best_opaque_key = hit
                        best_opaque = p

        return best_opaque if best_opaque is not None else best_ghost

    def _pick_panel_raycast(self, mouse_x: int, mouse_y: int):
        plane = self.current_section_plane()
        focus_set = self._get_focus_panels_set() if self.ghost_others_mode else set()
        has_ghosts = bool(self.ghost_others_mode and focus_set)

        # На прозрачных видах (X-Ray / Каркас) приоритет — выбор по ближайшему ребру,
        # чтобы легко выделять полки и внутренние детали сквозь фасад или боковину.
        if self._is_transparent_pick_mode():
            edge_hit = self._pick_panel_by_edge_screen(
                mouse_x,
                mouse_y,
                plane=plane,
                focus_set=focus_set,
                has_ghosts=has_ghosts,
            )
            if edge_hit is not None:
                return edge_hit

        origin, ray_dir = self._mouse_ray(mouse_x, mouse_y)
        closest_opaque = None
        min_t_opaque = float("inf")
        closest_ghost = None
        min_t_ghost = float("inf")

        for block in self.blocks:
            for p in block.panels:
                if not getattr(p, "visible", True):
                    continue
                t_hit = self._intersect_ray_panel(origin, ray_dir, p)
                if t_hit is None:
                    continue
                hit_pt = origin + t_hit * ray_dir
                if plane is not None and not math3d.point_passes_clip_plane(
                    float(hit_pt[0]), float(hit_pt[1]), float(hit_pt[2]), plane
                ):
                    continue
                if has_ghosts and p not in focus_set and not (self.fastener_pick_stage != 0 or self.fastener_pick_second):
                    if t_hit < min_t_ghost:
                        min_t_ghost = t_hit
                        closest_ghost = p
                else:
                    if t_hit < min_t_opaque:
                        min_t_opaque = t_hit
                        closest_opaque = p

        return closest_opaque if closest_opaque is not None else closest_ghost

    @classmethod
    def _intersect_ray_panel(cls, ray_origin, ray_dir, p: Panel):
        """Точное пересечение луча с панелью: OBB broad-phase + B-Rep mesh при наличии вырезов."""
        if hasattr(p, "has_rotation") and p.has_rotation() and hasattr(p, "world_to_local") and hasattr(p, "unrotate_vector"):
            lox, loy, loz = p.world_to_local(float(ray_origin[0]), float(ray_origin[1]), float(ray_origin[2]))
            ldx, ldy, ldz = p.unrotate_vector(float(ray_dir[0]), float(ray_dir[1]), float(ray_dir[2]))
            l_orig = np.array([lox, loy, loz], dtype=float)
            l_dir = np.array([ldx, ldy, ldz], dtype=float)
            box_min = np.array([0.0, 0.0, 0.0], dtype=float)
            box_max = np.array([float(p.width), float(p.height), float(p.depth)], dtype=float)
            t_box = cls._intersect_ray_aabb(l_orig, l_dir, box_min, box_max)
        else:
            box_min = np.array([float(p.x), float(p.y), float(p.z)], dtype=float)
            box_max = np.array([float(p.x + p.width), float(p.y + p.height), float(p.z + p.depth)], dtype=float)
            t_box = cls._intersect_ray_aabb(ray_origin, ray_dir, box_min, box_max)

        if t_box is None:
            return None

        # Если у детали есть пазы, отверстия или модификаторы — уточняем попадание по B-Rep сетке,
        # чтобы луч свободно проходил сквозь вырезы и сквозные отверстия.
        has_features = bool(
            getattr(p, "grooves", None)
            or getattr(p, "modifiers", None)
            or getattr(p, "holes", None)
        )
        mesh = getattr(p, "mesh_data", None)
        if has_features and isinstance(mesh, (tuple, list)) and len(mesh) >= 2:
            verts, tris = mesh[0], mesh[1]
            if verts is not None and tris is not None and len(tris) > 12:
                pose_ok = True
                if getattr(p, "geometry_pending", False) and hasattr(p, "pose_key"):
                    pose_ok = getattr(p, "_mesh_pose_key", None) == p.pose_key()
                if pose_ok:
                    return math3d.ray_intersect_mesh(ray_origin, ray_dir, verts, tris, min_t=0.0)
        return t_box

    @staticmethod
    def _intersect_ray_aabb(ray_origin, ray_dir, box_min, box_max):
        t_min = 0.0
        t_max = float("inf")
        for i in range(3):
            if abs(ray_dir[i]) < 1e-8:
                if ray_origin[i] < box_min[i] or ray_origin[i] > box_max[i]:
                    return None
            else:
                inv_d = 1.0 / ray_dir[i]
                t1 = (box_min[i] - ray_origin[i]) * inv_d
                t2 = (box_max[i] - ray_origin[i]) * inv_d
                if t1 > t2:
                    t1, t2 = t2, t1
                t_min = max(t_min, t1)
                t_max = min(t_max, t2)
                if t_min > t_max:
                    return None
        return t_min
