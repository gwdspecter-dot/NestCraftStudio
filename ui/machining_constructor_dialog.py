"""Конструктор обработок панели (скругления, фаски, пазы, вырезы, угловые L-вырезы).

Макет повторяет Конструктор параметрической фурнитуры:
  ┌────┬──────────────────────┬───────────────────┐
  │ ик │   CAD-схема размеров │  3D предпросмотр  │
  │ он │   таблица пресетов   │                   │
  │ ки │   строка формул (fx) │                   │
  │    │   [+][×][Копия][Сохр]│                   │
  └────┴──────────────────────┴───────────────────┘
При нажатии «OK» диалог сохраняет таблицу, закрывается и передаёт параметры
выбранной схемы в интерактивный 3D-режим вьюпорта.
"""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from PyQt6.QtCore import QByteArray, QEvent, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from domain.machining_constructor import (
    CHOICE_LABELS,
    MACHINING_COLUMNS,
    MACHINING_TYPE_ORDER,
    MACHINING_TYPE_TITLES,
    MachiningPresetRow,
    apply_machining_cell_input,
    load_machining_rows,
    preset_to_placement_spec,
    recalculate_machining_row,
    reset_machining_rows,
    save_machining_rows,
    validate_machining_row,
)
from ui.machining_preview3d import (
    MACHINING_ICONS_DIR,
    SCHEME_FILES_BY_KIND,
    MachiningPreview3D,
)
from ui.theme import current_theme

_FORMULA_ROLE = int(Qt.ItemDataRole.UserRole) + 1
_FIELD_ROLE = int(Qt.ItemDataRole.UserRole) + 2
_SVG_HEX_RE = re.compile(r"#[0-9a-fA-F]{6}(?![0-9a-fA-F])")
_BASE_TITLE = "Конструктор обработок панели"

_TYPE_BUTTONS: tuple[tuple[str, str, str], ...] = (
    ("corner_fillet", "Скругление угла", "corner_fillet.svg"),
    ("corner_chamfer", "Скос / фаска угла", "corner_chamfer.svg"),
    ("groove", "Паз (пласть / торец)", "groove.svg"),
    ("rect_cutout", "Прямоугольный вырез / карман", "rect_cutout.svg"),
    ("circle_cutout", "Круглый вырез / отверстие", "circle_cutout.svg"),
    ("corner_notch", "Угловой Г-вырез", "corner_notch.svg"),
)


def _recolor_machining_svg(raw: str, *, for_dark: bool) -> str:
    """Перекрашивает монохромные иконки и CAD-схемы под светлую / тёмную тему."""
    if for_dark:
        mapping = {
            "#0c0e12": "#e9edf3",
            "#4e535c": "#cfd6e0",
            "#7b828e": "#a8b0bc",
            "#cfd6e0": "#4e535c",
            "#e9edf3": "#2a2e36",
            "#ffffff": "#1a1d22",
            "#0f141c": "#334155",
            "#1e293b": "#475569",
            "#787880": "#94a3b8",
        }
    else:
        mapping = {
            "#0f141c": "#94a3b8",
            "#1e293b": "#cbd5e1",
            "#787880": "#475569",
            "#e2f1ff": "#1e293b",
            "#f43f5e": "#e11d48",
            "#38bdf8": "#0284c7",
            "#7dd3fc": "#0369a1",
            "#fbbf24": "#d97706",
            "#fde68a": "#b45309",
        }
    return _SVG_HEX_RE.sub(lambda m: mapping.get(m.group(0).lower(), m.group(0)), raw)


