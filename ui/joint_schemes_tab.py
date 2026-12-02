# -*- coding: utf-8 -*-
"""Вкладка «Стыки» Конструктора фурнитуры: дерево групп/схем и редактор параметров стыка.

Компоновка повторяет привычную логику «Библиотеки материалов» слева (дерево групп,
подгрупп и пресетов с поиском и управлением) и параметры схемы стыка в стиле
БАЗИС-Мебельщика справа (основная/дополнительная фурнитура, тип схемы, отступ от краёв
в мм или %, смещение дополнительной фурнитуры, минимальные габариты и таблица
«Количество основной фурнитуры на длину стыка»).
"""

from __future__ import annotations

import json
from typing import Any, Callable

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QSizePolicy,
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.fastener_constructor import list_constructor_fasteners
from core.joint_schemes import (
    DEFAULT_LENGTH_TABLE_ROWS,
    SCHEME_TYPE_LABELS,
    SCHEME_TYPE_ORDER,
    FastenerRef,
    JointScheme,
    JointSchemeLibrary,
    LengthCountRule,
    compute_scheme_aux_positions_t,
    compute_scheme_main_positions_t,
    default_constructor_fastener_ref,
    load_joint_scheme_library,
    save_joint_scheme_library,
    validate_joint_scheme,
)
from ui.icon_utils import render_svg_icon
from ui.theme import current_theme

_ROLE_ITEM_KIND = Qt.ItemDataRole.UserRole
_ROLE_ITEM_ID = Qt.ItemDataRole.UserRole + 1
_ROLE_FASTENER_REF = Qt.ItemDataRole.UserRole + 2

_KIND_GROUP = "group"
_KIND_SCHEME = "scheme"


def _library_snapshot(lib: JointSchemeLibrary) -> str:
    """Канонический JSON-снимок библиотеки для определения несохранённых изменений."""
    data = lib.to_dict()
    data.pop("selected_scheme_id", None)
    return json.dumps(data, ensure_ascii=False, sort_keys=True)


def _format_num(val: float) -> str:
    f = float(val)
    if abs(f - round(f)) < 1e-6:
        return str(int(round(f)))
    return f"{f:g}"


def _collect_available_fasteners(
    constructor_fasteners: list[dict[str, Any]] | None = None,
) -> list[tuple[str, FastenerRef, str]]:
    """Собирает список доступной фурнитуры исключительно из Конструктора фурнитуры.

    Библиотека материалов намеренно не опрашивается: она хранит номенклатурные свойства
    (артикулы, цены) и не определяет геометрию сверления стыков.
    """
    raw_items = (
        list(constructor_fasteners)
        if constructor_fasteners is not None
        else list_constructor_fasteners()
    )
    items: list[tuple[str, FastenerRef, str]] = []
    seen_keys: set[tuple[str, str]] = set()

    for idx, raw in enumerate(raw_items, start=1):
        if not isinstance(raw, dict):
            continue
        ftype = str(raw.get("fastener_type") or raw.get("type") or "").strip().lower()
        name = str(raw.get("name") or f"Крепёж {idx}").strip()
        fid = str(raw.get("fastener_id") or f"ctor_conf_{idx}").strip()
        source = str(raw.get("type_label") or raw.get("source") or "Параметрическая").strip()
        d1_raw = raw.get("drill_face_diameter", raw.get("d1", raw.get("diameter", 8.0)))
        d1 = max(0.0, float(8.0 if d1_raw is None else d1_raw))
        h1_face = raw.get("drill_face_depth")
        d_edge_raw = raw.get("drill_edge_diameter", raw.get("d", raw.get("d2", 5.0)))
        d_edge = max(0.0, float(5.0 if d_edge_raw is None else d_edge_raw))
        h_edge_raw = raw.get("drill_edge_depth", raw.get("depth", 38.0))
        h_edge = max(0.0, float(38.0 if h_edge_raw is None else h_edge_raw))
        h_butt = raw.get("drill_butt_depth")
        eff_dia = float(raw.get("diameter", d1) or d1 or d_edge or 8.0)
        eff_dep = float(raw.get("depth", h_edge) or h_edge or 0.0)
        cam_d = raw.get("cam_diameter")
        cam_h = raw.get("cam_depth")
        cam_x = raw.get("cam_offset_x")
        edge_y = raw.get("edge_offset_y")
        face_a = raw.get("face_offset_a")
        ref = FastenerRef(
            fastener_id=fid,
            name=name,
            article="",
            diameter=eff_dia,
            depth=eff_dep,
            drill_face_diameter=d1,
            drill_face_depth=h1_face,
            drill_edge_diameter=d_edge,
            drill_edge_depth=h_edge,
            drill_butt_depth=h_butt,
            cam_diameter=cam_d,
            cam_depth=cam_h,
            cam_offset_x=cam_x,
            edge_offset_y=edge_y,
            face_offset_a=face_a,
        )
        key = (ref.fastener_id, ref.name)
        if key not in seen_keys:
            seen_keys.add(key)
            if ftype == "minifix" or (cam_d is not None and float(cam_d or 0.0) > 0):
                h1_s = f"{float(h1_face):g}" if h1_face is not None else "—"
                d2_s = f"{float(cam_d):g}" if cam_d is not None else "0"
                h2_s = f"{float(cam_h):g}" if cam_h is not None else "0"
                x_s = f"{float(cam_x):g}" if cam_x is not None else "0"
                params = f"D1={d1:g}×{h1_s} / D={d_edge:g}×{h_edge:g} / D2={d2_s}×{h2_s} / X={x_s} мм"
            elif ftype == "dowel" or fid.startswith("ctor_dowel_"):
                h_tot = float(raw.get("h", (float(h_butt) * 2.0) if h_butt is not None else 0.0) or 0.0)
                h1_s = f"{float(h1_face):g}" if h1_face is not None else "0"
                params = f"D={d1:g} / H={h_tot:g} / H1={h1_s} / H2={h_edge:g} мм"
            else:
                params = f"D1={d1:g} / D2={d_edge:g} / H1={h_edge:g} мм"
            items.append((source, ref, params))

    return items


