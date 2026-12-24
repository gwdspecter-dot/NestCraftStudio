"""Выбор панелей и машина состояний режимов расстановки крепежа и схем стыков."""

from __future__ import annotations

import numpy as np
from domain.joint import (
    FASTENER_PRESET_ORDER,
    JOINT_SCHEME_PRESET_ID,
    SINGLE_FASTENER_PRESET_ID,
    explain_empty_scheme_on_joint,
    find_double_minifix_joint,
    find_hinge_joint,
    find_joint,
    get_fastener_preset,
    joint_array_points,
    next_corner_bracket_orientation,
    single_joint_edge_margin,
)
from domain.joint_schemes import JointScheme, evaluate_scheme_fasteners, scheme_has_cam_fastener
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
        if getattr(self, "auto_fastener_mode", False) and hasattr(self, "cancel_auto_fastener_mode"):
            self.cancel_auto_fastener_mode(quiet=True)
        if getattr(self, "panel_place_mode", False) and hasattr(self, "stop_panel_placement"):
            self.stop_panel_placement(quiet=True)
        if getattr(self, "machining_mode", False) and hasattr(self, "stop_machining_mode"):
            self.stop_machining_mode(quiet=True)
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
        if getattr(self, "auto_fastener_mode", False) and hasattr(self, "cancel_auto_fastener_mode"):
            self.cancel_auto_fastener_mode(quiet=True)
        if getattr(self, "panel_place_mode", False) and hasattr(self, "stop_panel_placement"):
            self.stop_panel_placement(quiet=True)
        if getattr(self, "machining_mode", False) and hasattr(self, "stop_machining_mode"):
            self.stop_machining_mode(quiet=True)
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
            if getattr(self, "machining_mode", False) and hasattr(self, "stop_machining_mode"):
                self.stop_machining_mode(quiet=True)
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

    def _is_active_corner_bracket_custom(self) -> bool:
        """Возвращает True, если в Конструкторе фурнитуры выбран мебельный уголок."""
        custom = getattr(self, "_last_fastener_params", None)
        if not isinstance(custom, dict):
            return False
        ftype = str(custom.get("type") or custom.get("fastener_type") or "").strip().lower()
        return ftype == "corner_bracket" or isinstance(custom.get("corner_bracket_params"), dict)

    def _is_active_double_minifix_custom(self) -> bool:
        """Возвращает True, если в Конструкторе фурнитуры выбрана двухсторонняя стяжка."""
        custom = getattr(self, "_last_fastener_params", None)
        if not isinstance(custom, dict):
            return False
        ftype = str(custom.get("type") or custom.get("fastener_type") or "").strip().lower()
        return ftype == "double_minifix" or isinstance(custom.get("double_minifix_params"), dict)

    @staticmethod
    def _is_scheme_hinge(sch: JointScheme | None) -> bool:
        """Возвращает True, если схема стыка использует петлю."""
        if sch is None:
            return False
        if getattr(sch.main_fastener, "is_hinge", False):
            return True
        return bool(getattr(getattr(sch, "aux_fastener", None), "is_hinge", False))

    @staticmethod
    def _is_scheme_corner_bracket(sch: JointScheme | None) -> bool:
        """Возвращает True, если схема стыка использует мебельный уголок."""
        if sch is None:
            return False
        if getattr(sch.main_fastener, "is_corner_bracket", False):
            return True
        aux = getattr(sch, "aux_fastener", None)
        return bool(aux is not None and getattr(aux, "is_corner_bracket", False))

    @staticmethod
    def _is_scheme_double_minifix(sch: JointScheme | None) -> bool:
        """Возвращает True, если схема стыка использует двухстороннюю стяжку."""
        if sch is None:
            return False
        if getattr(sch.main_fastener, "is_double_minifix", False):
            return True
        aux = getattr(sch, "aux_fastener", None)
        return bool(aux is not None and getattr(aux, "is_double_minifix", False))

    def _active_double_minifix_params(self) -> dict | None:
        if self.fastener_scheme is not None:
            sch = self.fastener_scheme
            if getattr(sch.main_fastener, "double_minifix_params", None):
                return dict(sch.main_fastener.double_minifix_params)
            aux = getattr(sch, "aux_fastener", None)
            if aux is not None and getattr(aux, "double_minifix_params", None):
                return dict(aux.double_minifix_params)
            return None
        custom = getattr(self, "_last_fastener_params", None)
        if isinstance(custom, dict) and isinstance(custom.get("double_minifix_params"), dict):
            return dict(custom["double_minifix_params"])
        return None

    def _has_active_eccentric_cam(self) -> bool:
        """True, если активный крепёж или схема содержит обычную эксцентриковую стяжку."""
        if self.fastener_scheme is not None:
            if scheme_has_cam_fastener(self.fastener_scheme):
                return True
            for pl in getattr(self, "fastener_scheme_placements", None) or []:
                if (
                    getattr(pl, "cam_diameter", None)
                    and getattr(pl, "cam_depth", None)
                    and getattr(pl, "cam_offset_x", None)
                ):
                    return True
            return False
        custom = getattr(self, "_last_fastener_params", None)
        if isinstance(custom, dict):
            return bool(
                custom.get("cam_diameter")
                and custom.get("cam_depth")
                and custom.get("cam_offset_x")
            )
        return False

    def _flip_double_minifix_cam_side(self) -> bool:
        """Переворачивает пласть врезки чашки стяжки клавишей R (базовая ↔ противоположная)."""
        j = self.fastener_joint
        dm = self._active_double_minifix_params()
        is_ecc = self._has_active_eccentric_cam()
        if not self.fastener_mode or j is None or (dm is None and not is_ecc):
            return False
        cur_side = int(getattr(self, "_double_minifix_cam_side", 0) or 0)
        new_side = 1 if cur_side <= 0 else -1
        self._double_minifix_cam_side = new_side
        side_lbl = "противоположная пласть (+)" if new_side > 0 else "базовая пласть (−)"
        title = "Двухсторонняя стяжка" if dm is not None else "Эксцентриковая стяжка"
        self.fastener_message.emit(
            f"{title} ({side_lbl}) | R — сменить пласть чашки, ЛКМ — поставить, Esc — выход"
        )
        self.update()
        return True

    def _active_corner_bracket_params(self) -> dict | None:
        if self.fastener_scheme is not None:
            sch = self.fastener_scheme
            if getattr(sch.main_fastener, "corner_bracket_params", None):
                return dict(sch.main_fastener.corner_bracket_params)
            aux = getattr(sch, "aux_fastener", None)
            if aux is not None and getattr(aux, "corner_bracket_params", None):
                return dict(aux.corner_bracket_params)
            return None
        custom = getattr(self, "_last_fastener_params", None)
        if isinstance(custom, dict) and isinstance(custom.get("corner_bracket_params"), dict):
            return dict(custom["corner_bracket_params"])
        return None

    def _flip_corner_bracket_orientation(self) -> bool:
        """Переключает сторону внутреннего угла и/или обмен крыльев уголка клавишей R."""
        j = self.fastener_joint
        cb = self._active_corner_bracket_params()
        if not self.fastener_mode or j is None or cb is None:
            return False
        cur_side = int(getattr(self, "_corner_bracket_side", 0) or 0)
        cur_swap = bool(getattr(self, "_corner_bracket_swap", False))
        if cur_side == 0:
            cur_side = -1
        new_side, new_swap = next_corner_bracket_orientation(cur_side, cur_swap, cb)
        self._corner_bracket_side = new_side
        self._corner_bracket_swap = new_swap
        side_lbl = "сторона +" if new_side > 0 else "сторона −"
        wing_lbl = " · крылья поменяны" if new_swap else ""
        self.fastener_message.emit(
            f"Уголок ({side_lbl}{wing_lbl}) | R — повернуть/перекинуть, ЛКМ — поставить, Esc — выход"
        )
        self.update()
        return True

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
        is_dm_sch = ViewportFastenerModeMixin._is_scheme_double_minifix(sch)
        if is_hinge_sch:
            self._hinge_facade_side = "auto"
            joint = find_hinge_joint(p1, p2, tol=6.0, facade_side=self._hinge_facade_side)
            if joint is None:
                return (
                    "Стык не найден: для петли нужны панели под 90° или 180° (фальш-панель) "
                    "с зазором ≤ 6 мм"
                )
        elif is_dm_sch:
            all_panels = [p for b in self.blocks for p in getattr(b, "panels", [])]
            joint = find_double_minifix_joint(p1, p2, all_panels=all_panels, tol=3.0)
            if joint is None:
                return (
                    "Стык не найден: для двухсторонней стяжки выберите две панели торец-в-торец "
                    "или напротив друг друга сквозь перегородку"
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
        self.fastener_anchor = joint.panel_a
        self.fastener_mode = True
        self.fastener_single_mode = False
        self.fastener_preset_id = JOINT_SCHEME_PRESET_ID
        self.fastener_joint = joint
        self._corner_bracket_side = 0
        self._corner_bracket_swap = False
        self._double_minifix_cam_side = 0
        self.fastener_scheme_placements = list(placements)
        self.fastener_preview_points = [np.asarray(pl.point, dtype=float) for pl in placements]
        self.fastener_preview = self.fastener_preview_points[0]
        self.fastener_diameter = float(sch.main_fastener.effective_diameter(fallback=7.0))
        self.fastener_depth = float(sch.main_fastener.effective_depth(fallback=42.0))

        part_p = getattr(joint, "partition_panel", None)
        for b in self.blocks:
            b.selected = False
            for p in b.panels:
                p.selected = p is joint.panel_a or p is joint.panel_b or (part_p is not None and p is part_p)
        joint.panel_a.selected = True
        joint.panel_b.selected = True
        if part_p is not None:
            part_p.selected = True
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
        elif ViewportFastenerModeMixin._is_scheme_corner_bracket(sch):
            hinge_hint = " · уголок, R — повернуть/перекинуть"
        elif is_dm_sch:
            dm_mode = f"сквозь «{getattr(part_p, 'name', 'перегородку')}»" if part_p is not None else "торец-торец"
            hinge_hint = f" · двойная стяжка ({dm_mode}), R — перевернуть чашки"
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
        if getattr(self, "auto_fastener_mode", False) and hasattr(self, "cancel_auto_fastener_mode"):
            self.cancel_auto_fastener_mode(quiet=True)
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
        is_dm_custom = ViewportFastenerModeMixin._is_active_double_minifix_custom(self)
        if ViewportFastenerModeMixin._is_active_hinge_custom(self):
            self._hinge_facade_side = "auto"
            joint = find_hinge_joint(p1, p2, tol=6.0, facade_side=self._hinge_facade_side)
            if joint is None:
                return (
                    "Стык не найден: для петли нужны панели под 90° или 180° (фальш-панель) "
                    "с зазором ≤ 6 мм"
                )
        elif is_dm_custom:
            all_panels = [p for b in self.blocks for p in getattr(b, "panels", [])]
            joint = find_double_minifix_joint(p1, p2, all_panels=all_panels, tol=3.0)
            if joint is None:
                return (
                    "Стык не найден: для двухсторонней стяжки выберите две панели торец-в-торец "
                    "или напротив друг друга сквозь перегородку"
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
        self.fastener_anchor = joint.panel_a
        self.fastener_mode = True
        self.fastener_joint = joint
        self._corner_bracket_side = 0
        self._corner_bracket_swap = False
        self._double_minifix_cam_side = 0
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
        part_p = getattr(joint, "partition_panel", None)
        for b in self.blocks:
            b.selected = False
            for p in b.panels:
                p.selected = p is joint.panel_a or p is joint.panel_b or (part_p is not None and p is part_p)
        joint.panel_a.selected = True
        joint.panel_b.selected = True
        if part_p is not None:
            part_p.selected = True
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
        elif ViewportFastenerModeMixin._is_active_corner_bracket_custom(self):
            self.fastener_message.emit(
                "Уголок: водите вдоль стыка, R — повернуть/перекинуть, "
                "ЛКМ — поставить, Tab — массив, Esc — выход"
            )
        elif is_dm_custom:
            dm_mode = (
                f"сквозь перегородку «{getattr(part_p, 'name', 'Перегородка')}»"
                if part_p is not None
                else "торец-торец"
            )
            self.fastener_message.emit(
                f"Двухсторонняя стяжка ({dm_mode}): водите вдоль стыка, R — перевернуть чашки, "
                "ЛКМ — поставить, Tab — массив, Esc — выход"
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
        self._corner_bracket_side = 0
        self._corner_bracket_swap = False
        self._double_minifix_cam_side = 0
        try:
            self.unsetCursor()
        except Exception as exc:
            _log.debug("Cursor reset failed in stop_fastener_mode: %s", exc)
        self.update()
