"""Конструктор параметрической фурнитуры (крепёж по стыку).

Макет:
  [Параметрическая | Пользовательская]
  ┌────┬─────────────────────┬──────────────────┐
  │ ик │  схемы с размерами  │  3D предпросмотр │
  │ он │                     │                  │
  │ ки │  таблица параметров │                  │
  │    │  [+] [×] [копия]    │                  │
  └────┴─────────────────────┴──────────────────┘
Реализованы типы «Петля», «Конфирмат», «Эксцентриковая стяжка», «Двухсторонняя стяжка», «Полкодержатель», «Уголок» и «Шкант»; остальные кнопки-заглушки.
"""

from __future__ import annotations
import re
from PyQt6.QtCore import QByteArray, QRectF
from PyQt6.QtGui import QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QSizePolicy, QStyledItemDelegate
from pathlib import Path
from PyQt6.QtCore import (
    Qt,
    QSize,
    QEvent,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QKeySequence,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from domain.fastener_constructor import (
    ConfirmatParams,
    CornerBracketParams,
    DoubleMinifixParams,
    DowelParams,
    EccentricParams,
    HingeParams,
    ShelfPinParams,
    load_confirmat_rows,
    load_corner_bracket_rows,
    load_double_minifix_rows,
    load_dowel_rows,
    load_eccentric_rows,
    load_hinge_rows,
    load_shelf_pin_rows,
    recalculate_confirmat_row,
    recalculate_corner_bracket_row,
    recalculate_double_minifix_row,
    recalculate_dowel_row,
    recalculate_eccentric_row,
    recalculate_hinge_row,
    recalculate_shelf_pin_row,
)
from ui.icon_utils import render_svg_icon
from ui.joint_schemes_tab import JointSchemesTab
from ui.theme import current_theme
from ui.fastener_constructor_table import (
    FastenerTableLogicMixin,
    _BASE_DIALOG_TITLE,
    _COL_TO_FIELD,
    _FORMULA_ROLE,
    _IMPLEMENTED_TYPES,
)
from ui.fastener_preview3d import (
    ConfirmatPreview3D,
    _ICONS,
    _SCHEME_FILES_BY_TYPE,
)

_SVG_HEX_RE = re.compile(r"#[0-9a-fA-F]{6}(?![0-9a-fA-F])")


def _recolor_svg(raw: str, *, for_dark: bool) -> str:
    """Подменяет палитру SVG под светлую / тёмную тему.

    Монохромные иконки типов (серая шкала) на тёмной теме инвертируются.
    Схемы group/group2 сохраняют прежнюю CAD-палитру.
    """
    if for_dark:
        mapping = {
            # монохромные иконки типов: инверсия серой шкалы под тёмный фон
            "#0c0e12": "#e9edf3",
            "#4e535c": "#cfd6e0",
            "#7b828e": "#a8b0bc",
            "#a8b0bc": "#7b828e",
            "#cfd6e0": "#4e535c",
            "#e9edf3": "#2a2e36",
            "#ffffff": "#1a1d22",
            "#0C0E12": "#e9edf3",
            "#4E535C": "#cfd6e0",
            "#7B828E": "#a8b0bc",
            "#A8B0BC": "#7b828e",
            "#CFD6E0": "#4e535c",
            "#E9EDF3": "#2a2e36",
            "#FFFFFF": "#1a1d22",
            # схемы (group.svg) — почти чёрные тела панелей
            "#0F141C": "#334155",
            "#1E293B": "#475569",
            "#0f141c": "#334155",
            "#1e293b": "#475569",
            # вспомогательные на схемах
            "#787880": "#94a3b8",
        }
    else:
        mapping = {
            # светлая тема: монохром оставляем как есть (тёмный на светлом)
            # схемы: светлая CAD-палитра на белом фоне
            "#0F141C": "#94a3b8",
            "#1E293B": "#cbd5e1",
            "#0f141c": "#94a3b8",
            "#1e293b": "#cbd5e1",
            "#787880": "#64748b",
            # контуры панелей/винта → тёмно-графитовые
            "#E2F1FF": "#1e293b",
            "#e2f1ff": "#1e293b",
            # осевая линия
            "#F43F5E": "#e11d48",
            "#f43f5e": "#e11d48",
            # размерные линии и подписи D1/D2/H
            "#38BDF8": "#0284c7",
            "#38bdf8": "#0284c7",
            "#7DD3FC": "#0369a1",
            "#7dd3fc": "#0369a1",
            # размерная линия и подпись H1 (жёлтый → контрастный янтарный)
            "#FBBF24": "#d97706",
            "#fbbf24": "#d97706",
            "#FDE68A": "#b45309",
            "#fde68a": "#b45309",
        }
    # Один проход по регулярному выражению: цепочка str.replace перекрашивала уже
    # заменённые цвета повторно (например, #0c0e12 → #e9edf3 → #2a2e36).
    lowered = {old.lower(): new for old, new in mapping.items()}
    return _SVG_HEX_RE.sub(lambda m: lowered.get(m.group(0).lower(), m.group(0)), raw)


def _themed_fastener_icon(svg_path: Path, size: int = 48) -> QIcon:
    """Рендерит SVG-иконку с перекраской под текущую тему (без подложки — обводка только у кнопки)."""
    if not svg_path.is_file():
        return QIcon()
    try:
        raw = svg_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return QIcon(str(svg_path))

    c = current_theme()
    raw = _recolor_svg(raw, for_dark=(c.name == "dark"))

    renderer = QSvgRenderer(QByteArray(raw.encode("utf-8")))
    if not renderer.isValid():
        return QIcon(str(svg_path))

    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    # Небольшой внутренний отступ, чтобы иконка не касалась синей рамки selected
    margin = max(2, size // 14)
    renderer.render(painter, QRectF(margin, margin, size - 2 * margin, size - 2 * margin))
    painter.end()
    return QIcon(pm)


class _SchemeWidget(QWidget):
    """Некликабельные схемы с размерными линиями (SVG конфирмата, эксцентрика или шканта)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._fastener_type: str = "confirmat"
        self._renderers: list[QSvgRenderer] = []
        self._theme_name: str = ""
        self.refresh_theme()

    def set_fastener_type(self, type_id: str) -> None:
        """Переключает набор отображаемых SVG-схем под выбранный тип фурнитуры."""
        target = type_id if type_id in _SCHEME_FILES_BY_TYPE else "confirmat"
        if target == self._fastener_type and self._renderers:
            return
        self._fastener_type = target
        self.refresh_theme()

    def refresh_theme(self) -> None:
        """Перезагружает и перекрашивает SVG-схемы под текущую тему."""
        c = current_theme()
        self._theme_name = c.name
        for_dark = c.name == "dark"
        files = _SCHEME_FILES_BY_TYPE.get(self._fastener_type, ("group.svg", "group2.svg"))
        renderers: list[QSvgRenderer] = []
        for name in files:
            path = _ICONS / name
            if not path.is_file():
                continue
            try:
                raw = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            raw = _recolor_svg(raw, for_dark=for_dark)
            r = QSvgRenderer(QByteArray(raw.encode("utf-8")))
            if r.isValid():
                renderers.append(r)
        self._renderers = renderers
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self._theme_name != current_theme().name:
            self.refresh_theme()
        if not self._renderers:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        n = len(self._renderers)
        margin = 8
        gap = 12
        avail_w = self.width() - 2 * margin - gap * (n - 1)
        cell_w = avail_w / max(n, 1)
        cell_h = self.height() - 2 * margin
        for i, r in enumerate(self._renderers):
            x = margin + i * (cell_w + gap)
            vb = r.viewBoxF()
            if vb.width() <= 0 or vb.height() <= 0:
                continue
            scale = min(cell_w / vb.width(), cell_h / vb.height())
            w = vb.width() * scale
            h = vb.height() * scale
            rx = x + (cell_w - w) / 2
            ry = margin + (cell_h - h) / 2
            from PyQt6.QtCore import QRectF
            r.render(p, QRectF(rx, ry, w, h))
        p.end()


class _FormulaCellDelegate(QStyledItemDelegate):
    """При редактировании ячейки с формулой открывает исходное выражение ``=...``."""

    def setEditorData(self, editor, index) -> None:  # noqa: N802
        formula = index.data(_FORMULA_ROLE)
        if formula and isinstance(editor, QLineEdit):
            editor.setText(f"={formula}")
            editor.selectAll()
            return
        super().setEditorData(editor, index)


# Типы в левой панели (порядок = как в макете)
_TYPE_BUTTONS: list[tuple[str, str, str]] = [
    ("hinge", "Петля", "hinge.svg"),
    ("confirmat", "Конфирмат", "confirmat.svg"),
    ("minifix", "Эксцентриковая стяжка", "minifix.svg"),
    ("double_minifix", "Двухсторонняя стяжка", "double_minifix.svg"),
    ("shelf_pin", "Полкодержатель", "shelf_pin.svg"),
    ("corner_bracket", "Уголок", "corner_bracket.svg"),
    ("dowel", "Шкант", "dowel.svg"),
    ("handle", "Ручка", "handle.svg"),
]


class FastenerConstructorDialog(FastenerTableLogicMixin, QDialog):
    """Окно конструктора параметрической фурнитуры и схем стыков."""

    fastener_accepted = pyqtSignal(dict)  # выбранный вариант → dict
    scheme_accepted = pyqtSignal(dict)    # выбранная схема стыка → dict

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        panel_thickness: float = 16.0,
        initial_tab: str = "parametric",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(_BASE_DIALOG_TITLE)
        # Комфортный стартовый размер: таблица + схемы + 3D и вкладка «Стыки» без обрезки
        self.setMinimumSize(1000, 640)
        self.resize(1220, 760)
        self.setSizeGripEnabled(True)
        self._geometry_initialized = False

        self._current_type = "confirmat"
        self._panel_thickness = max(4.0, min(50.0, float(panel_thickness or 16.0)))
        loaded_rows, initial_sel = load_confirmat_rows()
        self._rows: list[ConfirmatParams] = [r.clone() for r in loaded_rows]
        self._saved_rows: list[ConfirmatParams] = [r.clone() for r in loaded_rows]
        for row in self._rows:
            if row.formulas:
                recalculate_confirmat_row(row, panel_thickness=self._panel_thickness)

        loaded_ecc, initial_ecc_sel = load_eccentric_rows()
        self._eccentric_rows: list[EccentricParams] = [r.clone() for r in loaded_ecc]
        self._saved_eccentric_rows: list[EccentricParams] = [r.clone() for r in loaded_ecc]
        for row in self._eccentric_rows:
            if row.formulas:
                recalculate_eccentric_row(row, panel_thickness=self._panel_thickness)

        loaded_dm, initial_dm_sel = load_double_minifix_rows()
        self._double_minifix_rows: list[DoubleMinifixParams] = [r.clone() for r in loaded_dm]
        self._saved_double_minifix_rows: list[DoubleMinifixParams] = [r.clone() for r in loaded_dm]
        for row in self._double_minifix_rows:
            if row.formulas:
                recalculate_double_minifix_row(row, panel_thickness=self._panel_thickness)

        loaded_dowel, initial_dowel_sel = load_dowel_rows()
        self._dowel_rows: list[DowelParams] = [r.clone() for r in loaded_dowel]
        self._saved_dowel_rows: list[DowelParams] = [r.clone() for r in loaded_dowel]
        for row in self._dowel_rows:
            if row.formulas:
                recalculate_dowel_row(row, panel_thickness=self._panel_thickness)

        loaded_hinge, initial_hinge_sel = load_hinge_rows()
        self._hinge_rows: list[HingeParams] = [r.clone() for r in loaded_hinge]
        self._saved_hinge_rows: list[HingeParams] = [r.clone() for r in loaded_hinge]
        for row in self._hinge_rows:
            if row.formulas:
                recalculate_hinge_row(row, panel_thickness=self._panel_thickness)

        loaded_sp, initial_sp_sel = load_shelf_pin_rows()
        self._shelf_pin_rows: list[ShelfPinParams] = [r.clone() for r in loaded_sp]
        self._saved_shelf_pin_rows: list[ShelfPinParams] = [r.clone() for r in loaded_sp]
        for row in self._shelf_pin_rows:
            if row.formulas:
                recalculate_shelf_pin_row(row, panel_thickness=self._panel_thickness)

        loaded_cb, initial_cb_sel = load_corner_bracket_rows()
        self._corner_bracket_rows: list[CornerBracketParams] = [r.clone() for r in loaded_cb]
        self._saved_corner_bracket_rows: list[CornerBracketParams] = [r.clone() for r in loaded_cb]
        for row in self._corner_bracket_rows:
            if row.formulas:
                recalculate_corner_bracket_row(row, panel_thickness=self._panel_thickness)

        self._initial_selected_row: int = initial_sel
        self._selected_row_by_type: dict[str, int] = {
            "hinge": initial_hinge_sel,
            "confirmat": initial_sel,
            "minifix": initial_ecc_sel,
            "double_minifix": initial_dm_sel,
            "dowel": initial_dowel_sel,
            "shelf_pin": initial_sp_sel,
            "corner_bracket": initial_cb_sel,
        }
        self._last_dm_preview_row_idx: int = -1
        self._type_buttons: dict[str, QToolButton] = {}
        self._last_error: str = ""
        self._syncing_formula_bar: bool = False
        self._applied_theme_name: str = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        # ── Вкладки Параметрическая / Стыки / Пользовательская ──────
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_parametric_page(), "Параметрическая")
        self.joint_schemes_tab = JointSchemesTab(
            self,
            get_constructor_fasteners=self._collect_constructor_fastener_dicts,
        )
        self.joint_schemes_tab.dirty_changed.connect(self._on_schemes_dirty_changed)
        self.joint_schemes_tab.scheme_activated.connect(self._on_scheme_double_clicked)
        self._joints_tab_index: int = self.tabs.addTab(self.joint_schemes_tab, "Стыки")
        user_page = QWidget()
        user_l = QVBoxLayout(user_page)
        self._user_stub = QLabel("Пользовательская фурнитура — скоро.")
        self._user_stub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        user_l.addWidget(self._user_stub)
        self.tabs.addTab(user_page, "Пользовательская")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        root.addWidget(self.tabs, 1)

        # ── OK / Cancel ─────────────────────────────────────────────
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        save_shortcut = QShortcut(QKeySequence.StandardKey.Save, self)
        save_shortcut.activated.connect(self._save_active_tab)

        self._select_type("confirmat", initial=True)
        self._apply_theme(force=True)
        self._sync_formula_bar()
        self._sync_preview()
        if str(initial_tab or "").strip().lower() in ("joints", "schemes", "стыки"):
            self.tabs.setCurrentIndex(self._joints_tab_index)

    # ── parametric page ─────────────────────────────────────────────

    def _build_parametric_page(self) -> QWidget:
        page = QWidget()
        outer = QHBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Левая колонка иконок (крупнее + перекраска под тему)
        self._left_bar = QFrame()
        self._left_bar.setObjectName("fastenerTypeBar")
        self._left_bar.setFixedWidth(64)
        left_l = QVBoxLayout(self._left_bar)
        left_l.setContentsMargins(6, 10, 6, 10)
        left_l.setSpacing(6)

        icon_px = 44
        for type_id, title, icon_name in _TYPE_BUTTONS:
            btn = QToolButton()
            btn.setCheckable(True)
            btn.setAutoExclusive(True)
            btn.setToolTip(title)
            btn.setIconSize(QSize(icon_px, icon_px))
            icon_path = _ICONS / icon_name
            if not icon_path.is_file():
                btn.setText(title[:1])
            btn.setFixedSize(52, 52)
            btn.setEnabled(type_id in _IMPLEMENTED_TYPES)
            if type_id not in _IMPLEMENTED_TYPES:
                btn.setToolTip(f"{title} (скоро)")
            btn.clicked.connect(lambda checked, t=type_id: self._select_type(t) if checked else None)
            left_l.addWidget(btn)
            self._type_buttons[type_id] = btn
        left_l.addStretch(1)
        outer.addWidget(self._left_bar)

        # Центр + справа
        mid_split = QSplitter(Qt.Orientation.Horizontal)
        mid_split.setChildrenCollapsible(False)

        # Центральная колонка: схемы + таблица + кнопки
        center = QWidget()
        center_l = QVBoxLayout(center)
        center_l.setContentsMargins(8, 8, 8, 8)
        center_l.setSpacing(8)

        self.scheme = _SchemeWidget()
        center_l.addWidget(self.scheme)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["№", "Наименование", "D1", "D2", "H", "H1"])
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col in (2, 3, 4, 5):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self._formula_delegate = _FormulaCellDelegate(self.table)
        for col in _COL_TO_FIELD:
            self.table.setItemDelegateForColumn(col, self._formula_delegate)
        self.table.itemChanged.connect(self._on_table_item_changed)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        self.table.currentCellChanged.connect(self._on_current_cell_changed)
        center_l.addWidget(self.table, 1)

        ctrl_h = 28

        # Строка формулы (fx): растягивается на всю ширину таблицы
        fx_row = QHBoxLayout()
        fx_row.setContentsMargins(0, 0, 0, 0)
        fx_row.setSpacing(6)
        self.fx_tag = QLabel("fx  H1:")
        self.fx_tag.setMinimumWidth(46)

        self.formula_edit = QLineEdit()
        self.formula_edit.setFixedHeight(ctrl_h)
        self.formula_edit.setPlaceholderText("Число или формула: =H - t + 4, D1 - 3, round(H*0.76, 1)")
        self.formula_edit.returnPressed.connect(self._apply_formula_bar)

        self.btn_apply_fx = QPushButton("Применить")
        self.btn_apply_fx.setFixedHeight(ctrl_h)
        self.btn_apply_fx.setMinimumWidth(96)
        self.btn_apply_fx.clicked.connect(self._apply_formula_bar)

        fx_row.addWidget(self.fx_tag)
        fx_row.addWidget(self.formula_edit, 1)
        fx_row.addWidget(self.btn_apply_fx)
        center_l.addLayout(fx_row)

        # Единый ряд кнопок таблицы + контрастный переключатель толщины плиты t справа
        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(6)
        self.btn_add = QPushButton("Добавить +")
        self.btn_del = QPushButton("Удалить ×")
        self.btn_copy = QPushButton("Копия")
        self.btn_copy.setToolTip("Создать копию выбранной строки")
        self.btn_save = QPushButton("Сохранить")
        self.btn_save.setToolTip("Сохранить таблицу крепежа (Ctrl+S)")
        for b in (self.btn_add, self.btn_del, self.btn_copy, self.btn_save):
            b.setFixedHeight(ctrl_h)
        self.btn_add.clicked.connect(self._add_row)
        self.btn_del.clicked.connect(self._delete_row)
        self.btn_copy.clicked.connect(self._copy_row)
        self.btn_save.clicked.connect(self._save_rows)

        self._t_lbl = QLabel("Плита t:")
        self._t_lbl.setToolTip("Толщина плиты для предпросмотра и расчёта формул с переменной t")
        self.thickness_spin = QDoubleSpinBox()
        self.thickness_spin.setFixedSize(96, ctrl_h)
        self.thickness_spin.setRange(4.0, 50.0)
        self.thickness_spin.setDecimals(1)
        self.thickness_spin.setSingleStep(1.0)
        self.thickness_spin.setSuffix(" мм")
        self.thickness_spin.setValue(self._panel_thickness)
        self.thickness_spin.setToolTip("Толщина плиты (переменная t в формулах)")
        self.thickness_spin.valueChanged.connect(self._on_thickness_changed)

        btn_row.addWidget(self.btn_add)
        btn_row.addWidget(self.btn_del)
        btn_row.addWidget(self.btn_copy)
        btn_row.addWidget(self.btn_save)
        btn_row.addStretch(1)
        btn_row.addWidget(self._t_lbl)
        btn_row.addWidget(self.thickness_spin)
        center_l.addLayout(btn_row)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        center_l.addWidget(self.status_label)

        mid_split.addWidget(center)

        # Правая колонка — 3D + переключатель 90°/180° для петли
        self._right_pane = QFrame()
        self._right_pane.setObjectName("previewPane")
        right_l = QVBoxLayout(self._right_pane)
        right_l.setContentsMargins(0, 0, 0, 0)
        right_l.setSpacing(0)

        self._hinge_mode_bar = QWidget()
        hm_l = QHBoxLayout(self._hinge_mode_bar)
        hm_l.setContentsMargins(8, 6, 8, 4)
        hm_l.setSpacing(6)
        self._hinge_mode_lbl = QLabel("Предпросмотр петли:")
        self.btn_hinge_mode_90 = QPushButton("90° обычная")
        self.btn_hinge_mode_180 = QPushButton("180° фальш-панель")
        for b in (self.btn_hinge_mode_90, self.btn_hinge_mode_180):
            b.setCheckable(True)
            b.setFixedHeight(24)
        self.btn_hinge_mode_90.setChecked(True)
        self.btn_hinge_mode_90.clicked.connect(lambda: self._set_hinge_preview_mode("90"))
        self.btn_hinge_mode_180.clicked.connect(lambda: self._set_hinge_preview_mode("180"))
        hm_l.addWidget(self._hinge_mode_lbl)
        hm_l.addStretch(1)
        hm_l.addWidget(self.btn_hinge_mode_90)
        hm_l.addWidget(self.btn_hinge_mode_180)
        self._hinge_mode_bar.setVisible(False)
        right_l.addWidget(self._hinge_mode_bar)

        self._double_minifix_mode_bar = QWidget()
        dm_l = QHBoxLayout(self._double_minifix_mode_bar)
        dm_l.setContentsMargins(8, 6, 8, 4)
        dm_l.setSpacing(6)
        self._double_minifix_mode_lbl = QLabel("Режим стыка:")
        self.btn_dm_mode_butt = QPushButton("Торец-торец")
        self.btn_dm_mode_partition = QPushButton("Сквозь перегородку")
        for b in (self.btn_dm_mode_butt, self.btn_dm_mode_partition):
            b.setCheckable(True)
            b.setFixedHeight(24)
        self.btn_dm_mode_butt.setChecked(True)
        self.btn_dm_mode_butt.clicked.connect(lambda: self._set_double_minifix_preview_mode("butt"))
        self.btn_dm_mode_partition.clicked.connect(
            lambda: self._set_double_minifix_preview_mode("partition")
        )
        dm_l.addWidget(self._double_minifix_mode_lbl)
        dm_l.addStretch(1)
        dm_l.addWidget(self.btn_dm_mode_butt)
        dm_l.addWidget(self.btn_dm_mode_partition)
        self._double_minifix_mode_bar.setVisible(False)
        right_l.addWidget(self._double_minifix_mode_bar)

        self.preview = ConfirmatPreview3D()
        right_l.addWidget(self.preview, 1)
        mid_split.addWidget(self._right_pane)

        mid_split.setStretchFactor(0, 3)
        mid_split.setStretchFactor(1, 2)
        mid_split.setSizes([720, 360])
        outer.addWidget(mid_split, 1)
        return page

    # ── live theme adaptation ───────────────────────────────────────

    def _apply_theme(self, *, force: bool = False) -> None:
        """Применяет светлую/тёмную палитру ко всем кастомным элементам диалога."""
        c = current_theme()
        if not force and self._applied_theme_name == c.name:
            return
        self._applied_theme_name = c.name
        is_dark = c.name == "dark"

        if hasattr(self, "_user_stub"):
            self._user_stub.setStyleSheet(f"color: {c.text_dim}; font-size: 13px;")

        if hasattr(self, "_left_bar"):
            # Одна обводка: только у выбранного типа (accent), без «рамки вокруг каждой иконки»
            self._left_bar.setStyleSheet(
                f"""
                QFrame#fastenerTypeBar {{
                    background: {c.bg_alt};
                    border-right: 1px solid {c.border};
                }}
                QFrame#fastenerTypeBar QToolButton {{
                    background: transparent;
                    border: 2px solid transparent;
                    border-radius: 8px;
                    padding: 2px;
                }}
                QFrame#fastenerTypeBar QToolButton:hover {{
                    background: {c.bg_panel};
                }}
                QFrame#fastenerTypeBar QToolButton:checked {{
                    background: {c.select_bg};
                    border: 2px solid {c.accent};
                }}
                QFrame#fastenerTypeBar QToolButton:disabled {{
                    background: transparent;
                    opacity: 0.45;
                }}
                """
            )

        icon_px = 44
        for type_id, _title, icon_name in _TYPE_BUTTONS:
            btn = self._type_buttons.get(type_id)
            if btn is None:
                continue
            icon_path = _ICONS / icon_name
            if icon_path.is_file():
                btn.setIcon(_themed_fastener_icon(icon_path, size=icon_px * 2))

        # Поля как в общей теме: мягкая рамка, focus — спокойный accent
        input_bg = c.bg_input
        input_border = "#454545" if is_dark else c.border
        spin_btn_bg = c.bg_panel if is_dark else c.bg_alt

        if hasattr(self, "fx_tag"):
            self.fx_tag.setStyleSheet(f"color: {c.text_dim};")
        if hasattr(self, "_t_lbl"):
            self._t_lbl.setStyleSheet(f"color: {c.text_dim};")

        if hasattr(self, "formula_edit"):
            self.formula_edit.setStyleSheet(
                f"""
                QLineEdit {{
                    background-color: {input_bg};
                    color: {c.text};
                    border: 1px solid {input_border};
                    border-radius: 3px;
                    padding: 2px 8px;
                }}
                QLineEdit:focus {{
                    border: 1px solid {c.accent};
                }}
                """
            )

        if hasattr(self, "thickness_spin"):
            icons_dir = Path(__file__).resolve().parent / "icons"
            chev_up = (icons_dir / "chevron_up.svg").resolve().as_posix()
            chev_dn = (icons_dir / "chevron_down.svg").resolve().as_posix()
            self.thickness_spin.setStyleSheet(
                f"""
                QDoubleSpinBox {{
                    background-color: {input_bg};
                    color: {c.text};
                    border: 1px solid {input_border};
                    border-radius: 3px;
                    padding: 2px 22px 2px 8px;
                }}
                QDoubleSpinBox:focus {{
                    border: 1px solid {c.accent};
                }}
                QDoubleSpinBox::up-button {{
                    subcontrol-origin: border;
                    subcontrol-position: top right;
                    width: 20px;
                    background-color: {spin_btn_bg};
                    border-left: 1px solid {input_border};
                    border-bottom: 1px solid {input_border};
                    border-top-right-radius: 3px;
                    margin: 0px;
                }}
                QDoubleSpinBox::down-button {{
                    subcontrol-origin: border;
                    subcontrol-position: bottom right;
                    width: 20px;
                    background-color: {spin_btn_bg};
                    border-left: 1px solid {input_border};
                    border-bottom-right-radius: 3px;
                    margin: 0px;
                }}
                QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{
                    background-color: {c.bg_input};
                }}
                QDoubleSpinBox::up-arrow {{
                    image: url({chev_up});
                    width: 10px;
                    height: 10px;
                }}
                QDoubleSpinBox::down-arrow {{
                    image: url({chev_dn});
                    width: 10px;
                    height: 10px;
                }}
                """
            )

        if hasattr(self, "table"):
            self.table.setStyleSheet(
                f"""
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
                    padding: 4px 6px;
                }}
                """
            )

        if hasattr(self, "status_label") and not self.status_label.text():
            self.status_label.setStyleSheet(f"color: {c.text_dim}; font-size: 11px;")

        if hasattr(self, "_right_pane"):
            self._right_pane.setStyleSheet(
                f"QFrame#previewPane {{ background: {c.bg_alt}; border-left: 1px solid {c.border}; }}"
            )
        if hasattr(self, "_hinge_mode_lbl"):
            self._hinge_mode_lbl.setStyleSheet(f"color: {c.text_dim}; font-size: 11px;")
        if hasattr(self, "_double_minifix_mode_lbl"):
            self._double_minifix_mode_lbl.setStyleSheet(f"color: {c.text_dim}; font-size: 11px;")
        mode_btn_css = (
            f"QPushButton {{ background: {c.bg_panel}; color: {c.text}; border: 1px solid {c.border}; "
            f"border-radius: 3px; padding: 2px 8px; font-size: 11px; }}"
            f"QPushButton:checked {{ background: {c.select_bg}; color: {c.select_fg}; "
            f"border: 1px solid {c.accent}; }}"
        )
        if hasattr(self, "btn_hinge_mode_90") and hasattr(self, "btn_hinge_mode_180"):
            self.btn_hinge_mode_90.setStyleSheet(mode_btn_css)
            self.btn_hinge_mode_180.setStyleSheet(mode_btn_css)
        if hasattr(self, "btn_dm_mode_butt") and hasattr(self, "btn_dm_mode_partition"):
            self.btn_dm_mode_butt.setStyleSheet(mode_btn_css)
            self.btn_dm_mode_partition.setStyleSheet(mode_btn_css)
        if hasattr(self, "scheme"):
            self.scheme.refresh_theme()
        if hasattr(self, "preview"):
            self.preview.refresh_theme()
        if hasattr(self, "joint_schemes_tab"):
            self.tabs.setTabIcon(
                self._joints_tab_index,
                render_svg_icon("struct_joint_scheme.svg", c.text, size=16),
            )
            self.joint_schemes_tab.refresh_theme()
        if hasattr(self, "table"):
            self._refresh_dirty_state()

    def refresh_theme(self) -> None:
        """Публичный хук обновления темы (вызывается из ui.theme.apply_theme)."""
        self._apply_theme(force=True)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._geometry_initialized:
            self._geometry_initialized = True
            self._ensure_comfortable_geometry()
        self._apply_theme()

    def _ensure_comfortable_geometry(self) -> None:
        """Подгоняет размер и позицию под доступный экран, чтобы окно не открывалось «обрезанным»."""
        screen = self.screen()
        if screen is None:
            app = QApplication.instance()
            screen = app.primaryScreen() if app is not None else None
        if screen is None:
            self.resize(max(self.width(), 1220), max(self.height(), 760))
            return

        avail = screen.availableGeometry()
        # запас от краёв экрана
        max_w = max(900, int(avail.width() * 0.92))
        max_h = max(560, int(avail.height() * 0.90))
        target_w = min(max(1220, self.minimumWidth()), max_w)
        target_h = min(max(760, self.minimumHeight()), max_h)
        self.resize(target_w, target_h)

        parent = self.parentWidget()
        if parent is not None:
            host = parent.window()
            pg = host.frameGeometry() if host is not None else parent.frameGeometry()
            x = pg.x() + max(0, (pg.width() - target_w) // 2)
            y = pg.y() + max(0, (pg.height() - target_h) // 2)
        else:
            x = avail.x() + max(0, (avail.width() - target_w) // 2)
            y = avail.y() + max(0, (avail.height() - target_h) // 2)

        # не выходим за availableGeometry
        x = min(max(x, avail.x()), avail.x() + max(0, avail.width() - target_w))
        y = min(max(y, avail.y()), avail.y() + max(0, avail.height() - target_h))
        self.move(x, y)


    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.PaletteChange,
            QEvent.Type.ApplicationPaletteChange,
            QEvent.Type.StyleChange,
        ):
            self._apply_theme()


__all__ = [
    "ConfirmatPreview3D",
    "FastenerConstructorDialog",
    "_FormulaCellDelegate",
    "_SchemeWidget",
    "_recolor_svg",
    "_themed_fastener_icon",
]
