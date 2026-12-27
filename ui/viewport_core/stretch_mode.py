"""Интерактивный режим инструмента «Резиновая нить» (Stretch) в 3D/2D-вьюпорте.

Порядок работы (аналогично БАЗИС-Мебельщик):
1. Активация инструмента (кнопка / Правка → Резиновая нить / клавиша S).
2. Этап 1: выделение области рамкой — перетаскиванием ЛКМ или двумя кликами ЛКМ (1-й угол → 2-й угол).
   Полностью попавшие в рамку панели переносятся, пересечённые — растягиваются.
3. Этап 2: клик ЛКМ по базовой точке (с привязками к затронутым и соседним панелям)
   или прямой ввод оси X/Y/Z + числа в мм + Enter.
4. Этап 3: интерактивный предпросмотр смещения/растяжения в плоскости через базовую точку
   с ортогональным прилипанием к осям X/Y/Z (±12°, Alt — свободно, X/Y/Z — жёсткая ось,
   Shift — снять ось, цифры + Enter — точное смещение в мм, ЛКМ — зафиксировать, Esc/ПКМ — отмена).
"""

from __future__ import annotations

import math
import numpy as np
from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen

from app.undo import StretchPanelsCommand
from cad import math3d
from cad.guide_math import snap_round_vec3
from domain.snap_engine import SnapType
from domain.stretch import (
    StretchPlan,
    apply_ortho_snap,
    build_stretch_plan,
    preview_stretched_corners,
)
from infra.logging_setup import get_logger
from ui.theme import current_theme

_log = get_logger("viewport.stretch")

_STRETCH_BOX_EDGES: tuple[tuple[int, int], ...] = (
    (0, 1), (1, 2), (2, 3), (3, 0),
    (4, 5), (5, 6), (6, 7), (7, 4),
    (0, 4), (1, 5), (2, 6), (3, 7),
)


