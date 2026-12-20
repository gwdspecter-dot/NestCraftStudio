"""Общий виджет выбора файла текстуры с миниатюрой для диалогов материала и кромки."""

from __future__ import annotations

import shutil
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from infra.logging_setup import get_logger
from infra.workspace import (
    ensure_workspace_structure,
    resolve_texture_path,
    to_workspace_texture_path,
    workspace_subdir,
)
from ui.theme import current_theme

_log = get_logger("ui.texture_picker")

_TEXTURE_FILTER = "Изображения (*.png *.jpg *.jpeg *.bmp *.webp *.tga);;Все файлы (*.*)"


def make_texture_preview_pixmap(stored_path: str, width: int = 120, height: int = 72) -> QPixmap | None:
    """Загружает `QPixmap` для миниатюры текстуры, если файл существует на диске."""
    resolved = resolve_texture_path(stored_path)
    if resolved is None or not resolved.is_file():
        return None
    pm = QPixmap(str(resolved))
    if pm.isNull():
        return None
    return pm.scaled(
        width,
        height,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


class TexturePickerWidget(QWidget):
    """Поле выбора текстуры (относительный путь в рабочей папке `Текстуры/`) + миниатюра."""

    def __init__(self, initial_path: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)

        self.path_edit = QLineEdit(str(initial_path or ""), self)
        self.path_edit.setPlaceholderText("Например: egger/F186.jpg (относительно папки Текстуры)")
        self.path_edit.textChanged.connect(self._refresh_preview)
        row.addWidget(self.path_edit, 1)

        self.browse_btn = QPushButton("Обзор…", self)
        self.browse_btn.setToolTip("Выбрать изображение текстуры (копируется в рабочую папку Текстуры)")
        self.browse_btn.clicked.connect(self._on_browse)
        row.addWidget(self.browse_btn)

        self.clear_btn = QPushButton("×", self)
        self.clear_btn.setFixedWidth(28)
        self.clear_btn.setToolTip("Убрать текстуру")
        self.clear_btn.clicked.connect(self._on_clear)
        row.addWidget(self.clear_btn)
        root.addLayout(row)

        preview_row = QHBoxLayout()
        preview_row.setContentsMargins(0, 0, 0, 0)
        preview_row.setSpacing(8)
        self.preview_lbl = QLabel(self)
        self.preview_lbl.setFixedSize(72, 44)
        self.preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview_row.addWidget(self.preview_lbl)

        self.status_lbl = QLabel(self)
        self.status_lbl.setWordWrap(True)
        preview_row.addWidget(self.status_lbl, 1)
        root.addLayout(preview_row)

        self._refresh_preview()

    def texture_path(self) -> str:
        """Возвращает нормализованный путь текстуры (относительный к `Текстуры/`, если возможно)."""
        return to_workspace_texture_path(self.path_edit.text().strip())

    def _on_clear(self) -> None:
        self.path_edit.clear()

    def _on_browse(self) -> None:
        ensure_workspace_structure()
        tex_dir = workspace_subdir("textures")
        cur_resolved = resolve_texture_path(self.path_edit.text().strip())
        start = str(cur_resolved.parent) if cur_resolved and cur_resolved.parent.is_dir() else str(tex_dir)

        chosen, _ = QFileDialog.getOpenFileName(self, "Выбрать текстуру", start, _TEXTURE_FILTER)
        if not chosen:
            return
        src = Path(chosen)
        rel = to_workspace_texture_path(src)
        # Если файл вне папки Текстуры — копируем его в корень Текстуры/, чтобы проект был переносимым
        if Path(rel).is_absolute():
            dst = tex_dir / src.name
            try:
                if not dst.is_file() or dst.stat().st_size != src.stat().st_size:
                    shutil.copy2(src, dst)
                rel = dst.name
            except OSError as exc:
                _log.exception("Не удалось скопировать текстуру %s → %s", src, dst)
                QMessageBox.warning(
                    self,
                    "Текстура",
                    f"Не удалось скопировать файл в папку «Текстуры»:\n{exc}\n\n"
                    "Будет использован исходный путь.",
                )
        self.path_edit.setText(rel)

    def _refresh_preview(self) -> None:
        c = current_theme()
        raw = self.path_edit.text().strip()
        if not raw:
            self.preview_lbl.setVisible(False)
            self.status_lbl.setVisible(False)
            return

        self.preview_lbl.setVisible(True)
        self.status_lbl.setVisible(True)
        pm = make_texture_preview_pixmap(raw, width=72, height=44)
        if pm is not None:
            self.preview_lbl.setPixmap(pm)
            self.preview_lbl.setText("")
            self.preview_lbl.setStyleSheet(f"border: 1px solid {c.border}; border-radius: 3px;")
            resolved = resolve_texture_path(raw)
            self.status_lbl.setText(f"Найдена: {resolved}")
            self.status_lbl.setStyleSheet(f"color: {c.text_dim}; font-size: 11px;")
        else:
            self.preview_lbl.setPixmap(QPixmap())
            self.preview_lbl.setText("нет")
            self.preview_lbl.setStyleSheet(
                f"border: 1px dashed {c.border}; border-radius: 3px; color: {c.text_dim}; font-size: 10px;"
            )
            self.status_lbl.setText("Файл не найден в папке «Текстуры»")
            self.status_lbl.setStyleSheet(f"color: {c.warning}; font-size: 11px;")
