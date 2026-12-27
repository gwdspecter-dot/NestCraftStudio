"""Обработка нажатий и движения мыши, колеса прокрутки и ViewCube."""

from __future__ import annotations

import math
import numpy as np
from PyQt6.QtCore import QPoint, QRect, Qt
from app.clipboard import set_anchor
from cad import camera_math
from domain.joint import (
    clamp_joint_slot_position,
    compute_joint_record_placements,
    is_single_joint_record,
    project_ray_on_joint_axis,
    single_joint_edge_margin,
)
from infra.logging_setup import get_logger

_log = get_logger("viewport")


class ViewportMousePressMoveMixin:
    """Обработка нажатий и движения мыши, колеса прокрутки и ViewCube."""

    def mousePressEvent(self, event):
        self.setFocus()
        self.last_mouse_pos = event.pos()
        self.press_pos = event.pos()
        self.is_dragging = False
        self.selection_crossing = False

        if event.button() == Qt.MouseButton.MiddleButton:
            self._middle_press_pos = QPoint(event.pos())
            self._middle_did_drag = False

        if event.button() == Qt.MouseButton.RightButton:
            self._right_press_pos = QPoint(event.pos())
            self._right_did_drag = False

        if event.button() == Qt.MouseButton.LeftButton:
            self._end_orbit()
            # ViewCube: захват для клика (грань/ребро/угол/Home) или вращения перетаскиванием куба
            if self._begin_viewcube_interaction(event.pos().x(), event.pos().y()):
                return
            if getattr(self, "stretch_mode", False) and self._handle_stretch_mouse_press(event):
                return
            # Точка привязки после Ctrl+C
            if self.clipboard_await_anchor and self.clipboard is not None:
                pt, desc = self._find_target_snap_point(event.pos().x(), event.pos().y())
                if pt is None:
                    pt = self._ray_hit_workplane(event.pos().x(), event.pos().y())
                if pt is not None:
                    set_anchor(self.clipboard, float(pt[0]), float(pt[1]), float(pt[2]))
                    self.clipboard_await_anchor = False
                    self.fastener_message.emit(
                        f"Точка привязки: {desc if desc else 'точка'} "
                        f"({pt[0]:.1f}, {pt[1]:.1f}, {pt[2]:.1f}) — Ctrl+V для вставки"
                    )
                    self.update()
                return

            # Размещение копии
            if self.paste_mode and self.clipboard is not None:
                pt = self.paste_target_point
                if pt is None:
                    pt, _ = self._find_target_snap_point(event.pos().x(), event.pos().y())
                if pt is None:
                    pt = self._ray_hit_workplane(event.pos().x(), event.pos().y())
                if pt is not None:
                    self._place_clipboard_at(pt)
                return

            # Вытягивание торца в 3D (Push-Pull) или растягивание за угол выделенной панели
            if (
                not self.drag_mode
                and not self.fastener_mode
                and self.fastener_pick_stage == 0
                and not self.measure_mode
                and not self.paste_mode
                and not self.panel_place_mode
                and not self.machining_mode
                and not getattr(self, "guide_mode", False)
                and not getattr(self, "auto_fastener_mode", False)
            ):
                picked = self._pick_closest_resize_or_face_handle(event.pos().x(), event.pos().y())
                if picked is not None:
                    kind, payload = picked
                    if kind == "face":
                        panel, face_id, _wpt, _wnrm, label = payload
                        self.resize_mode = True
                        self.resize_panel = panel
                        self.resize_face = face_id
                        self.resize_corner = None
                        self.resize_face_snap_desc = ""
                        self.resize_orig_box = (
                            float(panel.x), float(panel.y), float(panel.z),
                            float(panel.width), float(panel.height), float(panel.depth),
                        )
                        self.selecting_rect = None
                        self.fastener_message.emit(
                            f"↔ Вытягивание [{panel.name}] — {label} | Наведите на деталь для магнита | Esc — отмена"
                        )
                        self.update()
                        return
                    else:
                        panel, corner, _wpt = payload
                        self.resize_mode = True
                        self.resize_panel = panel
                        self.resize_corner = corner
                        self.resize_face = None
                        self.resize_face_snap_desc = ""
                        self.resize_orig_box = (
                            float(panel.x), float(panel.y), float(panel.z),
                            float(panel.width), float(panel.height), float(panel.depth),
                        )
                        self.selecting_rect = None
                        self.fastener_message.emit(
                            f"↔ Вытягивание угла [{panel.name}] | Наведите на деталь для магнита | Esc — отмена"
                        )
                        self.update()
                        return

                # Перетаскивание любого крепежа внутри стыка (одиночного, схемы или массива) вдоль оси стыка
                mods = event.modifiers()
                if (
                    self._can_pick_hole_in_current_mode()
                    and not (
                        mods
                        & (
                            Qt.KeyboardModifier.AltModifier
                            | Qt.KeyboardModifier.ControlModifier
                            | Qt.KeyboardModifier.ShiftModifier
                        )
                    )
                ):
                    hole_hit = self.pick_hole_at_screen(event.pos().x(), event.pos().y())
                    draggable = self._find_draggable_joint_fastener(hole_hit)
                    if draggable is not None:
                        blk, rec, joint, placement = draggable
                        is_single = is_single_joint_record(rec)
                        slot_key = str(placement.get("slot_key") or "main:1")
                        role = str(placement.get("role") or "main")
                        fname = str(placement.get("name") or "Крепёж")
                        dia = float(placement.get("diameter") or rec.diameter or 7.0)
                        depth = float(placement.get("depth") or rec.depth or 42.0)
                        init_pt = np.asarray(
                            placement.get("point", hole_hit.world_mid),
                            dtype=float,
                        )
                        t_start = float(
                            placement.get(
                                "t",
                                float(
                                    np.dot(
                                        init_pt - np.asarray(joint.origin, dtype=float),
                                        np.asarray(joint.slide_dir, dtype=float),
                                    )
                                ),
                            )
                        )
                        raw_margin = (
                            rec.params.get("margin")
                            if (is_single and isinstance(rec.params, dict))
                            else None
                        )
                        eff_margin = single_joint_edge_margin(
                            dia,
                            float(raw_margin) if raw_margin is not None else None,
                        )
                        other_slots: list[tuple[float, float]] = []
                        if not is_single:
                            for pl in compute_joint_record_placements(joint, rec):
                                if str(pl.get("slot_key") or "") != slot_key:
                                    other_dia = float(pl.get("diameter") or 8.0)
                                    other_slots.append(
                                        (
                                            float(pl.get("t", 0.0)),
                                            0.5 * (dia + other_dia) + 2.0,
                                        )
                                    )
                        self._joint_drag_state = {
                            "block": blk,
                            "record": rec,
                            "joint": joint,
                            "slot_key": slot_key,
                            "is_single": is_single,
                            "role": role,
                            "name": fname,
                            "other_slots": other_slots,
                            "old_state": rec.to_dict(),
                            "start_t": t_start,
                            "current_t": t_start,
                            "current_pt": init_pt,
                            "moved": False,
                            "diameter": dia,
                            "depth": depth,
                            "margin": float(eff_margin),
                            "fastener_id": str(placement.get("fastener_id") or rec.fastener_id or ""),
                            "face_diameter": placement.get("face_diameter"),
                            "face_depth": placement.get("face_depth"),
                            "edge_diameter": placement.get("edge_diameter"),
                            "edge_depth": placement.get("edge_depth"),
                            "butt_edge_depth": placement.get("butt_edge_depth"),
                            "cam_diameter": placement.get("cam_diameter"),
                            "cam_depth": placement.get("cam_depth"),
                            "cam_offset_x": placement.get("cam_offset_x"),
                            "cam_side": placement.get("cam_side"),
                            "shelf_pin_offset_y": placement.get("shelf_pin_offset_y"),
                            "hinge_params": placement.get("hinge_params"),
                            "corner_bracket_params": placement.get("corner_bracket_params"),
                            "double_minifix_params": placement.get("double_minifix_params"),
                        }
                        self._active_hole_owner = (blk, "joint", rec.uid)
                        self.selecting_rect = None
                        try:
                            self.setCursor(Qt.CursorShape.ClosedHandCursor)
                        except Exception as exc:
                            _log.debug("Cursor update failed on joint drag start: %s", exc)
                        self.fastener_message.emit(
                            f"Перемещение «{fname}» по стыку: тяните вдоль стыка (Esc — отмена)"
                        )
                        self.update()
                        return

            if (
                self.is_ortho
                and not self.drag_mode
                and not self.panel_place_mode
                and not self.machining_mode
                and not getattr(self, "auto_fastener_mode", False)
                and self.fastener_pick_stage == 0
            ):
                self.selecting_rect = QRect(event.pos(), event.pos())

    def mouseMoveEvent(self, event):
        dx = event.pos().x() - self.last_mouse_pos.x()
        dy = event.pos().y() - self.last_mouse_pos.y()

        # Перетаскивание самого ViewCube мышью (плавное вращение камеры вокруг 3D-pivot)
        if self._vc_press_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            drag_dist = math.hypot(
                event.pos().x() - self._vc_press_pos.x(),
                event.pos().y() - self._vc_press_pos.y(),
            )
            if drag_dist > 4.0 or self._vc_dragging:
                self._vc_dragging = True
                if self._view_anim_timer.isActive():
                    self._view_anim = None
                    self._view_anim_timer.stop()
                new_rx = camera_math.clamp_pitch(
                    float(self.rot_x) + dy * camera_math.VIEWCUBE_SENSITIVITY_DEG_PER_PX
                )
                new_ry = float(self.rot_y) + dx * camera_math.VIEWCUBE_SENSITIVITY_DEG_PER_PX
                piv = self._vc_pivot if self._vc_pivot is not None else self._get_camera_target()
                self._set_camera_state(rot_x=new_rx, rot_y=new_ry, target=piv)
                self.view_name = "custom"
                try:
                    self.setCursor(Qt.CursorShape.ClosedHandCursor)
                except Exception as exc:
                    _log.debug("Cursor update failed: %s", exc)
                self.update()
            self.last_mouse_pos = event.pos()
            return

        if getattr(self, "stretch_mode", False) and self._handle_stretch_mouse_move(event):
            return

        # Активное перетаскивание крепежа вдоль оси стыка (одиночного или элемента стыка)
        if self._joint_drag_state is not None:
            if event.buttons() & Qt.MouseButton.LeftButton:
                st = self._joint_drag_state
                joint = st["joint"]
                self._sync_viewport_matrices()
                origin, direction = self._mouse_ray(event.pos().x(), event.pos().y())
                raw_t, _raw_pt = project_ray_on_joint_axis(
                    joint,
                    origin,
                    direction,
                    margin=float(st["margin"]),
                    diameter=float(st["diameter"]),
                )
                t_pos, pt = clamp_joint_slot_position(
                    joint,
                    raw_t,
                    diameter=float(st["diameter"]),
                    margin=float(st["margin"]),
                    other_slots=st.get("other_slots"),
                    fallback_t=float(st["current_t"]),
                )
                st["current_t"] = float(t_pos)
                st["current_pt"] = pt
                if abs(float(t_pos) - float(st["start_t"])) > 0.25:
                    st["moved"] = True
                from_start = max(0.0, float(t_pos) - float(joint.t_min))
                from_end = max(0.0, float(joint.t_max) - float(t_pos))
                fname = str(st.get("name") or "Крепёж")
                self.fastener_message.emit(
                    f"Перемещение «{fname}»: {from_start:.1f} мм от начала / "
                    f"{from_end:.1f} мм от конца (Esc — отмена)"
                )
                self.is_dragging = True
                self.last_mouse_pos = event.pos()
                self.update()
                return

        # Hover ViewCube (без зажатых кнопок)
        if not event.buttons():
            self._update_viewcube_hover(event.pos().x(), event.pos().y())

        # Подсветка панели при наведении во время двухкликового выбора панелей (без Shift)
        if self.fastener_pick_stage in (1, 2) and not event.buttons():
            self._sync_viewport_matrices()
            hovered = self._pick_panel_raycast(event.pos().x(), event.pos().y())
            if self.fastener_pick_stage == 2 and hovered is self.fastener_anchor:
                hovered = None
            if hovered is not self._fastener_hover_panel:
                self._fastener_hover_panel = hovered
                try:
                    if hovered is not None:
                        self.setCursor(Qt.CursorShape.PointingHandCursor)
                    elif self._viewcube_hover is None:
                        self.unsetCursor()
                except Exception as exc:
                    _log.debug("Fastener hover cursor update failed: %s", exc)
                self.update()
            self.last_mouse_pos = event.pos()
            return

        if event.buttons() & Qt.MouseButton.MiddleButton:
            if abs(dx) > 2 or abs(dy) > 2:
                self._middle_did_drag = True

        if event.buttons() & Qt.MouseButton.RightButton:
            if abs(dx) > 2 or abs(dy) > 2:
                self._right_did_drag = True

        if self.resize_mode and self.resize_panel is not None:
            if event.buttons() & Qt.MouseButton.LeftButton:
                self.is_dragging = True
                self.ctrl_held = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
                p = self.resize_panel
                if self.resize_face is not None:
                    snap_desc = self._apply_face_push_pull(
                        p, self.resize_face, event.pos().x(), event.pos().y()
                    )
                    self.coordinates_changed.emit(p.x, p.y, p.z)
                    snap_suffix = f" | {snap_desc}" if snap_desc else ""
                    self.fastener_message.emit(
                        f"↔ Грань [{p.name}]: {p.width:.1f} × {p.height:.1f} × {p.depth:.1f} мм{snap_suffix}"
                    )
                    self.update()
                elif self.resize_corner is not None:
                    snap_desc = self._apply_corner_push_pull(
                        p, self.resize_corner, event.pos().x(), event.pos().y()
                    )
                    self.coordinates_changed.emit(p.x, p.y, p.z)
                    snap_suffix = f" | {snap_desc}" if snap_desc else ""
                    self.fastener_message.emit(
                        f"↔ Угол [{p.name}]: {p.width:.1f} × {p.height:.1f} × {p.depth:.1f} мм{snap_suffix}"
                    )
                    self.update()
            self.last_mouse_pos = event.pos()
            return

        # Hover ручек торцов (Push-Pull) и углов размера (не тратим CPU во время вращения/панорамы камеры)
        if (
            not event.buttons()
            and not self.drag_mode
            and not self.fastener_mode
            and self.fastener_pick_stage == 0
            and not self.measure_mode
            and not self.panel_place_mode
            and not self.machining_mode
            and not getattr(self, "guide_mode", False)
        ):
            picked = self._pick_closest_resize_or_face_handle(event.pos().x(), event.pos().y())
            if picked is not None:
                kind, payload = picked
                if kind == "face":
                    new_panel, new_face = payload[0], payload[1]
                    new_corner = None
                else:
                    new_panel, new_corner = payload[0], payload[1]
                    new_face = None
            else:
                new_panel = None
                new_face = None
                new_corner = None

            if (
                new_face != self.resize_hover_face
                or new_corner != self.resize_hover_corner
                or (new_panel is not self.resize_panel and not self.resize_mode)
            ):
                self.resize_hover_face = new_face
                self.resize_hover_corner = new_corner
                if not self.resize_mode:
                    self.resize_panel = new_panel
                self.update()

        # Hover 3D-отверстий (для подсветки группы стыка/ассоциации и навигации)
        if not event.buttons():
            self._update_hole_hover(event.pos().x(), event.pos().y())

        if self.machining_mode:
            if not (event.buttons() & (Qt.MouseButton.RightButton | Qt.MouseButton.MiddleButton | Qt.MouseButton.LeftButton)):
                self._handle_machining_move(event.pos().x(), event.pos().y(), mods=event.modifiers())
                self.last_mouse_pos = event.pos()
                return

        if getattr(self, "guide_mode", False):
            if not (event.buttons() & (Qt.MouseButton.RightButton | Qt.MouseButton.MiddleButton | Qt.MouseButton.LeftButton)):
                shift_held = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                self._handle_guide_move(event.pos().x(), event.pos().y(), shift_held=shift_held)
                self.last_mouse_pos = event.pos()
                return

        if self.panel_place_mode:
            self.ctrl_held = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            if not (event.buttons() & (Qt.MouseButton.RightButton | Qt.MouseButton.MiddleButton | Qt.MouseButton.LeftButton)):
                self._handle_panel_place_move(event.pos().x(), event.pos().y())
                self.last_mouse_pos = event.pos()
                return

        if self.paste_mode and self.clipboard is not None and self.clipboard.anchor is not None:
            raw, desc = self._find_target_snap_point(event.pos().x(), event.pos().y())
            if raw is None:
                raw = self._ray_hit_workplane(event.pos().x(), event.pos().y())
            if raw is not None:
                is_mag_snap = bool(desc and desc.startswith("Магнит"))
                snapped = (
                    raw
                    if is_mag_snap
                    else (self._snap_point_to_grid(raw) if hasattr(self, "_snap_point_to_grid") else raw)
                )
                self.paste_target_point = snapped
                ax = self.clipboard.anchor
                d = snapped - np.asarray(ax, dtype=float)
                snap_str = f" | {desc}" if is_mag_snap else ""
                self.fastener_message.emit(
                    f"Вставка Δ ({d[0]:.1f}, {d[1]:.1f}, {d[2]:.1f}){snap_str} | клик — поставить, Esc — отмена"
                )
            self.update()
            return

        if self.drag_mode:
            if self.drag_stage == 1:
                self.drag_hover_point, self.drag_hover_desc = self._find_base_snap_point(event.pos().x(), event.pos().y())
                msg = f"Точка зацепа: [{self.drag_hover_desc}] ({self.drag_hover_point[0]:.1f}, {self.drag_hover_point[1]:.1f}, {self.drag_hover_point[2]:.1f}) | ЛКМ — начать, Esc — отмена"
                self.fastener_message.emit(msg)
                self.update()
            elif self.drag_stage == 2:
                raw_target, self.drag_target_desc = self._find_target_snap_point(event.pos().x(), event.pos().y())
                if self.drag_base_point is not None and raw_target is not None and self._active_drag_panels():
                    delta = self._apply_axis_lock(raw_target - self.drag_base_point)
                    is_mag_snap = bool(self.drag_target_desc and self.drag_target_desc.startswith("Магнит"))
                    self.drag_face_snap_desc = self.drag_target_desc if is_mag_snap else ""
                    target = self.drag_base_point + delta
                    if not is_mag_snap:
                        snapped = self._snap_point_to_grid(target)
                        delta = snapped - self.drag_base_point
                        target = snapped
                    self.drag_target_point = target
                    dist = float(np.linalg.norm(delta))
                    axis_str = f" | ось [{self.drag_axis_lock}]" if self.drag_axis_lock else " | X/Y/Z — ось"
                    grid_str = ""
                    if self.grid_enabled and self.is_ortho and not is_mag_snap:
                        grid_str = f" | сетка {self.grid_step:g} мм"
                    msg = (
                        f"ΔX={delta[0]:+.1f} ΔY={delta[1]:+.1f} ΔZ={delta[2]:+.1f} "
                        f"(L={dist:.1f}) | {self.drag_target_desc}{grid_str}{axis_str} | ЛКМ — OK"
                    )
                    self.fastener_message.emit(msg)
                self.update()

            if not (event.buttons() & (Qt.MouseButton.RightButton | Qt.MouseButton.MiddleButton)):
                self.last_mouse_pos = event.pos()
                return

        ctrl_held = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        self.ctrl_held = ctrl_held

        if self.measure_mode or ctrl_held:
            self._update_measure_hover(event.pos().x(), event.pos().y(), ctrl_held=ctrl_held)
            if self.measure_mode and not (event.buttons() & (Qt.MouseButton.RightButton | Qt.MouseButton.MiddleButton | Qt.MouseButton.LeftButton)):
                self.last_mouse_pos = event.pos()
                return
        elif not self.measure_mode and getattr(self, "measure_snap_info", None) is not None:
            self.measure_snap_info = None
            self.measure_is_magnetic = False
            self.update()

        if getattr(self, "auto_fastener_mode", False):
            if not (event.buttons() & (Qt.MouseButton.LeftButton | Qt.MouseButton.RightButton | Qt.MouseButton.MiddleButton)):
                self._update_auto_fastener_hover(event.pos().x(), event.pos().y())
                self.last_mouse_pos = event.pos()
                return

        if self.fastener_mode and self.fastener_joint is not None:
            if not (event.buttons() & (Qt.MouseButton.RightButton | Qt.MouseButton.MiddleButton)):
                self._update_fastener_preview(event.pos().x(), event.pos().y())
                self.last_mouse_pos = event.pos()
                if not (event.buttons() & Qt.MouseButton.LeftButton):
                    return

        if event.buttons() & Qt.MouseButton.LeftButton:
            self.is_dragging = True
            if (self.fastener_mode and self.fastener_scheme is None) or self.measure_mode or self.drag_mode:
                self.last_mouse_pos = event.pos()
                return
            if self.is_ortho and self.selecting_rect is not None:
                self.selecting_rect = QRect(self.press_pos, event.pos())
                self.selection_crossing = event.pos().x() < self.press_pos.x()
                self.update()
            else:
                drag_dist = math.hypot(
                    event.pos().x() - self.press_pos.x(),
                    event.pos().y() - self.press_pos.y(),
                )
                if self._orbit_active or drag_dist > camera_math.ORBIT_DRAG_THRESHOLD_PX:
                    if not self._orbit_active:
                        if self._view_anim_timer.isActive():
                            self._view_anim = None
                            self._view_anim_timer.stop()
                        self._begin_orbit(self.press_pos.x(), self.press_pos.y())
                    self._orbit_step(dx, dy)
                    self.view_name = "custom"
                    self.update()
        elif event.buttons() & (Qt.MouseButton.RightButton | Qt.MouseButton.MiddleButton):
            if self._view_anim_timer.isActive():
                self._view_anim = None
                self._view_anim_timer.stop()
            # Панорама пропорциональна реальной дистанции до цели: далеко — быстрее, близко — точнее
            self._pan_camera_by_screen_delta(dx, dy)
            self.update()

        self.last_mouse_pos = event.pos()

    def _begin_viewcube_interaction(self, mx: int, my: int) -> bool:
        """Начало взаимодействия с ViewCube (клик или перетаскивание куба мышью)."""
        from ui.viewcube import (
            build_drawable,
            hit_test,
            is_in_viewcube_region,
            layout_for_widget,
        )

        layout = layout_for_widget(max(1, self.width()), max(1, self.height()))
        if not is_in_viewcube_region(float(mx), float(my), layout):
            return False
        drawable = build_drawable(float(self.rot_x), float(self.rot_y), layout)
        hit = hit_test(float(mx), float(my), drawable, layout)
        if hit is None:
            return False
        self._vc_press_pos = QPoint(int(mx), int(my))
        self._vc_press_hit = hit
        self._vc_dragging = False
        self._vc_pivot = self._get_camera_target()
        return True

    def _apply_viewcube_hit(self, hit: tuple[str, str]) -> bool:
        """Применяет клик по элементу ViewCube (грань / ребро / угол / Home)."""
        from ui.viewcube import target_for_hit

        kind, key = hit
        if kind == "home":
            self.go_home_view(animate=True)
            self.fastener_message.emit("Вид: Домой (изометрия)")
            return True
        rx, ry, ortho, label = target_for_hit(kind, key)
        self.view_name = key if kind == "face" else "custom"
        self.animate_camera_to(rx, ry, is_ortho=ortho)
        self.fastener_message.emit(f"Вид: {label}")
        return True

    def _try_viewcube_click(self, mx: int, my: int) -> bool:
        """Прямой клик по ViewCube: грань / ребро / угол / Home. True если обработано."""
        from ui.viewcube import build_drawable, hit_test, is_in_viewcube_region, layout_for_widget

        layout = layout_for_widget(max(1, self.width()), max(1, self.height()))
        if not is_in_viewcube_region(float(mx), float(my), layout):
            return False
        drawable = build_drawable(float(self.rot_x), float(self.rot_y), layout)
        hit = hit_test(float(mx), float(my), drawable, layout)
        if hit is None:
            return False
        return self._apply_viewcube_hit(hit)

    def _update_viewcube_hover(self, mx: int, my: int) -> None:
        from ui.viewcube import build_drawable, hit_test, is_in_viewcube_region, layout_for_widget

        layout = layout_for_widget(max(1, self.width()), max(1, self.height()))
        if not is_in_viewcube_region(float(mx), float(my), layout):
            if self._viewcube_hover is not None:
                self._viewcube_hover = None
                if not (
                    self.drag_mode
                    or self.fastener_mode
                    or self.measure_mode
                    or self.resize_mode
                    or self.panel_place_mode
                    or self.machining_mode
                ):
                    try:
                        self.unsetCursor()
                    except Exception as exc:
                        _log.debug("Unset cursor failed: %s", exc)
                self.update()
            return
        drawable = build_drawable(float(self.rot_x), float(self.rot_y), layout)
        hit = hit_test(float(mx), float(my), drawable, layout)
        if hit != self._viewcube_hover:
            self._viewcube_hover = hit
            if not (
                self.drag_mode
                or self.fastener_mode
                or self.measure_mode
                or self.resize_mode
                or self.panel_place_mode
                or self.machining_mode
            ):
                try:
                    if hit is not None:
                        self.setCursor(Qt.CursorShape.PointingHandCursor)
                    else:
                        self.unsetCursor()
                except Exception as exc:
                    _log.debug("Set cursor failed: %s", exc)
            self.update()

    def wheelEvent(self, event):
        """Зум к курсору (Shift — быстрее, Ctrl — точнее); в режиме крепежа — массив; с Alt — сечение."""
        pos = event.position() if hasattr(event, "position") else event.pos()
        mx, my = int(pos.x()), int(pos.y())
        raw_delta = float(event.angleDelta().y())
        if abs(raw_delta) < 1e-6 and hasattr(event, "pixelDelta"):
            pix_y = float(event.pixelDelta().y())
            if abs(pix_y) > 1e-6:
                raw_delta = pix_y * 1.5
        if abs(raw_delta) < 1e-6:
            return

        mods = event.modifiers() if hasattr(event, "modifiers") else Qt.KeyboardModifier.NoModifier
        if self.section_enabled and (mods & Qt.KeyboardModifier.AltModifier):
            step = 0.03 if raw_delta > 0 else -0.03
            self.set_section_ratio(self.section_ratio + step)
            return

        # Крепёж: в режиме массива колесо меняет число точек; в одиночном и схемном режимах колесо зумит сцену
        if self.fastener_mode and self.fastener_joint is not None and self.fastener_scheme is None:
            if mods & Qt.KeyboardModifier.ShiftModifier:
                self.cycle_fastener_preset(1 if raw_delta > 0 else -1)
                return
            if not self.fastener_single_mode:
                if raw_delta > 0:
                    self.fastener_count = min(6, self.fastener_count + 1)
                else:
                    self.fastener_count = max(2, self.fastener_count - 1)
                self.fastener_pitch = None
                center_t = None
                if self.fastener_preview is not None:
                    j = self.fastener_joint
                    rel = self.fastener_preview - j.origin
                    center_t = float(np.dot(rel, j.slide_dir))
                self._refresh_fastener_preview_points(center_t=center_t)
                self.fastener_message.emit(
                    f"Крепёж: ×{self.fastener_count}, отступ {self.fastener_margin:.0f} мм | Shift+колесо — пресет"
                )
                self.update()
                return

        fast = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        fine = bool(mods & Qt.KeyboardModifier.ControlModifier)
        self._zoom_camera_at_cursor(mx, my, raw_delta, fast=fast, fine=fine)
        self.update()
