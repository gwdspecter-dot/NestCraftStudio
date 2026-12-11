"""Выбор панелей и машина состояний режимов расстановки крепежа и схем стыков."""

from __future__ import annotations

import numpy as np
from domain.joint import (
    FASTENER_PRESET_ORDER,
    JOINT_SCHEME_PRESET_ID,
    SINGLE_FASTENER_PRESET_ID,
    explain_empty_scheme_on_joint,
    find_hinge_joint,
    find_joint,
    get_fastener_preset,
    joint_array_points,
    single_joint_edge_margin,
)
from domain.joint_schemes import JointScheme, evaluate_scheme_fasteners
from infra.logging_setup import get_logger
from models.panel import Panel

_log = get_logger("viewport")


class ViewportFastenerModeMixin:
    """Выбор панелей и машина состояний режимов расстановки крепежа и схем стыков."""

    def get_selected_panel(self) -> Panel | None:
        for b in self.blocks:
            for p in b.panels:
                if p.selected:
                    return p
        return None

    def get_selected_panels(self) -> list[Panel]:
        out = []
        for b in self.blocks:
            for p in b.panels:
                if p.selected:
                    out.append(p)
        return out

    def begin_fastener_two_click_pick(
        self,
        diameter: float = 7.0,
        depth: float = 42.0,
        *,
        single_mode: bool = True,
    ) -> str:
        """Двухкликовый выбор панелей для крепежа по стыку без Shift (1-я → 2-я панель)."""
        self.stop_fastener_mode()
        if getattr(self, "panel_place_mode", False) and hasattr(self, "stop_panel_placement"):
            self.stop_panel_placement(quiet=True)
        if self.drag_mode:
            self.cancel_drag_mode(quiet=True)
        for b in self.blocks:
            b.selected = False
            for p in b.panels:
                p.selected = False
        self.fastener_pick_stage = 1
        self.fastener_pick_second = False
        self.fastener_anchor = None
        self._fastener_hover_panel = None
        self.fastener_single_mode = bool(single_mode)
        self.fastener_diameter = float(diameter)
        self.fastener_depth = float(depth)
        if self.fastener_single_mode:
            self.fastener_preset_id = SINGLE_FASTENER_PRESET_ID
            self.fastener_count = 1
            self.fastener_pitch = None
            self.fastener_margin = single_joint_edge_margin(self.fastener_diameter)
        self.fastener_message.emit(
            "Выбор панелей (1/2): наведите и кликните первую панель (Esc — отмена)"
        )
        self.update()
        return "OK"

    def begin_scheme_two_click_pick(self, scheme: JointScheme) -> str:
        """Двухкликовый выбор панелей для расстановки схемы стыка (1-я → 2-я → превью → 3-й клик)."""
        if scheme is None:
            return "Схема стыка не выбрана"
        self.stop_fastener_mode()
        if getattr(self, "panel_place_mode", False) and hasattr(self, "stop_panel_placement"):
            self.stop_panel_placement(quiet=True)
        if self.drag_mode:
            self.cancel_drag_mode(quiet=True)
        for b in self.blocks:
            b.selected = False
            for p in b.panels:
                p.selected = False
        self.fastener_scheme = scheme.clone()
        self.fastener_scheme_placements = []
        self.fastener_single_mode = False
        self.fastener_preset_id = JOINT_SCHEME_PRESET_ID
        self.fastener_pick_stage = 1
        self.fastener_pick_second = False
        self.fastener_anchor = None
        self._fastener_hover_panel = None
        self.fastener_message.emit(
            f"Схема «{self.fastener_scheme.name}» (1/2): наведите и кликните первую панель (Esc — выход)"
        )
        self.update()
        return "OK"

    def start_scheme_placement(self, scheme: JointScheme) -> str:
        """Запускает расстановку схемы стыка: сразу превью при 2 касающихся панелях или выбор 2 кликами."""
        if scheme is None:
            return "Схема стыка не выбрана"
        panels = self.get_selected_panels()
        if len(panels) >= 2:
            self.stop_fastener_mode()
            if getattr(self, "panel_place_mode", False) and hasattr(self, "stop_panel_placement"):
                self.stop_panel_placement(quiet=True)
            if self.drag_mode:
                self.cancel_drag_mode(quiet=True)
            self.fastener_scheme = scheme.clone()
            self.fastener_single_mode = False
            self.fastener_preset_id = JOINT_SCHEME_PRESET_ID
            msg = self._activate_scheme_joint_preview(panels[0], panels[1])
            if msg == "OK":
                return "OK"
        return self.begin_scheme_two_click_pick(scheme)

    def _continue_scheme_pick_mode(self, message: str = "") -> None:
        """Возвращает режим расстановки схемы на шаг 1/2 для следующей пары панелей (до Esc)."""
        sch = self.fastener_scheme
        if sch is None:
            self.stop_fastener_mode()
            return
        self.fastener_mode = False
        self.fastener_joint = None
        self.fastener_preview = None
        self.fastener_preview_points = None
        self.fastener_scheme_placements = []
        self.fastener_anchor = None
        self._fastener_hover_panel = None
        self.fastener_pick_stage = 1
        self.fastener_pick_second = False
        for b in self.blocks:
            b.selected = False
            for p in b.panels:
                p.selected = False
        self.fastener_message.emit(
            message
            or f"Схема «{sch.name}» (1/2): наведите и кликните первую панель (Esc — выход)"
        )
        self.update()

    def _is_active_hinge_custom(self) -> bool:
        """Возвращает True, если в Конструкторе фурнитуры выбрана петля."""
        custom = getattr(self, "_last_fastener_params", None)
        if not isinstance(custom, dict):
            return False
        ftype = str(custom.get("type") or custom.get("fastener_type") or "").strip().lower()
        return ftype == "hinge" or isinstance(custom.get("hinge_params"), dict)

    @staticmethod
    def _is_scheme_hinge(sch: JointScheme | None) -> bool:
        """Возвращает True, если схема стыка использует петлю."""
        if sch is None:
            return False
        if getattr(sch.main_fastener, "is_hinge", False):
            return True
        return any(getattr(a, "is_hinge", False) for a in getattr(sch, "aux_fasteners", ()))

    def _flip_hinge_facade_side(self) -> bool:
        """Меняет сторону фасада (чашки петли) клавишей R в режиме постановки петли."""
        j = self.fastener_joint
        if not self.fastener_mode or j is None or getattr(j, "hinge_frame", None) is None:
            return False
        cur_side = str(j.hinge_frame.facade_side or "a").strip().lower()
        next_side = "b" if cur_side == "a" else "a"
        new_joint = find_hinge_joint(j.panel_a, j.panel_b, tol=6.0, facade_side=next_side)
        if new_joint is None or new_joint.hinge_frame is None:
            return False
        self._hinge_facade_side = next_side
        self.fastener_joint = new_joint
        if self.fastener_scheme is not None:
            placements = evaluate_scheme_fasteners(new_joint, self.fastener_scheme)
            self.fastener_scheme_placements = list(placements)
            self.fastener_preview_points = [
                np.asarray(pl.point, dtype=float) for pl in placements
            ]
            self.fastener_preview = (
                self.fastener_preview_points[0] if self.fastener_preview_points else None
            )
        else:
            center_t = None
            if self.fastener_preview is not None:
                rel = np.asarray(self.fastener_preview, dtype=float) - np.asarray(
                    new_joint.origin, dtype=float
                )
                center_t = float(np.dot(rel, np.asarray(new_joint.slide_dir, dtype=float)))
            self._refresh_fastener_preview_points(center_t=center_t)
        hf = new_joint.hinge_frame
        fac_name = getattr(hf.facade_panel, "name", "Фасад")
        mode_lbl = "180° фальш-панель" if hf.mode == "180" else "90° обычная"
        self.fastener_message.emit(
            f"Петля ({mode_lbl}) · чашка на «{fac_name}» | "
            "R — поменять сторону, ЛКМ — поставить, Esc — выход"
        )
        self.update()
        return True

    def _activate_scheme_joint_preview(self, p1, p2) -> str:
        """Находит стык между двумя панелями и включает 3D-превью активной схемы стыка."""
        sch = self.fastener_scheme
        if sch is None:
            return "Схема стыка не активна"
        is_hinge_sch = ViewportFastenerModeMixin._is_scheme_hinge(sch)
        if is_hinge_sch:
            self._hinge_facade_side = "auto"
            joint = find_hinge_joint(p1, p2, tol=6.0, facade_side=self._hinge_facade_side)
            if joint is None:
                return (
                    "Стык не найден: для петли нужны панели под 90° или 180° (фальш-панель) "
                    "с зазором ≤ 6 мм"
                )
        else:
            joint = find_joint(p1, p2)
            if joint is None:
                joint = find_joint(p1, p2, tol=3.0)
            if joint is None:
                return "Стык не найден: панели не касаются (зазор > 3 мм)"

        placements = evaluate_scheme_fasteners(joint, sch)
        if not placements:
            return explain_empty_scheme_on_joint(joint, sch)

        self.fastener_pick_stage = 0
        self.fastener_pick_second = False
        self._fastener_hover_panel = None
        self.fastener_anchor = p1
        self.fastener_mode = True
        self.fastener_single_mode = False
        self.fastener_preset_id = JOINT_SCHEME_PRESET_ID
        self.fastener_joint = joint
        self.fastener_scheme_placements = list(placements)
        self.fastener_preview_points = [np.asarray(pl.point, dtype=float) for pl in placements]
        self.fastener_preview = self.fastener_preview_points[0]
        self.fastener_diameter = float(sch.main_fastener.effective_diameter(fallback=7.0))
        self.fastener_depth = float(sch.main_fastener.effective_depth(fallback=42.0))

        for b in self.blocks:
            b.selected = False
            for p in b.panels:
                p.selected = p is p1 or p is p2
        p1.selected = True
        p2.selected = True
        try:
            self.unsetCursor()
        except Exception as exc:
            _log.debug("Cursor reset failed in _activate_scheme_joint_preview: %s", exc)

        n_main = sum(1 for pl in placements if pl.role == "main")
        n_aux = sum(1 for pl in placements if pl.role == "aux")
        joint_len = max(0.0, float(joint.t_max) - float(joint.t_min))
        counts_txt = f"{n_main} осн. + {n_aux} доп." if n_aux else f"{n_main} осн."
        hinge_hint = ""
        if joint.hinge_frame is not None:
            mode_lbl = "180°" if joint.hinge_frame.mode == "180" else "90°"
            fac_name = getattr(joint.hinge_frame.facade_panel, "name", "Фасад")
            hinge_hint = f" · петля {mode_lbl}, чашка на «{fac_name}», R — поменять сторону"
        self.fastener_message.emit(
            f"Превью «{sch.name}» ({joint_len:.0f} мм): {counts_txt}{hinge_hint} | "
            "ЛКМ/Enter — поставить стык, Backspace — другие панели, Esc — выход"
        )
        self.update()
        return "OK"

    def begin_fastener_pick(
        self,
        anchor_panel,
        diameter: float = 7.0,
        depth: float = 42.0,
        *,
        single_mode: bool | None = None,
    ) -> str:
        """Старт: первая панель задана, ждём клик по второй."""
        prev_single = self.fastener_single_mode
        self.stop_fastener_mode()
        if getattr(self, "panel_place_mode", False) and hasattr(self, "stop_panel_placement"):
            self.stop_panel_placement(quiet=True)
        self.fastener_single_mode = prev_single if single_mode is None else bool(single_mode)
        self.fastener_anchor = anchor_panel
        self.fastener_pick_stage = 2
        self.fastener_pick_second = True
        self._fastener_hover_panel = None
        self.fastener_diameter = float(diameter)
        self.fastener_depth = float(depth)
        if self.fastener_single_mode:
            self.fastener_preset_id = SINGLE_FASTENER_PRESET_ID
            self.fastener_count = 1
            self.fastener_pitch = None
            self.fastener_margin = single_joint_edge_margin(self.fastener_diameter)
        for b in self.blocks:
            b.selected = False
            for p in b.panels:
                p.selected = (p is anchor_panel)
        anchor_panel.selected = True
        self.fastener_message.emit(
            f"Панель 1: {getattr(anchor_panel, 'name', 'Панель')} — "
            "наведите и кликните вторую панель на стыке (Esc — отмена)"
        )
        self.update()
        return "OK"

    def start_fastener_mode(self, diameter: float = 7.0, depth: float = 42.0) -> str:
        """Включить режим крепежа по стыку (0 панелей → выбор 2 кликами; 1 → выбор 2-й; 2 → стык)."""
        panels = self.get_selected_panels()
        if len(panels) < 2:
            if len(panels) == 1:
                return self.begin_fastener_pick(
                    panels[0], diameter, depth, single_mode=self.fastener_single_mode
                )
            return self.begin_fastener_two_click_pick(
                diameter=diameter, depth=depth, single_mode=self.fastener_single_mode
            )
        return self._activate_joint_mode(
            panels[0], panels[1], diameter, depth, single_mode=self.fastener_single_mode
        )

    def _activate_joint_mode(
        self,
        p1,
        p2,
        diameter: float = 7.0,
        depth: float = 42.0,
        *,
        single_mode: bool | None = None,
    ) -> str:
        if ViewportFastenerModeMixin._is_active_hinge_custom(self):
            self._hinge_facade_side = "auto"
            joint = find_hinge_joint(p1, p2, tol=6.0, facade_side=self._hinge_facade_side)
            if joint is None:
                return (
                    "Стык не найден: для петли нужны панели под 90° или 180° (фальш-панель) "
                    "с зазором ≤ 6 мм"
                )
        else:
            joint = find_joint(p1, p2)
            if joint is None:
                joint = find_joint(p1, p2, tol=3.0)
            if joint is None:
                return "Стык не найден: панели не касаются (зазор > 3 мм)"
        self.fastener_pick_stage = 0
        self.fastener_pick_second = False
        self._fastener_hover_panel = None
        self.fastener_anchor = p1
        self.fastener_mode = True
        self.fastener_joint = joint
        self.fastener_diameter = float(diameter)
        self.fastener_depth = float(depth)
        if single_mode is not None:
            self.fastener_single_mode = bool(single_mode)
        if self.fastener_single_mode:
            self.fastener_preset_id = SINGLE_FASTENER_PRESET_ID
            self.fastener_count = 1
            self.fastener_pitch = None
            self.fastener_margin = single_joint_edge_margin(self.fastener_diameter)
        mid_t = 0.5 * (joint.t_min + joint.t_max)
        mid_s = 0.5 * (joint.s_min + joint.s_max)
        self.fastener_preview = joint.origin + mid_t * joint.slide_dir + mid_s * joint.slide_dir2
        self._refresh_fastener_preview_points(center_t=mid_t)
        for b in self.blocks:
            b.selected = False
            for p in b.panels:
                p.selected = p is p1 or p is p2
        p1.selected = True
        p2.selected = True
        try:
            self.unsetCursor()
        except Exception as exc:
            _log.debug("Cursor reset failed in _activate_joint_mode: %s", exc)
        if joint.hinge_frame is not None:
            hf = joint.hinge_frame
            mode_lbl = "180° фальш-панель" if hf.mode == "180" else "90° обычная"
            fac_name = getattr(hf.facade_panel, "name", "Фасад")
            self.fastener_message.emit(
                f"Петля ({mode_lbl}) · чашка на «{fac_name}»: водите вдоль стыка, "
                "R — поменять сторону, ЛКМ — поставить, Tab — массив, Esc — выход"
            )
        elif self.fastener_single_mode:
            self.fastener_message.emit(
                f"Одиночный крепёж Ø{self.fastener_diameter:g}: водите вдоль стыка, "
                "ЛКМ — поставить (можно несколько), Tab — массив, Esc — выход"
            )
        else:
            preset = get_fastener_preset(self.fastener_preset_id)
            label = preset.get("label", f"×{self.fastener_count}")
            self.fastener_message.emit(
                f"Крепёж: {label} | Tab — пресет, колесо — число, мышь — сдвиг, ЛКМ — поставить, Esc — выход"
            )
        self.update()
        return "OK"

    def apply_fastener_preset(self, preset_id: str) -> None:
        """Применяет пресет (одиночный или массив: диаметр, глубина, count/pitch, отступ)."""
        preset = get_fastener_preset(preset_id)
        if not preset:
            return
        self.fastener_preset_id = preset_id
        self.fastener_single_mode = (
            preset_id == SINGLE_FASTENER_PRESET_ID or bool(preset.get("single"))
        )
        custom = getattr(self, "_last_fastener_params", None)
        if isinstance(custom, dict) and (
            self.fastener_single_mode or str(preset_id).startswith("confirmat")
        ):
            self.fastener_diameter = float(
                custom.get("diameter", custom.get("d1", preset["diameter"]))
            )
            self.fastener_depth = float(custom.get("depth", preset["depth"]))
        else:
            self.fastener_diameter = float(preset["diameter"])
            self.fastener_depth = float(preset["depth"])
        if self.fastener_single_mode:
            self.fastener_margin = single_joint_edge_margin(
                self.fastener_diameter, preset.get("margin")
            )
            self.fastener_pitch = None
            self.fastener_count = 1
        else:
            self.fastener_margin = float(preset.get("margin") or 50.0)
            self.fastener_pitch = preset.get("pitch")
            if preset.get("count"):
                self.fastener_count = int(preset["count"])
        center_t = None
        if self.fastener_joint is not None and self.fastener_preview is not None:
            rel = self.fastener_preview - self.fastener_joint.origin
            center_t = float(np.dot(rel, self.fastener_joint.slide_dir))
        self._refresh_fastener_preview_points(center_t=center_t)
        if self.fastener_single_mode:
            self.fastener_message.emit(
                f"Одиночный крепёж Ø{self.fastener_diameter:g} | ЛКМ — поставить, Tab — массив, Esc — выход"
            )
        else:
            self.fastener_message.emit(f"Пресет: {preset['label']}")
        self.update()

    def cycle_fastener_preset(self, direction: int = 1) -> None:
        order = FASTENER_PRESET_ORDER
        try:
            i = order.index(self.fastener_preset_id)
        except ValueError:
            i = 0
        i = (i + direction) % len(order)
        self.apply_fastener_preset(order[i])

    def _refresh_fastener_preview_points(self, center_t: float | None = None) -> None:
        j = self.fastener_joint
        if j is None:
            self.fastener_preview_points = None
            return
        if self.fastener_single_mode:
            eff_margin = single_joint_edge_margin(
                self.fastener_diameter, self.fastener_margin
            )
            mid_t = 0.5 * (float(j.t_min) + float(j.t_max))
            mid_s = 0.5 * (float(j.s_min) + float(j.s_max))
            raw_t = mid_t if center_t is None else float(center_t)
            t0 = float(j.t_min) + eff_margin
            t1 = float(j.t_max) - eff_margin
            t = mid_t if t1 < t0 else min(max(raw_t, t0), t1)
            pt = (
                np.asarray(j.origin, dtype=float)
                + float(t) * np.asarray(j.slide_dir, dtype=float)
                + mid_s * np.asarray(j.slide_dir2, dtype=float)
            )
            self.fastener_preview = pt
            self.fastener_preview_points = [pt]
            return
        self.fastener_preview_points = joint_array_points(
            j,
            count=self.fastener_count,
            margin=self.fastener_margin,
            diameter=self.fastener_diameter,
            center_t=center_t,
            pitch=self.fastener_pitch,
        )

    def stop_fastener_mode(self):
        self.fastener_mode = False
        self.fastener_pick_stage = 0
        self.fastener_pick_second = False
        self._fastener_hover_panel = None
        self.fastener_anchor = None
        self.fastener_joint = None
        self.fastener_preview = None
        self.fastener_preview_points = None
        self.fastener_scheme = None
        self.fastener_scheme_placements = []
        self._hinge_facade_side = "auto"
        try:
            self.unsetCursor()
        except Exception as exc:
            _log.debug("Cursor reset failed in stop_fastener_mode: %s", exc)
        self.update()