class FastenerPickerDialog(QDialog):
    """Диалог выбора основной или дополнительной фурнитуры из Конструктора фурнитуры."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        title: str = "Выбор фурнитуры из Конструктора",
        constructor_fasteners: list[dict[str, Any]] | None = None,
        current_ref: FastenerRef | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(540, 380)
        self.resize(600, 420)

        self._all_items = _collect_available_fasteners(constructor_fasteners)
        self._selected_ref: FastenerRef | None = current_ref.clone() if current_ref and not current_ref.is_empty else None

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        search_row = QHBoxLayout()
        search_row.setContentsMargins(0, 0, 0, 0)
        search_row.setSpacing(6)
        self._search_lbl = QLabel("Поиск:")
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Наименование или параметры фурнитуры…")
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.textChanged.connect(self._rebuild_table)
        search_row.addWidget(self._search_lbl)
        search_row.addWidget(self._search_edit, 1)
        root.addLayout(search_row)

        self._table = QTableWidget(0, 3)
        self._table.setHorizontalHeaderLabels(["Источник", "Наименование", "Параметры сверления"])
        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self._table.verticalHeader().setVisible(False)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.itemDoubleClicked.connect(self._on_double_click)
        root.addWidget(self._table, 1)

        self._hint = QLabel(
            "Доступна параметрическая фурнитура из Конструктора (пользовательская фурнитура будет добавлена позже)."
        )
        root.addWidget(self._hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self._apply_theme()
        self._rebuild_table()

    def _apply_theme(self) -> None:
        c = current_theme()
        self._hint.setStyleSheet(f"color: {c.text_dim}; font-size: 11px;")

    def _rebuild_table(self) -> None:
        query = self._search_edit.text().strip().lower()
        filtered: list[tuple[str, FastenerRef, str]] = []
        for source, ref, params in self._all_items:
            if query:
                haystack = f"{source} {ref.name} {params}".lower()
                if query not in haystack:
                    continue
            filtered.append((source, ref, params))

        self._table.setRowCount(len(filtered))
        select_row = 0
        for row_idx, (source, ref, params) in enumerate(filtered):
            it_src = QTableWidgetItem(source)
            it_src.setData(_ROLE_FASTENER_REF, ref)
            it_name = QTableWidgetItem(ref.name)
            it_par = QTableWidgetItem(params)
            self._table.setItem(row_idx, 0, it_src)
            self._table.setItem(row_idx, 1, it_name)
            self._table.setItem(row_idx, 2, it_par)
            if self._selected_ref is not None and (
                (self._selected_ref.fastener_id and ref.fastener_id == self._selected_ref.fastener_id)
                or (self._selected_ref.name and ref.name == self._selected_ref.name)
            ):
                select_row = row_idx
        if filtered:
            self._table.selectRow(select_row)

    def _current_row_ref(self) -> FastenerRef | None:
        row = self._table.currentRow()
        if row < 0 or row >= self._table.rowCount():
            return None
        it = self._table.item(row, 0)
        if it is None:
            return None
        ref = it.data(_ROLE_FASTENER_REF)
        return ref.clone() if isinstance(ref, FastenerRef) else None

    def _on_double_click(self, _item: QTableWidgetItem) -> None:
        self._on_accept()

    def _on_accept(self) -> None:
        ref = self._current_row_ref()
        if ref is None:
            return
        self._selected_ref = ref
        self.accept()

    def selected_fastener_ref(self) -> FastenerRef | None:
        return self._selected_ref.clone() if self._selected_ref is not None else None


class JointSchemePickerDialog(QDialog):
    """Диалог выбора схемы стыка из дерева библиотеки (для замены стыка по кнопке «...»)."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        title: str = "Выбор схемы стыка",
        library: JointSchemeLibrary | None = None,
        current_scheme_id: str = "",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(460, 420)
        self.resize(500, 460)

        self._library: JointSchemeLibrary = (
            library.clone() if library is not None else load_joint_scheme_library()
        )
        self._current_scheme_id: str = str(current_scheme_id or "").strip()
        self._selected_scheme: JointScheme | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        search_row = QHBoxLayout()
        search_row.setContentsMargins(0, 0, 0, 0)
        search_row.setSpacing(6)
        self._search_lbl = QLabel("Поиск:")
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Поиск схемы стыка…")
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.textChanged.connect(self._rebuild_tree)
        search_row.addWidget(self._search_lbl)
        search_row.addWidget(self._search_edit, 1)
        root.addLayout(search_row)

        self._tree = QTreeWidget()
        self._tree.setHeaderHidden(True)
        self._tree.setIndentation(16)
        self._tree.setIconSize(QSize(15, 15))
        self._tree.setAnimated(False)
        self._tree.currentItemChanged.connect(self._on_current_changed)
        self._tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        root.addWidget(self._tree, 1)

        self._summary_lbl = QLabel("Выберите схему стыка из списка.")
        self._summary_lbl.setWordWrap(True)
        root.addWidget(self._summary_lbl)

        self._buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self._buttons.accepted.connect(self._on_accept)
        self._buttons.rejected.connect(self.reject)
        root.addWidget(self._buttons)

        self._apply_theme()
        self._rebuild_tree()

    def _apply_theme(self) -> None:
        c = current_theme()
        self._summary_lbl.setStyleSheet(f"color: {c.text_dim}; font-size: 11px;")

    def _rebuild_tree(self) -> None:
        c = current_theme()
        ico_group = render_svg_icon("action_folder.svg", c.text_dim, 15)
        ico_scheme = render_svg_icon("struct_joint_scheme.svg", c.accent, 15)

        query = self._search_edit.text().strip().lower()
        matching_ids: set[str] | None = None
        if query:
            matching_ids = {s.id for s in self._library.find_schemes(query)}

        self._tree.blockSignals(True)
        self._tree.clear()
        target_item: QTreeWidgetItem | None = None
        first_scheme_item: QTreeWidgetItem | None = None

        def _populate(parent_widget: QTreeWidget | QTreeWidgetItem, parent_gid: str | None) -> bool:
            nonlocal target_item, first_scheme_item
            added_any = False
            for grp in self._library.list_child_groups(parent_gid):
                g_item = QTreeWidgetItem([grp.name])
                if ico_group is not None:
                    g_item.setIcon(0, ico_group)
                g_item.setData(0, _ROLE_ITEM_KIND, _KIND_GROUP)
                g_item.setData(0, _ROLE_ITEM_ID, grp.id)

                has_sub = _populate(g_item, grp.id)
                has_schemes = False
                for sch in self._library.list_schemes_in_group(grp.id):
                    if matching_ids is not None and sch.id not in matching_ids:
                        continue
                    s_item = QTreeWidgetItem(g_item, [sch.name])
                    if ico_scheme is not None:
                        s_item.setIcon(0, ico_scheme)
                    s_item.setData(0, _ROLE_ITEM_KIND, _KIND_SCHEME)
                    s_item.setData(0, _ROLE_ITEM_ID, sch.id)
                    has_schemes = True
                    if first_scheme_item is None:
                        first_scheme_item = s_item
                    if self._current_scheme_id and sch.id == self._current_scheme_id:
                        target_item = s_item

                if matching_ids is None or has_sub or has_schemes or (query in grp.name.lower()):
                    if isinstance(parent_widget, QTreeWidget):
                        parent_widget.addTopLevelItem(g_item)
                    else:
                        parent_widget.addChild(g_item)
                    g_item.setExpanded(True)
                    added_any = True
            return added_any

        _populate(self._tree, None)

        chosen = target_item or first_scheme_item
        if chosen is not None:
            self._tree.setCurrentItem(chosen)
        self._tree.blockSignals(False)
        self._sync_selection_state()

    def _current_scheme(self) -> JointScheme | None:
        it = self._tree.currentItem()
        if it is None:
            return None
        if str(it.data(0, _ROLE_ITEM_KIND) or "") != _KIND_SCHEME:
            return None
        sid = str(it.data(0, _ROLE_ITEM_ID) or "")
        return self._library.get_scheme(sid)

    def _sync_selection_state(self) -> None:
        sch = self._current_scheme()
        ok_btn = self._buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setEnabled(sch is not None)
        if sch is None:
            self._summary_lbl.setText("Выберите схему стыка из списка.")
            return
        parts = [
            f"Основная: {sch.main_fastener.display_label()}",
            f"Отступ: {_format_num(sch.edge_offset_mm)} {'%' if sch.edge_offset_percent else 'мм'}",
        ]
        if sch.step_multiple_mm > 1e-6:
            parts.append(f"Кратность шага: {_format_num(sch.step_multiple_mm)} мм")
        if sch.has_aux_fastener() and sch.aux_fastener is not None:
            parts.append(f"Доп.: {sch.aux_fastener.display_label()} (+{_format_num(sch.aux_offset_mm)} мм)")
        self._summary_lbl.setText("  ·  ".join(parts))

    def _on_current_changed(
        self, _current: QTreeWidgetItem | None, _previous: QTreeWidgetItem | None
    ) -> None:
        self._sync_selection_state()

    def _on_item_double_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        if item is not None and str(item.data(0, _ROLE_ITEM_KIND) or "") == _KIND_SCHEME:
            self._on_accept()

    def _on_accept(self) -> None:
        sch = self._current_scheme()
        if sch is None:
            return
        self._selected_scheme = sch.clone(new_id=False)
        self.accept()

    def selected_scheme(self) -> JointScheme | None:
        return self._selected_scheme.clone(new_id=False) if self._selected_scheme is not None else None