def _themed_type_icon(svg_path: Path, size: int = 44) -> QIcon:
    if not svg_path.is_file():
        return QIcon()
    try:
        raw = svg_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return QIcon(str(svg_path))
    raw = _recolor_machining_svg(raw, for_dark=(current_theme().name == "dark"))
    renderer = QSvgRenderer(QByteArray(raw.encode("utf-8")))
    if not renderer.isValid():
        return QIcon(str(svg_path))
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    margin = max(2, size // 14)
    renderer.render(painter, QRectF(margin, margin, size - 2 * margin, size - 2 * margin))
    painter.end()
    return QIcon(pm)


class _MachiningSchemeWidget(QWidget):
    """Отображает CAD-схему с размерными обозначениями для текущего типа обработки."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(148)
        self.setMaximumHeight(190)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._kind: str = "corner_fillet"
        self._renderer: QSvgRenderer | None = None
        self._theme_name: str = ""
        self.refresh_theme()

    def set_kind(self, kind: str) -> None:
        target = kind if kind in SCHEME_FILES_BY_KIND else "corner_fillet"
        if target == self._kind and self._renderer is not None:
            return
        self._kind = target
        self.refresh_theme()

    def refresh_theme(self) -> None:
        c = current_theme()
        self._theme_name = c.name
        fname = SCHEME_FILES_BY_KIND.get(self._kind, "scheme_corner_fillet.svg")
        path = MACHINING_ICONS_DIR / fname
        self._renderer = None
        if path.is_file():
            try:
                raw = path.read_text(encoding="utf-8", errors="replace")
                raw = _recolor_machining_svg(raw, for_dark=(c.name == "dark"))
                r = QSvgRenderer(QByteArray(raw.encode("utf-8")))
                if r.isValid():
                    self._renderer = r
            except OSError:
                self._renderer = None
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self._theme_name != current_theme().name:
            self.refresh_theme()
        if self._renderer is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        vb = self._renderer.viewBoxF()
        if vb.width() > 0 and vb.height() > 0:
            margin = 6
            avail_w = max(10.0, self.width() - 2 * margin)
            avail_h = max(10.0, self.height() - 2 * margin)
            scale = min(avail_w / vb.width(), avail_h / vb.height())
            w, h = vb.width() * scale, vb.height() * scale
            rx = (self.width() - w) * 0.5
            ry = (self.height() - h) * 0.5
            self._renderer.render(p, QRectF(rx, ry, w, h))
        p.end()


class _MachiningFormulaDelegate(QStyledItemDelegate):
    """При редактировании ячейки с формулой открывает исходное выражение ``=...``."""

    def setEditorData(self, editor, index) -> None:  # noqa: N802
        formula = index.data(_FORMULA_ROLE)
        if formula and isinstance(editor, QLineEdit):
            editor.setText(str(formula))
            editor.selectAll()
            return
        super().setEditorData(editor, index)


class MachiningConstructorDialog(QDialog):
    """Окно Конструктора обработок панели с пресетами, формулами fx и 3D-предпросмотром."""

    machining_accepted = pyqtSignal(dict)

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        panel_thickness: float = 16.0,
        initial_kind: str = "corner_fillet",
        data_dir: Path | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(_BASE_TITLE)
        self.setMinimumSize(980, 620)
        self.resize(1180, 720)
        self.setSizeGripEnabled(True)

        self._data_dir = data_dir
        self._panel_thickness = max(4.0, min(60.0, float(panel_thickness or 16.0)))
        self._current_kind = (
            initial_kind if initial_kind in MACHINING_TYPE_ORDER else "corner_fillet"
        )
        self._rows_by_kind: dict[str, list[MachiningPresetRow]] = {}
        self._selected_row_by_kind: dict[str, int] = {}
        self._dirty_kinds: set[str] = set()
        for kind in MACHINING_TYPE_ORDER:
            loaded = load_machining_rows(
                kind,
                panel_thickness=self._panel_thickness,
                data_dir=self._data_dir,
            )
            self._rows_by_kind[kind] = [r.clone() for r in loaded]
            self._selected_row_by_kind[kind] = 0

        self._type_buttons: dict[str, QToolButton] = {}
        self._rebuilding_table: bool = False
        self._syncing_fx: bool = False
        self._last_error: str = ""
        self._accepted_spec: dict[str, Any] | None = None
        self._applied_theme_name: str = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        # Левая полоса типов обработок
        self._left_bar = QFrame()
        self._left_bar.setObjectName("machiningTypeBar")
        self._left_bar.setFixedWidth(64)
        left_l = QVBoxLayout(self._left_bar)
        left_l.setContentsMargins(6, 10, 6, 10)
        left_l.setSpacing(6)
        for kind, title, icon_name in _TYPE_BUTTONS:
            btn = QToolButton()
            btn.setCheckable(True)
            btn.setAutoExclusive(True)
            btn.setToolTip(title)
            btn.setIconSize(QSize(42, 42))
            btn.setFixedSize(52, 52)
            if not (MACHINING_ICONS_DIR / icon_name).is_file():
                btn.setText(title[:1])
            btn.clicked.connect(lambda checked, k=kind: self._select_kind(k) if checked else None)
            left_l.addWidget(btn)
            self._type_buttons[kind] = btn
        left_l.addStretch(1)
        body.addWidget(self._left_bar)

        # Центр + правый 3D-предпросмотр
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)

        center = QWidget()
        center_l = QVBoxLayout(center)
        center_l.setContentsMargins(8, 8, 8, 8)
        center_l.setSpacing(8)

        self.scheme = _MachiningSchemeWidget()
        center_l.addWidget(self.scheme)

        self.table = QTableWidget(0, 2)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self._formula_delegate = _MachiningFormulaDelegate(self.table)
        self.table.setItemDelegate(self._formula_delegate)
        self.table.itemChanged.connect(self._on_table_item_changed)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        self.table.currentCellChanged.connect(self._on_current_cell_changed)
        center_l.addWidget(self.table, 1)

        ctrl_h = 28

        # Строка формул fx
        fx_row = QHBoxLayout()
        fx_row.setContentsMargins(0, 0, 0, 0)
        fx_row.setSpacing(6)
        self.fx_tag = QLabel("fx:")
        self.fx_tag.setMinimumWidth(62)
        self.formula_edit = QLineEdit()
        self.formula_edit.setFixedHeight(ctrl_h)
        self.formula_edit.setPlaceholderText("Число или формула: =t/2, =D1, =A*0.5")
        self.formula_edit.returnPressed.connect(self._apply_formula_bar)
        self.btn_apply_fx = QPushButton("Применить")
        self.btn_apply_fx.setFixedHeight(ctrl_h)
        self.btn_apply_fx.clicked.connect(self._apply_formula_bar)
        fx_row.addWidget(self.fx_tag)
        fx_row.addWidget(self.formula_edit, 1)
        fx_row.addWidget(self.btn_apply_fx)
        center_l.addLayout(fx_row)

        # Панель кнопок таблицы + толщина плиты t
        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(6)
        self.btn_add = QPushButton("Добавить +")
        self.btn_copy = QPushButton("Копия")
        self.btn_del = QPushButton("Удалить ×")
        self.btn_save = QPushButton("Сохранить")
        self.btn_reset = QPushButton("Сброс")
        for b in (self.btn_add, self.btn_copy, self.btn_del, self.btn_save, self.btn_reset):
            b.setFixedHeight(ctrl_h)
        self.btn_add.clicked.connect(self._add_row)
        self.btn_copy.clicked.connect(self._copy_row)
        self.btn_del.clicked.connect(self._delete_row)
        self.btn_save.clicked.connect(self._save_current_kind)
        self.btn_reset.clicked.connect(self._reset_current_kind)

        self._t_lbl = QLabel("Плита t:")
        self.thickness_spin = QDoubleSpinBox()
        self.thickness_spin.setFixedSize(96, ctrl_h)
        self.thickness_spin.setRange(4.0, 60.0)
        self.thickness_spin.setDecimals(1)
        self.thickness_spin.setSingleStep(1.0)
        self.thickness_spin.setSuffix(" мм")
        self.thickness_spin.setValue(self._panel_thickness)
        self.thickness_spin.setToolTip("Толщина плиты для предпросмотра и формул с переменной t")
        self.thickness_spin.valueChanged.connect(self._on_thickness_changed)

        btn_row.addWidget(self.btn_add)
        btn_row.addWidget(self.btn_copy)
        btn_row.addWidget(self.btn_del)
        btn_row.addWidget(self.btn_save)
        btn_row.addWidget(self.btn_reset)
        btn_row.addStretch(1)
        btn_row.addWidget(self._t_lbl)
        btn_row.addWidget(self.thickness_spin)
        center_l.addLayout(btn_row)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        center_l.addWidget(self.status_label)
        split.addWidget(center)

        # Правая панель — 3D предпросмотр
        self._right_pane = QFrame()
        right_l = QVBoxLayout(self._right_pane)
        right_l.setContentsMargins(6, 6, 6, 6)
        self.preview = MachiningPreview3D()
        right_l.addWidget(self.preview, 1)
        split.addWidget(self._right_pane)
        split.setSizes([690, 390])
        body.addWidget(split, 1)
        root.addLayout(body, 1)

        # Кнопки OK / Отмена
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok_btn = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setText("Выбрать и нанести (OK)")
        cancel_btn = self.button_box.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel_btn is not None:
            cancel_btn.setText("Отмена")
        self.button_box.accepted.connect(self._on_accept)
        self.button_box.rejected.connect(self.reject)
        root.addWidget(self.button_box)

        save_sc = QShortcut(QKeySequence.StandardKey.Save, self)
        save_sc.activated.connect(self._save_current_kind)

        self._select_kind(self._current_kind, initial=True)
        self._apply_theme(force=True)

    # ── Тема ──────────────────────────────────────────────────────

    def refresh_theme(self) -> None:
        self._apply_theme(force=True)

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            self._apply_theme(force=False)

    def _apply_theme(self, *, force: bool = False) -> None:
        c = current_theme()
        if not force and self._applied_theme_name == c.name:
            return
        self._applied_theme_name = c.name
        self._left_bar.setStyleSheet(
            f"QFrame#machiningTypeBar {{ background: {c.bg_alt}; border-right: 1px solid {c.border}; }}"
            f"QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 3px; }}"
            f"QToolButton:hover {{ background: {c.bg_panel}; border-color: {c.border}; }}"
            f"QToolButton:checked {{ background: {c.select_bg}; border-color: {c.accent}; }}"
        )
        self._right_pane.setStyleSheet(
            f"QFrame {{ background: {c.bg_panel}; border-left: 1px solid {c.border}; }}"
        )
        for kind, _title, icon_name in _TYPE_BUTTONS:
            btn = self._type_buttons.get(kind)
            if btn is not None:
                btn.setIcon(_themed_type_icon(MACHINING_ICONS_DIR / icon_name, 42))
        self.scheme.refresh_theme()
        self.preview.refresh_theme()
        self._update_status_label()

    # ── Работа со строками и таблицей ─────────────────────────────

    def _current_rows(self) -> list[MachiningPresetRow]:
        return self._rows_by_kind[self._current_kind]

    def _active_row_index(self) -> int:
        rows = self._current_rows()
        if not rows:
            return -1
        r = self.table.currentRow()
        if 0 <= r < len(rows):
            return r
        return max(0, min(self._selected_row_by_kind.get(self._current_kind, 0), len(rows) - 1))

    def _active_row(self) -> MachiningPresetRow | None:
        idx = self._active_row_index()
        rows = self._current_rows()
        return rows[idx] if 0 <= idx < len(rows) else None

    def _select_kind(self, kind: str, *, initial: bool = False) -> None:
        if kind not in MACHINING_TYPE_ORDER:
            return
        if not initial:
            cur_r = self.table.currentRow()
            if cur_r >= 0:
                self._selected_row_by_kind[self._current_kind] = cur_r
        self._current_kind = kind
        btn = self._type_buttons.get(kind)
        if btn is not None and not btn.isChecked():
            btn.setChecked(True)
        self.scheme.set_kind(kind)
        self._last_error = ""
        self._rebuild_table()

    def _rebuild_table(self) -> None:
        self._rebuilding_table = True
        try:
            kind = self._current_kind
            cols = MACHINING_COLUMNS[kind]
            rows = self._current_rows()
            self.table.clear()
            self.table.setRowCount(len(rows))
            self.table.setColumnCount(2 + len(cols))
            headers = ["№", "Наименование"] + [spec[1] for spec in cols]
            self.table.setHorizontalHeaderLabels(headers)

            hdr = self.table.horizontalHeader()
            hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
            hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            for c_idx in range(2, 2 + len(cols)):
                hdr.setSectionResizeMode(c_idx, QHeaderView.ResizeMode.ResizeToContents)

            for r_idx, row in enumerate(rows):
                recalculate_machining_row(row, panel_thickness=self._panel_thickness)
                num_item = QTableWidgetItem(str(r_idx + 1))
                num_item.setFlags(num_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                num_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(r_idx, 0, num_item)

                name_item = QTableWidgetItem(row.name)
                self.table.setItem(r_idx, 1, name_item)

                for c_off, spec in enumerate(cols):
                    col_idx = 2 + c_off
                    fkey, _label, ctype, _def, _lo, _hi, choices = spec
                    val = row.values.get(fkey)
                    if ctype == "choice":
                        combo = QComboBox()
                        for ch in choices:
                            combo.addItem(CHOICE_LABELS.get(ch, ch), ch)
                        cur_i = max(0, combo.findData(str(val)))
                        combo.setCurrentIndex(cur_i)
                        combo.currentIndexChanged.connect(
                            lambda _i, r=r_idx, k=fkey, cb=combo: self._on_choice_changed(r, k, cb)
                        )
                        self.table.setCellWidget(r_idx, col_idx, combo)
                    else:
                        formula = row.formulas.get(fkey, "")
                        txt = f"{float(val):g}"
                        item = QTableWidgetItem(f"fx {txt}" if formula else txt)
                        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                        item.setData(_FORMULA_ROLE, formula)
                        item.setData(_FIELD_ROLE, fkey)
                        if formula:
                            item.setToolTip(f"Формула: {formula} = {txt} мм")
                        self.table.setItem(r_idx, col_idx, item)

            sel = max(0, min(self._selected_row_by_kind.get(kind, 0), max(0, len(rows) - 1)))
            if rows:
                self.table.setCurrentCell(sel, 2 if cols else 1)
                self.table.selectRow(sel)
        finally:
            self._rebuilding_table = False

        self._sync_formula_bar()
        self._sync_preview()
        self._update_status_label()
        self._update_window_title()

    def _on_choice_changed(self, row_idx: int, field_key: str, combo: QComboBox) -> None:
        if self._rebuilding_table:
            return
        rows = self._current_rows()
        if not (0 <= row_idx < len(rows)):
            return
        rows[row_idx].values[field_key] = str(combo.currentData() or "")
        self._dirty_kinds.add(self._current_kind)
        self._sync_preview()
        self._update_status_label()
        self._update_window_title()

    def _on_table_item_changed(self, item: QTableWidgetItem) -> None:
        if self._rebuilding_table:
            return
        r_idx = item.row()
        c_idx = item.column()
        rows = self._current_rows()
        if not (0 <= r_idx < len(rows)):
            return
        row = rows[r_idx]
        if c_idx == 1:
            row.name = item.text().strip() or MACHINING_TYPE_TITLES[self._current_kind]
            self._dirty_kinds.add(self._current_kind)
            self._sync_preview()
            self._update_window_title()
            return
        cols = MACHINING_COLUMNS[self._current_kind]
        if c_idx < 2 or c_idx >= 2 + len(cols):
            return
        fkey = cols[c_idx - 2][0]
        raw_text = item.text().strip()
        if raw_text.startswith("fx "):
            raw_text = raw_text[3:].strip()
        ok, err = apply_machining_cell_input(
            row, fkey, raw_text, panel_thickness=self._panel_thickness
        )
        self._last_error = "" if ok else err
        if ok:
            self._dirty_kinds.add(self._current_kind)
        self._refresh_single_row(r_idx)
        self._sync_formula_bar()
        self._sync_preview()
        self._update_status_label()
        self._update_window_title()

    def _refresh_single_row(self, r_idx: int) -> None:
        self._rebuilding_table = True
        try:
            rows = self._current_rows()
            if not (0 <= r_idx < len(rows)):
                return
            row = rows[r_idx]
            cols = MACHINING_COLUMNS[self._current_kind]
            for c_off, spec in enumerate(cols):
                fkey, _label, ctype, _def, _lo, _hi, _choices = spec
                if ctype == "choice":
                    continue
                item = self.table.item(r_idx, 2 + c_off)
                if item is None:
                    continue
                val = row.values.get(fkey, 0.0)
                formula = row.formulas.get(fkey, "")
                txt = f"{float(val):g}"
                item.setText(f"fx {txt}" if formula else txt)
                item.setData(_FORMULA_ROLE, formula)
                item.setToolTip(f"Формула: {formula} = {txt} мм" if formula else "")
        finally:
            self._rebuilding_table = False

    def _on_selection_changed(self) -> None:
        if self._rebuilding_table:
            return
        idx = self._active_row_index()
        if idx >= 0:
            self._selected_row_by_kind[self._current_kind] = idx
        self._sync_formula_bar()
        self._sync_preview()
        self._update_status_label()

    def _on_current_cell_changed(self, _r: int, _c: int, _pr: int, _pc: int) -> None:
        if self._rebuilding_table:
            return
        self._sync_formula_bar()

    def _sync_formula_bar(self) -> None:
        self._syncing_fx = True
        try:
            row = self._active_row()
            cols = MACHINING_COLUMNS[self._current_kind]
            c_idx = self.table.currentColumn()
            spec = cols[c_idx - 2] if (2 <= c_idx < 2 + len(cols)) else None
            if row is None or spec is None or spec[2] != "float":
                self.fx_tag.setText("fx:")
                self.formula_edit.setText("")
                self.formula_edit.setEnabled(False)
                self.btn_apply_fx.setEnabled(False)
                return
            fkey, label = spec[0], spec[1].split(",")[0]
            self.fx_tag.setText(f"fx {label}:")
            formula = row.formulas.get(fkey, "")
            self.formula_edit.setEnabled(True)
            self.btn_apply_fx.setEnabled(True)
            self.formula_edit.setText(formula if formula else f"{float(row.values.get(fkey, 0)):g}")
        finally:
            self._syncing_fx = False

    def _apply_formula_bar(self) -> None:
        if self._syncing_fx:
            return
        r_idx = self._active_row_index()
        c_idx = self.table.currentColumn()
        cols = MACHINING_COLUMNS[self._current_kind]
        if r_idx < 0 or not (2 <= c_idx < 2 + len(cols)):
            return
        spec = cols[c_idx - 2]
        if spec[2] != "float":
            return
        row = self._current_rows()[r_idx]
        ok, err = apply_machining_cell_input(
            row, spec[0], self.formula_edit.text(), panel_thickness=self._panel_thickness
        )
        self._last_error = "" if ok else err
        if ok:
            self._dirty_kinds.add(self._current_kind)
        self._refresh_single_row(r_idx)
        self._sync_formula_bar()
        self._sync_preview()
        self._update_status_label()
        self._update_window_title()

    def _on_thickness_changed(self, value: float) -> None:
        self._panel_thickness = max(4.0, float(value))
        for r_idx in range(len(self._current_rows())):
            recalculate_machining_row(
                self._current_rows()[r_idx], panel_thickness=self._panel_thickness
            )
            self._refresh_single_row(r_idx)
        self._sync_formula_bar()
        self._sync_preview()
        self._update_status_label()

    def _add_row(self) -> None:
        rows = self._current_rows()
        base = self._active_row()
        if base is not None:
            new_row = base.clone()
            new_row.name = f"{MACHINING_TYPE_TITLES[self._current_kind]} {len(rows) + 1}"
        else:
            new_row = MachiningPresetRow(
                kind=self._current_kind,
                name=f"{MACHINING_TYPE_TITLES[self._current_kind]} {len(rows) + 1}",
            )
        rows.append(new_row)
        self._selected_row_by_kind[self._current_kind] = len(rows) - 1
        self._dirty_kinds.add(self._current_kind)
        self._rebuild_table()

    def _copy_row(self) -> None:
        base = self._active_row()
        if base is None:
            return
        rows = self._current_rows()
        dup = base.clone()
        dup.name = f"{base.name} (копия)"
        ins = self._active_row_index() + 1
        rows.insert(ins, dup)
        self._selected_row_by_kind[self._current_kind] = ins
        self._dirty_kinds.add(self._current_kind)
        self._rebuild_table()

    def _delete_row(self) -> None:
        rows = self._current_rows()
        if len(rows) <= 1:
            self._last_error = "В таблице должна оставаться хотя бы одна строка."
            self._update_status_label()
            return
        idx = self._active_row_index()
        if 0 <= idx < len(rows):
            rows.pop(idx)
            self._selected_row_by_kind[self._current_kind] = max(0, min(idx, len(rows) - 1))
            self._dirty_kinds.add(self._current_kind)
            self._rebuild_table()

    def _save_current_kind(self) -> None:
        save_machining_rows(
            self._current_kind,
            self._current_rows(),
            data_dir=self._data_dir,
        )
        self._dirty_kinds.discard(self._current_kind)
        self._last_error = ""
        self._update_status_label(saved_hint=True)
        self._update_window_title()

    def _reset_current_kind(self) -> None:
        defaults = reset_machining_rows(
            self._current_kind,
            panel_thickness=self._panel_thickness,
            data_dir=self._data_dir,
        )
        self._rows_by_kind[self._current_kind] = [r.clone() for r in defaults]
        self._selected_row_by_kind[self._current_kind] = 0
        self._dirty_kinds.discard(self._current_kind)
        self._last_error = ""
        self._rebuild_table()

    def _sync_preview(self) -> None:
        self.preview.set_preset(self._active_row(), panel_thickness=self._panel_thickness)

    def _update_status_label(self, *, saved_hint: bool = False) -> None:
        c = current_theme()
        if self._last_error:
            self.status_label.setStyleSheet(f"color: {c.error};")
            self.status_label.setText(self._last_error)
            return
        if saved_hint:
            self.status_label.setStyleSheet(f"color: {c.success};")
            self.status_label.setText("Таблица пресетов сохранена.")
            return
        row = self._active_row()
        if row is not None:
            warns = validate_machining_row(row, panel_thickness=self._panel_thickness)
            if warns:
                self.status_label.setStyleSheet(f"color: {c.warning};")
                self.status_label.setText(" · ".join(warns))
                return
        self.status_label.setStyleSheet(f"color: {c.text_dim};")
        self.status_label.setText(
            "Нажмите «OK», затем кликните грань панели в 3D-сцене для интерактивного нанесения."
        )

    def _update_window_title(self) -> None:
        kind_title = MACHINING_TYPE_TITLES.get(self._current_kind, "")
        star = " *" if self._dirty_kinds else ""
        self.setWindowTitle(f"{_BASE_TITLE} — {kind_title}{star}")

    def _on_accept(self) -> None:
        row = self._active_row()
        if row is None:
            self._last_error = "Выберите схему обработки."
            self._update_status_label()
            return
        for k in list(self._dirty_kinds):
            save_machining_rows(k, self._rows_by_kind[k], data_dir=self._data_dir)
        self._dirty_kinds.clear()
        spec = preset_to_placement_spec(row, panel_thickness=self._panel_thickness)
        self._accepted_spec = spec
        self.machining_accepted.emit(dict(spec))
        self.accept()

    def selected_machining(self) -> dict[str, Any] | None:
        """Возвращает словарь параметров выбранной схемы для 3D-режима нанесения."""
        if self._accepted_spec is not None:
            return dict(self._accepted_spec)
        row = self._active_row()
        if row is None:
            return None
        return preset_to_placement_spec(row, panel_thickness=self._panel_thickness)