class ViewportStretchModeMixin:
    """Интерактивный режим «Резиновая нить» (Stretch) для Viewport3D."""

    def start_stretch_mode(self) -> None:
        """Включает режим «Резиновая нить» (этап 1: выделение области рамкой)."""
        if getattr(self, "workspace_mode", "product") == "room":
            self.fastener_message.emit(
                "Резиновая нить доступна в режиме редактирования изделия"
            )
            return
        if hasattr(self, "cancel_drag_mode"):
            self.cancel_drag_mode(quiet=True)
        if hasattr(self, "stop_measure_mode"):
            self.stop_measure_mode()
        if hasattr(self, "stop_fastener_mode"):
            self.stop_fastener_mode()
        if hasattr(self, "_stop_machining_and_placement_modes"):
            self._stop_machining_and_placement_modes()

        self.setMouseTracking(True)
        self.stretch_mode = True
        self.stretch_stage = 1
        self.stretch_rect = None
        self._stretch_rect_anchor: QPoint | None = None
        self.stretch_plan = None
        self.stretch_base_point = None
        self.stretch_target_point = None
        self.stretch_hover_point = None
        self.stretch_hover_desc = ""
        self.stretch_target_desc = ""
        self.stretch_axis_lock = None
        self.stretch_input_buffer = ""
        self.selecting_rect = None
        try:
            self.setCursor(Qt.CursorShape.CrossCursor)
        except Exception as exc:
            _log.debug("Cursor update failed on stretch start: %s", exc)
        if hasattr(self, "stretch_mode_changed"):
            self.stretch_mode_changed.emit(True)
        self.fastener_message.emit(
            "Резиновая нить (1/3): выделите рамкой часть изделия (протяните ЛКМ или 2 клика) | Esc — отмена"
        )
        self.update()

    def cancel_stretch_mode(self, quiet: bool = False) -> None:
        """Выключает режим «Резиновая нить» без изменения модели."""
        was_active = bool(getattr(self, "stretch_mode", False))
        self.stretch_mode = False
        self.stretch_stage = 0
        self.stretch_rect = None
        self._stretch_rect_anchor = None
        self.stretch_plan = None
        self.stretch_base_point = None
        self.stretch_target_point = None
        self.stretch_hover_point = None
        self.stretch_hover_desc = ""
        self.stretch_target_desc = ""
        self.stretch_axis_lock = None
        self.stretch_input_buffer = ""
        try:
            self.unsetCursor()
        except Exception as exc:
            _log.debug("Cursor restore failed on stretch cancel: %s", exc)
        if was_active and hasattr(self, "stretch_mode_changed"):
            self.stretch_mode_changed.emit(False)
        if was_active and not quiet:
            self.fastener_message.emit("Резиновая нить отменена")
        self.update()

    def _stretch_plan_panels(self) -> list:
        plan = getattr(self, "stretch_plan", None)
        if plan is None or plan.is_empty():
            return []
        return [it.panel for it in plan.items]

    def _stretch_plan_center(self) -> np.ndarray:
        """Центр габаритного AABB всех затронутых панелей (fallback для базовой плоскости)."""
        panels = self._stretch_plan_panels()
        if not panels:
            return np.asarray(self._focus_reference_point(), dtype=float)
        xs: list[float] = []
        ys: list[float] = []
        zs: list[float] = []
        for p in panels:
            if hasattr(p, "world_aabb"):
                mn, mx = p.world_aabb()
                xs.extend((float(mn[0]), float(mx[0])))
                ys.extend((float(mn[1]), float(mx[1])))
                zs.extend((float(mn[2]), float(mx[2])))
            else:
                xs.extend((float(p.x), float(p.x + p.width)))
                ys.extend((float(p.y), float(p.y + p.height)))
                zs.extend((float(p.z), float(p.z + p.depth)))
        return np.array(
            [0.5 * (min(xs) + max(xs)), 0.5 * (min(ys) + max(ys)), 0.5 * (min(zs) + max(zs))],
            dtype=float,
        )

    def _find_stretch_base_point(self, mx: int, my: int) -> tuple[np.ndarray, str]:
        """Ищет базовую точку на этапе 2: точки затронутых панелей → магнит сцены → плоскость через центр."""
        self._sync_viewport_matrices()
        dpr = float(self.devicePixelRatioF())
        vp = self._vp_size
        mvp = self._mvp
        plan_panels = self._stretch_plan_panels()
        multi = len(plan_panels) > 1

        # 1. Точки привязки (углы / середины рёбер / центры) затронутых панелей
        best_pt = None
        best_desc = ""
        min_screen_dist = 24.0
        for p in plan_panels:
            for item in self._collect_panel_snap_points(p, label_prefix=p.name if multi else ""):
                pt, desc = item[0], item[1]
                try:
                    wx, wy, wz = math3d.project(pt[0], pt[1], pt[2], mvp, vp)
                    if wz < 0.0 or wz > 1.0:
                        continue
                    sx = wx / dpr
                    sy = (vp[3] - wy) / dpr
                    dist = math.hypot(sx - mx, sy - my)
                    if dist < min_screen_dist:
                        min_screen_dist = dist
                        best_pt = np.asarray(pt, dtype=float).copy()
                        best_desc = desc
                except Exception as exc:
                    _log.debug("Ошибка проекции базовой точки Резиновой нити: %s", exc)
        if best_pt is not None:
            return best_pt, best_desc

        # 2. Магнитная привязка к любой видимой панели сцены
        mag_pt, mag_desc = self._find_magnetic_snap_point(mx, my, exclude_panel=None, base_radius=20.0)
        if mag_pt is not None:
            return np.asarray(mag_pt, dtype=float).copy(), mag_desc

        # 3. Пересечение луча с плоскостью вида / рабочей плоскостью через центр выделенных панелей
        origin, ray_dir = self._mouse_ray(mx, my)
        center = self._stretch_plan_center()
        is_ortho = bool(getattr(self, "is_ortho", False))
        n_ax = self._view_plane_normal_axis() if is_ortho else None
        cam_fwd = self._camera_axes()[2]
        proj_pt, proj_desc = math3d.project_ray_to_drag_plane(
            origin,
            ray_dir,
            center,
            is_ortho=is_ortho,
            normal_axis=n_ax,
            camera_forward=cam_fwd,
            axis_lock=None,
            fallback_pivot=center,
        )
        return np.asarray(proj_pt, dtype=float), proj_desc

    def _find_stretch_target_point(
        self,
        mx: int,
        my: int,
    ) -> tuple[np.ndarray, str, bool]:
        """Ищет целевую точку на этапе 3 относительно `stretch_base_point` (исключая затронутые панели).

        Возвращает `(world_pt, description, is_magnetic_snap)`.
        """
        self._sync_viewport_matrices()
        ref_pt = (
            np.asarray(self.stretch_base_point, dtype=float)
            if self.stretch_base_point is not None
            else self._stretch_plan_center()
        )
        is_ortho = bool(getattr(self, "is_ortho", False))
        n_ax = self._view_plane_normal_axis() if is_ortho else None
        cam_fwd = self._camera_axes()[2]
        lock = getattr(self, "stretch_axis_lock", None)

        def _clamp_to_view_plane(pt: np.ndarray) -> np.ndarray:
            out = np.asarray(pt, dtype=float).copy()
            if is_ortho and lock is None:
                if n_ax in (0, 1, 2):
                    out[int(n_ax)] = float(ref_pt[int(n_ax)])
                else:
                    out = out - float(np.dot(out - ref_pt, cam_fwd)) * cam_fwd
            return out

        # 1. Направляющие (пересечения)
        guide_snap = None
        if hasattr(self, "_resolve_snap_at_screen") and hasattr(self, "guide_manager"):
            if self.guide_manager.count() > 0 and bool(getattr(self, "guides_visible", True)):
                wp = self._active_workplane()
                g_ref_uv = wp.world_to_local(float(ref_pt[0]), float(ref_pt[1]), float(ref_pt[2]))
                guide_snap, _ = self._resolve_snap_at_screen(mx, my, plane=wp, ref_uv=g_ref_uv)
                if guide_snap is not None and guide_snap.snap_type == SnapType.INTERSECTION:
                    return (
                        _clamp_to_view_plane(np.asarray(guide_snap.world_pos, dtype=float)),
                        f"Привязка: {guide_snap.label}",
                        True,
                    )

        # 2. Магнитные точки остальных (незатронутых) панелей
        plan_panels = self._stretch_plan_panels()
        excluded = tuple(plan_panels) if plan_panels else None
        mag_pt, mag_label = self._find_magnetic_snap_point(
            mx, my, exclude_panel=excluded, base_radius=20.0
        )
        if mag_pt is not None:
            sx_r, sy_r, sz_r = snap_round_vec3((float(mag_pt[0]), float(mag_pt[1]), float(mag_pt[2])))
            return _clamp_to_view_plane(np.array([sx_r, sy_r, sz_r], dtype=float)), mag_label, True

        if guide_snap is not None and guide_snap.snap_type in (
            SnapType.GUIDE_EDGE,
            SnapType.PERPENDICULAR,
        ):
            return (
                _clamp_to_view_plane(np.asarray(guide_snap.world_pos, dtype=float)),
                f"Привязка: {guide_snap.label}",
                True,
            )

        # 3. Проекция луча на плоскость через `stretch_base_point` (в 2D — плоскость вида, в 3D — через base_point)
        origin, ray_dir = self._mouse_ray(mx, my)
        proj_pt, proj_desc = math3d.project_ray_to_drag_plane(
            origin,
            ray_dir,
            ref_pt,
            is_ortho=is_ortho,
            normal_axis=n_ax,
            camera_forward=cam_fwd,
            axis_lock=lock,
            fallback_pivot=ref_pt,
        )
        return np.asarray(proj_pt, dtype=float), proj_desc, False

    def _apply_stretch_axis_lock(
        self,
        delta: np.ndarray,
        *,
        allow_ortho_snap: bool = True,
    ) -> np.ndarray:
        """Применяет блокировку оси (X/Y/Z), ограничения 2D-вида и орто-прилипание (±12°)."""
        out = np.array(delta, dtype=float)
        lock = getattr(self, "stretch_axis_lock", None)
        if lock == "X":
            return np.array([out[0], 0.0, 0.0], dtype=float)
        if lock == "Y":
            return np.array([0.0, out[1], 0.0], dtype=float)
        if lock == "Z":
            return np.array([0.0, 0.0, out[2]], dtype=float)
        if getattr(self, "is_ortho", False):
            vname = getattr(self, "view_name", "iso")
            if vname in ("front", "back"):
                out[2] = 0.0
            elif vname == "top":
                out[1] = 0.0
            elif vname in ("left", "right"):
                out[0] = 0.0
        if allow_ortho_snap:
            sx, sy, sz = apply_ortho_snap((float(out[0]), float(out[1]), float(out[2])))
            out = np.array([sx, sy, sz], dtype=float)
        return out

    def _current_stretch_delta(self) -> tuple[float, float, float]:
        """Возвращает текущее смещение `(dx, dy, dz)` для предпросмотра и фиксации."""
        buf = str(getattr(self, "stretch_input_buffer", "") or "").strip()
        if buf and buf not in ("+", "-", ".", "+.", "-."):
            try:
                val = float(buf.replace(",", "."))
                if math.isfinite(val):
                    axis = self._resolve_numeric_stretch_axis()
                    if axis == "X":
                        return (val, 0.0, 0.0)
                    if axis == "Y":
                        return (0.0, val, 0.0)
                    if axis == "Z":
                        return (0.0, 0.0, val)
            except ValueError as exc:
                _log.debug("Неполный числовой ввод Резиновой нити %r: %s", buf, exc)
        base = getattr(self, "stretch_base_point", None)
        target = getattr(self, "stretch_target_point", None)
        if base is not None and target is not None:
            d = target - base
            return (float(d[0]), float(d[1]), float(d[2]))
        return (0.0, 0.0, 0.0)

    def _resolve_numeric_stretch_axis(self) -> str:
        """Определяет ось для прямого числового ввода: явная блокировка X/Y/Z или ведущая ось движения."""
        lock = getattr(self, "stretch_axis_lock", None)
        if lock in ("X", "Y", "Z"):
            return lock
        base = getattr(self, "stretch_base_point", None)
        target = getattr(self, "stretch_target_point", None)
        if base is not None and target is not None:
            d = target - base
            mag = [abs(float(d[0])), abs(float(d[1])), abs(float(d[2]))]
            if max(mag) > 1e-4:
                return ("X", "Y", "Z")[int(max(range(3), key=lambda i: mag[i]))]
        vname = getattr(self, "view_name", "iso")
        if vname in ("left", "right"):
            return "Z"
        return "X"

    def _build_stretch_plan_from_screen_rect(self, rect: QRect) -> StretchPlan:
        """Строит `StretchPlan` для всех видимых панелей относительно экранной рамки `rect`."""
        self._sync_viewport_matrices()
        dpr = float(self.devicePixelRatioF())
        vp = self._vp_size
        mvp = self._mvp
        norm_rect = rect.normalized()

        def _point_inside(wx: float, wy: float, wz: float) -> bool:
            try:
                sx_phys, sy_phys, sz = math3d.project(wx, wy, wz, mvp, vp)
                if sz < 0.0 or sz > 1.0:
                    return False
                sx = sx_phys / dpr
                sy = (vp[3] - sy_phys) / dpr
                return norm_rect.contains(int(round(sx)), int(round(sy)))
            except Exception as exc:
                _log.debug("Ошибка проекции угла для Резиновой нити: %s", exc)
                return False

        return build_stretch_plan(self.blocks, _point_inside)

    def _finish_stretch_rect_selection(self, rect: QRect, mx: int, my: int) -> None:
        """Завершает выбор области рамкой и переводит в этап 2 (выбор базовой точки)."""
        norm = rect.normalized()
        self.stretch_rect = None
        self._stretch_rect_anchor = None
        if norm.width() < 8 and norm.height() < 8:
            self.fastener_message.emit(
                "Резиновая нить: укажите два противоположных угла рамки вокруг части изделия | Esc — отмена"
            )
            self.update()
            return
        plan = self._build_stretch_plan_from_screen_rect(norm)
        if plan.is_empty():
            self.fastener_message.emit(
                "Резиновая нить: в рамку не попало ни одной детали — выделите заново | Esc — отмена"
            )
            self.update()
            return
        self.stretch_plan = plan
        self.stretch_stage = 2
        self.stretch_input_buffer = ""
        pt, desc = self._find_stretch_base_point(mx, my)
        self.stretch_hover_point = np.asarray(pt, dtype=float)
        self.stretch_hover_desc = desc
        self.fastener_message.emit(
            f"Резиновая нить (2/3): перенос {plan.move_count}, растяжение {plan.stretch_count} | "
            "Кликните базовую точку (ЛКМ) или введите X/Y/Z + число + Enter"
        )
        self.update()

    def _handle_stretch_mouse_press(self, event) -> bool:
        """Обрабатывает нажатие ЛКМ в режиме «Резиновая нить»."""
        if not getattr(self, "stretch_mode", False):
            return False
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        if self.stretch_stage == 1:
            if getattr(self, "_stretch_rect_anchor", None) is None:
                self.stretch_rect = QRect(event.pos(), event.pos())
            self.update()
            return True
        return True

    def _handle_stretch_mouse_move(self, event) -> bool:
        """Обрабатывает движение мыши в режиме «Резиновая нить»."""
        if not getattr(self, "stretch_mode", False):
            return False
        if event.buttons() & (Qt.MouseButton.RightButton | Qt.MouseButton.MiddleButton):
            return False

        mx, my = event.pos().x(), event.pos().y()
        if self.stretch_stage == 1:
            anchor = getattr(self, "_stretch_rect_anchor", None)
            if anchor is not None:
                self.stretch_rect = QRect(anchor, event.pos())
                self.update()
            elif (event.buttons() & Qt.MouseButton.LeftButton) and self.stretch_rect is not None:
                self.stretch_rect = QRect(self.press_pos, event.pos())
                self.is_dragging = True
                self.update()
            self.last_mouse_pos = event.pos()
            return True

        if self.stretch_stage == 2:
            pt, desc = self._find_stretch_base_point(mx, my)
            self.stretch_hover_point = np.asarray(pt, dtype=float)
            self.stretch_hover_desc = desc
            self.update()
            self.last_mouse_pos = event.pos()
            return True

        if self.stretch_stage == 3 and self.stretch_base_point is not None:
            raw_target, desc, is_mag = self._find_stretch_target_point(mx, my)
            alt_free = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
            delta = self._apply_stretch_axis_lock(
                raw_target - self.stretch_base_point,
                allow_ortho_snap=(not is_mag and not alt_free),
            )
            if not is_mag and getattr(self, "grid_enabled", False) and getattr(self, "is_ortho", False):
                step = max(0.1, float(getattr(self, "grid_step", 50.0)))
                delta = np.array(
                    [round(float(delta[i]) / step) * step for i in range(3)],
                    dtype=float,
                )
            self.stretch_target_point = self.stretch_base_point + delta
            self.stretch_target_desc = desc
            axis_str = (
                f" | ось [{self.stretch_axis_lock}]"
                if self.stretch_axis_lock
                else " | X/Y/Z — ось"
            )
            buf_str = f" | ввод: {self.stretch_input_buffer} мм" if self.stretch_input_buffer else ""
            self.fastener_message.emit(
                f"Резиновая нить: ΔX={delta[0]:+.1f} ΔY={delta[1]:+.1f} ΔZ={delta[2]:+.1f} мм"
                f"{axis_str}{buf_str} | ЛКМ/Enter — применить | Esc — отмена"
            )
            self.update()
            self.last_mouse_pos = event.pos()
            return True
        return False

    def _handle_stretch_mouse_release(self, event) -> bool:
        """Обрабатывает отпускание ЛКМ/ПКМ в режиме «Резиновая нить»."""
        if not getattr(self, "stretch_mode", False):
            return False

        if event.button() == Qt.MouseButton.RightButton:
            if self._right_press_pos is not None and not self._right_did_drag:
                rdist = math.hypot(
                    event.pos().x() - self._right_press_pos.x(),
                    event.pos().y() - self._right_press_pos.y(),
                )
                if rdist < 6.0:
                    self.cancel_stretch_mode()
                    self.is_dragging = False
                    self._right_press_pos = None
                    self._right_did_drag = False
                    return True
            return False

        if event.button() != Qt.MouseButton.LeftButton:
            return False

        mx, my = event.pos().x(), event.pos().y()
        click_dist = math.hypot(mx - self.press_pos.x(), my - self.press_pos.y())
        is_click = click_dist < 8.0

        if self.stretch_stage == 1:
            self.is_dragging = False
            anchor = getattr(self, "_stretch_rect_anchor", None)
            if anchor is not None:
                # Второй клик двухкликовой рамки (как в БАЗИСе)
                self._finish_stretch_rect_selection(QRect(anchor, event.pos()), mx, my)
                return True
            if is_click:
                # Первый клик двухкликовой рамки — запоминаем 1-й угол
                self._stretch_rect_anchor = QPoint(event.pos())
                self.stretch_rect = QRect(event.pos(), event.pos())
                self.fastener_message.emit(
                    "Резиновая нить (1/3): укажите второй угол рамки (ЛКМ) | Esc — отмена"
                )
                self.update()
                return True
            if self.stretch_rect is not None:
                self._finish_stretch_rect_selection(self.stretch_rect, mx, my)
                return True
            return True

        if self.stretch_stage == 2 and is_click:
            if self.stretch_hover_point is not None:
                base = np.copy(self.stretch_hover_point)
            else:
                pt, _ = self._find_stretch_base_point(mx, my)
                base = np.asarray(pt, dtype=float)
            self.stretch_base_point = base
            self.stretch_target_point = np.copy(base)
            self.stretch_stage = 3
            self.is_dragging = False
            self.fastener_message.emit(
                "Резиновая нить (3/3): ведите курсор вдоль оси (X/Y/Z — ось, число + Enter — точно) | "
                "ЛКМ — зафиксировать"
            )
            self.update()
            return True

        if self.stretch_stage == 3 and is_click:
            delta = self._current_stretch_delta()
            self._commit_stretch(delta)
            self.is_dragging = False
            return True

        self.is_dragging = False
        return True

    def _handle_stretch_key(self, event) -> bool:
        """Обрабатывает клавиатуру в режиме «Резиновая нить» (Esc, X/Y/Z, числовой ввод, Enter)."""
        if not getattr(self, "stretch_mode", False):
            return False

        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.cancel_stretch_mode()
            return True

        if self.stretch_stage in (2, 3):
            if key == Qt.Key.Key_X:
                self.stretch_axis_lock = "X"
                self._emit_stretch_input_status()
                self.update()
                return True
            if key == Qt.Key.Key_Y:
                self.stretch_axis_lock = "Y"
                self._emit_stretch_input_status()
                self.update()
                return True
            if key == Qt.Key.Key_Z:
                self.stretch_axis_lock = "Z"
                self._emit_stretch_input_status()
                self.update()
                return True
            if key == Qt.Key.Key_Shift:
                self.stretch_axis_lock = None
                self._emit_stretch_input_status()
                self.update()
                return True
            if key == Qt.Key.Key_Backspace and self.stretch_input_buffer:
                self.stretch_input_buffer = self.stretch_input_buffer[:-1]
                self._emit_stretch_input_status()
                self.update()
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                delta = self._current_stretch_delta()
                if any(abs(v) > 1e-6 for v in delta):
                    self._commit_stretch(delta)
                else:
                    self.fastener_message.emit("Резиновая нить: смещение равно 0 — введите число или укажите точку")
                return True
            ch = str(event.text() or "")
            if ch and ch in "0123456789+-.,":
                if ch in "+-" and self.stretch_input_buffer:
                    return True
                if ch in ".," and ("." in self.stretch_input_buffer or "," in self.stretch_input_buffer):
                    return True
                self.stretch_input_buffer += ch
                self._emit_stretch_input_status()
                self.update()
                return True
        return False

    def _emit_stretch_input_status(self) -> None:
        axis = self._resolve_numeric_stretch_axis()
        buf = self.stretch_input_buffer
        if buf:
            self.fastener_message.emit(
                f"Резиновая нить: ось [{axis}] смещение = {buf} мм | Enter — применить | Esc — отмена"
            )
        else:
            lock_str = f"ось [{self.stretch_axis_lock}]" if self.stretch_axis_lock else "все оси"
            self.fastener_message.emit(
                f"Резиновая нить ({lock_str}) | введите число + Enter или кликните точку"
            )

    def _commit_stretch(self, delta_xyz: tuple[float, float, float]) -> None:
        """Фиксирует операцию «Резиновая нить» в стек отмены и обновляет сцену."""
        plan = getattr(self, "stretch_plan", None)
        if plan is None or plan.is_empty():
            self.cancel_stretch_mode(quiet=True)
            return
        cmd = StretchPanelsCommand(plan, delta_xyz)
        if not cmd.has_changes():
            self.cancel_stretch_mode(quiet=True)
            self.fastener_message.emit("Резиновая нить: без изменений")
            return
        self.undo_stack.push(cmd, execute=True)
        dx, dy, dz = delta_xyz
        primary = plan.items[0].panel
        self.coordinates_changed.emit(primary.x, primary.y, primary.z)
        self.scene_structure_changed.emit()
        self.panel_clicked.emit(primary)
        self.fastener_message.emit(
            f"Резиновая нить применена: ΔX={dx:+.1f}, ΔY={dy:+.1f}, ΔZ={dz:+.1f} мм "
            f"(перенос {plan.move_count}, растяжение {plan.stretch_count})"
        )
        self.cancel_stretch_mode(quiet=True)
        self.update()

    def _draw_stretch_overlay(self, painter: QPainter) -> None:
        """Отрисовывает рамку выбора и 3D-предпросмотр «Резиновой нити» поверх вьюпорта."""
        if not getattr(self, "stretch_mode", False):
            return

        if self.stretch_stage == 1 and self.stretch_rect is not None:
            r = self.stretch_rect.normalized()
            if r.width() >= 2 or r.height() >= 2:
                pen = QPen(QColor(245, 124, 0), 2, Qt.PenStyle.DashLine)
                painter.setPen(pen)
                painter.setBrush(QColor(245, 124, 0, 38))
                painter.drawRect(r)
            return

        plan = getattr(self, "stretch_plan", None)
        if plan is None or plan.is_empty():
            return

        delta = self._current_stretch_delta()
        pen_move = QPen(QColor(30, 136, 229), 2, Qt.PenStyle.SolidLine)
        pen_stretch = QPen(QColor(245, 124, 0), 2, Qt.PenStyle.DashLine)

        for item in plan.items:
            corners_3d = preview_stretched_corners(item, delta)
            pts_2d: list[tuple[float, float] | None] = [
                self._project_to_screen(np.asarray(pt, dtype=float)) for pt in corners_3d
            ]
            painter.setPen(pen_stretch if item.mode == "stretch" else pen_move)
            for a, b in _STRETCH_BOX_EDGES:
                pa = pts_2d[a]
                pb = pts_2d[b]
                if pa is not None and pb is not None:
                    painter.drawLine(int(pa[0]), int(pa[1]), int(pb[0]), int(pb[1]))

        # Маркер базовой / целевой точки и вектор смещения
        base_pt = self.stretch_base_point if self.stretch_stage == 3 else self.stretch_hover_point
        if base_pt is not None:
            bscr = self._project_to_screen(base_pt)
            if bscr is not None:
                painter.setPen(QPen(QColor(245, 124, 0), 2))
                painter.setBrush(QColor(245, 124, 0, 160))
                painter.drawEllipse(QPoint(int(bscr[0]), int(bscr[1])), 5, 5)
                if self.stretch_stage == 3:
                    end_pt = base_pt + np.asarray(delta, dtype=float)
                    escr = self._project_to_screen(end_pt)
                    if escr is not None:
                        painter.setPen(QPen(QColor(245, 124, 0), 2, Qt.PenStyle.DashLine))
                        painter.drawLine(int(bscr[0]), int(bscr[1]), int(escr[0]), int(escr[1]))
                        painter.setBrush(QColor(30, 136, 229, 200))
                        painter.drawEllipse(QPoint(int(escr[0]), int(escr[1])), 5, 5)

        # Компактный HUD-бейдж смещения
        dx, dy, dz = delta
        if any(abs(v) > 1e-4 for v in delta) or self.stretch_input_buffer:
            t = current_theme()
            axis_lbl = (
                f" [{self._resolve_numeric_stretch_axis()}]"
                if (self.stretch_axis_lock or self.stretch_input_buffer)
                else ""
            )
            if self.stretch_input_buffer:
                label = f"Резиновая нить{axis_lbl}: {self.stretch_input_buffer} мм"
            else:
                label = f"Резиновая нить{axis_lbl}: ΔX={dx:+.1f}  ΔY={dy:+.1f}  ΔZ={dz:+.1f} мм"
            font = QFont()
            font.setPointSize(9)
            font.setBold(True)
            painter.setFont(font)
            fm = painter.fontMetrics()
            tw = fm.horizontalAdvance(label) + 18
            th = fm.height() + 10
            box_rect = QRect(16, 16, tw, th)
            painter.setPen(QPen(QColor(t.accent), 1))
            painter.setBrush(QColor(t.bg_panel))
            painter.drawRoundedRect(box_rect, 4, 4)
            painter.setPen(QColor(t.text))
            painter.drawText(box_rect, Qt.AlignmentFlag.AlignCenter, label)
