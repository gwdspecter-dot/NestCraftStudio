"""Вкладка живого векторного предпросмотра чертежей и деталировки (ui/docs/docs_preview.py)."""

from __future__ import annotations

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from domain.drawing_callouts import AssemblySheetPlan
from domain.spec_models import ProjectSpecBundle
from infra.docs_pdf import render_assembly_preview_image, render_parts_preview_image
from infra.docs_profiles import DocsProfile
from ui.icon_utils import render_svg_icon
from ui.theme import current_theme


class DocsPreviewTab(QWidget):
    """Живой векторный предпросмотр листов сборочного чертежа и деталировки ОТК."""

    capture_viewport_angles_requested = pyqtSignal(str)  # block_uid ("" = overview)
    hidden_edges_mode_changed = pyqtSignal(str)  # "hide" | "dashed"

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._sheets: list[AssemblySheetPlan] = []
        self._bundle: ProjectSpecBundle | None = None
        self._profile: DocsProfile | None = None
        self._order_number: str = ""
        self._mode: str = "assembly"  # "assembly" | "parts"
        self._page_idx: int = 0
        self._total_pages: int = 1
        self._zoom: float = 1.0

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        # Панель управления предпросмотром
        bar = QHBoxLayout()
        bar.setSpacing(6)

        bar.addWidget(QLabel("Документ:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Сборочные чертежи", "assembly")
        self.mode_combo.addItem("Спецификация деталей (ОТК)", "parts")
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        bar.addWidget(self.mode_combo)

        c = current_theme()

        def _icon_btn(svg_name: str, tooltip: str, slot) -> QToolButton:
            btn = QToolButton()
            btn.setFixedSize(28, 28)
            btn.setIconSize(QSize(16, 16))
            btn.setIcon(render_svg_icon(svg_name, c.text, 16) or QIcon())
            btn.setToolTip(tooltip)
            btn.clicked.connect(slot)
            return btn

        self.btn_prev = _icon_btn("nav_prev.svg", "Предыдущий лист", self._prev_page)
        bar.addWidget(self.btn_prev)

        self.page_label = QLabel("Лист 1 / 1")
        self.page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page_label.setMinimumWidth(85)
        bar.addWidget(self.page_label)

        self.btn_next = _icon_btn("nav_next.svg", "Следующий лист", self._next_page)
        bar.addWidget(self.btn_next)

        bar.addSpacing(10)
        bar.addWidget(QLabel("Скрытые рёбра:"))
        self.hidden_combo = QComboBox()
        self.hidden_combo.addItem("X-Ray (сплошные серые)", "xray")
        self.hidden_combo.addItem("Пунктиром", "dashed")
        self.hidden_combo.addItem("Скрывать", "hide")
        self.hidden_combo.currentIndexChanged.connect(self._on_hidden_changed)
        bar.addWidget(self.hidden_combo)

        self.btn_capture = QPushButton("Взять ракурс из 3D")
        self.btn_capture.setIcon(render_svg_icon("view_iso.svg", c.text, 16) or QIcon())
        self.btn_capture.setToolTip("Применить текущий угол камеры 3D-вьюпорта к этому листу и сохранить в блоке")
        self.btn_capture.clicked.connect(self._on_capture_clicked)
        bar.addWidget(self.btn_capture)

        bar.addStretch(1)

        self.btn_zoom_out = _icon_btn("zoom_out.svg", "Уменьшить масштаб", lambda: self._set_zoom(self._zoom / 1.2))
        bar.addWidget(self.btn_zoom_out)

        self.btn_zoom_fit = QPushButton("100%")
        self.btn_zoom_fit.setMinimumWidth(64)
        self.btn_zoom_fit.setToolTip("Сбросить масштаб к 100%")
        self.btn_zoom_fit.clicked.connect(lambda: self._set_zoom(1.0))
        bar.addWidget(self.btn_zoom_fit)

        self.btn_zoom_in = _icon_btn("zoom_in.svg", "Увеличить масштаб", lambda: self._set_zoom(self._zoom * 1.2))
        bar.addWidget(self.btn_zoom_in)

        root.addLayout(bar)

        # Область листа
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll_area.setStyleSheet(f"QScrollArea {{ background: {c.bg_alt}; border: 1px solid {c.border}; }}")

        self.image_label = QLabel("Нет данных для предпросмотра")
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll_area.setWidget(self.image_label)
        root.addWidget(self.scroll_area, 1)

    def set_data(
        self,
        sheets: list[AssemblySheetPlan],
        bundle: ProjectSpecBundle,
        profile: DocsProfile,
        *,
        order_number: str = "",
        mode: str | None = None,
    ) -> None:
        self._sheets = list(sheets)
        self._bundle = bundle
        self._profile = profile
        self._order_number = order_number
        if mode in ("assembly", "parts"):
            self._mode = mode
            idx = self.mode_combo.findData(mode)
            if idx >= 0:
                self.mode_combo.blockSignals(True)
                self.mode_combo.setCurrentIndex(idx)
                self.mode_combo.blockSignals(False)

        h_idx = self.hidden_combo.findData(profile.hidden_edges_mode)
        if h_idx >= 0:
            self.hidden_combo.blockSignals(True)
            self.hidden_combo.setCurrentIndex(h_idx)
            self.hidden_combo.blockSignals(False)

        self._page_idx = 0
        self.render_current()

    def _on_mode_changed(self) -> None:
        self._mode = str(self.mode_combo.currentData() or "assembly")
        self._page_idx = 0
        self.render_current()

    def _on_hidden_changed(self) -> None:
        mode = str(self.hidden_combo.currentData() or "dashed")
        self.hidden_edges_mode_changed.emit(mode)

    def _on_capture_clicked(self) -> None:
        if self._mode != "assembly" or not self._sheets:
            return
        idx = max(0, min(self._page_idx, len(self._sheets) - 1))
        self.capture_viewport_angles_requested.emit(self._sheets[idx].block_uid)

    def _prev_page(self) -> None:
        if self._page_idx > 0:
            self._page_idx -= 1
            self.render_current()

    def _next_page(self) -> None:
        if self._page_idx + 1 < self._total_pages:
            self._page_idx += 1
            self.render_current()

    def _set_zoom(self, val: float) -> None:
        self._zoom = max(0.4, min(2.5, float(val)))
        self.btn_zoom_fit.setText(f"{int(round(self._zoom * 100))}%")
        self.render_current()

    def render_current(self) -> None:
        if self._profile is None or self._bundle is None:
            self.image_label.setText("Нет данных для предпросмотра")
            return

        is_asm = self._mode == "assembly"
        self.hidden_combo.setEnabled(is_asm)
        self.btn_capture.setEnabled(is_asm and bool(self._sheets))

        if is_asm:
            if not self._sheets:
                self._total_pages = 0
                self.page_label.setText("Лист 0 / 0")
                self.image_label.setPixmap(QPixmap())
                self.image_label.setText("Нет выбранных блоков для сборочного чертежа")
                return
            self._total_pages = len(self._sheets)
            self._page_idx = max(0, min(self._page_idx, self._total_pages - 1))
            sheet = self._sheets[self._page_idx]
            img = render_assembly_preview_image(
                sheet,
                self._profile,
                order_number=self._order_number,
                page_num=self._page_idx + 1,
                total_pages=self._total_pages,
                width_px=int(round(920 * self._zoom)),
            )
            self.page_label.setText(f"Лист {self._page_idx + 1} / {self._total_pages}")
            self.image_label.setPixmap(QPixmap.fromImage(img))
        else:
            img, total = render_parts_preview_image(
                self._bundle,
                self._profile,
                page_index=self._page_idx,
                width_px=int(round(760 * self._zoom)),
            )
            self._total_pages = total
            if total == 0:
                self.page_label.setText("Лист 0 / 0")
                self.image_label.setPixmap(QPixmap())
                self.image_label.setText("Нет деталей для спецификации")
                return
            self._page_idx = max(0, min(self._page_idx, total - 1))
            self.page_label.setText(f"Лист {self._page_idx + 1} / {total}")
            self.image_label.setPixmap(QPixmap.fromImage(img))

        self.btn_prev.setEnabled(self._page_idx > 0)
        self.btn_next.setEnabled(self._page_idx + 1 < self._total_pages)
