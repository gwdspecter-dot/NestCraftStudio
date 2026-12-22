"""Док-панели, строка состояния и диалоги раздела «Справка» главного окна."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QSize, Qt, QUrl
from PyQt6.QtGui import QDesktopServices, QIcon
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QStatusBar,
    QVBoxLayout,
)

from infra.logging_setup import log_file_path, setup_logging
from infra.version import APP_VERSION
from ui.icon_utils import render_svg_pixmap
from ui.panels.browser_panel import BrowserDock
from ui.panels.history_panel import AnalysisDock, HistoryDock
from ui.panels.properties_panel import PropertiesDock
from ui.panels.structure_panel import StructureDock
from ui.theme import current_theme
from ui.whats_new_dialog import WhatsNewDialog

_ICONS_DIR = Path(__file__).resolve().parent.parent / "icons"


class MainWindowStatusDocksMixin:
    """Построение док-панелей, строки состояния и окон «О программе» / «Что нового»."""

    def _create_dock_panels(self):
        self.structure_dock = StructureDock(self)
        self.properties_dock = PropertiesDock(self, context=getattr(self, "app_context", None))
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.structure_dock)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.properties_dock)
        self.splitDockWidget(self.structure_dock, self.properties_dock, Qt.Orientation.Vertical)

        self.browser_dock = BrowserDock(self)
        self.analysis_dock = AnalysisDock(self)
        self.history_dock = HistoryDock(self)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.browser_dock)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.analysis_dock)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.history_dock)
        self.splitDockWidget(self.browser_dock, self.analysis_dock, Qt.Orientation.Vertical)
        self.splitDockWidget(self.analysis_dock, self.history_dock, Qt.Orientation.Vertical)
        self._editor_docks = [
            self.structure_dock,
            self.properties_dock,
            self.browser_dock,
            self.analysis_dock,
            self.history_dock,
        ]

    def _open_log_folder(self) -> None:
        """Справка → Открыть папку логов: проводник по фактическому пути log-файла."""
        path = log_file_path()
        if path is None or not path.parent.exists():
            path = setup_logging()
        folder = path.parent
        folder.mkdir(parents=True, exist_ok=True)
        ok = QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder.resolve())))
        if ok:
            self.statusBar().showMessage(f"Папка логов: {folder}", 8000)
        else:
            QMessageBox.information(
                self,
                "Папка логов",
                f"Не удалось открыть проводник.\n\nЛог-файл:\n{path}\n\nПапка:\n{folder}",
            )

    def _show_whats_new(self):
        WhatsNewDialog(self).exec()

    def _show_about(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("О программе — NestCraft Studio")
        dlg.setMinimumWidth(380)
        layout = QVBoxLayout(dlg)

        row = QHBoxLayout()
        logo_path = _ICONS_DIR / "logo.svg"
        if logo_path.is_file():
            icon_lbl = QLabel()
            icon_lbl.setPixmap(QIcon(str(logo_path)).pixmap(QSize(96, 96)))
            icon_lbl.setFixedSize(96, 96)
            row.addWidget(icon_lbl)

        c = current_theme()
        text = QLabel(
            "<h2 style='margin:0'>NestCraft Studio</h2>"
            f"<p style='margin:4px 0 0 0;color:{c.text_dim}'>Проектирование корпусной мебели</p>"
            f"<p style='margin:12px 0 0 0'>Версия <b>{APP_VERSION}</b></p>"
            f"<p style='color:{c.text_dim};font-size:11px'>B-Rep · OpenGL · каталог · кромка · крепёж</p>"
        )
        text.setTextFormat(Qt.TextFormat.RichText)
        text.setWordWrap(True)
        row.addWidget(text, 1)
        layout.addLayout(row)

        btn = QPushButton("Закрыть")
        btn.clicked.connect(dlg.accept)
        layout.addWidget(btn, alignment=Qt.AlignmentFlag.AlignRight)
        dlg.exec()

    def _create_status_bar(self):
        status = QStatusBar()
        self.setStatusBar(status)
        self._status_icon_label = QLabel()
        self._status_icon_label.setFixedSize(16, 16)
        self._status_icon_label.setVisible(False)
        status.addWidget(self._status_icon_label)
        mat_label = QLabel("Крепёж: панель → Ctrl+H → вторая панель → мышь + ЛКМ | Esc | Ctrl+Z")
        status.addPermanentWidget(mat_label)
        status.messageChanged.connect(self._on_status_message_changed)

    def _on_status_message_changed(self, message: str) -> None:
        if not message and hasattr(self, "_status_icon_label"):
            self._status_icon_label.clear()
            self._status_icon_label.setVisible(False)

    @staticmethod
    def _infer_status_icon(text: str) -> tuple[str | None, str | None]:
        c = current_theme()
        low = text.lower()
        if "пересечение" in low or "предупреждение" in low:
            return "status_warning.svg", c.warning
        if "ошибка" in low:
            return "status_error.svg", c.error
        if "заглушка сечения" in low:
            return "section_cap.svg", c.accent
        if "направление сечения" in low:
            return "section_flip.svg", c.accent
        if "сечение" in low or "плоскость сечения" in low or "ось сечения" in low:
            return "view_section.svg", c.accent
        if "призраки окружения" in low:
            return "view_isolate.svg", c.accent
        if "магнит" in low:
            return "tool_magnet.svg", c.accent
        if (
            "скопировано" in low
            or "вставка" in low
            or "вставлено" in low
            or "буфер" in low
            or "копирование" in low
            or "точка привязки" in low
        ):
            return "status_clipboard.svg", c.text
        if "свободное перемещение" in low:
            return "status_unlock.svg", c.text
        if low.startswith("ось x") or low.startswith("ось y") or low.startswith("ось z"):
            return "status_lock.svg", c.accent
        if "вид: домой" in low:
            return "status_home.svg", c.text
        if low.startswith("вид:"):
            return "view_iso.svg", c.text
        if "угол" in low:
            return "status_angle.svg", c.accent
        if "отверстие" in low or "шаг ø" in low:
            return "status_hole.svg", c.accent
        if "направляющ" in low:
            return "tool_guide.svg", c.accent
        if (
            "отрезок" in low
            or "отступ" in low
            or "точка 1" in low
            or "точка 2" in low
            or "расстояние" in low
            or "выбрана грань" in low
        ):
            return "tool_measure.svg", c.accent
        if "драйвер" in low or "формула" in low:
            return "status_formula.svg", c.accent
        if (
            "поставлено" in low
            or "зафиксирована" in low
            or "размер [" in low
            or "завершён" in low
            or "загружен" in low
        ):
            return "status_ok.svg", c.success
        if "анализ" in low or "загрузка" in low or "автосохранение" in low or "выполнение" in low:
            return "status_busy.svg", c.accent
        if "δx=" in low or "Δx=" in text or "ΔX=" in text:
            return "tool_move.svg", c.accent
        return None, None

    def _show_status(
        self,
        text: str,
        timeout: int = 4000,
        *,
        icon_name: str | None = None,
        color_hex: str | None = None,
    ) -> None:
        if not hasattr(self, "statusBar") or self.statusBar() is None:
            return
        if icon_name is None:
            icon_name, inferred_color = self._infer_status_icon(text)
            if color_hex is None:
                color_hex = inferred_color
        if hasattr(self, "_status_icon_label"):
            if icon_name:
                pm = render_svg_pixmap(icon_name, color_hex or current_theme().text, 14)
                if pm is not None and not pm.isNull():
                    self._status_icon_label.setPixmap(pm)
                    self._status_icon_label.setVisible(True)
                else:
                    self._status_icon_label.setVisible(False)
            else:
                self._status_icon_label.clear()
                self._status_icon_label.setVisible(False)
        self.statusBar().showMessage(text, timeout)
