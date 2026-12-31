"""Вкладка «Настройки профиля» окна Центра спецификаций и чертежей (ui/docs/docs_profile_tab.py)."""

from __future__ import annotations

from uuid import uuid4

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QColor, QIcon
from PyQt6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from infra.docs_profiles import (
    DocsProfile,
    export_profile_json,
    import_profile_json,
)
from ui.icon_utils import render_svg_icon
from ui.theme import current_theme


class DocsProfileTab(QWidget):
    """Редактор активного профиля настроек документации + управление профилями (JSON)."""

    profile_changed = pyqtSignal()
    profiles_list_changed = pyqtSignal(str)  # active profile id

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._profiles: list[DocsProfile] = []
        self._active: DocsProfile | None = None
        self._loading = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(8)

        # Панель действий с профилями
        c = current_theme()
        top_bar = QHBoxLayout()
        self.btn_copy = QPushButton("Копировать профиль…")
        self.btn_copy.setIcon(render_svg_icon("tool_duplicate.svg", c.text, 16) or QIcon())
        self.btn_copy.clicked.connect(self._copy_profile)
        top_bar.addWidget(self.btn_copy)

        self.btn_delete = QPushButton("Удалить")
        self.btn_delete.setIcon(render_svg_icon("action_delete.svg", c.text, 16) or QIcon())
        self.btn_delete.clicked.connect(self._delete_profile)
        top_bar.addWidget(self.btn_delete)

        self.btn_export = QPushButton("Экспорт JSON…")
        self.btn_export.setIcon(render_svg_icon("docs_export.svg", c.text, 16) or QIcon())
        self.btn_export.clicked.connect(self._export_json)
        top_bar.addWidget(self.btn_export)

        self.btn_import = QPushButton("Импорт JSON…")
        self.btn_import.setIcon(render_svg_icon("action_folder.svg", c.text, 16) or QIcon())
        self.btn_import.clicked.connect(self._import_json)
        top_bar.addWidget(self.btn_import)
        top_bar.addStretch(1)
        outer.addLayout(top_bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setSpacing(10)

        # 1. Реквизиты штампа
        gb_stamp = QGroupBox("Штамп и реквизиты")
        f_stamp = QFormLayout(gb_stamp)
        self.ed_company = QLineEdit()
        self.ed_designer = QLineEdit()
        self.ed_footer = QLineEdit()

        logo_row = QHBoxLayout()
        self.ed_logo = QLineEdit()
        btn_logo = QPushButton("Выбрать…")
        btn_logo.clicked.connect(self._pick_logo)
        logo_row.addWidget(self.ed_logo, 1)
        logo_row.addWidget(btn_logo)

        f_stamp.addRow("Компания:", self.ed_company)
        f_stamp.addRow("Конструктор:", self.ed_designer)
        f_stamp.addRow("Подпись внизу:", self.ed_footer)
        f_stamp.addRow("Логотип (PNG/JPG):", logo_row)
        lay.addWidget(gb_stamp)

        # 2. Оформление PDF
        gb_pdf = QGroupBox("Оформление PDF и чертежей")
        f_pdf = QFormLayout(gb_pdf)
        self.cb_draw_size = QComboBox()
        self.cb_draw_size.addItems(["A4", "A3"])
        self.cb_spec_size = QComboBox()
        self.cb_spec_size.addItems(["A4", "A3"])
        self.cb_hidden = QComboBox()
        self.cb_hidden.addItem("X-Ray (сплошные серые)", "xray")
        self.cb_hidden.addItem("Пунктиром", "dashed")
        self.cb_hidden.addItem("Скрывать", "hide")
        self.chk_dims = QCheckBox("Показывать габаритные размеры (Ш×В×Г)")

        colors_row = QHBoxLayout()
        self.btn_part_color = QPushButton("Цвет выносок деталей")
        self.btn_part_color.clicked.connect(lambda: self._pick_color("part"))
        self.btn_sub_color = QPushButton("Цвет выносок подсборок")
        self.btn_sub_color.clicked.connect(lambda: self._pick_color("sub"))
        colors_row.addWidget(self.btn_part_color)
        colors_row.addWidget(self.btn_sub_color)

        f_pdf.addRow("Формат чертежей:", self.cb_draw_size)
        f_pdf.addRow("Формат спецификаций:", self.cb_spec_size)
        f_pdf.addRow("Скрытые рёбра:", self.cb_hidden)
        f_pdf.addRow("", self.chk_dims)
        f_pdf.addRow("Выноски:", colors_row)
        lay.addWidget(gb_pdf)

        # 3. Расчёты и запасы
        gb_calc = QGroupBox("Расчёты спецификаций и запасы")
        f_calc = QFormLayout(gb_calc)
        self.chk_group_parts = QCheckBox("Группировать полностью идентичные детали в одну строку")
        self.sp_small_mm = QDoubleSpinBox()
        self.sp_small_mm.setRange(0.0, 500.0)
        self.sp_small_mm.setSuffix(" мм")

        self.sp_sheet_res = QDoubleSpinBox()
        self.sp_sheet_res.setRange(0.0, 100.0)
        self.sp_sheet_res.setSuffix(" %")
        self.sp_edge_res = QDoubleSpinBox()
        self.sp_edge_res.setRange(0.0, 100.0)
        self.sp_edge_res.setSuffix(" %")

        self.chk_round_sheets = QCheckBox("Округлять плитные материалы до целых листов")
        sheet_sz_row = QHBoxLayout()
        self.sp_sheet_w = QDoubleSpinBox()
        self.sp_sheet_w.setRange(500.0, 5000.0)
        self.sp_sheet_w.setSuffix(" мм")
        self.sp_sheet_h = QDoubleSpinBox()
        self.sp_sheet_h.setRange(500.0, 5000.0)
        self.sp_sheet_h.setSuffix(" мм")
        sheet_sz_row.addWidget(self.sp_sheet_w)
        sheet_sz_row.addWidget(self.sp_sheet_h)

        self.chk_round_packs = QCheckBox("Округлять крепёж до целых упаковок (pack_qty)")

        f_calc.addRow("", self.chk_group_parts)
        f_calc.addRow("Порог малой детали (упил):", self.sp_small_mm)
        f_calc.addRow("Запас на раскрой плит:", self.sp_sheet_res)
        f_calc.addRow("Запас на кромку:", self.sp_edge_res)
        f_calc.addRow("", self.chk_round_sheets)
        f_calc.addRow("Размер листа (Д×Ш):", sheet_sz_row)
        f_calc.addRow("", self.chk_round_packs)
        lay.addWidget(gb_calc)

        # 4. Файлы и папки
        gb_files = QGroupBox("Структура папок и имена файлов")
        f_files = QFormLayout(gb_files)
        self.chk_subfolders = QCheckBox("Создавать папку <Проект>_Документация с подпапками Чертежи / Спецификации")
        self.chk_date_sub = QCheckBox("Добавлять подпапку с текущей датой (ГГГГ-ММ-ДД)")
        self.ed_tpl = QLineEdit()
        self.ed_tpl.setToolTip("Доступные переменные: {order}, {project}, {doc}, {date}")
        f_files.addRow("", self.chk_subfolders)
        f_files.addRow("", self.chk_date_sub)
        f_files.addRow("Шаблон имени файла:", self.ed_tpl)
        lay.addWidget(gb_files)

        lay.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        # Подключаем автоприменение при изменении полей
        for le in (self.ed_company, self.ed_designer, self.ed_footer, self.ed_logo, self.ed_tpl):
            le.editingFinished.connect(self._apply_from_ui)
        for cb in (self.cb_draw_size, self.cb_spec_size, self.cb_hidden):
            cb.currentIndexChanged.connect(self._apply_from_ui)
        for chk in (
            self.chk_dims, self.chk_group_parts, self.chk_round_sheets,
            self.chk_round_packs, self.chk_subfolders, self.chk_date_sub,
        ):
            chk.toggled.connect(self._apply_from_ui)
        for sp in (self.sp_small_mm, self.sp_sheet_res, self.sp_edge_res, self.sp_sheet_w, self.sp_sheet_h):
            sp.valueChanged.connect(self._apply_from_ui)

    def bind(self, profiles: list[DocsProfile], active: DocsProfile) -> None:
        self._profiles = profiles
        self._active = active
        self._loading = True
        try:
            self.btn_delete.setEnabled(not active.is_builtin)
            self.ed_company.setText(active.company)
            self.ed_designer.setText(active.designer)
            self.ed_footer.setText(active.footer_note)
            self.ed_logo.setText(active.logo_path)
            self.cb_draw_size.setCurrentText(active.drawing_page_size)
            self.cb_spec_size.setCurrentText(active.spec_page_size)
            h_idx = self.cb_hidden.findData(active.hidden_edges_mode)
            if h_idx >= 0:
                self.cb_hidden.setCurrentIndex(h_idx)
            self.chk_dims.setChecked(active.show_overall_dims)
            self.chk_group_parts.setChecked(active.group_identical_parts)
            self.sp_small_mm.setValue(active.small_part_threshold_mm)
            self.sp_sheet_res.setValue(active.sheet_reserve_pct)
            self.sp_edge_res.setValue(active.edge_reserve_pct)
            self.chk_round_sheets.setChecked(active.round_sheets)
            self.sp_sheet_w.setValue(active.default_sheet_width_mm)
            self.sp_sheet_h.setValue(active.default_sheet_height_mm)
            self.chk_round_packs.setChecked(active.round_fastener_packs)
            self.chk_subfolders.setChecked(active.use_subfolders)
            self.chk_date_sub.setChecked(active.date_subfolder)
            self.ed_tpl.setText(active.filename_template)
        finally:
            self._loading = False

    def _apply_from_ui(self) -> None:
        if self._loading or self._active is None:
            return
        p = self._active
        p.company = self.ed_company.text().strip()
        p.designer = self.ed_designer.text().strip()
        p.footer_note = self.ed_footer.text().strip()
        p.logo_path = self.ed_logo.text().strip()
        p.drawing_page_size = self.cb_draw_size.currentText()
        p.spec_page_size = self.cb_spec_size.currentText()
        p.hidden_edges_mode = str(self.cb_hidden.currentData() or "dashed")
        p.show_overall_dims = self.chk_dims.isChecked()
        p.group_identical_parts = self.chk_group_parts.isChecked()
        p.small_part_threshold_mm = float(self.sp_small_mm.value())
        p.sheet_reserve_pct = float(self.sp_sheet_res.value())
        p.edge_reserve_pct = float(self.sp_edge_res.value())
        p.round_sheets = self.chk_round_sheets.isChecked()
        p.default_sheet_width_mm = float(self.sp_sheet_w.value())
        p.default_sheet_height_mm = float(self.sp_sheet_h.value())
        p.round_fastener_packs = self.chk_round_packs.isChecked()
        p.use_subfolders = self.chk_subfolders.isChecked()
        p.date_subfolder = self.chk_date_sub.isChecked()
        p.filename_template = self.ed_tpl.text().strip() or "{order}_{project}_{doc}"
        self.profile_changed.emit()

    def _pick_logo(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Выбрать логотип", "", "Изображения (*.png *.jpg *.jpeg *.bmp)"
        )
        if path:
            self.ed_logo.setText(path)
            self._apply_from_ui()

    def _pick_color(self, target: str) -> None:
        if self._active is None:
            return
        cur = self._active.part_callout_color if target == "part" else self._active.subassembly_callout_color
        col = QColorDialog.getColor(QColor(cur), self, "Выбрать цвет выносок")
        if col.isValid():
            if target == "part":
                self._active.part_callout_color = col.name()
            else:
                self._active.subassembly_callout_color = col.name()
            self.profile_changed.emit()

    def _copy_profile(self) -> None:
        if self._active is None:
            return
        name, ok = QInputDialog.getText(
            self, "Новый профиль", "Название профиля:", text=f"{self._active.name} (копия)"
        )
        if not ok or not name.strip():
            return
        clone_data = self._active.to_dict()
        clone_data["id"] = f"custom_{uuid4().hex[:8]}"
        clone_data["name"] = name.strip()
        clone_data["is_builtin"] = False
        new_prof = DocsProfile.from_dict(clone_data)
        self._profiles.append(new_prof)
        self.profiles_list_changed.emit(new_prof.id)

    def _delete_profile(self) -> None:
        if self._active is None or self._active.is_builtin:
            return
        ans = QMessageBox.question(
            self, "Удалить профиль", f"Удалить профиль «{self._active.name}»?"
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        del_id = self._active.id
        self._profiles[:] = [p for p in self._profiles if p.id != del_id]
        next_id = self._profiles[0].id if self._profiles else ""
        self.profiles_list_changed.emit(next_id)

    def _export_json(self) -> None:
        if self._active is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Экспорт профиля", f"{self._active.name}.json", "JSON (*.json)"
        )
        if path:
            export_profile_json(self._active, path)

    def _import_json(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Импорт профиля", "", "JSON (*.json)"
        )
        if not path:
            return
        try:
            prof = import_profile_json(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Ошибка импорта", f"Не удалось загрузить профиль:\n{exc}")
            return
        prof.id = f"import_{uuid4().hex[:8]}"
        self._profiles.append(prof)
        self.profiles_list_changed.emit(prof.id)
