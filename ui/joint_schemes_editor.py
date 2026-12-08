# -*- coding: utf-8 -*-
"""Логика дерева групп/схем, редактора правил и сохранения вкладки «Стыки»."""

from __future__ import annotations
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QInputDialog,
    QMenu,
    QMessageBox,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
)
from domain.joint_schemes import (
    DEFAULT_LENGTH_TABLE_ROWS,
    JointScheme,
    JointSchemeLibrary,
    LengthCountRule,
    compute_scheme_aux_positions_t,
    compute_scheme_main_positions_t,
    default_constructor_fastener_ref,
    save_joint_scheme_library,
    validate_joint_scheme,
)
from ui.icon_utils import render_svg_icon
from ui.theme import current_theme
from ui.joint_schemes_pickers import (
    FastenerPickerDialog,
    _KIND_GROUP,
    _KIND_SCHEME,
    _ROLE_ITEM_ID,
    _ROLE_ITEM_KIND,
    _collect_available_fasteners,
    _format_num,
    _library_snapshot,
)


class JointSchemesEditorMixin:
    """Миксин дерева групп/схем и редактора параметров для JointSchemesTab."""

    # ── Tree management ─────────────────────────────────────────────

    def _rebuild_tree(
        self,
        *,
        select_scheme_id: str | None = None,
        select_group_id: str | None = None,
    ) -> None:
        c = current_theme()
        folder_ic = render_svg_icon("action_folder.svg", c.text_dim, size=16)
        scheme_ic = render_svg_icon("struct_joint_scheme.svg", c.accent_soft, size=16)

        query = self._search_edit.text().strip().lower()
        matching_ids = (
            {s.id for s in self._library.find_schemes(query)} if query else None
        )

        self._tree.blockSignals(True)
        self._tree.clear()

        target_item: QTreeWidgetItem | None = None

        def _populate_group(parent_widget: QTreeWidget | QTreeWidgetItem, parent_gid: str | None) -> bool:
            nonlocal target_item
            added_any = False
            for grp in self._library.list_child_groups(parent_gid):
                g_item = QTreeWidgetItem([grp.name])
                g_item.setData(0, _ROLE_ITEM_KIND, _KIND_GROUP)
                g_item.setData(0, _ROLE_ITEM_ID, grp.id)
                g_item.setIcon(0, folder_ic)

                has_sub = _populate_group(g_item, grp.id)
                has_schemes = False
                for sch in self._library.list_schemes_in_group(grp.id):
                    if matching_ids is not None and sch.id not in matching_ids:
                        continue
                    s_item = QTreeWidgetItem([sch.name])
                    s_item.setData(0, _ROLE_ITEM_KIND, _KIND_SCHEME)
                    s_item.setData(0, _ROLE_ITEM_ID, sch.id)
                    s_item.setIcon(0, scheme_ic)
                    g_item.addChild(s_item)
                    has_schemes = True
                    if select_scheme_id and sch.id == select_scheme_id:
                        target_item = s_item

                group_matches_query = (
                    matching_ids is None
                    or has_sub
                    or has_schemes
                    or (query in grp.name.lower())
                )
                if not group_matches_query:
                    continue

                if isinstance(parent_widget, QTreeWidget):
                    parent_widget.addTopLevelItem(g_item)
                else:
                    parent_widget.addChild(g_item)
                g_item.setExpanded(True)
                added_any = True
                if select_group_id and grp.id == select_group_id and target_item is None:
                    target_item = g_item
            return added_any

        _populate_group(self._tree, None)

        if target_item is not None:
            self._tree.setCurrentItem(target_item)
        elif self._tree.topLevelItemCount() > 0:
            self._tree.setCurrentItem(self._tree.topLevelItem(0))

        self._tree.blockSignals(False)
        self._update_tree_buttons()

    def _current_tree_selection(self) -> tuple[str, str]:
        it = self._tree.currentItem()
        if it is None:
            return "", ""
        kind = str(it.data(0, _ROLE_ITEM_KIND) or "")
        item_id = str(it.data(0, _ROLE_ITEM_ID) or "")
        return kind, item_id

    def _target_group_id_for_creation(self) -> str:
        kind, item_id = self._current_tree_selection()
        if kind == _KIND_GROUP and self._library.get_group(item_id) is not None:
            return item_id
        if kind == _KIND_SCHEME:
            sch = self._library.get_scheme(item_id)
            if sch is not None and self._library.get_group(sch.group_id) is not None:
                return sch.group_id
        return self._library.groups[0].id

    def _update_tree_buttons(self) -> None:
        kind, item_id = self._current_tree_selection()
        has_scheme = kind == _KIND_SCHEME and self._library.get_scheme(item_id) is not None
        has_group = kind == _KIND_GROUP and self._library.get_group(item_id) is not None
        self.btn_dup_scheme.setEnabled(has_scheme)
        self.btn_rename.setEnabled(has_scheme or has_group)
        if has_group:
            # Нельзя удалить единственную оставшуюся группу
            can_del_grp = len(self._library.groups) > 1
            self.btn_delete.setEnabled(can_del_grp)
        else:
            self.btn_delete.setEnabled(has_scheme)

    def _on_search_changed(self, _text: str) -> None:
        self._rebuild_tree(select_scheme_id=self._current_scheme_id)

    def _on_tree_current_changed(
        self,
        current: QTreeWidgetItem | None,
        _previous: QTreeWidgetItem | None,
    ) -> None:
        self._update_tree_buttons()
        if current is None:
            self._load_scheme_into_editor(None)
            return
        kind = str(current.data(0, _ROLE_ITEM_KIND) or "")
        item_id = str(current.data(0, _ROLE_ITEM_ID) or "")
        if kind == _KIND_SCHEME:
            sch = self._library.get_scheme(item_id)
            if sch is not None:
                self._current_scheme_id = sch.id
                self._library.selected_scheme_id = sch.id
                self._last_error = ""
                self._load_scheme_into_editor(sch)
                return
        # Если кликнули по группе — оставляем редактор неактивным до выбора схемы
        self._load_scheme_into_editor(None)

    def _on_tree_item_double_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        if item is None:
            return
        kind = str(item.data(0, _ROLE_ITEM_KIND) or "")
        item_id = str(item.data(0, _ROLE_ITEM_ID) or "")
        if kind == _KIND_SCHEME:
            sch = self._library.get_scheme(item_id)
            if sch is not None:
                self.scheme_activated.emit(sch.clone())

    def _show_tree_context_menu(self, pos) -> None:
        item = self._tree.itemAt(pos)
        if item is not None:
            self._tree.setCurrentItem(item)
        kind, item_id = self._current_tree_selection()

        menu = QMenu(self)
        if kind == _KIND_GROUP:
            act_new_sch = menu.addAction("Новая схема в группе")
            act_new_sub = menu.addAction("Новая подгруппа")
            menu.addSeparator()
            act_ren = menu.addAction("Переименовать группу")
            act_del = menu.addAction("Удалить группу")
            act_del.setEnabled(len(self._library.groups) > 1)
            chosen = menu.exec(self._tree.viewport().mapToGlobal(pos))
            if chosen == act_new_sch:
                self._add_scheme()
            elif chosen == act_new_sub:
                self._add_group(as_subgroup=True)
            elif chosen == act_ren:
                self._rename_selected_item()
            elif chosen == act_del:
                self._delete_selected_item()
        elif kind == _KIND_SCHEME:
            act_dup = menu.addAction("Дублировать схему")
            act_move = menu.addAction("Переместить в группу…")
            act_ren = menu.addAction("Переименовать схему")
            menu.addSeparator()
            act_del = menu.addAction("Удалить схему")
            chosen = menu.exec(self._tree.viewport().mapToGlobal(pos))
            if chosen == act_dup:
                self._duplicate_current_scheme()
            elif chosen == act_move:
                self._move_scheme_dialog(item_id)
            elif chosen == act_ren:
                self._rename_selected_item()
            elif chosen == act_del:
                self._delete_selected_item()
        else:
            act_new_grp = menu.addAction("Новая группа")
            act_new_sch = menu.addAction("Новая схема")
            chosen = menu.exec(self._tree.viewport().mapToGlobal(pos))
            if chosen == act_new_grp:
                self._add_group(as_subgroup=False)
            elif chosen == act_new_sch:
                self._add_scheme()

    # ── CRUD actions ────────────────────────────────────────────────

    def _add_group(self, *, as_subgroup: bool) -> None:
        parent_id: str | None = None
        if as_subgroup:
            parent_id = self._target_group_id_for_creation()
        title = "Новая подгруппа" if as_subgroup else "Новая группа"
        name, ok = QInputDialog.getText(self, title, "Наименование группы:")
        clean = str(name or "").strip()
        if not ok or not clean:
            return
        grp = self._library.add_group(clean, parent_id=parent_id)
        self._rebuild_tree(select_group_id=grp.id)
        self._emit_dirty_state()

    def _add_scheme(self) -> None:
        gid = self._target_group_id_for_creation()
        # По умолчанию берём основную фурнитуру из конструктора (или конфирмат 7×50)
        avail = _collect_available_fasteners(
            self._get_constructor_fasteners() if self._get_constructor_fasteners else None
        )
        default_main = (
            avail[0][1].clone()
            if avail
            else default_constructor_fastener_ref()
        )
        rules = [
            LengthCountRule(700.0, 2),
            LengthCountRule(1400.0, 3),
            LengthCountRule(2100.0, 4),
            LengthCountRule(2800.0, 5),
            LengthCountRule(80.0, 1),
        ]
        while len(rules) < DEFAULT_LENGTH_TABLE_ROWS:
            rules.append(LengthCountRule(0.0, 0))
        new_sch = self._library.add_scheme(
            JointScheme(
                group_id=gid,
                name="Новая схема стыка",
                main_fastener=default_main,
                aux_fastener=None,
                scheme_type="symmetric",
                edge_offset_mm=50.0,
                fix_edge_offset=True,
                aux_offset_mm=32.0,
                min_joint_length_mm=20.0,
                min_joint_width_mm=0.0,
                length_rules=rules,
            )
        )
        self._current_scheme_id = new_sch.id
        self._last_error = ""
        self._rebuild_tree(select_scheme_id=new_sch.id)
        self._load_scheme_into_editor(new_sch)
        self.edit_name.setFocus()
        self.edit_name.selectAll()
        self._emit_dirty_state()

    def _duplicate_current_scheme(self) -> None:
        kind, item_id = self._current_tree_selection()
        if kind != _KIND_SCHEME:
            return
        dup = self._library.duplicate_scheme(item_id)
        if dup is None:
            return
        self._current_scheme_id = dup.id
        self._last_error = ""
        self._rebuild_tree(select_scheme_id=dup.id)
        self._load_scheme_into_editor(dup)
        self._emit_dirty_state()

    def _rename_selected_item(self) -> None:
        kind, item_id = self._current_tree_selection()
        if kind == _KIND_GROUP:
            grp = self._library.get_group(item_id)
            if grp is None:
                return
            name, ok = QInputDialog.getText(
                self, "Переименовать группу", "Наименование группы:", text=grp.name
            )
            clean = str(name or "").strip()
            if ok and clean:
                self._library.rename_group(grp.id, clean)
                self._rebuild_tree(select_group_id=grp.id)
                self._emit_dirty_state()
        elif kind == _KIND_SCHEME:
            sch = self._library.get_scheme(item_id)
            if sch is None:
                return
            name, ok = QInputDialog.getText(
                self, "Переименовать схему", "Наименование схемы:", text=sch.name
            )
            clean = str(name or "").strip()
            if ok and clean:
                sch.name = clean
                self._rebuild_tree(select_scheme_id=sch.id)
                self._load_scheme_into_editor(sch)
                self._emit_dirty_state()

    def _move_scheme_dialog(self, scheme_id: str) -> None:
        sch = self._library.get_scheme(scheme_id)
        if sch is None or not self._library.groups:
            return
        labels = [g.name for g in self._library.groups]
        cur_idx = next((i for i, g in enumerate(self._library.groups) if g.id == sch.group_id), 0)
        chosen_name, ok = QInputDialog.getItem(
            self, "Переместить схему", "Выберите целевую группу:", labels, cur_idx, False
        )
        if not ok:
            return
        for grp in self._library.groups:
            if grp.name == chosen_name:
                self._library.move_scheme(sch.id, grp.id)
                self._rebuild_tree(select_scheme_id=sch.id)
                self._emit_dirty_state()
                return

    def _delete_selected_item(self) -> None:
        kind, item_id = self._current_tree_selection()
        if kind == _KIND_SCHEME:
            sch = self._library.get_scheme(item_id)
            if sch is None:
                return
            ans = QMessageBox.question(
                self,
                "Удалить схему стыка",
                f"Удалить схему «{sch.name}»?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
            if self._library.delete_scheme(sch.id):
                self._current_scheme_id = self._library.selected_scheme_id
                self._rebuild_tree(select_scheme_id=self._current_scheme_id)
                self._load_scheme_into_editor(self.selected_scheme())
                self._emit_dirty_state()
        elif kind == _KIND_GROUP:
            grp = self._library.get_group(item_id)
            if grp is None or len(self._library.groups) <= 1:
                return
            ans = QMessageBox.question(
                self,
                "Удалить группу схем",
                f"Удалить группу «{grp.name}» вместе с подгруппами и схемами?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
            if self._library.delete_group(grp.id):
                self._current_scheme_id = self._library.selected_scheme_id
                self._rebuild_tree(select_scheme_id=self._current_scheme_id)
                self._load_scheme_into_editor(self.selected_scheme())
                self._emit_dirty_state()

    # ── Editor binding ──────────────────────────────────────────────

    def _active_scheme_mut(self) -> JointScheme | None:
        kind, item_id = self._current_tree_selection()
        if kind == _KIND_SCHEME:
            return self._library.get_scheme(item_id)
        return None

    def _load_scheme_into_editor(self, scheme: JointScheme | None) -> None:
        self._syncing_editor = True
        try:
            enabled = scheme is not None
            self._editor_container.setEnabled(enabled)
            if scheme is None:
                self.edit_name.setText("")
                self.edit_main_fastener.setText("")
                self.edit_aux_fastener.setText("(отсутствует)")
                self._aux_settings_box.setVisible(False)
                self.rules_table.blockSignals(True)
                self.rules_table.setRowCount(DEFAULT_LENGTH_TABLE_ROWS)
                for r in range(DEFAULT_LENGTH_TABLE_ROWS):
                    self.rules_table.setItem(r, 0, QTableWidgetItem("0"))
                    self.rules_table.setItem(r, 1, QTableWidgetItem("0"))
                self.rules_table.blockSignals(False)
                self._update_status_line()
                return

            self.edit_name.setText(scheme.name)
            self.edit_main_fastener.setText(scheme.main_fastener.display_label())
            self.chk_save_model.setChecked(scheme.save_model_in_scheme)

            has_aux = scheme.has_aux_fastener() and scheme.aux_fastener is not None
            self.edit_aux_fastener.setText(
                scheme.aux_fastener.display_label() if has_aux and scheme.aux_fastener else "(отсутствует)"
            )
            self.btn_clear_aux.setEnabled(has_aux)
            self._aux_settings_box.setVisible(has_aux)

            type_idx = self.combo_scheme_type.findData(scheme.scheme_type)
            self.combo_scheme_type.setCurrentIndex(type_idx if type_idx >= 0 else 0)

            self.chk_edge_percent.setChecked(scheme.edge_offset_percent)
            self._sync_edge_offset_units(scheme.edge_offset_percent)
            self.spin_edge_offset.setValue(float(scheme.edge_offset_mm))
            self.chk_fix_offset.setChecked(scheme.fix_edge_offset)
            self.spin_step_multiple.setValue(float(scheme.step_multiple_mm))

            self.spin_aux_offset.setValue(float(scheme.aux_offset_mm))
            self.chk_aux_sym_pair.setChecked(scheme.aux_symmetric_pair)

            self.spin_min_length.setValue(float(scheme.min_joint_length_mm))
            self.spin_min_width.setValue(float(scheme.min_joint_width_mm))

            padded = scheme.padded_length_rules(DEFAULT_LENGTH_TABLE_ROWS)
            self.rules_table.blockSignals(True)
            self.rules_table.setRowCount(len(padded))
            for r_idx, rule in enumerate(padded):
                it_len = QTableWidgetItem(_format_num(rule.max_length_mm))
                it_len.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                it_cnt = QTableWidgetItem(str(int(rule.count)))
                it_cnt.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.rules_table.setItem(r_idx, 0, it_len)
                self.rules_table.setItem(r_idx, 1, it_cnt)
            self.rules_table.blockSignals(False)
        finally:
            self._syncing_editor = False
        self._update_status_line()

    def _sync_edge_offset_units(self, is_percent: bool) -> None:
        if is_percent:
            self.spin_edge_offset.setRange(0.0, 49.9)
            self.spin_edge_offset.setSingleStep(1.0)
            self.spin_edge_offset.setSuffix(" %")
        else:
            self.spin_edge_offset.setRange(0.0, 2000.0)
            self.spin_edge_offset.setSingleStep(5.0)
            self.spin_edge_offset.setSuffix(" мм")

    def _on_edge_percent_toggled(self, checked: bool) -> None:
        if self._syncing_editor:
            return
        self._sync_edge_offset_units(checked)
        if checked and self.spin_edge_offset.value() >= 50.0:
            self.spin_edge_offset.setValue(10.0)
        self._on_editor_changed()

    def _on_editor_changed(self, *_args) -> None:
        if self._syncing_editor:
            return
        sch = self._active_scheme_mut()
        if sch is None:
            return
        self._last_error = ""
        new_name = self.edit_name.text().strip()
        if new_name:
            sch.name = new_name
            cur_item = self._tree.currentItem()
            if cur_item is not None and cur_item.data(0, _ROLE_ITEM_KIND) == _KIND_SCHEME:
                if cur_item.text(0) != new_name:
                    cur_item.setText(0, new_name)
        else:
            sch.name = ""

        sch.save_model_in_scheme = self.chk_save_model.isChecked()
        sch.scheme_type = str(self.combo_scheme_type.currentData() or "symmetric")
        sch.edge_offset_percent = self.chk_edge_percent.isChecked()
        sch.edge_offset_mm = float(self.spin_edge_offset.value())
        sch.fix_edge_offset = self.chk_fix_offset.isChecked()
        sch.step_multiple_mm = float(self.spin_step_multiple.value())
        sch.aux_offset_mm = float(self.spin_aux_offset.value())
        sch.aux_symmetric_pair = self.chk_aux_sym_pair.isChecked()
        sch.min_joint_length_mm = float(self.spin_min_length.value())
        sch.min_joint_width_mm = float(self.spin_min_width.value())

        self._emit_dirty_state()
        self._update_status_line()

    def _on_rules_table_changed(self, item: QTableWidgetItem) -> None:
        if self._syncing_editor or item is None:
            return
        sch = self._active_scheme_mut()
        if sch is None:
            return
        self._last_error = ""
        new_rules: list[LengthCountRule] = []
        self.rules_table.blockSignals(True)
        try:
            for r in range(self.rules_table.rowCount()):
                it_l = self.rules_table.item(r, 0)
                it_c = self.rules_table.item(r, 1)
                raw_l = (it_l.text() if it_l else "0").strip().replace(",", ".")
                raw_c = (it_c.text() if it_c else "0").strip().replace(",", ".")
                try:
                    l_val = max(0.0, float(raw_l or "0"))
                except ValueError:
                    l_val = 0.0
                try:
                    c_val = max(0, int(round(float(raw_c or "0"))))
                except ValueError:
                    c_val = 0
                if it_l is None:
                    it_l = QTableWidgetItem()
                    self.rules_table.setItem(r, 0, it_l)
                if it_c is None:
                    it_c = QTableWidgetItem()
                    self.rules_table.setItem(r, 1, it_c)
                it_l.setText(_format_num(l_val))
                it_l.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                it_c.setText(str(c_val))
                it_c.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                new_rules.append(LengthCountRule(l_val, c_val))
        finally:
            self.rules_table.blockSignals(False)

        sch.length_rules = new_rules
        self._emit_dirty_state()
        self._update_status_line()

    def _add_rule_row(self) -> None:
        sch = self._active_scheme_mut()
        if sch is None:
            return
        r = self.rules_table.rowCount()
        self.rules_table.blockSignals(True)
        self.rules_table.insertRow(r)
        it_l = QTableWidgetItem("0")
        it_l.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        it_c = QTableWidgetItem("0")
        it_c.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.rules_table.setItem(r, 0, it_l)
        self.rules_table.setItem(r, 1, it_c)
        self.rules_table.blockSignals(False)
        sch.length_rules.append(LengthCountRule(0.0, 0))
        self.rules_table.setCurrentCell(r, 0)
        self._emit_dirty_state()

    def _pick_main_fastener(self) -> None:
        sch = self._active_scheme_mut()
        if sch is None:
            return
        ctor_rows = self._get_constructor_fasteners() if self._get_constructor_fasteners else None
        dlg = FastenerPickerDialog(
            self,
            title="Выбор основной фурнитуры",
            constructor_fasteners=ctor_rows,
            current_ref=sch.main_fastener,
        )
        if not dlg.exec():
            return
        picked = dlg.selected_fastener_ref()
        if picked is None:
            return
        sch.main_fastener = picked
        self.edit_main_fastener.setText(sch.main_fastener.display_label())
        self._last_error = ""
        self._emit_dirty_state()
        self._update_status_line()

    def _pick_aux_fastener(self) -> None:
        sch = self._active_scheme_mut()
        if sch is None:
            return
        ctor_rows = self._get_constructor_fasteners() if self._get_constructor_fasteners else None
        dlg = FastenerPickerDialog(
            self,
            title="Выбор дополнительной фурнитуры",
            constructor_fasteners=ctor_rows,
            current_ref=sch.aux_fastener,
        )
        if not dlg.exec():
            return
        picked = dlg.selected_fastener_ref()
        if picked is None:
            return
        sch.aux_fastener = picked
        self.edit_aux_fastener.setText(sch.aux_fastener.display_label())
        self.btn_clear_aux.setEnabled(True)
        self._aux_settings_box.setVisible(True)
        self._last_error = ""
        self._emit_dirty_state()
        self._update_status_line()

    def _clear_aux_fastener(self) -> None:
        sch = self._active_scheme_mut()
        if sch is None:
            return
        sch.aux_fastener = None
        self.edit_aux_fastener.setText("(отсутствует)")
        self.btn_clear_aux.setEnabled(False)
        self._aux_settings_box.setVisible(False)
        self._last_error = ""
        self._emit_dirty_state()
        self._update_status_line()

    # ── Status, validation, persistence & public API ────────────────

    def _format_live_preview(self, sch: JointScheme) -> str:
        """Краткий расчёт числа крепежа на типовых длинах стыка 500 и 1000 мм."""
        samples: list[str] = []
        main_d = sch.main_fastener.effective_diameter(fallback=7.0)
        aux_d = (
            sch.aux_fastener.effective_diameter(fallback=8.0)
            if sch.has_aux_fastener() and sch.aux_fastener is not None
            else 8.0
        )
        for length in (500.0, 1000.0):
            main_ts = compute_scheme_main_positions_t(
                0.0, length, sch, main_diameter_mm=main_d
            )
            aux_ts = (
                compute_scheme_aux_positions_t(
                    0.0, length, main_ts, sch, main_diameter_mm=main_d, aux_diameter_mm=aux_d
                )
                if sch.has_aux_fastener()
                else []
            )
            if aux_ts:
                samples.append(f"{int(length)} мм: {len(main_ts)} осн. + {len(aux_ts)} доп.")
            else:
                samples.append(f"{int(length)} мм: {len(main_ts)} осн.")
        return "Расчёт · " + " · ".join(samples)

    def _update_status_line(self) -> None:
        c = current_theme()
        if self._last_error:
            self.status_label.setText(self._last_error)
            self.status_label.setStyleSheet(f"color: {c.error}; font-size: 11px;")
            return
        sch = self._active_scheme_mut()
        if sch is None:
            self.status_label.setText(
                "Выберите схему стыка в дереве слева или создайте новую кнопкой «Схема»."
            )
            self.status_label.setStyleSheet(f"color: {c.text_dim}; font-size: 11px;")
            return
        errs = validate_joint_scheme(sch)
        if errs:
            self.status_label.setText(errs[0])
            self.status_label.setStyleSheet(f"color: {c.error}; font-size: 11px;")
            return
        prefix = "Не сохранено (*) · " if self.is_dirty() else ""
        self.status_label.setText(prefix + self._format_live_preview(sch))
        color = c.warning if self.is_dirty() else c.text_dim
        self.status_label.setStyleSheet(f"color: {color}; font-size: 11px;")

    def is_dirty(self) -> bool:
        return _library_snapshot(self._library) != self._saved_snapshot

    def _emit_dirty_state(self) -> None:
        dirty = self.is_dirty()
        self.btn_save.setEnabled(dirty)
        self.btn_save.setText("Сохранить *" if dirty else "Сохранить")
        self.dirty_changed.emit(dirty)

    def save_library(self) -> bool:
        """Сохраняет библиотеку схем стыков на диск и сбрасывает флаг изменений."""
        if self._current_scheme_id and self._library.get_scheme(self._current_scheme_id) is not None:
            self._library.selected_scheme_id = self._current_scheme_id
        save_joint_scheme_library(self._library)
        self._saved_snapshot = _library_snapshot(self._library)
        self._last_error = ""
        self._emit_dirty_state()
        self._update_status_line()
        return True

    def selected_scheme(self) -> JointScheme | None:
        """Возвращает выбранную схему стыка (копию) или ``None``, если выбрана только группа."""
        sch = self._active_scheme_mut()
        if sch is not None:
            return sch.clone()
        return None

    def validate_for_accept(self) -> tuple[bool, str]:
        """Проверяет, можно ли применить текущую выбранную схему по кнопке OK."""
        sch = self._active_scheme_mut()
        if sch is None:
            self._last_error = "Выберите схему стыка в дереве слева (а не группу)."
            self._update_status_line()
            return False, self._last_error
        errs = validate_joint_scheme(sch)
        if errs:
            self._last_error = errs[0]
            self._update_status_line()
            return False, self._last_error
        self._last_error = ""
        self._update_status_line()
        return True, ""

    def library(self) -> JointSchemeLibrary:
        """Возвращает копию текущей библиотеки схем стыков."""
        return self._library.clone()
