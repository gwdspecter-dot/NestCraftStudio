"""Построение главного меню и панелей инструментов главного окна."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QAction, QIcon, QKeySequence
from PyQt6.QtWidgets import (
    QComboBox,
    QLabel,
    QLineEdit,
    QSlider,
    QToolBar,
    QToolButton,
)
from ui.icon_utils import render_svg_icon
from ui.main_window_core.params_menu import build_params_menu, register_and_apply_shortcuts
from ui.main_window_core.status_docks import MainWindowStatusDocksMixin
from ui.room_layout_dialog import render_room_svg_icon
from ui.theme import current_theme

_ICONS_DIR = Path(__file__).resolve().parent.parent / "icons"


class MainWindowMenusToolbarsMixin(MainWindowStatusDocksMixin):
    """Построение главного меню и панелей инструментов (наследует доки и строку состояния)."""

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
        self.act_next_tab = QAction("Следующая вкладка", self)
        self.act_next_tab.setShortcut(QKeySequence("Ctrl+Tab"))
        self.act_next_tab.triggered.connect(self.workspace.next_tab)
        file_menu.addAction(self.act_next_tab)
        self.act_prev_tab = QAction("Предыдущая вкладка", self)
        self.act_prev_tab.setShortcut(QKeySequence("Ctrl+Shift+Tab"))
        self.act_prev_tab.triggered.connect(self.workspace.prev_tab)
        file_menu.addAction(self.act_prev_tab)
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

        self.act_stretch = QAction(
            render_svg_icon("tool_stretch.svg", size=24) or QIcon(),
            "Резиновая нить (Stretch)",
            self,
        )
        self.act_stretch.setCheckable(True)
        self.act_stretch.setShortcut(QKeySequence("S"))
        self.act_stretch.setToolTip(
            "Резиновая нить (Stretch) (S)\n"
            "Выделите рамкой часть изделия и сдвиньте: пересечённые панели растянутся, "
            "а попавшие целиком — перенесутся вместе со стыками и присадкой"
        )
        self.act_stretch.triggered.connect(self.toggle_stretch_tool)
        edit_menu.addAction(self.act_stretch)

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
        self.act_drawing = QAction(
            render_svg_icon("view_drawing.svg", size=18) or QIcon(),
            "Чертёж (Ч/Б контур)",
            self,
        )
        self.act_drawing.setCheckable(True)
        self.act_drawing.setToolTip(
            "Чертёж (Ч/Б контур)\n"
            "Белая матовая заливка без теней и чёткие чёрные рёбра"
        )
        self.act_drawing.triggered.connect(self._toggle_drawing)
        view_menu.addAction(self.act_drawing)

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

        self.act_hide_selected = QAction("Скрыть выделенное", self)
        self.act_hide_selected.setToolTip("Скрыть выделенные детали в 3D-вьюпорте")
        self.act_hide_selected.triggered.connect(self._hide_selected_panels_action)
        view_menu.addAction(self.act_hide_selected)

        self.act_hide_unselected = QAction("Скрыть невыделенное", self)
        self.act_hide_unselected.setToolTip("Скрыть все детали, кроме выделенных")
        self.act_hide_unselected.triggered.connect(self._hide_unselected_panels_action)
        view_menu.addAction(self.act_hide_unselected)

        self.act_show_all_hidden = QAction("Показать все скрытые (Alt+H)", self)
        self.act_show_all_hidden.setShortcut(QKeySequence("Alt+H"))
        self.act_show_all_hidden.setToolTip("Восстановить видимость всех скрытых деталей (Alt+H)")
        self.act_show_all_hidden.triggered.connect(self._show_all_hidden_panels_action)
        view_menu.addAction(self.act_show_all_hidden)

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

        self.act_auto_fastener = QAction(
            render_svg_icon("tool_auto_fastener.svg", size=24) or QIcon(),
            "Авторасстановка крепежа",
            self,
        )
        self.act_auto_fastener.setCheckable(True)
        self.act_auto_fastener.setVisible(False)
        self.act_auto_fastener.setToolTip(
            "Авторасстановка крепежа по всем свободным стыкам выделенных панелей"
        )
        self.act_auto_fastener.triggered.connect(self.toggle_auto_fastener_mode)
        tools_menu.addAction(self.act_auto_fastener)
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
        product_menu.addSeparator()

        docs_menu = product_menu.addMenu("Спецификации и чертежи")
        self.act_docs_center = QAction(
            render_svg_icon("docs_center.svg", size=24) or QIcon(),
            "Центр спецификаций и чертежей…",
            self,
        )
        self.act_docs_center.setToolTip("Центр спецификаций и сборочных чертежей (PDF, Excel, CSV)")
        self.act_docs_center.triggered.connect(self.open_docs_center)
        docs_menu.addAction(self.act_docs_center)

        self.act_docs_parts = QAction(
            render_svg_icon("docs_parts.svg", size=24) or QIcon(),
            "Спецификация деталей (ОТК)…",
            self,
        )
        self.act_docs_parts.setToolTip("Быстрый предпросмотр и экспорт спецификации деталей (ОТК)")
        self.act_docs_parts.triggered.connect(self.open_docs_quick_parts)
        docs_menu.addAction(self.act_docs_parts)

        self.act_docs_assembly = QAction(
            render_svg_icon("docs_assembly.svg", size=24) or QIcon(),
            "Сборочные чертежи…",
            self,
        )
        self.act_docs_assembly.setToolTip("Быстрый предпросмотр и экспорт сборочных чертежей (PDF)")
        self.act_docs_assembly.triggered.connect(self.open_docs_quick_assembly)
        docs_menu.addAction(self.act_docs_assembly)

        self.act_docs_settings = QAction(
            render_svg_icon("docs_settings.svg", size=24) or QIcon(),
            "Настройки профилей документации…",
            self,
        )
        self.act_docs_settings.setToolTip("Профили настроек, штамп, форматы листов и запасы")
        self.act_docs_settings.triggered.connect(self.open_docs_profile_settings)
        docs_menu.addAction(self.act_docs_settings)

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
        register_and_apply_shortcuts(self, {"file.new": self.act_create_model, "file.open": act_open, "file.close_tab": self.act_close_tab, "file.next_tab": self.act_next_tab, "file.prev_tab": self.act_prev_tab, "file.save": act_save, "file.save_as": act_save_as, "edit.undo": act_undo, "edit.redo": act_redo, "edit.copy": self.act_copy, "edit.paste": self.act_paste, "edit.duplicate": act_dup, "edit.mirror": self.act_mirror, "edit.array": self.act_array, "edit.delete": act_del, "edit.drag_move": self.act_drag, "edit.stretch": self.act_stretch, "view.fit": self.act_fit_view, "view.isolate": self.act_ghost_others, "view.show_all_hidden": self.act_show_all_hidden, "view.section": self.act_section, "view.collisions": self.act_live_collisions, "tools.measure": self.act_measure, "tools.guide": self.act_guide, "tools.fastener": self.act_hole, "tools.assoc_hole": act_assoc, "tools.machining": self.act_machining, "tools.catalog": self.act_catalog})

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
        top_tb1.addAction(self.act_drawing)

        top_tb1.addAction(self.act_ghost_others)
        top_tb1.addAction(self.act_section)
        top_tb1.addAction(self.act_live_collisions)

        # На панели — только иконки; подпись остаётся в меню «Вид» и в tooltip
        for _act in (
            self.act_wireframe,
            self.act_xray,
            self.act_drawing,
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
        left_tb.addAction(self.act_auto_fastener)  # появляется при выделении 1+ панелей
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
        left_tb.addAction(self.act_stretch)

        left_tb.addSeparator()
        left_tb.addAction(self.act_measure)
        left_tb.addAction(self.act_clear_dims)
        left_tb.addSeparator()
        left_tb.addAction(self.act_guide)
        left_tb.addAction(self.act_guides_visible)
        left_tb.addAction(self.act_guides_clear)

        # Правая вертикальная панель спецификаций и чертежей (зеркальная левой)
        right_tb = QToolBar("Спецификации и чертежи")
        right_tb.setIconSize(QSize(32, 32))
        right_tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.addToolBar(Qt.ToolBarArea.RightToolBarArea, right_tb)
        self._editor_toolbars.append(right_tb)
        self._docs_toolbar = right_tb

        right_tb.addAction(self.act_docs_center)
        right_tb.addSeparator()
        right_tb.addAction(self.act_docs_parts)
        right_tb.addAction(self.act_docs_assembly)
        right_tb.addSeparator()
        right_tb.addAction(self.act_docs_settings)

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
            ("act_drawing", "view_drawing.svg", 18),
            ("act_ghost_others", "view_isolate.svg", 18),
            ("act_section", "view_section.svg", 18),
            ("act_live_collisions", "view_collisions.svg", 18),
            ("act_measure", "tool_measure.svg", 24),
            ("act_clear_dims", "tool_clear_dims.svg", 24),
            ("act_guide", "tool_guide.svg", 24),
            ("act_guides_visible", "tool_guides_visible.svg", 24),
            ("act_guides_clear", "tool_guides_clear.svg", 24),
            ("act_drag", "tool_move.svg", 24),
            ("act_stretch", "tool_stretch.svg", 24),
            ("act_dup_btn", "tool_duplicate.svg", 24),
            ("act_auto_fastener", "tool_auto_fastener.svg", 24),
            ("act_machining", "tool_machining.svg", 24),
            ("act_docs_center", "docs_center.svg", 24),
            ("act_docs_parts", "docs_parts.svg", 24),
            ("act_docs_assembly", "docs_assembly.svg", 24),
            ("act_docs_settings", "docs_settings.svg", 24),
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
