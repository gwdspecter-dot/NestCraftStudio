"""Встроенная панель параметров авторасстановки крепежа в PropertiesDock."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from domain.auto_fastener import AutoFastenerSession
from domain.joint_schemes import JointScheme, load_joint_scheme_library
from ui.dialogs import SmartDoubleSpinBox
from ui.theme import current_theme


class AutoFastenerPanelWidget(QWidget):
    """Панель управления авторасстановкой крепежа в доке «Свойства»."""

    scheme_changed = pyqtSignal(object)  # JointScheme | None
    params_changed = pyqtSignal(float, float)  # (edge_offset_mm, step_multiple_mm)
    cam_side_changed = pyqtSignal(int)  # -1 | +1
    install_requested = pyqtSignal()
    finish_requested = pyqtSignal()
    cancel_requested = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._updating = False
        self._schemes_by_id: dict[str, JointScheme] = {}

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

        # Статус-индикатор найденных стыков
        self.summary_label = QLabel("Стыков: 0", body)
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        self.hint_label = QLabel(
            "Клик по стыку в 3D — временно отключить / включить.\n"
            "«Установить» ставит схему на активные стыки, после чего отключённые "
            "становятся активными для выбора другой схемы.",
            body,
        )
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)

        sep1 = QFrame(body)
        sep1.setFrameShape(QFrame.Shape.HLine)
        sep1.setFrameShadow(QFrame.Shadow.Sunken)
        layout.addWidget(sep1)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(6)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        # 1. Схема стыка
        self.scheme_combo = QComboBox(body)
        self.scheme_combo.setToolTip("Схема расстановки крепежа для активных стыков")
        self.scheme_combo.currentIndexChanged.connect(self._on_scheme_index_changed)
        form.addRow("Схема стыка:", self.scheme_combo)

        # 2. Отступ от края стыка (мм)
        self.edge_offset_spin = SmartDoubleSpinBox(body)
        self.edge_offset_spin.setRange(0.0, 500.0)
        self.edge_offset_spin.setDecimals(1)
        self.edge_offset_spin.setSingleStep(5.0)
        self.edge_offset_spin.setSuffix(" мм")
        self.edge_offset_spin.setToolTip("Отступ крайнего крепежа от начала/конца стыка (мм)")
        self.edge_offset_spin.valueChanged.connect(self._on_params_spin_changed)
        form.addRow("Отступ от края:", self.edge_offset_spin)

        # 3. Кратность шага основного крепежа (мм)
        self.step_multiple_spin = SmartDoubleSpinBox(body)
        self.step_multiple_spin.setRange(0.0, 500.0)
        self.step_multiple_spin.setDecimals(1)
        self.step_multiple_spin.setSingleStep(1.0)
        self.step_multiple_spin.setSpecialValueText("Выкл (0 мм)")
        self.step_multiple_spin.setSuffix(" мм")
        self.step_multiple_spin.setToolTip(
            "Кратность шага основного крепежа (мм), например 32 мм для «Системы 32».\n"
            "0 мм — без округления шага."
        )
        self.step_multiple_spin.valueChanged.connect(self._on_params_spin_changed)
        form.addRow("Кратность шага:", self.step_multiple_spin)

        # 4. Пласть установки чашки стяжки (для эксцентриковых и двухсторонних стяжек)
        self.cam_side_label = QLabel("Пласть чашки:", body)
        self.cam_side_combo = QComboBox(body)
        self.cam_side_combo.addItem("Базовая (−)", -1)
        self.cam_side_combo.addItem("Противоположная (+)", 1)
        self.cam_side_combo.setToolTip(
            "Сторона (пласть) панели, с которой сверлится чашка стяжки (горячая клавиша R в 3D)"
        )
        self.cam_side_combo.currentIndexChanged.connect(self._on_cam_side_index_changed)
        form.addRow(self.cam_side_label, self.cam_side_combo)
        self.cam_side_label.setVisible(False)
        self.cam_side_combo.setVisible(False)

        layout.addLayout(form)

        sep2 = QFrame(body)
        sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setFrameShadow(QFrame.Shadow.Sunken)
        layout.addWidget(sep2)

        # Кнопки управления сессией: Установить / Закончить / Отменить
        self.btn_install = QPushButton("Установить", body)
        self.btn_install.setToolTip(
            "Установить выбранную схему на все активные стыки; "
            "отключённые станут активными для следующей схемы"
        )
        self.btn_install.clicked.connect(self.install_requested.emit)
        layout.addWidget(self.btn_install)

        bottom_row = QHBoxLayout()
        bottom_row.setContentsMargins(0, 0, 0, 0)
        bottom_row.setSpacing(6)

        self.btn_finish = QPushButton("Закончить", body)
        self.btn_finish.setToolTip(
            "Установить оставшиеся активные стыки (отключённые пропустить) и закрыть режим"
        )
        self.btn_finish.clicked.connect(self.finish_requested.emit)

        self.btn_cancel = QPushButton("Отменить", body)
        self.btn_cancel.setToolTip(
            "Отменить всю авторасстановку и вернуть стыки в исходное состояние"
        )
        self.btn_cancel.clicked.connect(self.cancel_requested.emit)

        bottom_row.addWidget(self.btn_finish, 1)
        bottom_row.addWidget(self.btn_cancel, 1)
        layout.addLayout(bottom_row)

        layout.addStretch(1)

        scroll.setWidget(body)
        root.addWidget(scroll, 1)
        self.refresh_theme()

    def refresh_theme(self) -> None:
        c = current_theme()
        self.summary_label.setStyleSheet(
            f"font-weight: 600; color: {c.text_title}; padding: 2px 0;"
        )
        self.hint_label.setStyleSheet(
            f"color: {c.text_dim}; font-size: 11px;"
        )
        self.btn_finish.setStyleSheet(
            f"QPushButton {{ background: {c.accent}; color: #ffffff; "
            f"border: 1px solid {c.accent}; font-weight: 600; padding: 5px 10px; }}"
            f"QPushButton:hover {{ background: {c.accent_hover}; }}"
        )

    def reload_schemes(self, selected_scheme_id: str = "") -> None:
        """Загружает актуальный список схем стыков из библиотеки."""
        lib = load_joint_scheme_library()
        self._schemes_by_id = {s.id: s.clone() for s in lib.schemes}
        self._updating = True
        try:
            self.scheme_combo.clear()
            target_idx = 0
            for idx, sch in enumerate(lib.schemes):
                self.scheme_combo.addItem(sch.name, sch.id)
                if selected_scheme_id and sch.id == selected_scheme_id:
                    target_idx = idx
            if self.scheme_combo.count() > 0:
                self.scheme_combo.setCurrentIndex(target_idx)
        finally:
            self._updating = False

    def current_scheme(self) -> JointScheme | None:
        sid = str(self.scheme_combo.currentData() or "")
        sch = self._schemes_by_id.get(sid)
        return sch.clone() if sch is not None else None

    def sync_from_session(
        self,
        session: AutoFastenerSession | None,
        *,
        reload_schemes: bool = False,
    ) -> None:
        """Обновляет все поля и счётчики панели из текущей сессии авторасстановки."""
        if session is None:
            self.summary_label.setText("Стыков: 0")
            self.btn_install.setEnabled(False)
            self.btn_finish.setEnabled(False)
            return

        sel_id = str(session.base_scheme.id) if session.base_scheme is not None else ""
        if reload_schemes or self.scheme_combo.count() == 0:
            self.reload_schemes(selected_scheme_id=sel_id)

        self._updating = True
        try:
            if sel_id:
                idx = self.scheme_combo.findData(sel_id)
                if idx >= 0:
                    self.scheme_combo.setCurrentIndex(idx)
            self.edge_offset_spin.setValue(float(session.edge_offset_mm))
            self.step_multiple_spin.setValue(float(session.step_multiple_mm))
            has_cam = bool(session.has_cam_fastener())
            self.cam_side_label.setVisible(has_cam)
            self.cam_side_combo.setVisible(has_cam)
            side_val = 1 if int(getattr(session, "cam_side", -1) or -1) > 0 else -1
            cidx = self.cam_side_combo.findData(side_val)
            if cidx >= 0:
                self.cam_side_combo.setCurrentIndex(cidx)
        finally:
            self._updating = False

        total = len(session.candidates)
        active = len(session.active_candidates())
        disabled = len(session.disabled_candidates())
        installed = len(session.installed_candidates())
        self.summary_label.setText(
            f"Найдено стыков: {total} · Активно: {active} · Откл.: {disabled} · Установлено: {installed}"
        )
        self.btn_install.setEnabled(active > 0 and session.base_scheme is not None)
        self.btn_finish.setEnabled(total > 0)

    def _on_scheme_index_changed(self, _index: int) -> None:
        if self._updating:
            return
        sch = self.current_scheme()
        if sch is not None:
            self._updating = True
            try:
                self.edge_offset_spin.setValue(float(sch.edge_offset_mm))
                self.step_multiple_spin.setValue(float(sch.step_multiple_mm))
            finally:
                self._updating = False
        self.scheme_changed.emit(sch)

    def _on_params_spin_changed(self, _val: float) -> None:
        if self._updating:
            return
        self.params_changed.emit(
            float(self.edge_offset_spin.value()),
            float(self.step_multiple_spin.value()),
        )

    def _on_cam_side_index_changed(self, _index: int) -> None:
        if self._updating:
            return
        data = self.cam_side_combo.currentData()
        self.cam_side_changed.emit(1 if int(data or -1) > 0 else -1)
