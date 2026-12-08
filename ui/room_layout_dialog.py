"""Окно планировки помещения (2D-план, стены, неровности, проёмы, препятствия) и диалоги режима помещения.

Оформление полностью подчиняется `ui/theme.py` (`current_theme()`), без зашитых цветов.
Иконки загружаются из `ui/icons/room_*.svg` и перекрашиваются под текущую светлую/тёмную тему.
"""

from __future__ import annotations
from PyQt6.QtCore import Qt
from PyQt6.QtGui import (
    QKeySequence,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from models.room_frame import (
    RoomFrame,
    RoomObstacle,
    WallDeviationStation,
    WallOpening,
)
from ui.room_layout_tabs import RoomLayoutTabsMixin
from ui.room_plan_canvas import (
    RoomPlan2DCanvas,
    SnapProductToWallDialog,
    WallGapReportDialog,
    _make_spin,
    render_room_svg_icon,
)


class RoomLayoutDialog(RoomLayoutTabsMixin, QDialog):
    """Окно проектирования габаритной рамки помещения перед передачей в основную 3D-среду."""

    def __init__(
        self,
        room_frame: RoomFrame | None = None,
        parent=None,
        *,
        finish_button_text: str = "Закончить планировку",
    ):
        super().__init__(parent)
        self.setWindowTitle("Планировка помещения")
        self.setMinimumSize(980, 650)
        self.resize(1120, 720)

        self._room: RoomFrame = (
            room_frame.clone()
            if isinstance(room_frame, RoomFrame)
            else RoomFrame.create_rectangular()
        )
        self._undo_history: list[RoomFrame] = []
        self._redo_history: list[RoomFrame] = []
        self._syncing_ui: bool = False

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        # Верхняя панель быстрых инструментов
        top_bar = QHBoxLayout()
        top_bar.setSpacing(6)
        self.btn_draw_poly = QPushButton("Рисовать контур по точкам", self)
        self.btn_draw_poly.setCheckable(True)
        self.btn_draw_poly.toggled.connect(self._on_toggle_draw_mode)
        top_bar.addWidget(self.btn_draw_poly)

        self.btn_fit = QPushButton("По размеру окна", self)
        self.btn_fit.clicked.connect(lambda: self.canvas.fit_to_room())
        top_bar.addWidget(self.btn_fit)

        self.btn_undo = QPushButton("Отменить", self)
        self.btn_undo.clicked.connect(self._undo)
        top_bar.addWidget(self.btn_undo)

        self.btn_redo = QPushButton("Повторить", self)
        self.btn_redo.clicked.connect(self._redo)
        top_bar.addWidget(self.btn_redo)

        top_bar.addStretch(1)
        self._coords_label = QLabel("X: 0 мм · Z: 0 мм", self)
        top_bar.addWidget(self._coords_label)
        root.addLayout(top_bar)

        # Центральный сплиттер: слева 2D-план, справа редактор параметров
        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.canvas = RoomPlan2DCanvas(self._room, splitter)
        self.canvas.wall_selected.connect(self._on_canvas_wall_selected)
        self.canvas.vertex_selected.connect(self._on_canvas_vertex_selected)
        self.canvas.vertex_moved_finished.connect(self._on_canvas_vertex_moved)
        self.canvas.polygon_drawn.connect(self._on_canvas_polygon_drawn)
        self.canvas.cursor_coords_changed.connect(self._on_cursor_coords)
        splitter.addWidget(self.canvas)

        right_panel = QWidget(splitter)
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(6, 0, 0, 0)
        right_layout.setSpacing(8)

        self.inspector_tabs = QTabWidget(right_panel)
        self.inspector_tabs.addTab(self._build_walls_tab(), "Стены")
        self.inspector_tabs.addTab(self._build_deviations_tab(), "Неровности")
        self.inspector_tabs.addTab(self._build_openings_tab(), "Проёмы")
        self.inspector_tabs.addTab(self._build_obstacles_tab(), "Препятствия")
        right_layout.addWidget(self.inspector_tabs)

        splitter.addWidget(right_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([640, 440])
        root.addWidget(splitter, 1)

        # Нижняя строка: сводка + «Закончить планировку» / «Отмена»
        bottom_bar = QHBoxLayout()
        bottom_bar.setSpacing(10)
        self._summary_label = QLabel("", self)
        bottom_bar.addWidget(self._summary_label, 1)

        self.btn_cancel = QPushButton("Отмена", self)
        self.btn_cancel.clicked.connect(self.reject)
        bottom_bar.addWidget(self.btn_cancel)

        self.btn_finish = QPushButton(finish_button_text, self)
        self.btn_finish.clicked.connect(self._on_finish)
        bottom_bar.addWidget(self.btn_finish)
        root.addLayout(bottom_bar)

        # Отключаем autoDefault у всех кнопок, чтобы Enter в полях ввода применял размер, а не закрывал окно
        for btn in self.findChildren(QPushButton):
            btn.setAutoDefault(False)
            btn.setDefault(False)

        QShortcut(QKeySequence.StandardKey.Undo, self).activated.connect(self._undo)
        QShortcut(QKeySequence.StandardKey.Redo, self).activated.connect(self._redo)

        self.refresh_theme()
        self._reload_all_views(select_first_wall=True)

    def keyPressEvent(self, event) -> None:
        # Не позволяем QDialog закрывать окно по Enter — Enter применяет размеры в полях ввода
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            return
        super().keyPressEvent(event)

    # ── Обработчики событий ───────────────────────────────────

    def _on_cursor_coords(self, wx: float, wz: float) -> None:
        hint = " (ЛКМ — точка, клик по 1-й точке — замкнуть, ПКМ — шаг назад)" if self.canvas.draw_mode else ""
        self._coords_label.setText(f"X: {wx:.0f} мм · Z: {wz:.0f} мм{hint}")

    def _on_toggle_draw_mode(self, checked: bool) -> None:
        self.canvas.set_draw_mode(bool(checked))

    def _on_canvas_wall_selected(self, wall_uid: str) -> None:
        self._reload_all_views()

    def _on_canvas_vertex_selected(self, vertex_uid: str) -> None:
        self._syncing_ui = True
        try:
            self._sync_selected_vertex_controls()
        finally:
            self._syncing_ui = False
        if self.vertex_angle_spin.isEnabled():
            self.inspector_tabs.setCurrentIndex(0)
            self.vertex_angle_spin.setFocus()
            self.vertex_angle_spin.selectAll()

    def _on_canvas_vertex_moved(self, vertex_uid: str, x: float, z: float) -> None:
        # Холст уже сдвинул узел в реальном времени — обновляем таблицы и сводку
        self._reload_all_views()

    def _on_canvas_polygon_drawn(self, points_xz: list) -> None:
        self.btn_draw_poly.blockSignals(True)
        self.btn_draw_poly.setChecked(False)
        self.btn_draw_poly.blockSignals(False)
        try:
            new_room = RoomFrame.from_polygon(
                points_xz,
                height_mm=self._room.ceiling_height_mm,
                wall_thickness_mm=self._room.default_wall_thickness_mm,
                name=self._room.name,
            )
            self._push_undo_snapshot()
            self._room = new_room
            self.canvas.set_room(self._room, keep_view=False)
            self._reload_all_views(select_first_wall=True)
        except ValueError as exc:
            QMessageBox.warning(self, "Контур помещения", str(exc))

    def _on_wall_list_row_changed(self, row: int) -> None:
        if self._syncing_ui or row < 0:
            return
        item = self.walls_list.item(row)
        if item is None:
            return
        self.canvas.selected_wall_uid = str(item.data(Qt.ItemDataRole.UserRole) or "")
        self._syncing_ui = True
        try:
            self._sync_selected_wall_controls()
        finally:
            self._syncing_ui = False
        self.canvas.update()

    def _on_create_rect(self) -> None:
        try:
            new_room = RoomFrame.create_rectangular(
                width_mm=self.rect_w_spin.value(),
                depth_mm=self.rect_d_spin.value(),
                height_mm=self.rect_h_spin.value(),
                wall_thickness_mm=self._room.default_wall_thickness_mm,
                name=self._room.name,
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Прямоугольное помещение", str(exc))
            return
        self._push_undo_snapshot()
        self._room = new_room
        self.canvas.set_room(self._room, keep_view=False)
        self._reload_all_views(select_first_wall=True)

    def _on_wall_visible_toggled(self, checked: bool) -> None:
        if self._syncing_ui:
            return
        self._on_apply_wall()

    def _on_apply_wall(self) -> None:
        if self._syncing_ui:
            return
        w = self._selected_wall()
        if w is None:
            return
        cur_info = self._room.wall_geometry(w)
        new_name = self.wall_name_edit.text().strip() or w.name
        new_thick = float(self.wall_thick_spin.value())
        new_height = float(self.wall_height_spin.value())
        new_vis = bool(self.wall_visible_cb.isChecked())
        new_len = float(self.wall_len_spin.value())
        if (
            new_name == w.name
            and abs(new_thick - w.thickness_mm) <= 1e-3
            and abs(new_height - w.height_mm) <= 1e-3
            and new_vis == w.visible
            and abs(new_len - cur_info.length_mm) <= 0.1
        ):
            return
        self._push_undo_snapshot()
        try:
            w.name = new_name
            w.thickness_mm = new_thick
            w.height_mm = new_height
            w.visible = new_vis
            if abs(new_len - cur_info.length_mm) > 0.1:
                self._room.set_wall_length(w.uid, new_len)
        except ValueError as exc:
            self._room = self._undo_history.pop()
            self.canvas.set_room(self._room, keep_view=True)
            QMessageBox.warning(self, "Параметры стены", str(exc))
        self._reload_all_views()

    def _on_apply_vertex_angle(self) -> None:
        if self._syncing_ui:
            return
        v_uid = str(self.canvas.selected_vertex_uid or "")
        if not v_uid or not self._room.has_corner_angle(v_uid):
            return
        target_angle = float(self.vertex_angle_spin.value())
        cur_angle = self._room.interior_angle_at_vertex(v_uid)
        if abs(target_angle - cur_angle) <= 0.05:
            return
        self._push_undo_snapshot()
        try:
            self._room.set_vertex_angle(v_uid, target_angle)
        except ValueError as exc:
            self._room = self._undo_history.pop()
            self.canvas.set_room(self._room, keep_view=True)
            QMessageBox.warning(self, "Угол контура", str(exc))
        self._reload_all_views()

    def _on_split_wall(self) -> None:
        w = self._selected_wall()
        if w is None:
            return
        self._push_undo_snapshot()
        try:
            self._room.split_wall(w.uid, ratio=0.5)
        except ValueError as exc:
            self._room = self._undo_history.pop()
            self.canvas.set_room(self._room, keep_view=True)
            QMessageBox.warning(self, "Разбиение стены", str(exc))
        self._reload_all_views()

    def _on_insert_niche(self) -> None:
        w = self._selected_wall()
        if w is None:
            return
        info = self._room.wall_geometry(w)
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Ниша / выступ на стене «{w.name}»")
        dlg.setMinimumWidth(380)
        lay = QVBoxLayout(dlg)
        form = QFormLayout()
        s_spin = _make_spin(max(200.0, info.length_mm * 0.25), 50.0, max(100.0, info.length_mm - 100.0), step=50.0)
        w_spin = _make_spin(min(1000.0, max(200.0, info.length_mm * 0.4)), 50.0, max(100.0, info.length_mm - 100.0), step=50.0)
        d_spin = _make_spin(-400.0, -5000.0, 5000.0, step=50.0)
        form.addRow("Отступ от начала стены:", s_spin)
        form.addRow("Ширина ниши / выступа:", w_spin)
        form.addRow("Глубина (− ниша / + выступ):", d_spin)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, dlg)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        if not dlg.exec():
            return
        self._push_undo_snapshot()
        try:
            self._room.insert_niche_or_protrusion(w.uid, s_spin.value(), w_spin.value(), d_spin.value())
        except ValueError as exc:
            self._room = self._undo_history.pop()
            self.canvas.set_room(self._room, keep_view=True)
            QMessageBox.warning(self, "Ниша / выступ", str(exc))
        self._reload_all_views()

    def _on_delete_wall(self) -> None:
        w = self._selected_wall()
        if w is None:
            return
        self._push_undo_snapshot()
        try:
            self._room.delete_wall(w.uid)
            self.canvas.selected_wall_uid = self._room.walls[0].uid if self._room.walls else ""
            if self.canvas.selected_vertex_uid and self._room.get_vertex(self.canvas.selected_vertex_uid) is None:
                self.canvas.selected_vertex_uid = ""
        except ValueError as exc:
            self._room = self._undo_history.pop()
            self.canvas.set_room(self._room, keep_view=True)
            QMessageBox.warning(self, "Удаление стены", str(exc))
        self._reload_all_views(select_first_wall=True)

    def _on_delete_selected_or_end_vertex(self) -> None:
        v_uid = str(self.canvas.selected_vertex_uid or "")
        if not v_uid:
            w = self._selected_wall()
            if w is None:
                return
            v_uid = w.end_vertex_uid
        self._push_undo_snapshot()
        try:
            merged = self._room.delete_vertex(v_uid)
            self.canvas.selected_wall_uid = merged.uid
            self.canvas.selected_vertex_uid = ""
        except ValueError as exc:
            self._room = self._undo_history.pop()
            self.canvas.set_room(self._room, keep_view=True)
            QMessageBox.warning(self, "Удаление узла", str(exc))
        self._reload_all_views()

    def _on_room_levels_changed(self) -> None:
        if self._syncing_ui:
            return
        new_h = float(self.ceiling_spin.value())
        new_f = float(self.floor_elev_spin.value())
        old_h = float(self._room.ceiling_height_mm)
        old_f = float(self._room.floor_elevation_mm)
        if abs(new_h - old_h) <= 1e-3 and abs(new_f - old_f) <= 1e-3:
            return
        self._push_undo_snapshot()
        self._room.ceiling_height_mm = new_h
        self._room.floor_elevation_mm = new_f
        for w in self._room.walls:
            if abs(w.height_mm - old_h) < 1.0:
                w.height_mm = new_h
        self._reload_all_views()

    def _on_add_deviation(self) -> None:
        w = self._selected_wall()
        if w is None:
            return
        self._push_undo_snapshot()
        try:
            st = WallDeviationStation(
                s_mm=self.dev_s_spin.value(),
                height_mm=self.dev_h_spin.value(),
                offset_mm=self.dev_off_spin.value(),
            )
            self._room.add_deviation_station(w.uid, st)
        except ValueError as exc:
            self._room = self._undo_history.pop()
            self.canvas.set_room(self._room, keep_view=True)
            QMessageBox.warning(self, "Контрольная точка", str(exc))
        self._reload_all_views()

    def _on_remove_deviation(self) -> None:
        w = self._selected_wall()
        if w is None:
            return
        row = self.dev_table.currentRow()
        if row < 0:
            return
        it = self.dev_table.item(row, 0)
        if it is None:
            return
        st_uid = str(it.data(Qt.ItemDataRole.UserRole) or "")
        self._push_undo_snapshot()
        self._room.remove_deviation_station(w.uid, st_uid)
        self._reload_all_views()

    def _on_preset_tilt(self) -> None:
        w = self._selected_wall()
        if w is None:
            return
        info = self._room.wall_geometry(w)
        self._push_undo_snapshot()
        w.deviation_stations = [
            WallDeviationStation(s_mm=0.5 * info.length_mm, height_mm=0.0, offset_mm=0.0),
            WallDeviationStation(s_mm=0.5 * info.length_mm, height_mm=float(w.height_mm), offset_mm=15.0),
        ]
        self._reload_all_views()

    def _on_preset_bow(self) -> None:
        w = self._selected_wall()
        if w is None:
            return
        info = self._room.wall_geometry(w)
        mid_h = 0.5 * float(w.height_mm)
        self._push_undo_snapshot()
        w.deviation_stations = [
            WallDeviationStation(s_mm=0.0, height_mm=mid_h, offset_mm=0.0),
            WallDeviationStation(s_mm=0.5 * info.length_mm, height_mm=mid_h, offset_mm=15.0),
            WallDeviationStation(s_mm=info.length_mm, height_mm=mid_h, offset_mm=0.0),
        ]
        self._reload_all_views()

    def _on_opening_kind_changed(self, _index: int) -> None:
        kind = str(self.op_kind_combo.currentData() or "door")
        is_door = kind == "door"
        is_win = kind == "window"
        self.op_swing_combo.setEnabled(is_door)
        self.op_angle_spin.setEnabled(is_door)
        self.op_sill_depth_spin.setEnabled(is_win)
        if is_win and self.op_sill_spin.value() < 10.0:
            self.op_sill_spin.setValue(850.0)
            self.op_h_spin.setValue(1400.0)
            self.op_w_spin.setValue(1400.0)
            self.op_name_edit.setText("Окно")
        elif is_door:
            self.op_sill_spin.setValue(0.0)
            self.op_h_spin.setValue(2050.0)
            self.op_w_spin.setValue(900.0)
            self.op_name_edit.setText("Дверь")
        else:
            self.op_sill_spin.setValue(0.0)
            self.op_h_spin.setValue(2100.0)
            self.op_name_edit.setText("Проход")

    def _on_opening_list_row_changed(self, row: int) -> None:
        if self._syncing_ui or row < 0:
            return
        item = self.openings_list.item(row)
        if item is None:
            return
        op_uid = str(item.data(Qt.ItemDataRole.UserRole) or "")
        pair = self._room.get_opening(op_uid)
        if pair is None:
            return
        _w, op = pair
        self._syncing_ui = True
        try:
            k_idx = self.op_kind_combo.findData(op.kind)
            if k_idx >= 0:
                self.op_kind_combo.setCurrentIndex(k_idx)
            self.op_name_edit.setText(op.name)
            self.op_s_spin.setValue(float(op.offset_s_mm))
            self.op_w_spin.setValue(float(op.width_mm))
            self.op_h_spin.setValue(float(op.height_mm))
            self.op_sill_spin.setValue(float(op.sill_height_mm))
            s_idx = self.op_swing_combo.findData(op.swing_dir)
            if s_idx >= 0:
                self.op_swing_combo.setCurrentIndex(s_idx)
            self.op_angle_spin.setValue(float(op.swing_angle_deg))
            self.op_sill_depth_spin.setValue(float(op.sill_depth_mm))
        finally:
            self._syncing_ui = False

    def _on_apply_or_add_opening(self) -> None:
        if self._syncing_ui:
            return
        item = self.openings_list.currentItem()
        if item is None:
            self._on_add_opening()
            return
        op_uid = str(item.data(Qt.ItemDataRole.UserRole) or "")
        pair = self._room.get_opening(op_uid)
        if pair is None:
            self._on_add_opening()
            return
        w, old_op = pair
        self._push_undo_snapshot()
        try:
            updated = WallOpening(
                kind=str(self.op_kind_combo.currentData() or old_op.kind),
                name=self.op_name_edit.text().strip() or old_op.name,
                offset_s_mm=self.op_s_spin.value(),
                width_mm=self.op_w_spin.value(),
                height_mm=self.op_h_spin.value(),
                sill_height_mm=self.op_sill_spin.value(),
                swing_dir=str(self.op_swing_combo.currentData() or old_op.swing_dir),
                swing_angle_deg=self.op_angle_spin.value(),
                sill_depth_mm=self.op_sill_depth_spin.value(),
                uid=old_op.uid,
            )
            self._room.remove_opening(old_op.uid)
            self._room.add_opening(w.uid, updated)
        except ValueError as exc:
            self._room = self._undo_history.pop()
            self.canvas.set_room(self._room, keep_view=True)
            QMessageBox.warning(self, "Параметры проёма", str(exc))
        self._reload_all_views()

    def _on_add_opening(self) -> None:
        w = self._selected_wall()
        if w is None:
            return
        self._push_undo_snapshot()
        try:
            op = WallOpening(
                kind=str(self.op_kind_combo.currentData() or "door"),
                name=self.op_name_edit.text().strip(),
                offset_s_mm=self.op_s_spin.value(),
                width_mm=self.op_w_spin.value(),
                height_mm=self.op_h_spin.value(),
                sill_height_mm=self.op_sill_spin.value(),
                swing_dir=str(self.op_swing_combo.currentData() or "in_left"),
                swing_angle_deg=self.op_angle_spin.value(),
                sill_depth_mm=self.op_sill_depth_spin.value(),
            )
            self._room.add_opening(w.uid, op)
        except ValueError as exc:
            self._room = self._undo_history.pop()
            self.canvas.set_room(self._room, keep_view=True)
            QMessageBox.warning(self, "Добавление проёма", str(exc))
        self._reload_all_views()

    def _on_remove_opening(self) -> None:
        item = self.openings_list.currentItem()
        if item is None:
            return
        op_uid = str(item.data(Qt.ItemDataRole.UserRole) or "")
        self._push_undo_snapshot()
        self._room.remove_opening(op_uid)
        self._reload_all_views()

    def _on_obstacle_list_row_changed(self, row: int) -> None:
        if self._syncing_ui or row < 0:
            return
        item = self.obstacles_list.item(row)
        if item is None:
            return
        obs_uid = str(item.data(Qt.ItemDataRole.UserRole) or "")
        obs = self._room.get_obstacle(obs_uid)
        if obs is None:
            return
        self._syncing_ui = True
        try:
            k_idx = self.obs_kind_combo.findData(obs.kind)
            if k_idx >= 0:
                self.obs_kind_combo.setCurrentIndex(k_idx)
            self.obs_name_edit.setText(obs.name)
            self.obs_x_spin.setValue(float(obs.x))
            self.obs_y_spin.setValue(float(obs.y))
            self.obs_z_spin.setValue(float(obs.z))
            self.obs_w_spin.setValue(float(obs.width))
            self.obs_h_spin.setValue(float(obs.height))
            self.obs_d_spin.setValue(float(obs.depth))
            self.obs_rot_spin.setValue(float(obs.rotation_y_deg))
            self.obs_clr_spin.setValue(float(obs.clearance_mm))
        finally:
            self._syncing_ui = False

    def _on_apply_or_add_obstacle(self) -> None:
        if self._syncing_ui:
            return
        item = self.obstacles_list.currentItem()
        if item is None:
            self._on_add_obstacle()
            return
        obs_uid = str(item.data(Qt.ItemDataRole.UserRole) or "")
        obs = self._room.get_obstacle(obs_uid)
        if obs is None:
            self._on_add_obstacle()
            return
        self._push_undo_snapshot()
        try:
            updated = RoomObstacle(
                kind=str(self.obs_kind_combo.currentData() or obs.kind),
                name=self.obs_name_edit.text().strip() or obs.name,
                x=self.obs_x_spin.value(),
                y=self.obs_y_spin.value(),
                z=self.obs_z_spin.value(),
                width=self.obs_w_spin.value(),
                height=self.obs_h_spin.value(),
                depth=self.obs_d_spin.value(),
                rotation_y_deg=self.obs_rot_spin.value(),
                clearance_mm=self.obs_clr_spin.value(),
                visible=obs.visible,
                uid=obs.uid,
            )
            idx = next((i for i, o in enumerate(self._room.obstacles) if o.uid == obs.uid), -1)
            if idx >= 0:
                self._room.obstacles[idx] = updated
        except ValueError as exc:
            self._room = self._undo_history.pop()
            self.canvas.set_room(self._room, keep_view=True)
            QMessageBox.warning(self, "Параметры препятствия", str(exc))
        self._reload_all_views()

    def _on_add_obstacle(self) -> None:
        self._push_undo_snapshot()
        try:
            obs = RoomObstacle(
                kind=str(self.obs_kind_combo.currentData() or "column"),
                name=self.obs_name_edit.text().strip(),
                x=self.obs_x_spin.value(),
                y=self.obs_y_spin.value(),
                z=self.obs_z_spin.value(),
                width=self.obs_w_spin.value(),
                height=self.obs_h_spin.value(),
                depth=self.obs_d_spin.value(),
                rotation_y_deg=self.obs_rot_spin.value(),
                clearance_mm=self.obs_clr_spin.value(),
            )
            self._room.add_obstacle(obs)
        except ValueError as exc:
            self._room = self._undo_history.pop()
            self.canvas.set_room(self._room, keep_view=True)
            QMessageBox.warning(self, "Добавление препятствия", str(exc))
        self._reload_all_views()

    def _on_remove_obstacle(self) -> None:
        item = self.obstacles_list.currentItem()
        if item is None:
            return
        obs_uid = str(item.data(Qt.ItemDataRole.UserRole) or "")
        self._push_undo_snapshot()
        self._room.remove_obstacle(obs_uid)
        self._reload_all_views()

    def _on_finish(self) -> None:
        try:
            self._room.validate()
        except ValueError as exc:
            QMessageBox.warning(self, "Проверка планировки", str(exc))
            return
        self.accept()

    def get_room_frame(self) -> RoomFrame:
        """Возвращает подтверждённую копию габаритной рамки помещения."""
        return self._room.clone()


__all__ = [
    "RoomLayoutDialog",
    "RoomPlan2DCanvas",
    "SnapProductToWallDialog",
    "WallGapReportDialog",
    "render_room_svg_icon",
]
