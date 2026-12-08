"""Построение вкладок и синхронизация представлений окна планировки помещения."""

from __future__ import annotations
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from models.room_frame import (
    DEFAULT_ROOM_DEPTH_MM,
    DEFAULT_ROOM_HEIGHT_MM,
    DEFAULT_ROOM_WIDTH_MM,
    DEFAULT_WALL_THICKNESS_MM,
    MAX_WALL_DEVIATION_MM,
    MAX_WALL_HEIGHT_MM,
    MAX_WALL_LENGTH_MM,
    MAX_WALL_THICKNESS_MM,
    MIN_WALL_HEIGHT_MM,
    MIN_WALL_LENGTH_MM,
    MIN_WALL_THICKNESS_MM,
    OBSTACLE_KIND_LABELS,
    OBSTACLE_KINDS,
    OPENING_KIND_LABELS,
    OPENING_KINDS,
    SWING_DIRECTION_LABELS,
    SWING_DIRECTIONS,
)
from ui.theme import current_theme
from ui.room_plan_canvas import _make_spin, render_room_svg_icon


class RoomLayoutTabsMixin:
    """Миксин построения вкладок, темы, Undo/Redo и синхронизации для RoomLayoutDialog."""

    @staticmethod
    def _bind_enter_apply(widget, callback) -> None:
        """Привязывает применение значения по нажатию Enter в поле ввода (без кнопки «Применить»)."""
        if hasattr(widget, "lineEdit") and callable(widget.lineEdit):
            le = widget.lineEdit()
            if le is not None:
                le.returnPressed.connect(callback)
        elif hasattr(widget, "returnPressed"):
            widget.returnPressed.connect(callback)

    # ── Вкладки инспектора ────────────────────────────────────

    def _build_walls_tab(self) -> QWidget:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)

        # Базовое прямоугольное помещение
        rect_hdr = QLabel("Быстрое построение прямоугольника", w)
        self._lbl_rect_hdr = rect_hdr
        lay.addWidget(rect_hdr)

        rect_row = QHBoxLayout()
        self.rect_w_spin = _make_spin(DEFAULT_ROOM_WIDTH_MM, MIN_WALL_LENGTH_MM, MAX_WALL_LENGTH_MM, step=100.0)
        self.rect_d_spin = _make_spin(DEFAULT_ROOM_DEPTH_MM, MIN_WALL_LENGTH_MM, MAX_WALL_LENGTH_MM, step=100.0)
        self.rect_h_spin = _make_spin(self._room.ceiling_height_mm, MIN_WALL_HEIGHT_MM, MAX_WALL_HEIGHT_MM, step=50.0)
        for sp in (self.rect_w_spin, self.rect_d_spin, self.rect_h_spin):
            self._bind_enter_apply(sp, self._on_create_rect)
        rect_row.addWidget(QLabel("Ш:"))
        rect_row.addWidget(self.rect_w_spin)
        rect_row.addWidget(QLabel("Г:"))
        rect_row.addWidget(self.rect_d_spin)
        rect_row.addWidget(QLabel("В:"))
        rect_row.addWidget(self.rect_h_spin)
        lay.addLayout(rect_row)

        btn_rect = QPushButton("Создать прямоугольный контур", w)
        btn_rect.clicked.connect(self._on_create_rect)
        lay.addWidget(btn_rect)

        # Список стен
        self.walls_list = QListWidget(w)
        self.walls_list.setMaximumHeight(115)
        self.walls_list.currentRowChanged.connect(self._on_wall_list_row_changed)
        lay.addWidget(self.walls_list)

        # Параметры выбранной стены (применение по Enter)
        form = QFormLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(6)
        self.wall_name_edit = QLineEdit(w)
        self.wall_len_spin = _make_spin(3000.0, MIN_WALL_LENGTH_MM, MAX_WALL_LENGTH_MM, step=10.0)
        self.wall_thick_spin = _make_spin(DEFAULT_WALL_THICKNESS_MM, MIN_WALL_THICKNESS_MM, MAX_WALL_THICKNESS_MM, step=10.0)
        self.wall_height_spin = _make_spin(DEFAULT_ROOM_HEIGHT_MM, MIN_WALL_HEIGHT_MM, MAX_WALL_HEIGHT_MM, step=50.0)
        self.wall_visible_cb = QCheckBox("Отображать стену в 3D", w)
        self.wall_visible_cb.setChecked(True)

        self._bind_enter_apply(self.wall_name_edit, self._on_apply_wall)
        for sp in (self.wall_len_spin, self.wall_thick_spin, self.wall_height_spin):
            self._bind_enter_apply(sp, self._on_apply_wall)
        self.wall_visible_cb.toggled.connect(self._on_wall_visible_toggled)

        form.addRow("Название:", self.wall_name_edit)
        form.addRow("Длина стены:", self.wall_len_spin)
        form.addRow("Толщина стены:", self.wall_thick_spin)
        form.addRow("Высота стены:", self.wall_height_spin)
        form.addRow("", self.wall_visible_cb)
        lay.addLayout(form)

        # Выбранный угол контура (клик по точке угла на плане + ввод градусов по Enter)
        self._lbl_corner_hdr = QLabel("Выбранный угол контура", w)
        lay.addWidget(self._lbl_corner_hdr)
        corner_form = QFormLayout()
        corner_form.setHorizontalSpacing(10)
        corner_form.setVerticalSpacing(6)
        self.corner_info_label = QLabel("Нажмите на точку угла на плане", w)
        self.vertex_angle_spin = _make_spin(90.0, 15.0, 345.0, step=0.5, decimals=1, suffix=" °")
        self.vertex_angle_spin.setEnabled(False)
        self._bind_enter_apply(self.vertex_angle_spin, self._on_apply_vertex_angle)
        corner_form.addRow("Точка угла:", self.corner_info_label)
        corner_form.addRow("Угол (Enter):", self.vertex_angle_spin)
        lay.addLayout(corner_form)

        self._wall_enter_hint = QLabel("Размеры стены и выбранный угол применяются по нажатию Enter.", w)
        self._wall_enter_hint.setWordWrap(True)
        lay.addWidget(self._wall_enter_hint)

        # Операции с контуром: разбиение, ниша/выступ, удаление стены (разомкнуть), удаление узла
        ops_row = QHBoxLayout()
        self.btn_split_wall = QPushButton("Разбить стену", w)
        self.btn_split_wall.clicked.connect(self._on_split_wall)
        self.btn_niche = QPushButton("Ниша / выступ…", w)
        self.btn_niche.clicked.connect(self._on_insert_niche)
        ops_row.addWidget(self.btn_split_wall)
        ops_row.addWidget(self.btn_niche)
        lay.addLayout(ops_row)

        ops_row2 = QHBoxLayout()
        self.btn_del_wall = QPushButton("Удалить стену", w)
        self.btn_del_wall.setToolTip("Удаляет выбранную стену и оставляет контур незамкнутым")
        self.btn_del_wall.clicked.connect(self._on_delete_wall)
        self.btn_del_vertex = QPushButton("Удалить узел", w)
        self.btn_del_vertex.clicked.connect(self._on_delete_selected_or_end_vertex)
        ops_row2.addWidget(self.btn_del_wall)
        ops_row2.addWidget(self.btn_del_vertex)
        lay.addLayout(ops_row2)

        # Высота потолка / отметка пола (по Enter)
        room_form = QFormLayout()
        self.ceiling_spin = _make_spin(self._room.ceiling_height_mm, MIN_WALL_HEIGHT_MM, MAX_WALL_HEIGHT_MM, step=50.0)
        self.floor_elev_spin = _make_spin(self._room.floor_elevation_mm, -5000.0, 5000.0, step=10.0)
        self._bind_enter_apply(self.ceiling_spin, self._on_room_levels_changed)
        self._bind_enter_apply(self.floor_elev_spin, self._on_room_levels_changed)
        room_form.addRow("Высота потолка:", self.ceiling_spin)
        room_form.addRow("Отметка пола:", self.floor_elev_spin)
        lay.addLayout(room_form)
        lay.addStretch(1)
        return w

    def _build_deviations_tab(self) -> QWidget:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)

        self._dev_hint = QLabel(
            "Контрольные точки замера неровности выбранной стены (завал от вертикали, "
            "выпуклость «+» внутрь комнаты, вогнутость «−» наружу). Поверхность строится "
            "в 3D и участвует в замере зазоров до мебели.",
            w,
        )
        self._dev_hint.setWordWrap(True)
        lay.addWidget(self._dev_hint)

        self.dev_table = QTableWidget(0, 3, w)
        self.dev_table.setHorizontalHeaderLabels(["Вдоль стены s, мм", "Высота H, мм", "Отклонение, мм"])
        self.dev_table.verticalHeader().setVisible(False)
        self.dev_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.dev_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        lay.addWidget(self.dev_table, 1)

        form = QFormLayout()
        self.dev_s_spin = _make_spin(0.0, 0.0, MAX_WALL_LENGTH_MM, step=50.0)
        self.dev_h_spin = _make_spin(1200.0, 0.0, MAX_WALL_HEIGHT_MM, step=100.0)
        self.dev_off_spin = _make_spin(12.0, -MAX_WALL_DEVIATION_MM, MAX_WALL_DEVIATION_MM, step=1.0)
        for sp in (self.dev_s_spin, self.dev_h_spin, self.dev_off_spin):
            self._bind_enter_apply(sp, self._on_add_deviation)
        form.addRow("Позиция вдоль стены (s):", self.dev_s_spin)
        form.addRow("Высота замера от пола:", self.dev_h_spin)
        form.addRow("Смещение (+ внутрь):", self.dev_off_spin)
        lay.addLayout(form)

        row = QHBoxLayout()
        self.btn_add_dev = QPushButton("Добавить замер", w)
        self.btn_add_dev.clicked.connect(self._on_add_deviation)
        self.btn_del_dev = QPushButton("Удалить выбранный", w)
        self.btn_del_dev.clicked.connect(self._on_remove_deviation)
        row.addWidget(self.btn_add_dev)
        row.addWidget(self.btn_del_dev)
        lay.addLayout(row)

        preset_row = QHBoxLayout()
        btn_tilt = QPushButton("Пресет: завал верха +15 мм", w)
        btn_tilt.clicked.connect(self._on_preset_tilt)
        btn_bow = QPushButton("Пресет: выпуклость +15 мм", w)
        btn_bow.clicked.connect(self._on_preset_bow)
        preset_row.addWidget(btn_tilt)
        preset_row.addWidget(btn_bow)
        lay.addLayout(preset_row)
        return w

    def _build_openings_tab(self) -> QWidget:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)

        self.openings_list = QListWidget(w)
        self.openings_list.setMaximumHeight(130)
        self.openings_list.currentRowChanged.connect(self._on_opening_list_row_changed)
        lay.addWidget(self.openings_list)

        form = QFormLayout()
        self.op_kind_combo = QComboBox(w)
        for k in OPENING_KINDS:
            self.op_kind_combo.addItem(OPENING_KIND_LABELS[k], k)
        self.op_kind_combo.currentIndexChanged.connect(self._on_opening_kind_changed)

        self.op_name_edit = QLineEdit("Дверь", w)
        self.op_s_spin = _make_spin(500.0, 0.0, MAX_WALL_LENGTH_MM, step=50.0)
        self.op_w_spin = _make_spin(900.0, 50.0, 10000.0, step=50.0)
        self.op_h_spin = _make_spin(2050.0, 50.0, 10000.0, step=50.0)
        self.op_sill_spin = _make_spin(0.0, 0.0, 10000.0, step=50.0)
        self.op_swing_combo = QComboBox(w)
        for sd in SWING_DIRECTIONS:
            self.op_swing_combo.addItem(SWING_DIRECTION_LABELS[sd], sd)
        self.op_angle_spin = _make_spin(90.0, 0.0, 180.0, step=15.0, decimals=0, suffix=" °")
        self.op_sill_depth_spin = _make_spin(60.0, 0.0, 500.0, step=10.0)

        for fld in (
            self.op_name_edit,
            self.op_s_spin,
            self.op_w_spin,
            self.op_h_spin,
            self.op_sill_spin,
            self.op_angle_spin,
            self.op_sill_depth_spin,
        ):
            self._bind_enter_apply(fld, self._on_apply_or_add_opening)

        form.addRow("Тип проёма:", self.op_kind_combo)
        form.addRow("Наименование:", self.op_name_edit)
        form.addRow("Отступ вдоль стены:", self.op_s_spin)
        form.addRow("Ширина проёма:", self.op_w_spin)
        form.addRow("Высота проёма:", self.op_h_spin)
        form.addRow("Отметка от пола:", self.op_sill_spin)
        form.addRow("Открывание двери:", self.op_swing_combo)
        form.addRow("Угол открывания:", self.op_angle_spin)
        form.addRow("Выступ подоконника:", self.op_sill_depth_spin)
        lay.addLayout(form)

        row = QHBoxLayout()
        self.btn_add_opening = QPushButton("Добавить проём на стену", w)
        self.btn_add_opening.clicked.connect(self._on_add_opening)
        self.btn_del_opening = QPushButton("Удалить проём", w)
        self.btn_del_opening.clicked.connect(self._on_remove_opening)
        row.addWidget(self.btn_add_opening)
        row.addWidget(self.btn_del_opening)
        lay.addLayout(row)
        lay.addStretch(1)
        self._on_opening_kind_changed(0)
        return w

    def _build_obstacles_tab(self) -> QWidget:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)

        self.obstacles_list = QListWidget(w)
        self.obstacles_list.setMaximumHeight(130)
        self.obstacles_list.currentRowChanged.connect(self._on_obstacle_list_row_changed)
        lay.addWidget(self.obstacles_list)

        form = QFormLayout()
        self.obs_kind_combo = QComboBox(w)
        for k in OBSTACLE_KINDS:
            self.obs_kind_combo.addItem(OBSTACLE_KIND_LABELS[k], k)
        self.obs_name_edit = QLineEdit("Колонна", w)
        self.obs_x_spin = _make_spin(200.0, -50000.0, 50000.0, step=50.0)
        self.obs_y_spin = _make_spin(0.0, -5000.0, 20000.0, step=50.0)
        self.obs_z_spin = _make_spin(200.0, -50000.0, 50000.0, step=50.0)
        self.obs_w_spin = _make_spin(300.0, 10.0, 20000.0, step=20.0)
        self.obs_h_spin = _make_spin(self._room.ceiling_height_mm, 10.0, 20000.0, step=50.0)
        self.obs_d_spin = _make_spin(300.0, 10.0, 20000.0, step=20.0)
        self.obs_rot_spin = _make_spin(0.0, -180.0, 180.0, step=5.0, decimals=1, suffix=" °")
        self.obs_clr_spin = _make_spin(50.0, 0.0, 2000.0, step=10.0)

        for fld in (
            self.obs_name_edit,
            self.obs_x_spin,
            self.obs_y_spin,
            self.obs_z_spin,
            self.obs_w_spin,
            self.obs_h_spin,
            self.obs_d_spin,
            self.obs_rot_spin,
            self.obs_clr_spin,
        ):
            self._bind_enter_apply(fld, self._on_apply_or_add_obstacle)

        form.addRow("Тип объекта:", self.obs_kind_combo)
        form.addRow("Название:", self.obs_name_edit)
        form.addRow("Позиция X:", self.obs_x_spin)
        form.addRow("Высота от пола Y:", self.obs_y_spin)
        form.addRow("Позиция Z:", self.obs_z_spin)
        form.addRow("Ширина (X):", self.obs_w_spin)
        form.addRow("Высота (Y):", self.obs_h_spin)
        form.addRow("Глубина (Z):", self.obs_d_spin)
        form.addRow("Поворот вокруг Y:", self.obs_rot_spin)
        form.addRow("Зона зазора / запрета:", self.obs_clr_spin)
        lay.addLayout(form)

        row = QHBoxLayout()
        self.btn_add_obs = QPushButton("Добавить препятствие", w)
        self.btn_add_obs.clicked.connect(self._on_add_obstacle)
        self.btn_del_obs = QPushButton("Удалить", w)
        self.btn_del_obs.clicked.connect(self._on_remove_obstacle)
        row.addWidget(self.btn_add_obs)
        row.addWidget(self.btn_del_obs)
        lay.addLayout(row)
        lay.addStretch(1)
        return w

    # ── Тема и иконки ─────────────────────────────────────────

    def refresh_theme(self) -> None:
        t = current_theme()
        self._lbl_rect_hdr.setStyleSheet(f"color: {t.heading}; font-weight: 600;")
        self._lbl_corner_hdr.setStyleSheet(f"color: {t.heading}; font-weight: 600;")
        self._wall_enter_hint.setStyleSheet(f"color: {t.text_dim}; font-size: 11px;")
        self.corner_info_label.setStyleSheet(f"color: {t.text_dim}; font-size: 11px;")
        self._dev_hint.setStyleSheet(f"color: {t.text_dim}; font-size: 11px;")
        self._coords_label.setStyleSheet(f"color: {t.text_dim}; font-size: 11px;")
        self._summary_label.setStyleSheet(f"color: {t.text_dim}; font-size: 12px;")

        self.btn_draw_poly.setIcon(render_room_svg_icon("room_plan.svg", t.text, 16))
        self.btn_niche.setIcon(render_room_svg_icon("room_niche.svg", t.text, 16))
        self.btn_finish.setIcon(render_room_svg_icon("room_check_done.svg", t.select_fg, 16))
        self.inspector_tabs.setTabIcon(0, render_room_svg_icon("room_wall.svg", t.text, 15))
        self.inspector_tabs.setTabIcon(1, render_room_svg_icon("room_deviation.svg", t.warning, 15))
        self.inspector_tabs.setTabIcon(2, render_room_svg_icon("room_door.svg", t.accent_soft, 15))
        self.inspector_tabs.setTabIcon(3, render_room_svg_icon("room_obstacle.svg", t.warning, 15))
        self.canvas.update()

    # ── Внутренний Undo/Redo планировки ───────────────────────

    def _push_undo_snapshot(self) -> None:
        self._undo_history.append(self._room.clone())
        if len(self._undo_history) > 40:
            self._undo_history.pop(0)
        self._redo_history.clear()
        self._update_undo_buttons()

    def _update_undo_buttons(self) -> None:
        self.btn_undo.setEnabled(bool(self._undo_history))
        self.btn_redo.setEnabled(bool(self._redo_history))

    def _undo(self) -> None:
        if not self._undo_history:
            return
        self._redo_history.append(self._room.clone())
        self._room = self._undo_history.pop()
        self.canvas.set_room(self._room, keep_view=True)
        self._reload_all_views()

    def _redo(self) -> None:
        if not self._redo_history:
            return
        self._undo_history.append(self._room.clone())
        self._room = self._redo_history.pop()
        self.canvas.set_room(self._room, keep_view=True)
        self._reload_all_views()

    # ── Синхронизация списков и форм ──────────────────────────

    def _selected_wall(self):
        return self._room.get_wall(self.canvas.selected_wall_uid)

    def _reload_all_views(self, *, select_first_wall: bool = False) -> None:
        self._syncing_ui = True
        try:
            self.walls_list.clear()
            sel_row = 0
            for idx, w in enumerate(self._room.walls):
                info = self._room.wall_geometry(w)
                extras = []
                if w.openings:
                    extras.append(f"проёмов: {len(w.openings)}")
                if w.deviation_stations:
                    extras.append(f"замеров: {len(w.deviation_stations)}")
                extra_txt = f" [{', '.join(extras)}]" if extras else ""
                item = QListWidgetItem(
                    f"{w.name} — {info.length_mm:.0f} мм{extra_txt}"
                )
                item.setData(Qt.ItemDataRole.UserRole, w.uid)
                self.walls_list.addItem(item)
                if w.uid == self.canvas.selected_wall_uid:
                    sel_row = idx
            if self.walls_list.count() > 0:
                if select_first_wall and not self.canvas.selected_wall_uid:
                    sel_row = 0
                self.walls_list.setCurrentRow(sel_row)
                item = self.walls_list.item(sel_row)
                if item is not None:
                    self.canvas.selected_wall_uid = str(item.data(Qt.ItemDataRole.UserRole) or "")

            self.ceiling_spin.setValue(float(self._room.ceiling_height_mm))
            self.floor_elev_spin.setValue(float(self._room.floor_elevation_mm))
            self._sync_selected_wall_controls()
            self._sync_selected_vertex_controls()
            self._sync_obstacles_list()
            self._update_summary()
            self._update_undo_buttons()
        finally:
            self._syncing_ui = False
        self.canvas.update()

    def _sync_selected_vertex_controls(self) -> None:
        v_uid = str(self.canvas.selected_vertex_uid or "")
        v = self._room.get_vertex(v_uid) if v_uid else None
        if v is None:
            self.corner_info_label.setText("Нажмите на точку угла на плане")
            self.vertex_angle_spin.setEnabled(False)
            return
        v_idx = next((i + 1 for i, vt in enumerate(self._room.vertices) if vt.uid == v.uid), 1)
        w_in = next((w for w in self._room.walls if w.end_vertex_uid == v.uid), None)
        w_out = next((w for w in self._room.walls if w.start_vertex_uid == v.uid), None)
        if w_in is not None and w_out is not None:
            ang = self._room.interior_angle_at_vertex(v.uid)
            self.corner_info_label.setText(f"Угол №{v_idx} ({w_in.name} ↔ {w_out.name})")
            self.vertex_angle_spin.setEnabled(True)
            self.vertex_angle_spin.setValue(ang)
        else:
            self.corner_info_label.setText(f"Узел №{v_idx} (край незамкнутого контура)")
            self.vertex_angle_spin.setEnabled(False)

    def _sync_selected_wall_controls(self) -> None:
        w = self._selected_wall()
        if w is None:
            return
        info = self._room.wall_geometry(w)
        self.wall_name_edit.setText(w.name)
        self.wall_len_spin.setValue(info.length_mm)
        self.wall_thick_spin.setValue(float(w.thickness_mm))
        self.wall_height_spin.setValue(float(w.height_mm))
        self.wall_visible_cb.setChecked(bool(w.visible))

        # Таблица контрольных станций неровности
        self.dev_table.setRowCount(len(w.deviation_stations))
        for row, st in enumerate(w.deviation_stations):
            it_s = QTableWidgetItem(f"{st.s_mm:.1f}")
            it_s.setData(Qt.ItemDataRole.UserRole, st.uid)
            self.dev_table.setItem(row, 0, it_s)
            self.dev_table.setItem(row, 1, QTableWidgetItem(f"{st.height_mm:.1f}"))
            self.dev_table.setItem(row, 2, QTableWidgetItem(f"{st.offset_mm:+.1f}"))

        # Список проёмов стены
        self.openings_list.clear()
        for op in w.openings:
            kind_lbl = OPENING_KIND_LABELS.get(op.kind, op.kind)
            item = QListWidgetItem(
                f"{op.name} ({kind_lbl}) — s={op.offset_s_mm:.0f}, {op.width_mm:.0f}×{op.height_mm:.0f} мм"
            )
            item.setData(Qt.ItemDataRole.UserRole, op.uid)
            self.openings_list.addItem(item)

    def _sync_obstacles_list(self) -> None:
        self.obstacles_list.clear()
        for obs in self._room.obstacles:
            kind_lbl = OBSTACLE_KIND_LABELS.get(obs.kind, obs.kind)
            clr = f", зазор {obs.clearance_mm:g} мм" if obs.clearance_mm > 0 else ""
            item = QListWidgetItem(
                f"{obs.name} ({kind_lbl}) — {obs.width:.0f}×{obs.height:.0f}×{obs.depth:.0f} мм{clr}"
            )
            item.setData(Qt.ItemDataRole.UserRole, obs.uid)
            self.obstacles_list.addItem(item)

    def _update_summary(self) -> None:
        n_openings = sum(len(w.openings) for w in self._room.walls)
        n_devs = sum(len(w.deviation_stations) for w in self._room.walls)
        contour_state = "замкнутый" if self._room.is_closed() else "незамкнутый"
        self._summary_label.setText(
            f"Стен: {len(self._room.walls)} ({contour_state}) · Площадь: {self._room.floor_area_m2():.2f} м² · "
            f"Высота: {self._room.ceiling_height_mm:.0f} мм · Проёмов: {n_openings} · "
            f"Замеров: {n_devs} · Препятствий: {len(self._room.obstacles)}"
        )
