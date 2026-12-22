"""Построение главного меню, панелей инструментов, доков, строки состояния и окон справки."""

from __future__ import annotations

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QAction, QIcon, QKeySequence
from PyQt6.QtWidgets import (
    QComboBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QSlider,
    QStatusBar,
    QToolBar,
    QToolButton,
)
from infra.version import APP_VERSION
from pathlib import Path
from ui.icon_utils import render_svg_icon, render_svg_pixmap
from ui.main_window_core.params_menu import build_params_menu, register_and_apply_shortcuts
from ui.panels.browser_panel import BrowserDock
from ui.panels.history_panel import AnalysisDock, HistoryDock
from ui.panels.properties_panel import PropertiesDock
from ui.panels.structure_panel import StructureDock
from ui.room_layout_dialog import render_room_svg_icon
from ui.theme import current_theme

_ICONS_DIR = Path(__file__).resolve().parent.parent / "icons"


class MainWindowMenusToolbarsMixin:
    """Построение главного меню, панелей инструментов, доков, строки состояния и окон справки."""

    def _create_menu_bar(self):

        menubar = self.menuBar()
        self._shortcut_actions: dict[str, QAction] = {}
        file_menu = menubar.addMenu("Файл")
        self.act_home_page = QAction("Домашняя страница", self)
        self.act_home_page.setCheckable(True)
        self.act_home_page.setChecked(True)
        self.act_home_page.triggered.connect(self._toggle_home_page)
        file_menu.addAction(self.act_home_page)
        file_menu.addSeparator()

        self.act_create_model = QAction("Создать модель…", self)
        self.act_create_model.setShortcut(QKeySequence.StandardKey.New)
        self.act_create_model.triggered.connect(self._on_home_create_model)
        file_menu.addAction(self.act_create_model)
        act_open = QAction("Открыть…", self)
        act_open.setShortcut(QKeySequence.StandardKey.Open)
        act_open.triggered.connect(self.open_project)
        file_menu.addAction(act_open)
        self.act_close_tab = QAction("Закрыть вкладку", self)
        self.act_close_tab.setShortcut(QKeySequence("Ctrl+W"))
        self.act_close_tab.triggered.connect(self.close_current_tab)
        file_menu.addAction(self.act_close_tab)
        self.recent_menu = file_menu.addMenu("Недавние файлы")
        self._rebuild_recent_files_menu()
        act_save = QAction("Сохранить", self)
        act_save.setShortcut(QKeySequence.StandardKey.Save)
        act_save.triggered.connect(self.save_project_action)
        file_menu.addAction(act_save)
        act_save_as = QAction("Сохранить как…", self)
        act_save_as.setShortcut(QKeySequence.StandardKey.SaveAs)
        act_save_as.triggered.connect(self.save_project_as)
        file_menu.addAction(act_save_as)

        file_menu.addSeparator()
        act_assoc_ncs = QAction("Ассоциировать файлы .ncs в ОС…", self)
        act_assoc_ncs.setToolTip(
            "Зарегистрировать расширение .ncs и фирменную иконку в системе для открытия по двойному клику"
        )
        act_assoc_ncs.triggered.connect(self.register_ncs_file_association_action)
        file_menu.addAction(act_assoc_ncs)

        file_menu.addSeparator()
        act_clear = QAction("Очистить сцену", self)
        act_clear.triggered.connect(self.clear_scene)
        file_menu.addAction(act_clear)

        edit_menu = menubar.addMenu("Правка")
        act_undo = QAction("Отменить (Ctrl+Z)", self)
        act_undo.setShortcut(QKeySequence.StandardKey.Undo)
        act_undo.triggered.connect(self.undo_action)
        edit_menu.addAction(act_undo)

        act_redo = QAction("Повторить (Ctrl+Y)", self)
        act_redo.setShortcut(QKeySequence.StandardKey.Redo)
        act_redo.triggered.connect(self.redo_action)
        edit_menu.addAction(act_redo)

        edit_menu.addSeparator()
        self.act_copy = QAction("Копировать (Ctrl+C)", self)
        self.act_copy.setShortcut(QKeySequence.StandardKey.Copy)
        self.act_copy.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.act_copy.triggered.connect(self.copy_selection_action)
        edit_menu.addAction(self.act_copy)

        self.act_paste = QAction("Вставить (Ctrl+V)", self)
        self.act_paste.setShortcut(QKeySequence.StandardKey.Paste)
        self.act_paste.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.act_paste.triggered.connect(self.paste_selection_action)
        edit_menu.addAction(self.act_paste)

        act_dup = QAction("Дублировать деталь (Ctrl+D)", self)
        act_dup.setShortcut(QKeySequence("Ctrl+D"))
        act_dup.triggered.connect(self.duplicate_selected_panel)
        edit_menu.addAction(act_dup)

        self.act_mirror = QAction("Зеркальная копия… (Ctrl+M)", self)
        self.act_mirror.setShortcut(QKeySequence("Ctrl+M"))
        self.act_mirror.setToolTip("Создать зеркальную копию детали с отражением кромок, пазов и присадки (Ctrl+M)")
        self.act_mirror.triggered.connect(self.mirror_selected_panel)
        edit_menu.addAction(self.act_mirror)

        self.act_array = QAction("Линейный массив… (Ctrl+Shift+A)", self)
        self.act_array.setShortcut(QKeySequence("Ctrl+Shift+A"))
        self.act_array.setToolTip("Размножить деталь с шагом, просветом или делением проёма на равные ниши (Ctrl+Shift+A)")
        self.act_array.triggered.connect(self.array_selected_panel)
        edit_menu.addAction(self.act_array)

        act_del = QAction("Удалить", self)
        act_del.setShortcut(QKeySequence.StandardKey.Delete)
        act_del.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        act_del.triggered.connect(self.delete_selection)
        edit_menu.addAction(act_del)

        self.act_drag = QAction(
            render_svg_icon("tool_move.svg", size=24) or QIcon(),
            "Переместить мышкой",
            self,
        )
        self.act_drag.setShortcut(QKeySequence("G"))
        self.act_drag.setToolTip("Переместить мышкой (G)")
        self.act_drag.triggered.connect(self.start_drag_move_tool)
        edit_menu.addAction(self.act_drag)

        view_menu = menubar.addMenu("Вид")
        for title, code, shortcut in [
            ("3D Изометрия", "iso", "F5"),
            ("Вид спереди (XY)", "front", "F1"),
            ("Вид сверху (XZ)", "top", "F2"),
            ("Вид слева (ZY)", "left", "F3"),
            ("Вид справа (ZY)", "right", "F4"),
        ]:
            a = QAction(f"{title} ({shortcut})", self)
            a.setShortcut(QKeySequence(shortcut))
            a.triggered.connect(lambda checked, c=code: self._set_standard_view(c))
            view_menu.addAction(a)
            self._shortcut_actions[f"view.{code}"] = a

        view_menu.addSeparator()
        self.act_fit_view = QAction("Показать всё / вписать выделение (F)", self)
        self.act_fit_view.setShortcut(QKeySequence("F"))
        self.act_fit_view.setToolTip(
            "Вписать выделенные детали или всю сцену в экран с сохранением текущего ракурса (F / двойной клик СКМ)"
        )
        self.act_fit_view.triggered.connect(self._fit_current_view)
        view_menu.addAction(self.act_fit_view)

        view_menu.addSeparator()
        self.act_ghost_others = QAction(
            render_svg_icon("view_isolate.svg", size=18) or QIcon(),
            "Призраки окружения (Isolate)",
            self,
        )
        self.act_ghost_others.setCheckable(True)
        self.act_ghost_others.setShortcut(QKeySequence("I"))
        self.act_ghost_others.setToolTip(
            "Призраки окружения (Isolate) [I]\n"
            "Приглушить невыделенные детали — клик сквозь внешние стенки к полкам и стыкам"
        )
        self.act_ghost_others.triggered.connect(self._toggle_ghost_others)
        view_menu.addAction(self.act_ghost_others)

        self.act_section = QAction(
            render_svg_icon("view_section.svg", size=18) or QIcon(),
            "Сечение 3D-вида (GL Clip)",
            self,
        )
        self.act_section.setCheckable(True)
        self.act_section.setShortcut(QKeySequence("Alt+S"))
        self.act_section.setToolTip(
            "Сечение 3D-вида (GL Clip) [Alt+S]\n"
            "Аппаратная плоскость сечения для контроля узлов и сверловки"
        )
        self.act_section.triggered.connect(self._toggle_section_mode)
        view_menu.addAction(self.act_section)

        self.act_live_collisions = QAction(
            render_svg_icon("view_collisions.svg", size=18) or QIcon(),
            "Живые коллизии 3D",
            self,
        )
        self.act_live_collisions.setCheckable(True)
        self.act_live_collisions.setChecked(True)
        self.act_live_collisions.setShortcut(QKeySequence("Alt+C"))
        self.act_live_collisions.setToolTip(
            "Живые коллизии 3D [Alt+C]\n"
            "Подсвечивать врезания деталей при перетаскивании и редактировании"
        )
        self.act_live_collisions.triggered.connect(self._toggle_live_collisions)
        view_menu.addAction(self.act_live_collisions)
        self.act_textures = QAction("Текстуры материалов", self)
        self.act_textures.setCheckable(True)
        self.act_textures.setChecked(True)
        self.act_textures.triggered.connect(self._toggle_textures_mode)
        view_menu.addAction(self.act_textures)

        view_menu.addSeparator()
        self.act_bounding_frame_visible = QAction("Показать габаритную рамку", self)
        self.act_bounding_frame_visible.setCheckable(True)
        self.act_bounding_frame_visible.setChecked(False)
        self.act_bounding_frame_visible.setToolTip(
            "Показать или скрыть габаритную рамку изделия в 3D без её удаления"
        )
        self.act_bounding_frame_visible.triggered.connect(self._toggle_bounding_frame_visible)
        view_menu.addAction(self.act_bounding_frame_visible)

        tools_menu = menubar.addMenu("Инструменты")
        self.act_measure = QAction(
            render_svg_icon("tool_measure.svg", size=24) or QIcon(),
            "Рулетка / Измерения",
            self,
        )
        self.act_measure.setCheckable(True)
        self.act_measure.setShortcut(QKeySequence("M"))
        self.act_measure.setToolTip("Рулетка / Измерения (M)")
        self.act_measure.triggered.connect(self.toggle_measure_tool)
        tools_menu.addAction(self.act_measure)

        self.act_clear_dims = QAction(
            render_svg_icon("tool_clear_dims.svg", size=24) or QIcon(),
            "Очистить размерные линии",
            self,
        )
        self.act_clear_dims.setToolTip("Очистить размерные линии")
        self.act_clear_dims.triggered.connect(self.clear_dimensions_action)
        tools_menu.addAction(self.act_clear_dims)

        tools_menu.addSeparator()
        self.act_guide = QAction(
            render_svg_icon("tool_guide.svg", size=24) or QIcon(),
            "Вспомогательная линия (L)",
            self,
        )
        self.act_guide.setCheckable(True)
        self.act_guide.setShortcut(QKeySequence("L"))
        self.act_guide.setToolTip(
            "Вспомогательная линия (L): параллельная к ребру (число/формула или /N) или по 2 точкам"
        )
        self.act_guide.triggered.connect(self.toggle_guide_tool)
        tools_menu.addAction(self.act_guide)

        self.act_guides_visible = QAction(
            render_svg_icon("tool_guides_visible.svg", size=24) or QIcon(),
            "Показать направляющие",
            self,
        )
        self.act_guides_visible.setCheckable(True)
        self.act_guides_visible.setChecked(True)
        self.act_guides_visible.setToolTip("Показать или скрыть вспомогательные направляющие")
        self.act_guides_visible.triggered.connect(self.toggle_guides_visible_action)
        tools_menu.addAction(self.act_guides_visible)

        self.act_guides_clear = QAction(
            render_svg_icon("tool_guides_clear.svg", size=24) or QIcon(),
            "Очистить направляющие плоскости",
            self,
        )
        self.act_guides_clear.setToolTip("Удалить все направляющие текущей плоскости (Undo/Redo)")
        self.act_guides_clear.triggered.connect(self.clear_plane_guides_action)
        tools_menu.addAction(self.act_guides_clear)

        tools_menu.addSeparator()

        # Общие QAction для меню «Инструменты» и левой панели построения (интерактивная постановка)
        self.act_panel_vert = QAction(
            QIcon(str(_ICONS_DIR / "vertical_panel.svg")), "Вертикальная панель", self
        )
        self.act_panel_vert.setCheckable(True)
        self.act_panel_vert.setToolTip(
            "Интерактивная постановка вертикальной панели во вьюпорте (2 точки / Штамп, Space — толщина)"
        )
        self.act_panel_vert.triggered.connect(
            lambda _checked=False: self.start_panel_placement_tool("vertical")
        )
        tools_menu.addAction(self.act_panel_vert)

        self.act_panel_hor = QAction(
            QIcon(str(_ICONS_DIR / "horizontal_panel.svg")), "Горизонтальная панель", self
        )
        self.act_panel_hor.setCheckable(True)
        self.act_panel_hor.setToolTip(
            "Интерактивная постановка горизонтальной панели во вьюпорте (2 точки / Штамп, Space — толщина)"
        )
        self.act_panel_hor.triggered.connect(
            lambda _checked=False: self.start_panel_placement_tool("horizontal")
        )
        tools_menu.addAction(self.act_panel_hor)

        self.act_panel_front = QAction(
            QIcon(str(_ICONS_DIR / "frontal_panel.svg")), "Фронтальная панель", self
        )
        self.act_panel_front.setCheckable(True)
        self.act_panel_front.setToolTip(
            "Интерактивная постановка фронтальной панели во вьюпорте (2 точки / Штамп, Space — толщина)"
        )
        self.act_panel_front.triggered.connect(
            lambda _checked=False: self.start_panel_placement_tool("frontal")
        )
        tools_menu.addAction(self.act_panel_front)

        manual_panel_menu = tools_menu.addMenu("Панель по координатам…")
        for label, ptype in (
            ("Вертикальная панель…", "vertical"),
            ("Горизонтальная панель…", "horizontal"),
            ("Фронтальная панель…", "frontal"),
        ):
            act_m = QAction(label, self)
            act_m.triggered.connect(lambda _checked=False, pt=ptype: self.add_new_panel(pt))
            manual_panel_menu.addAction(act_m)

        tools_menu.addSeparator()

        # Один QAction на меню и левую панель: два действия с одним шорткатом Qt считает неоднозначными
        self.act_hole = QAction(QIcon(str(_ICONS_DIR / "tool_fastener.svg")), "Крепёж по стыку (Ctrl+H)", self)
        self.act_hole.setShortcut(QKeySequence("Ctrl+H"))
        self.act_hole.setToolTip("Крепёж по стыку (Ctrl+H)")
        self.act_hole.triggered.connect(self.add_hole_to_selected)
        tools_menu.addAction(self.act_hole)
        act_hole_manual = QAction("Присадка по координатам…", self)
        act_hole_manual.triggered.connect(self.add_hole_manual)
        tools_menu.addAction(act_hole_manual)

        act_assoc = QAction("Ассоциативное отверстие…", self)
        act_assoc.setShortcut(QKeySequence("Ctrl+Shift+H"))
        act_assoc.setToolTip(
            "Отверстие на панели, привязанное к грани соседней панели (Ctrl+Shift+H)"
        )
        act_assoc.triggered.connect(self.add_assoc_ref_dialog)
        tools_menu.addAction(act_assoc)

        self.act_machining = QAction(
            render_svg_icon("tool_machining.svg", size=24) or QIcon(),
            "Обработки панели… (Ctrl+Shift+E)",
            self,
        )
        self.act_machining.setShortcut(QKeySequence("Ctrl+Shift+E"))
        self.act_machining.setToolTip(
            "Конструктор обработок панели: скругления, фаски, пазы и вырезы (Ctrl+Shift+E)"
        )
        self.act_machining.triggered.connect(self.open_machining_constructor)
        tools_menu.addAction(self.act_machining)

        tools_menu.addSeparator()
        self.act_catalog = QAction("Библиотека материалов и крепежа…", self)
        self.act_catalog.setShortcut(QKeySequence("Ctrl+Shift+M"))
        self.act_catalog.triggered.connect(self.open_catalog_browser)
        tools_menu.addAction(self.act_catalog)

        product_menu = menubar.addMenu("Изделие")
        self.act_product_params = QAction("Параметры изделия…", self)
        self.act_product_params.setToolTip(
            "Наименование, номер заказа и габаритная рамка изделия (Ширина, Высота, Глубина)"
        )
        self.act_product_params.triggered.connect(self.open_product_params_dialog)
        product_menu.addAction(self.act_product_params)
        product_menu.addSeparator()
        product_menu.addAction(self.act_bounding_frame_visible)

        room_menu = menubar.addMenu("Помещение")
        self.act_room_layout = QAction("Планировка помещения…", self)
        self.act_room_layout.triggered.connect(self._open_room_layout_editor)
        room_menu.addAction(self.act_room_layout)

        self.act_room_2d = QAction("2D-план помещения", self)
        self.act_room_2d.triggered.connect(lambda: self._set_room_view_mode("2d"))
        room_menu.addAction(self.act_room_2d)

        self.act_room_3d = QAction("3D-вид помещения", self)
        self.act_room_3d.triggered.connect(lambda: self._set_room_view_mode("3d"))
        room_menu.addAction(self.act_room_3d)

        room_menu.addSeparator()
        self.act_room_add_product = QAction("Добавить изделие…", self)
        self.act_room_add_product.triggered.connect(self._add_product_to_room)
        room_menu.addAction(self.act_room_add_product)

        self.act_room_dup_product = QAction("Дублировать изделие", self)
        self.act_room_dup_product.triggered.connect(lambda: self._duplicate_selected_room_product())
        room_menu.addAction(self.act_room_dup_product)

        self.act_room_edit_product = QAction("Редактировать изделие", self)
        self.act_room_edit_product.triggered.connect(lambda: self._enter_room_product_edit())
        room_menu.addAction(self.act_room_edit_product)

        self.act_room_return = QAction("← Вернуться в помещение", self)
        self.act_room_return.triggered.connect(self._return_to_room_workspace)
        room_menu.addAction(self.act_room_return)

        room_menu.addSeparator()
        self.act_room_snap_wall = QAction("Привязать изделие к стене…", self)
        self.act_room_snap_wall.triggered.connect(lambda: self._snap_selected_room_product_to_wall())
        room_menu.addAction(self.act_room_snap_wall)

        self.act_room_gap_check = QAction("Анализ зазоров до стены…", self)
        self.act_room_gap_check.triggered.connect(lambda: self._analyze_selected_room_product_gaps())
        room_menu.addAction(self.act_room_gap_check)

        room_menu.addSeparator()
        self._room_vis_menu = room_menu.addMenu("Видимость помещения")
        self._room_vis_actions: dict[str, QAction] = {}
        for key, label in (
            ("show_walls", "Показать стены"),
            ("auto_hide_front_walls", "Скрывать стены перед камерой"),
            ("walls_translucent", "Полупрозрачные стены"),
            ("show_floor", "Показать пол"),
            ("show_ceiling", "Показать потолок"),
            ("show_openings", "Показать проёмы"),
            ("show_obstacles", "Показать препятствия"),
            ("show_furniture", "Показать мебель"),
        ):
            act = QAction(label, self)
            act.setCheckable(True)
            act.triggered.connect(lambda checked=False, k=key: self._toggle_room_visibility(k, checked))
            self._room_vis_menu.addAction(act)
            self._room_vis_actions[key] = act
        self._room_vis_menu.addSeparator()
        self.act_room_toggle_wall = QAction("Скрыть / показать выбранную стену", self)
        self.act_room_toggle_wall.triggered.connect(lambda: self._toggle_selected_room_wall_visibility())
        self._room_vis_menu.addAction(self.act_room_toggle_wall)

        build_params_menu(self, menubar)
        register_and_apply_shortcuts(self, {"file.new": self.act_create_model, "file.open": act_open, "file.close_tab": self.act_close_tab, "file.save": act_save, "file.save_as": act_save_as, "edit.undo": act_undo, "edit.redo": act_redo, "edit.copy": self.act_copy, "edit.paste": self.act_paste, "edit.duplicate": act_dup, "edit.mirror": self.act_mirror, "edit.array": self.act_array, "edit.delete": act_del, "edit.drag_move": self.act_drag, "view.fit": self.act_fit_view, "view.isolate": self.act_ghost_others, "view.section": self.act_section, "view.collisions": self.act_live_collisions, "tools.measure": self.act_measure, "tools.guide": self.act_guide, "tools.fastener": self.act_hole, "tools.assoc_hole": act_assoc, "tools.machining": self.act_machining, "tools.catalog": self.act_catalog})

        menubar.addMenu("Скрипты")

        help_menu = menubar.addMenu("Справка")
        act_whats_new = QAction("Что нового…", self)
        act_whats_new.triggered.connect(self._show_whats_new)
        help_menu.addAction(act_whats_new)
        act_logs = QAction("Открыть папку логов…", self)
        act_logs.triggered.connect(self._open_log_folder)
        help_menu.addAction(act_logs)
        act_about = QAction("О программе…", self)
        act_about.triggered.connect(self._show_about)
        help_menu.addAction(act_about)

    def _create_toolbars(self):
        # Верхняя панель 1: Проект + Переключатель видов (2D / 3D) + Режим каркаса + Рулетка
        top_tb1 = QToolBar("Основная панель и Виды")
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, top_tb1)
        self._editor_toolbars = [top_tb1]

        top_tb1.setIconSize(QSize(18, 18))
        top_tb1.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)

        self.act_clear = QAction("Сцена с нуля", self)
        self.act_clear.triggered.connect(self.clear_scene)
        top_tb1.addAction(self.act_clear)
        top_tb1.addSeparator()

        # Кнопки быстрого переключения проекций
        view_buttons = [
            ("3D Изометрия", "iso", "view_iso.svg"),
            ("Спереди", "front", "view_front.svg"),
            ("Сверху", "top", "view_top.svg"),
            ("Слева", "left", "view_left.svg"),
            ("Справа", "right", "view_right.svg"),
            ("Сзади", "back", "view_back.svg"),
        ]
        self._view_toolbar_actions: list[tuple[QAction, str]] = []
        for label, code, icon_name in view_buttons:
            btn = QAction(label, self)
            btn.triggered.connect(lambda checked, c=code: self._set_standard_view(c))
            top_tb1.addAction(btn)
            self._view_toolbar_actions.append((btn, icon_name))

        top_tb1.addSeparator()

        self.act_grid = QAction("Сетка", self)
        self.act_grid.setCheckable(True)
        self.act_grid.setChecked(True)
        self.act_grid.setToolTip(
            "Сетка только в 2D-видах (спереди/сверху/сбоку). "
            "Когда включена, перенос панели (G и стрелки) идёт по шагу сетки."
        )
        self.act_grid.triggered.connect(self._toggle_grid)
        top_tb1.addAction(self.act_grid)

        self.act_face_snap = QAction("Магнит", self)
        self.act_face_snap.setCheckable(True)
        self.act_face_snap.setChecked(True)
        self.act_face_snap.setToolTip(
            "Магнитная привязка к точкам, рёбрам и граням других деталей "
            "при перемещении (G), вставке (Ctrl+V) и растягивании торцов/углов.\n"
            "Снимите галочку, чтобы отключить (или удерживайте Ctrl для временного магнита)."
        )
        self.act_face_snap.triggered.connect(self._toggle_face_snap)
        top_tb1.addAction(self.act_face_snap)

        # Режимы отображения: каркас / X-Ray / призраки / сечение / коллизии — только иконки
        self.act_wireframe = QAction(
            render_svg_icon("view_wireframe.svg", size=18) or QIcon(), "Каркас", self
        )
        self.act_wireframe.setCheckable(True)
        self.act_wireframe.setToolTip("Каркас\nТолько рёбра деталей, без заливки")
        self.act_wireframe.triggered.connect(self._toggle_wireframe)
        top_tb1.addAction(self.act_wireframe)

        self.act_xray = QAction(
            render_svg_icon("view_xray.svg", size=18) or QIcon(), "X-Ray (скрытые серые)", self
        )
        self.act_xray.setCheckable(True)
        self.act_xray.setToolTip(
            "X-Ray (скрытые серые)\nВидимые рёбра тёмные, скрытые — светло-серые"
        )
        self.act_xray.triggered.connect(self._toggle_xray)
        top_tb1.addAction(self.act_xray)

        top_tb1.addAction(self.act_ghost_others)
        top_tb1.addAction(self.act_section)
        top_tb1.addAction(self.act_live_collisions)

        # На панели — только иконки; подпись остаётся в меню «Вид» и в tooltip
        for _act in (
            self.act_wireframe,
            self.act_xray,
            self.act_ghost_others,
            self.act_section,
            self.act_live_collisions,
        ):
            _btn = top_tb1.widgetForAction(_act)
            if _btn is not None:
                _btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
                _btn.setToolTip(_act.toolTip())

        top_tb1.addSeparator()
        top_tb1.addAction(self.act_measure)
        top_tb1.addAction(self.act_drag)
        top_tb1.addAction(self.act_mirror)
        top_tb1.addAction(self.act_array)

        self.addToolBarBreak(Qt.ToolBarArea.TopToolBarArea)

        # Верхняя панель 2: Координаты X, Y, Z и Шаг перемещения стрелками
        top_tb2 = QToolBar("Координаты и Шаг")
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, top_tb2)
        self._editor_toolbars.append(top_tb2)
        
        self.coord_edits = {}
        for coord, val in [("X", "0.0"), ("Y", "0.0"), ("Z", "0.0")]:
            top_tb2.addWidget(QLabel(f"  <b>{coord}:</b> "))
            le = QLineEdit(val)
            le.setFixedWidth(65)
            le.returnPressed.connect(self._apply_coord_boxes)
            top_tb2.addWidget(le)
            self.coord_edits[coord] = le

        top_tb2.addSeparator()
        top_tb2.addWidget(QLabel("  <b>Шаг сдвига (стрелки):</b> "))
        self.step_combo = QComboBox()
        for s in ["1 мм", "10 мм", "16 мм (Толщина ЛДСП)", "50 мм", "100 мм"]:
            self.step_combo.addItem(s)
        self.step_combo.setCurrentIndex(3) # По умолчанию 50 мм
        self.step_combo.currentTextChanged.connect(self._on_step_changed)
        top_tb2.addWidget(self.step_combo)

        top_tb2.addSeparator()
        top_tb2.addWidget(QLabel("  <b>Шаг сетки:</b> "))
        self.grid_step_combo = QComboBox()
        for s in ["1 мм", "10 мм", "16 мм", "32 мм", "50 мм", "100 мм"]:
            self.grid_step_combo.addItem(s)
        self.grid_step_combo.setCurrentIndex(4)  # 50 мм
        self.grid_step_combo.setToolTip("Шаг сетки в 2D и шаг привязки панели, когда сетка включена")
        self.grid_step_combo.currentTextChanged.connect(self._on_grid_step_changed)
        top_tb2.addWidget(self.grid_step_combo)

        top_tb2.addSeparator()
        top_tb2.addWidget(QLabel("  <b>Сечение:</b> "))
        self.section_axis_combo = QComboBox()
        self.section_axis_combo.addItem("Z (Глубина)", "Z")
        self.section_axis_combo.addItem("X (Ширина)", "X")
        self.section_axis_combo.addItem("Y (Высота)", "Y")
        self.section_axis_combo.setToolTip("Ось аппаратной плоскости сечения (GL_CLIP_DISTANCE0)")
        self.section_axis_combo.currentIndexChanged.connect(self._on_section_axis_changed)
        top_tb2.addWidget(self.section_axis_combo)

        self.section_flip_btn = QToolButton()
        self.section_flip_btn.setCheckable(True)
        self.section_flip_btn.setIconSize(QSize(16, 16))
        self.section_flip_btn.setToolTip("Инвертировать отсекаемую половину сцены")
        self.section_flip_btn.toggled.connect(self._on_section_flip_toggled)
        top_tb2.addWidget(self.section_flip_btn)

        self.section_cap_btn = QToolButton()
        self.section_cap_btn.setCheckable(True)
        self.section_cap_btn.setChecked(True)
        self.section_cap_btn.setIconSize(QSize(16, 16))
        self.section_cap_btn.setToolTip(
            "Сплошная заглушка и штриховка среза (Stencil Cap)\n"
            "Отключите для просмотра полого контура сечения"
        )
        self.section_cap_btn.toggled.connect(self._on_section_cap_toggled)
        top_tb2.addWidget(self.section_cap_btn)

        self.section_slider = QSlider(Qt.Orientation.Horizontal)
        self.section_slider.setRange(0, 100)
        self.section_slider.setValue(50)
        self.section_slider.setFixedWidth(110)
        self.section_slider.setToolTip("Глубина плоскости сечения (0..100% габарита сцены или Alt+колесо мыши)")
        self.section_slider.valueChanged.connect(self._on_section_slider_changed)
        top_tb2.addWidget(self.section_slider)

        # Левая вертикальная панель построения панелей
        left_tb = QToolBar("Инструменты построения")
        left_tb.setIconSize(QSize(32, 32))
        left_tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.addToolBar(Qt.ToolBarArea.LeftToolBarArea, left_tb)
        self._editor_toolbars.append(left_tb)

        left_tb.addAction(self.act_panel_vert)
        left_tb.addAction(self.act_panel_hor)
        left_tb.addAction(self.act_panel_front)

        left_tb.addSeparator()
        left_tb.addAction(self.act_hole)  # общий QAction, создан в _create_menu_bar
        left_tb.addAction(self.act_machining)  # общий QAction, создан в _create_menu_bar

        left_tb.addSeparator()
        self.act_dup_btn = QAction(
            render_svg_icon("tool_duplicate.svg", size=24) or QIcon(),
            "Дублировать",
            self,
        )
        self.act_dup_btn.setToolTip("Дублировать (Ctrl+D)")
        self.act_dup_btn.triggered.connect(self.duplicate_selected_panel)
        left_tb.addAction(self.act_dup_btn)

        left_tb.addAction(self.act_drag)

        left_tb.addSeparator()
        left_tb.addAction(self.act_measure)
        left_tb.addAction(self.act_clear_dims)
        left_tb.addSeparator()
        left_tb.addAction(self.act_guide)
        left_tb.addAction(self.act_guides_visible)
        left_tb.addAction(self.act_guides_clear)

        # Контекстная панель режима «Габаритная рамка помещения»
        self._room_toolbar = QToolBar("Помещение")
        self._room_toolbar.setIconSize(QSize(20, 20))
        self._room_toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self._room_toolbar)
        self._room_toolbar.addAction(self.act_room_return)
        self._room_toolbar.addAction(self.act_room_layout)
        self._room_toolbar.addSeparator()
        self._room_toolbar.addAction(self.act_room_2d)
        self._room_toolbar.addAction(self.act_room_3d)
        self._room_toolbar.addSeparator()
        self._room_toolbar.addAction(self.act_room_add_product)
        self._room_toolbar.addAction(self.act_room_edit_product)
        self._room_toolbar.addAction(self.act_room_snap_wall)
        self._room_toolbar.addAction(self.act_room_gap_check)
        vis_btn = QToolButton(self._room_toolbar)
        vis_btn.setText("Видимость")
        vis_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        vis_btn.setMenu(self._room_vis_menu)
        self._room_vis_btn = vis_btn
        self._room_vis_btn_action = self._room_toolbar.addWidget(vis_btn)
        self._refresh_ui_icons()
        self._refresh_room_toolbar_icons()
        self._room_toolbar.setVisible(False)

    def _refresh_ui_icons(self) -> None:
        """Назначает и перекрашивает тематические SVG-иконки действий главного окна."""
        c = current_theme()
        action_specs = (
            ("act_mirror", "action_mirror.svg", 16),
            ("act_array", "action_array.svg", 16),
            ("act_catalog", "action_library.svg", 16),
            ("act_clear", "action_clear.svg", 16),
            ("act_grid", "tool_grid.svg", 18),
            ("act_face_snap", "tool_magnet.svg", 18),
            ("act_wireframe", "view_wireframe.svg", 18),
            ("act_xray", "view_xray.svg", 18),
            ("act_ghost_others", "view_isolate.svg", 18),
            ("act_section", "view_section.svg", 18),
            ("act_live_collisions", "view_collisions.svg", 18),
            ("act_measure", "tool_measure.svg", 24),
            ("act_clear_dims", "tool_clear_dims.svg", 24),
            ("act_guide", "tool_guide.svg", 24),
            ("act_guides_visible", "tool_guides_visible.svg", 24),
            ("act_guides_clear", "tool_guides_clear.svg", 24),
            ("act_drag", "tool_move.svg", 24),
            ("act_dup_btn", "tool_duplicate.svg", 24),
            ("act_machining", "tool_machining.svg", 24),
            ("section_flip_btn", "section_flip.svg", 16),
            ("section_cap_btn", "section_cap.svg", 16),
        )
        for attr, icon_name, sz in action_specs:
            obj = getattr(self, attr, None)
            if obj is not None and hasattr(obj, "setIcon"):
                ico = render_svg_icon(icon_name, c.text, sz)
                if ico is not None:
                    obj.setIcon(ico)
        for btn, icon_name in getattr(self, "_view_toolbar_actions", []):
            ico = render_svg_icon(icon_name, c.text, 16)
            if ico is not None:
                btn.setIcon(ico)

    def _refresh_room_toolbar_icons(self) -> None:
        if not hasattr(self, "act_room_layout"):
            return
        self.act_room_layout.setIcon(render_room_svg_icon("room_plan.svg", size=18))
        self.act_room_2d.setIcon(render_room_svg_icon("room_2d_view.svg", size=18))
        self.act_room_3d.setIcon(render_room_svg_icon("room_3d_view.svg", size=18))
        self.act_room_add_product.setIcon(render_room_svg_icon("room_furniture.svg", size=18))
        self.act_room_dup_product.setIcon(render_room_svg_icon("room_furniture.svg", size=18))
        self.act_room_edit_product.setIcon(render_room_svg_icon("room_edit_product.svg", size=18))
        self.act_room_return.setIcon(render_room_svg_icon("room_back_to_room.svg", size=18))
        self.act_room_snap_wall.setIcon(render_room_svg_icon("room_snap_wall.svg", size=18))
        self.act_room_gap_check.setIcon(render_room_svg_icon("room_gap_check.svg", size=18))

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
        from PyQt6.QtCore import QUrl
        from PyQt6.QtGui import QDesktopServices
        from infra.logging_setup import log_file_path, setup_logging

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
        from ui.whats_new_dialog import WhatsNewDialog
        WhatsNewDialog(self).exec()

    def _show_about(self):
        from PyQt6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QPushButton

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
        if "скопировано" in low or "вставка" in low or "вставлено" in low or "буфер" in low or "копирование" in low or "точка привязки" in low:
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
        if "отрезок" in low or "отступ" in low or "точка 1" in low or "точка 2" in low or "расстояние" in low or "выбрана грань" in low:
            return "tool_measure.svg", c.accent
        if "драйвер" in low or "формула" in low:
            return "status_formula.svg", c.accent
        if "поставлено" in low or "зафиксирована" in low or "размер [" in low or "завершён" in low or "загружен" in low:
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
