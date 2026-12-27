"""Действия каталога: CRUD материалов/кромок, дерево групп, тема и назначение на деталь."""

from __future__ import annotations
from PyQt6.QtWidgets import (
    QDialog,
    QInputDialog,
    QMenu,
    QMessageBox,
    QTreeWidgetItem,
)
from PyQt6.QtCore import (
    Qt,
    QSize,
)
from PyQt6.QtGui import QAction
from infra.logging_setup import get_logger
from ui.bazis_import_dialog import BazisXmlImportDialog
from ui.icon_utils import render_svg_icon
from ui.theme import current_theme

_log = get_logger("catalog_ui")


class CatalogBrowserActionsMixin:
    """Миксин CRUD-операций, групп и назначения материалов/кромок для CatalogBrowserDialog."""

    # ── Назначение материала на панель ────────────────────────

    def _selected_material_id(self) -> str:
        """id выбранного материала на вкладке Материалы (или пустая строка)."""
        if self.tabs.currentIndex() != 0:
            return ""
        items = self.mat_table.selectedItems()
        if not items:
            return ""
        mid = self.mat_table.item(items[0].row(), 0).data(Qt.ItemDataRole.UserRole)
        return mid or ""

    def _selected_edge_id(self) -> str:
        """id выбранной кромки на вкладке Кромка (или пустая строка)."""
        if self.tabs.currentIndex() != 1:
            return ""
        items = self.edge_table.selectedItems()
        if not items:
            return ""
        eid = self.edge_table.item(items[0].row(), 0).data(Qt.ItemDataRole.UserRole)
        return eid or ""

    def _update_assign_button(self) -> None:
        idx = self.tabs.currentIndex()
        fav_group = getattr(self, "_favorite_group_name", "")
        if fav_group:
            if idx == 0:
                mid = self._selected_material_id()
                self.assign_btn.setEnabled(bool(mid))
                self.assign_btn.setText(f"+ Добавить в «{fav_group}»")
                self.assign_btn.setToolTip("Двойной клик по материалу добавляет его в группу избранного")
            else:
                self.assign_btn.setEnabled(False)
                self.assign_btn.setText("Перейдите на вкладку «Материалы»")
                self.assign_btn.setToolTip("В группы избранного добавляются листовые/площадные материалы")
            return
        has_target = bool(self._target_panel_name)
        if idx == 0:
            mid = self._selected_material_id()
            self.assign_btn.setEnabled(bool(mid) and has_target)
            if not has_target:
                self.assign_btn.setText("Назначить материал на выделенную деталь")
                self.assign_btn.setToolTip("Сначала выделите деталь в сцене")
            elif mid:
                name = mid
                if self._catalog:
                    m = self._catalog.get_material(mid)
                    if m:
                        name = m.display_name
                self.assign_btn.setText(f"Назначить «{name}» → {self._target_panel_name}")
                self.assign_btn.setToolTip(f"Применить материал к панели «{self._target_panel_name}»")
            else:
                self.assign_btn.setText("Назначить материал на деталь")
                self.assign_btn.setToolTip("Выберите материал в таблице")
        elif idx == 1:
            eid = self._selected_edge_id()
            self.assign_btn.setEnabled(bool(eid) and has_target)
            if not has_target:
                self.assign_btn.setText("Нанести кромку на выделенную деталь")
                self.assign_btn.setToolTip("Сначала выделите деталь в сцене")
            elif eid:
                name = eid
                if self._catalog:
                    e = self._catalog.get_edge(eid)
                    if e:
                        name = e.display_name
                self.assign_btn.setText(f"Нанести «{name}» на 4 стороны → {self._target_panel_name}")
                self.assign_btn.setToolTip(f"Облицевать 4 торца детали «{self._target_panel_name}»")
            else:
                self.assign_btn.setText("Нанести кромку на деталь")
                self.assign_btn.setToolTip("Выберите кромку в таблице")
        else:
            self.assign_btn.setEnabled(False)
            self.assign_btn.setText("Справочник крепежа (установка: Ctrl+H на стыке)")
            self.assign_btn.setToolTip("Для расстановки крепежа используйте инструмент на стыке двух деталей")

    def _on_tab_changed(self, _index: int) -> None:
        self._update_assign_button()
        self._update_material_action_buttons()
        self._update_edge_action_buttons()

    def _on_assign_clicked(self) -> None:
        idx = self.tabs.currentIndex()
        if getattr(self, "_favorite_group_name", ""):
            if idx == 0:
                mid = self._selected_material_id()
                if mid:
                    self.favorite_material_picked.emit(mid)
            return
        if idx == 0:
            mid = self._selected_material_id()
            if not mid:
                return
            self.material_assign_requested.emit(mid)
        elif idx == 1:
            eid = self._selected_edge_id()
            if not eid:
                return
            self.edge_assign_requested.emit(eid, "all")

    def _on_material_double_clicked(self, _index) -> None:
        """Двойной клик по материалу — то же, что кнопка «Назначить»."""
        if self.assign_btn.isEnabled() and self.tabs.currentIndex() == 0:
            self._on_assign_clicked()

    def _on_edge_double_clicked(self, _index) -> None:
        """Двойной клик по кромке — облицовка всех 4 сторон."""
        if self.assign_btn.isEnabled() and self.tabs.currentIndex() == 1:
            self._on_assign_clicked()

    def _update_edge_action_buttons(self) -> None:
        """Активность кнопок Изменить / Удалить и Назначить для кромки."""
        eid = self._selected_edge_id()
        has = bool(eid)
        if hasattr(self, "edit_edge_btn"):
            self.edit_edge_btn.setEnabled(has)
        if hasattr(self, "del_edge_btn"):
            self.del_edge_btn.setEnabled(has)
        has_target = bool(self._target_panel_name)
        can_assign = has and has_target
        if hasattr(self, "btn_edge_all"):
            self.btn_edge_all.setEnabled(can_assign)
            if can_assign:
                self.btn_edge_all.setText(f"На все 4 стороны → {self._target_panel_name}")
            else:
                self.btn_edge_all.setText("На все 4 стороны")
        if hasattr(self, "btn_edge_side"):
            self.btn_edge_side.setEnabled(can_assign)

    def _save_edge_to_catalog(self, edge) -> bool:
        """Insert или update кромки в базе SQLite."""
        if not self._catalog:
            return False
        try:
            existing = self._catalog.get_edge(edge.id)
            if existing is not None:
                self._catalog.update_edge(edge)
            else:
                self._catalog.insert_edge(edge)
            self._catalog.commit()
            return True
        except Exception as e:
            _log.exception("Не удалось сохранить кромку %s", edge.id)
            QMessageBox.critical(self, "Кромка", f"Не удалось сохранить:\n{e}")
            return False

    def _select_edge_row(self, edge_id: str) -> None:
        for row in range(self.edge_table.rowCount()):
            item = self.edge_table.item(row, 0)
            if item and item.data(Qt.ItemDataRole.UserRole) == edge_id:
                self.edge_table.selectRow(row)
                self.edge_table.scrollToItem(item)
                break

    def _on_add_edge(self) -> None:
        """Создание новой кромки в БД."""
        from ui.edge_dialog import EdgeBandEditDialog

        dlg = EdgeBandEditDialog(self)
        if not dlg.exec():
            return
        edge = dlg.get_edge_band()
        if edge is None:
            return
        if not self._save_edge_to_catalog(edge):
            return
        self._reload_edges()
        self._refresh_stats()
        self._select_edge_row(edge.id)
        QMessageBox.information(
            self, "Кромка",
            f"Кромка «{edge.display_name}» сохранена в каталог.",
        )

    def _on_edit_edge(self) -> None:
        """Редактирование кромки."""
        from ui.edge_dialog import EdgeBandEditDialog

        eid = self._selected_edge_id()
        if not eid or not self._catalog:
            return
        existing = self._catalog.get_edge(eid)
        if existing is None:
            QMessageBox.warning(self, "Кромка", "Кромка не найдена в каталоге.")
            return

        dlg = EdgeBandEditDialog(self, edge=existing)
        if not dlg.exec():
            return
        edge = dlg.get_edge_band()
        if edge is None:
            return
        if not self._save_edge_to_catalog(edge):
            return
        self._reload_edges()
        self._refresh_stats()
        self._select_edge_row(edge.id)
        QMessageBox.information(
            self, "Кромка",
            f"Кромка «{edge.display_name}» обновлена в каталоге.",
        )

    def _on_delete_edge(self) -> None:
        """Удаление кромки с подтверждением."""
        eid = self._selected_edge_id()
        if not eid or not self._catalog:
            return
        e = self._catalog.get_edge(eid)
        if e is None:
            return

        if e.is_builtin:
            text = (
                f"«{e.display_name}» — встроенная кромка.\n\n"
                "Удалить её из локального каталога?\n"
                "(При сбросе БД она может быть повторно инициализирована.)"
            )
        else:
            text = f"Удалить кромку «{e.display_name}» из каталога?"

        reply = QMessageBox.question(
            self, "Удаление кромки",
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        try:
            ok = self._catalog.delete_edge(eid)
            self._catalog.commit()
            if not ok:
                QMessageBox.warning(self, "Кромка", "Запись не найдена.")
                return
        except Exception as ex:
            _log.exception("Не удалось удалить кромку")
            QMessageBox.critical(self, "Кромка", f"Не удалось удалить:\n{ex}")
            return

        self._reload_edges()
        self._refresh_stats()
        self._clear_form(self.edge_detail_form)
        self._update_edge_action_buttons()
        self._update_assign_button()
        QMessageBox.information(
            self, "Кромка",
            f"Кромка «{e.display_name}» удалена.",
        )

    def _on_assign_edge_all(self) -> None:
        """Назначение выбранной кромки на все 4 стороны."""
        eid = self._selected_edge_id()
        if not eid:
            return
        self.edge_assign_requested.emit(eid, "all")

    def _on_assign_edge_side(self) -> None:
        """Назначение кромки на выбранный торец."""
        eid = self._selected_edge_id()
        if not eid:
            return
        side = self.edge_side_combo.currentData() or "top"
        self.edge_assign_requested.emit(eid, side)

    def _update_material_action_buttons(self) -> None:
        """Активность кнопок Изменить / Удалить по выбранной строке."""
        mid = self._selected_material_id()
        has = bool(mid)
        self.edit_mat_btn.setEnabled(has)
        self.del_mat_btn.setEnabled(has)
        if has and self._catalog:
            m = self._catalog.get_material(mid)
            if m and m.is_builtin:
                self.del_mat_btn.setToolTip(
                    "Встроенный материал: удаление с подтверждением "
                    "(при следующем сбросе БД он может появиться снова из seed)"
                )
            else:
                self.del_mat_btn.setToolTip("Удалить выбранный материал из каталога")

    def _save_material_to_catalog(self, mat) -> bool:
        """Insert или update + commit. True при успехе."""
        if not self._catalog:
            return False
        try:
            existing = self._catalog.get_material(mat.id)
            if existing is not None:
                self._catalog.update_material(mat)
            else:
                self._catalog.insert_material(mat)
            self._catalog.commit()
            # cache updated by service
            return True
        except Exception as e:
            _log.exception("Не удалось сохранить материал %s", mat.id)
            QMessageBox.critical(self, "Материал", f"Не удалось сохранить:\n{e}")
            return False

    def _select_material_row(self, material_id: str) -> None:
        for row in range(self.mat_table.rowCount()):
            item = self.mat_table.item(row, 0)
            if item and item.data(Qt.ItemDataRole.UserRole) == material_id:
                self.mat_table.selectRow(row)
                self.mat_table.scrollToItem(item)
                break

    # ══════════════════════════════════════════════════════════
    #  Дерево групп
    # ══════════════════════════════════════════════════════════

    def refresh_theme(self) -> None:
        c = current_theme()
        # Цвета только из темы: окно должно читаться и в light, и в dark
        self.stats_label.setStyleSheet(f"color: {c.text_dim}; font-size: 11px;")
        self.path_label.setStyleSheet(f"color: {c.text_dim}; font-size: 10px;")
        self._left_title.setStyleSheet(
            f"font-size: 13px; padding: 4px 6px; color: {c.text_title}; "
            f"background: {c.bg_alt}; border-radius: 4px;"
        )
        self.group_tree.setStyleSheet(
            f"QTreeWidget {{ font-size: 13px; border: 1px solid {c.border}; }}"
            "QTreeWidget::item { padding: 3px 4px; }"
            f"QTreeWidget::item:selected {{ background: {c.select_bg}; color: {c.select_fg}; }}"
        )
        icon_map = (
            ("add_mat_btn", "action_add.svg", c.text),
            ("edit_mat_btn", "action_edit.svg", c.text),
            ("del_mat_btn", "action_delete.svg", c.text),
            ("add_edge_btn", "action_add.svg", c.text),
            ("edit_edge_btn", "action_edit.svg", c.text),
            ("del_edge_btn", "action_delete.svg", c.text),
            ("btn_edge_all", "action_edge_all.svg", c.text),
        )
        for attr, fname, color in icon_map:
            btn = getattr(self, attr, None)
            if btn is not None and hasattr(btn, "setIcon"):
                ico = render_svg_icon(fname, color, 15)
                if ico is not None:
                    btn.setIcon(ico)
        if hasattr(self, "group_tree"):
            self.group_tree.setIconSize(QSize(16, 16))
            self._reload_group_tree()

    def _reload_group_tree(self) -> None:
        c = current_theme()
        self.group_tree.blockSignals(True)
        self.group_tree.clear()
        self.group_tree.setIconSize(QSize(16, 16))
        if not self._catalog:
            warn_item = QTreeWidgetItem(["Каталог недоступен"])
            warn_ico = render_svg_icon("status_warning.svg", c.warning, 16)
            if warn_ico is not None:
                warn_item.setIcon(0, warn_ico)
            self.group_tree.addTopLevelItem(warn_item)
            self.group_tree.blockSignals(False)
            return
        try:
            if hasattr(self._catalog, "ensure_default_groups"):
                self._catalog.ensure_default_groups()
            groups = self._catalog.list_groups()
        except Exception as e:
            _log.warning("Не удалось загрузить группы каталога: %s", e, exc_info=True)
            err_item = QTreeWidgetItem([f"Ошибка: {e}"])
            err_ico = render_svg_icon("status_warning.svg", c.warning, 16)
            if err_ico is not None:
                err_item.setIcon(0, err_ico)
            self.group_tree.addTopLevelItem(err_item)
            self.group_tree.blockSignals(False)
            return

        by_parent: dict = {}
        for g in groups:
            by_parent.setdefault(g.parent_id, []).append(g)

        mat_counts: dict[str, int] = {}
        edge_counts: dict[str, int] = {}
        fst_counts: dict[str, int] = {}
        try:
            for m in self._catalog.list_materials(active_only=True):
                if m.group_id:
                    mat_counts[m.group_id] = mat_counts.get(m.group_id, 0) + 1
            for e in self._catalog.list_edges(active_only=True):
                if getattr(e, "group_id", None):
                    edge_counts[e.group_id] = edge_counts.get(e.group_id, 0) + 1
            for f in self._catalog.list_fasteners(active_only=True):
                if getattr(f, "group_id", None):
                    fst_counts[f.group_id] = fst_counts.get(f.group_id, 0) + 1
        except Exception:
            _log.exception("Не удалось подсчитать позиции каталога по группам")

        def count_for(g) -> int:
            ids = self._catalog.descendant_group_ids(g.id)
            if g.scope == "edge":
                return sum(edge_counts.get(i, 0) for i in ids)
            if g.scope == "fastener":
                return sum(fst_counts.get(i, 0) for i in ids)
            if g.scope == "all":
                return (
                    sum(mat_counts.get(i, 0) for i in ids)
                    + sum(edge_counts.get(i, 0) for i in ids)
                    + sum(fst_counts.get(i, 0) for i in ids)
                )
            return sum(mat_counts.get(i, 0) for i in ids)

        scope_icons = {
            "material": render_svg_icon("action_material.svg", c.text, 16),
            "edge": render_svg_icon("action_edge.svg", c.text, 16),
            "fastener": render_svg_icon("struct_fastener.svg", c.accent, 16),
            "all": render_svg_icon("action_folder.svg", c.accent, 16),
        }
        default_folder_ico = render_svg_icon("action_folder.svg", c.text, 16)

        def add_children(parent_item, parent_id):
            for g in sorted(by_parent.get(parent_id, []), key=lambda x: (x.sort_order, x.name)):
                n = count_for(g)
                label = f"{g.name}" + (f"  ({n})" if n else "")
                item = QTreeWidgetItem([label])
                ico = scope_icons.get(g.scope, default_folder_ico)
                if ico is not None:
                    item.setIcon(0, ico)
                item.setData(0, Qt.ItemDataRole.UserRole, g.id)
                item.setData(0, Qt.ItemDataRole.UserRole + 1, g.scope)
                item.setToolTip(0, f"{g.name} · {g.scope}")
                if parent_item is None:
                    self.group_tree.addTopLevelItem(item)
                else:
                    parent_item.addChild(item)
                add_children(item, g.id)

        root = QTreeWidgetItem(["Все позиции"])
        root.setFlags(root.flags() & ~Qt.ItemFlag.ItemIsDragEnabled)
        lib_ico = render_svg_icon("action_library.svg", c.accent, 16)
        if lib_ico is not None:
            root.setIcon(0, lib_ico)
        root.setData(0, Qt.ItemDataRole.UserRole, None)
        root.setData(0, Qt.ItemDataRole.UserRole + 1, "all")
        self.group_tree.addTopLevelItem(root)
        add_children(None, None)
        if not groups:
            self.group_tree.addTopLevelItem(
                QTreeWidgetItem(["(групп нет — нажмите «+ Группа»)"])
            )
        self.group_tree.expandAll()
        root.setSelected(True)
        self.group_tree.blockSignals(False)

    def _selected_group(self):
        items = self.group_tree.selectedItems()
        if not items:
            return None, "all"
        gid = items[0].data(0, Qt.ItemDataRole.UserRole)
        scope = items[0].data(0, Qt.ItemDataRole.UserRole + 1) or "all"
        return gid, scope

    def _on_group_selected(self) -> None:
        gid, scope = self._selected_group()
        self._filter_scope = scope or "all"
        if gid is None:
            self._filter_group_ids = None
        else:
            self._filter_group_ids = (
                self._catalog.descendant_group_ids(gid) if self._catalog else [gid]
            )
        if scope == "material":
            self.tabs.setCurrentIndex(0)
        elif scope == "edge":
            self.tabs.setCurrentIndex(1)
        elif scope == "fastener":
            self.tabs.setCurrentIndex(2)
        self._reload_materials()
        self._reload_edges()
        self._reload_fasteners()
        self._update_group_action_buttons()

    def _update_group_action_buttons(self) -> None:
        gid, _ = self._selected_group()
        has = gid is not None
        self.btn_add_subgroup.setEnabled(has)
        self.btn_rename_group.setEnabled(has)
        self.btn_del_group.setEnabled(has)

    def _on_add_group(self, as_child: bool = False) -> None:
        if not self._catalog:
            return
        from infra.catalog.models import CatalogGroup
        import uuid

        parent_id = None
        scope = "material"
        if as_child:
            gid, scope = self._selected_group()
            if gid is None:
                QMessageBox.information(self, "Группа", "Выберите родительскую группу.")
                return
            parent_id = gid
            parent = self._catalog.get_group(gid)
            if parent:
                scope = parent.scope

        name, ok = QInputDialog.getText(
            self, "Новая группа",
            "Название группы:" if not as_child else "Название подгруппы:",
        )
        if not ok or not name.strip():
            return

        if not as_child:
            scopes = [
                ("Листовые материалы", "material"),
                ("Кромочные материалы", "edge"),
                ("Фурнитура", "fastener"),
                ("Смешанная", "all"),
            ]
            labels = [s[0] for s in scopes]
            label, ok2 = QInputDialog.getItem(
                self, "Тип группы", "Раздел:", labels, 0, False
            )
            if not ok2:
                return
            scope = dict(scopes).get(label, "all")

        new_id = f"grp_{uuid.uuid4().hex[:10]}"
        siblings = [g for g in self._catalog.list_groups() if g.parent_id == parent_id]
        sort_order = max((g.sort_order for g in siblings), default=0) + 10
        g = CatalogGroup(
            id=new_id, name=name.strip(), parent_id=parent_id,
            sort_order=sort_order, scope=scope, is_builtin=False,
        )
        try:
            self._catalog.insert_group(g)
        except Exception as e:
            _log.exception("Не удалось создать группу каталога")
            QMessageBox.critical(self, "Группа", f"Не удалось создать:\n{e}")
            return
        self._reload_group_tree()
        self._refresh_stats()

    def _on_rename_group(self) -> None:
        if not self._catalog:
            return
        gid, _ = self._selected_group()
        if not gid:
            return
        g = self._catalog.get_group(gid)
        if not g:
            return
        name, ok = QInputDialog.getText(
            self, "Переименовать", "Новое название:", text=g.name
        )
        if not ok or not name.strip() or name.strip() == g.name:
            return
        g.name = name.strip()
        try:
            self._catalog.update_group(g)
        except Exception as e:
            _log.exception("Не удалось переименовать группу каталога")
            QMessageBox.critical(self, "Группа", f"Не удалось переименовать:\n{e}")
            return
        self._reload_group_tree()

    def _on_delete_group(self) -> None:
        if not self._catalog:
            return
        gid, _ = self._selected_group()
        if not gid:
            return
        g = self._catalog.get_group(gid)
        if not g:
            return
        reply = QMessageBox.question(
            self, "Удаление группы",
            f"Удалить группу «{g.name}» и все её подгруппы?\n"
            "Элементы каталога останутся без привязки к группе.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            self._catalog.delete_group(gid)
        except Exception as e:
            _log.exception("Не удалось удалить группу каталога %s", gid)
            QMessageBox.critical(self, "Группа", f"Не удалось удалить:\n{e}")
            return
        self._filter_group_ids = None
        self._filter_scope = "all"
        self._reload_group_tree()
        self._reload_all()
        self._refresh_stats()

    def _on_group_context_menu(self, pos) -> None:
        menu = QMenu(self)
        act_add = QAction("Добавить группу", self)
        act_add.triggered.connect(lambda: self._on_add_group(as_child=False))
        menu.addAction(act_add)
        act_sub = QAction("Добавить подгруппу", self)
        act_sub.triggered.connect(lambda: self._on_add_group(as_child=True))
        menu.addAction(act_sub)
        menu.addSeparator()
        act_move = QAction("Переместить в группу…", self)
        act_move.triggered.connect(self._on_move_group_dialog)
        menu.addAction(act_move)

        scope_menu = menu.addMenu("Назначить тип группы")
        for label, sc in (
            ("Листовые материалы", "material"),
            ("Кромочные материалы", "edge"),
            ("Фурнитура", "fastener"),
            ("Смешанная (Импорт / общая)", "all"),
        ):
            act_sc = QAction(label, self)
            act_sc.triggered.connect(lambda _chk=False, s=sc: self._on_convert_group_scope(s))
            scope_menu.addAction(act_sc)

        menu.addSeparator()
        act_ren = QAction("Переименовать", self)
        act_ren.triggered.connect(self._on_rename_group)
        menu.addAction(act_ren)
        act_del = QAction("Удалить", self)
        act_del.triggered.connect(self._on_delete_group)
        menu.addAction(act_del)
        menu.exec(self.group_tree.viewport().mapToGlobal(pos))

    def _select_group_in_tree(self, group_id: str | None) -> None:
        """Восстанавливает выделение группы в дереве по её id."""
        if not hasattr(self, "group_tree"):
            return
        stack = [self.group_tree.topLevelItem(i) for i in range(self.group_tree.topLevelItemCount())]
        while stack:
            it = stack.pop(0)
            if it is None:
                continue
            if it.data(0, Qt.ItemDataRole.UserRole) == group_id:
                self.group_tree.setCurrentItem(it)
                return
            for j in range(it.childCount()):
                stack.append(it.child(j))

    def _on_move_group_to_parent(self, group_id: str, new_parent_id: object) -> None:
        """Переносит группу и её подгруппы в указанного родителя (или в корень)."""
        if not self._catalog:
            return
        target_parent = str(new_parent_id) if new_parent_id else None
        try:
            moved = self._catalog.move_group(group_id, target_parent)
        except ValueError as exc:
            QMessageBox.warning(self, "Перемещение группы", str(exc))
            return
        except Exception as exc:  # noqa: BLE001 — граница SQLite при перемещении группы
            _log.exception("Не удалось переместить группу %s → %s", group_id, target_parent)
            QMessageBox.critical(self, "Перемещение группы", f"Ошибка перемещения:\n{exc}")
            return
        if not moved:
            return
        self._reload_group_tree()
        self._select_group_in_tree(group_id)
        self._reload_all()
        self._refresh_stats()

    def _on_move_group_dialog(self) -> None:
        """Выбор целевого родителя для переноса выбранной группы через меню."""
        if not self._catalog:
            return
        gid, _ = self._selected_group()
        if not gid:
            return
        cur_group = self._catalog.get_group(gid)
        if cur_group is None:
            return

        excluded = set(self._catalog.descendant_group_ids(gid))
        all_groups = self._catalog.list_groups()
        by_parent: dict[str | None, list] = {}
        for g in all_groups:
            by_parent.setdefault(g.parent_id, []).append(g)

        choices: list[tuple[str, str | None]] = [("(Верхний уровень)", None)]

        def _collect(pid: str | None, depth: int) -> None:
            for g in sorted(by_parent.get(pid, []), key=lambda x: (x.sort_order, x.name)):
                if g.id in excluded:
                    continue
                if g.scope == "all" or cur_group.scope == "all" or g.scope == cur_group.scope:
                    indent = "  " * depth
                    choices.append((f"{indent}{g.name}", g.id))
                _collect(g.id, depth + 1)

        _collect(None, 0)
        labels = [c[0] for c in choices]
        chosen_label, ok = QInputDialog.getItem(
            self,
            "Переместить группу",
            f"Переместить «{cur_group.name}» в:",
            labels,
            0,
            False,
        )
        if not ok:
            return
        idx = labels.index(chosen_label)
        self._on_move_group_to_parent(gid, choices[idx][1])

    def _on_convert_group_scope(self, new_scope: str) -> None:
        """Меняет тип выбранной группы и при необходимости переносит записи между таблицами."""
        if not self._catalog:
            return
        gid, _ = self._selected_group()
        if not gid:
            return
        g = self._catalog.get_group(gid)
        if g is None:
            return
        if new_scope in ("material", "edge") and g.scope != new_scope:
            ans = QMessageBox.question(
                self,
                "Назначить тип группы",
                f"Назначить группе «{g.name}» и её подгруппам тип «{new_scope}»?\n"
                "Материалы и кромки внутри этой ветки будут перенесены в соответствующий раздел каталога.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        try:
            moved_cnt = self._catalog.convert_group_scope(gid, new_scope)
        except Exception as exc:  # noqa: BLE001 — граница SQLite при смене типа группы
            _log.exception("Не удалось сменить тип группы %s на %s", gid, new_scope)
            QMessageBox.critical(self, "Тип группы", f"Ошибка смены типа:\n{exc}")
            return
        self._reload_group_tree()
        self._select_group_in_tree(gid)
        self._reload_all()
        self._refresh_stats()
        if moved_cnt > 0:
            QMessageBox.information(
                self,
                "Тип группы изменён",
                f"Тип группы «{g.name}» обновлён, перенесено позиций: {moved_cnt}.",
            )

    def _on_add_material(self) -> None:
        """Открывает форму создания материала и сохраняет в каталог."""
        from ui.material_dialog import MaterialEditDialog

        dlg = MaterialEditDialog(self)
        if not dlg.exec():
            return
        mat = dlg.get_material()
        if mat is None:
            return
        gid, scope = self._selected_group()
        if gid and scope in ("material", "all"):
            mat.group_id = gid
        if not self._save_material_to_catalog(mat):
            return
        self._reload_materials()
        self._reload_group_tree()
        self._refresh_stats()
        self._select_material_row(mat.id)
        QMessageBox.information(
            self, "Материал",
            f"Материал «{mat.display_name}» сохранён в каталог.",
        )

    def _on_edit_material(self) -> None:
        """Редактирование выбранного материала."""
        from ui.material_dialog import MaterialEditDialog

        mid = self._selected_material_id()
        if not mid or not self._catalog:
            return
        existing = self._catalog.get_material(mid)
        if existing is None:
            QMessageBox.warning(self, "Материал", "Материал не найден.")
            return

        dlg = MaterialEditDialog(self, material=existing)
        if not dlg.exec():
            return
        mat = dlg.get_material()
        if mat is None:
            return
        if not self._save_material_to_catalog(mat):
            return
        self._reload_materials()
        self._refresh_stats()
        self._select_material_row(mat.id)
        self.statusBar_message = f"Материал «{mat.display_name}» обновлён"
        # Нет statusBar у диалога — краткое уведомление
        QMessageBox.information(
            self, "Материал",
            f"Материал «{mat.display_name}» обновлён.",
        )

    def _on_delete_material(self) -> None:
        """Удаление выбранного материала с подтверждением."""
        mid = self._selected_material_id()
        if not mid or not self._catalog:
            return
        m = self._catalog.get_material(mid)
        if m is None:
            return

        if m.is_builtin:
            text = (
                f"«{m.display_name}» — встроенный материал.\n\n"
                "Удалить его из локального каталога?\n"
                "(При полной пересборке БД seed может вернуть его обратно.)"
            )
        else:
            text = f"Удалить материал «{m.display_name}» из каталога?"

        reply = QMessageBox.question(
            self, "Удаление материала",
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        try:
            ok = self._catalog.delete_material(mid)
            self._catalog.commit()
            # cache updated by service
            if not ok:
                QMessageBox.warning(self, "Материал", "Запись не найдена.")
                return
        except Exception as e:
            _log.exception("Не удалось удалить материал")
            QMessageBox.critical(self, "Материал", f"Не удалось удалить:\n{e}")
            return

        self._reload_materials()
        self._refresh_stats()
        self._clear_form(self.mat_detail_form)
        self._update_material_action_buttons()
        self._update_assign_button()
        QMessageBox.information(
            self, "Материал",
            f"Материал «{m.display_name}» удалён.",
        )

    def _on_import_bazis_xml(self) -> None:
        """Открывает диалог импорта материалов, кромок и текстур из XML БАЗИСа."""
        if not self._catalog:
            QMessageBox.warning(self, "Каталог", "Каталог материалов недоступен.")
            return
        dlg = BazisXmlImportDialog(self._catalog, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._reload_group_tree()
            self._reload_all()
            self._refresh_stats()
            self._update_assign_button()
            self._update_material_action_buttons()
            self._update_edge_action_buttons()
