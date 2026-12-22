"""Окно гибких параметров приложения в стиле вкладки «Стыки» Конструктора фурнитуры.

Компоновка: слева компактная панель со списком вкладок (вместо дерева) и поиском,
справа содержимое выбранной вкладки и нижняя строка состояния с кнопками OK/Отмена/Применить.
"""

from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from infra.app_settings import get_shortcut_overrides, set_shortcut_overrides
from ui.shortcuts import (
    SHORTCUT_SPECS,
    SHORTCUT_SPECS_BY_ID,
    build_shortcut_overrides,
    effective_shortcuts,
    find_shortcut_conflicts,
    normalize_shortcut_text,
)
from ui.theme import current_theme

_ROLE_TAB_INDEX = Qt.ItemDataRole.UserRole + 1


class _ShortcutsPage(QWidget):
    """Вкладка настройки горячих клавиш приложения."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._effective: dict[str, str] = effective_shortcuts(get_shortcut_overrides())
        self._editors: dict[str, QKeySequenceEdit] = {}
        self._row_ids: list[str] = []
        self._syncing = False

        self._build_ui()
        self._populate_table()
        self._update_status()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        title = QLabel("Горячие клавиши")
        title.setObjectName("preferencesPageTitle")
        root.addWidget(title)

        desc = QLabel(
            "Выберите строку и нажмите новое сочетание клавиш. "
            "Пустое значение отключает горячую клавишу для команды."
        )
        desc.setWordWrap(True)
        desc.setObjectName("preferencesPageHint")
        root.addWidget(desc)

        filter_row = QHBoxLayout()
        filter_row.setContentsMargins(0, 0, 0, 0)
        filter_row.setSpacing(6)
        self._filter_edit = QLineEdit()
        self._filter_edit.setPlaceholderText("Поиск по команде, разделу или сочетанию…")
        self._filter_edit.setClearButtonEnabled(True)
        self._filter_edit.textChanged.connect(self._apply_filter)
        filter_row.addWidget(self._filter_edit, 1)

        self._btn_clear_one = QPushButton("Очистить")
        self._btn_clear_one.setToolTip("Убрать сочетание клавиш у выбранной команды")
        self._btn_clear_one.clicked.connect(self._clear_selected)
        filter_row.addWidget(self._btn_clear_one)

        self._btn_reset_one = QPushButton("Сбросить")
        self._btn_reset_one.setToolTip("Вернуть сочетание по умолчанию для выбранной команды")
        self._btn_reset_one.clicked.connect(self._reset_selected)
        filter_row.addWidget(self._btn_reset_one)

        self._btn_reset_all = QPushButton("Сбросить все")
        self._btn_reset_all.setToolTip("Вернуть все горячие клавиши к значениям по умолчанию")
        self._btn_reset_all.clicked.connect(self._reset_all)
        filter_row.addWidget(self._btn_reset_all)
        root.addLayout(filter_row)

        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(
            ["Раздел", "Команда", "Сочетание клавиш", "По умолчанию"]
        )
        vheader = self._table.verticalHeader()
        if vheader is not None:
            vheader.setVisible(False)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(False)
        header = self._table.horizontalHeader()
        if header is not None:
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
            header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self._table.setColumnWidth(2, 190)
        root.addWidget(self._table, 1)

        self._status_lbl = QLabel("")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setObjectName("preferencesStatusLabel")
        root.addWidget(self._status_lbl)

    def _populate_table(self) -> None:
        self._syncing = True
        self._editors.clear()
        self._row_ids.clear()
        self._table.setRowCount(len(SHORTCUT_SPECS))

        for row, spec in enumerate(SHORTCUT_SPECS):
            self._row_ids.append(spec.action_id)
            cat_item = QTableWidgetItem(spec.category)
            cat_item.setFlags(cat_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self._table.setItem(row, 0, cat_item)

            lbl_item = QTableWidgetItem(spec.label)
            lbl_item.setFlags(lbl_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            lbl_item.setData(Qt.ItemDataRole.UserRole, spec.action_id)
            self._table.setItem(row, 1, lbl_item)

            seq_edit = QKeySequenceEdit(self._table)
            current_seq = self._effective.get(spec.action_id, spec.default_shortcut)
            seq_edit.setKeySequence(QKeySequence(current_seq) if current_seq else QKeySequence())
            seq_edit.setClearButtonEnabled(True)
            seq_edit.keySequenceChanged.connect(
                lambda seq, aid=spec.action_id: self._on_sequence_changed(aid, seq)
            )
            self._table.setCellWidget(row, 2, seq_edit)
            self._editors[spec.action_id] = seq_edit

            def_item = QTableWidgetItem(spec.default_shortcut or "—")
            def_item.setFlags(def_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self._table.setItem(row, 3, def_item)
            self._table.setRowHeight(row, 30)

        self._syncing = False

    def _on_sequence_changed(self, action_id: str, sequence: QKeySequence) -> None:
        if self._syncing:
            return
        self._effective[action_id] = sequence.toString(
            QKeySequence.SequenceFormat.PortableText
        ).strip()
        self._update_status()

    def _apply_filter(self, text: str) -> None:
        needle = text.strip().lower()
        for row, action_id in enumerate(self._row_ids):
            spec = SHORTCUT_SPECS_BY_ID[action_id]
            current = self._effective.get(action_id, "")
            haystack = " ".join(
                (spec.category, spec.label, current, spec.default_shortcut)
            ).lower()
            self._table.setRowHidden(row, bool(needle) and needle not in haystack)

    def _selected_action_id(self) -> str | None:
        row = self._table.currentRow()
        if 0 <= row < len(self._row_ids):
            return self._row_ids[row]
        return None

    def _clear_selected(self) -> None:
        action_id = self._selected_action_id()
        if not action_id:
            return
        self._effective[action_id] = ""
        editor = self._editors.get(action_id)
        if editor is not None:
            self._syncing = True
            editor.clear()
            self._syncing = False
        self._update_status()

    def _reset_selected(self) -> None:
        action_id = self._selected_action_id()
        if not action_id:
            return
        spec = SHORTCUT_SPECS_BY_ID[action_id]
        self._effective[action_id] = spec.default_shortcut
        editor = self._editors.get(action_id)
        if editor is not None:
            self._syncing = True
            editor.setKeySequence(
                QKeySequence(spec.default_shortcut) if spec.default_shortcut else QKeySequence()
            )
            self._syncing = False
        self._update_status()

    def _reset_all(self) -> None:
        self._syncing = True
        for spec in SHORTCUT_SPECS:
            self._effective[spec.action_id] = spec.default_shortcut
            editor = self._editors.get(spec.action_id)
            if editor is not None:
                editor.setKeySequence(
                    QKeySequence(spec.default_shortcut) if spec.default_shortcut else QKeySequence()
                )
        self._syncing = False
        self._update_status()

    def _update_status(self) -> None:
        c = current_theme()
        overrides = build_shortcut_overrides(self._effective)
        conflicts = find_shortcut_conflicts(self._effective)
        if conflicts:
            parts: list[str] = []
            for key, ids in conflicts.items():
                names = ", ".join(SHORTCUT_SPECS_BY_ID[i].label for i in ids if i in SHORTCUT_SPECS_BY_ID)
                parts.append(f"{key.upper()}: {names}")
            self._status_lbl.setStyleSheet(f"color: {c.error};")
            self._status_lbl.setText("Конфликт сочетаний клавиш — " + "; ".join(parts))
        else:
            self._status_lbl.setStyleSheet(f"color: {c.text_dim};")
            self._status_lbl.setText(
                f"Команд: {len(SHORTCUT_SPECS)} · Изменено: {len(overrides)}"
            )

    def current_overrides(self) -> dict[str, str]:
        return build_shortcut_overrides(self._effective)

    def conflicts(self) -> dict[str, list[str]]:
        return find_shortcut_conflicts(self._effective)

    def highlight_conflicts(self) -> None:
        self._update_status()

    def reload_from_settings(self) -> None:
        self._effective = effective_shortcuts(get_shortcut_overrides())
        self._syncing = True
        for spec in SHORTCUT_SPECS:
            seq = self._effective.get(spec.action_id, spec.default_shortcut)
            editor = self._editors.get(spec.action_id)
            if editor is not None:
                editor.setKeySequence(QKeySequence(seq) if seq else QKeySequence())
        self._syncing = False
        self._update_status()


class PreferencesDialog(QDialog):
    """Окно «Параметры» со списком вкладок слева и настройками выбранной вкладки справа."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        on_applied: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_applied = on_applied
        self.setWindowTitle("Параметры")
        self.resize(940, 580)
        self.setMinimumSize(760, 460)

        self._pages: list[tuple[str, QWidget]] = []
        self._build_ui()
        self.refresh_theme()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self._splitter = QSplitter(Qt.Orientation.Horizontal)
        self._splitter.setChildrenCollapsible(False)

        # ── Левая панель: поиск и список вкладок (вместо дерева) ──────
        self._left_pane = QFrame()
        self._left_pane.setObjectName("preferencesLeftPane")
        self._left_pane.setMinimumWidth(190)
        self._left_pane.setMaximumWidth(280)

        left_lay = QVBoxLayout(self._left_pane)
        left_lay.setContentsMargins(8, 8, 8, 8)
        left_lay.setSpacing(6)

        self._nav_title = QLabel("Разделы")
        self._nav_title.setObjectName("preferencesNavTitle")
        left_lay.addWidget(self._nav_title)

        self._nav_search = QLineEdit()
        self._nav_search.setPlaceholderText("Поиск раздела…")
        self._nav_search.setClearButtonEnabled(True)
        self._nav_search.textChanged.connect(self._filter_tabs)
        left_lay.addWidget(self._nav_search)

        self._nav_list = QListWidget()
        self._nav_list.setObjectName("preferencesNavList")
        self._nav_list.setIconSize(QSize(16, 16))
        self._nav_list.currentRowChanged.connect(self._on_nav_row_changed)
        left_lay.addWidget(self._nav_list, 1)

        # ── Правая панель: стек вкладок ───────────────────────────────
        self._right_pane = QWidget()
        right_lay = QVBoxLayout(self._right_pane)
        right_lay.setContentsMargins(14, 12, 14, 12)
        right_lay.setSpacing(10)

        self._stack = QStackedWidget()
        right_lay.addWidget(self._stack, 1)

        self._shortcuts_page = _ShortcutsPage(self)
        self._register_page("Горячие клавиши", self._shortcuts_page)

        self._splitter.addWidget(self._left_pane)
        self._splitter.addWidget(self._right_pane)
        self._splitter.setStretchFactor(0, 0)
        self._splitter.setStretchFactor(1, 1)
        self._splitter.setSizes([220, 720])
        outer.addWidget(self._splitter, 1)

        # ── Нижняя панель кнопок ──────────────────────────────────────
        self._footer = QFrame()
        self._footer.setObjectName("preferencesFooter")
        footer_lay = QHBoxLayout(self._footer)
        footer_lay.setContentsMargins(12, 8, 12, 8)
        footer_lay.setSpacing(8)
        footer_lay.addStretch(1)

        self._btn_apply = QPushButton("Применить")
        self._btn_apply.clicked.connect(self._apply_changes)
        footer_lay.addWidget(self._btn_apply)

        self._btn_ok = QPushButton("OK")
        self._btn_ok.setDefault(True)
        self._btn_ok.clicked.connect(self._on_ok)
        footer_lay.addWidget(self._btn_ok)

        self._btn_cancel = QPushButton("Отмена")
        self._btn_cancel.clicked.connect(self.reject)
        footer_lay.addWidget(self._btn_cancel)
        outer.addWidget(self._footer)

        if self._nav_list.count() > 0:
            self._nav_list.setCurrentRow(0)

    def _register_page(self, title: str, widget: QWidget) -> None:
        idx = self._stack.addWidget(widget)
        self._pages.append((title, widget))
        item = QListWidgetItem(title)
        item.setData(_ROLE_TAB_INDEX, idx)
        self._nav_list.addItem(item)

    def _on_nav_row_changed(self, row: int) -> None:
        item = self._nav_list.item(row)
        if item is None:
            return
        idx = item.data(_ROLE_TAB_INDEX)
        if isinstance(idx, int) and 0 <= idx < self._stack.count():
            self._stack.setCurrentIndex(idx)

    def _filter_tabs(self, text: str) -> None:
        needle = text.strip().lower()
        for row in range(self._nav_list.count()):
            item = self._nav_list.item(row)
            if item is None:
                continue
            item.setHidden(bool(needle) and needle not in item.text().lower())

    def _apply_changes(self) -> bool:
        conflicts = self._shortcuts_page.conflicts()
        if conflicts:
            lines = []
            for key, ids in conflicts.items():
                names = ", ".join(
                    SHORTCUT_SPECS_BY_ID[i].label for i in ids if i in SHORTCUT_SPECS_BY_ID
                )
                lines.append(f"• {normalize_shortcut_text(key).upper()}: {names}")
            QMessageBox.warning(
                self,
                "Конфликт горячих клавиш",
                "Несколько команд используют одно и то же сочетание клавиш:\n\n"
                + "\n".join(lines)
                + "\n\nИзмените или очистите повторяющиеся сочетания перед сохранением.",
            )
            return False

        set_shortcut_overrides(self._shortcuts_page.current_overrides())
        if callable(self._on_applied):
            self._on_applied()
        return True

    def _on_ok(self) -> None:
        if self._apply_changes():
            self.accept()

    def refresh_theme(self) -> None:
        """Обновляет оформление окна по текущей теме приложения."""
        c = current_theme()
        input_border = getattr(c, "input_border", c.border)
        self._nav_title.setStyleSheet(f"color: {c.text_title}; font-weight: 600;")
        self._left_pane.setStyleSheet(
            f"""
            QFrame#preferencesLeftPane {{
                background-color: {c.bg_alt};
                border-right: 1px solid {c.border};
            }}
            QListWidget#preferencesNavList {{
                background-color: {c.bg_panel};
                border: 1px solid {c.border};
                border-radius: 3px;
                outline: 0;
                padding: 2px;
            }}
            QListWidget#preferencesNavList::item {{
                padding: 6px 10px;
                border-radius: 3px;
                color: {c.text};
            }}
            QListWidget#preferencesNavList::item:selected {{
                background-color: {c.select_bg};
                color: {c.select_fg};
            }}
            """
        )
        self._right_pane.setStyleSheet(
            f"""
            QLabel#preferencesPageTitle {{
                color: {c.text_title};
                font-size: 14px;
                font-weight: 600;
            }}
            QLabel#preferencesPageHint {{
                color: {c.text_dim};
            }}
            QTableWidget {{
                background-color: {c.bg_input};
                color: {c.text};
                border: 1px solid {input_border};
                gridline-color: {c.border};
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
                padding: 4px 6px;
            }}
            """
        )
        self._footer.setStyleSheet(
            f"""
            QFrame#preferencesFooter {{
                background-color: {c.bg_alt};
                border-top: 1px solid {c.border};
            }}
            """
        )
        self._btn_ok.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {c.accent};
                color: #ffffff;
                border: 1px solid {c.accent};
                border-radius: 3px;
                padding: 5px 16px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background-color: {c.accent_hover};
            }}
            """
        )
        self._shortcuts_page.highlight_conflicts()


__all__ = ["PreferencesDialog"]
