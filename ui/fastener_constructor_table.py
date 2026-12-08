"""Табличная логика, формулы, CRUD и сохранение строк Конструктора фурнитуры."""

from __future__ import annotations
from typing import Any
from PyQt6.QtCore import Qt
from PyQt6.QtGui import (
    QColor,
    QBrush,
    QFont,
)
from PyQt6.QtWidgets import (
    QHeaderView,
    QTableWidgetItem,
)
from domain.fastener_constructor import (
    ConfirmatParams,
    DOWEL_FIELD_LABELS,
    DowelParams,
    ECCENTRIC_FIELD_LABELS,
    EccentricParams,
    FASTENER_FIELD_LABELS,
    HINGE_FIELD_LABELS,
    HingeParams,
    apply_dowel_cell_input,
    apply_eccentric_cell_input,
    apply_fastener_cell_input,
    apply_hinge_cell_input,
    compute_rows_dirty_state,
    format_constructor_title,
    format_row_number_label,
    list_constructor_fasteners,
    recalculate_confirmat_row,
    recalculate_dowel_row,
    recalculate_eccentric_row,
    recalculate_hinge_row,
    save_confirmat_rows,
    save_dowel_rows,
    save_eccentric_rows,
    save_hinge_rows,
    validate_confirmat_row,
    validate_dowel_row,
    validate_eccentric_row,
    validate_hinge_row,
)
from domain.joint_schemes import JointScheme
from ui.theme import current_theme

_BASE_DIALOG_TITLE = "Конструктор параметрической фурнитуры"
_COL_TO_FIELD: dict[int, str] = {
    2: "d1",
    3: "d2",
    4: "h",
    5: "h1",
}
_FIELD_TO_COL: dict[str, int] = {v: k for k, v in _COL_TO_FIELD.items()}
_CONFIRMAT_HEADERS: list[str] = ["№", "Наименование", "D1", "D2", "H", "H1"]

# Колонки «Эксцентриковая стяжка»: все поля кроме «Цвет», отсортированы по аналогии с конфирматом
_ECCENTRIC_COL_TO_FIELD: dict[int, str] = {
    2: "d1",
    3: "h1",
    4: "d",
    5: "h",
    6: "d2",
    7: "h2",
    8: "x",
    9: "y",
    10: "a",
}
_ECCENTRIC_FIELD_TO_COL: dict[str, int] = {v: k for k, v in _ECCENTRIC_COL_TO_FIELD.items()}
_ECCENTRIC_HEADERS: list[str] = [
    "№",
    "Наименование",
    "D1",
    "H1",
    "D",
    "H",
    "D2",
    "H2",
    "X",
    "Y",
    "A",
]

# Колонки «Шкант»: все поля кроме «Цвет», отсортированы по аналогии с конфирматом
_DOWEL_COL_TO_FIELD: dict[int, str] = {
    2: "d",
    3: "h",
    4: "h1",
    5: "h2",
    6: "y",
}
_DOWEL_FIELD_TO_COL: dict[str, int] = {v: k for k, v in _DOWEL_COL_TO_FIELD.items()}
_DOWEL_HEADERS: list[str] = ["№", "Наименование", "D", "H", "H1", "H2", "Y"]

# Колонки «Петля»: все поля кроме «Цвет», отсортированы по аналогии с конфирматом
_HINGE_COL_TO_FIELD: dict[int, str] = {
    2: "d",
    3: "h",
    4: "y",
    5: "d1",
    6: "h1",
    7: "y1",
    8: "a1",
    9: "d2",
    10: "h2",
    11: "a2",
    12: "x1",
    13: "x2",
    14: "x3",
    15: "d3",
    16: "h3",
}
_HINGE_FIELD_TO_COL: dict[str, int] = {v: k for k, v in _HINGE_COL_TO_FIELD.items()}
_HINGE_HEADERS: list[str] = [
    "№",
    "Наименование",
    "D",
    "H",
    "Y",
    "D1",
    "H1",
    "Y1",
    "A1",
    "D2",
    "H2",
    "A2",
    "X1",
    "X2",
    "X3",
    "D3",
    "H3",
]

_FORMULA_ROLE = Qt.ItemDataRole.UserRole + 1

