"""Панель свойств выделенного объекта (панель / корпус)."""

from __future__ import annotations
from PyQt6.QtWidgets import (
    QDockWidget,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QComboBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from PyQt6.QtCore import (
    Qt,
    pyqtSignal,
)
from cad.guide_math import snap_round
from domain.joint import (
    JointRecord,
    build_joint_property_update_state,
)
from infra.logging_setup import get_logger
from models.panel import (
    Block,
    Panel,
    ParametricCabinet,
    normalize_texture_direction,
)
from ui.icon_utils import render_svg_icon
from ui.panels.assoc_panel import AssocPanelWidget
from ui.panels.auto_fastener_panel import AutoFastenerPanelWidget
from ui.panels.panel_placement_panel import PanelPlacementPanelWidget
from ui.panels.panel_modifiers_widget import PanelModifiersWidget
from ui.theme import current_theme
from ui.viewport_core.gl_textures import texture_direction_options_for_panel
from ui.panels.properties_joint_views import PropertiesJointViewsMixin, _fmt_joint_num

_log = get_logger("properties_ui")


class PropertiesDock(PropertiesJointViewsMixin, QDockWidget):
    property_changed = pyqtSignal()
    # obj, attr_name, old_val, new_val
    property_applied = pyqtSignal(object, str, object, object)
    # Сообщение об отклонённом вводе (для statusBar)
    validation_failed = pyqtSignal(str)
    # Редактирование свойства объекта помещения: (kind, uid, attr_name, new_val)
    room_property_applied = pyqtSignal(str, str, str, object)
    # Запрос открытия размещённого изделия на редактирование: product_uid
    room_edit_product_requested = pyqtSignal(str)
    # Изменение параметров или схемы стыка: (block, joint_uid, old_state, new_state)
    joint_modified = pyqtSignal(object, str, dict, dict)

    def __init__(self, parent=None, *, context=None):
        super().__init__("Свойства", parent)
        self._app_context = context
        self.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea
        )

        self.current_obj = None
        self._room_target: tuple[str, str] | None = None
        self._room_ws_ref = None
        self._single_fastener_target: tuple[object, str] | None = None
        self._joint_target: tuple[object, str] | None = None
        self._joint_fastener_target: tuple[object, str, int] | None = None
        self._joint_blocks_ref: list = []
        self._joint_record_ref: JointRecord | None = None
        self._updating = False
        self._panel_form_active = False
        self._panel_mat_combo: QComboBox | None = None
        self._panel_tex_combo: QComboBox | None = None
        self._panel_edge_combos: dict[str, QComboBox] = {}
        self._catalog_cache_key: tuple[int, int] | None = None
        self._cached_materials: list = []
        self._cached_edges: list = []

        self._stack = QStackedWidget(self)

        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Параметр", "Значение"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(self._on_item_changed)

        self.modifiers_widget = PanelModifiersWidget(self)
        self._props_page = QWidget(self)
        props_lay = QVBoxLayout(self._props_page)
        props_lay.setContentsMargins(0, 0, 0, 0)
        props_lay.setSpacing(0)
        props_lay.addWidget(self.table, 1)
        props_lay.addWidget(self.modifiers_widget, 0)

        self.assoc_panel = AssocPanelWidget(self)
        self.assoc_panel.title_changed.connect(self._on_embedded_title_changed)

        self.panel_placement_panel = PanelPlacementPanelWidget(self, context=context)
        self.auto_fastener_panel = AutoFastenerPanelWidget(self)

        self._stack.addWidget(self._props_page)
        self._stack.addWidget(self.assoc_panel)
        self._stack.addWidget(self.panel_placement_panel)
        self._stack.addWidget(self.auto_fastener_panel)

        self.setWidget(self._stack)
        self.show_object_properties(None)

    def active_mode(self) -> str:
        """Текущий режим панели свойств: ``properties`` | ``single_fastener`` | ``joint_fastener`` | ``joints`` | ``assoc`` | ``panel_placement`` | ``auto_fastener``."""
        cur = self._stack.currentWidget()
        if cur is self.assoc_panel:
            return "assoc"
        if cur is self.panel_placement_panel:
            return "panel_placement"
        if cur is self.auto_fastener_panel:
            return "auto_fastener"
        if self._single_fastener_target is not None:
            return "single_fastener"
        if self._joint_fastener_target is not None:
            return "joint_fastener"
        if self._joint_target is not None:
            return "joints"
        return "properties"

    def current_joint_ref(self) -> tuple[object | None, str]:
        """Возвращает ``(block, joint_uid)`` текущего открытого стыка или ``(None, '')``."""
        if self._joint_target is not None:
            return self._joint_target
        return None, ""

    def show_panel_placement(self, config, *, reload_materials: bool = True) -> None:
        """Показывает встроенную панель параметров постановки панели без модального окна."""
        self._room_target = None
        self._room_ws_ref = None
        self._single_fastener_target = None
        self._joint_target = None
        self._joint_fastener_target = None
        self._joint_record_ref = None
        self.panel_placement_panel.load_config(config, reload_materials=reload_materials)
        self._stack.setCurrentWidget(self.panel_placement_panel)
        self.setWindowTitle("Свойства — Постановка панели")
        if self.isVisible():
            self.raise_()

    def show_auto_fastener(self, session, *, reload_schemes: bool = False) -> None:
        """Показывает встроенную панель параметров авторасстановки крепежа."""
        self._room_target = None
        self._room_ws_ref = None
        self._single_fastener_target = None
        self._joint_target = None
        self._joint_fastener_target = None
        self._joint_record_ref = None
        self.auto_fastener_panel.sync_from_session(session, reload_schemes=reload_schemes)
        self._stack.setCurrentWidget(self.auto_fastener_panel)
        self.setWindowTitle("Свойства — Авторасстановка крепежа")
        if self.isVisible():
            self.raise_()

    def _switch_to_table_page(self, *, panel_for_modifiers: Panel | None = None) -> None:
        self._stack.setCurrentWidget(self._props_page)
        if hasattr(self, "modifiers_widget"):
            self.modifiers_widget.set_panel(panel_for_modifiers)

    def refresh_theme(self) -> None:
        if hasattr(self.assoc_panel, "refresh_theme"):
            self.assoc_panel.refresh_theme()
        if hasattr(self.panel_placement_panel, "refresh_theme"):
            self.panel_placement_panel.refresh_theme()
        if hasattr(self.auto_fastener_panel, "refresh_theme"):
            self.auto_fastener_panel.refresh_theme()
        if hasattr(self, "modifiers_widget"):
            self.modifiers_widget.refresh_theme()
        if self._joint_target is not None:
            blk, juid = self._joint_target
            self.show_joint_properties(blk, juid, self._joint_blocks_ref)

    def _on_embedded_title_changed(self, title: str) -> None:
        cur = self._stack.currentWidget()
        if cur is self.assoc_panel and title.startswith("Ассоциации"):
            self.setWindowTitle(f"Свойства — {title}")

    # ── public API ────────────────────────────────────────────

    def show_object_properties(self, obj):
        self._updating = True
        self._room_target = None
        self._room_ws_ref = None
        self._single_fastener_target = None
        self._joint_target = None
        self._joint_fastener_target = None
        self._joint_record_ref = None
        self._switch_to_table_page(panel_for_modifiers=obj if isinstance(obj, Panel) else None)
        self.setWindowTitle("Свойства")
        self.current_obj = obj

        if isinstance(obj, Panel):
            self._show_panel_properties(obj)
            self._updating = False
            return

        self._panel_form_active = False
        self.table.setRowCount(0)
        # Убираем старые виджеты-редакторы (combo и т.п.)
        self.table.clearContents()

        if isinstance(obj, ParametricCabinet):
            props = [
                ("Наименование модуля", obj.name, "name"),
                ("Ширина корпуса (X), мм", f"{float(obj.width):g}", "width"),
                ("Высота корпуса (Y), мм", f"{float(obj.height):g}", "height"),
                ("Глубина корпуса (Z), мм", f"{float(obj.depth):g}", "depth"),
                ("Толщина ЛДСП, мм", f"{float(obj.thickness):g}", "thickness"),
                ("Количество полок, шт", str(obj.shelves_count), "shelves_count"),
                ("Фасад (1 - да, 0 - нет)", "1" if obj.has_facade else "0", "has_facade"),
                ("Позиция X, мм", f"{float(obj.x):g}", "x"),
                ("Позиция Y, мм", f"{float(obj.y):g}", "y"),
                ("Позиция Z, мм", f"{float(obj.z):g}", "z"),
            ]
            self.table.setRowCount(len(props) + 1)
            for row, (label, val, attr) in enumerate(props):
                self._set_label_cell(row, label, attr)
                self._set_value_cell(row, val, editable=(attr is not None))
            asm_row = len(props)
            self._set_label_cell(asm_row, "Сборочная единица", "is_assembly")
            self.table.setCellWidget(asm_row, 1, self._make_bool_combo(obj, "is_assembly"))

        elif isinstance(obj, Block) and not getattr(obj, "is_root", False):
            is_asm = bool(getattr(obj, "is_assembly", True))
            self.table.setRowCount(5)
            self._set_label_cell(0, "Наименование блока", "name")
            self._set_value_cell(0, obj.name, editable=True)

            self._set_label_cell(1, "Сборочная единица", "is_assembly")
            self.table.setCellWidget(1, 1, self._make_bool_combo(obj, "is_assembly"))

            self._set_label_cell(2, "Позиция", "pos_num" if is_asm else None)
            self._set_value_cell(
                2,
                obj.pos_num if is_asm else "— (не сборочная)",
                editable=is_asm,
            )

            self._set_label_cell(3, "Обозначение", "code")
            self._set_value_cell(3, obj.code, editable=True)

            self._set_label_cell(4, "Элементов в блоке", None)
            self._set_value_cell(4, str(len(getattr(obj, "panels", []) or [])), editable=False)

        else:
            props = [
                ("Наименование", "Новый проект", None),
                ("Заказ", "Новый проект", None),
                ("Основной материал", "МИСТ VL 16 мм", None),
            ]
            self._fill_text_props(props)

        self._updating = False

    def _get_cached_catalog_lists(self) -> tuple[list, list, bool]:
        """Возвращает (materials, edges, changed) с кэшированием по ревизии каталога."""
        cat = self._get_catalog()
        rev = getattr(cat, "revision", None)
        cache_key = (id(cat), int(rev)) if rev is not None else None
        if cache_key is not None and self._catalog_cache_key == cache_key:
            return self._cached_materials, self._cached_edges, False
        try:
            materials = sorted(
                cat.list_materials(active_only=True),
                key=lambda m: (m.material_type, m.thickness_mm, m.name),
            )
        except Exception:
            _log.exception("Не удалось загрузить список материалов из каталога для комбобокса")
            materials = []
        try:
            edges = cat.list_edge_bands()
        except Exception:
            _log.exception("Не удалось загрузить список кромок из каталога для комбобокса")
            edges = []
        self._cached_materials = materials
        self._cached_edges = edges
        self._catalog_cache_key = cache_key
        return materials, edges, True

    def _sync_edge_combo(self, combo: QComboBox, panel: Panel, side: str, base_count: int) -> None:
        while combo.count() > base_count:
            combo.removeItem(combo.count() - 1)
        cur_id = getattr(panel, "edges", {}).get(side, "")
        idx = combo.findData(cur_id)
        if cur_id and idx < 0:
            warn_ico = render_svg_icon("status_warning.svg", current_theme().warning, 14)
            lbl = f"Не найдена в каталоге ({cur_id})"
            combo.addItem(warn_ico, lbl, cur_id) if warn_ico is not None else combo.addItem(lbl, cur_id)
            idx = combo.count() - 1
        combo.setCurrentIndex(idx if idx >= 0 else 0)

    def _show_panel_properties(self, obj: Panel) -> None:
        """Показывает свойства панели, переиспользуя таблицу и комбобоксы при переключении панелей."""
        saw_x, saw_y, saw_z = obj.get_saw_dimensions() if hasattr(obj, "get_saw_dimensions") else (obj.width, obj.height, obj.depth)
        t_mm = float(obj.material_thickness_mm()) if hasattr(obj, "material_thickness_mm") else min(obj.width, obj.height, obj.depth)
        tax = int(getattr(obj, "thickness_axis", 0)) % 3
        props = [
            ("Наименование", obj.name, "name"),
            ("Ширина (по X), мм", f"{snap_round(float(obj.width)):g}", "width" if tax != 0 else None),
            ("Высота (по Y), мм", f"{snap_round(float(obj.height)):g}", "height" if tax != 1 else None),
            ("Глубина (по Z), мм", f"{snap_round(float(obj.depth)):g}", "depth" if tax != 2 else None),
            (f"Толщина плиты (ось {('X', 'Y', 'Z')[tax]}), мм", f"{t_mm:g} — из материала", None),
            ("Пильный размер (раскрой)", f"{saw_x:.1f} × {saw_y:.1f} × {saw_z:.1f} мм", None),
            ("Координата X, мм", f"{snap_round(float(obj.x)):g}", "x"),
            ("Координата Y, мм", f"{snap_round(float(obj.y)):g}", "y"),
            ("Координата Z, мм", f"{snap_round(float(obj.z)):g}", "z"),
            ("Поворот Rx, град", str(getattr(obj, "rx", 0.0)), "rx"),
            ("Поворот Ry, град", str(getattr(obj, "ry", 0.0)), "ry"),
            ("Поворот Rz, град", str(getattr(obj, "rz", 0.0)), "rz"),
        ]
        edge_sides = (("Кромка Верх (L1)", "top"), ("Кромка Низ (L2)", "bottom"), ("Кромка Лево (W1)", "left"), ("Кромка Право (W2)", "right"))
        materials, edges, cat_changed = self._get_cached_catalog_lists()
        can_reuse = (
            self._panel_form_active
            and not cat_changed
            and self._panel_mat_combo is not None
            and self._panel_tex_combo is not None
            and self.table.cellWidget(1, 1) is self._panel_mat_combo
        )
        if can_reuse:
            self._set_value_cell(0, obj.name, editable=True)
            assert self._panel_mat_combo is not None and self._panel_tex_combo is not None
            m_idx = self._panel_mat_combo.findData(getattr(obj, "material_id", "") or "")
            self._panel_mat_combo.setCurrentIndex(m_idx if m_idx >= 0 else 0)
            self._panel_tex_combo.clear()
            for label, code in texture_direction_options_for_panel(obj):
                self._panel_tex_combo.addItem(label, code)
            t_idx = self._panel_tex_combo.findData(normalize_texture_direction(getattr(obj, "texture_direction", "auto")))
            self._panel_tex_combo.setCurrentIndex(t_idx if t_idx >= 0 else 0)
            for offset, (label, val, attr) in enumerate(props[1:], start=3):
                self._set_label_cell(offset, label, attr)
                self._set_value_cell(offset, val, editable=(attr is not None))
            for _edge_label, side in edge_sides:
                e_combo = self._panel_edge_combos.get(side)
                if e_combo is not None:
                    self._sync_edge_combo(e_combo, obj, side, len(edges) + 1)
            return

        self.table.setRowCount(0)
        self.table.clearContents()
        self.table.setRowCount(3 + (len(props) - 1) + len(edge_sides))
        self._set_label_cell(0, "Наименование", "name")
        self._set_value_cell(0, obj.name, editable=True)
        self._set_label_cell(1, "Материал", "material")
        self._panel_mat_combo = self._make_material_combo(obj, materials=materials)
        self.table.setCellWidget(1, 1, self._panel_mat_combo)
        self._set_label_cell(2, "Направление текстуры", "texture_direction")
        self._panel_tex_combo = self._make_texture_direction_combo(obj)
        self.table.setCellWidget(2, 1, self._panel_tex_combo)
        for offset, (label, val, attr) in enumerate(props[1:], start=3):
            self._set_label_cell(offset, label, attr)
            self._set_value_cell(offset, val, editable=(attr is not None))
        self._panel_edge_combos = {}
        for curr_row, (edge_label, side) in enumerate(edge_sides, start=3 + len(props) - 1):
            self._set_label_cell(curr_row, edge_label, f"edge_{side}")
            e_combo = self._make_edge_combo(obj, side, edges=edges)
            self._panel_edge_combos[side] = e_combo
            self.table.setCellWidget(curr_row, 1, e_combo)
        self._panel_form_active = True

    def show_room_object_properties(self, room_workspace, kind: str = "", uid: str = "") -> None:
        """Показывает свойства помещения, стены, проёма, препятствия или размещённого изделия."""
        self._updating = True
        self.current_obj = None
        self._single_fastener_target = None
        self._joint_target = None
        self._joint_fastener_target = None
        self._joint_record_ref = None
        self._room_ws_ref = room_workspace
        self._room_target = (kind, uid) if (kind and uid) else None
        self._switch_to_table_page(panel_for_modifiers=None)
        self.table.setRowCount(0)
        self.table.clearContents()

        if room_workspace is None:
            self.setWindowTitle("Свойства")
            self._updating = False
            return

        rf = room_workspace.room_frame
        if kind == "wall" and uid:
            wall = rf.get_wall(uid)
            if wall is not None:
                info = rf.wall_geometry(wall)
                ang = info.interior_angle_start_deg
                self.setWindowTitle(f"Свойства — {wall.name}")
                props = [
                    ("Наименование стены", wall.name, "name"),
                    ("Длина стены, мм", f"{info.length_mm:.1f}", "length_mm"),
                    ("Угол в начале стены, °", f"{ang:.1f}", "start_angle_deg"),
                    ("Толщина, мм", f"{wall.thickness_mm:.1f}", "thickness_mm"),
                    ("Высота, мм", f"{wall.height_mm:.1f}", "height_mm"),
                    ("Точек замера неровности", str(len(wall.deviation_stations)), None),
                    ("Проёмов на стене", str(len(wall.openings)), None),
                ]
                self.table.setRowCount(len(props) + 1)
                for r, (lbl, val, attr) in enumerate(props):
                    self._set_label_cell(r, lbl, attr)
                    self._set_value_cell(r, val, editable=(attr is not None))
                v_row = len(props)
                self._set_label_cell(v_row, "Видимость стены", "visible")
                self.table.setCellWidget(
                    v_row, 1, self._make_room_bool_combo("wall", wall.uid, "visible", wall.visible)
                )
                self._updating = False
                return

        if kind == "opening" and uid:
            pair = rf.get_opening(uid)
            found_op = pair[1] if pair is not None else None
            if found_op is not None:
                self.setWindowTitle(f"Свойства — {found_op.name}")
                props = [
                    ("Наименование", found_op.name, "name"),
                    ("Отступ вдоль стены, мм", f"{found_op.offset_s_mm:.1f}", "offset_s_mm"),
                    ("Ширина проёма, мм", f"{found_op.width_mm:.1f}", "width_mm"),
                    ("Высота проёма, мм", f"{found_op.height_mm:.1f}", "height_mm"),
                    ("Высота подоконника, мм", f"{found_op.sill_height_mm:.1f}", "sill_height_mm"),
                    ("Угол открывания, °", f"{found_op.swing_angle_deg:.1f}", "swing_angle_deg"),
                ]
                self._fill_text_props(props)
                self._updating = False
                return

        if kind == "obstacle" and uid:
            obs = rf.get_obstacle(uid)
            if obs is not None:
                self.setWindowTitle(f"Свойства — {obs.name}")
                props = [
                    ("Наименование", obs.name, "name"),
                    ("Координата X, мм", f"{obs.x:.1f}", "x"),
                    ("Координата Y, мм", f"{obs.y:.1f}", "y"),
                    ("Координата Z, мм", f"{obs.z:.1f}", "z"),
                    ("Ширина (X), мм", f"{obs.width:.1f}", "width"),
                    ("Высота (Y), мм", f"{obs.height:.1f}", "height"),
                    ("Глубина (Z), мм", f"{obs.depth:.1f}", "depth"),
                    ("Поворот вокруг Y, °", f"{obs.rotation_y_deg:.1f}", "rotation_y_deg"),
                    ("Зона обслуживания, мм", f"{obs.clearance_mm:.1f}", "clearance_mm"),
                ]
                self._fill_text_props(props)
                self._updating = False
                return

        if kind == "product" and uid:
            prod = room_workspace.get_product(uid)
            if prod is not None:
                bf = prod.bounding_frame
                p_count = prod.panel_count()
                self.setWindowTitle(f"Свойства — {prod.name}")
                props = [
                    ("Наименование изделия", prod.name, "name"),
                    ("Номер заказа", prod.order_number, "order_number"),
                    ("Позиция X, мм", f"{prod.x:.1f}", "x"),
                    ("Позиция Y, мм", f"{prod.y:.1f}", "y"),
                    ("Позиция Z, мм", f"{prod.z:.1f}", "z"),
                    ("Поворот вокруг Y, °", f"{prod.rotation_y_deg:.1f}", "rotation_y_deg"),
                    ("Монтажный отступ от стены, мм", f"{prod.wall_offset_mm:.1f}", "wall_offset_mm"),
                    ("Габаритная рамка, мм", f"{bf.width:.0f} × {bf.height:.0f} × {bf.depth:.0f}", None),
                    ("Панелей в изделии", str(p_count), None),
                ]
                self.table.setRowCount(len(props) + 1)
                for r, (lbl, val, attr) in enumerate(props):
                    self._set_label_cell(r, lbl, attr)
                    self._set_value_cell(r, val, editable=(attr is not None))
                btn_row = len(props)
                self._set_label_cell(btn_row, "Редактор изделия", None)
                edit_btn = QPushButton("Редактировать изделие")
                edit_btn.clicked.connect(
                    lambda _checked=False, p_uid=prod.uid: self.room_edit_product_requested.emit(p_uid)
                )
                self.table.setCellWidget(btn_row, 1, edit_btn)
                self._updating = False
                return

        # Общая сводка помещения
        self.setWindowTitle("Свойства — Помещение")
        openings_cnt = sum(len(w.openings) for w in rf.walls)
        props = [
            ("Стен в контуре", str(len(rf.walls)), None),
            ("Площадь пола, м²", f"{rf.floor_area_m2():.2f}", None),
            ("Высота потолка, мм", f"{rf.ceiling_height_mm:.0f}", None),
            ("Проёмов", str(openings_cnt), None),
            ("Препятствий", str(len(rf.obstacles)), None),
            ("Размещённых изделий", str(len(room_workspace.products)), None),
        ]
        self._fill_text_props(props)
        self._updating = False

    def _make_room_bool_combo(
        self, kind: str, uid: str, attr_name: str, current: bool
    ) -> QComboBox:
        combo = QComboBox()
        combo.addItem("Да", True)
        combo.addItem("Нет", False)
        combo.setCurrentIndex(0 if current else 1)
        combo.currentIndexChanged.connect(
            lambda _idx, k=kind, u=uid, a=attr_name, c=combo: self._on_room_bool_combo_changed(
                k, u, a, c
            )
        )
        return combo

    def _on_room_bool_combo_changed(
        self, kind: str, uid: str, attr_name: str, combo: QComboBox
    ) -> None:
        if self._updating:
            return
        self.room_property_applied.emit(kind, uid, attr_name, bool(combo.currentData()))

    # ── helpers ───────────────────────────────────────────────

    def _fill_text_props(self, props: list) -> None:
        self.table.setRowCount(len(props))
        for row, (label, val, attr) in enumerate(props):
            self._set_label_cell(row, label, attr)
            self._set_value_cell(row, val, editable=(attr is not None))

    def _set_label_cell(self, row: int, label: str, attr) -> None:
        lbl_item = QTableWidgetItem(label)
        lbl_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        lbl_item.setData(Qt.ItemDataRole.UserRole, attr)
        self.table.setItem(row, 0, lbl_item)

    def _set_value_cell(self, row: int, val: str, *, editable: bool) -> None:
        val_item = QTableWidgetItem(str(val) if val is not None else "")
        if not editable:
            val_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        self.table.setItem(row, 1, val_item)

    def _make_bool_combo(self, obj, attr_name: str) -> QComboBox:
        combo = QComboBox()
        combo.addItem("Да", True)
        combo.addItem("Нет", False)
        cur = bool(getattr(obj, attr_name, True))
        combo.setCurrentIndex(0 if cur else 1)
        combo.currentIndexChanged.connect(
            lambda _idx, a=attr_name, c=combo: self._on_bool_combo_changed(a, c)
        )
        return combo

    def _on_bool_combo_changed(self, attr_name: str, combo: QComboBox) -> None:
        if self._updating or self.current_obj is None:
            return
        new_val = bool(combo.currentData())
        old_val = bool(getattr(self.current_obj, attr_name, True))
        if new_val == old_val:
            return
        self.property_applied.emit(self.current_obj, attr_name, old_val, new_val)
        self.property_changed.emit()

    def _get_catalog(self):
        ctx = getattr(self, "_app_context", None)
        if ctx is not None:
            return ctx.catalog
        from infra.catalog import CatalogService
        return CatalogService.instance()

    def _make_material_combo(self, panel: Panel, *, materials: list | None = None) -> QComboBox:
        """QComboBox со списком материалов из каталога."""
        combo = QComboBox()
        combo.setEditable(False)
        combo.setMaxVisibleItems(16)
        combo.setStyleSheet("QComboBox { padding: 2px 6px; }")

        current_id = getattr(panel, "material_id", "") or ""
        if materials is None:
            materials, _edges, _changed = self._get_cached_catalog_lists()

        selected_idx = 0
        for i, m in enumerate(materials):
            # «ЛДСП · МИСТ VL 16 мм»
            type_label = {
                "ldsp": "ЛДСП",
                "mdf": "МДФ",
                "hdf": "ХДФ",
                "plywood": "Фанера",
                "solid": "Массив",
            }.get(m.material_type, m.material_type.upper())
            label = f"{type_label} · {m.display_name}"
            combo.addItem(label, m.id)  # userData = material_id
            if m.id == current_id:
                selected_idx = i

        if materials:
            combo.setCurrentIndex(selected_idx)
        else:
            # Каталог пуст / недоступен — показываем текущее имя
            combo.addItem(panel.material or "—", current_id or "")
            combo.setCurrentIndex(0)

        combo.currentIndexChanged.connect(self._on_material_combo_changed)
        return combo

    def _on_material_combo_changed(self, index: int) -> None:
        if self._updating or not isinstance(self.current_obj, Panel):
            return
        combo = self.sender()
        if not isinstance(combo, QComboBox) or index < 0:
            return

        new_id = combo.currentData()
        if not new_id:
            return

        old_id = getattr(self.current_obj, "material_id", None)
        if new_id == old_id:
            return

        # Передаём material_id как new_val — EditPropertyCommand умеет резолвить и id, и имя
        old_display = self.current_obj.material
        self.property_applied.emit(self.current_obj, "material", old_display, new_id)
        self.property_changed.emit()

    def _make_texture_direction_combo(self, panel: Panel) -> QComboBox:
        combo = QComboBox()
        cur_dir = normalize_texture_direction(getattr(panel, "texture_direction", "auto"))
        selected_idx = 0
        for idx, (label, code) in enumerate(texture_direction_options_for_panel(panel)):
            combo.addItem(label, code)
            if code == cur_dir:
                selected_idx = idx
        combo.setCurrentIndex(selected_idx)
        combo.currentIndexChanged.connect(
            lambda _idx, c=combo: self._on_texture_direction_combo_changed(c)
        )
        return combo

    def _on_texture_direction_combo_changed(self, combo: QComboBox) -> None:
        if self._updating or not isinstance(self.current_obj, Panel):
            return
        new_dir = normalize_texture_direction(str(combo.currentData() or "auto"))
        old_dir = normalize_texture_direction(getattr(self.current_obj, "texture_direction", "auto"))
        if new_dir == old_dir:
            return
        self.property_applied.emit(self.current_obj, "texture_direction", old_dir, new_dir)
        self.property_changed.emit()

    def _make_edge_combo(self, panel: Panel, side: str, *, edges: list | None = None) -> QComboBox:
        combo = QComboBox()
        combo.addItem("— (Без кромки)", "")

        if edges is None:
            _mats, edges, _changed = self._get_cached_catalog_lists()

        current_edge_id = getattr(panel, "edges", {}).get(side, "")
        selected_idx = 0

        for i, eb in enumerate(edges):
            label = f"{eb.display_name} ({eb.thickness_mm:g} мм)"
            combo.addItem(label, eb.id)
            if eb.id == current_edge_id:
                selected_idx = i + 1

        if current_edge_id and selected_idx == 0:
            warn_ico = render_svg_icon("status_warning.svg", current_theme().warning, 14)
            if warn_ico is not None:
                combo.addItem(warn_ico, f"Не найдена в каталоге ({current_edge_id})", current_edge_id)
            else:
                combo.addItem(f"Не найдена в каталоге ({current_edge_id})", current_edge_id)
            selected_idx = combo.count() - 1

        combo.setCurrentIndex(selected_idx)
        combo.currentIndexChanged.connect(lambda idx, s=side, c=combo: self._on_edge_combo_changed(s, c))
        return combo

    def _on_edge_combo_changed(self, side: str, combo: QComboBox) -> None:
        if self._updating or not isinstance(self.current_obj, Panel):
            return
        new_edge_id = combo.currentData() or ""
        old_edge_id = getattr(self.current_obj, "edges", {}).get(side, "")
        if new_edge_id == old_edge_id:
            return

        self.current_obj.set_edge(side, new_edge_id)
        self.property_applied.emit(self.current_obj, f"edge_{side}", old_edge_id, new_edge_id)
        self.property_changed.emit()
        self.show_object_properties(self.current_obj)

    # ── text cell editing ─────────────────────────────────────

    # Габариты / толщина: конечные положительные мм
    _SIZE_ATTRS = frozenset({"width", "height", "depth", "thickness"})
    _SIZE_MIN = 1.0
    _SIZE_MAX = 10000.0
    # Координаты: конечные, разумный диапазон цеха
    _COORD_ATTRS = frozenset({"x", "y", "z"})
    _COORD_MIN = -50000.0
    _COORD_MAX = 50000.0
    # Углы поворота, градусы
    _ANGLE_ATTRS = frozenset({"rx", "ry", "rz"})
    _ANGLE_MIN = -360.0
    _ANGLE_MAX = 360.0

    @staticmethod
    def _parse_finite_float(
        text: str,
        *,
        current_value: float | None = None,
        obj: object = None,
    ) -> float:
        """Вычисляет число или арифметическую формулу (`600 - 32`, `720 / 3`, `w - 32`, `+= 16`) без nan/inf."""
        from domain.formula import context_vars_from_object, eval_math_expression

        env = context_vars_from_object(obj, current_value=current_value)
        return eval_math_expression(text, current_value=current_value, variables=env)

    def _validate_numeric_attr(self, attr_name: str, raw: str):
        """Возвращает (ok, value_or_None). ok=False → откатить ячейку."""
        cur_raw = getattr(self.current_obj, attr_name, None) if self.current_obj is not None else None
        cur_float = float(cur_raw) if isinstance(cur_raw, (int, float)) and not isinstance(cur_raw, bool) else None
        try:
            if attr_name in self._SIZE_ATTRS:
                v = snap_round(self._parse_finite_float(raw, current_value=cur_float, obj=self.current_obj))
                if v < self._SIZE_MIN or v > self._SIZE_MAX:
                    return False, None
                return True, v
            if attr_name in self._COORD_ATTRS:
                v = snap_round(self._parse_finite_float(raw, current_value=cur_float, obj=self.current_obj))
                if v < self._COORD_MIN or v > self._COORD_MAX:
                    return False, None
                return True, v
            if attr_name in self._ANGLE_ATTRS:
                v = self._parse_finite_float(raw, current_value=cur_float, obj=self.current_obj)
                if v < self._ANGLE_MIN or v > self._ANGLE_MAX:
                    return False, None
                return True, v
            if attr_name == "shelves_count":
                v = self._parse_finite_float(raw, current_value=cur_float, obj=self.current_obj)
                n = int(round(v))
                if n < 0 or n > 50:
                    return False, None
                return True, n
            if attr_name == "has_facade":
                return True, raw.strip().lower() in ("1", "да", "true", "+", "yes", "y")
        except (ValueError, TypeError, OverflowError):
            return False, None
        return True, raw  # строки (name и т.п.)

    def _revert_item(self, item: QTableWidgetItem, attr_name: str) -> None:
        self._updating = True
        try:
            cur = getattr(self.current_obj, attr_name, "")
            if attr_name == "has_facade":
                item.setText("1" if cur else "0")
            elif isinstance(cur, float):
                item.setText(f"{cur:g}")
            else:
                item.setText(str(cur))
        except Exception:
            _log.exception("Не удалось откатить значение ячейки %s в таблице свойств", attr_name)
        self._updating = False

    def _on_item_changed(self, item: QTableWidgetItem):
        if self._updating or item.column() != 1:
            return

        if self._joint_target is not None and self._joint_record_ref is not None:
            lbl_item = self.table.item(item.row(), 0)
            attr_name = lbl_item.data(Qt.ItemDataRole.UserRole) if lbl_item is not None else None
            if attr_name not in ("joint_edge_offset_mm", "joint_step_multiple_mm", "joint_aux_offset_mm"):
                return
            owner_blk, j_uid = self._joint_target
            rec = self._joint_record_ref
            raw_text = item.text().strip()
            try:
                val = self._parse_finite_float(raw_text)
            except (ValueError, TypeError, OverflowError):
                self.validation_failed.emit(f"Недопустимое числовое значение «{raw_text}»")
                self.show_joint_properties(owner_blk, j_uid, self._joint_blocks_ref)
                return

            if attr_name == "joint_aux_offset_mm":
                if val < 1.0 or val > 500.0:
                    self.validation_failed.emit("Смещение дополнительной фурнитуры должно быть от 1 до 500 мм")
                    self.show_joint_properties(owner_blk, j_uid, self._joint_blocks_ref)
                    return
                new_state = build_joint_property_update_state(rec, aux_offset_mm=float(val))
            elif attr_name == "joint_step_multiple_mm":
                if val < 0.0 or val > 2000.0:
                    self.validation_failed.emit("Кратность шага основной фурнитуры должна быть от 0 до 2000 мм")
                    self.show_joint_properties(owner_blk, j_uid, self._joint_blocks_ref)
                    return
                new_state = build_joint_property_update_state(rec, step_multiple_mm=float(val))
            else:
                if val < 0.0 or val > 2000.0:
                    self.validation_failed.emit("Минимальный отступ от краёв должен быть от 0 до 2000 мм")
                    self.show_joint_properties(owner_blk, j_uid, self._joint_blocks_ref)
                    return
                new_state = build_joint_property_update_state(rec, edge_offset_mm=float(val))

            old_state = rec.to_dict()
            self.joint_modified.emit(owner_blk, j_uid, old_state, new_state)
            return

        if self._room_target is not None:
            attr_name = self.table.item(item.row(), 0).data(Qt.ItemDataRole.UserRole)
            if not attr_name:
                return
            kind, uid = self._room_target
            raw_text = item.text().strip()
            str_attrs = {"name", "order_number"}
            if attr_name in str_attrs:
                self.room_property_applied.emit(kind, uid, str(attr_name), raw_text)
                return
            try:
                val = self._parse_finite_float(raw_text)
            except (ValueError, TypeError, OverflowError):
                self.validation_failed.emit(f"Недопустимое числовое значение «{raw_text}»")
                if self._room_ws_ref is not None:
                    self.show_room_object_properties(self._room_ws_ref, kind, uid)
                return
            self.room_property_applied.emit(kind, uid, str(attr_name), float(val))
            return

        if self.current_obj is None:
            return

        attr_name = self.table.item(item.row(), 0).data(Qt.ItemDataRole.UserRole)
        if not attr_name or attr_name == "material" or str(attr_name).startswith("edge_"):
            return

        old_val = getattr(self.current_obj, attr_name, None)
        raw_input = item.text().strip()
        new_val_str = raw_input
        if not new_val_str and attr_name in (
            self._SIZE_ATTRS | self._COORD_ATTRS | self._ANGLE_ATTRS | {"shelves_count"}
        ):
            self._revert_item(item, attr_name)
            return

        ok, new_val = self._validate_numeric_attr(attr_name, new_val_str)
        if not ok:
            self._revert_item(item, attr_name)
            self.validation_failed.emit(f"Недопустимое значение или формула «{raw_input}» для «{attr_name}»")
            return

        is_num_attr = attr_name in (
            self._SIZE_ATTRS | self._COORD_ATTRS | self._ANGLE_ATTRS | {"shelves_count"}
        )
        if not is_num_attr and attr_name != "has_facade":
            new_val = item.text()  # имя и прочий текст — как ввели

        # Персистентный driver: формула с переменными; «+=» — разово, голое число снимает driver
        self._pending_driver_expr = None
        if is_num_attr:
            from domain.drivers import should_persist_formula
            from domain.formula import is_formula_text

            if should_persist_formula(raw_input):
                self._pending_driver_expr = raw_input
            elif attr_name in ("width", "height", "depth", "x", "y", "z"):
                # явное число / разовое += → снять driver
                self._pending_driver_expr = ""

            if is_formula_text(raw_input):
                self._updating = True
                try:
                    item.setText(f"{new_val:g}" if isinstance(new_val, float) else str(new_val))
                finally:
                    self._updating = False
                prefix = "Драйвер" if self._pending_driver_expr else "Формула"
                self.validation_failed.emit(f"{prefix} [{attr_name}]: {raw_input} = {new_val:g}")

        if old_val == new_val and self._pending_driver_expr is None:
            return

        # Корпус: геометрические/технологические минимумы (план §1.3)
        if isinstance(self.current_obj, ParametricCabinet) and attr_name in (
            "width", "height", "depth", "thickness", "shelves_count"
        ):
            from domain.validation import validate_cabinet_params, cabinet_params_from_obj
            params = cabinet_params_from_obj(self.current_obj, {attr_name: new_val})
            errs = validate_cabinet_params(**params)
            if errs:
                self._revert_item(item, attr_name)
                self.validation_failed.emit(errs[0])
                return

        self.property_applied.emit(self.current_obj, attr_name, old_val, new_val)
        self.property_changed.emit()


__all__ = ["PropertiesDock", "_fmt_joint_num"]
