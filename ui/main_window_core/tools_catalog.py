"""Инструменты крепежа, линейки, перетаскивания, ручной присадки, ассоциаций и каталога материалов."""

from __future__ import annotations

from PyQt6.QtWidgets import QMessageBox
from app.undo import AddAssocRefCommand, EditPropertyCommand, SetHolesCommand
from models.panel import Panel, bind_scene_blocks, ensure_root_block
from ui.dialogs import HoleDialog
from ui.docs import DocsCenterWindow
from ui.fastener_constructor_dialog import FastenerConstructorDialog
from ui.machining_constructor_dialog import MachiningConstructorDialog


class MainWindowToolsCatalogMixin:
    """Инструменты крепежа, линейки, перетаскивания, ручной присадки, ассоциаций и каталога материалов."""

    def add_hole_to_selected(self):
        """Крепёж по стыку: сначала конструктор фурнитуры, затем режим стыка."""
        vp = self.workspace.current_viewport()
        if not vp:
            return

        # Конструктор параметрической фурнитуры
        sel_panel = vp.get_selected_panel() if hasattr(vp, "get_selected_panel") else None
        panel_t = 16.0
        if sel_panel is not None and hasattr(sel_panel, "material_thickness_mm"):
            try:
                panel_t = float(sel_panel.material_thickness_mm())
            except (TypeError, ValueError):
                panel_t = 16.0
        dlg = FastenerConstructorDialog(self, panel_thickness=panel_t)
        if not dlg.exec():
            return
        if hasattr(dlg, "active_selection_kind") and dlg.active_selection_kind() == "scheme":
            sch = dlg.selected_scheme()
            if sch is not None:
                vp.start_scheme_placement(sch)
            return
        chosen = dlg.selected_fastener() or {}
        diam = float(chosen.get("diameter", chosen.get("d1", 7.0)))
        depth = float(chosen.get("depth", 42.0))
        # По умолчанию из Конструктора ставится одиночный крепёж, свободно двигающийся вдоль стыка
        from domain.joint import SINGLE_FASTENER_PRESET_ID, single_joint_edge_margin

        vp.fastener_single_mode = True
        vp.fastener_preset_id = SINGLE_FASTENER_PRESET_ID
        vp.fastener_count = 1
        vp.fastener_pitch = None
        vp.fastener_margin = single_joint_edge_margin(diam)
        vp.fastener_diameter = diam
        vp.fastener_depth = depth
        vp._last_fastener_params = dict(chosen)

        panels = vp.get_selected_panels() if hasattr(vp, "get_selected_panels") else []
        if not panels:
            sel = vp.get_selected_panel()
            panels = [sel] if sel else []

        is_hinge_chosen = (
            str(chosen.get("type") or "").strip().lower() == "hinge"
            or isinstance(chosen.get("hinge_params"), dict)
        )
        chosen_name = chosen.get("name", "петля" if is_hinge_chosen else "конфирмат")

        if len(panels) >= 2:
            msg = vp._activate_joint_mode(
                panels[0], panels[1], diam, depth, single_mode=True
            )
            if msg == "OK":
                if is_hinge_chosen:
                    self.statusBar().showMessage(
                        f"Петля ({chosen_name}): водите вдоль стыка, "
                        "R — поменять сторону фасада, ЛКМ — поставить, Tab — массив, Esc — выход",
                        12000,
                    )
                else:
                    self.statusBar().showMessage(
                        f"Одиночный крепёж ({chosen_name}): "
                        "водите вдоль стыка, ЛКМ — поставить (можно несколько), Tab — массив, Esc — выход",
                        12000,
                    )
                return

        if len(panels) == 1:
            vp.begin_fastener_pick(
                panels[0], diameter=diam, depth=depth, single_mode=True
            )
            self.statusBar().showMessage(
                f"{'Петля' if is_hinge_chosen else 'Одиночный крепёж'} ({chosen_name}): "
                "наведите и кликните вторую панель на стыке (Esc — отмена)",
                12000,
            )
            return

        vp.begin_fastener_two_click_pick(
            diameter=diam, depth=depth, single_mode=True
        )
        self.statusBar().showMessage(
            f"{'Петля' if is_hinge_chosen else 'Одиночный крепёж'} ({chosen_name}): "
            "кликните первую и вторую панель на стыке без Shift (Esc — отмена)",
            12000,
        )

    def _update_auto_fastener_action_visibility(self) -> None:
        """Показывает кнопку «Авторасстановка крепежа» при выделении 1+ панелей или в активном режиме."""
        act = getattr(self, "act_auto_fastener", None)
        if act is None:
            return
        vp = self.workspace.current_viewport() if hasattr(self, "workspace") else None
        in_mode = bool(vp is not None and getattr(vp, "auto_fastener_mode", False))
        has_panels = bool(vp is not None and hasattr(vp, "get_selected_panels") and vp.get_selected_panels())
        act.setVisible(in_mode or has_panels)
        act.blockSignals(True)
        act.setChecked(in_mode)
        act.blockSignals(False)

    def toggle_auto_fastener_mode(self, checked: bool = False) -> None:
        """Запускает или отменяет интерактивный режим авторасстановки крепежа."""
        vp = self.workspace.current_viewport()
        if not vp:
            self._update_auto_fastener_action_visibility()
            return
        if getattr(vp, "auto_fastener_mode", False):
            vp.cancel_auto_fastener_mode()
            return
        ok, msg = vp.start_auto_fastener_mode()
        if not ok:
            self._update_auto_fastener_action_visibility()
            self.statusBar().showMessage(msg, 6000)

    def _on_auto_fastener_state_changed(self, active: bool, session) -> None:
        """Синхронизирует панель «Свойства» и кнопку тулбара при смене состояния авторасстановки."""
        vp = self.workspace.current_viewport()
        if active and session is not None:
            was_auto = self.properties_dock.active_mode() == "auto_fastener"
            self.properties_dock.show()
            self.properties_dock.show_auto_fastener(session, reload_schemes=not was_auto)
        else:
            if self.properties_dock.active_mode() == "auto_fastener":
                sel = vp.get_selected_panel() if vp is not None and hasattr(vp, "get_selected_panel") else None
                self.properties_dock.show_object_properties(sel)
        self._update_auto_fastener_action_visibility()

    def _on_auto_fastener_scheme_changed(self, scheme) -> None:
        vp = self.workspace.current_viewport()
        if vp is not None and getattr(vp, "auto_fastener_mode", False):
            vp.set_auto_fastener_scheme(scheme)

    def _on_auto_fastener_params_changed(self, edge_offset_mm: float, step_multiple_mm: float) -> None:
        vp = self.workspace.current_viewport()
        if vp is not None and getattr(vp, "auto_fastener_mode", False):
            vp.set_auto_fastener_overrides(edge_offset_mm, step_multiple_mm)

    def _on_auto_fastener_cam_side_changed(self, cam_side: int) -> None:
        vp = self.workspace.current_viewport()
        if vp is not None and getattr(vp, "auto_fastener_mode", False):
            vp.set_auto_fastener_cam_side(cam_side)

    def _on_auto_fastener_install_requested(self) -> None:
        vp = self.workspace.current_viewport()
        if vp is not None and getattr(vp, "auto_fastener_mode", False):
            vp.apply_auto_fastener_active()

    def _on_auto_fastener_finish_requested(self) -> None:
        vp = self.workspace.current_viewport()
        if vp is not None and getattr(vp, "auto_fastener_mode", False):
            vp.finish_auto_fastener_mode()

    def _on_auto_fastener_cancel_requested(self) -> None:
        vp = self.workspace.current_viewport()
        if vp is not None and getattr(vp, "auto_fastener_mode", False):
            vp.cancel_auto_fastener_mode()

    def open_machining_constructor(self):
        """Открывает Конструктор обработок панели и запускает 3D-постановку выбранной схемы."""
        vp = self.workspace.current_viewport()
        if not vp:
            return
        sel_panel = vp.get_selected_panel() if hasattr(vp, "get_selected_panel") else None
        panel_t = 16.0
        if sel_panel is not None and hasattr(sel_panel, "material_thickness_mm"):
            try:
                panel_t = float(sel_panel.material_thickness_mm())
            except (TypeError, ValueError):
                panel_t = 16.0
        dlg = MachiningConstructorDialog(self, panel_thickness=panel_t)
        if not dlg.exec():
            return
        spec = dlg.selected_machining()
        if not spec:
            return
        if hasattr(vp, "start_machining_mode"):
            vp.start_machining_mode(spec)

    def _on_fastener_message(self, text: str):
        if not text:
            return
        self._show_status(text, 10000)
        low = text.lower()
        if "пересечение" in low or "ошибка" in low or "предупреждение" in low:
            self._refresh_issues_only()
        if text.startswith("Стык не найден"):
            from PyQt6.QtWidgets import QMessageBox
            QMessageBox.warning(self, "Крепёж по стыку", text)

    def _on_measurement_updated(self, msg: str):
        vp = self.workspace.current_viewport()
        if hasattr(self, "act_measure") and vp is not None:
            self.act_measure.setChecked(vp.measure_mode)
        if msg:
            self._show_status(msg, 6000)
        else:
            self.statusBar().clearMessage()

    def toggle_measure_tool(self, checked: bool | None = None):
        vp = self.workspace.current_viewport()
        if not vp:
            return
        if checked is None or not isinstance(checked, bool):
            is_active = vp.toggle_measure_mode()
        else:
            if checked:
                vp.start_measure_mode()
            else:
                vp.stop_measure_mode()
            is_active = vp.measure_mode
        if hasattr(self, "act_measure"):
            self.act_measure.setChecked(is_active)

    def clear_dimensions_action(self):
        vp = self.workspace.current_viewport()
        if vp:
            vp.clear_dimensions()

    def toggle_guide_tool(self, checked: bool | None = None):
        vp = self.workspace.current_viewport()
        if not vp:
            return
        if checked is None or not isinstance(checked, bool):
            is_active = vp.toggle_guide_mode()
        else:
            if checked:
                vp.start_guide_mode()
            else:
                vp.stop_guide_mode()
            is_active = bool(getattr(vp, "guide_mode", False))
        if hasattr(self, "act_guide"):
            self.act_guide.blockSignals(True)
            self.act_guide.setChecked(is_active)
            self.act_guide.blockSignals(False)

    def _on_guide_mode_changed(self, active: bool) -> None:
        if hasattr(self, "act_guide"):
            self.act_guide.blockSignals(True)
            self.act_guide.setChecked(bool(active))
            self.act_guide.blockSignals(False)

    def toggle_guides_visible_action(self, checked: bool | None = None):
        vp = self.workspace.current_viewport()
        if not vp:
            return
        if checked is None or not isinstance(checked, bool):
            visible = vp.toggle_guides_visible()
        else:
            vp.set_guides_visible(bool(checked))
            visible = bool(getattr(vp, "guides_visible", True))
        if hasattr(self, "act_guides_visible"):
            self.act_guides_visible.blockSignals(True)
            self.act_guides_visible.setChecked(visible)
            self.act_guides_visible.blockSignals(False)

    def clear_plane_guides_action(self):
        vp = self.workspace.current_viewport()
        if vp and hasattr(vp, "clear_active_plane_guides"):
            vp.clear_active_plane_guides()

    def start_drag_move_tool(self):
        """Запускает режим перемещения выделенных деталей/блоков мышкой кликом (G)."""
        vp = self.workspace.current_viewport()
        if not vp:
            return
        vp.start_drag_mode()

    def toggle_stretch_tool(self, checked: bool | None = None) -> None:
        """Включает или выключает инструмент «Резиновая нить» (Stretch, S)."""
        vp = self.workspace.current_viewport()
        if not vp:
            if hasattr(self, "act_stretch"):
                self.act_stretch.setChecked(False)
            return
        want = (not bool(getattr(vp, "stretch_mode", False))) if checked is None else bool(checked)
        if want:
            vp.start_stretch_mode()
        else:
            vp.cancel_stretch_mode()

    def _on_stretch_mode_changed(self, active: bool) -> None:
        if hasattr(self, "act_stretch"):
            self.act_stretch.blockSignals(True)
            self.act_stretch.setChecked(bool(active))
            self.act_stretch.blockSignals(False)

    def add_hole_manual(self):
        """Старый диалог присадки по координатам на одной панели."""
        vp = self.workspace.current_viewport()
        if not vp:
            return
        sel = vp.get_selected_panel()
        if not sel:
            QMessageBox.information(self, "Присадка", "Сначала выберите одну панель.")
            return
        dlg = HoleDialog(sel, self)
        if not dlg.exec():
            return
        hole = dlg.get_hole()
        old_holes = list(sel.holes)
        new_holes = old_holes + [hole]
        vp.undo_stack.push(
            SetHolesCommand(sel, old_holes, new_holes, f"Присадка Ø{hole[3]*2:.0f} на {sel.name}"),
            execute=True,
        )
        self.properties_dock.show_object_properties(sel)
        vp.update()

    def add_assoc_ref_dialog(self):
        """Диалог: отверстие на панели, привязанное к грани любой другой панели в модели."""
        from ui.assoc_dialog import AssocRefDialog

        vp = self.workspace.current_viewport()
        if not vp:
            return
        bind_scene_blocks(vp.blocks)
        sel = vp.get_selected_panel()
        if not sel:
            QMessageBox.information(
                self,
                "Ассоциативное отверстие",
                "Сначала выберите панель, на которой нужно отверстие (target).",
            )
            return
        all_panels = [
            p
            for b in vp.blocks
            for p in (getattr(b, "panels", []) or [])
            if str(getattr(p, "uid", "") or "")
        ]
        if len(all_panels) < 2:
            QMessageBox.warning(
                self,
                "Ассоциативное отверстие",
                "Нужны минимум две панели в модели.\n"
                "Добавьте ещё одну панель и повторите.",
            )
            return
        block = getattr(sel, "_block", None)
        if block is None:
            block = ensure_root_block(vp.blocks, name=self.project_name or "Изделие")
            bind_scene_blocks(vp.blocks)

        def _preview(pt):
            if hasattr(vp, "set_assoc_preview_point"):
                vp.set_assoc_preview_point(pt)

        dlg = AssocRefDialog(
            block,
            target_panel=sel,
            parent=self,
            preview_callback=_preview,
            all_blocks=vp.blocks,
        )
        if not dlg.exec():
            return
        try:
            ref = dlg.build_ref()
        except ValueError as exc:
            QMessageBox.warning(self, "Ассоциативное отверстие", str(exc))
            return

        vp.undo_stack.push(
            AddAssocRefCommand(block, ref, f"Ассоциация → {getattr(sel, 'name', 'панель')}"),
            execute=True,
        )
        self.mark_modified()
        self._refresh_structure()
        self.properties_dock.show_assoc_panel(vp.blocks, ref.uid)
        self.structure_dock.highlight_assoc(ref.uid)
        vp.update()
        self.statusBar().showMessage(
            f"Ассоциативное отверстие: {ref.source_face} → {getattr(sel, 'name', '')}",
            4000,
        )

    def open_catalog_browser(self):
        """Открывает окно библиотеки материалов и крепежа."""
        from ui.catalog_browser import CatalogBrowserDialog

        vp = self.workspace.current_viewport()
        sel = vp.get_selected_panel() if vp else None
        target_name = sel.name if isinstance(sel, Panel) else ""

        ctx = getattr(self, "app_context", None)
        catalog = ctx.catalog if ctx is not None else None
        dlg = CatalogBrowserDialog(self, target_panel_name=target_name, catalog=catalog)
        dlg.material_assign_requested.connect(
            lambda mid: self._assign_material_from_catalog(mid, dlg)
        )
        dlg.edge_assign_requested.connect(
            lambda eid, side: self._assign_edge_from_catalog(eid, side, dlg)
        )
        dlg.exec()
        if hasattr(self, "_refresh_active_material_button"):
            self._refresh_active_material_button()
        if vp is not None and hasattr(vp, "invalidate_texture_cache"):
            vp.invalidate_texture_cache(clear_loaded=False)

    def _assign_edge_from_catalog(self, edge_id: str, side: str = "all", dlg=None):
        """Наносит кромку из каталога на выделенную деталь (с Undo)."""
        from infra.catalog import CatalogService

        vp = self.workspace.current_viewport()
        if not vp:
            return
        sel = vp.get_selected_panel()
        if not isinstance(sel, Panel):
            QMessageBox.information(
                self, "Нанесение кромки",
                "Сначала выделите деталь в сцене.",
            )
            return

        ctx = getattr(self, "app_context", None)
        cat = ctx.catalog if ctx is not None else CatalogService.instance()
        edge = cat.get_edge(edge_id)
        if edge is None:
            QMessageBox.warning(self, "Нанесение кромки", "Кромка не найдена в каталоге.")
            return

        attr_name = "edges_all" if side == "all" else f"edge_{side}"
        old_val = dict(sel.edges) if side == "all" else sel.edges.get(side, "")
        cmd = EditPropertyCommand(sel, attr_name, old_val, edge_id)
        vp.undo_stack.push(cmd, execute=True)
        self.properties_dock.show_object_properties(sel)
        vp.update()

        side_names = {
            "all": "на все 4 стороны",
            "top": "на верхний торец",
            "bottom": "на нижний торец",
            "left": "на левый торец",
            "right": "на правый торец",
        }
        where = side_names.get(side, f"на сторону «{side}»")
        self.statusBar().showMessage(
            f"Кромка «{edge.display_name}» нанесена {where} детали «{sel.name}»", 5000
        )
        if dlg is not None and hasattr(dlg, "_update_assign_button"):
            dlg._target_panel_name = sel.name
            dlg._update_assign_button()

    def _assign_material_from_catalog(self, material_id: str, dlg=None):
        """Назначает материал из библиотеки на выделенную панель (с Undo)."""
        from infra.catalog import CatalogService

        vp = self.workspace.current_viewport()
        if not vp:
            return
        sel = vp.get_selected_panel()
        if not isinstance(sel, Panel):
            QMessageBox.information(
                self, "Назначение материала",
                "Сначала выделите панель в сцене.",
            )
            return

        ctx = getattr(self, "app_context", None)
        cat = ctx.catalog if ctx is not None else CatalogService.instance()
        mat = cat.get_material(material_id)
        if mat is None:
            QMessageBox.warning(self, "Назначение материала", "Материал не найден в каталоге.")
            return

        if getattr(sel, "material_id", None) == material_id:
            self.statusBar().showMessage(
                f"Панель «{sel.name}» уже с материалом «{mat.display_name}»", 4000
            )
            return

        old_display = sel.material
        cmd = EditPropertyCommand(sel, "material", old_display, material_id)
        vp.undo_stack.push(cmd, execute=True)
        self.properties_dock.show_object_properties(sel)
        vp.update()
        self.statusBar().showMessage(
            f"Материал «{mat.display_name}» назначен на «{sel.name}»", 5000
        )
        if dlg is not None and hasattr(dlg, "_update_assign_button"):
            dlg._target_panel_name = sel.name
            dlg._update_assign_button()

    # ── Модуль спецификаций и сборочных чертежей ─────────────────────────────

    def _ensure_docs_center(self) -> DocsCenterWindow:
        win = getattr(self, "_docs_center_window", None)
        if win is None:
            win = DocsCenterWindow(self, parent=self)
            self._docs_center_window = win
        return win

    def open_docs_center(self) -> None:
        """Открывает немодальное окно «Центр спецификаций и чертежей»."""
        self._ensure_docs_center().open_tab(0)

    def open_docs_quick_parts(self) -> None:
        """Открывает предпросмотр спецификации деталей (ОТК)."""
        self._ensure_docs_center().open_tab(1, preview_mode="parts")

    def open_docs_quick_assembly(self) -> None:
        """Открывает предпросмотр сборочных чертежей."""
        self._ensure_docs_center().open_tab(1, preview_mode="assembly")

    def open_docs_profile_settings(self) -> None:
        """Открывает вкладку настроек профилей документации."""
        self._ensure_docs_center().open_tab(2)
