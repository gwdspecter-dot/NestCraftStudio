# -*- coding: utf-8 -*-
"""Вкладка «Стыки» Конструктора фурнитуры: дерево групп/схем и редактор параметров стыка.

Компоновка повторяет привычную логику «Библиотеки материалов» слева (дерево групп,
подгрупп и пресетов с поиском и управлением) и параметры схемы стыка в стиле
БАЗИС-Мебельщика справа (основная/дополнительная фурнитура, тип схемы, отступ от краёв
в мм или %, смещение дополнительной фурнитуры, минимальные габариты и таблица
«Количество основной фурнитуры на длину стыка»).
"""

from __future__ import annotations
from typing import (
    Any,
    Callable,
)
from PyQt6.QtCore import (
    QSize,
    Qt,
    pyqtSignal,
)
from PyQt6.QtWidgets import (
    QSizePolicy,
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)
from domain.joint_schemes import (
    DEFAULT_LENGTH_TABLE_ROWS,
    SCHEME_TYPE_LABELS,
    SCHEME_TYPE_ORDER,
    JointSchemeLibrary,
    load_joint_scheme_library,
)
from ui.icon_utils import render_svg_icon
from ui.theme import current_theme
from ui.joint_schemes_editor import JointSchemesEditorMixin
from ui.joint_schemes_pickers import (
    FastenerPickerDialog,
    JointSchemePickerDialog,
    _KIND_GROUP,
    _KIND_SCHEME,
    _ROLE_ITEM_KIND,
    _collect_available_fasteners,
    _library_snapshot,
)


class JointSchemesTab(JointSchemesEditorMixin, QWidget):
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
        if rhdr is not None:
            rhdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            rhdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        vhdr = self.rules_table.verticalHeader()
        if vhdr is not None:
            vhdr.setVisible(False)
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
                child = item.child(idx)
                if child is not None:
                    _visit(child)

        for i in range(self._tree.topLevelItemCount()):
            top = self._tree.topLevelItem(i)
            if top is not None:
                _visit(top)


__all__ = [
    "FastenerPickerDialog",
    "JointSchemePickerDialog",
    "JointSchemesTab",
    "_collect_available_fasteners",
]
