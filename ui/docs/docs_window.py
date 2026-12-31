"""Немодальное окно «Центр спецификаций и чертежей» NestCraft Studio (ui/docs/docs_window.py)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PyQt6.QtCore import QSize, Qt, QUrl
from PyQt6.QtGui import QBrush, QColor, QDesktopServices, QIcon
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from cad.drawing_projection import DEFAULT_DRAWING_ANGLES, VIEW_ANGLE_PRESETS
from domain.drawing_callouts import AssemblySheetPlan, build_assembly_sheet_plans
from domain.spec_materials import build_project_spec_bundle
from domain.spec_models import ProductSpecInput, ProjectSpecBundle
from infra.catalog import CatalogService
from infra.docs_export import export_docs_package
from infra.docs_profiles import DocsProfile, load_docs_profiles, save_docs_profiles
from infra.logging_setup import get_logger
from ui.docs.docs_preview import DocsPreviewTab
from ui.docs.docs_profile_tab import DocsProfileTab
from ui.icon_utils import render_svg_icon
from ui.theme import current_theme

_log = get_logger("docs_window")


class DocsCenterWindow(QDialog):
    """Центр спецификаций и сборочных чертежей NestCraft Studio."""

    def __init__(self, main_window: Any, parent: QWidget | None = None) -> None:
        qt_parent = parent if isinstance(parent, QWidget) else (
            main_window if isinstance(main_window, QWidget) else None
        )
        super().__init__(qt_parent, Qt.WindowType.Window)
        self._mw = main_window
        self.setWindowTitle("Центр спецификаций и чертежей — NestCraft Studio")
        self.resize(1160, 740)

        self._profiles: list[DocsProfile] = load_docs_profiles()
        self._active_profile: DocsProfile = self._profiles[0]
        self._excluded_item_keys: set[str] = set()
        self._selected_block_uids: set[str] | None = None
        self._bundle: ProjectSpecBundle | None = None
        self._sheets: list[AssemblySheetPlan] = []
        self._updating_tables = False

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # ── Верхняя панель ──
        top_bar = QHBoxLayout()
        top_bar.addWidget(QLabel("Профиль:"))
        self.profile_combo = QComboBox()
        self.profile_combo.setMinimumWidth(170)
        self.profile_combo.currentIndexChanged.connect(self._on_profile_selected)
        top_bar.addWidget(self.profile_combo)

        top_bar.addSpacing(12)
        top_bar.addWidget(QLabel("Охват:"))
        self.scope_combo = QComboBox()
        self.scope_combo.addItem("Активная вкладка", "active")
        self.scope_combo.addItem("Все открытые вкладки", "all_tabs")
        self.scope_combo.currentIndexChanged.connect(self.refresh_from_scene)
        top_bar.addWidget(self.scope_combo)

        c = current_theme()
        top_bar.addStretch(1)
        self.btn_refresh = QPushButton("Обновить из сцены")
        self.btn_refresh.setIcon(render_svg_icon("docs_refresh.svg", c.text, 16) or QIcon())
        self.btn_refresh.clicked.connect(self.refresh_from_scene)
        top_bar.addWidget(self.btn_refresh)
        root.addLayout(top_bar)

        # ── Главные вкладки ──
        self.main_tabs = QTabWidget()
        root.addWidget(self.main_tabs, 1)

        # Вкладка 1: Сборка и спецификации
        tab_main = QWidget()
        tab_main_lay = QVBoxLayout(tab_main)
        tab_main_lay.setContentsMargins(4, 4, 4, 4)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Левая колонка: дерево сборок + ракурс чертежа
        left_panel = QWidget()
        left_lay = QVBoxLayout(left_panel)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.addWidget(QLabel("Сборочные единицы (листы чертежа):"))
        self.tree_blocks = QTreeWidget()
        self.tree_blocks.setHeaderLabels(["Элемент", "Поз."])
        tree_hdr = self.tree_blocks.header()
        if tree_hdr is not None:
            tree_hdr.setStretchLastSection(False)
            tree_hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            tree_hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree_blocks.itemChanged.connect(self._on_block_check_changed)
        self.tree_blocks.currentItemChanged.connect(self._on_block_selection_changed)
        left_lay.addWidget(self.tree_blocks, 1)

        gb_angle = QGroupBox("Ракурс чертежа для блока")
        ang_lay = QVBoxLayout(gb_angle)
        self.angle_preset_combo = QComboBox()
        for key, (label, _angles) in VIEW_ANGLE_PRESETS.items():
            self.angle_preset_combo.addItem(label, key)
        self.angle_preset_combo.activated.connect(self._apply_angle_preset)
        ang_lay.addWidget(self.angle_preset_combo)

        self.btn_take_3d = QPushButton("Взять ракурс из 3D-вьюпорта")
        self.btn_take_3d.setIcon(render_svg_icon("view_iso.svg", c.text, 16) or QIcon())
        self.btn_take_3d.clicked.connect(self._capture_angles_for_selected_block)
        ang_lay.addWidget(self.btn_take_3d)
        self.lbl_angle_info = QLabel("Ракурс: по умолчанию (22°, -32°)")
        ang_lay.addWidget(self.lbl_angle_info)
        left_lay.addWidget(gb_angle)
        splitter.addWidget(left_panel)

        # Центральная колонка: таблицы Деталировка и Материалы/Крепёж
        center_tabs = QTabWidget()
        self.parts_table = QTableWidget(0, 8)
        self.parts_table.setHorizontalHeaderLabels(
            ["Поз.", "Наименование", "Материал", "Кол", "Длина пил.", "Ширина пил.", "Кромки", "Обработки"]
        )
        parts_hdr = self.parts_table.horizontalHeader()
        if parts_hdr is not None:
            parts_hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.parts_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        center_tabs.addTab(self.parts_table, "Деталировка")

        mat_tab = QWidget()
        mat_lay = QVBoxLayout(mat_tab)
        mat_lay.setContentsMargins(0, 0, 0, 0)
        self.summary_table = QTableWidget(0, 7)
        self.summary_table.setHorizontalHeaderLabels(
            ["Вкл", "Тип", "Артикул", "Наименование", "Кол-во", "Цена", "Сумма"]
        )
        summary_hdr = self.summary_table.horizontalHeader()
        if summary_hdr is not None:
            summary_hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.summary_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.summary_table.itemChanged.connect(self._on_summary_item_toggled)
        mat_lay.addWidget(self.summary_table, 1)
        self.lbl_total = QLabel("Итого: 0.00")
        mat_lay.addWidget(self.lbl_total, alignment=Qt.AlignmentFlag.AlignRight)
        center_tabs.addTab(mat_tab, "Материалы, кромки и крепёж")
        splitter.addWidget(center_tabs)

        # Правая колонка: список документов и выгрузка
        right_panel = QWidget()
        right_lay = QVBoxLayout(right_panel)
        right_lay.setContentsMargins(0, 0, 0, 0)

        gb_docs = QGroupBox("Выходные документы")
        docs_lay = QVBoxLayout(gb_docs)
        self.chk_asm_pdf = QCheckBox("Сборочные чертежи (PDF)")
        self.chk_parts_pdf = QCheckBox("Спецификация деталей ОТК (PDF)")
        self.chk_parts_xlsx = QCheckBox("Деталировка (Excel .xlsx)")
        self.chk_parts_csv = QCheckBox("Раскрой (CSV для станков/импорта)")
        self.chk_mat_xlsx = QCheckBox("Сводная материалов (Excel .xlsx)")
        self.chk_mat_pdf = QCheckBox("Сводная материалов (PDF)")
        self.chk_fst_xlsx = QCheckBox("Крепёж и фурнитура (Excel .xlsx)")
        for chk in (
            self.chk_asm_pdf, self.chk_parts_pdf, self.chk_parts_xlsx,
            self.chk_parts_csv, self.chk_mat_xlsx, self.chk_mat_pdf, self.chk_fst_xlsx,
        ):
            chk.toggled.connect(self._sync_doc_checks_to_profile)
            docs_lay.addWidget(chk)
        right_lay.addWidget(gb_docs)

        gb_out = QGroupBox("Папка выгрузки")
        out_lay = QVBoxLayout(gb_out)
        dir_row = QHBoxLayout()
        self.ed_out_dir = QLineEdit()
        btn_dir = QToolButton()
        btn_dir.setFixedSize(28, 28)
        btn_dir.setIconSize(QSize(16, 16))
        btn_dir.setIcon(render_svg_icon("action_folder.svg", c.text, 16) or QIcon())
        btn_dir.setToolTip("Выбрать папку выгрузки")
        btn_dir.clicked.connect(self._pick_output_dir)
        dir_row.addWidget(self.ed_out_dir, 1)
        dir_row.addWidget(btn_dir)
        out_lay.addLayout(dir_row)
        self.chk_open_folder = QCheckBox("Открыть папку после выгрузки")
        self.chk_open_folder.setChecked(True)
        out_lay.addWidget(self.chk_open_folder)
        right_lay.addWidget(gb_out)

        right_lay.addStretch(1)
        self.btn_export = QPushButton("Сформировать пакет")
        self.btn_export.setIcon(render_svg_icon("docs_export.svg", c.text, 16) or QIcon())
        self.btn_export.setMinimumHeight(36)
        self.btn_export.clicked.connect(self._run_export)
        right_lay.addWidget(self.btn_export)
        splitter.addWidget(right_panel)

        splitter.setSizes([250, 620, 260])
        tab_main_lay.addWidget(splitter, 1)
        self.main_tabs.addTab(tab_main, "Сборка и спецификации")

        # Вкладка 2: Живой предпросмотр
        self.preview_tab = DocsPreviewTab(self)
        self.preview_tab.capture_viewport_angles_requested.connect(self._capture_angles_for_block_uid)
        self.preview_tab.hidden_edges_mode_changed.connect(self._on_preview_hidden_mode_changed)
        self.main_tabs.addTab(self.preview_tab, "Предпросмотр")

        # Вкладка 3: Настройки профиля
        self.profile_tab = DocsProfileTab(self)
        self.profile_tab.profile_changed.connect(self._on_profile_edited)
        self.profile_tab.profiles_list_changed.connect(self._on_profiles_list_changed)
        self.main_tabs.addTab(self.profile_tab, "Настройки профиля")

        self._reload_profile_combo(self._active_profile.id)
        self._init_default_output_dir()
        self.refresh_from_scene()

    # ── Публичные точки входа для быстрых кнопок правого тулбара ──────────────

    def open_tab(self, tab_index: int = 0, *, preview_mode: str | None = None) -> None:
        self.refresh_from_scene()
        self.main_tabs.setCurrentIndex(max(0, min(tab_index, self.main_tabs.count() - 1)))
        if preview_mode and self._bundle is not None:
            self.preview_tab.set_data(
                self._sheets,
                self._bundle,
                self._active_profile,
                order_number=self._bundle.order_number,
                mode=preview_mode,
            )
        self.show()
        self.raise_()
        self.activateWindow()

    # ── Сбор данных из MainWindow / открытых вкладок ──────────────────────────

    def _collect_open_viewports(self) -> list[Any]:
        ws = getattr(self._mw, "workspace", None)
        if ws is None:
            vp = getattr(self._mw, "viewport", None)
            return [vp] if vp is not None else []
        if str(self.scope_combo.currentData() or "active") == "all_tabs":
            vps: list[Any] = []
            for i in range(ws.count()):
                w = ws.widget(i)
                if w is not None and hasattr(w, "blocks"):
                    vps.append(w)
            return vps
        cur = ws.current_viewport()
        return [cur] if cur is not None else []

    def _catalog_service(self):
        ctx = getattr(self._mw, "app_context", None)
        if ctx is not None and getattr(ctx, "catalog", None) is not None:
            return ctx.catalog
        try:
            return CatalogService.instance()
        except Exception:  # noqa: BLE001 — fallback, если каталог не инициализирован
            _log.exception("Не удалось получить CatalogService в DocsCenterWindow")
            return None

    def _init_default_output_dir(self) -> None:
        proj_path = getattr(self._mw, "project_path", None)
        if proj_path:
            self.ed_out_dir.setText(str(Path(proj_path).parent))
        else:
            self.ed_out_dir.setText(str(Path.home() / "Documents"))

    def refresh_from_scene(self) -> None:
        vps = self._collect_open_viewports()
        self._populate_block_tree(vps)
        self._recompute_bundle_and_sheets(vps)

    def _populate_block_tree(self, vps: list[Any]) -> None:
        self.tree_blocks.blockSignals(True)
        try:
            self.tree_blocks.clear()
            all_uids: set[str] = set()
            for vp in vps:
                ds = getattr(vp, "doc_state", None)
                pname = str(getattr(ds, "project_name", None) or getattr(self._mw, "project_name", "Изделие"))
                root_it = QTreeWidgetItem([pname, ""])
                root_it.setData(0, Qt.ItemDataRole.UserRole, "")
                self.tree_blocks.addTopLevelItem(root_it)

                blocks = getattr(vp, "blocks", None) or []
                for blk in blocks:
                    buid = str(getattr(blk, "uid", "") or "")
                    all_uids.add(buid)
                    label = "Свободные детали" if getattr(blk, "is_root", False) else str(getattr(blk, "name", "Блок"))
                    pos = str(getattr(blk, "pos_num", "") or "")
                    it = QTreeWidgetItem([label, pos])
                    it.setData(0, Qt.ItemDataRole.UserRole, buid)
                    checked = self._selected_block_uids is None or buid in self._selected_block_uids
                    it.setCheckState(0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
                    root_it.addChild(it)
                root_it.setExpanded(True)

            if self._selected_block_uids is None:
                self._selected_block_uids = all_uids
        finally:
            self.tree_blocks.blockSignals(False)

    def _recompute_bundle_and_sheets(self, vps: list[Any] | None = None) -> None:
        if vps is None:
            vps = self._collect_open_viewports()
        cat = self._catalog_service()
        opts = self._active_profile.to_spec_options(
            excluded_item_keys=frozenset(self._excluded_item_keys)
        )
        sel = frozenset(self._selected_block_uids) if self._selected_block_uids is not None else None

        inputs: list[ProductSpecInput] = []
        all_sheets: list[AssemblySheetPlan] = []
        for vp in vps:
            ds = getattr(vp, "doc_state", None)
            pname = str(getattr(ds, "project_name", None) or getattr(self._mw, "project_name", "Изделие"))
            order = str(getattr(ds, "order_number", None) or getattr(self._mw, "order_number", ""))
            blocks = list(getattr(vp, "blocks", None) or [])
            inputs.append(ProductSpecInput(pname, order, blocks, selected_block_uids=sel))
            all_sheets.extend(
                build_assembly_sheet_plans(
                    blocks,
                    project_name=pname,
                    order_number=order,
                    catalog=cat,
                    options=opts,
                    selected_block_uids=sel,
                )
            )

        self._bundle = build_project_spec_bundle(inputs, catalog=cat, options=opts)
        self._sheets = all_sheets
        self._fill_parts_table()
        self._fill_summary_table()
        self.preview_tab.set_data(
            self._sheets,
            self._bundle,
            self._active_profile,
            order_number=self._bundle.order_number,
        )

    def _fill_parts_table(self) -> None:
        self.parts_table.setRowCount(0)
        if self._bundle is None:
            return
        rows = self._bundle.all_part_rows
        self.parts_table.setRowCount(len(rows))
        for r_idx, r in enumerate(rows):
            edges_s = "/".join(
                f"{r.edges[s].thickness_mm:g}" if (s in r.edges and r.edges[s].edge_id) else "0"
                for s in ("top", "bottom", "left", "right")
            )
            ops = r.operations
            op_tags = [
                t for flag, t in (
                    (ops.drill_face_a, "ПлА"), (ops.drill_face_b, "ПлБ"),
                    (ops.drill_edge, "Тор"), (ops.has_groove, "Паз"),
                    (ops.has_contour, "Выр"), (ops.is_small_part, "Упил"),
                ) if flag
            ]
            vals = [
                r.pos_num, r.name, r.material_name, str(r.qty),
                f"{r.saw_length_mm:g}", f"{r.saw_width_mm:g}", edges_s, ", ".join(op_tags),
            ]
            for c_idx, v in enumerate(vals):
                self.parts_table.setItem(r_idx, c_idx, QTableWidgetItem(v))

    def _fill_summary_table(self) -> None:
        self._updating_tables = True
        try:
            self.summary_table.setRowCount(0)
            if self._bundle is None:
                self.lbl_total.setText("Итого: 0.00")
                return
            c = current_theme()
            items: list[tuple[str, Any]] = (
                [("Лист", r) for r in self._bundle.all_materials]
                + [("Кромка", r) for r in self._bundle.all_edges]
                + [("Крепёж", r) for r in self._bundle.all_fasteners]
            )
            self.summary_table.setRowCount(len(items))
            for r_idx, (kind_lbl, row) in enumerate(items):
                chk_it = QTableWidgetItem()
                chk_it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                chk_it.setCheckState(Qt.CheckState.Checked if row.included else Qt.CheckState.Unchecked)
                chk_it.setData(Qt.ItemDataRole.UserRole, row.item_key)
                self.summary_table.setItem(r_idx, 0, chk_it)

                vals = [
                    kind_lbl, row.sku, row.name,
                    f"{row.qty:g} {row.unit}", f"{row.price:,.2f}", f"{row.total:,.2f}",
                ]
                bg = None
                if row.missing_in_catalog:
                    bg = QBrush(QColor(c.error))
                elif row.zero_price:
                    bg = QBrush(QColor(c.warning))
                for c_idx, v in enumerate(vals, start=1):
                    it = QTableWidgetItem(v)
                    if bg is not None:
                        it.setForeground(bg)
                    self.summary_table.setItem(r_idx, c_idx, it)
            self.lbl_total.setText(f"<b>Итого по спецификации: {self._bundle.total_cost:,.2f}</b>")
        finally:
            self._updating_tables = False

    # ── Обработчики событий ───────────────────────────────────────────────────

    def _on_block_check_changed(self, _item: QTreeWidgetItem, _col: int) -> None:
        sel: set[str] = set()
        for i in range(self.tree_blocks.topLevelItemCount()):
            top = self.tree_blocks.topLevelItem(i)
            if top is None:
                continue
            for j in range(top.childCount()):
                ch = top.child(j)
                if ch is not None and ch.checkState(0) == Qt.CheckState.Checked:
                    uid = str(ch.data(0, Qt.ItemDataRole.UserRole) or "")
                    if uid:
                        sel.add(uid)
        self._selected_block_uids = sel
        self._recompute_bundle_and_sheets()

    def _on_block_selection_changed(self, current: QTreeWidgetItem | None, _prev: Any) -> None:
        if current is None:
            return
        buid = str(current.data(0, Qt.ItemDataRole.UserRole) or "")
        blk = self._find_block_by_uid(buid)
        ang = getattr(blk, "drawing_view_angles", None) if blk is not None else None
        if ang is not None:
            self.lbl_angle_info.setText(f"Ракурс: ({ang[0]:.1f}°, {ang[1]:.1f}°)")
        else:
            self.lbl_angle_info.setText(
                f"Ракурс: по умолчанию ({DEFAULT_DRAWING_ANGLES[0]:g}°, {DEFAULT_DRAWING_ANGLES[1]:g}°)"
            )

    def _find_block_by_uid(self, uid: str) -> Any:
        if not uid:
            return None
        for vp in self._collect_open_viewports():
            for b in getattr(vp, "blocks", None) or []:
                if str(getattr(b, "uid", "") or "") == uid:
                    return b
        return None

    def _apply_angle_preset(self) -> None:
        cur = self.tree_blocks.currentItem()
        if cur is None:
            return
        buid = str(cur.data(0, Qt.ItemDataRole.UserRole) or "")
        blk = self._find_block_by_uid(buid)
        if blk is None:
            return
        key = str(self.angle_preset_combo.currentData() or "iso_front_right")
        _lbl, angles = VIEW_ANGLE_PRESETS.get(key, ("", DEFAULT_DRAWING_ANGLES))
        blk.drawing_view_angles = (float(angles[0]), float(angles[1]))
        self._mark_project_modified()
        self._on_block_selection_changed(cur, None)
        self._recompute_bundle_and_sheets()

    def _capture_angles_for_selected_block(self) -> None:
        cur = self.tree_blocks.currentItem()
        buid = str(cur.data(0, Qt.ItemDataRole.UserRole) or "") if cur is not None else ""
        self._capture_angles_for_block_uid(buid)

    def _capture_angles_for_block_uid(self, block_uid: str) -> None:
        ws = getattr(self._mw, "workspace", None)
        vp = ws.current_viewport() if ws is not None else getattr(self._mw, "viewport", None)
        if vp is None:
            return
        angles = (round(float(getattr(vp, "rot_x", 22.0)), 1), round(float(getattr(vp, "rot_y", -32.0)), 1))
        blk = self._find_block_by_uid(block_uid)
        if blk is None:
            # Если выбран корень — пишем на корневой блок сцены
            for b in getattr(vp, "blocks", None) or []:
                if getattr(b, "is_root", False):
                    blk = b
                    break
        if blk is not None:
            blk.drawing_view_angles = angles
            self._mark_project_modified()
            self.lbl_angle_info.setText(f"Ракурс из 3D: ({angles[0]:.1f}°, {angles[1]:.1f}°)")
            self._recompute_bundle_and_sheets()

    def _mark_project_modified(self) -> None:
        if hasattr(self._mw, "is_modified"):
            self._mw.is_modified = True

    def _on_summary_item_toggled(self, item: QTableWidgetItem) -> None:
        if self._updating_tables or item.column() != 0:
            return
        key = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if not key:
            return
        if item.checkState() == Qt.CheckState.Checked:
            self._excluded_item_keys.discard(key)
        else:
            self._excluded_item_keys.add(key)
        self._recompute_bundle_and_sheets()

    # ── Управление профилями ──────────────────────────────────────────────────

    def _reload_profile_combo(self, active_id: str) -> None:
        self.profile_combo.blockSignals(True)
        try:
            self.profile_combo.clear()
            target_idx = 0
            for idx, p in enumerate(self._profiles):
                self.profile_combo.addItem(p.name, p.id)
                if p.id == active_id:
                    target_idx = idx
            self.profile_combo.setCurrentIndex(target_idx)
            self._active_profile = self._profiles[target_idx]
        finally:
            self.profile_combo.blockSignals(False)
        self._sync_profile_to_doc_checks()
        self.profile_tab.bind(self._profiles, self._active_profile)

    def _on_profile_selected(self) -> None:
        pid = str(self.profile_combo.currentData() or "")
        for p in self._profiles:
            if p.id == pid:
                self._active_profile = p
                break
        self._sync_profile_to_doc_checks()
        self.profile_tab.bind(self._profiles, self._active_profile)
        self._recompute_bundle_and_sheets()

    def _sync_profile_to_doc_checks(self) -> None:
        p = self._active_profile
        pairs = (
            (self.chk_asm_pdf, p.export_assembly_pdf),
            (self.chk_parts_pdf, p.export_parts_pdf),
            (self.chk_parts_xlsx, p.export_parts_xlsx),
            (self.chk_parts_csv, p.export_parts_csv),
            (self.chk_mat_xlsx, p.export_materials_xlsx),
            (self.chk_mat_pdf, p.export_materials_pdf),
            (self.chk_fst_xlsx, p.export_fasteners_xlsx),
        )
        for chk, val in pairs:
            chk.blockSignals(True)
            chk.setChecked(val)
            chk.blockSignals(False)

    def _sync_doc_checks_to_profile(self) -> None:
        p = self._active_profile
        p.export_assembly_pdf = self.chk_asm_pdf.isChecked()
        p.export_parts_pdf = self.chk_parts_pdf.isChecked()
        p.export_parts_xlsx = self.chk_parts_xlsx.isChecked()
        p.export_parts_csv = self.chk_parts_csv.isChecked()
        p.export_materials_xlsx = self.chk_mat_xlsx.isChecked()
        p.export_materials_pdf = self.chk_mat_pdf.isChecked()
        p.export_fasteners_xlsx = self.chk_fst_xlsx.isChecked()
        save_docs_profiles(self._profiles)

    def _on_profile_edited(self) -> None:
        save_docs_profiles(self._profiles)
        self._recompute_bundle_and_sheets()

    def _on_profiles_list_changed(self, next_active_id: str) -> None:
        save_docs_profiles(self._profiles)
        self._reload_profile_combo(next_active_id)
        self._recompute_bundle_and_sheets()

    def _on_preview_hidden_mode_changed(self, mode: str) -> None:
        self._active_profile.hidden_edges_mode = mode
        save_docs_profiles(self._profiles)
        self.profile_tab.bind(self._profiles, self._active_profile)
        self.preview_tab.render_current()

    # ── Экспорт пакета ────────────────────────────────────────────────────────

    def _pick_output_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Папка для сохранения документации", self.ed_out_dir.text())
        if chosen:
            self.ed_out_dir.setText(chosen)

    def _run_export(self) -> None:
        if self._bundle is None:
            return
        out_dir = self.ed_out_dir.text().strip()
        if not out_dir:
            self._pick_output_dir()
            out_dir = self.ed_out_dir.text().strip()
            if not out_dir:
                return
        try:
            res = export_docs_package(self._bundle, self._sheets, self._active_profile, out_dir)
        except Exception as exc:  # noqa: BLE001 — граница файлового экспорта PDF/XLSX
            _log.exception("Ошибка выгрузки пакета документации")
            QMessageBox.critical(self, "Ошибка выгрузки", f"Не удалось сформировать документы:\n{exc}")
            return

        files_txt = "\n".join(f"• {f.name}" for f in res.created_files) or "(ни одного файла не выбрано)"
        warn_txt = ("\n\nПредупреждения:\n" + "\n".join(res.warnings)) if res.warnings else ""
        QMessageBox.information(
            self,
            "Документация сформирована",
            f"Папка: {res.output_root}\n\nСоздано файлов ({len(res.created_files)}):\n{files_txt}{warn_txt}",
        )
        if self.chk_open_folder.isChecked() and res.output_root.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(res.output_root.resolve())))
