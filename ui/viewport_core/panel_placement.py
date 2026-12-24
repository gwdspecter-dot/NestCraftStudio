"""Интерактивная постановка панелей в 3D-вьюпорте (2 точки, «В проём», «Штамп» и прямой ввод)."""

from __future__ import annotations

import numpy as np
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPainter
from cad import math3d
from cad.guide_math import snap_round_vec3
from domain.panel_niche import (
    DEFAULT_MIDPOINT_SNAP_MM,
    NichePlacementResult,
    find_niche_by_ray,
    solve_niche_placement,
)
from domain.panel_placement import (
    PanelBox,
    PanelPlacementConfig,
    compute_stamp_panel_box,
    compute_two_point_panel_box,
    cycle_niche_z_align,
    cycle_stamp_anchor,
    cycle_thickness_side,
    intersect_ray_axis_plane,
    normalize_niche_count,
    thickness_axis_for_type,
)
from domain.panel_placement_input import (
    PlacementInputSpec,
    apply_typed_dims_stamp,
    apply_typed_dims_two_point,
    compose_two_step_dims_spec,
    parse_placement_input,
    parse_single_dim_input,
)
from infra.logging_setup import get_logger
from ui.viewport_core.panel_placement_draw import (
    _approx_panel_hit_normal,
    draw_panel_place_overlay,
    draw_panel_place_preview,
    format_panel_place_status,
)

_log = get_logger("viewport")

_RAY_SNAP_MAX_DIST_PX: float = 24.0
_DIRECT_INPUT_CHARS: frozenset[str] = frozenset("0123456789.,-+*/;()xXхХ×")
_MAX_DIRECT_INPUT_LEN: int = 32


