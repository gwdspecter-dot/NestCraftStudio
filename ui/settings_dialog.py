"""Диалог настройки единой рабочей папки («как в Базисе») и её открытия в проводнике."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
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

from infra.logging_setup import get_logger, user_data_dir
from infra.workspace import (
    WORKSPACE_SUBDIR_DESCRIPTIONS,
    WorkspaceSwitchResult,
    default_workspace_dir,
    ensure_workspace_ready,
    get_configured_workspace_dir,
    switch_workspace_dir,
)
from ui.theme import current_theme

if TYPE_CHECKING:
    from app.context import AppContext

_log = get_logger("ui.settings")


class SettingsDialog(QDialog):
    """Окно настройки расположения единой рабочей папки (БД, текстуры, фурнитура, проекты)."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        app_context: "AppContext | None" = None,
    ) -> None:
        super().__init__(parent)
        self._app_context = app_context
        self._initial_dir = get_configured_workspace_dir()
        self.switch_result: WorkspaceSwitchResult | None = None

        self.setWindowTitle("Настройки рабочей папки")
        self.setMinimumWidth(620)
        self._build_ui()

    def _build_ui(self) -> None:
        c = current_theme()
        root = QVBoxLayout(self)
        root.setSpacing(12)

        intro = QLabel(
            "Единая рабочая папка хранит ваши материалы, текстуры, пользовательский крепёж, "
            "библиотеки, проекты и документы. Системные логи и автосохранения остаются в профиле приложения."
        )
        intro.setWordWrap(True)
        root.addWidget(intro)

        path_group = QGroupBox("Расположение рабочей папки", self)
        path_layout = QVBoxLayout(path_group)
        path_layout.setSpacing(8)

        row = QHBoxLayout()
        self._path_edit = QLineEdit(str(self._initial_dir), path_group)
        self._path_edit.setPlaceholderText(str(default_workspace_dir()))
        row.addWidget(self._path_edit, 1)

        btn_browse = QPushButton("Обзор…", path_group)
        btn_browse.clicked.connect(self._browse_dir)
        row.addWidget(btn_browse)

        btn_open = QPushButton("Открыть", path_group)
        btn_open.setToolTip("Открыть текущую папку в проводнике")
        btn_open.clicked.connect(self._open_current_in_explorer)
        row.addWidget(btn_open)

        btn_default = QPushButton("По умолчанию", path_group)
        btn_default.setToolTip(f"Сбросить на {default_workspace_dir()}")
        btn_default.clicked.connect(self._reset_to_default_path)
        row.addWidget(btn_default)
        path_layout.addLayout(row)

        profile_lbl = QLabel(f"Системный профиль (настройки, логи, автосохранение): {user_data_dir()}")
        profile_lbl.setWordWrap(True)
        profile_lbl.setStyleSheet(f"color: {c.text_dim}; font-size: 11px;")
        path_layout.addWidget(profile_lbl)
        root.addWidget(path_group)

        mode_group = QGroupBox("Действие при смене пути", self)
        mode_layout = QVBoxLayout(mode_group)
        self._rb_move = QRadioButton(
            "Перенести данные в новую папку (скопировать БД, текстуры, фурнитуру и проекты без перезаписи)",
            mode_group,
        )
        self._rb_move.setChecked(True)
        self._rb_connect = QRadioButton(
            "Подключить существующую папку (использовать файлы из выбранной папки, создать недостающие разделы)",
            mode_group,
        )
        mode_layout.addWidget(self._rb_move)
        mode_layout.addWidget(self._rb_connect)
        root.addWidget(mode_group)

        subdirs_group = QGroupBox("Разделы внутри рабочей папки", self)
        subdirs_form = QFormLayout(subdirs_group)
        subdirs_form.setSpacing(6)
        for _key, folder_name, desc in WORKSPACE_SUBDIR_DESCRIPTIONS:
            name_lbl = QLabel(f"<b>{folder_name}/</b>", subdirs_group)
            desc_lbl = QLabel(desc, subdirs_group)
            desc_lbl.setWordWrap(True)
            desc_lbl.setStyleSheet(f"color: {c.text_dim};")
            subdirs_form.addRow(name_lbl, desc_lbl)
        root.addWidget(subdirs_group)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setText("Применить")
        cancel_btn = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel_btn is not None:
            cancel_btn.setText("Отмена")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _browse_dir(self) -> None:
        start = self._path_edit.text().strip() or str(self._initial_dir)
        chosen = QFileDialog.getExistingDirectory(self, "Выберите рабочую папку", start)
        if chosen:
            self._path_edit.setText(str(Path(chosen)))

    def _reset_to_default_path(self) -> None:
        self._path_edit.setText(str(default_workspace_dir()))

    def _open_current_in_explorer(self) -> None:
        target = Path(self._path_edit.text().strip() or str(self._initial_dir)).expanduser()
        if not target.exists():
            ensure_workspace_ready(root=target)
        open_folder_in_explorer(self, target, title="Рабочая папка")

    def _selected_mode(self) -> Literal["move", "connect"]:
        return "connect" if self._rb_connect.isChecked() else "move"

    def _on_accept(self) -> None:
        raw_text = self._path_edit.text().strip()
        if not raw_text:
            QMessageBox.warning(self, "Рабочая папка", "Укажите путь к рабочей папке.")
            return

        target = Path(raw_text).expanduser()
        default_dir = default_workspace_dir()
        try:
            is_default = target.resolve() == default_dir.resolve()
        except OSError:
            is_default = os.path.normcase(os.path.abspath(str(target))) == os.path.normcase(
                os.path.abspath(str(default_dir))
            )
        new_arg: Path | None = None if is_default else target

        mode = self._selected_mode()
        ctx = self._app_context
        before_cb = ctx.close_catalog if ctx is not None else None

        try:
            result = switch_workspace_dir(new_arg, mode=mode, before_switch=before_cb)
        except OSError as exc:
            _log.exception("Не удалось переключить рабочую папку на %s", target)
            if ctx is not None:
                try:
                    ctx.reload_workspace()
                except Exception as reload_exc:  # noqa: BLE001 — страховка переоткрытия каталога после сбоя
                    _log.exception("Не удалось переоткрыть каталог после ошибки смены папки: %s", reload_exc)
            QMessageBox.critical(
                self,
                "Ошибка смены рабочей папки",
                f"Не удалось переключить рабочую папку на:\n{target}\n\nПричина: {exc}",
            )
            return

        if result.changed and ctx is not None:
            try:
                ctx.reload_workspace()
            except Exception as exc:  # noqa: BLE001 — граница SQLite при подключении новой папки
                _log.exception("Не удалось открыть каталог в новой рабочей папке %s", result.new_dir)
                QMessageBox.warning(
                    self,
                    "Предупреждение",
                    f"Рабочая папка изменена на {result.new_dir}, но каталог материалов "
                    f"не удалось переоткрыть:\n{exc}",
                )

        self.switch_result = result
        if result.warnings:
            QMessageBox.warning(
                self,
                "Перенос завершён с предупреждениями",
                "Не все файлы удалось скопировать:\n" + "\n".join(result.warnings[:10]),
            )
        self.accept()


def open_folder_in_explorer(parent: QWidget | None, folder: Path, *, title: str = "Папка") -> bool:
    """Открывает указанную папку в системном файловом менеджере."""
    folder.mkdir(parents=True, exist_ok=True)
    ok = QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder.resolve())))
    if not ok:
        QMessageBox.information(
            parent,
            title,
            f"Не удалось открыть проводник.\n\nПуть:\n{folder}",
        )
    return ok


def open_workspace_settings_dialog(
    parent: QWidget | None,
    *,
    app_context: "AppContext | None" = None,
) -> WorkspaceSwitchResult | None:
    """Открывает диалог настроек рабочей папки и возвращает результат при применении."""
    dlg = SettingsDialog(parent, app_context=app_context)
    if dlg.exec() == QDialog.DialogCode.Accepted:
        return dlg.switch_result
    return None