# Реализованные типы
_IMPLEMENTED_TYPES = {"hinge", "confirmat", "minifix", "dowel"}


class FastenerTableLogicMixin:
    """Миксин табличной модели, формул и сохранения строк для FastenerConstructorDialog."""

    # ── type selection ──────────────────────────────────────────────

    def _active_rows(self) -> list[Any]:
        if self._current_type == "hinge":
            return self._hinge_rows
        if self._current_type == "minifix":
            return self._eccentric_rows
        if self._current_type == "dowel":
            return self._dowel_rows
        return self._rows

    def _active_saved_rows(self) -> list[Any]:
        if self._current_type == "hinge":
            return self._saved_hinge_rows
        if self._current_type == "minifix":
            return self._saved_eccentric_rows
        if self._current_type == "dowel":
            return self._saved_dowel_rows
        return self._saved_rows

    def _active_col_to_field(self) -> dict[int, str]:
        if self._current_type == "hinge":
            return _HINGE_COL_TO_FIELD
        if self._current_type == "minifix":
            return _ECCENTRIC_COL_TO_FIELD
        if self._current_type == "dowel":
            return _DOWEL_COL_TO_FIELD
        return _COL_TO_FIELD

    def _active_field_to_col(self) -> dict[str, int]:
        if self._current_type == "hinge":
            return _HINGE_FIELD_TO_COL
        if self._current_type == "minifix":
            return _ECCENTRIC_FIELD_TO_COL
        if self._current_type == "dowel":
            return _DOWEL_FIELD_TO_COL
        return _FIELD_TO_COL

    def _active_field_labels(self) -> dict[str, str]:
        if self._current_type == "hinge":
            return HINGE_FIELD_LABELS
        if self._current_type == "minifix":
            return ECCENTRIC_FIELD_LABELS
        if self._current_type == "dowel":
            return DOWEL_FIELD_LABELS
        return FASTENER_FIELD_LABELS

    def _active_default_field(self) -> str:
        if self._current_type in ("hinge", "minifix", "dowel"):
            return "y"
        return "h1"

    def _set_hinge_preview_mode(self, mode: str) -> None:
        norm = "180" if str(mode).strip() == "180" else "90"
        if hasattr(self, "btn_hinge_mode_90"):
            self.btn_hinge_mode_90.setChecked(norm == "90")
        if hasattr(self, "btn_hinge_mode_180"):
            self.btn_hinge_mode_180.setChecked(norm == "180")
        if hasattr(self, "preview"):
            self.preview.set_hinge_mode(norm)

    def _configure_table_for_type(self, type_id: str) -> None:
        if type_id == "hinge":
            headers = _HINGE_HEADERS
            col_map = _HINGE_COL_TO_FIELD
        elif type_id == "minifix":
            headers = _ECCENTRIC_HEADERS
            col_map = _ECCENTRIC_COL_TO_FIELD
        elif type_id == "dowel":
            headers = _DOWEL_HEADERS
            col_map = _DOWEL_COL_TO_FIELD
        else:
            headers = _CONFIRMAT_HEADERS
            col_map = _COL_TO_FIELD
        self.table.blockSignals(True)
        self.table.setColumnCount(len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        hdr = self.table.horizontalHeader()
        hdr.setMinimumSectionSize(32)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        if type_id == "hinge":
            # 17 колонок: фиксируем удобную ширину «Наименования», чтобы таблица прокручивалась по горизонтали
            hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
            self.table.setColumnWidth(1, 220)
        else:
            hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col in col_map:
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
            self.table.setItemDelegateForColumn(col, self._formula_delegate)
        self.table.blockSignals(False)
        if hasattr(self, "_hinge_mode_bar"):
            self._hinge_mode_bar.setVisible(type_id == "hinge")
        if hasattr(self, "formula_edit"):
            if type_id == "hinge":
                self.formula_edit.setPlaceholderText(
                    "Число или формула: =D / 2 + 4.5, =t - 2, =X1 + 32, =X2"
                )
            elif type_id == "minifix":
                self.formula_edit.setPlaceholderText(
                    "Число или формула: =t / 2, =X, =H - 4, round(t * 0.5, 1)"
                )
            elif type_id == "dowel":
                self.formula_edit.setPlaceholderText(
                    "Число или формула: =t / 2, =H - H1, =H1 + H2, round(t * 0.5, 1)"
                )
            else:
                self.formula_edit.setPlaceholderText(
                    "Число или формула: =H - t + 4, D1 - 3, round(H*0.76, 1)"
                )

    def _select_type(self, type_id: str, *, initial: bool = False) -> None:
        if type_id not in _IMPLEMENTED_TYPES:
            return
        if not initial and hasattr(self, "table") and self.table.rowCount() > 0:
            cur_idx = self._current_row_index()
            if cur_idx >= 0:
                self._selected_row_by_type[self._current_type] = cur_idx
        self._current_type = type_id
        self._last_error = ""
        for tid, btn in self._type_buttons.items():
            btn.setChecked(tid == type_id)
        if hasattr(self, "scheme"):
            self.scheme.set_fastener_type(type_id)
        if hasattr(self, "table"):
            self._configure_table_for_type(type_id)
            target_row = self._selected_row_by_type.get(type_id, 0)
            self._reload_table(select_row=target_row)
            self._refresh_dirty_state()
            self._sync_formula_bar()
        self._sync_preview()

    # ── table & formulas ────────────────────────────────────────────

    def _apply_row_cells(self, row_idx: int, *, is_dirty_row: bool) -> None:
        """Обновляет отображение одной строки таблицы (без генерации itemChanged)."""
        rows = self._active_rows()
        if row_idx < 0 or row_idx >= len(rows):
            return
        c = current_theme()
        row = rows[row_idx]
        col_to_field = self._active_col_to_field()
        field_labels = self._active_field_labels()
        if self._current_type == "hinge":
            formula_hint = "=D / 2 + 4.5"
        elif self._current_type in ("minifix", "dowel"):
            formula_hint = "=t / 2"
        else:
            formula_hint = "=H - t + 4"

        num = self.table.item(row_idx, 0)
        if num is None:
            num = QTableWidgetItem()
            self.table.setItem(row_idx, 0, num)
        num.setText(format_row_number_label(row_idx, is_dirty_row))
        num.setFlags(num.flags() & ~Qt.ItemFlag.ItemIsEditable)
        num.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        num_font = QFont()
        num_font.setBold(is_dirty_row)
        num.setFont(num_font)
        if is_dirty_row:
            num.setForeground(QBrush(QColor(c.warning)))
            num.setToolTip("Строка изменена (не сохранено)")
        else:
            num.setForeground(QBrush(QColor(c.text_dim)))
            num.setToolTip("")

        name_it = self.table.item(row_idx, 1)
        if name_it is None:
            name_it = QTableWidgetItem()
            self.table.setItem(row_idx, 1, name_it)
        if name_it.text() != row.name:
            name_it.setText(row.name)

        for col, fld in col_to_field.items():
            val = float(getattr(row, fld))
            expr = row.formula_for(fld)
            it = self.table.item(row_idx, col)
            if it is None:
                it = QTableWidgetItem()
                self.table.setItem(row_idx, col, it)
            it.setText(f"{val:g}")
            it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it.setData(_FORMULA_ROLE, expr)
            fnt = QFont()
            if expr:
                fnt.setItalic(True)
                it.setFont(fnt)
                it.setForeground(QBrush(QColor(c.heading)))  # спокойный teal вместо яркого cyan
                it.setToolTip(f"Формула: ={expr}\nЗначение: {val:g} мм (t={self._panel_thickness:g} мм)")
            else:
                it.setFont(fnt)
                it.setData(Qt.ItemDataRole.ForegroundRole, None)
                it.setToolTip(
                    f"{field_labels[fld]} = {val:g} мм (можно ввести формулу, например {formula_hint})"
                )

    def _reload_table(self, select_row: int = 0) -> None:
        rows = self._active_rows()
        saved_rows = self._active_saved_rows()
        col_to_field = self._active_col_to_field()
        field_to_col = self._active_field_to_col()
        self.table.blockSignals(True)
        self.table.setRowCount(len(rows))
        _is_dirty, dirty_indices = compute_rows_dirty_state(
            rows, saved_rows, panel_thickness=self._panel_thickness
        )
        for i in range(len(rows)):
            self._apply_row_cells(i, is_dirty_row=(i in dirty_indices))
        self.table.blockSignals(False)
        if rows:
            target = max(0, min(int(select_row), len(rows) - 1))
            self.table.selectRow(target)
            if self.table.currentColumn() not in col_to_field:
                self.table.setCurrentCell(target, field_to_col[self._active_default_field()])
            self._selected_row_by_type[self._current_type] = target

    def _current_row_index(self) -> int:
        rows = self._active_rows()
        sel = self.table.selectionModel().selectedRows()
        if sel:
            idx = sel[0].row()
            if 0 <= idx < len(rows):
                return idx
        cur = self.table.currentRow()
        if 0 <= cur < len(rows):
            return cur
        return 0 if rows else -1

    def _active_formula_field(self) -> str:
        col = self.table.currentColumn()
        return self._active_col_to_field().get(col, self._active_default_field())

    def _all_parametric_dirty_state(self) -> tuple[bool, set[int]]:
        conf_dirty, conf_idx = compute_rows_dirty_state(
            self._rows, self._saved_rows, panel_thickness=self._panel_thickness
        )
        ecc_dirty, ecc_idx = compute_rows_dirty_state(
            self._eccentric_rows, self._saved_eccentric_rows, panel_thickness=self._panel_thickness
        )
        dowel_dirty, dowel_idx = compute_rows_dirty_state(
            self._dowel_rows, self._saved_dowel_rows, panel_thickness=self._panel_thickness
        )
        hinge_dirty, hinge_idx = compute_rows_dirty_state(
            self._hinge_rows, self._saved_hinge_rows, panel_thickness=self._panel_thickness
        )
        if self._current_type == "hinge":
            active_indices = hinge_idx
        elif self._current_type == "minifix":
            active_indices = ecc_idx
        elif self._current_type == "dowel":
            active_indices = dowel_idx
        else:
            active_indices = conf_idx
        return (conf_dirty or ecc_dirty or dowel_dirty or hinge_dirty), active_indices

    def _refresh_dirty_state(self) -> None:
        is_dirty, dirty_indices = self._all_parametric_dirty_state()
        schemes_dirty = (
            self.joint_schemes_tab.is_dirty() if hasattr(self, "joint_schemes_tab") else False
        )
        self.setWindowTitle(format_constructor_title(_BASE_DIALOG_TITLE, is_dirty or schemes_dirty))
        if hasattr(self, "btn_save"):
            self.btn_save.setEnabled(is_dirty)
            self.btn_save.setText("Сохранить *" if is_dirty else "Сохранить")
        rows = self._active_rows()
        self.table.blockSignals(True)
        for i in range(min(len(rows), self.table.rowCount())):
            self._apply_row_cells(i, is_dirty_row=(i in dirty_indices))
        self.table.blockSignals(False)
        self._update_status_line(is_dirty)

    def _update_status_line(self, is_dirty: bool) -> None:
        if not hasattr(self, "status_label"):
            return
        c = current_theme()
        if self._last_error:
            self.status_label.setText(self._last_error)
            self.status_label.setStyleSheet(f"color: {c.error}; font-size: 11px;")
            return
        rows = self._active_rows()
        idx = self._current_row_index()
        if 0 <= idx < len(rows):
            if self._current_type == "hinge":
                warnings = validate_hinge_row(rows[idx], panel_thickness=self._panel_thickness)
            elif self._current_type == "minifix":
                warnings = validate_eccentric_row(rows[idx], panel_thickness=self._panel_thickness)
            elif self._current_type == "dowel":
                warnings = validate_dowel_row(rows[idx], panel_thickness=self._panel_thickness)
            else:
                warnings = validate_confirmat_row(rows[idx], panel_thickness=self._panel_thickness)
            if warnings:
                prefix = "Не сохранено (*) · " if is_dirty else ""
                self.status_label.setText(prefix + "; ".join(warnings))
                self.status_label.setStyleSheet(f"color: {c.warning}; font-size: 11px;")
                return
        if self._current_type == "hinge":
            vars_hint = "D, H, Y, D1, H1, Y1, A1, D2, H2, A2, X1, X2, X3, D3, H3, t"
            example_hint = (
                "D/H/Y/D1/H1/Y1/A1/D2/H2/A2/X1/X2/X3/D3/H3 поддерживаются формулы (=D/2+4.5, =t-2)"
            )
        elif self._current_type == "minifix":
            vars_hint = "D1, H1, D, H, D2, H2, X, Y, A, t"
            example_hint = (
                "D1/H1/D/H/D2/H2/X/Y/A поддерживаются формулы (например =t / 2, =X, += 2)"
            )
        elif self._current_type == "dowel":
            vars_hint = "D, H, H1, H2, Y, t"
            example_hint = (
                "D/H/H1/H2/Y поддерживаются формулы (например =t / 2, =H - H1, += 2)"
            )
        else:
            vars_hint = "D1, D2, H, H1, t"
            example_hint = (
                "D1/D2/H/H1 поддерживаются формулы (например =H - t + 4, D1 - 3, += 2)"
            )
        if is_dirty:
            self.status_label.setText(
                f"Есть несохранённые изменения (*) · Ctrl+S или OK для сохранения · Формулы: {vars_hint}"
            )
            self.status_label.setStyleSheet(f"color: {c.warning}; font-size: 11px;")
        else:
            self.status_label.setText(f"Сохранено · В ячейках {example_hint}")
            self.status_label.setStyleSheet(f"color: {c.text_dim}; font-size: 11px;")

    def _sync_formula_bar(self) -> None:
        if not hasattr(self, "formula_edit"):
            return
        rows = self._active_rows()
        idx = self._current_row_index()
        fld = self._active_formula_field()
        labels = self._active_field_labels()
        self.fx_tag.setText(f"fx  {labels[fld]}:")
        self._syncing_formula_bar = True
        try:
            if 0 <= idx < len(rows):
                row = rows[idx]
                expr = row.formula_for(fld)
                if expr:
                    self.formula_edit.setText(f"={expr}")
                else:
                    self.formula_edit.setText(f"{float(getattr(row, fld)):g}")
                self.formula_edit.setEnabled(True)
                self.btn_apply_fx.setEnabled(True)
            else:
                self.formula_edit.setText("")
                self.formula_edit.setEnabled(False)
                self.btn_apply_fx.setEnabled(False)
        finally:
            self._syncing_formula_bar = False

    def _on_selection_changed(self) -> None:
        self._last_error = ""
        idx = self._current_row_index()
        if idx >= 0:
            self._selected_row_by_type[self._current_type] = idx
        self._sync_formula_bar()
        self._sync_preview()
        is_dirty, _ = self._all_parametric_dirty_state()
        self._update_status_line(is_dirty)

    def _on_current_cell_changed(self, _row: int, _col: int, _prev_r: int, _prev_c: int) -> None:
        self._sync_formula_bar()

    def _on_thickness_changed(self, val: float) -> None:
        self._panel_thickness = max(4.0, float(val))
        for row in self._rows:
            if row.formulas:
                recalculate_confirmat_row(row, panel_thickness=self._panel_thickness)
        for row in self._eccentric_rows:
            if row.formulas:
                recalculate_eccentric_row(row, panel_thickness=self._panel_thickness)
        for row in self._dowel_rows:
            if row.formulas:
                recalculate_dowel_row(row, panel_thickness=self._panel_thickness)
        for row in self._hinge_rows:
            if row.formulas:
                recalculate_hinge_row(row, panel_thickness=self._panel_thickness)
        self._refresh_dirty_state()
        self._sync_formula_bar()
        self._sync_preview()

    def _apply_formula_bar(self) -> None:
        if self._syncing_formula_bar:
            return
        rows = self._active_rows()
        idx = self._current_row_index()
        if idx < 0 or idx >= len(rows):
            return
        fld = self._active_formula_field()
        if self._current_type == "hinge":
            ok, err = apply_hinge_cell_input(
                rows[idx],
                fld,
                self.formula_edit.text(),
                panel_thickness=self._panel_thickness,
            )
        elif self._current_type == "minifix":
            ok, err = apply_eccentric_cell_input(
                rows[idx],
                fld,
                self.formula_edit.text(),
                panel_thickness=self._panel_thickness,
            )
        elif self._current_type == "dowel":
            ok, err = apply_dowel_cell_input(
                rows[idx],
                fld,
                self.formula_edit.text(),
                panel_thickness=self._panel_thickness,
            )
        else:
            ok, err = apply_fastener_cell_input(
                rows[idx],
                fld,
                self.formula_edit.text(),
                panel_thickness=self._panel_thickness,
            )
        self._last_error = "" if ok else err
        self._refresh_dirty_state()
        self._sync_formula_bar()
        self._sync_preview()

    def _save_rows(self) -> None:
        cur_idx = self._current_row_index()
        if cur_idx >= 0:
            self._selected_row_by_type[self._current_type] = cur_idx
        save_confirmat_rows(self._rows, self._selected_row_by_type.get("confirmat", 0))
        save_eccentric_rows(self._eccentric_rows, self._selected_row_by_type.get("minifix", 0))
        save_dowel_rows(self._dowel_rows, self._selected_row_by_type.get("dowel", 0))
        save_hinge_rows(self._hinge_rows, self._selected_row_by_type.get("hinge", 0))
        self._saved_rows = [r.clone() for r in self._rows]
        self._saved_eccentric_rows = [r.clone() for r in self._eccentric_rows]
        self._saved_dowel_rows = [r.clone() for r in self._dowel_rows]
        self._saved_hinge_rows = [r.clone() for r in self._hinge_rows]
        self._last_error = ""
        self._refresh_dirty_state()

    def _on_table_item_changed(self, item: QTableWidgetItem) -> None:
        rows = self._active_rows()
        col_to_field = self._active_col_to_field()
        r = item.row()
        c = item.column()
        if r < 0 or r >= len(rows):
            return
        row = rows[r]
        text = item.text().strip()
        if c == 1:
            row.name = text or row.name
            self._last_error = ""
        elif c in col_to_field:
            fld = col_to_field[c]
            if self._current_type == "hinge":
                ok, err = apply_hinge_cell_input(
                    row,
                    fld,
                    text,
                    panel_thickness=self._panel_thickness,
                )
            elif self._current_type == "minifix":
                ok, err = apply_eccentric_cell_input(
                    row,
                    fld,
                    text,
                    panel_thickness=self._panel_thickness,
                )
            elif self._current_type == "dowel":
                ok, err = apply_dowel_cell_input(
                    row,
                    fld,
                    text,
                    panel_thickness=self._panel_thickness,
                )
            else:
                ok, err = apply_fastener_cell_input(
                    row,
                    fld,
                    text,
                    panel_thickness=self._panel_thickness,
                )
            self._last_error = "" if ok else err
        self._refresh_dirty_state()
        self._sync_formula_bar()
        self._sync_preview()

    def _add_row(self) -> None:
        rows = self._active_rows()
        n = len(rows) + 1
        if self._current_type == "hinge":
            rows.append(
                HingeParams(
                    name=f"Петля {n}",
                    d=35.0,
                    h=14.0,
                    y=22.0,
                    d1=0.0,
                    h1=0.0,
                    y1=9.5,
                    a1=45.0,
                    d2=3.0,
                    h2=1.0,
                    a2=0.0,
                    x1=20.0,
                    x2=0.0,
                    x3=52.0,
                    d3=0.0,
                    h3=0.0,
                )
            )
        elif self._current_type == "minifix":
            rows.append(
                EccentricParams(
                    name=f"Стяжка эксцентриковая {n}",
                    d1=5.0,
                    h1=13.0,
                    d=8.0,
                    h=34.0,
                    d2=15.0,
                    h2=13.0,
                    x=34.0,
                    y=8.0,
                    a=0.0,
                )
            )
        elif self._current_type == "dowel":
            rows.append(
                DowelParams(
                    name=f"Шкант {n}",
                    d=8.0,
                    h=38.0,
                    h1=12.0,
                    h2=26.0,
                    y=8.0,
                )
            )
        else:
            rows.append(ConfirmatParams(f"Конфирмат {n}", 8.0, 5.0, 50.0, 0.0))
        new_idx = len(rows) - 1
        self._last_error = ""
        self._reload_table(select_row=new_idx)
        self._refresh_dirty_state()
        self._sync_formula_bar()
        self._sync_preview()

    def _delete_row(self) -> None:
        rows = self._active_rows()
        idx = self._current_row_index()
        if idx < 0 or not rows:
            return
        if len(rows) <= 1:
            return  # минимум одна строка
        del rows[idx]
        new_idx = min(idx, len(rows) - 1)
        self._last_error = ""
        self._reload_table(select_row=new_idx)
        self._refresh_dirty_state()
        self._sync_formula_bar()
        self._sync_preview()

    def _copy_row(self) -> None:
        rows = self._active_rows()
        idx = self._current_row_index()
        if idx < 0 or idx >= len(rows):
            return
        src = rows[idx]
        clone = src.clone()
        clone.name = f"{src.name} (копия)"
        rows.insert(idx + 1, clone)
        self._last_error = ""
        self._reload_table(select_row=idx + 1)
        self._refresh_dirty_state()
        self._sync_formula_bar()
        self._sync_preview()

    def _sync_preview(self) -> None:
        rows = self._active_rows()
        idx = self._current_row_index()
        if 0 <= idx < len(rows):
            row = rows[idx]
            if isinstance(row, HingeParams):
                auto_mode = "180" if row.is_terminal_default() else "90"
                self._set_hinge_preview_mode(auto_mode)
            self.preview.set_params(row, panel_thickness=self._panel_thickness)

    def _collect_constructor_fastener_dicts(self) -> list[dict[str, Any]]:
        return list_constructor_fasteners(
            confirmat_rows=self._rows,
            eccentric_rows=self._eccentric_rows,
            dowel_rows=self._dowel_rows,
            hinge_rows=self._hinge_rows,
            panel_thickness=self._panel_thickness,
        )

    def _on_schemes_dirty_changed(self, _dirty: bool) -> None:
        if hasattr(self, "table"):
            self._refresh_dirty_state()

    def _on_tab_changed(self, _index: int) -> None:
        if hasattr(self, "table"):
            self._refresh_dirty_state()

    def _on_scheme_double_clicked(self, _scheme: object) -> None:
        if self.active_selection_kind() == "scheme":
            self._on_accept()

    def _save_active_tab(self) -> None:
        if self.active_selection_kind() == "scheme" and hasattr(self, "joint_schemes_tab"):
            self.joint_schemes_tab.save_library()
        else:
            self._save_rows()

    # ── accept ──────────────────────────────────────────────────────

    def active_selection_kind(self) -> str:
        """Возвращает ``'scheme'`` если активна вкладка «Стыки», иначе ``'fastener'``."""
        if hasattr(self, "_joints_tab_index") and self.tabs.currentIndex() == self._joints_tab_index:
            return "scheme"
        return "fastener"

    def selected_scheme(self) -> JointScheme | None:
        """Возвращает выбранную схему стыка на вкладке «Стыки» или ``None``."""
        if hasattr(self, "joint_schemes_tab"):
            return self.joint_schemes_tab.selected_scheme()
        return None

    def _on_accept(self) -> None:
        if self.active_selection_kind() == "scheme":
            ok, _err = self.joint_schemes_tab.validate_for_accept()
            if not ok:
                return
            self._save_rows()
            self.joint_schemes_tab.save_library()
            sch = self.selected_scheme()
            if sch is not None:
                self.scheme_accepted.emit(sch.to_dict(force_embed_model=True))
            self.accept()
            return

        self._save_rows()
        if hasattr(self, "joint_schemes_tab") and self.joint_schemes_tab.is_dirty():
            self.joint_schemes_tab.save_library()
        data = self.selected_fastener()
        if data:
            self.fastener_accepted.emit(data)
        self.accept()

    def selected_fastener(self) -> dict[str, Any] | None:
        rows = self._active_rows()
        idx = self._current_row_index()
        if idx < 0 or idx >= len(rows):
            return None
        return rows[idx].to_selected_fastener_dict(panel_thickness=self._panel_thickness)
