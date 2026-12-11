"""Панель параметров инструмента интерактивной постановки панели в PropertiesDock."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)
from domain.panel_placement import (
    DEFAULT_PANEL_NAMES,
    MAX_NICHE_COUNT,
    MIN_PANEL_SPAN_MM,
    NICHE_Z_ALIGNS,
    PANEL_TYPE_TITLES,
    PANEL_TYPES,
    SPAN_DIM_LABELS,
    STAMP_ANCHORS,
    THICKNESS_SIDES,
    PanelPlacementConfig,
    default_panel_name,
    niche_z_align_label,
    stamp_anchor_label,
    thickness_side_label,
)
from infra.catalog import CatalogService
from infra.logging_setup import get_logger
from ui.dialogs import SmartDoubleSpinBox
from ui.theme import current_theme

_log = get_logger("properties_ui")

_DEFAULT_NAME_SET: frozenset[str] = frozenset(DEFAULT_PANEL_NAMES.values())


class PanelPlacementPanelWidget(QWidget):
    """Встроенная панель параметров инструмента постановки панелей (без модального окна)."""

    config_changed = pyqtSignal(object)          # PanelPlacementConfig
    manual_dialog_requested = pyqtSignal(str)    # panel_type
    finish_requested = pyqtSignal()

    def __init__(self, parent=None, *, context=None):
        super().__init__(parent)
        self._app_context = context
        self._updating = False
        self._material_thickness_by_id: dict[str, float] = {}
        self._material_name_by_id: dict[str, str] = {}
        self._current_thickness_mm: float = 16.0

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        body = QWidget(scroll)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(6)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        # 1. Тип панели
        self.type_combo = QComboBox(body)
        for ptype in PANEL_TYPES:
            self.type_combo.addItem(PANEL_TYPE_TITLES[ptype], ptype)
        self.type_combo.currentIndexChanged.connect(self._on_type_changed)
        form.addRow("Тип панели:", self.type_combo)

        # 2. Способ постановки
        self.mode_combo = QComboBox(body)
        self.mode_combo.addItem("По 2 точкам", "two_point")
        self.mode_combo.addItem("В проём (1 клик)", "niche")
        self.mode_combo.addItem("Штамп (1 клик)", "stamp")
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        form.addRow("Способ:", self.mode_combo)

        # 3. Наименование
        self.name_edit = QLineEdit(body)
        self.name_edit.setPlaceholderText("По умолчанию по типу")
        self.name_edit.textEdited.connect(self._emit_config)
        self.name_edit.editingFinished.connect(self._emit_config)
        form.addRow("Наименование:", self.name_edit)

        # 4. Материал из каталога + толщина
        self.material_combo = QComboBox(body)
        self.material_combo.currentIndexChanged.connect(self._on_material_changed)
        form.addRow("Материал:", self.material_combo)

        self.thickness_value_label = QLabel("16 мм (из материала)", body)
        form.addRow("Толщина:", self.thickness_value_label)

        # 5. Сторона толщины (Space)
        self.side_label = QLabel("Толщина (Space):", body)
        self.side_combo = QComboBox(body)
        self.side_combo.setToolTip("Направление толщины от опорной плоскости (горячая клавиша Space)")
        self.side_combo.currentIndexChanged.connect(self._emit_config)
        form.addRow(self.side_label, self.side_combo)

        layout.addLayout(form)

        # 6A. Габариты для штампа / запасные размеры для 2D-вида
        self.dims_container = QWidget(body)
        dims_wrap = QVBoxLayout(self.dims_container)
        dims_wrap.setContentsMargins(0, 0, 0, 0)
        dims_wrap.setSpacing(6)

        self.dims_section_label = QLabel("Размеры штампа / 2D-вида", self.dims_container)
        dims_wrap.addWidget(self.dims_section_label)

        dims_form = QFormLayout()
        dims_form.setContentsMargins(0, 0, 0, 0)
        dims_form.setSpacing(6)
        dims_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self.dim1_label = QLabel("Высота (Y), мм:", self.dims_container)
        self.dim1_spin = self._make_spin(720.0, parent=self.dims_container)
        self.dim1_spin.valueChanged.connect(self._emit_config)
        dims_form.addRow(self.dim1_label, self.dim1_spin)

        self.dim2_label = QLabel("Глубина (Z), мм:", self.dims_container)
        self.dim2_spin = self._make_spin(560.0, parent=self.dims_container)
        self.dim2_spin.valueChanged.connect(self._emit_config)
        dims_form.addRow(self.dim2_label, self.dim2_spin)

        self.anchor_label = QLabel("Угол / привязка (Q / Tab):", self.dims_container)
        self.anchor_combo = QComboBox(self.dims_container)
        for anc in STAMP_ANCHORS:
            self.anchor_combo.addItem(stamp_anchor_label(anc, "vertical"), anc)
        self.anchor_combo.setToolTip(
            "Переключение угла или центра плоскости штампа (горячие клавиши Q / Tab, Shift — назад)"
        )
        self.anchor_combo.currentIndexChanged.connect(self._emit_config)
        dims_form.addRow(self.anchor_label, self.anchor_combo)
        dims_wrap.addLayout(dims_form)
        layout.addWidget(self.dims_container)

        # 6B. Параметры режима «В проём (1 клик)»
        self.niche_container = QWidget(body)
        niche_wrap = QVBoxLayout(self.niche_container)
        niche_wrap.setContentsMargins(0, 0, 0, 0)
        niche_wrap.setSpacing(6)

        self.niche_section_label = QLabel("Параметры проёма (1 клик)", self.niche_container)
        niche_wrap.addWidget(self.niche_section_label)

        niche_form = QFormLayout()
        niche_form.setContentsMargins(0, 0, 0, 0)
        niche_form.setSpacing(6)
        niche_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self.niche_count_label = QLabel("Количество ( [ / ] ), шт.:", self.niche_container)
        self.niche_count_spin = QSpinBox(self.niche_container)
        self.niche_count_spin.setRange(1, MAX_NICHE_COUNT)
        self.niche_count_spin.setValue(1)
        self.niche_count_spin.setToolTip(
            "При N ≥ 2 делит проём на N + 1 равных просветов за один клик "
            "(клавиши [ / ] или ввод /3 во вьюпорте)"
        )
        self.niche_count_spin.valueChanged.connect(self._emit_config)
        niche_form.addRow(self.niche_count_label, self.niche_count_spin)

        self.niche_clearance_spin = self._make_offset_spin(0.0, hi=500.0, step=0.5, parent=self.niche_container)
        self.niche_clearance_spin.setToolTip(
            "Зазор с каждой стороны между панелью и стенками проёма (например, 2 мм для вкладного фасада)"
        )
        self.niche_clearance_spin.valueChanged.connect(self._emit_config)
        niche_form.addRow("Зазор по краям, мм:", self.niche_clearance_spin)

        self.niche_front_inset_spin = self._make_offset_spin(0.0, hi=2000.0, step=1.0, parent=self.niche_container)
        self.niche_front_inset_spin.setToolTip(
            "Отступ панели от переднего края проёма внутрь (например, 10–20 мм для внутренней полки)"
        )
        self.niche_front_inset_spin.valueChanged.connect(self._emit_config)
        niche_form.addRow("Отступ спереди, мм:", self.niche_front_inset_spin)

        self.niche_back_inset_spin = self._make_offset_spin(0.0, hi=2000.0, step=1.0, parent=self.niche_container)
        self.niche_back_inset_spin.setToolTip("Отступ от заднего края проёма (например, под заднюю стенку ХДФ)")
        self.niche_back_inset_spin.valueChanged.connect(self._emit_config)
        niche_form.addRow("Отступ сзади, мм:", self.niche_back_inset_spin)

        self.niche_z_align_label = QLabel("Положение Z (Tab):", self.niche_container)
        self.niche_z_align_combo = QComboBox(self.niche_container)
        for align in NICHE_Z_ALIGNS:
            self.niche_z_align_combo.addItem(niche_z_align_label(align), align)
        self.niche_z_align_combo.setToolTip("Расположение фронтальной панели по глубине проёма (горячая клавиша Tab)")
        self.niche_z_align_combo.currentIndexChanged.connect(self._emit_config)
        niche_form.addRow(self.niche_z_align_label, self.niche_z_align_combo)

        niche_wrap.addLayout(niche_form)
        layout.addWidget(self.niche_container)

        # 7. Опции
        self.groove_cb = QCheckBox("Паз 4×6 мм под ХДФ (сзади)", body)
        self.groove_cb.toggled.connect(self._emit_config)
        layout.addWidget(self.groove_cb)

        self.serial_cb = QCheckBox("Серийная постановка (не выходить)", body)
        self.serial_cb.setChecked(True)
        self.serial_cb.toggled.connect(self._emit_config)
        layout.addWidget(self.serial_cb)

        # 8. Действия
        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 4, 0, 0)
        btn_row.setSpacing(6)

        self.btn_manual = QPushButton("По координатам…", body)
        self.btn_manual.setToolTip("Открыть классический диалог ввода точных размеров и координат XYZ")
        self.btn_manual.clicked.connect(self._on_manual_clicked)
        btn_row.addWidget(self.btn_manual)

        self.btn_finish = QPushButton("Завершить", body)
        self.btn_finish.setToolTip("Выйти из режима постановки (Esc)")
        self.btn_finish.clicked.connect(self.finish_requested.emit)
        btn_row.addWidget(self.btn_finish)
        layout.addLayout(btn_row)

        # 9. Подсказка управления
        self.hint_label = QLabel("", body)
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)
        layout.addStretch(1)

        scroll.setWidget(body)
        root.addWidget(scroll)

        self._reload_materials()
        self._refresh_type_dependent_labels("vertical", keep_side="positive", keep_anchor="min")
        self._update_mode_visibility("two_point", "vertical")
        self.refresh_theme()

    @staticmethod
    def _make_spin(val: float, *, parent=None) -> SmartDoubleSpinBox:
        sb = SmartDoubleSpinBox(parent)
        sb.setRange(MIN_PANEL_SPAN_MM, 50000.0)
        sb.setDecimals(1)
        sb.setValue(float(val))
        return sb

    @staticmethod
    def _make_offset_spin(val: float, *, hi: float, step: float, parent=None) -> SmartDoubleSpinBox:
        sb = SmartDoubleSpinBox(parent)
        sb.setRange(0.0, float(hi))
        sb.setDecimals(1)
        sb.setSingleStep(float(step))
        sb.setValue(float(val))
        return sb

    def _get_catalog(self):
        ctx = self._app_context
        if ctx is not None and getattr(ctx, "catalog", None) is not None:
            return ctx.catalog
        return CatalogService.instance()

    def _reload_materials(self) -> None:
        self._material_thickness_by_id.clear()
        self._material_name_by_id.clear()
        prev_id = str(self.material_combo.currentData() or "")
        self.material_combo.blockSignals(True)
        self.material_combo.clear()
        try:
            cat = self._get_catalog()
            mats = cat.list_materials()
            default_mat = cat.default_material()
        except Exception:
            _log.exception("Не удалось загрузить материалы каталога для панели постановки")
            mats = []
            default_mat = None

        if mats:
            for mat in mats:
                label = f"{mat.display_name} ({mat.thickness_mm:g} мм)"
                self.material_combo.addItem(label, mat.id)
                self._material_thickness_by_id[mat.id] = float(mat.thickness_mm)
                self._material_name_by_id[mat.id] = str(mat.display_name)
        else:
            self.material_combo.addItem("По умолчанию (16 мм)", "")
            self._material_thickness_by_id[""] = 16.0
            self._material_name_by_id[""] = ""

        target_id = prev_id or (default_mat.id if default_mat is not None else "")
        idx = self.material_combo.findData(target_id)
        if idx < 0:
            idx = 0
        self.material_combo.setCurrentIndex(idx)
        cur_id = str(self.material_combo.currentData() or "")
        self._current_thickness_mm = float(self._material_thickness_by_id.get(cur_id, 16.0))
        self.thickness_value_label.setText(f"{self._current_thickness_mm:g} мм (из материала)")
        self.material_combo.blockSignals(False)

    def refresh_theme(self) -> None:
        """Обновляет цвета подписей в соответствии с текущей темой."""
        c = current_theme()
        heading_css = f"color: {c.heading}; font-weight: bold; font-size: 11px; margin-top: 4px;"
        self.dims_section_label.setStyleSheet(heading_css)
        self.niche_section_label.setStyleSheet(heading_css)
        self.thickness_value_label.setStyleSheet(f"color: {c.text_dim};")
        self.hint_label.setStyleSheet(f"color: {c.text_dim}; font-size: 11px; margin-top: 4px;")

    def _refresh_type_dependent_labels(
        self,
        panel_type: str,
        *,
        keep_side: str,
        keep_anchor: str | None = None,
    ) -> None:
        d1_lbl, d2_lbl = SPAN_DIM_LABELS.get(panel_type, ("Размер 1, мм", "Размер 2, мм"))
        self.dim1_label.setText(f"{d1_lbl}:")
        self.dim2_label.setText(f"{d2_lbl}:")

        self.side_combo.blockSignals(True)
        self.side_combo.clear()
        for side in THICKNESS_SIDES:
            self.side_combo.addItem(thickness_side_label(panel_type, side), side)
        idx = self.side_combo.findData(keep_side)
        self.side_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.side_combo.blockSignals(False)

        target_anchor = keep_anchor if keep_anchor is not None else str(self.anchor_combo.currentData() or "min")
        self.anchor_combo.blockSignals(True)
        self.anchor_combo.clear()
        for anc in STAMP_ANCHORS:
            self.anchor_combo.addItem(stamp_anchor_label(anc, panel_type), anc)
        a_idx = self.anchor_combo.findData(target_anchor)
        self.anchor_combo.setCurrentIndex(a_idx if a_idx >= 0 else 0)
        self.anchor_combo.blockSignals(False)

    def _update_mode_visibility(self, mode: str, panel_type: str) -> None:
        is_niche = mode == "niche"
        is_stamp = mode == "stamp"
        is_niche_frontal = is_niche and panel_type == "frontal"

        self.dims_container.setVisible(not is_niche)
        self.niche_container.setVisible(is_niche)

        self.anchor_label.setVisible(is_stamp)
        self.anchor_combo.setVisible(is_stamp)
        if is_stamp:
            self.dims_section_label.setText("Параметры штампа (1 клик)")
        else:
            self.dims_section_label.setText("Размеры по умолчанию (для 2D-вида)")

        self.niche_count_label.setVisible(is_niche and not is_niche_frontal)
        self.niche_count_spin.setVisible(is_niche and not is_niche_frontal)
        self.niche_z_align_label.setVisible(is_niche_frontal)
        self.niche_z_align_combo.setVisible(is_niche_frontal)
        self.side_label.setVisible(not is_niche_frontal)
        self.side_combo.setVisible(not is_niche_frontal)

        if is_niche:
            self.hint_label.setText(
                "Наведите внутрь проёма и кликните ЛКМ (или Enter)\n"
                "Ввод с клавиатуры: 300 (снизу/слева), -250 (сверху/справа), /3 (деление)\n"
                "[ / ] — кол-во панелей | Space — сторона | Tab — фасад Z\n"
                "Ctrl — шаг сетки | ПКМ / Esc — сброс / выход"
            )
        elif is_stamp:
            self.hint_label.setText(
                "Без клика: размер 1 → Enter → размер 2 → Enter → ЛКМ (поставить)\n"
                "Быстрый ввод парой: 720x560 + Enter (или формулы 600-32)\n"
                "Space — сторона толщины | Q / Tab — 4 угла и центр | Ctrl — магнит\n"
                "ПКМ / Esc — шаг назад / выход"
            )
        else:
            self.hint_label.setText(
                "ЛКМ — 1-й угол → размер 1 → Enter → размер 2 → Enter (или 2-й клик)\n"
                "Быстрый ввод парой: 720x560, 600-32x500 + Enter\n"
                "Space — сторона толщины | Ctrl — усилить магнит\n"
                "ПКМ / Esc — шаг назад / сброс 1-й точки / выход"
            )

    def load_config(self, config: PanelPlacementConfig, *, reload_materials: bool = True) -> None:
        """Синхронизирует виджеты с переданной конфигурацией без повторной эмиссии сигнала."""
        self._updating = True
        try:
            if reload_materials:
                self._reload_materials()

            t_idx = self.type_combo.findData(config.panel_type)
            if t_idx >= 0:
                self.type_combo.setCurrentIndex(t_idx)

            m_idx = self.mode_combo.findData(config.mode)
            if m_idx >= 0:
                self.mode_combo.setCurrentIndex(m_idx)

            if not self.name_edit.hasFocus():
                self.name_edit.setText(config.effective_base_name())

            if config.material_id:
                mat_idx = self.material_combo.findData(config.material_id)
                if mat_idx >= 0:
                    self.material_combo.setCurrentIndex(mat_idx)
            cur_mat_id = str(self.material_combo.currentData() or "")
            t_mm = float(self._material_thickness_by_id.get(cur_mat_id, config.thickness_mm))
            self._current_thickness_mm = t_mm if t_mm > 0 else float(config.thickness_mm)
            self.thickness_value_label.setText(f"{self._current_thickness_mm:g} мм (из материала)")

            self._refresh_type_dependent_labels(
                config.panel_type,
                keep_side=config.thickness_side,
                keep_anchor=config.stamp_anchor,
            )
            self._update_mode_visibility(config.mode, config.panel_type)

            self.dim1_spin.setValue(float(config.stamp_dim1_mm))
            self.dim2_spin.setValue(float(config.stamp_dim2_mm))

            self.niche_count_spin.setValue(int(config.niche_count))
            self.niche_clearance_spin.setValue(float(config.niche_clearance_mm))
            self.niche_front_inset_spin.setValue(float(config.niche_front_inset_mm))
            self.niche_back_inset_spin.setValue(float(config.niche_back_inset_mm))
            z_idx = self.niche_z_align_combo.findData(config.niche_z_align)
            if z_idx >= 0:
                self.niche_z_align_combo.setCurrentIndex(z_idx)

            self.groove_cb.setChecked(bool(config.has_groove))
            self.serial_cb.setChecked(bool(config.serial_mode))
        finally:
            self._updating = False

    def current_config(self) -> PanelPlacementConfig:
        """Собирает актуальный ``PanelPlacementConfig`` из значений элементов панели."""
        ptype = str(self.type_combo.currentData() or "vertical")
        mode = str(self.mode_combo.currentData() or "two_point")
        mat_id = str(self.material_combo.currentData() or "")
        t_mm = float(self._material_thickness_by_id.get(mat_id, self._current_thickness_mm))
        mat_name = str(self._material_name_by_id.get(mat_id, ""))
        side = str(self.side_combo.currentData() or "positive")
        anchor = str(self.anchor_combo.currentData() or "min")
        z_align = str(self.niche_z_align_combo.currentData() or "front")
        raw_name = self.name_edit.text().strip()
        return PanelPlacementConfig(
            panel_type=ptype,
            mode=mode,
            name=raw_name or default_panel_name(ptype),
            material_id=mat_id,
            material_name=mat_name,
            thickness_mm=t_mm,
            thickness_side=side,
            stamp_dim1_mm=float(self.dim1_spin.value()),
            stamp_dim2_mm=float(self.dim2_spin.value()),
            stamp_anchor=anchor,
            niche_clearance_mm=float(self.niche_clearance_spin.value()),
            niche_front_inset_mm=float(self.niche_front_inset_spin.value()),
            niche_back_inset_mm=float(self.niche_back_inset_spin.value()),
            niche_z_align=z_align,
            niche_count=int(self.niche_count_spin.value()),
            has_groove=self.groove_cb.isChecked(),
            serial_mode=self.serial_cb.isChecked(),
        )

    def _on_type_changed(self) -> None:
        if self._updating:
            return
        ptype = str(self.type_combo.currentData() or "vertical")
        mode = str(self.mode_combo.currentData() or "two_point")
        keep_side = str(self.side_combo.currentData() or "positive")
        keep_anchor = str(self.anchor_combo.currentData() or "min")
        self._updating = True
        try:
            self._refresh_type_dependent_labels(ptype, keep_side=keep_side, keep_anchor=keep_anchor)
            self._update_mode_visibility(mode, ptype)
            cur_name = self.name_edit.text().strip()
            if not cur_name or cur_name in _DEFAULT_NAME_SET:
                self.name_edit.setText(default_panel_name(ptype))
        finally:
            self._updating = False
        self._emit_config()

    def _on_mode_changed(self) -> None:
        if self._updating:
            return
        mode = str(self.mode_combo.currentData() or "two_point")
        ptype = str(self.type_combo.currentData() or "vertical")
        self._update_mode_visibility(mode, ptype)
        self._emit_config()

    def _on_material_changed(self) -> None:
        if self._updating:
            return
        mat_id = str(self.material_combo.currentData() or "")
        self._current_thickness_mm = float(self._material_thickness_by_id.get(mat_id, 16.0))
        self.thickness_value_label.setText(f"{self._current_thickness_mm:g} мм (из материала)")
        self._emit_config()

    def _on_manual_clicked(self) -> None:
        ptype = str(self.type_combo.currentData() or "vertical")
        self.manual_dialog_requested.emit(ptype)

    def _emit_config(self) -> None:
        if self._updating:
            return
        self.config_changed.emit(self.current_config())
