"""Файловые операции проекта (.ncs/.b3d), автосохранение, восстановление, drag-and-drop и ассоциация ОС."""

from __future__ import annotations

from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QFileDialog, QMessageBox
from infra.file_association import register_file_association
from infra.logging_setup import get_logger
from infra.workspace import ensure_workspace_ready, workspace_subdir
from infra.project_io import (
    DEFAULT_PROJECT_NAME,
    FORMAT_VERSION,
    OPEN_FILE_FILTER,
    PROJECT_EXTENSION,
    ProjectLoadResult,
    SAVE_FILE_FILTER,
    SUPPORTED_PROJECT_EXTENSIONS,
    add_recent_file,
    clear_autosave,
    clear_recent_files,
    create_autosave_snapshot,
    extract_loaded_newer_version,
    has_autosave,
    is_supported_project_path,
    load_autosave,
    load_project,
    load_recent_files,
    remove_recent_file,
    save_project,
    should_warn_newer_version_overwrite,
    suggested_save_filename,
)
from models.panel import bind_scene_blocks
from pathlib import Path
from ui.settings_dialog import open_folder_in_explorer, open_workspace_settings_dialog
from ui.theme import current_theme

_log = get_logger("ui")


class MainWindowProjectIOMixin:
    """Файловые операции проекта (.ncs/.b3d), автосохранение, восстановление, drag-and-drop и ассоциация ОС."""

    def _update_window_title(self):
        if getattr(self, "_is_home_mode", False):
            self.setWindowTitle("NestCraft Studio — Домашняя страница")
            return
        name = self.project_name
        if not name and self.project_path:
            name = Path(self.project_path).name
        order_num = str(getattr(self, "order_number", "") or "").strip()
        label = f"{name} | Заказ {order_num}" if order_num else name
        dirty = " *" if getattr(self, "is_modified", False) else ""
        self.setWindowTitle(f"NestCraft Studio - [{label}]{dirty}")
        vp = self.workspace.current_viewport()
        if vp:
            vp.title = name
            idx = self.workspace.indexOf(vp)
            if idx >= 0:
                self.workspace.setTabText(idx, name + dirty)

    def mark_modified(self, modified: bool = True) -> None:
        if self.is_modified != modified:
            self.is_modified = modified
            self._update_window_title()
        if modified:
            self._perform_autosave()
        else:
            clear_autosave()

    def _perform_autosave(self, *, async_run: bool = True) -> None:
        """Снимает копию сцены на UI-потоке и записывает файл автосохранения в QThreadPool (п. 1.11 и 2.4)."""
        if not getattr(self, "is_modified", False):
            return
        vp = self.workspace.current_viewport()
        if not vp:
            return
        try:
            ws_mode = getattr(vp, "workspace_mode", "product")
            rw = getattr(vp, "room_workspace", None)
            gm = getattr(vp, "guide_manager", None)
            guides_snap = gm.all_guides() if gm is not None else []
            guide_vis_snap = dict(getattr(gm, "_plane_visibility", {})) if gm is not None else {}
            snapshot = create_autosave_snapshot(
                vp.blocks,
                project_name=self.project_name or DEFAULT_PROJECT_NAME,
                original_path=self.project_path,
                order_number=self.order_number,
                bounding_frame=getattr(vp, "bounding_frame", None),
                workspace_mode=ws_mode,
                room_workspace=rw,
                guides=guides_snap,
                guide_plane_visibility=guide_vis_snap,
            )
            self.bg_tasks.submit_autosave(snapshot, sync=not async_run)
        except Exception:
            _log.exception("Background autosave failed")

    def _check_autosave_recovery(self) -> bool:
        """При старте проверяет наличие временного файла после сбоя и предлагает восстановить."""
        if not has_autosave():
            return False
        try:
            res, meta = load_autosave()
        except Exception:
            _log.exception("Failed to read autosave recovery file")
            clear_autosave()
            return False

        proj_label = str(meta.get("project_name") or res.name or DEFAULT_PROJECT_NAME)
        orig_path = str(meta.get("original_path") or "").strip()
        details = f"Проект: «{proj_label}»"
        if orig_path:
            details += f"\nПуть: {orig_path}"

        ans = QMessageBox.question(
            self,
            "Восстановление после сбоя",
            f"Обнаружена резервная копия несохранённого проекта.\n{details}\n\n"
            "Восстановить несохранённые данные?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if ans != QMessageBox.StandardButton.Yes:
            clear_autosave()
            return False

        vp = self._ensure_workspace_viewport(proj_label)
        if not vp:
            return False
        if hasattr(vp, "_free_all_panel_gpu"):
            vp._free_all_panel_gpu()
        self._editing_room_context = None
        if res.workspace_mode == "room" and res.room_workspace is not None:
            vp.blocks[:] = list(res.blocks)
            bind_scene_blocks(vp.blocks)
            vp.bounding_frame = None
            vp.set_room_workspace(res.room_workspace.clone())
        else:
            if hasattr(vp, "clear_room_workspace"):
                vp.clear_room_workspace()
            vp.blocks[:] = list(res.blocks)
            vp.bounding_frame = res.bounding_frame.clone() if res.bounding_frame is not None else None
        order_num = str(res.order_number or meta.get("order_number") or "").strip()
        vp.order_number = order_num
        if hasattr(vp, "guide_manager"):
            vp.guide_manager.load_from_list(getattr(res, "guides", ()))
            vp.guide_manager._plane_visibility = dict(
                getattr(res, "guide_plane_visibility", {}) or {}
            )
        vp.undo_stack.clear()
        self.project_path = orig_path if orig_path else None
        self._loaded_from_newer_version = None
        self.project_name = proj_label
        self.order_number = order_num
        self.is_modified = True
        self._sync_bounding_frame_action(vp)
        self._sync_room_mode_ui()
        self._update_window_title()
        self._refresh_structure()
        self._refresh_history_dock()
        if vp.workspace_mode == "room" and vp.room_workspace is not None:
            self.properties_dock.show_room_object_properties(vp.room_workspace)
        else:
            self.properties_dock.show_object_properties(None)
        vp.update()
        self.statusBar().showMessage(f"Восстановлен проект из автосохранения: {proj_label}", 6000)
        self._show_load_warnings_in_problems_dock(res.warnings)
        return True

    def _confirm_discard_changes(self, action: str = "продолжить") -> bool:
        """True — можно продолжать (нет правок или пользователь согласен)."""
        if not getattr(self, "is_modified", False):
            return True
        r = QMessageBox.question(
            self,
            "Несохранённые изменения",
            f"В проекте есть несохранённые изменения.\nСохранить перед тем, как {action}?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if r == QMessageBox.StandardButton.Cancel:
            return False
        if r == QMessageBox.StandardButton.Save:
            self.save_project_action()
            # если пользователь отменил Save As — path пуст и всё ещё modified
            if self.is_modified:
                return False
        return True

    def closeEvent(self, event):
        if self._confirm_discard_changes("закрыть программу"):
            clear_autosave()
            event.accept()
        else:
            event.ignore()

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        mime = event.mimeData()
        if mime is not None and mime.hasUrls():
            for url in mime.urls():
                if url.isLocalFile() and is_supported_project_path(url.toLocalFile()):
                    event.acceptProposedAction()
                    return
        super().dragEnterEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        mime = event.mimeData()
        if mime is not None and mime.hasUrls():
            for url in mime.urls():
                local = url.toLocalFile()
                if url.isLocalFile() and is_supported_project_path(local):
                    event.acceptProposedAction()
                    self.open_project_from_path(local)
                    return
        super().dropEvent(event)

    def new_project(self):
        if not self._confirm_discard_changes("создать новый проект"):
            return
        self._ensure_workspace_viewport(DEFAULT_PROJECT_NAME)
        self.clear_scene()
        self._editing_room_context = None
        self.project_path = None
        self._loaded_from_newer_version = None
        self.project_name = DEFAULT_PROJECT_NAME
        self.order_number = ""
        vp = self.workspace.current_viewport()
        if vp:
            if hasattr(vp, "clear_room_workspace"):
                vp.clear_room_workspace()
            if hasattr(vp, "guide_manager"):
                vp.guide_manager.clear_all()
            vp.bounding_frame = None
            vp.order_number = ""
            vp.undo_stack.clear()  # clear → _clean_top=None → is_clean True
            vp.undo_stack.mark_clean()
            self._sync_bounding_frame_action(vp)
            self._sync_room_mode_ui()
            self._refresh_history_dock()
            vp.update()
        self.mark_modified(False)
        clear_autosave()
        self._update_window_title()

    def open_project(self):
        if not self._confirm_discard_changes("открыть другой файл"):
            return
        if self.project_path:
            start_dir = str(Path(self.project_path).parent)
        else:
            proj_dir = workspace_subdir("projects")
            proj_dir.mkdir(parents=True, exist_ok=True)
            start_dir = str(proj_dir)
        path, _ = QFileDialog.getOpenFileName(self, "Открыть проект", start_dir, OPEN_FILE_FILTER)
        if not path:
            return
        self.open_project_from_path(path, confirm_discard=False)

    def _apply_loaded_project_result(self, p_obj: Path, result: ProjectLoadResult | tuple) -> bool:
        if isinstance(result, ProjectLoadResult):
            name, blocks, warnings = result.name, result.blocks, result.warnings
            order_number = result.order_number
            bounding_frame = result.bounding_frame
            workspace_mode = result.workspace_mode
            room_workspace = result.room_workspace
            guides = result.guides
            guide_vis = result.guide_plane_visibility
        else:
            name, blocks = result
            warnings = []
            order_number = ""
            bounding_frame = None
            workspace_mode = "product"
            room_workspace = None
            guides = []
            guide_vis = {}
        vp = self._ensure_workspace_viewport(name or p_obj.name)
        if not vp:
            return False
        # Замена сцены без записи в undo: иначе Ctrl+Z вернёт старую сцену
        # при уже новом project_path и следующее Save перезапишет чужой файл.
        if hasattr(vp, "_free_all_panel_gpu"):
            vp._free_all_panel_gpu()
        self._editing_room_context = None
        if workspace_mode == "room" and room_workspace is not None:
            vp.blocks[:] = list(blocks)
            bind_scene_blocks(vp.blocks)
            vp.bounding_frame = None
            vp.set_room_workspace(room_workspace.clone())
        else:
            if hasattr(vp, "clear_room_workspace"):
                vp.clear_room_workspace()
            vp.blocks[:] = list(blocks)
            vp.bounding_frame = bounding_frame.clone() if bounding_frame is not None else None
        vp.order_number = str(order_number or "").strip()
        if hasattr(vp, "guide_manager"):
            vp.guide_manager.load_from_list(guides)
            vp.guide_manager._plane_visibility = dict(guide_vis or {})
        vp.undo_stack.clear()
        vp.undo_stack.mark_clean()
        self.project_path = str(p_obj.resolve())
        self._loaded_from_newer_version = extract_loaded_newer_version(result)
        self.project_name = name or p_obj.name
        self.order_number = vp.order_number
        self.mark_modified(False)
        clear_autosave()
        add_recent_file(self.project_path)
        self._rebuild_recent_files_menu()
        self._sync_bounding_frame_action(vp)
        self._sync_room_mode_ui()
        self._update_window_title()
        self._refresh_structure()
        self._refresh_history_dock()
        if vp.workspace_mode == "room" and vp.room_workspace is not None:
            self.properties_dock.show_room_object_properties(vp.room_workspace)
            if hasattr(vp, "go_home_view"):
                vp.go_home_view(animate=False)
        else:
            self.properties_dock.show_object_properties(None)
        vp.update()
        self._show_status(
            f"Проект загружен: {self.project_name}",
            4000,
            icon_name="status_ok.svg",
            color_hex=current_theme().success,
        )
        self._show_load_warnings_in_problems_dock(warnings)
        return True

    def open_project_from_path(
        self,
        path: str,
        *,
        confirm_discard: bool = True,
        async_load: bool | None = None,
    ) -> bool:
        """Открывает проект по указанному пути через единый механизм фоновых операций (п. 2.4)."""
        if confirm_discard and not self._confirm_discard_changes("открыть другой файл"):
            return False
        p_obj = Path(path)
        if not p_obj.is_file():
            remove_recent_file(path)
            self._rebuild_recent_files_menu()
            QMessageBox.warning(self, "Файл не найден", f"Файл не существует:\n{path}")
            return False

        # Большие файлы (>= 256 КБ) по умолчанию читаем и мигрируем в QThreadPool
        use_async = bool(async_load) if async_load is not None else (p_obj.stat().st_size >= 256 * 1024)
        if use_async:
            self.bg_tasks.submit_project_load(p_obj, sync=False)
            return True

        try:
            result = load_project(
                p_obj,
                progress_cb=lambda cur, tot, msg: self.statusBar().showMessage(msg, 3000),
            )
        except Exception as e:
            _log.exception("open_project failed path=%s", path)
            QMessageBox.critical(self, "Ошибка открытия", str(e))
            return False
        return self._apply_loaded_project_result(p_obj, result)

    def _show_load_warnings_in_problems_dock(self, warnings: list[str] | None) -> None:
        """Собирает предупреждения открытия/восстановления файла в единое окно «Проблемы» (ревизия 2, п. 2.2)."""
        from domain.issues import Issue

        extra: list[Issue] = []
        for w in warnings or []:
            # Предупреждения о материалах и кромках уже формируются подетально через check_scene_issues
            if "В каталоге нет материалов" in w or "В каталоге нет кромок" in w:
                continue
            extra.append(Issue(severity="warning", panel_uid="", code="project_load", message=w))
        self._refresh_issues_only(extra_issues=extra)
        if hasattr(self, "analysis_dock") and self.analysis_dock is not None:
            self.analysis_dock.show()
            self.analysis_dock.raise_()
        if warnings:
            self.statusBar().showMessage(
                f"Проект открыт с замечаниями ({len(warnings)}) — см. панель «Проблемы»",
                8000,
            )

    def _confirm_newer_version_overwrite(self, file_version: str) -> str:
        """Спрашивает пользователя перед сохранением поверх файла более новой версии.

        Возвращает ``'overwrite'``, ``'save_as'`` или ``'cancel'``.
        """
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Файл более новой версии")
        box.setText(
            f"Файл создан в более новой версии программы (формат {file_version}, "
            f"поддерживается {FORMAT_VERSION})."
        )
        box.setInformativeText(
            "Сохранение поверх этого файла может удалить часть данных.\n"
            f"Перед перезаписью будет создана резервная копия (*.v{file_version}.bak)."
        )
        btn_backup = box.addButton(
            "Сохранить с резервной копией", QMessageBox.ButtonRole.AcceptRole
        )
        btn_save_as = box.addButton(
            "Сохранить как…", QMessageBox.ButtonRole.ActionRole
        )
        btn_cancel = box.addButton(
            "Отмена", QMessageBox.ButtonRole.RejectRole
        )
        box.setDefaultButton(btn_save_as)
        box.setEscapeButton(btn_cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_backup:
            return "overwrite"
        if clicked is btn_save_as:
            return "save_as"
        return "cancel"

    def save_project_action(self):
        if self.workspace.current_viewport() is None:
            return
        if self.project_path:
            newer_ver = getattr(self, "_loaded_from_newer_version", None)
            if should_warn_newer_version_overwrite(newer_ver, self.project_path):
                choice = self._confirm_newer_version_overwrite(str(newer_ver))
                if choice == "cancel":
                    return
                if choice == "save_as":
                    self.save_project_as()
                    return
            self._write_project(self.project_path)
        else:
            self.save_project_as()

    def save_project_as(self):
        if self.workspace.current_viewport() is None:
            return
        default_dir = None
        if not self.project_path:
            proj_dir = workspace_subdir("projects")
            proj_dir.mkdir(parents=True, exist_ok=True)
            default_dir = proj_dir
        default_target = suggested_save_filename(
            self.project_name,
            self.project_path,
            default_dir=default_dir,
        )
        path, _ = QFileDialog.getSaveFileName(
            self, "Сохранить проект", default_target, SAVE_FILE_FILTER
        )
        if not path:
            return
        if not path.lower().endswith(SUPPORTED_PROJECT_EXTENSIONS):
            path += PROJECT_EXTENSION
        self._write_project(path)

    def _write_project(self, path: str):
        vp = self.workspace.current_viewport()
        if not vp:
            return
        saved_name = self.project_name
        if not saved_name or saved_name in (DEFAULT_PROJECT_NAME, "Новый проект.b3d"):
            saved_name = Path(path).stem
        try:
            ws_mode = getattr(vp, "workspace_mode", "product")
            rw = getattr(vp, "room_workspace", None)
            blocks_to_save = vp.blocks
            bf_to_save = getattr(vp, "bounding_frame", None)
            order_to_save = self.order_number
            gm = getattr(vp, "guide_manager", None)
            guides_to_save = gm.all_guides() if gm is not None else []
            guide_vis_to_save = dict(getattr(gm, "_plane_visibility", {})) if gm is not None else {}
            if self._editing_room_context is not None:
                # Сохраняем весь проект помещения с актуальными правками текущего изделия и прямой конструкции
                rw = self._build_synced_room_workspace_from_product_editor(vp)
                ws_mode = "room"
                blocks_to_save = list(self._editing_room_context.get("room_blocks") or [])
                bf_to_save = None
                guides_to_save = []
                guide_vis_to_save = {}
                saved_name = self._editing_room_context.get("room_project_name") or saved_name
                order_to_save = self._editing_room_context.get("room_order_number") or ""
            save_project(
                path,
                blocks_to_save,
                saved_name,
                order_number=order_to_save,
                bounding_frame=bf_to_save,
                workspace_mode=ws_mode,
                room_workspace=rw,
                guides=guides_to_save,
                guide_plane_visibility=guide_vis_to_save,
            )
        except Exception as e:
            _log.exception("save_project failed path=%s", path)
            QMessageBox.critical(self, "Ошибка сохранения", str(e))
            return
        self.project_path = str(Path(path).resolve())
        self._loaded_from_newer_version = None
        self.project_name = saved_name
        if vp and hasattr(vp, "undo_stack"):
            vp.undo_stack.mark_clean()
        self.mark_modified(False)
        clear_autosave()
        add_recent_file(self.project_path)
        self._rebuild_recent_files_menu()
        self._update_window_title()
        self.statusBar().showMessage(f"Сохранено: {path}", 4000)

    def _rebuild_recent_files_menu(self) -> None:
        """Обновляет подменю «Недавние файлы» в меню «Файл» и список на домашней странице (план §2.8)."""
        if hasattr(self, "home_page") and self.home_page is not None:
            self.home_page.refresh_recent_files()
        menu = getattr(self, "recent_menu", None)
        if menu is None:
            return
        menu.clear()
        recent = load_recent_files(only_existing=True)
        if not recent:
            empty_act = QAction("(Нет недавних файлов)", self)
            empty_act.setEnabled(False)
            menu.addAction(empty_act)
            return

        for idx, fpath in enumerate(recent, start=1):
            p = Path(fpath)
            act = QAction(f"{idx}. {p.name}  —  {fpath}", self)
            act.setToolTip(fpath)
            act.triggered.connect(lambda _checked=False, target=fpath: self.open_project_from_path(target))
            menu.addAction(act)

        menu.addSeparator()
        act_clear_recent = QAction("Очистить список недавних файлов", self)
        act_clear_recent.triggered.connect(self._on_clear_recent_files)
        menu.addAction(act_clear_recent)

    def _on_clear_recent_files(self) -> None:
        clear_recent_files()
        self._rebuild_recent_files_menu()

    def register_ncs_file_association_action(self) -> None:
        """Регистрирует расширение `.ncs` и фирменную иконку в ОС для текущего пользователя."""
        res = register_file_association()
        if res.success:
            QMessageBox.information(
                self,
                "Ассоциация файлов .ncs",
                res.message,
            )
            self.statusBar().showMessage("Ассоциация файлов .ncs зарегистрирована в ОС", 5000)
        else:
            QMessageBox.warning(
                self,
                "Ассоциация файлов .ncs",
                res.message,
            )

    def open_workspace_folder_action(self) -> None:
        """Открывает текущую единую рабочую папку пользователя в системном проводнике."""
        folder = ensure_workspace_ready()
        if open_folder_in_explorer(self, folder, title="Рабочая папка"):
            self.statusBar().showMessage(f"Рабочая папка: {folder}", 6000)

    def open_workspace_settings_action(self) -> None:
        """Открывает диалог настройки и переноса единой рабочей папки."""
        result = open_workspace_settings_dialog(
            self,
            app_context=getattr(self, "app_context", None),
        )
        if result is not None and result.changed:
            for idx in range(self.workspace.count()):
                vp_tab = self.workspace.widget(idx)
                if vp_tab is not None and hasattr(vp_tab, "invalidate_texture_cache"):
                    vp_tab.invalidate_texture_cache(clear_loaded=True)
            self.statusBar().showMessage(f"Рабочая папка: {result.new_dir}", 6000)
