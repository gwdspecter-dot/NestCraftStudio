"""Интерактивный инструмент вспомогательных направляющих (FSM + inline-ввод + /N)."""

from __future__ import annotations

import math

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPainter
from app.undo import AddGuideCommand, AddGuidesBatchCommand, ClearPlaneGuidesCommand
from cad.guide_math import (
    compute_parallel_offset,
    intersect_ray_workplane,
    normalize_dir_2d,
    quantize_direction_2d,
    signed_offset_from_line_2d,
    snap_round,
)
from domain.guides import (
    compute_divide_span_guides,
    new_guide_id,
    parse_guide_inline_input,
)
from domain.snap_engine import SnapEngine, SnapResult, SnapType
from infra.logging_setup import get_logger
from models.guide import (
    GuideLine,
    WorkPlane,
    make_standard_workplane,
    plane_id_for_view,
)
from ui.viewport_core.guide_draw import draw_guides_3d, draw_guides_overlay

_log = get_logger("viewport")

_GUIDE_INPUT_CHARS: frozenset[str] = frozenset("0123456789.,+-*/()")
_MAX_GUIDE_INPUT_LEN: int = 40


class ViewportGuideToolMixin:
    """Конечный автомат инструмента направляющих, inline-ввод и интеграция с ``SnapEngine``."""

    def _active_workplane(self) -> WorkPlane:
        """Возвращает текущую рабочую плоскость для направляющих и ``SnapEngine``."""
        mgr = self.guide_manager
        if getattr(self, "is_ortho", False):
            pid = plane_id_for_view(getattr(self, "view_name", "iso"), fallback=mgr.active_plane_id)
            mgr.active_plane_id = pid
        return make_standard_workplane(mgr.active_plane_id, getattr(self, "bounding_frame", None))

    def _sync_snap_cache(self) -> None:
        self.scene_snap_cache.sync(
            getattr(self, "blocks", ()),
            bounding_frame=getattr(self, "bounding_frame", None),
            section_plane=self.current_section_plane() if hasattr(self, "current_section_plane") else None,
        )

    def _resolve_snap_at_screen(
        self,
        mx: int,
        my: int,
        *,
        plane: WorkPlane | None = None,
        ref_uv: tuple[float, float] | None = None,
        disable_snaps: bool = False,
        snap_radius_px: float = 14.0,
    ) -> tuple[SnapResult | None, tuple[float, float, float] | None]:
        """Единый вызов ``SnapEngine.resolve(...)`` для инструментов вьюпорта."""
        self._sync_viewport_matrices()
        self._sync_snap_cache()
        wp = plane or self._active_workplane()
        origin, ray_dir = self._mouse_ray(mx, my)
        hit_world = intersect_ray_workplane(
            (float(origin[0]), float(origin[1]), float(origin[2])),
            (float(ray_dir[0]), float(ray_dir[1]), float(ray_dir[2])),
            wp,
        )
        cam = (self._mvp, self._vp_size, float(self.devicePixelRatioF()))
        is_ortho = bool(getattr(self, "is_ortho", False))
        res = self.snap_engine.resolve(
            (float(mx), float(my)),
            wp,
            cam,
            guide_manager=self.guide_manager if getattr(self, "guides_visible", True) else None,
            snap_cache=self.scene_snap_cache,
            snap_radius_px=snap_radius_px,
            grid_enabled=bool(getattr(self, "grid_enabled", False) and is_ortho),
            grid_step_mm=float(getattr(self, "grid_step", 50.0) or 50.0),
            ref_uv=ref_uv,
            cursor_world_on_plane=hit_world,
            project_edges_in_2d=is_ortho,
            disable_snaps=disable_snaps,
        )
        return res, hit_world

    def _resolve_guide_snap_for_point(
        self,
        mx: int,
        my: int,
        *,
        ref_point: tuple[float, float, float] | None = None,
    ) -> SnapResult | None:
        """Возвращает привязку к направляющим/пересечениям для инструментов панелей и сдвига."""
        if self.guide_manager.count() <= 0 or not bool(getattr(self, "guides_visible", True)):
            return None
        wp = self._active_workplane()
        ref_uv = (
            wp.world_to_local(float(ref_point[0]), float(ref_point[1]), float(ref_point[2]))
            if ref_point is not None
            else None
        )
        snap_res, _ = self._resolve_snap_at_screen(mx, my, plane=wp, ref_uv=ref_uv)
        return snap_res

    def start_guide_mode(self) -> None:
        """Включает инструмент построения вспомогательных направляющих."""
        if getattr(self, "measure_mode", False) and hasattr(self, "stop_measure_mode"):
            self.stop_measure_mode()
        if getattr(self, "fastener_mode", False) and hasattr(self, "stop_fastener_mode"):
            self.stop_fastener_mode()
        if getattr(self, "panel_place_mode", False) and hasattr(self, "stop_panel_placement"):
            self.stop_panel_placement(quiet=True)
        if getattr(self, "machining_mode", False) and hasattr(self, "stop_machining_mode"):
            self.stop_machining_mode(quiet=True)
        if getattr(self, "auto_fastener_mode", False) and hasattr(self, "cancel_auto_fastener_mode"):
            self.cancel_auto_fastener_mode(quiet=True)
        if getattr(self, "drag_mode", False) and hasattr(self, "cancel_drag_mode"):
            self.cancel_drag_mode(quiet=True)
        if getattr(self, "paste_mode", False) or getattr(self, "clipboard_await_anchor", False):
            if hasattr(self, "cancel_paste_mode"):
                self.cancel_paste_mode(quiet=True)

        self.guide_mode = True
        self._reset_guide_tool_state()
        self.snap_engine.reset_hysteresis()
        self.setMouseTracking(True)
        try:
            self.setCursor(Qt.CursorShape.CrossCursor)
        except Exception as exc:
            _log.debug("Не удалось установить курсор инструмента направляющих: %s", exc)
        self.guide_mode_changed.emit(True)
        self._emit_guide_status()
        last_pos = getattr(self, "last_mouse_pos", None)
        if last_pos is not None and not last_pos.isNull() and getattr(self, "_gl_ready", False):
            self._handle_guide_move(last_pos.x(), last_pos.y())
        else:
            self.update()

    def stop_guide_mode(self, quiet: bool = False) -> None:
        """Выключает инструмент направляющих и сбрасывает незавершённый ввод."""
        was_active = bool(getattr(self, "guide_mode", False))
        self.guide_mode = False
        self._reset_guide_tool_state()
        self.snap_engine.reset_hysteresis()
        if was_active:
            try:
                self.unsetCursor()
            except Exception as exc:
                _log.debug("Не удалось сбросить курсор инструмента направляющих: %s", exc)
            self.guide_mode_changed.emit(False)
            if not quiet:
                self.fastener_message.emit("Инструмент направляющих завершён")
            self.update()

    def toggle_guide_mode(self) -> bool:
        """Переключает режим построения направляющих."""
        if getattr(self, "guide_mode", False):
            self.stop_guide_mode()
            return False
        self.start_guide_mode()
        return True

    def set_guides_visible(self, visible: bool) -> None:
        """Включает или выключает отображение всех направляющих во вьюпорте."""
        self.guides_visible = bool(visible)
        self.guides_changed.emit()
        self.update()

    def toggle_guides_visible(self) -> bool:
        """Инвертирует видимость направляющих во вьюпорте."""
        self.set_guides_visible(not bool(getattr(self, "guides_visible", True)))
        return self.guides_visible

    def clear_active_plane_guides(self) -> int:
        """Очищает направляющие текущей плоскости одной командой ``UndoStack``."""
        wp = self._active_workplane()
        cnt = self.guide_manager.count(wp.plane_id)
        if cnt <= 0:
            self.fastener_message.emit(f"На плоскости «{wp.label}» нет направляющих")
            return 0
        cmd = ClearPlaneGuidesCommand(
            self.guide_manager,
            wp.plane_id,
            f"Очистить направляющие ({wp.label})",
        )
        self.undo_stack.push(cmd, execute=True)
        self.guides_changed.emit()
        self.scene_structure_changed.emit()
        self.fastener_message.emit(f"Удалено направляющих ({wp.label}): {cnt}")
        self.update()
        return cnt

    def _reset_guide_tool_state(self) -> None:
        self.guide_state = "IDLE"
        self.guide_base_origin = None
        self.guide_base_dir = None
        self.guide_base_source_id = None
        self.guide_base_desc = ""
        self.guide_p1_uv = None
        self.guide_cursor_world = None
        self.guide_cursor_uv = None
        self.guide_input_buf = ""
        self.guide_input_spec = None
        self.guide_preview_lines = []
        self.guide_preview_offset_mm = 0.0
        self.guide_snap_result = None
        self.guide_hover_edge = None

    def _recompute_guide_preview(self) -> None:
        wp = self._active_workplane()
        state = self.guide_state
        cur_uv = self.guide_cursor_uv
        if state == "DRAG_PARALLEL" and self.guide_base_origin is not None and self.guide_base_dir is not None:
            side_pt = cur_uv or self.guide_base_origin
            spec = self.guide_input_spec
            if spec is not None and spec.kind == "offset" and spec.value_mm is not None:
                off = float(spec.value_mm)
                self.guide_preview_offset_mm = off
                new_orig = compute_parallel_offset(
                    self.guide_base_origin, self.guide_base_dir, side_pt, off
                )
                self.guide_preview_lines = [
                    GuideLine(
                        id="preview",
                        plane_id=wp.plane_id,
                        origin=(snap_round(new_orig[0]), snap_round(new_orig[1])),
                        direction=self.guide_base_dir,
                        kind="infinite",
                        source_id=self.guide_base_source_id,
                        offset_mm=abs(off),
                    )
                ]
                return

            if spec is not None and spec.kind == "divide" and spec.divide_count is not None:
                self._sync_snap_cache()
                edges_uv = [
                    (a, b)
                    for a, b, _eid, _lbl in self.scene_snap_cache.edges_on_plane_2d(
                        wp, project_all=bool(getattr(self, "is_ortho", False))
                    )
                ]
                created, span = compute_divide_span_guides(
                    self.guide_base_origin,
                    self.guide_base_dir,
                    side_pt,
                    spec.divide_count,
                    wp,
                    guide_manager=self.guide_manager,
                    candidate_segments_uv=edges_uv,
                    source_id=self.guide_base_source_id,
                )
                self.guide_preview_lines = created
                self.guide_preview_offset_mm = float(span or 0.0)
                return

            # Свободное перетаскивание параллельной линии
            signed = signed_offset_from_line_2d(self.guide_base_origin, self.guide_base_dir, side_pt)
            off = snap_round(abs(signed))
            self.guide_preview_offset_mm = off
            new_orig = compute_parallel_offset(
                self.guide_base_origin, self.guide_base_dir, side_pt, off
            )
            self.guide_preview_lines = [
                GuideLine(
                    id="preview",
                    plane_id=wp.plane_id,
                    origin=(snap_round(new_orig[0]), snap_round(new_orig[1])),
                    direction=self.guide_base_dir,
                    kind="infinite",
                    source_id=self.guide_base_source_id,
                    offset_mm=off,
                )
            ]
            return

        if state == "DRAG_ANGLE" and self.guide_p1_uv is not None and cur_uv is not None:
            du = cur_uv[0] - self.guide_p1_uv[0]
            dv = cur_uv[1] - self.guide_p1_uv[1]
            if math.hypot(du, dv) < 1e-4:
                self.guide_preview_lines = []
                return
            if getattr(self, "guide_shift_held", False):
                # Shift: жёсткая фиксация к 0 / 45 / 90 градусам
                d_vec = quantize_direction_2d(du, dv, tol_deg=22.5)
            else:
                d_vec = quantize_direction_2d(du, dv, tol_deg=0.5)
            self.guide_preview_lines = [
                GuideLine(
                    id="preview",
                    plane_id=wp.plane_id,
                    origin=self.guide_p1_uv,
                    direction=d_vec,
                    kind="angle",
                )
            ]
            return

        self.guide_preview_lines = []

    def _handle_guide_move(self, mx: int, my: int, *, shift_held: bool = False) -> None:
        if not getattr(self, "guide_mode", False):
            return
        self.guide_shift_held = bool(shift_held)
        wp = self._active_workplane()

        disable_snaps = bool(shift_held and self.guide_state == "DRAG_PARALLEL")
        ref_uv = self.guide_p1_uv if self.guide_state == "DRAG_ANGLE" else None
        snap, hit_world = self._resolve_snap_at_screen(
            mx,
            my,
            plane=wp,
            ref_uv=ref_uv,
            disable_snaps=disable_snaps,
        )
        self.guide_snap_result = snap

        if snap is not None:
            self.guide_cursor_world = snap.world_pos
            self.guide_cursor_uv = snap.plane_uv
        elif hit_world is not None:
            self.guide_cursor_world = hit_world
            u, v = wp.world_to_local(hit_world[0], hit_world[1], hit_world[2])
            self.guide_cursor_uv = (snap_round(u), snap_round(v))
        else:
            self.guide_cursor_world = None
            self.guide_cursor_uv = None

        if self.guide_state == "IDLE":
            cam = (self._mvp, self._vp_size, float(self.devicePixelRatioF()))
            self.guide_hover_edge = SnapEngine.pick_nearest_edge_screen(
                (float(mx), float(my)),
                wp,
                cam,
                guide_manager=self.guide_manager if getattr(self, "guides_visible", True) else None,
                snap_cache=self.scene_snap_cache,
                cursor_world_on_plane=hit_world,
                max_dist_px=12.0,
                project_edges_in_2d=bool(getattr(self, "is_ortho", False)),
            )
        else:
            self.guide_hover_edge = None

        self._recompute_guide_preview()
        self._emit_guide_status()
        self.update()

    def _handle_guide_click(self, mx: int, my: int, *, shift_held: bool = False) -> None:
        if not getattr(self, "guide_mode", False):
            return
        self._handle_guide_move(mx, my, shift_held=shift_held)
        wp = self._active_workplane()

        if self.guide_state == "IDLE":
            snap = self.guide_snap_result
            hover = self.guide_hover_edge
            prefer_point = snap is not None and snap.snap_type in (
                SnapType.VERTEX,
                SnapType.INTERSECTION,
            )
            if hover is not None and not prefer_point:
                h_orig, h_dir, sid, desc = hover
                self.guide_state = "DRAG_PARALLEL"
                self.guide_base_origin = h_orig
                self.guide_base_dir = normalize_dir_2d(h_dir[0], h_dir[1])
                self.guide_base_source_id = sid
                self.guide_base_desc = desc
                self.guide_input_buf = ""
                self.guide_input_spec = None
                self._recompute_guide_preview()
                self._emit_guide_status()
                self.update()
                return

            if self.guide_cursor_uv is not None:
                self.guide_state = "DRAG_ANGLE"
                self.guide_p1_uv = self.guide_cursor_uv
                self.guide_input_buf = ""
                self.guide_input_spec = None
                self._recompute_guide_preview()
                self._emit_guide_status()
                self.update()
            return

        if self.guide_state in ("DRAG_PARALLEL", "DRAG_ANGLE"):
            self._commit_current_guide_preview(wp)

    def _commit_current_guide_preview(self, wp: WorkPlane) -> bool:
        if self.guide_state == "DRAG_PARALLEL":
            spec = self.guide_input_spec
            if self.guide_input_buf and (spec is None or not spec.is_valid):
                msg = spec.error if (spec is not None and spec.error) else "Некорректный ввод"
                self.fastener_message.emit(f"Направляющая: {msg}")
                return False
            if spec is not None and spec.kind == "divide" and not self.guide_preview_lines:
                self.fastener_message.emit(
                    "Деление проёма: не найдена параллельная граница в сторону курсора"
                )
                return False

        if not self.guide_preview_lines:
            return False

        if len(self.guide_preview_lines) > 1:
            created = [
                GuideLine(
                    id=new_guide_id(),
                    plane_id=wp.plane_id,
                    origin=g.origin,
                    direction=g.direction,
                    kind=g.kind,
                    source_id=g.source_id,
                    offset_mm=g.offset_mm,
                )
                for g in self.guide_preview_lines
            ]
            cmd = AddGuidesBatchCommand(
                self.guide_manager,
                created,
                f"Направляющие ({len(created)} шт.)",
            )
            self.undo_stack.push(cmd, execute=True)
            self.fastener_message.emit(f"Добавлено направляющих: {len(created)} ({wp.label})")
        else:
            g = self.guide_preview_lines[0]
            real = GuideLine(
                id=new_guide_id(),
                plane_id=wp.plane_id,
                origin=g.origin,
                direction=g.direction,
                kind=g.kind,
                source_id=g.source_id,
                offset_mm=g.offset_mm,
            )
            cmd = AddGuideCommand(self.guide_manager, real, f"Направляющая ({wp.label})")
            self.undo_stack.push(cmd, execute=True)
            self.fastener_message.emit(
                f"Направляющая добавлена (отступ {real.offset_mm:g} мм)"
                if self.guide_state == "DRAG_PARALLEL"
                else f"Направляющая по 2 точкам добавлена ({wp.label})"
            )

        self.guides_visible = True
        self.guides_changed.emit()
        self.scene_structure_changed.emit()
        self._reset_guide_tool_state()
        self._emit_guide_status()
        self.update()
        return True

    def _handle_guide_escape(self) -> bool:
        if not getattr(self, "guide_mode", False):
            return False
        if self.guide_input_buf:
            self.guide_input_buf = ""
            self.guide_input_spec = None
            self._recompute_guide_preview()
            self._emit_guide_status()
            self.update()
            return True
        if self.guide_state != "IDLE":
            self._reset_guide_tool_state()
            self._emit_guide_status()
            self.update()
            return True
        self.stop_guide_mode()
        return True

    def _handle_guide_right_click(self) -> bool:
        return self._handle_guide_escape()

    def _handle_guide_key(self, event) -> bool:
        if not getattr(self, "guide_mode", False):
            return False
        mods = event.modifiers()
        if mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            return False

        key = event.key()
        shift_held = bool(mods & Qt.KeyboardModifier.ShiftModifier)

        if key == Qt.Key.Key_Shift:
            self.guide_shift_held = True
            self._recompute_guide_preview()
            self.update()
            return True

        if key == Qt.Key.Key_Escape:
            return self._handle_guide_escape()

        if self.guide_state == "DRAG_PARALLEL":
            if key == Qt.Key.Key_Backspace:
                if self.guide_input_buf:
                    self.guide_input_buf = self.guide_input_buf[:-1]
                    self.guide_input_spec = (
                        parse_guide_inline_input(self.guide_input_buf)
                        if self.guide_input_buf
                        else None
                    )
                    self._recompute_guide_preview()
                    self._emit_guide_status()
                    self.update()
                    return True
                return False

            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._commit_current_guide_preview(self._active_workplane())
                return True

            ch = str(event.text() or "")
            if len(ch) == 1 and ch in _GUIDE_INPUT_CHARS:
                if len(self.guide_input_buf) < _MAX_GUIDE_INPUT_LEN:
                    self.guide_input_buf += ch
                    self.guide_input_spec = parse_guide_inline_input(self.guide_input_buf)
                    self._recompute_guide_preview()
                    self._emit_guide_status()
                    self.update()
                return True

        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.guide_state == "DRAG_ANGLE":
            self._commit_current_guide_preview(self._active_workplane())
            return True

        # Повторное обновление preview при отпущенном/нажатом Shift
        if shift_held != self.guide_shift_held:
            self.guide_shift_held = shift_held
            self._recompute_guide_preview()
            self.update()

        return False

    def _emit_guide_status(self) -> None:
        wp = self._active_workplane()
        if self.guide_state == "IDLE":
            self.fastener_message.emit(
                f"Направляющая [{wp.label}]: клик по ребру — параллельно | клик по точке/пустому месту — по 2 точкам | Esc — выход"
            )
            return
        if self.guide_state == "DRAG_PARALLEL":
            buf_part = f" | ввод: {self.guide_input_buf}" if self.guide_input_buf else ""
            self.fastener_message.emit(
                f"Параллельная направляющая [{wp.label}]: {self.guide_preview_offset_mm:.1f} мм{buf_part} | "
                "Введите число/формулу или /N + Enter | Shift — без привязки | Esc — назад"
            )
            return
        if self.guide_state == "DRAG_ANGLE":
            self.fastener_message.emit(
                f"Направляющая по 2 точкам [{wp.label}]: укажите 2-ю точку | Shift — 0/45/90 град | Esc — назад"
            )

    def _draw_guides_3d(self) -> None:
        draw_guides_3d(self)

    def _draw_guides_overlay(self, painter: QPainter) -> None:
        draw_guides_overlay(self, painter)
