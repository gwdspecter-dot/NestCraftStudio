"""
Библиотека материалов и крепежа — окно просмотра каталога NestCraft.
"""

from __future__ import annotations
from typing import Optional
from PyQt6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QLineEdit,
    QLabel,
    QPushButton,
    QWidget,
    QFormLayout,
    QGroupBox,
    QSplitter,
    QAbstractItemView,
    QComboBox,
    QMessageBox,
    QTreeWidget,
    QSizePolicy,
)
from PyQt6.QtCore import (
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QColor,
    QBrush,
)
from infra.logging_setup import get_logger
from ui.texture_picker import make_texture_preview_pixmap
from ui.theme import current_theme
from ui.catalog_browser_actions import CatalogBrowserActionsMixin

_log = get_logger("catalog_ui")


class _CatalogGroupTree(QTreeWidget):
    """Дерево групп каталога с перетаскиванием узлов и подгрупп (Drag & Drop)."""

    group_move_requested = pyqtSignal(str, object)  # (group_id, new_parent_id | None)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setHeaderHidden(True)
        self.setMinimumWidth(240)
        self.setIndentation(18)
        self.setUniformRowHeights(True)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)

    def dropEvent(self, event) -> None:  # noqa: N802
        dragged = self.currentItem()
        if dragged is None:
            event.ignore()
            return
        gid = dragged.data(0, Qt.ItemDataRole.UserRole)
        if not gid:
            event.ignore()
            return

        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        target = self.itemAt(pos)
        ind = self.dropIndicatorPosition()
        if target is None or ind == QAbstractItemView.DropIndicatorPosition.OnViewport:
            new_parent_id = None
        elif ind in (
            QAbstractItemView.DropIndicatorPosition.AboveItem,
            QAbstractItemView.DropIndicatorPosition.BelowItem,
        ):
            parent_it = target.parent()
            new_parent_id = parent_it.data(0, Qt.ItemDataRole.UserRole) if parent_it is not None else None
        else:
            new_parent_id = target.data(0, Qt.ItemDataRole.UserRole)

        event.ignore()
        self.group_move_requested.emit(str(gid), new_parent_id)