class ViewportPanelPlacementMixin:
    """Интерактивная постановка панелей во вьюпорте: 2 точки, «В проём», «Штамп» и ввод с клавиатуры."""

    def start_panel_placement(self, config: PanelPlacementConfig) -> None:
        """Активирует интерактивный режим постановки панели во вьюпорте."""
        self.stop_measure_mode()
        self.stop_fastener_mode()
        if getattr(self, "machining_mode", False) and hasattr(self, "stop_machining_mode"):
            self.stop_machining_mode(quiet=True)
        if getattr(self, "guide_mode", False) and hasattr(self, "stop_guide_mode"):
            self.stop_guide_mode(quiet=True)
        if getattr(self, "auto_fastener_mode", False) and hasattr(self, "cancel_auto_fastener_mode"):
            self.cancel_auto_fastener_mode(quiet=True)
        if getattr(self, "drag_mode", False):
            self.cancel_drag_mode(quiet=True)
        if getattr(self, "paste_mode", False) or getattr(self, "clipboard_await_anchor", False):
            self.cancel_paste_mode(quiet=True)

        self.panel_place_mode = True
        self.panel_place_stage = 1
        self.panel_place_config = config.clone()
        self.panel_place_p1 = None
        self.panel_place_p1_desc = ""
        self.panel_place_cursor = None
        self.panel_place_cursor_desc = ""
        self.panel_place_preview_box = None
        self.panel_place_niche_result = None
        self.panel_place_input_text = ""
        self.panel_place_input_spec = None
        self.panel_place_dim_step = 0
        self.panel_place_locked_dim1 = None
        self.panel_place_snap_result = None
        self.setMouseTracking(True)
        try:
            self.setCursor(Qt.CursorShape.CrossCursor)
        except Exception as exc:
            _log.debug("Не удалось установить курсор режима постановки панели: %s", exc)

        self.panel_placement_state_changed.emit(True, self.panel_place_config.clone())
        self._emit_panel_place_status()

        last_pos = getattr(self, "last_mouse_pos", None)
        if last_pos is not None and not last_pos.isNull() and self._gl_ready:
            self._handle_panel_place_move(last_pos.x(), last_pos.y())
        else:
            self.update()

    def update_panel_placement_config(self, config: PanelPlacementConfig) -> None:
        """Обновляет настройки активного инструмента постановки без сброса режима."""
        if not self.panel_place_mode:
            return
        prev = self.panel_place_config
        next_cfg = config.clone()
        self.panel_place_config = next_cfg

        if prev is not None and (prev.mode != next_cfg.mode or prev.panel_type != next_cfg.panel_type):
            self.panel_place_stage = 1
            self.panel_place_p1 = None
            self.panel_place_p1_desc = ""
            self.panel_place_niche_result = None
            self._clear_panel_place_input()
        elif (
            prev is not None
            and next_cfg.mode == "stamp"
            and (prev.stamp_dim1_mm != next_cfg.stamp_dim1_mm or prev.stamp_dim2_mm != next_cfg.stamp_dim2_mm)
        ):
            self._clear_panel_place_input()

        last_pos = getattr(self, "last_mouse_pos", None)
        if next_cfg.mode == "niche" and last_pos is not None and not last_pos.isNull() and self._gl_ready:
            self._handle_panel_place_move(last_pos.x(), last_pos.y())
            return

        self._recompute_panel_place_preview()
        self._emit_panel_place_status()
        self.update()

    def stop_panel_placement(self, quiet: bool = False) -> None:
        """Завершает интерактивный режим постановки панели."""
        was_active = bool(getattr(self, "panel_place_mode", False))
        self.panel_place_mode = False
        self.panel_place_stage = 0
        self.panel_place_config = None
        self.panel_place_p1 = None
        self.panel_place_p1_desc = ""
        self.panel_place_cursor = None
        self.panel_place_cursor_desc = ""
        self.panel_place_preview_box = None
        self.panel_place_niche_result = None
        self.panel_place_input_text = ""
        self.panel_place_input_spec = None
        self.panel_place_dim_step = 0
        self.panel_place_locked_dim1 = None
        self.panel_place_snap_result = None
        if was_active:
            try:
                self.unsetCursor()
            except Exception as exc:
                _log.debug("Не удалось сбросить курсор после постановки панели: %s", exc)
            self.panel_placement_state_changed.emit(False, None)
            if not quiet:
                self.fastener_message.emit("Постановка панели завершена")
            self.update()

    def _clear_panel_place_input(self, *, keep_step: bool = False) -> None:
        self.panel_place_input_text = ""
        self.panel_place_input_spec = None
        if not keep_step:
            self.panel_place_dim_step = 0
            self.panel_place_locked_dim1 = None

    def _set_panel_place_input(self, raw_text: str) -> None:
        cfg = self.panel_place_config
        self.panel_place_input_text = raw_text[:_MAX_DIRECT_INPUT_LEN]
        if cfg is not None and self.panel_place_input_text:
            if (
                cfg.mode in ("two_point", "stamp")
                and getattr(self, "panel_place_dim_step", 0) == 1
                and getattr(self, "panel_place_locked_dim1", None) is not None
            ):
                self.panel_place_input_spec = parse_single_dim_input(
                    self.panel_place_input_text,
                    cfg.panel_type,
                    dim_index=2,
                )
            else:
                self.panel_place_input_spec = parse_placement_input(
                    self.panel_place_input_text,
                    cfg.mode,
                    cfg.panel_type,
                    current_niche_count=cfg.niche_count,
                )
        else:
            self.panel_place_input_spec = None

    def cycle_panel_placement_thickness_side(self, step: int = 1) -> str:
        """Переключает направление толщины (Space / Shift+Space) с мгновенным обновлением фантома."""
        if not self.panel_place_mode or self.panel_place_config is None:
            return ""
        self.panel_place_config.thickness_side = cycle_thickness_side(
            self.panel_place_config.thickness_side, step=step
        )
        self._recompute_panel_place_preview()
        self.panel_placement_state_changed.emit(True, self.panel_place_config.clone())
        self._emit_panel_place_status()
        self.update()
        return self.panel_place_config.thickness_side

    def cycle_panel_placement_stamp_anchor(self, step: int = 1) -> str:
        """Переключает точку привязки в режиме «Штамп» (Tab / Shift+Tab)."""
        if not self.panel_place_mode or self.panel_place_config is None:
            return ""
        if self.panel_place_config.mode != "stamp":
            return ""
        self.panel_place_config.stamp_anchor = cycle_stamp_anchor(
            self.panel_place_config.stamp_anchor, step=step
        )
        self._recompute_panel_place_preview()
        self.panel_placement_state_changed.emit(True, self.panel_place_config.clone())
        self._emit_panel_place_status()
        self.update()
        return self.panel_place_config.stamp_anchor

    def cycle_panel_placement_niche_z_align(self, step: int = 1) -> str:
        """Переключает положение фронтальной панели по Z в режиме «В проём» (Tab / Shift+Tab)."""
        if not self.panel_place_mode or self.panel_place_config is None:
            return ""
        if self.panel_place_config.mode != "niche" or self.panel_place_config.panel_type != "frontal":
            return ""
        self.panel_place_config.niche_z_align = cycle_niche_z_align(
            self.panel_place_config.niche_z_align, step=step
        )
        self._recompute_panel_place_preview()
        self.panel_placement_state_changed.emit(True, self.panel_place_config.clone())
        self._emit_panel_place_status()
        self.update()
        return self.panel_place_config.niche_z_align

    def adjust_panel_placement_niche_count(self, delta: int) -> int:
        """Увеличивает или уменьшает число N равных панелей в режиме «В проём» ([ / ])."""
        if not self.panel_place_mode or self.panel_place_config is None:
            return 0
        if self.panel_place_config.mode != "niche" or self.panel_place_config.panel_type == "frontal":
            return 0
        next_n = normalize_niche_count(self.panel_place_config.niche_count + int(delta))
        if next_n == self.panel_place_config.niche_count:
            return next_n
        self.panel_place_config.niche_count = next_n
        self._clear_panel_place_input()
        self._recompute_panel_place_preview()
        self.panel_placement_state_changed.emit(True, self.panel_place_config.clone())
        self._emit_panel_place_status()
        self.update()
        return next_n

    def _handle_panel_place_escape(self) -> bool:
        """Esc: очистить текст → снять шаг 1-го размера → сбросить 1-ю точку → выйти из режима."""
        if not self.panel_place_mode:
            return False
        if getattr(self, "panel_place_input_text", ""):
            self._clear_panel_place_input(keep_step=True)
            self._recompute_panel_place_preview()
            self._emit_panel_place_status()
            self.update()
            return True
        if getattr(self, "panel_place_dim_step", 0) == 1:
            self._clear_panel_place_input(keep_step=False)
            self._recompute_panel_place_preview()
            self._emit_panel_place_status()
            self.update()
            return True
        if self.panel_place_stage == 2:
            self.panel_place_stage = 1
            self.panel_place_p1 = None
            self.panel_place_p1_desc = ""
            self.panel_place_preview_box = None
            self.panel_place_niche_result = None
            self._emit_panel_place_status()
            self.update()
            return True
        self.stop_panel_placement()
        return True

    def _handle_panel_place_right_click(self) -> bool:
        """Короткий ПКМ без панорамирования: шаг назад или выход из режима постановки."""
        return self._handle_panel_place_escape()

    def _handle_panel_place_key(self, event) -> bool:
        """Обрабатывает горячие клавиши и пошаговый прямой ввод размеров/отступов."""
        cfg = self.panel_place_config
        if not self.panel_place_mode or cfg is None:
            return False

        mods = event.modifiers()
        if mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            return False

        key = event.key()
        shift_held = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        raw_buf = str(getattr(self, "panel_place_input_text", "") or "")
        ch = str(event.text() or "")

        if key == Qt.Key.Key_Space:
            if (
                raw_buf
                and cfg.mode in ("two_point", "stamp")
                and getattr(self, "panel_place_dim_step", 0) == 0
                and not shift_held
            ):
                self._set_panel_place_input(raw_buf + " ")
                self._recompute_panel_place_preview()
                self._emit_panel_place_status()
                self.update()
                return True
            self.cycle_panel_placement_thickness_side(-1 if shift_held else 1)
            return True

        # Режим «Штамп»: Q / Й (EN/RU) и Tab — переключение углов и центра привязки
        if cfg.mode == "stamp" and (key == Qt.Key.Key_Q or ch.lower() == "й"):
            self.cycle_panel_placement_stamp_anchor(-1 if shift_held else 1)
            return True

        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            step = -1 if (shift_held or key == Qt.Key.Key_Backtab) else 1
            return bool(
                self.cycle_panel_placement_stamp_anchor(step)
                or self.cycle_panel_placement_niche_z_align(step)
            )

        if key == Qt.Key.Key_Backspace:
            if raw_buf:
                self._set_panel_place_input(raw_buf[:-1])
                self._recompute_panel_place_preview()
                self._emit_panel_place_status()
                self.update()
                return True
            if getattr(self, "panel_place_dim_step", 0) == 1:
                self._clear_panel_place_input(keep_step=False)
                self._recompute_panel_place_preview()
                self._emit_panel_place_status()
                self.update()
                return True

        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            return self._commit_panel_place_from_keyboard()

        # Быстрая регулировка числа N равных панелей в проёме клавишами [ и ]
        if not raw_buf and cfg.mode == "niche" and cfg.panel_type != "frontal":
            if key == Qt.Key.Key_BracketLeft:
                self.adjust_panel_placement_niche_count(-1)
                return True
            if key == Qt.Key.Key_BracketRight:
                self.adjust_panel_placement_niche_count(1)
                return True

        # Прямой ввод цифр/формул/разделителей («В проём», «Штамп» и шаг 2 «По 2 точкам»)
        can_type = cfg.mode in ("niche", "stamp") or (cfg.mode == "two_point" and self.panel_place_stage == 2)
        if can_type and len(ch) == 1 and ch in _DIRECT_INPUT_CHARS:
            self._set_panel_place_input(raw_buf + ch)
            self._recompute_panel_place_preview()
            self._emit_panel_place_status()
            self.update()
            return True

        return False

    def _commit_panel_place_from_keyboard(self) -> bool:
        """Подтверждает ввод по Enter: пошаговый ввод 1-го и 2-го размера или постановка."""
        cfg = self.panel_place_config
        if not self.panel_place_mode or cfg is None:
            return False

        raw_buf = str(getattr(self, "panel_place_input_text", "") or "")
        spec: PlacementInputSpec | None = getattr(self, "panel_place_input_spec", None)
        dim_step = int(getattr(self, "panel_place_dim_step", 0) or 0)

        if raw_buf and (spec is None or not spec.is_valid):
            msg = spec.error if (spec is not None and spec.error) else "Некорректный ввод"
            self.fastener_message.emit(f"Прямой ввод: {msg}")
            self.update()
            return True

        # ── Режим «Штамп»: размер 1 → Enter → размер 2 → Enter → постановка кликом ЛКМ ──
        if cfg.mode == "stamp":
            if dim_step == 0 and raw_buf and spec is not None and spec.kind == "dims":
                if spec.dim1_mm is not None:
                    cfg.stamp_dim1_mm = float(spec.dim1_mm)
                if spec.dim2_mm is not None:
                    cfg.stamp_dim2_mm = float(spec.dim2_mm)
                    self._clear_panel_place_input()
                else:
                    self.panel_place_locked_dim1 = float(cfg.stamp_dim1_mm)
                    self.panel_place_dim_step = 1
                    self._clear_panel_place_input(keep_step=True)
                self.panel_placement_state_changed.emit(True, cfg.clone())
                self._recompute_panel_place_preview()
                self._emit_panel_place_status()
                self.update()
                return True
            if dim_step == 1:
                if raw_buf and spec is not None and spec.kind == "dims":
                    d2 = spec.dim2_mm if spec.dim2_mm is not None else spec.dim1_mm
                    if d2 is not None:
                        cfg.stamp_dim2_mm = float(d2)
                self._clear_panel_place_input()
                self.panel_placement_state_changed.emit(True, cfg.clone())
                self._recompute_panel_place_preview()
                self._emit_panel_place_status()
                self.fastener_message.emit(
                    f"Штамп: {cfg.stamp_dim1_mm:g} × {cfg.stamp_dim2_mm:g} мм — кликните ЛКМ для постановки"
                )
                self.update()
                return True

        # ── Режим «По 2 точкам» (шаг 2): размер 1 → Enter → размер 2 → Enter (ставится) ──
        if cfg.mode == "two_point" and self.panel_place_stage == 2:
            if dim_step == 0 and raw_buf and spec is not None and spec.kind == "dims":
                if spec.dim1_mm is not None and spec.dim2_mm is None:
                    self.panel_place_locked_dim1 = float(spec.dim1_mm)
                    self.panel_place_dim_step = 1
                    self._clear_panel_place_input(keep_step=True)
                    self._recompute_panel_place_preview()
                    self._emit_panel_place_status()
                    self.update()
                    return True

        # ── Режим «В проём»: команда /N ──
        if cfg.mode == "niche" and raw_buf and spec is not None:
            if spec.kind == "niche_count" and spec.niche_count is not None:
                cfg.niche_count = normalize_niche_count(spec.niche_count)
                self._clear_panel_place_input()
                self.panel_placement_state_changed.emit(True, cfg.clone())
                self._recompute_panel_place_preview()
                res = self.panel_place_niche_result
                if res is not None and all(b.valid for b in res.all_boxes):
                    self._commit_panel_place_boxes(res.all_boxes, cfg)
                else:
                    self._emit_panel_place_status()
                    self.update()
                return True

        self._recompute_panel_place_preview()
        if cfg.mode == "niche":
            res = self.panel_place_niche_result
            if res is None or not res.all_boxes or not all(b.valid for b in res.all_boxes):
                reason = (
                    res.box.reason
                    if (res is not None and res.box.reason)
                    else "Проём не найден: наведите курсор внутрь проёма"
                )
                self.fastener_message.emit(f"Нельзя поставить панель: {reason}")
                self.update()
                return True
            self._clear_panel_place_input()
            self._commit_panel_place_boxes(res.all_boxes, cfg)
            return True

        box = self.panel_place_preview_box
        if box is None or not box.valid:
            reason = box.reason if (box is not None and box.reason) else "Укажите точку во вьюпорте"
            self.fastener_message.emit(f"Нельзя поставить панель: {reason}")
            self.update()
            return True

        self._clear_panel_place_input()
        self._commit_panel_place_boxes((box,), cfg)
        return True

    def _active_typed_niche_overrides(self) -> tuple[float | None, bool, int | None]:
        """Возвращает (typed_offset_mm, offset_from_high, override_niche_count) из прямого ввода."""
        spec: PlacementInputSpec | None = getattr(self, "panel_place_input_spec", None)
        if spec is None or not spec.is_valid:
            return None, False, None
        if spec.kind in ("offset", "clearance") and spec.offset_mm is not None:
            return float(spec.offset_mm), bool(spec.offset_from_high), None
        if spec.kind == "niche_count" and spec.niche_count is not None:
            return None, False, int(spec.niche_count)
        return None, False, None

    def _all_scene_panels(self) -> list:
        """Собирает плоский список всех панелей текущей сцены."""
        out = []
        for block in getattr(self, "blocks", None) or ():
            out.extend(getattr(block, "panels", None) or ())
        return out

    def _raycast_first_panel_hit(
        self,
        mx: int,
        my: int,
        origin: np.ndarray,
        ray_dir: np.ndarray,
    ) -> tuple[np.ndarray | None, object | None, tuple[float, float, float] | None]:
        """Ищет ближайшее пересечение луча камеры с панелью сцены (с учётом плоскости сечения)."""
        dpr = float(self.devicePixelRatioF())
        vp = self._vp_size
        mvp = self._mvp
        plane = self.current_section_plane()
        min_t = float("inf")
        hit_pt = None
        hit_panel = None

        for block in self.blocks:
            for p in block.panels:
                if not self._panel_within_screen_radius(p, mx, my, 4.0, mvp, vp, dpr):
                    continue
                t_hit = self._intersect_ray_panel(origin, ray_dir, p)
                if t_hit is not None and t_hit < min_t:
                    cand = origin + t_hit * ray_dir
                    if plane is not None and not math3d.point_passes_clip_plane(
                        float(cand[0]), float(cand[1]), float(cand[2]), plane
                    ):
                        continue
                    min_t = t_hit
                    hit_pt = cand
                    hit_panel = p

        if hit_pt is None or hit_panel is None:
            return None, None, None
        normal = _approx_panel_hit_normal(hit_pt, hit_panel)
        return np.asarray(hit_pt, dtype=float), hit_panel, normal

    def _pick_niche_placement(
        self,
        mx: int,
        my: int,
    ) -> tuple[np.ndarray | None, str, NichePlacementResult | None]:
        """Определяет проём под курсором и рассчитывает посадку 1 или N панелей."""
        cfg = self.panel_place_config
        if cfg is None:
            return None, "", None

        self._sync_viewport_matrices()
        origin, ray_dir = self._mouse_ray(mx, my)
        hit_pt, _hit_panel, hit_normal = self._raycast_first_panel_hit(mx, my, origin, ray_dir)

        use_grid = bool(getattr(self, "ctrl_held", False))
        grid_step = max(1.0, float(getattr(self, "grid_step", 10.0) or 10.0))
        typed_off, from_high, ov_count = self._active_typed_niche_overrides()

        probe, res = find_niche_by_ray(
            (float(origin[0]), float(origin[1]), float(origin[2])),
            (float(ray_dir[0]), float(ray_dir[1]), float(ray_dir[2])),
            self._all_scene_panels(),
            cfg,
            bounding_frame=getattr(self, "bounding_frame", None),
            direct_hit_pt=(
                (float(hit_pt[0]), float(hit_pt[1]), float(hit_pt[2]))
                if hit_pt is not None
                else None
            ),
            direct_hit_normal=hit_normal,
            midpoint_snap_mm=DEFAULT_MIDPOINT_SNAP_MM,
            grid_step_mm=grid_step,
            use_grid_snap=use_grid,
            typed_offset_mm=typed_off,
            typed_offset_from_high=from_high,
            override_niche_count=ov_count,
        )
        if probe is None or res is None:
            return None, "Наведите курсор внутрь проёма между панелями", None

        desc = f"Проём: {res.span_desc}"
        if len(res.all_boxes) >= 2:
            desc += f" [{len(res.all_boxes)} шт.]"
        elif res.snapped_midpoint:
            desc += " [ЦЕНТР]"
        elif use_grid and typed_off is None:
            desc += f" [Шаг {grid_step:g} мм]"
        return np.array(probe, dtype=float), desc, res

    def _pick_panel_place_point(
        self,
        mx: int,
        my: int,
        *,
        stage: int,
    ) -> tuple[np.ndarray | None, str]:
        """Вычисляет 3D-точку под курсором с учётом магнитной привязки, плоскости панели и сетки."""
        cfg = self.panel_place_config
        if cfg is None:
            return None, ""

        self._sync_viewport_matrices()
        is_ortho = bool(getattr(self, "is_ortho", False))
        n_ax = self._view_plane_normal_axis() if is_ortho else None
        self.panel_place_snap_result = None

        ref_p1 = (
            (float(self.panel_place_p1[0]), float(self.panel_place_p1[1]), float(self.panel_place_p1[2]))
            if stage == 2 and self.panel_place_p1 is not None
            else None
        )
        snap_res = (
            self._resolve_guide_snap_for_point(mx, my, ref_point=ref_p1)
            if hasattr(self, "_resolve_guide_snap_for_point")
            else None
        )
        if snap_res is not None and snap_res.snap_type.name == "INTERSECTION":
            out_pt = np.asarray(snap_res.world_pos, dtype=float).copy()
            if ref_p1 is not None and is_ortho and n_ax in (0, 1, 2):
                out_pt[int(n_ax)] = float(ref_p1[int(n_ax)])
            self.panel_place_snap_result = snap_res
            return out_pt, f"Привязка: {snap_res.label}"

        mag_pt, mag_desc = self._find_magnetic_snap_point(
            mx, my, exclude_panel=None, base_radius=_RAY_SNAP_MAX_DIST_PX
        )
        if mag_pt is not None:
            sx_r, sy_r, sz_r = snap_round_vec3((float(mag_pt[0]), float(mag_pt[1]), float(mag_pt[2])))
            out_pt = np.array([sx_r, sy_r, sz_r], dtype=float)
            if ref_p1 is not None and is_ortho and n_ax in (0, 1, 2):
                out_pt[int(n_ax)] = float(ref_p1[int(n_ax)])
            return out_pt, mag_desc

        if snap_res is not None and snap_res.snap_type.name in ("GUIDE_EDGE", "PERPENDICULAR", "VERTEX", "MIDPOINT"):
            out_pt = np.asarray(snap_res.world_pos, dtype=float).copy()
            if ref_p1 is not None and is_ortho and n_ax in (0, 1, 2):
                out_pt[int(n_ax)] = float(ref_p1[int(n_ax)])
            self.panel_place_snap_result = snap_res
            return out_pt, f"Привязка: {snap_res.label}"

        origin, ray_dir = self._mouse_ray(mx, my)

        if stage == 2 and self.panel_place_p1 is not None:
            p1 = self.panel_place_p1
            t_axis = thickness_axis_for_type(cfg.panel_type)
            hit_plane: tuple[float, float, float] | None = None

            if is_ortho and n_ax in (0, 1, 2):
                hit_plane = intersect_ray_axis_plane(
                    (float(origin[0]), float(origin[1]), float(origin[2])),
                    (float(ray_dir[0]), float(ray_dir[1]), float(ray_dir[2])),
                    int(n_ax),
                    float(p1[int(n_ax)]),
                )
            else:
                hit_plane = intersect_ray_axis_plane(
                    (float(origin[0]), float(origin[1]), float(origin[2])),
                    (float(ray_dir[0]), float(ray_dir[1]), float(ray_dir[2])),
                    t_axis,
                    float(p1[t_axis]),
                )

            if hit_plane is not None:
                pt = self._snap_point_to_grid(np.asarray(hit_plane, dtype=float))
                return pt, "Плоскость панели"

            cam_fwd = self._camera_axes()[2]
            pt, desc = math3d.project_ray_to_drag_plane(
                origin,
                ray_dir,
                p1,
                is_ortho=is_ortho,
                normal_axis=n_ax,
                camera_forward=cam_fwd,
                axis_lock=None,
                fallback_pivot=self._focus_reference_point(),
            )
            pt = self._snap_point_to_grid(np.asarray(pt, dtype=float))
            return pt, desc

        is_ctrl = bool(getattr(self, "ctrl_held", False))
        if bool(getattr(self, "face_snap_enabled", True)) or is_ctrl:
            hit_pt, hit_panel, _norm = self._raycast_first_panel_hit(mx, my, origin, ray_dir)
            if hit_pt is not None and hit_panel is not None:
                if is_ortho and bool(getattr(self, "grid_enabled", False)) and not is_ctrl:
                    pt = self._snap_point_to_grid(hit_pt)
                    step = max(0.1, float(getattr(self, "grid_step", 50.0)))
                    return pt, f"Сетка ({step:g} мм) • [{hit_panel.name}]"
                prefix = "Магнит [Ctrl]: " if is_ctrl else "Магнит: "
                return hit_pt, f"{prefix}Поверхность [{hit_panel.name}]"

        if is_ortho and n_ax in (0, 1, 2):
            bf = getattr(self, "bounding_frame", None)
            ref_coord = float((bf.x, bf.y, bf.z)[int(n_ax)]) if bf is not None else 0.0
            hit_2d = intersect_ray_axis_plane(
                (float(origin[0]), float(origin[1]), float(origin[2])),
                (float(ray_dir[0]), float(ray_dir[1]), float(ray_dir[2])),
                int(n_ax),
                ref_coord,
            )
            if hit_2d is not None:
                pt = self._snap_point_to_grid(np.asarray(hit_2d, dtype=float))
                return pt, "Плоскость 2D-вида"

        bf = getattr(self, "bounding_frame", None)
        floor_y = float(bf.y) if bf is not None else 0.0
        floor_hit = intersect_ray_axis_plane(
            (float(origin[0]), float(origin[1]), float(origin[2])),
            (float(ray_dir[0]), float(ray_dir[1]), float(ray_dir[2])),
            1,
            floor_y,
        )
        if floor_hit is not None:
            return np.asarray(floor_hit, dtype=float), f"Плоскость Y={floor_y:g} мм"

        cam_fwd = self._camera_axes()[2]
        pt, desc = math3d.project_ray_to_drag_plane(
            origin,
            ray_dir,
            None,
            is_ortho=is_ortho,
            normal_axis=n_ax,
            camera_forward=cam_fwd,
            axis_lock=None,
            fallback_pivot=self._focus_reference_point(),
        )
        return np.asarray(pt, dtype=float), desc

    def _recompute_panel_place_preview(self) -> None:
        """Пересчитывает текущий 3D-бокс предпросмотра с учётом прямого ввода и настроек."""
        cfg = self.panel_place_config
        if not self.panel_place_mode or cfg is None:
            self.panel_place_preview_box = None
            self.panel_place_niche_result = None
            return

        cur = self.panel_place_cursor
        if cur is None:
            self.panel_place_preview_box = None
            self.panel_place_niche_result = None
            return

        spec: PlacementInputSpec | None = getattr(self, "panel_place_input_spec", None)

        if cfg.mode == "niche":
            use_grid = bool(getattr(self, "ctrl_held", False))
            grid_step = max(1.0, float(getattr(self, "grid_step", 10.0) or 10.0))
            typed_off, from_high, ov_count = self._active_typed_niche_overrides()
            res = solve_niche_placement(
                (float(cur[0]), float(cur[1]), float(cur[2])),
                self._all_scene_panels(),
                cfg,
                bounding_frame=getattr(self, "bounding_frame", None),
                midpoint_snap_mm=DEFAULT_MIDPOINT_SNAP_MM,
                grid_step_mm=grid_step,
                use_grid_snap=use_grid,
                typed_offset_mm=typed_off,
                typed_offset_from_high=from_high,
                override_niche_count=ov_count,
            )
            self.panel_place_niche_result = res
            self.panel_place_preview_box = res.box if res is not None else None
            return

        self.panel_place_niche_result = None
        locked_d1 = getattr(self, "panel_place_locked_dim1", None)
        eff_spec = compose_two_step_dims_spec(locked_d1, spec)
        if cfg.mode == "stamp":
            anchor = (float(cur[0]), float(cur[1]), float(cur[2]))
            if eff_spec is not None and eff_spec.is_valid and eff_spec.kind == "dims":
                self.panel_place_preview_box = apply_typed_dims_stamp(anchor, cfg, eff_spec)
            else:
                self.panel_place_preview_box = compute_stamp_panel_box(anchor, cfg)
            return

        if self.panel_place_stage == 2 and self.panel_place_p1 is not None:
            p1 = (float(self.panel_place_p1[0]), float(self.panel_place_p1[1]), float(self.panel_place_p1[2]))
            p2 = (float(cur[0]), float(cur[1]), float(cur[2]))
            ortho_n = self._view_plane_normal_axis() if getattr(self, "is_ortho", False) else None
            if eff_spec is not None and eff_spec.is_valid and eff_spec.kind == "dims":
                self.panel_place_preview_box = apply_typed_dims_two_point(
                    p1, p2, cfg, eff_spec, ortho_normal_axis=ortho_n
                )
            else:
                self.panel_place_preview_box = compute_two_point_panel_box(
                    p1, p2, cfg, ortho_normal_axis=ortho_n
                )
        else:
            self.panel_place_preview_box = None

    def _handle_panel_place_move(self, mx: int, my: int) -> None:
        """Обновляет привязку курсора и 3D-фантом при движении мыши."""
        cfg = self.panel_place_config
        if not self.panel_place_mode or cfg is None:
            return
        if cfg.mode == "niche":
            pt, desc, res = self._pick_niche_placement(mx, my)
            self.panel_place_cursor = pt
            self.panel_place_cursor_desc = desc
            self.panel_place_niche_result = res
            self.panel_place_preview_box = res.box if res is not None else None
            self._emit_panel_place_status()
            self.update()
            return

        pt, desc = self._pick_panel_place_point(mx, my, stage=self.panel_place_stage)
        self.panel_place_cursor = pt
        self.panel_place_cursor_desc = desc
        self._recompute_panel_place_preview()
        self._emit_panel_place_status()
        self.update()

    def _handle_panel_place_click(self, mx: int, my: int) -> None:
        """Обрабатывает клик ЛКМ: 1-я/2-я точка, постановка 1 или N панелей в проём или «Штамп»."""
        cfg = self.panel_place_config
        if not self.panel_place_mode or cfg is None:
            return

        if cfg.mode == "niche":
            pt, desc, res = self._pick_niche_placement(mx, my)
            self.panel_place_cursor = pt
            self.panel_place_cursor_desc = desc
            self.panel_place_niche_result = res
            self.panel_place_preview_box = res.box if res is not None else None
            if res is None or not res.all_boxes or not all(b.valid for b in res.all_boxes):
                reason = (
                    res.box.reason
                    if (res is not None and res.box.reason)
                    else "Проём не найден: наведите курсор между стенками"
                )
                self.fastener_message.emit(f"Нельзя поставить панель: {reason}")
                self.update()
                return
            self._clear_panel_place_input()
            self._commit_panel_place_boxes(res.all_boxes, cfg)
            return

        pt, desc = self._pick_panel_place_point(mx, my, stage=self.panel_place_stage)
        if pt is None:
            return
        self.panel_place_cursor = pt
        self.panel_place_cursor_desc = desc

        if cfg.mode == "stamp":
            self._recompute_panel_place_preview()
            box = self.panel_place_preview_box
            if box is not None and box.valid:
                self._clear_panel_place_input()
                self._commit_panel_place_boxes((box,), cfg)
            return

        if self.panel_place_stage == 1:
            self.panel_place_p1 = np.asarray(pt, dtype=float).copy()
            self.panel_place_p1_desc = desc
            self.panel_place_stage = 2
            self._clear_panel_place_input()
            self._recompute_panel_place_preview()
            self._emit_panel_place_status()
            self.update()
            return

        if self.panel_place_stage == 2 and self.panel_place_p1 is not None:
            self._recompute_panel_place_preview()
            box = self.panel_place_preview_box
            if box is None or not box.valid:
                reason = box.reason if box is not None and box.reason else "Слишком малый габарит панели"
                self.fastener_message.emit(f"Нельзя поставить панель: {reason}")
                self.update()
                return
            self._clear_panel_place_input()
            self._commit_panel_place_boxes((box,), cfg)

    def _commit_panel_place_boxes(
        self,
        boxes: tuple[PanelBox, ...],
        cfg: PanelPlacementConfig,
    ) -> None:
        """Передаёт 1 бокс или пачку N боксов в MainWindow и продолжает серию или завершает режим."""
        cfg_copy = cfg.clone()
        payload: object = list(boxes) if len(boxes) > 1 else boxes[0]
        self.panel_placement_committed.emit(payload, cfg_copy)

        if cfg.serial_mode:
            self.panel_place_stage = 1
            self.panel_place_p1 = None
            self.panel_place_p1_desc = ""
            if cfg.mode == "two_point":
                self.panel_place_preview_box = None
                self.panel_place_niche_result = None
            else:
                self._recompute_panel_place_preview()
            self._emit_panel_place_status()
            self.update()
        else:
            self.stop_panel_placement(quiet=True)

    def _emit_panel_place_status(self) -> None:
        """Формирует компактную подсказку в строке состояния."""
        msg = format_panel_place_status(self)
        if msg:
            self.fastener_message.emit(msg)

    def _draw_panel_place_preview(self) -> None:
        """Рисует полупрозрачные 3D-фантомы новой панели и 3D-выноски просветов в paintGL."""
        draw_panel_place_preview(self)

    def _draw_panel_place_overlay(self, painter: QPainter) -> None:
        """Рисует 2D-маркеры привязки, подписи просветов, выноску габаритов и HUD ввода."""
        draw_panel_place_overlay(self, painter)
