"""Диалог импорта материалов, кромок и текстур из XML-файла БАЗИС-Мебельщика."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from infra.catalog.bazis_xml_import import (
    BazisXmlImportOptions,
    BazisXmlImportResult,
    BazisXmlPreview,
    import_bazis_xml,
    preview_bazis_xml,
)
from infra.logging_setup import get_logger
from infra.workspace import workspace_subdir
from ui.theme import current_theme

if TYPE_CHECKING:
    from infra.catalog.catalog_service import CatalogService

_log = get_logger("ui.bazis_import")


class BazisXmlImportDialog(QDialog):
    """Окно выбора XML-файла БАЗИСа, предпросмотра и запуска импорта в каталог."""

    def __init__(
        self,
        catalog: "CatalogService",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._catalog = catalog
        self._preview: BazisXmlPreview | None = None
        self.import_result: BazisXmlImportResult | None = None

        self.setWindowTitle("Импорт материалов и текстур из XML (БАЗИС)")
        self.setMinimumWidth(620)
        self._build_ui()

    def _build_ui(self) -> None:
        c = current_theme()
        root = QVBoxLayout(self)
        root.setSpacing(10)

        intro = QLabel(
            "Выберите XML-файл экспорта базы материалов БАЗИС-Мебельщика. "
            "Листовые материалы и кромки будут распределены по дереву групп, а найденные "
            "изображения текстур скопируются в рабочую папку «Текстуры»."
        )
        intro.setWordWrap(True)
        root.addWidget(intro)

        src_group = QGroupBox("Источники данных", self)
        src_form = QFormLayout(src_group)
        src_form.setSpacing(8)

        xml_row = QHBoxLayout()
        self._xml_edit = QLineEdit(src_group)
        self._xml_edit.setPlaceholderText("Путь к файлу *.xml…")
        self._xml_edit.editingFinished.connect(self._update_preview)
        xml_row.addWidget(self._xml_edit, 1)
        btn_xml = QPushButton("Обзор…", src_group)
        btn_xml.clicked.connect(self._browse_xml)
        xml_row.addWidget(btn_xml)
        src_form.addRow("Файл XML:", xml_row)

        tex_row = QHBoxLayout()
        self._tex_dir_edit = QLineEdit(src_group)
        self._tex_dir_edit.setPlaceholderText("Папка с текстурами (по умолчанию — рядом с XML)")
        self._tex_dir_edit.editingFinished.connect(self._update_preview)
        tex_row.addWidget(self._tex_dir_edit, 1)
        btn_tex = QPushButton("Обзор…", src_group)
        btn_tex.clicked.connect(self._browse_tex_dir)
        tex_row.addWidget(btn_tex)
        src_form.addRow("Папка текстур:", tex_row)
        root.addWidget(src_group)

        opts_group = QGroupBox("Параметры импорта", self)
        opts_lay = QVBoxLayout(opts_group)

        self._rb_skip = QRadioButton(
            "Пропускать существующие (совпадение по артикулу, названию и размерам)",
            opts_group,
        )
        self._rb_skip.setChecked(True)
        self._rb_update = QRadioButton(
            "Обновлять существующие записи (группу, цену и путь к текстуре)",
            opts_group,
        )
        opts_lay.addWidget(self._rb_skip)
        opts_lay.addWidget(self._rb_update)

        self._chk_copy_textures = QCheckBox(
            f"Копировать найденные текстуры в рабочую папку ({workspace_subdir('textures')})",
            opts_group,
        )
        self._chk_copy_textures.setChecked(True)
        opts_lay.addWidget(self._chk_copy_textures)

        self._chk_create_groups = QCheckBox(
            "Создавать дерево групп каталога в разделе «Импорт» (по полю Group_Name)",
            opts_group,
        )
        self._chk_create_groups.setChecked(True)
        opts_lay.addWidget(self._chk_create_groups)
        root.addWidget(opts_group)

        preview_group = QGroupBox("Предпросмотр XML", self)
        pv_lay = QVBoxLayout(preview_group)
        self._preview_lbl = QLabel("Выберите XML-файл для анализа содержимого.", preview_group)
        self._preview_lbl.setWordWrap(True)
        self._preview_lbl.setStyleSheet(f"color: {c.text_dim};")
        pv_lay.addWidget(self._preview_lbl)
        root.addWidget(preview_group)

        self._buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self._import_btn = self._buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._import_btn.setText("Импортировать")
        self._import_btn.setEnabled(False)
        self._buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        self._buttons.accepted.connect(self._on_import)
        self._buttons.rejected.connect(self.reject)
        root.addWidget(self._buttons)

    def _browse_xml(self) -> None:
        start = self._xml_edit.text().strip() or str(Path.home())
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите XML-файл БАЗИС-Мебельщика",
            start,
            "XML файлы (*.xml);;Все файлы (*.*)",
        )
        if not chosen:
            return
        xml_p = Path(chosen)
        self._xml_edit.setText(str(xml_p))
        if not self._tex_dir_edit.text().strip():
            self._tex_dir_edit.setText(str(xml_p.parent))
        self._update_preview()

    def _browse_tex_dir(self) -> None:
        start = self._tex_dir_edit.text().strip() or str(Path.home())
        chosen = QFileDialog.getExistingDirectory(self, "Папка с исходными текстурами", start)
        if chosen:
            self._tex_dir_edit.setText(str(Path(chosen)))
            self._update_preview()

    def _update_preview(self) -> None:
        c = current_theme()
        raw_xml = self._xml_edit.text().strip()
        if not raw_xml:
            self._preview = None
            self._import_btn.setEnabled(False)
            self._preview_lbl.setText("Выберите XML-файл для анализа содержимого.")
            self._preview_lbl.setStyleSheet(f"color: {c.text_dim};")
            return

        xml_path = Path(raw_xml)
        tex_raw = self._tex_dir_edit.text().strip()
        tex_dir = Path(tex_raw) if tex_raw else xml_path.parent
        try:
            pv = preview_bazis_xml(xml_path, textures_source_dir=tex_dir)
        except (OSError, ET.ParseError, ValueError) as exc:
            self._preview = None
            self._import_btn.setEnabled(False)
            self._preview_lbl.setText(f"Не удалось прочитать XML: {exc}")
            self._preview_lbl.setStyleSheet(f"color: {c.error};")
            return

        self._preview = pv
        self._import_btn.setEnabled(pv.total_items > 0)
        self._preview_lbl.setStyleSheet(f"color: {c.text};")
        self._preview_lbl.setText(
            f"Найдено записей: <b>{pv.total_items}</b> "
            f"(листовых материалов: <b>{pv.material_count}</b>, кромок: <b>{pv.edge_count}</b>)<br>"
            f"Уникальных путей групп: <b>{pv.group_paths}</b><br>"
            f"Текстур в XML: <b>{pv.unique_textures}</b> "
            f"(найдено в папке: <b>{pv.found_textures}</b>, отсутствует: <b>{pv.missing_textures}</b>)"
        )

    def _on_import(self) -> None:
        raw_xml = self._xml_edit.text().strip()
        if not raw_xml:
            return
        xml_path = Path(raw_xml)
        tex_raw = self._tex_dir_edit.text().strip()
        tex_dir = Path(tex_raw) if tex_raw else xml_path.parent
        dup_mode: Literal["skip", "update"] = "update" if self._rb_update.isChecked() else "skip"

        opts = BazisXmlImportOptions(
            xml_path=xml_path,
            textures_source_dir=tex_dir,
            duplicate_mode=dup_mode,
            copy_textures=self._chk_copy_textures.isChecked(),
            create_groups=self._chk_create_groups.isChecked(),
        )
        try:
            res = import_bazis_xml(self._catalog, opts)
        except Exception as exc:  # noqa: BLE001 — граница SQLite / XML I/O при импорте
            _log.exception("Ошибка импорта XML %s", xml_path)
            QMessageBox.critical(
                self,
                "Ошибка импорта XML",
                f"Не удалось выполнить импорт из {xml_path}:\n{exc}",
            )
            return

        self.import_result = res
        summary = (
            f"Материалы: +{res.materials_added} добавлено, "
            f"{res.materials_updated} обновлено, {res.materials_skipped} пропущено.\n"
            f"Кромки: +{res.edges_added} добавлено, "
            f"{res.edges_updated} обновлено, {res.edges_skipped} пропущено.\n"
            f"Групп создано: {res.groups_created}\n"
            f"Текстур скопировано: {res.textures_copied} (не найдено файлов: {res.textures_missing})."
        )
        if res.warnings:
            summary += "\n\nПредупреждения:\n" + "\n".join(res.warnings[:8])
        QMessageBox.information(self, "Импорт завершён", summary)
        self.accept()
