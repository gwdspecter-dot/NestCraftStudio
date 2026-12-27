"""Главное окно приложения NestCraft Studio (фасад над ui.main_window_core)."""

from __future__ import annotations

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QMainWindow, QStackedWidget, QToolBar
from app.context import AppContext
from infra.project_io import DEFAULT_PROJECT_NAME
from models.panel import Panel
from pathlib import Path
from ui.document_state import DocumentState
from ui.home_page import HomePage
from ui.icon_utils import clear_icon_cache
from ui.viewport import CentralWorkspace
from ui.main_window_core import (
    MainWindowHomeProductMixin,
    MainWindowSelectionPropsMixin,
    MainWindowModelingTasksMixin,
    MainWindowProjectIOMixin,
    MainWindowToolsCatalogMixin,
    MainWindowMenusToolbarsMixin,
    MainWindowRoomViewControlsMixin,
)

# Иконки панелей (рядом с этим файлом: ui/icons/)
_ICONS_DIR = Path(__file__).resolve().parent / "icons"


class MainWindow(
    MainWindowHomeProductMixin,
    MainWindowSelectionPropsMixin,
    MainWindowModelingTasksMixin,
    MainWindowProjectIOMixin,
    MainWindowToolsCatalogMixin,
    MainWindowMenusToolbarsMixin,
    MainWindowRoomViewControlsMixin,
    QMainWindow,
):
    def __init__(self, context: AppContext | None = None):
        super().__init__()
        self.app_context: AppContext = context if context is not None else AppContext.current()
        self._fallback_doc_state = DocumentState(project_name=DEFAULT_PROJECT_NAME)
        self.setWindowTitle(f"NestCraft Studio - [{self.project_name}]")
        self.resize(1450, 860)
        self.setAcceptDrops(True)
        logo = _ICONS_DIR / "logo.svg"
        if logo.is_file():
            self.setWindowIcon(QIcon(str(logo)))

        self._is_home_mode: bool = True
        self._saved_chrome_visibility: dict[object, bool] | None = None
        self._editor_toolbars: list[QToolBar] = []
        self._editor_docks: list = []

        self._central_stack = QStackedWidget(self)
        self.home_page = HomePage(self)
        self.workspace = CentralWorkspace(create_initial_tab=False, context=self.app_context)
        self.workspace.before_close_tab = self._before_close_tab
        self.workspace.after_close_tab = self._after_close_tab
        self._central_stack.addWidget(self.home_page)
        self._central_stack.addWidget(self.workspace)
        self.setCentralWidget(self._central_stack)

        self._create_menu_bar()
        self._create_toolbars()
        self._create_dock_panels()
        self._create_status_bar()

        self._collision_run_seq: int = 0

        # Единый менеджер фоновых задач из AppContext (Этап 6)
        self.bg_tasks = self.app_context.bg_tasks
        self.bg_tasks.task_started.connect(self._on_bg_task_started)
        self.bg_tasks.task_progress.connect(self._on_bg_task_progress)
        self.bg_tasks.task_finished.connect(self._on_bg_task_finished)
        self.bg_tasks.task_failed.connect(self._on_bg_task_failed)

        # Таймер периодического автосохранения (план §2.8, п. 2.4)
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setInterval(60_000)
        self._autosave_timer.timeout.connect(self._perform_autosave)
        self._autosave_timer.start()

        self._connect_signals()
        self.show_home_page()
        self._autosave_recovery_timer = QTimer(self)
        self._autosave_recovery_timer.setSingleShot(True)
        self._autosave_recovery_timer.timeout.connect(self._check_autosave_recovery)
        self._autosave_recovery_timer.start(400)

    def _connect_signals(self):
        self.home_page.create_model_requested.connect(self._on_home_create_model)
        self.home_page.open_model_requested.connect(self.open_project)
        self.home_page.create_fastener_requested.connect(self._on_home_create_fastener)
        self.home_page.create_module_requested.connect(self._on_home_create_module)
        self.home_page.recent_file_requested.connect(self.open_project_from_path)
        self.home_page.remove_recent_requested.connect(self._on_remove_recent_file)
        self.home_page.clear_recent_requested.connect(self._on_clear_recent_files)

        self.structure_dock.object_selected.connect(self._on_object_selected)
        self.structure_dock.joint_selected.connect(self._on_structure_joint_selected)
        self.structure_dock.joint_fastener_selected.connect(self._on_structure_joint_fastener_selected)
        self.structure_dock.single_fastener_selected.connect(self._on_structure_single_fastener_selected)
        self.structure_dock.joint_delete_requested.connect(self._on_joint_deleted)
        self.structure_dock.assoc_selected.connect(self._on_structure_assoc_selected)
        self.structure_dock.create_block_requested.connect(self._on_create_block_requested)
        self.structure_dock.multi_panels_selected.connect(self._on_multi_panels_selected)
        self.structure_dock.room_object_selected.connect(self._on_room_object_selected_from_tree)
        self.structure_dock.room_product_edit_requested.connect(self._enter_room_product_edit)
        self.structure_dock.room_action_requested.connect(self._on_room_tree_action)
        self.structure_dock.modifier_selected.connect(self._on_structure_modifier_selected)
        self.structure_dock.modifier_delete_requested.connect(self._on_structure_modifier_deleted)
        self.structure_dock.visibility_action_requested.connect(self._on_structure_visibility_action)

        self.properties_dock.property_changed.connect(self._on_property_changed)
        self.properties_dock.property_applied.connect(self._on_property_applied)
        self.properties_dock.validation_failed.connect(self._on_validation_failed)
        self.properties_dock.room_property_applied.connect(self._on_room_property_applied)
        self.properties_dock.room_edit_product_requested.connect(self._enter_room_product_edit)
        self.properties_dock.joint_modified.connect(self._on_joint_modified)
        self.properties_dock.assoc_panel.assoc_selected.connect(self._on_assoc_selected)
        self.properties_dock.assoc_panel.assoc_modified.connect(self._on_assoc_modified)
        self.properties_dock.assoc_panel.assoc_deleted.connect(self._on_assoc_deleted)
        self.properties_dock.assoc_panel.add_assoc_requested.connect(self.add_assoc_ref_dialog)
        self.properties_dock.assoc_panel.edit_assoc_requested.connect(self._on_assoc_edit_dialog)
        self.properties_dock.modifiers_widget.modifiers_changed.connect(
            self._on_panel_modifiers_changed
        )
        self.properties_dock.modifiers_widget.add_modifier_requested.connect(
            self.open_machining_constructor
        )
        self.properties_dock.modifiers_widget.modifier_highlighted.connect(
            self._on_modifier_highlighted
        )
        self.properties_dock.panel_placement_panel.config_changed.connect(
            self._on_panel_placement_config_changed
        )
        self.properties_dock.panel_placement_panel.manual_dialog_requested.connect(
            self._on_panel_placement_manual_requested
        )
        self.properties_dock.panel_placement_panel.finish_requested.connect(
            self._on_panel_placement_finish_requested
        )
        self.properties_dock.auto_fastener_panel.scheme_changed.connect(
            self._on_auto_fastener_scheme_changed
        )
        self.properties_dock.auto_fastener_panel.params_changed.connect(
            self._on_auto_fastener_params_changed
        )
        self.properties_dock.auto_fastener_panel.cam_side_changed.connect(
            self._on_auto_fastener_cam_side_changed
        )
        self.properties_dock.auto_fastener_panel.install_requested.connect(
            self._on_auto_fastener_install_requested
        )
        self.properties_dock.auto_fastener_panel.finish_requested.connect(
            self._on_auto_fastener_finish_requested
        )
        self.properties_dock.auto_fastener_panel.cancel_requested.connect(
            self._on_auto_fastener_cancel_requested
        )

        self.browser_dock.template_double_clicked.connect(self.add_cabinet_from_template)
        self.analysis_dock.run_analysis_requested.connect(self.run_collision_analysis)
        self.analysis_dock.issue_activated.connect(self.select_panel_by_uid)

        # Сигналы вкладок: при смене/создании переподключаем viewport
        self.workspace.currentChanged.connect(self._on_tab_changed)
        self.workspace.new_model_requested.connect(self._on_home_create_model)
        self.workspace.last_tab_closed.connect(self.show_home_page)
        self.workspace.open_folder_requested.connect(self._open_project_file_folder)
        self._bind_viewport_signals(self.workspace.current_viewport())

    def _active_doc_state(self, vp=None) -> DocumentState:
        if vp is not None:
            target = vp
        else:
            ws = getattr(self, "workspace", None)
            target = ws.current_viewport() if ws is not None else None
        if target is not None and hasattr(target, "doc_state"):
            return target.doc_state
        return self._fallback_doc_state

    @property
    def project_path(self) -> str | None:
        return self._active_doc_state().project_path

    @project_path.setter
    def project_path(self, value: str | None) -> None:
        self._active_doc_state().project_path = value

    @property
    def project_name(self) -> str:
        return self._active_doc_state().project_name

    @project_name.setter
    def project_name(self, value: str) -> None:
        self._active_doc_state().project_name = value

    @property
    def order_number(self) -> str:
        return self._active_doc_state().order_number

    @order_number.setter
    def order_number(self, value: str) -> None:
        self._active_doc_state().order_number = value

    @property
    def is_modified(self) -> bool:
        return self._active_doc_state().is_modified

    @is_modified.setter
    def is_modified(self, value: bool) -> None:
        self._active_doc_state().is_modified = bool(value)

    @property
    def _loaded_from_newer_version(self) -> str | None:
        return self._active_doc_state().loaded_from_newer_version

    @_loaded_from_newer_version.setter
    def _loaded_from_newer_version(self, value: str | None) -> None:
        self._active_doc_state().loaded_from_newer_version = value

    @property
    def _editing_room_context(self) -> dict | None:
        return self._active_doc_state().editing_room_context

    @_editing_room_context.setter
    def _editing_room_context(self, value: dict | None) -> None:
        self._active_doc_state().editing_room_context = value

    @property
    def _collision_cache_sig(self) -> tuple | None:
        return self._active_doc_state().collision_cache_sig

    @_collision_cache_sig.setter
    def _collision_cache_sig(self, value: tuple | None) -> None:
        self._active_doc_state().collision_cache_sig = value

    @property
    def _collision_cache_hits(self) -> list[tuple[Panel, Panel, float | None]] | None:
        return self._active_doc_state().collision_cache_hits

    @_collision_cache_hits.setter
    def _collision_cache_hits(self, value: list[tuple[Panel, Panel, float | None]] | None) -> None:
        self._active_doc_state().collision_cache_hits = value

    def refresh_theme(self) -> None:
        """Обновляет оформление зависимых от темы виджетов (вызывается из ui.theme.apply_theme)."""
        clear_icon_cache()
        if hasattr(self, "workspace") and self.workspace is not None:
            self.workspace.refresh_theme()
        if hasattr(self, "home_page") and self.home_page is not None:
            self.home_page.refresh_theme()
        if hasattr(self, "structure_dock") and self.structure_dock is not None:
            self.structure_dock.refresh_theme()
        if hasattr(self, "properties_dock") and self.properties_dock is not None:
            self.properties_dock.refresh_theme()
        if hasattr(self, "browser_dock") and self.browser_dock is not None:
            self.browser_dock.refresh_theme()
        if hasattr(self, "analysis_dock") and self.analysis_dock is not None:
            self.analysis_dock.refresh_theme()
        if hasattr(self, "_active_material_btn") and self._active_material_btn is not None:
            self._active_material_btn.refresh_theme()
        if hasattr(self, "_favorite_materials_popup") and self._favorite_materials_popup is not None:
            self._favorite_materials_popup.refresh_theme()
        self._refresh_ui_icons()
        self._refresh_room_toolbar_icons()


__all__ = ["MainWindow", "_ICONS_DIR"]
