"""Интерактивная 3D-постановка обработок панели во вьюпорте (2 шага + серийный режим)."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPainter

from app.undo import SetPanelModifiersCommand
from cad import math3d
from domain.machining_geom import (
    build_modifier_from_interaction,
    face_spans,
    is_plate_face,
    nearest_corner_key,
    nearest_edge_side,
    parse_machining_direct_input,
    pick_panel_face_by_ray,
    ray_hit_panel_face_plane,
    snap_groove_segment_end,
    snap_uv_on_face,
    validate_panel_modifiers_geometry,
)
from domain.machining_params import MACHINING_TYPE_TITLES
from infra.logging_setup import get_logger
from models.panel_modifiers import CORNER_MODIFIER_KINDS, PanelModifier
from ui.viewport_core.machining_draw import (
    draw_machining_overlay,
    draw_machining_preview,
)

_log = get_logger("viewport")

_DIRECT_INPUT_CHARS: frozenset[str] = frozenset("0123456789.,-+*/;()xXхХ×")
_MAX_INPUT_LEN: int = 32
_ALIGN_ORDER: tuple[str, ...] = ("center", "left", "right")
_ANCHOR_ORDER: tuple[str, ...] = ("center", "u0_v0", "u1_v0", "u1_v1", "u0_v1")


class ViewportMachiningModeMixin:
    """Миксин 3D-вьюпорта для интерактивного нанесения обработок панели."""

    def start_machining_mode(self, spec: dict[str, Any]) -> None:
        """Запускает интерактивный 2-шаговый режим нанесения выбранной схемы обработки."""
        if not isinstance(spec, dict) or not spec.get("kind"):
            return
        if getattr(self, "measure_mode", False) and hasattr(self, "stop_measure_mode"):
            self.stop_measure_mode()
        if (
            getattr(self, "fastener_mode", False)
            or getattr(self, "fastener_pick_stage", 0) != 0
            or getattr(self, "fastener_pick_second", False)
        ) and hasattr(self, "stop_fastener_mode"):
            self.stop_fastener_mode()
        if getattr(self, "panel_place_mode", False) and hasattr(self, "stop_panel_placement"):
            self.stop_panel_placement(quiet=True)
        if getattr(self, "auto_fastener_mode", False) and hasattr(self, "cancel_auto_fastener_mode"):
            self.cancel_auto_fastener_mode(quiet=True)
        if getattr(self, "guide_mode", False) and hasattr(self, "stop_guide_mode"):
            self.stop_guide_mode(quiet=True)
        if getattr(self, "drag_mode", False) and hasattr(self, "cancel_drag_mode"):
            self.cancel_drag_mode(quiet=True)
        if (
            getattr(self, "paste_mode", False)
            or getattr(self, "clipboard_await_anchor", False)
        ) and hasattr(self, "cancel_paste_mode"):
            self.cancel_paste_mode()

        self.machining_mode = True
        self.machining_stage = 1
        self.machining_spec = dict(spec)
        self.machining_spec["params"] = dict(spec.get("params") or {})
        self.machining_panel = None
        self.machining_face = ""
        self.machining_hover_panel = None
        self.machining_hover_face = ""
        self.machining_start_uv = None
        self.machining_cursor_uv = None
        self.machining_snap_desc = ""
        self.machining_preview_mod = None
        self.machining_preview_valid = True
        self.machining_preview_reason = ""
        self.machining_swapped_ab = False
        self.machining_align = str(spec.get("align") or "center")
        self.machining_stamp_anchor = "center"
        self.machining_input_buf = ""

        try:
            self.setCursor(Qt.CursorShape.CrossCursor)
        except Exception as exc:
            _log.debug("Не удалось установить курсор режима обработок: %s", exc)

        kind = str(self.machining_spec.get("kind") or "")
        title = str(self.machining_spec.get("name") or MACHINING_TYPE_TITLES.get(kind, "Обработка"))
        need = "пласть детали" if kind in CORNER_MODIFIER_KINDS else "пласть или торец детали"
        self.fastener_message.emit(
            f"Обработка «{title}» (1/2): наведите и кликните {need} (Esc — выход)"
        )
        self.update()

    def stop_machining_mode(self, *, quiet: bool = False) -> None:
        """Выходит из режима нанесения обработок и сбрасывает временное состояние."""
        was_active = bool(getattr(self, "machining_mode", False))
        self.machining_mode = False
        self.machining_stage = 0
        self.machining_spec = None
        self.machining_panel = None
        self.machining_face = ""
        self.machining_hover_panel = None
        self.machining_hover_face = ""
        self.machining_start_uv = None
        self.machining_cursor_uv = None
        self.machining_snap_desc = ""
        self.machining_preview_mod = None
        self.machining_preview_valid = True
        self.machining_preview_reason = ""
        self.machining_swapped_ab = False
        self.machining_input_buf = ""
        if was_active:
            try:
                self.unsetCursor()
            except Exception as exc:
                _log.debug("Не удалось сбросить курсор после режима обработок: %s", exc)
            if not quiet:
                self.fastener_message.emit("Режим обработок панели завершён")
            self.update()

    def set_highlighted_modifier(self, panel, mod_uid: str | None = None) -> None:
        """Подсвечивает конкретную обработку панели в 3D (при выборе в Свойствах/Структуре)."""
        uid = str(mod_uid or "").strip()
        if panel is None or not uid:
            if (
                getattr(self, "highlighted_modifier_panel", None) is not None
                or getattr(self, "highlighted_modifier_uid", "")
            ):
                self.highlighted_modifier_panel = None
                self.highlighted_modifier_uid = ""
                self.update()
            return
        self.highlighted_modifier_panel = panel
        self.highlighted_modifier_uid = uid
        self.update()

    def _draw_machining_preview(self) -> None:
        draw_machining_preview(self)

    def _draw_machining_overlay(self, painter: QPainter) -> None:
        draw_machining_overlay(self, painter)

    def _pick_machining_panel_face(self, mx: int, my: int):
        """Находит ближайшую видимую грань панели под экранной точкой ``(mx, my)``."""
        self._sync_viewport_matrices()
        origin, ray_dir = self._mouse_ray(mx, my)
        plane = self.current_section_plane()
        best_t = float("inf")
        best_panel = None
        best_face = ""
        for block in self.blocks:
            for p in getattr(block, "panels", []) or []:
                if not getattr(p, "visible", True):
                    continue
                hit = pick_panel_face_by_ray(p, origin, ray_dir)
                if hit is None:
                    continue
                face, t_hit, wpt, _uv = hit
                if plane is not None and not math3d.point_passes_clip_plane(
                    float(wpt[0]), float(wpt[1]), float(wpt[2]), plane
                ):
                    continue
                if t_hit < best_t:
                    best_t = float(t_hit)
                    best_panel = p
                    best_face = str(face)
        return best_panel, best_face

    def _handle_machining_move(self, mx: int, my: int, mods=None) -> None:
        """Обрабатывает движение мыши в режиме обработок (шаг 1 — выбор грани, шаг 2 — фантом)."""
        if not self.machining_mode or not self.machining_spec:
            return
        if self.machining_stage == 1:
            panel, face = self._pick_machining_panel_face(mx, my)
            if panel is not self.machining_hover_panel or face != self.machining_hover_face:
                self.machining_hover_panel = panel
                self.machining_hover_face = face
                if panel is not None and face:
                    kind = str(self.machining_spec.get("kind") or "")
                    if kind in CORNER_MODIFIER_KINDS and not is_plate_face(panel, face):
                        self.fastener_message.emit(
                            f"«{panel.name}» грань {face}: это торец — для угловой обработки выберите пласть"
                        )
                    else:
                        face_kind = "пласть" if is_plate_face(panel, face) else "торец"
                        self.fastener_message.emit(
                            f"«{panel.name}» ({face_kind} {face}) — ЛКМ для выбора грани"
                        )
                self.update()
            return

        if self.machining_stage == 2 and self.machining_panel is not None and self.machining_face:
            self._sync_viewport_matrices()
            origin, ray_dir = self._mouse_ray(mx, my)
            raw_uv = ray_hit_panel_face_plane(
                self.machining_panel, self.machining_face, origin, ray_dir
            )
            if raw_uv is None:
                return
            u_span, v_span, _n_span = face_spans(self.machining_panel, self.machining_face)
            grid_step = float(self.grid_step) if (self.grid_enabled and self.is_ortho) else 0.0
            su, sv, snap_desc = snap_uv_on_face(
                raw_uv[0],
                raw_uv[1],
                u_span,
                v_span,
                grid_step=grid_step,
            )
            kind = str(self.machining_spec.get("kind") or "")
            mode = str(self.machining_spec.get("mode") or "")
            shift_held = bool(mods & Qt.KeyboardModifier.ShiftModifier) if mods is not None else False
            if kind == "groove" and mode == "segment" and self.machining_start_uv is not None:
                su, sv = snap_groove_segment_end(
                    self.machining_start_uv[0],
                    self.machining_start_uv[1],
                    su,
                    sv,
                    u_span,
                    v_span,
                    ortho_lock=shift_held,
                )
                if shift_held:
                    snap_desc = "ОРТО (Shift)"
            self.machining_cursor_uv = (su, sv)
            self.machining_snap_desc = snap_desc
            self._recompute_machining_preview()
            self.update()

    def _recompute_machining_preview(self) -> None:
        """Пересчитывает ``machining_preview_mod`` и его геометрическую валидность."""
        panel = self.machining_panel
        face = self.machining_face
        spec = self.machining_spec
        if panel is None or not face or not spec or self.machining_cursor_uv is None:
            self.machining_preview_mod = None
            return
        u_span, v_span, _n_span = face_spans(panel, face)
        cu, cv = self.machining_cursor_uv
        corner = nearest_corner_key(cu, cv, u_span, v_span)
        edge_side = nearest_edge_side(cu, cv, u_span, v_span)
        panel_t = (
            float(panel.material_thickness_mm())
            if hasattr(panel, "material_thickness_mm")
            else min(float(panel.width), float(panel.height), float(panel.depth))
        )
        override_pair = (
            parse_machining_direct_input(self.machining_input_buf, panel_thickness=panel_t)
            if self.machining_input_buf
            else None
        )
        mod = build_modifier_from_interaction(
            spec,
            panel,
            face,
            corner=corner,
            edge_side=edge_side,
            align=self.machining_align,
            cursor_uv=(cu, cv),
            start_uv=self.machining_start_uv,
            swapped_ab=self.machining_swapped_ab,
            stamp_anchor=self.machining_stamp_anchor,
            override_pair=override_pair,
        )
        self.machining_preview_mod = mod
        # Быстрая проверка валидности без мутации панели
        issues = validate_panel_modifiers_geometry(panel, extra_modifiers=[mod])
        blocking = [
            msg for _sev, code, msg in issues
            if code in ("modifier_out_of_bounds", "modifier_conflict")
        ]
        self.machining_preview_valid = len(blocking) == 0
        self.machining_preview_reason = blocking[0] if blocking else ""

    def _handle_machining_click(self, mx: int, my: int, mods=None) -> None:
        """Обрабатывает клик ЛКМ на шаге 1 (выбор грани) или шаге 2 (фиксация точки/обработки)."""
        if not self.machining_mode or not self.machining_spec:
            return
        kind = str(self.machining_spec.get("kind") or "")
        mode = str(self.machining_spec.get("mode") or "")

        if self.machining_stage == 1:
            panel, face = self._pick_machining_panel_face(mx, my)
            if panel is None or not face:
                self.fastener_message.emit("Кликните по панели для выбора рабочей грани (Esc — выход)")
                return
            if kind in CORNER_MODIFIER_KINDS and not is_plate_face(panel, face):
                self.fastener_message.emit(
                    "Для скругления, фаски и углового выреза нужно выбрать пласть панели, а не торец"
                )
                return
            for b in self.blocks:
                b.selected = False
                for p in getattr(b, "panels", []) or []:
                    p.selected = p is panel
            self.machining_panel = panel
            self.machining_face = face
            self.machining_stage = 2
            self.machining_start_uv = None
            self.machining_input_buf = ""
            self.panel_clicked.emit(panel)
            self._handle_machining_move(mx, my, mods=mods)
            self.fastener_message.emit(
                f"Выбрана грань {face} панели «{panel.name}» — наведите на угол/точку и кликните ЛКМ"
            )
            self.update()
            return

        # Шаг 2: обновляем текущую позицию курсора перед фиксацией
        self._handle_machining_move(mx, my, mods=mods)
        if self.machining_cursor_uv is None:
            return

        is_two_point = (
            (kind == "groove" and mode == "segment")
            or (kind == "rect_cutout" and mode == "two_point")
        )
        if is_two_point and self.machining_start_uv is None:
            self.machining_start_uv = tuple(self.machining_cursor_uv)
            self._recompute_machining_preview()
            self.fastener_message.emit(
                "Точка 1 зафиксирована — укажите вторую точку (Shift — орто, Backspace — отменить точку)"
            )
            self.update()
            return

        if self.machining_preview_mod is None:
            return
        if not self.machining_preview_valid:
            self.fastener_message.emit(
                f"Невозможно применить обработку: {self.machining_preview_reason}"
            )
            return
        self._commit_machining_modifier(self.machining_preview_mod)

    def _handle_machining_right_click(self) -> None:
        """Короткий ПКМ: шаг назад (2-я точка → 1-я точка → выбор грани → выход)."""
        if not self.machining_mode:
            return
        if self.machining_input_buf:
            self.machining_input_buf = ""
            self._recompute_machining_preview()
            self.update()
            return
        if self.machining_start_uv is not None:
            self.machining_start_uv = None
            self._recompute_machining_preview()
            self.fastener_message.emit("Первая точка сброшена — укажите новую начальную точку")
            self.update()
            return
        if self.machining_stage == 2:
            self.machining_stage = 1
            self.machining_panel = None
            self.machining_face = ""
            self.machining_preview_mod = None
            self.fastener_message.emit("Шаг 1/2: выберите другую грань детали (Esc/ПКМ — выход)")
            self.update()
            return
        self.stop_machining_mode()

    def _handle_machining_key(self, event) -> bool:
        """Клавиатурные команды режима обработок панели. Возвращает True, если событие обработано."""
        if not self.machining_mode or not self.machining_spec:
            return False
        key = event.key()
        mods = event.modifiers()
        kind = str(self.machining_spec.get("kind") or "")

        if key == Qt.Key.Key_Escape:
            if self.machining_input_buf:
                self.machining_input_buf = ""
                self._recompute_machining_preview()
                self.update()
                return True
            if self.machining_start_uv is not None:
                self.machining_start_uv = None
                self._recompute_machining_preview()
                self.update()
                return True
            self.stop_machining_mode()
            return True

        if key == Qt.Key.Key_Backspace:
            if self.machining_input_buf:
                self.machining_input_buf = self.machining_input_buf[:-1]
                self._recompute_machining_preview()
                self.update()
                return True
            if self.machining_start_uv is not None:
                self.machining_start_uv = None
                self._recompute_machining_preview()
                self.fastener_message.emit("Начальная точка сброшена")
                self.update()
                return True
            if self.machining_stage == 2:
                self.machining_stage = 1
                self.machining_panel = None
                self.machining_face = ""
                self.machining_preview_mod = None
                self.fastener_message.emit("Возврат к выбору грани (1/2)")
                self.update()
                return True
            return True

        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.machining_stage == 2 and self.machining_preview_mod is not None:
                if self.machining_preview_valid:
                    self._commit_machining_modifier(self.machining_preview_mod)
                else:
                    self.fastener_message.emit(
                        f"Невозможно применить обработку: {self.machining_preview_reason}"
                    )
            return True

        if not (mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)):
            if key == Qt.Key.Key_R and kind in ("corner_chamfer", "corner_notch", "rect_cutout"):
                self.machining_swapped_ab = not self.machining_swapped_ab
                self._recompute_machining_preview()
                self.fastener_message.emit("Стороны A ↔ B поменяны местами")
                self.update()
                return True

            if key == Qt.Key.Key_Space:
                if kind == "groove":
                    idx = _ALIGN_ORDER.index(self.machining_align) if self.machining_align in _ALIGN_ORDER else 0
                    self.machining_align = _ALIGN_ORDER[(idx + 1) % len(_ALIGN_ORDER)]
                    self._recompute_machining_preview()
                    self.fastener_message.emit(f"Выравнивание паза: {self.machining_align}")
                    self.update()
                    return True
                if kind in ("corner_chamfer", "corner_notch"):
                    self.machining_swapped_ab = not self.machining_swapped_ab
                    self._recompute_machining_preview()
                    self.fastener_message.emit("Стороны D1 ↔ D2 поменяны местами")
                    self.update()
                    return True

            if key == Qt.Key.Key_Tab:
                if kind == "groove":
                    cur_mode = str(self.machining_spec.get("mode") or "edge")
                    new_mode = "segment" if cur_mode == "edge" else "edge"
                    self.machining_spec["mode"] = new_mode
                    self.machining_start_uv = None
                    self._recompute_machining_preview()
                    lbl = "по 2 точкам" if new_mode == "segment" else "вдоль кромки"
                    self.fastener_message.emit(f"Режим паза: {lbl}")
                    self.update()
                    return True
                if kind == "rect_cutout":
                    cur_mode = str(self.machining_spec.get("mode") or "stamp")
                    new_mode = "two_point" if cur_mode == "stamp" else "stamp"
                    self.machining_spec["mode"] = new_mode
                    self.machining_start_uv = None
                    self._recompute_machining_preview()
                    lbl = "по 2 точкам" if new_mode == "two_point" else "штамп"
                    self.fastener_message.emit(f"Режим выреза: {lbl}")
                    self.update()
                    return True
                if kind == "corner_notch":
                    cur_mode = str(self.machining_spec.get("mode") or "fixed")
                    new_mode = "point" if cur_mode == "fixed" else "fixed"
                    self.machining_spec["mode"] = new_mode
                    self._recompute_machining_preview()
                    lbl = "по точке курсора" if new_mode == "point" else "фиксированные A×B"
                    self.fastener_message.emit(f"Режим углового выреза: {lbl}")
                    self.update()
                    return True

            if key == Qt.Key.Key_Q and kind == "rect_cutout":
                idx = (
                    _ANCHOR_ORDER.index(self.machining_stamp_anchor)
                    if self.machining_stamp_anchor in _ANCHOR_ORDER
                    else 0
                )
                self.machining_stamp_anchor = _ANCHOR_ORDER[(idx + 1) % len(_ANCHOR_ORDER)]
                self._recompute_machining_preview()
                self.fastener_message.emit(f"Якорь штампа: {self.machining_stamp_anchor}")
                self.update()
                return True

            txt = event.text()
            if (
                self.machining_stage == 2
                and txt
                and len(txt) == 1
                and txt in _DIRECT_INPUT_CHARS
                and len(self.machining_input_buf) < _MAX_INPUT_LEN
            ):
                self.machining_input_buf += txt
                self._recompute_machining_preview()
                self.update()
                return True

        return False

    def _commit_machining_modifier(self, mod: PanelModifier) -> None:
        """Добавляет обработку в панель через UndoStack и остаётся на грани для серийного нанесения."""
        panel = self.machining_panel
        if panel is None:
            return
        old_mods = [m.clone() for m in getattr(panel, "modifiers", None) or []]
        new_mod = mod.clone()
        new_mods = old_mods + [new_mod]
        title = new_mod.display_title()
        cmd = SetPanelModifiersCommand(
            panel,
            old_mods,
            new_mods,
            description=f"{title} на «{panel.name}»",
        )
        self.undo_stack.push(cmd, execute=True)
        self.machining_start_uv = None
        self.machining_input_buf = ""
        self._recompute_machining_preview()
        self.scene_structure_changed.emit()
        self.panel_clicked.emit(panel)
        self.fastener_message.emit(
            f"Поставлено: {title} на «{panel.name}» (продолжайте кликать или Esc — выход)"
        )
        self.update()