class JointSchemesTab(QWidget):
    """Вкладка «Стыки» в Конструкторе фурнитуры: дерево пресетов слева и редактор схемы справа."""

    dirty_changed = pyqtSignal(bool)
    scheme_activated = pyqtSignal(object)  # двойной клик по схеме в дереве -> JointScheme

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        get_constructor_fasteners: Callable[[], list[dict[str, Any]]] | None = None,
        library: JointSchemeLibrary | None = None,
    ) -> None:
        super().__init__(parent)
        self._get_constructor_fasteners = get_constructor_fasteners
        self._library: JointSchemeLibrary = (
            library.clone() if library is not None else load_joint_scheme_library()
        )
        self._saved_snapshot: str = _library_snapshot(self._library)
        self._current_scheme_id: str = self._library.selected_scheme_id
        self._syncing_editor: bool = False
        self._last_error: str = ""

        self._build_ui()
        self.refresh_theme()
        self._rebuild_tree(select_scheme_id=self._current_scheme_id)
        self._load_scheme_into_editor(self.selected_scheme())
        self._emit_dirty_state()

    # ── UI construction ─────────────────────────────────────────────

    def _build_ui(self) -> None:
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self._splitter = QSplitter(Qt.Orientation.Horizontal)
        self._splitter.setChildrenCollapsible(False)

        self._splitter.addWidget(self._build_left_pane())
        self._splitter.addWidget(self._build_right_pane())
        self._splitter.setStretchFactor(0, 0)
        self._splitter.setStretchFactor(1, 1)
        # Пропорции под комфортную ширину редактора; итог подгоняется родителем
        self._splitter.setSizes([250, 780])

        outer.addWidget(self._splitter, 1)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def _build_left_pane(self) -> QWidget:
        self._left_pane = QFrame()
        self._left_pane.setObjectName("jointSchemesLeftPane")
        self._left_pane.setMinimumWidth(200)
        self._left_pane.setMaximumWidth(320)

        lay = QVBoxLayout(self._left_pane)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        self._tree_title = QLabel("Пресеты стыков")
        lay.addWidget(self._tree_title)

        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Поиск схем стыков…")
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.textChanged.connect(self._on_search_changed)
        lay.addWidget(self._search_edit)

        self._tree = QTreeWidget()
        self._tree.setHeaderHidden(True)
        self._tree.setIndentation(16)
        self._tree.setIconSize(QSize(16, 16))
        self._tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._tree.customContextMenuRequested.connect(self._show_tree_context_menu)
        self._tree.currentItemChanged.connect(self._on_tree_current_changed)
        self._tree.itemDoubleClicked.connect(self._on_tree_item_double_clicked)
        lay.addWidget(self._tree, 1)

        # Компактные кнопки управления деревом (как в Библиотеке материалов)
        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setSpacing(4)
        self.btn_add_group = QPushButton("Группа")
        self.btn_add_group.setToolTip("Создать корневую группу схем")
        self.btn_add_subgroup = QPushButton("Подгруппа")
        self.btn_add_subgroup.setToolTip("Создать подгруппу в выбранной группе")
        self.btn_add_scheme = QPushButton("Схема")
        self.btn_add_scheme.setToolTip("Создать новую схему стыка в выбранной группе")
        self.btn_add_group.clicked.connect(lambda: self._add_group(as_subgroup=False))
        self.btn_add_subgroup.clicked.connect(lambda: self._add_group(as_subgroup=True))
        self.btn_add_scheme.clicked.connect(self._add_scheme)
        row1.addWidget(self.btn_add_group)
        row1.addWidget(self.btn_add_subgroup)
        row1.addWidget(self.btn_add_scheme)
        lay.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(4)
        self.btn_dup_scheme = QPushButton("Копия")
        self.btn_dup_scheme.setToolTip("Дублировать выбранную схему стыка")
        self.btn_rename = QPushButton("Переим.")
        self.btn_rename.setToolTip("Переименовать выбранную группу или схему")
        self.btn_delete = QPushButton("Удалить")
        self.btn_delete.setToolTip("Удалить выбранную схему или группу")
        self.btn_dup_scheme.clicked.connect(self._duplicate_current_scheme)
        self.btn_rename.clicked.connect(self._rename_selected_item)
        self.btn_delete.clicked.connect(self._delete_selected_item)
        row2.addWidget(self.btn_dup_scheme)
        row2.addWidget(self.btn_rename)
        row2.addWidget(self.btn_delete)
        lay.addLayout(row2)

        for b in (
            self.btn_add_group,
            self.btn_add_subgroup,
            self.btn_add_scheme,
            self.btn_dup_scheme,
            self.btn_rename,
            self.btn_delete,
        ):
            b.setFixedHeight(26)
            b.setIconSize(QSize(14, 14))

        return self._left_pane

    def _build_right_pane(self) -> QWidget:
        self._right_pane = QWidget()
        root = QVBoxLayout(self._right_pane)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(8)

        # Область прокрутки для редактора параметров схемы (как в БАЗИС-Мебельщике)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setMinimumHeight(280)
        scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._editor_container = QWidget()
        editor_cols = QHBoxLayout(self._editor_container)
        editor_cols.setContentsMargins(0, 0, 0, 0)
        editor_cols.setSpacing(14)

        # ── Левая подколонка: основные параметры схемы ──────────────
        form_wrap = QWidget()
        form_v = QVBoxLayout(form_wrap)
        form_v.setContentsMargins(0, 0, 0, 0)
        form_v.setSpacing(8)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        def _form_label(text: str) -> QLabel:
            lbl = QLabel(text)
            lbl.setWordWrap(True)
            lbl.setMinimumWidth(140)
            lbl.setMaximumWidth(240)
            return lbl

        # 1. Наименование схемы
        self.edit_name = QLineEdit()
        self.edit_name.setPlaceholderText("Например: Конфирмат 16 мм., (симетр.-50 мм.)")
        self.edit_name.textChanged.connect(self._on_editor_changed)
        form.addRow(_form_label("Наименование схемы:"), self.edit_name)

        # 2. Основная фурнитура + чекбокс «Сохранять модель фурнитуры в параметрах схемы»
        main_row = QHBoxLayout()
        main_row.setContentsMargins(0, 0, 0, 0)
        main_row.setSpacing(4)
        self.edit_main_fastener = QLineEdit()
        self.edit_main_fastener.setReadOnly(True)
        self.edit_main_fastener.setPlaceholderText("(не выбрана)")
        self.btn_pick_main = QToolButton()
        self.btn_pick_main.setText("...")
        self.btn_pick_main.setFixedSize(28, 26)
        self.btn_pick_main.setToolTip("Выбрать основную фурнитуру")
        self.btn_pick_main.clicked.connect(self._pick_main_fastener)
        main_row.addWidget(self.edit_main_fastener, 1)
        main_row.addWidget(self.btn_pick_main)
        form.addRow(_form_label("Основная фурнитура:"), main_row)

        self.chk_save_model = QCheckBox("Сохранять модель фурнитуры в параметрах схемы")
        self.chk_save_model.toggled.connect(self._on_editor_changed)
        form.addRow("", self.chk_save_model)

        # 3. Дополнительная фурнитура
        aux_row = QHBoxLayout()
        aux_row.setContentsMargins(0, 0, 0, 0)
        aux_row.setSpacing(4)
        self.edit_aux_fastener = QLineEdit()
        self.edit_aux_fastener.setReadOnly(True)
        self.edit_aux_fastener.setPlaceholderText("(отсутствует)")
        self.btn_pick_aux = QToolButton()
        self.btn_pick_aux.setText("...")
        self.btn_pick_aux.setFixedSize(28, 26)
        self.btn_pick_aux.setToolTip("Выбрать дополнительную фурнитуру (например, шкант)")
        self.btn_pick_aux.clicked.connect(self._pick_aux_fastener)
        self.btn_clear_aux = QToolButton()
        self.btn_clear_aux.setFixedSize(26, 26)
        self.btn_clear_aux.setIconSize(QSize(14, 14))
        self.btn_clear_aux.setToolTip("Убрать дополнительную фурнитуру")
        self.btn_clear_aux.clicked.connect(self._clear_aux_fastener)
        aux_row.addWidget(self.edit_aux_fastener, 1)
        aux_row.addWidget(self.btn_pick_aux)
        aux_row.addWidget(self.btn_clear_aux)
        form.addRow(_form_label("Дополнительная фурнитура:"), aux_row)

        # 4. Тип схемы
        self.combo_scheme_type = QComboBox()
        for key in SCHEME_TYPE_ORDER:
            self.combo_scheme_type.addItem(SCHEME_TYPE_LABELS[key], key)
        self.combo_scheme_type.currentIndexChanged.connect(self._on_editor_changed)
        form.addRow(_form_label("Тип схемы:"), self.combo_scheme_type)

        # 5. Фиксированный отступ от краев + В % от длины стыка
        off_row = QHBoxLayout()
        off_row.setContentsMargins(0, 0, 0, 0)
        off_row.setSpacing(8)
        self.spin_edge_offset = QDoubleSpinBox()
        self.spin_edge_offset.setRange(0.0, 2000.0)
        self.spin_edge_offset.setDecimals(1)
        self.spin_edge_offset.setSingleStep(5.0)
        self.spin_edge_offset.setSuffix(" мм")
        self.spin_edge_offset.setMinimumWidth(110)
        self.spin_edge_offset.valueChanged.connect(self._on_editor_changed)

        self.chk_edge_percent = QCheckBox("В % от длины стыка")
        self.chk_edge_percent.toggled.connect(self._on_edge_percent_toggled)

        off_row.addWidget(self.spin_edge_offset)
        off_row.addWidget(self.chk_edge_percent)
        off_row.addStretch(1)
        form.addRow(_form_label("Фиксированный отступ от краев:"), off_row)

        # 6. Фиксировать отступ
        self.chk_fix_offset = QCheckBox("Фиксировать отступ")
        self.chk_fix_offset.toggled.connect(self._on_editor_changed)
        form.addRow("", self.chk_fix_offset)

        # 6а. Кратность шага основной фурнитуры
        self.spin_step_multiple = QDoubleSpinBox()
        self.spin_step_multiple.setRange(0.0, 2000.0)
        self.spin_step_multiple.setDecimals(1)
        self.spin_step_multiple.setSingleStep(1.0)
        self.spin_step_multiple.setSuffix(" мм")
        self.spin_step_multiple.setMinimumWidth(110)
        self.spin_step_multiple.setToolTip(
            "Кратность шага между соседними основными крепежами (0 — без кратности, например 32 мм)"
        )
        self.spin_step_multiple.valueChanged.connect(self._on_editor_changed)
        form.addRow(_form_label("Кратность шага основной фурнитуры:"), self.spin_step_multiple)

        # 7. Динамический блок дополнительной фурнитуры (виден только если выбрана доп. фурнитура)
        self._aux_settings_box = QWidget()
        aux_form = QFormLayout(self._aux_settings_box)
        aux_form.setContentsMargins(0, 2, 0, 2)
        aux_form.setHorizontalSpacing(10)
        aux_form.setVerticalSpacing(6)

        self.spin_aux_offset = QDoubleSpinBox()
        self.spin_aux_offset.setRange(1.0, 500.0)
        self.spin_aux_offset.setDecimals(1)
        self.spin_aux_offset.setSingleStep(1.0)
        self.spin_aux_offset.setSuffix(" мм")
        self.spin_aux_offset.setMinimumWidth(110)
        self.spin_aux_offset.setToolTip(
            "Смещение дополнительной фурнитуры от основной к центру стыка (мм)"
        )
        self.spin_aux_offset.valueChanged.connect(self._on_editor_changed)
        aux_form.addRow(_form_label("Смещение дополнительной фурнитуры от основной:"), self.spin_aux_offset)

        self.chk_aux_sym_pair = QCheckBox("1-2 дополнительной фурнитуры симметрично")
        self.chk_aux_sym_pair.setToolTip(
            "Для основной фурнитуры в центре стыка ставить 2 доп. крепежа симметрично по обе стороны"
        )
        self.chk_aux_sym_pair.toggled.connect(self._on_editor_changed)
        aux_form.addRow("", self.chk_aux_sym_pair)

        # 8. Минимальные длина и ширина стыка для установки
        min_form = QFormLayout()
        min_form.setContentsMargins(0, 0, 0, 0)
        min_form.setHorizontalSpacing(10)
        min_form.setVerticalSpacing(8)

        self.spin_min_length = QDoubleSpinBox()
        self.spin_min_length.setRange(0.0, 5000.0)
        self.spin_min_length.setDecimals(1)
        self.spin_min_length.setSingleStep(10.0)
        self.spin_min_length.setSuffix(" мм")
        self.spin_min_length.setMinimumWidth(110)
        self.spin_min_length.valueChanged.connect(self._on_editor_changed)
        min_form.addRow(_form_label("Минимальная длина стыка для установки:"), self.spin_min_length)

        self.spin_min_width = QDoubleSpinBox()
        self.spin_min_width.setRange(0.0, 500.0)
        self.spin_min_width.setDecimals(1)
        self.spin_min_width.setSingleStep(1.0)
        self.spin_min_width.setSuffix(" мм")
        self.spin_min_width.setMinimumWidth(110)
        self.spin_min_width.valueChanged.connect(self._on_editor_changed)
        min_form.addRow(_form_label("Минимальная ширина стыка для установки:"), self.spin_min_width)

        form_v.addLayout(form)
        form_v.addWidget(self._aux_settings_box)
        form_v.addLayout(min_form)
        form_v.addStretch(1)

        editor_cols.addWidget(form_wrap, 3)

        # ── Правая подколонка: таблица «Количество основной фурнитуры на длину стыка» ──
        rules_box = QWidget()
        rules_box.setMinimumWidth(170)
        rules_box.setMaximumWidth(260)
        rules_v = QVBoxLayout(rules_box)
        rules_v.setContentsMargins(0, 0, 0, 0)
        rules_v.setSpacing(6)

        self._rules_title = QLabel("Количество основной\nфурнитуры на длину стыка")
        self._rules_title.setWordWrap(True)
        rules_v.addWidget(self._rules_title)

        self.rules_table = QTableWidget(DEFAULT_LENGTH_TABLE_ROWS, 2)
        self.rules_table.setHorizontalHeaderLabels(["Длина", "Кол-во"])
        rhdr = self.rules_table.horizontalHeader()
        rhdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        rhdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.rules_table.verticalHeader().setVisible(False)
        self.rules_table.setAlternatingRowColors(True)
        self.rules_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.rules_table.itemChanged.connect(self._on_rules_table_changed)
        rules_v.addWidget(self.rules_table, 1)

        rules_btns = QHBoxLayout()
        rules_btns.setContentsMargins(0, 0, 0, 0)
        rules_btns.setSpacing(4)
        self.btn_add_rule = QPushButton("Строка")
        self.btn_add_rule.setFixedHeight(24)
        self.btn_add_rule.setIconSize(QSize(13, 13))
        self.btn_add_rule.setToolTip("Добавить строку в таблицу длин стыка")
        self.btn_add_rule.clicked.connect(self._add_rule_row)
        rules_btns.addWidget(self.btn_add_rule)
        rules_btns.addStretch(1)
        rules_v.addLayout(rules_btns)

        editor_cols.addWidget(rules_box, 1)

        scroll.setWidget(self._editor_container)
        root.addWidget(scroll, 1)

        # ── Нижняя строка: предпросмотр расчёта / валидация + кнопка Сохранить ──
        bottom_row = QHBoxLayout()
        bottom_row.setContentsMargins(0, 4, 0, 0)
        bottom_row.setSpacing(8)
        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        self.btn_save = QPushButton("Сохранить")
        self.btn_save.setFixedHeight(28)
        self.btn_save.setToolTip("Сохранить библиотеку схем стыков (Ctrl+S)")
        self.btn_save.clicked.connect(self.save_library)
        bottom_row.addWidget(self.status_label, 1)
        bottom_row.addWidget(self.btn_save)
        root.addLayout(bottom_row)

        return self._right_pane

    # ── Theme adaptation ────────────────────────────────────────────

    def refresh_theme(self) -> None:
        """Обновляет цвета и SVG-иконки под текущую тему приложения (light / dark)."""
        c = current_theme()
        is_dark = c.name == "dark"
        input_border = c.input_border

        self._left_pane.setStyleSheet(
            f"""
            QFrame#jointSchemesLeftPane {{
                background: {c.bg_alt};
                border-right: 1px solid {c.border};
            }}
            QFrame#jointSchemesLeftPane QTreeWidget {{
                background-color: {c.bg_input};
                color: {c.text};
                border: 1px solid {input_border};
                border-radius: 3px;
                outline: none;
            }}
            QFrame#jointSchemesLeftPane QTreeWidget::item:selected {{
                background-color: {c.select_bg};
                color: {c.select_fg};
            }}
            QFrame#jointSchemesLeftPane QLineEdit {{
                background-color: {c.bg_input};
                color: {c.text};
                border: 1px solid {input_border};
                border-radius: 3px;
                padding: 3px 6px;
            }}
            QFrame#jointSchemesLeftPane QPushButton {{
                background-color: {c.bg_panel};
                color: {c.text};
                border: 1px solid {input_border};
                border-radius: 3px;
                padding: 3px 6px;
            }}
            QFrame#jointSchemesLeftPane QPushButton:hover {{
                background-color: {c.bg_input};
                border-color: {c.accent};
            }}
            """
        )
        self._tree_title.setStyleSheet(f"color: {c.text_title}; font-weight: 600;")
        self._rules_title.setStyleSheet(f"color: {c.text_dim}; font-weight: 600;")

        # Редактор справа: поля и таблица правил в общем стиле
        if hasattr(self, "_right_pane"):
            self._right_pane.setStyleSheet(
                f"""
                QLineEdit, QComboBox, QDoubleSpinBox {{
                    background-color: {c.bg_input};
                    color: {c.text};
                    border: 1px solid {input_border};
                    border-radius: 3px;
                    padding: 3px 6px;
                }}
                QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus {{
                    border: 1px solid {c.accent};
                }}
                QTableWidget {{
                    background-color: {c.bg_input};
                    alternate-background-color: {c.bg if is_dark else c.bg_panel};
                    color: {c.text};
                    border: 1px solid {input_border};
                    border-radius: 3px;
                    gridline-color: {c.border};
                    outline: none;
                }}
                QTableWidget::item:selected {{
                    background-color: {c.select_bg};
                    color: {c.select_fg};
                }}
                QHeaderView::section {{
                    background-color: {c.bg_alt};
                    color: {c.text};
                    border: none;
                    border-right: 1px solid {c.border};
                    border-bottom: 1px solid {c.border};
                    padding: 3px 6px;
                }}
                QToolButton {{
                    background-color: {c.bg_panel};
                    border: 1px solid {input_border};
                    border-radius: 3px;
                }}
                QToolButton:hover {{
                    background-color: {c.bg_input};
                    border-color: {c.accent};
                }}
                QPushButton {{
                    background-color: {c.bg_panel};
                    color: {c.text};
                    border: 1px solid {input_border};
                    border-radius: 3px;
                    padding: 4px 10px;
                }}
                QPushButton:hover {{
                    background-color: {c.bg_input};
                    border-color: {c.accent};
                }}
                QCheckBox {{
                    color: {c.text};
                    spacing: 6px;
                }}
                """
            )

        self.btn_add_group.setIcon(render_svg_icon("action_add.svg", c.text, size=14))
        self.btn_add_subgroup.setIcon(render_svg_icon("action_subgroup.svg", c.text, size=14))
        self.btn_add_scheme.setIcon(render_svg_icon("struct_joint_scheme.svg", c.text, size=14))
        self.btn_dup_scheme.setIcon(render_svg_icon("tool_duplicate.svg", c.text, size=14))
        self.btn_rename.setIcon(render_svg_icon("action_edit.svg", c.text, size=14))
        self.btn_delete.setIcon(render_svg_icon("action_delete.svg", c.text, size=14))
        self.btn_clear_aux.setIcon(render_svg_icon("action_clear.svg", c.text, size=14))
        self.btn_add_rule.setIcon(render_svg_icon("action_add.svg", c.text, size=13))

        self._recolor_tree_icons()
        self._update_status_line()

    def _recolor_tree_icons(self) -> None:
        c = current_theme()
        folder_ic = render_svg_icon("action_folder.svg", c.text_dim, size=16)
        scheme_ic = render_svg_icon("struct_joint_scheme.svg", c.accent_soft, size=16)

        def _visit(item: QTreeWidgetItem) -> None:
            kind = item.data(0, _ROLE_ITEM_KIND)
            if kind == _KIND_GROUP:
                item.setIcon(0, folder_ic)
            elif kind == _KIND_SCHEME:
                item.setIcon(0, scheme_ic)
            for idx in range(item.childCount()):
                _visit(item.child(idx))

        for i in range(self._tree.topLevelItemCount()):
            top = self._tree.topLevelItem(i)
            if top is not None:
                _visit(top)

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
