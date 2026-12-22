# -*- coding: utf-8 -*-
"""Диалоги выбора фурнитуры и схем крепежа для вкладки «Стыки»."""

from __future__ import annotations
import json
from typing import Any
from PyQt6.QtCore import (
    QSize,
    Qt,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)
from domain.fastener_constructor import list_constructor_fasteners
from domain.joint_schemes import (
    FastenerRef,
    JointScheme,
    JointSchemeLibrary,
    load_joint_scheme_library,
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
        sp_y = raw.get("shelf_pin_offset_y")
        hinge_params = raw.get("hinge_params")
        cb_params = raw.get("corner_bracket_params")
        dm_params = raw.get("double_minifix_params")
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
            shelf_pin_offset_y=sp_y,
            hinge_params=dict(hinge_params) if isinstance(hinge_params, dict) else None,
            corner_bracket_params=dict(cb_params) if isinstance(cb_params, dict) else None,
            double_minifix_params=dict(dm_params) if isinstance(dm_params, dict) else None,
        )
        key = (ref.fastener_id, ref.name)
        if key not in seen_keys:
            seen_keys.add(key)
            if ftype == "hinge" or fid.startswith("ctor_hinge_") or ref.is_hinge:
                hp = ref.hinge_params or {}
                d_s = f"{float(hp.get('d', d1)):g}"
                h_s = f"{float(hp.get('h', h1_face or 0.0)):g}"
                y_s = f"{float(hp.get('y', 0.0)):g}"
                x1_v = float(hp.get("x1", 0.0) or 0.0)
                x2_v = float(hp.get("x2", 0.0) or 0.0)
                x3_v = float(hp.get("x3", 0.0) or 0.0)
                a2_v = float(hp.get("a2", 0.0) or 0.0)
                x_bits: list[str] = []
                if x1_v > 0.05:
                    x_bits.append(f"X1={x1_v:g}")
                if x2_v > 0.05:
                    x_bits.append(f"X2={x2_v:g}")
                if x3_v > 0.05:
                    x_bits.append(f"X3={x3_v:g}")
                if a2_v > 0.05 and x2_v > 0.05:
                    x_bits.append(f"A2={a2_v:g}")
                x_tail = (" / " + ", ".join(x_bits)) if x_bits else ""
                params = f"Ø{d_s}×{h_s} / Y={y_s}{x_tail} мм"
            elif ftype == "corner_bracket" or fid.startswith("ctor_corner_bracket_") or ref.is_corner_bracket:
                cb = ref.corner_bracket_params or {}

                def _w_lbl(idx: int, params_map: dict) -> str:
                    s = "1" if idx == 1 else "2"
                    wd = float(params_map.get(f"d{s}", 0.0) or 0.0)
                    wh = float(params_map.get(f"h{s}", 0.0) or 0.0)
                    wn = int(round(float(params_map.get(f"n{s}", 0.0) or 0.0)))
                    wb = float(params_map.get(f"b{s}", 0.0) or 0.0)
                    if wd <= 0 or wh <= 0 or wn <= 0:
                        return f"К{idx}: выкл"
                    rows_cnt = 2 if wb > 0.05 else 1
                    cnt_s = f"{wn}×2" if rows_cnt == 2 else f"{wn}"
                    return f"К{idx}: Ø{wd:g}×{wh:g} ({cnt_s})"

                params = f"{_w_lbl(1, cb)} | {_w_lbl(2, cb)} мм"
            elif ftype == "double_minifix" or fid.startswith("ctor_double_minifix_") or ref.is_double_minifix:
                dm = ref.double_minifix_params or {}
                dm_d = float(dm.get("d", d_edge) or 0.0)
                dm_h = float(dm.get("h", eff_dep) or 0.0)
                dm_d1 = float(dm.get("d1", d1) or 0.0)
                dm_h1 = float(dm.get("h1", h1_face or 0.0) or 0.0)
                dm_a = float(dm.get("a", 0.0) or 0.0)
                params = f"Ø{dm_d:g}×{dm_h:g} / чашка Ø{dm_d1:g}×{dm_h1:g} / A={dm_a:g} мм"
            elif ftype == "minifix" or (cam_d is not None and float(cam_d or 0.0) > 0):
                h1_s = f"{float(h1_face):g}" if h1_face is not None else "—"
                d2_s = f"{float(cam_d):g}" if cam_d is not None else "0"
                h2_s = f"{float(cam_h):g}" if cam_h is not None else "0"
                x_s = f"{float(cam_x):g}" if cam_x is not None else "0"
                params = f"D1={d1:g}×{h1_s} / D={d_edge:g}×{h_edge:g} / D2={d2_s}×{h2_s} / X={x_s} мм"
            elif ftype == "dowel" or fid.startswith("ctor_dowel_"):
                h_tot = float(raw.get("h", (float(h_butt) * 2.0) if h_butt is not None else 0.0) or 0.0)
                h1_s = f"{float(h1_face):g}" if h1_face is not None else "0"
                params = f"D={d1:g} / H={h_tot:g} / H1={h1_s} / H2={h_edge:g} мм"
            elif ftype == "shelf_pin" or fid.startswith("ctor_shelf_pin_") or ref.is_shelf_pin:
                h1_s = f"{float(h1_face):g}" if h1_face is not None else f"{eff_dep:g}"
                y_val = (
                    ref.shelf_pin_offset_y
                    if ref.shelf_pin_offset_y is not None
                    else float(raw.get("y", 0.0) or 0.0)
                )
                params = f"D={d1:g} / H={h1_s} / Y={y_val:g} мм"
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
        if hdr is not None:
            hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
            hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        vhdr = self._table.verticalHeader()
        if vhdr is not None:
            vhdr.setVisible(False)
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