class CatalogBrowserDialog(CatalogBrowserActionsMixin, QDialog):
    """Просмотр каталога: материалы, кромка, крепёж.

    Сигнал material_assign_requested(material_id) — пользователь нажал
    «Назначить на выделенную панель».
    """

    material_assign_requested = pyqtSignal(str)  # material_id
    edge_assign_requested = pyqtSignal(str, str)  # edge_id, side ("all", "top", "bottom", "left", "right")
    favorite_material_picked = pyqtSignal(str)  # material_id (режим массового добавления в избранное)

    def __init__(
        self,
        parent=None,
        target_panel_name: str = "",
        catalog=None,
        *,
        favorite_group_name: str = "",
    ):
        super().__init__(parent)
        self._favorite_group_name = str(favorite_group_name or "").strip()
        if self._favorite_group_name:
            self.setWindowTitle(f"Добавить материалы в «{self._favorite_group_name}» — Библиотека")
        else:
            self.setWindowTitle("Библиотека материалов и крепежа")
        self.setMinimumSize(1100, 620)
        self.resize(1180, 680)
        self._target_panel_name = target_panel_name or ""
        self._filter_group_ids: list | None = None
        self._filter_scope: str = "all"

        self._catalog = catalog
        try:
            if self._catalog is None:
                from infra.catalog import CatalogService
                self._catalog = CatalogService.instance()
            if hasattr(self._catalog, "ensure_default_groups"):
                self._catalog.ensure_default_groups()
        except Exception as e:
            _log.exception("Не удалось открыть каталог")
            QMessageBox.warning(self, "Каталог", f"Не удалось открыть каталог:\n{e}")

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 8)
        root.setSpacing(4)

        # ── Заголовок + статистика (компактная полоса) ────────
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)
        title = QLabel("<b>Справочник NestCraft</b>")
        title.setStyleSheet("font-size: 13px;")
        title.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        title.setFixedHeight(22)
        header.addWidget(title)
        header.addStretch()
        self.import_xml_btn = QPushButton("Импорт XML (Базис)…")
        self.import_xml_btn.setToolTip("Импортировать материалы, кромки и текстуры из XML-файла БАЗИС-Мебельщика")
        self.import_xml_btn.clicked.connect(self._on_import_bazis_xml)
        header.addWidget(self.import_xml_btn)
        self.stats_label = QLabel("")
        self.stats_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.stats_label.setFixedHeight(22)
        header.addWidget(self.stats_label)
        root.addLayout(header, stretch=0)

        # ── Слева дерево групп | справа вкладки ───────────────
        main_split = QSplitter(Qt.Orientation.Horizontal)
        main_split.setChildrenCollapsible(False)
        main_split.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        left = QWidget()
        left.setMinimumWidth(260)
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 6, 0)
        left_lay.setSpacing(4)

        self._left_title = QLabel("<b>Группы каталога</b>")  # оформление — в refresh_theme()
        left_lay.addWidget(self._left_title)

        self.group_tree = _CatalogGroupTree(left)
        self.group_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.group_tree.customContextMenuRequested.connect(self._on_group_context_menu)
        self.group_tree.itemSelectionChanged.connect(self._on_group_selected)
        self.group_tree.group_move_requested.connect(self._on_move_group_to_parent)
        left_lay.addWidget(self.group_tree, stretch=1)

        grp_btns = QHBoxLayout()
        self.btn_add_group = QPushButton("+ Группа")
        self.btn_add_group.setToolTip("Добавить корневую группу")
        self.btn_add_group.clicked.connect(lambda: self._on_add_group(as_child=False))
        grp_btns.addWidget(self.btn_add_group)
        self.btn_add_subgroup = QPushButton("+ Подгруппа")
        self.btn_add_subgroup.setToolTip("Добавить подгруппу в выбранный узел")
        self.btn_add_subgroup.clicked.connect(lambda: self._on_add_group(as_child=True))
        grp_btns.addWidget(self.btn_add_subgroup)
        left_lay.addLayout(grp_btns)

        grp_btns2 = QHBoxLayout()
        self.btn_rename_group = QPushButton("Переименовать")
        self.btn_rename_group.clicked.connect(self._on_rename_group)
        grp_btns2.addWidget(self.btn_rename_group)
        self.btn_del_group = QPushButton("Удалить")
        self.btn_del_group.clicked.connect(self._on_delete_group)
        grp_btns2.addWidget(self.btn_del_group)
        left_lay.addLayout(grp_btns2)

        main_split.addWidget(left)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_materials_tab(), "Материалы")
        self.tabs.addTab(self._build_edges_tab(), "Кромка")
        self.tabs.addTab(self._build_fasteners_tab(), "Крепёж")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        main_split.addWidget(self.tabs)
        main_split.setStretchFactor(0, 0)
        main_split.setStretchFactor(1, 1)
        main_split.setSizes([280, 860])
        root.addWidget(main_split, stretch=1)

        # ── Низ ───────────────────────────────────────────────
        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        bottom.setSpacing(8)
        self.path_label = QLabel("")
        self.path_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        bottom.addWidget(self.path_label)
        bottom.addStretch()

        self.assign_btn = QPushButton("Назначить на выделенную панель")
        self.assign_btn.setToolTip(
            "Применить выбранный материал к выделенной панели в сцене"
        )
        self.assign_btn.setEnabled(False)
        self.assign_btn.clicked.connect(self._on_assign_clicked)
        bottom.addWidget(self.assign_btn)

        close_btn = QPushButton("Готово" if self._favorite_group_name else "Закрыть")
        close_btn.clicked.connect(self.accept)
        bottom.addWidget(close_btn)
        root.addLayout(bottom, stretch=0)

        if self._favorite_group_name:
            self.tabs.setCurrentIndex(0)

        self._refresh_stats()
        self.refresh_theme()
        self._reload_all()
        self._update_assign_button()
        self._update_material_action_buttons()
        self._update_edge_action_buttons()
        self._update_group_action_buttons()

    def set_favorite_feedback(self, text: str) -> None:
        """Показывает статус массового добавления в избранное в нижней строке окна."""
        if hasattr(self, "path_label"):
            self.path_label.setText(text)

    # ══════════════════════════════════════════════════════════
    #  Materials tab
    # ══════════════════════════════════════════════════════════

    def _build_materials_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(4, 4, 4, 4)

        # Фильтры + кнопка «Новый»
        filters = QHBoxLayout()
        self.mat_search = QLineEdit()
        self.mat_search.setPlaceholderText("Поиск по названию, артикулу, цвету…")
        self.mat_search.textChanged.connect(self._filter_materials)
        filters.addWidget(self.mat_search, stretch=3)

        self.mat_type_filter = QComboBox()
        self.mat_type_filter.addItem("Все типы", "")
        for code, label in [
            ("ldsp", "ЛДСП"), ("mdf", "МДФ"), ("hdf", "ХДФ"),
            ("plywood", "Фанера"), ("solid", "Массив"),
        ]:
            self.mat_type_filter.addItem(label, code)
        self.mat_type_filter.currentIndexChanged.connect(self._filter_materials)
        filters.addWidget(self.mat_type_filter)

        self.mat_thick_filter = QComboBox()
        self.mat_thick_filter.addItem("Любая толщина", 0.0)
        for t in (3, 4, 8, 10, 16, 18, 19, 22, 25, 38):
            self.mat_thick_filter.addItem(f"{t} мм", float(t))
        self.mat_thick_filter.currentIndexChanged.connect(self._filter_materials)
        filters.addWidget(self.mat_thick_filter)

        self.add_mat_btn = QPushButton("+ Новый")
        self.add_mat_btn.setToolTip("Добавить материал в каталог")
        self.add_mat_btn.clicked.connect(self._on_add_material)
        filters.addWidget(self.add_mat_btn)

        self.edit_mat_btn = QPushButton("Изменить")
        self.edit_mat_btn.setToolTip("Редактировать выбранный материал")
        self.edit_mat_btn.setEnabled(False)
        self.edit_mat_btn.clicked.connect(self._on_edit_material)
        filters.addWidget(self.edit_mat_btn)

        self.del_mat_btn = QPushButton("Удалить")
        self.del_mat_btn.setToolTip("Удалить выбранный материал из каталога")
        self.del_mat_btn.setEnabled(False)
        self.del_mat_btn.clicked.connect(self._on_delete_material)
        filters.addWidget(self.del_mat_btn)
        layout.addLayout(filters)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.mat_table = QTableWidget(0, 6)
        self.mat_table.setHorizontalHeaderLabels(
            ["Артикул", "Название", "Тип", "Толщина", "Цвет", "Цена ₽/м²"]
        )
        self.mat_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.mat_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.mat_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.mat_table.verticalHeader().setVisible(False)
        self.mat_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.mat_table.setAlternatingRowColors(True)
        self.mat_table.itemSelectionChanged.connect(self._on_material_selected)
        self.mat_table.doubleClicked.connect(self._on_material_double_clicked)
        splitter.addWidget(self.mat_table)

        self.mat_detail = self._make_detail_box("Свойства материала")
        self.mat_detail_form = self.mat_detail.findChild(QFormLayout)
        splitter.addWidget(self.mat_detail)
        splitter.setSizes([640, 280])

        layout.addWidget(splitter)
        self._mat_rows: list = []  # list of Material
        return w

    def _reload_materials(self) -> None:
        self._mat_rows = []
        if self._catalog:
            if self._filter_group_ids is not None and self._filter_scope in ("edge", "fastener"):
                self._mat_rows = []
            else:
                gids = self._filter_group_ids if self._filter_scope in ("material", "all") else None
                self._mat_rows = self._catalog.list_materials(
                    group_ids=gids, active_only=True
                )
        self._filter_materials()

    def _filter_materials(self) -> None:
        query = self.mat_search.text().strip().lower()
        type_code = self.mat_type_filter.currentData() or ""
        thick = self.mat_thick_filter.currentData() or 0.0

        filtered = []
        for m in self._mat_rows:
            if type_code and m.material_type != type_code:
                continue
            if thick and abs(m.thickness_mm - thick) > 0.05:
                continue
            if query:
                blob = f"{m.name} {m.sku} {m.color_name} {m.display_name}".lower()
                if query not in blob:
                    continue
            filtered.append(m)

        self.mat_table.setRowCount(len(filtered))
        type_map = {
            "ldsp": "ЛДСП", "mdf": "МДФ", "hdf": "ХДФ",
            "plywood": "Фанера", "solid": "Массив",
        }
        for row, m in enumerate(filtered):
            self.mat_table.setItem(row, 0, QTableWidgetItem(m.sku))
            self.mat_table.setItem(row, 1, QTableWidgetItem(m.display_name))
            self.mat_table.setItem(row, 2, QTableWidgetItem(type_map.get(m.material_type, m.material_type)))
            self.mat_table.setItem(row, 3, QTableWidgetItem(f"{m.thickness_mm:g}"))
            color_item = QTableWidgetItem(m.color_name or "—")
            r, g, b = m.color_rgb
            color_item.setBackground(QBrush(QColor(int(r * 255), int(g * 255), int(b * 255))))
            # Контрастный текст
            luminance = 0.299 * r + 0.587 * g + 0.114 * b
            color_item.setForeground(QBrush(QColor(0, 0, 0) if luminance > 0.55 else QColor(255, 255, 255)))
            self.mat_table.setItem(row, 4, color_item)
            price = f"{m.price_per_m2:.0f}" if m.price_per_m2 else "—"
            self.mat_table.setItem(row, 5, QTableWidgetItem(price))
            # id в UserRole первой ячейки
            self.mat_table.item(row, 0).setData(Qt.ItemDataRole.UserRole, m.id)

        self.mat_table.setProperty("filtered_ids", [m.id for m in filtered])

    def _on_material_selected(self) -> None:
        items = self.mat_table.selectedItems()
        self._update_assign_button()
        self._update_material_action_buttons()
        if not items or not self._catalog:
            self._clear_form(self.mat_detail_form)
            return
        mid = self.mat_table.item(items[0].row(), 0).data(Qt.ItemDataRole.UserRole)
        m = self._catalog.get_material(mid)
        if not m:
            return
        type_map = {
            "ldsp": "ЛДСП", "mdf": "МДФ", "hdf": "ХДФ",
            "plywood": "Фанера", "solid": "Массив",
        }
        rows = [
            ("ID", m.id),
            ("Артикул", m.sku),
            ("Название", m.name),
            ("Тип", type_map.get(m.material_type, m.material_type)),
            ("Толщина", f"{m.thickness_mm:g} мм"),
            ("Плотность", f"{m.density:g} кг/м³" if m.density else "—"),
            ("Цвет", m.color_name or "—"),
            ("Текстура", m.grain_direction if m.grain_direction != "none" else "нет"),
            ("Файл текстуры", m.texture_path or "—"),
            ("Цена", f"{m.price_per_m2:.0f} {m.currency}/м²" if m.price_per_m2 else "—"),
            ("Сверление пласть", f"до {m.max_drill_depth_face:g} мм" if m.max_drill_depth_face else "—"),
            ("Сверление торец", f"до {m.max_drill_depth_edge:g} мм" if m.max_drill_depth_edge else "—"),
            ("Встроенный", "да" if m.is_builtin else "пользовательский"),
            ("Заметки", m.notes or "—"),
        ]
        self._fill_form(self.mat_detail_form, rows, texture_path=m.texture_path)

    # ══════════════════════════════════════════════════════════
    #  Edges tab
    # ══════════════════════════════════════════════════════════

    def _build_edges_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(4, 4, 4, 4)

        filters = QHBoxLayout()
        self.edge_search = QLineEdit()
        self.edge_search.setPlaceholderText("Поиск кромки по названию, артикулу, декору…")
        self.edge_search.textChanged.connect(self._filter_edges)
        filters.addWidget(self.edge_search, stretch=3)

        self.edge_thick_filter = QComboBox()
        self.edge_thick_filter.addItem("Любая толщина", 0.0)
        for t in (0.4, 0.8, 1.0, 1.3, 2.0):
            self.edge_thick_filter.addItem(f"{t:g} мм", float(t))
        self.edge_thick_filter.currentIndexChanged.connect(self._filter_edges)
        filters.addWidget(self.edge_thick_filter)

        self.add_edge_btn = QPushButton("+ Новая")
        self.add_edge_btn.setToolTip("Добавить новую кромку в каталог")
        self.add_edge_btn.clicked.connect(self._on_add_edge)
        filters.addWidget(self.add_edge_btn)

        self.edit_edge_btn = QPushButton("Изменить")
        self.edit_edge_btn.setToolTip("Редактировать выбранную кромку")
        self.edit_edge_btn.setEnabled(False)
        self.edit_edge_btn.clicked.connect(self._on_edit_edge)
        filters.addWidget(self.edit_edge_btn)

        self.del_edge_btn = QPushButton("Удалить")
        self.del_edge_btn.setToolTip("Удалить выбранную кромку из каталога")
        self.del_edge_btn.setEnabled(False)
        self.del_edge_btn.clicked.connect(self._on_delete_edge)
        filters.addWidget(self.del_edge_btn)
        layout.addLayout(filters)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.edge_table = QTableWidget(0, 6)
        self.edge_table.setHorizontalHeaderLabels(
            ["Артикул", "Название", "Тип", "Сечение", "Цвет", "Цена ₽/м"]
        )
        self.edge_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.edge_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.edge_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.edge_table.verticalHeader().setVisible(False)
        self.edge_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.edge_table.setAlternatingRowColors(True)
        self.edge_table.itemSelectionChanged.connect(self._on_edge_selected)
        self.edge_table.doubleClicked.connect(self._on_edge_double_clicked)
        splitter.addWidget(self.edge_table)

        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)

        self.edge_detail = self._make_detail_box("Свойства кромки")
        self.edge_detail_form = self.edge_detail.findChild(QFormLayout)
        right_layout.addWidget(self.edge_detail)

        assign_box = QGroupBox("Нанесение кромки на деталь")
        ab_layout = QVBoxLayout(assign_box)

        self.btn_edge_all = QPushButton("На все 4 стороны")
        self.btn_edge_all.setToolTip("Облицевать выбранной кромкой все 4 торца (верх, низ, лево, право)")
        self.btn_edge_all.setEnabled(False)
        self.btn_edge_all.clicked.connect(self._on_assign_edge_all)
        ab_layout.addWidget(self.btn_edge_all)

        side_row = QHBoxLayout()
        self.edge_side_combo = QComboBox()
        self.edge_side_combo.addItem("Верхний торец", "top")
        self.edge_side_combo.addItem("Нижний торец", "bottom")
        self.edge_side_combo.addItem("Левый торец", "left")
        self.edge_side_combo.addItem("Правый торец", "right")
        side_row.addWidget(self.edge_side_combo, stretch=2)

        self.btn_edge_side = QPushButton("На торец")
        self.btn_edge_side.setToolTip("Облицевать выбранный торец детали")
        self.btn_edge_side.setEnabled(False)
        self.btn_edge_side.clicked.connect(self._on_assign_edge_side)
        side_row.addWidget(self.btn_edge_side, stretch=1)
        ab_layout.addLayout(side_row)

        right_layout.addWidget(assign_box)
        right_layout.addStretch()

        splitter.addWidget(right_panel)
        splitter.setSizes([620, 300])

        layout.addWidget(splitter)
        self._edge_rows: list = []
        return w

    def _reload_edges(self) -> None:
        self._edge_rows = []
        if self._catalog:
            if self._filter_group_ids is not None and self._filter_scope in ("material", "fastener"):
                self._edge_rows = []
            else:
                gids = self._filter_group_ids if self._filter_scope in ("edge", "all") else None
                self._edge_rows = self._catalog.list_edges(
                    group_ids=gids, active_only=True
                )
        self._filter_edges()

    def _filter_edges(self) -> None:
        query = self.edge_search.text().strip().lower()
        thick = getattr(self, "edge_thick_filter", None)
        thick_val = thick.currentData() if thick else 0.0

        filtered = []
        for e in self._edge_rows:
            if thick_val and abs(e.thickness_mm - thick_val) > 0.05:
                continue
            if query:
                blob = f"{e.name} {e.sku} {e.color_name} {e.display_name}".lower()
                if query not in blob:
                    continue
            filtered.append(e)

        self.edge_table.setRowCount(len(filtered))
        for row, e in enumerate(filtered):
            self.edge_table.setItem(row, 0, QTableWidgetItem(e.sku))
            self.edge_table.setItem(row, 1, QTableWidgetItem(e.display_name))
            self.edge_table.setItem(row, 2, QTableWidgetItem(e.material_type.upper()))
            self.edge_table.setItem(row, 3, QTableWidgetItem(f"{e.thickness_mm:g}×{e.width_mm:g} мм"))

            color_item = QTableWidgetItem(e.color_name or "—")
            r, g, b = e.color_rgb
            color_item.setBackground(QBrush(QColor(int(r * 255), int(g * 255), int(b * 255))))
            luminance = 0.299 * r + 0.587 * g + 0.114 * b
            color_item.setForeground(QBrush(QColor(0, 0, 0) if luminance > 0.55 else QColor(255, 255, 255)))
            self.edge_table.setItem(row, 4, color_item)

            price = f"{e.price_per_m:.0f}" if e.price_per_m else "—"
            self.edge_table.setItem(row, 5, QTableWidgetItem(price))
            self.edge_table.item(row, 0).setData(Qt.ItemDataRole.UserRole, e.id)

    def _on_edge_selected(self) -> None:
        items = self.edge_table.selectedItems()
        self._update_assign_button()
        self._update_edge_action_buttons()
        if not items or not self._catalog:
            self._clear_form(self.edge_detail_form)
            return
        eid = self.edge_table.item(items[0].row(), 0).data(Qt.ItemDataRole.UserRole)
        e = self._catalog.get_edge(eid)
        if not e:
            return
        rows = [
            ("ID", e.id),
            ("Артикул", e.sku),
            ("Название", e.name),
            ("Тип", e.material_type.upper()),
            ("Толщина", f"{e.thickness_mm:g} мм"),
            ("Ширина", f"{e.width_mm:g} мм"),
            ("Цвет", e.color_name or "—"),
            ("Файл текстуры", e.texture_path or "—"),
            ("Цена", f"{e.price_per_m:.0f} {e.currency}/м" if e.price_per_m else "—"),
            ("Встроенный", "да" if e.is_builtin else "пользовательский"),
            ("Заметки", e.notes or "—"),
        ]
        self._fill_form(self.edge_detail_form, rows, texture_path=e.texture_path)

    # ══════════════════════════════════════════════════════════
    #  Fasteners tab
    # ══════════════════════════════════════════════════════════

    def _build_fasteners_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(4, 4, 4, 4)

        filters = QHBoxLayout()
        self.fst_search = QLineEdit()
        self.fst_search.setPlaceholderText("Поиск крепежа…")
        self.fst_search.textChanged.connect(self._filter_fasteners)
        filters.addWidget(self.fst_search, stretch=3)

        self.fst_type_filter = QComboBox()
        self.fst_type_filter.addItem("Все типы", "")
        self.fst_type_filter.currentIndexChanged.connect(self._filter_fasteners)
        filters.addWidget(self.fst_type_filter)
        layout.addLayout(filters)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.fst_table = QTableWidget(0, 5)
        self.fst_table.setHorizontalHeaderLabels(
            ["Артикул", "Название", "Тип", "Ø×L", "Шаг"]
        )
        self.fst_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.fst_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.fst_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.fst_table.verticalHeader().setVisible(False)
        self.fst_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.fst_table.setAlternatingRowColors(True)
        self.fst_table.itemSelectionChanged.connect(self._on_fastener_selected)
        splitter.addWidget(self.fst_table)

        self.fst_detail = self._make_detail_box("Свойства крепежа")
        self.fst_detail_form = self.fst_detail.findChild(QFormLayout)
        splitter.addWidget(self.fst_detail)
        splitter.setSizes([640, 280])

        layout.addWidget(splitter)
        self._fst_rows: list = []
        self._fst_types: dict = {}
        return w

    def _reload_fasteners(self) -> None:
        self._fst_rows = []
        self._fst_types = {}
        if self._catalog:
            rows = self._catalog.list_fasteners(active_only=True)
            if self._filter_group_ids is not None and self._filter_scope in ("material", "edge"):
                rows = []
            elif self._filter_group_ids is not None and self._filter_scope in ("fastener", "all"):
                gset = set(self._filter_group_ids)
                rows = [f for f in rows if getattr(f, "group_id", None) in gset]
            self._fst_rows = rows
            self._fst_types = {t.id: t for t in self._catalog.list_fastener_types()}
            self.fst_type_filter.blockSignals(True)
            self.fst_type_filter.clear()
            self.fst_type_filter.addItem("Все типы", "")
            for t in self._catalog.list_fastener_types():
                self.fst_type_filter.addItem(t.name, t.code)
            self.fst_type_filter.blockSignals(False)
        self._filter_fasteners()

    def _filter_fasteners(self) -> None:
        query = self.fst_search.text().strip().lower()
        type_code = self.fst_type_filter.currentData() or ""

        filtered = []
        for f in self._fst_rows:
            t = self._fst_types.get(f.type_id)
            if type_code and (not t or t.code != type_code):
                continue
            if query:
                tname = t.name if t else ""
                blob = f"{f.name} {f.sku} {f.display_name} {tname}".lower()
                if query not in blob:
                    continue
            filtered.append(f)

        self.fst_table.setRowCount(len(filtered))
        for row, f in enumerate(filtered):
            t = self._fst_types.get(f.type_id)
            self.fst_table.setItem(row, 0, QTableWidgetItem(f.sku))
            self.fst_table.setItem(row, 1, QTableWidgetItem(f.display_name))
            self.fst_table.setItem(row, 2, QTableWidgetItem(t.name if t else "—"))
            self.fst_table.setItem(row, 3, QTableWidgetItem(f"Ø{f.diameter_mm:g}×{f.length_mm:g}"))
            self.fst_table.setItem(row, 4, QTableWidgetItem(f"{f.recommended_spacing_mm:g}"))
            self.fst_table.item(row, 0).setData(Qt.ItemDataRole.UserRole, f.id)

    def _on_fastener_selected(self) -> None:
        items = self.fst_table.selectedItems()
        if not items or not self._catalog:
            self._clear_form(self.fst_detail_form)
            return
        fid = self.fst_table.item(items[0].row(), 0).data(Qt.ItemDataRole.UserRole)
        f = self._catalog.get_fastener(fid)
        if not f:
            return
        t = self._fst_types.get(f.type_id)
        face = (
            f"Ø{f.drill_face_diameter:g}"
            + (" сквозное" if f.drill_through or f.drill_face_depth <= 0
               else f" × {f.drill_face_depth:g} мм")
        )
        edge = (
            f"Ø{f.drill_edge_diameter:g} × {f.drill_edge_depth:g} мм"
            if f.drill_edge_depth > 0 else f"Ø{f.drill_edge_diameter:g}"
        )
        rows = [
            ("ID", f.id),
            ("Артикул", f.sku),
            ("Название", f.name),
            ("Тип", t.name if t else "—"),
            ("Размер", f"Ø{f.diameter_mm:g} × {f.length_mm:g} мм"),
            ("Головка", f"Ø{f.head_diameter_mm:g}" if f.head_diameter_mm else "—"),
            ("Сверление пласть", face),
            ("Сверление торец", edge),
            ("Толщина панели", f"{f.min_panel_thickness:g}–{f.max_panel_thickness:g} мм"),
            ("Шаг", f"{f.recommended_spacing_mm:g} мм"),
            ("Цена", f"{f.price:.1f} {f.currency}" if f.price else "—"),
            ("Упаковка", f"{f.pack_qty} шт" if f.pack_qty else "—"),
            ("Заметки", f.notes or "—"),
        ]
        self._fill_form(self.fst_detail_form, rows)

    # ══════════════════════════════════════════════════════════
    #  Shared helpers
    # ══════════════════════════════════════════════════════════

    def _make_detail_box(self, title: str) -> QGroupBox:
        box = QGroupBox(title)
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        # placeholder
        form.addRow(QLabel("Выберите строку в таблице"))
        return box

    def _clear_form(self, form: Optional[QFormLayout]) -> None:
        if form is None:
            return
        while form.rowCount():
            form.removeRow(0)
        form.addRow(QLabel("Выберите строку в таблице"))

    def _fill_form(self, form: Optional[QFormLayout], rows: list, *, texture_path: str = "") -> None:
        if form is None:
            return
        while form.rowCount():
            form.removeRow(0)
        if texture_path:
            pm = make_texture_preview_pixmap(texture_path, width=140, height=84)
            if pm is not None:
                lbl_img = QLabel(f"<span style='color:{current_theme().text_dim}'>Превью:</span>")
                img_val = QLabel()
                img_val.setPixmap(pm)
                img_val.setStyleSheet(f"border: 1px solid {current_theme().border}; border-radius: 3px;")
                form.addRow(lbl_img, img_val)
        for label, value in rows:
            lbl = QLabel(f"<span style='color:{current_theme().text_dim}'>{label}:</span>")
            val = QLabel(str(value))
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            val.setWordWrap(True)
            form.addRow(lbl, val)

    def _refresh_stats(self) -> None:
        if not self._catalog:
            self.stats_label.setText("каталог недоступен")
            self.path_label.setText("")
            return
        s = self._catalog.stats()
        self.stats_label.setText(
            f"Материалов: {s['materials']}  ·  Кромка: {s['edges']}  ·  "
            f"Крепёж: {s['fasteners']}  ·  Поставщиков: {s['suppliers']}"
        )
        self.path_label.setText(str(s.get("db_path", "")))

    def _reload_all(self) -> None:
        self._reload_materials()
        self._reload_edges()
        self._reload_fasteners()


__all__ = ["CatalogBrowserDialog"]
