"""Подмодули главного окна NestCraft Studio (декомпозиция MainWindow)."""

from __future__ import annotations

from ui.main_window_core.home_product import MainWindowHomeProductMixin
from ui.main_window_core.selection_props import MainWindowSelectionPropsMixin
from ui.main_window_core.modeling_tasks import MainWindowModelingTasksMixin
from ui.main_window_core.project_io_actions import MainWindowProjectIOMixin
from ui.main_window_core.tools_catalog import MainWindowToolsCatalogMixin
from ui.main_window_core.menus_toolbars import MainWindowMenusToolbarsMixin
from ui.main_window_core.room_view_controls import MainWindowRoomViewControlsMixin

__all__ = [
    "MainWindowHomeProductMixin",
    "MainWindowSelectionPropsMixin",
    "MainWindowModelingTasksMixin",
    "MainWindowProjectIOMixin",
    "MainWindowToolsCatalogMixin",
    "MainWindowMenusToolbarsMixin",
    "MainWindowRoomViewControlsMixin",
]
