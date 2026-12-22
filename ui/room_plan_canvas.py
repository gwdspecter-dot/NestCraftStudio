"""2D-холст планировки помещения, рендер SVG-иконок и вспомогательные диалоги помещения."""

from __future__ import annotations
import math
from pathlib import Path
from PyQt6.QtCore import (
    QByteArray,
    QPointF,
    QRectF,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from infra.logging_setup import get_logger
from cad.room_geometry import (
    WallGapReport,
    door_swing_geometry_xz,
    find_nearest_wall_for_product,
    measure_product_wall_gaps,
    obstacle_world_corners_xz,
)
from models.room_frame import (
    MAX_WALL_LENGTH_MM,
    MIN_WALL_LENGTH_MM,
    PlacedProduct,
    RoomFrame,
    RoomWorkspace,
)
from ui.dialogs import SmartDoubleSpinBox
from ui.theme import current_theme

_log = get_logger("room_layout_dialog")
_ICONS_DIR = Path(__file__).resolve().parent / "icons"


def render_room_svg_icon(icon_name: str, color_hex: str | None = None, size: int = 18) -> QIcon:
    """Рендерит тематическую SVG-иконку помещения (`currentColor` → цвет темы, HiDPI)."""
    svg_path = _ICONS_DIR / icon_name
    if not svg_path.is_file():
        return QIcon()
    color = color_hex or current_theme().text
    try:
        raw = svg_path.read_text(encoding="utf-8")
        tinted = raw.replace("currentColor", color).encode("utf-8")
        renderer = QSvgRenderer(QByteArray(tinted))
        if not renderer.isValid():
            return QIcon(str(svg_path))
        dpr = 2.0
        px = int(size * dpr)
        pm = QPixmap(px, px)
        pm.fill(Qt.GlobalColor.transparent)
        pm.setDevicePixelRatio(dpr)
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        renderer.render(painter, QRectF(0.0, 0.0, float(size), float(size)))
        painter.end()
        return QIcon(pm)
    except Exception:
        _log.exception("Не удалось отрендерить SVG-иконку помещения %s", svg_path)
        return QIcon(str(svg_path))


def _make_spin(
    value: float,
    min_val: float,
    max_val: float,
    *,
    step: float = 10.0,
    decimals: int = 1,
    suffix: str = " мм",
) -> SmartDoubleSpinBox:
    sb = SmartDoubleSpinBox()
    sb.setRange(float(min_val), float(max_val))
    sb.setDecimals(int(decimals))
    sb.setSingleStep(float(step))
    sb.setSuffix(suffix)
    sb.setValue(float(value))
    return sb


# ── Интерактивный 2D-холст планировки помещения ───────────────


class RoomPlan2DCanvas(QWidget):
    """Интерактивный 2D-план помещения в плоскости XZ с перетаскиванием узлов и рисованием контура."""

    wall_selected = pyqtSignal(str)
    vertex_selected = pyqtSignal(str)
    vertex_moved_finished = pyqtSignal(str, float, float)
    polygon_drawn = pyqtSignal(list)
    cursor_coords_changed = pyqtSignal(float, float)

    def __init__(self, room: RoomFrame, parent=None):
        super().__init__(parent)
        self.setMinimumSize(460, 420)
        self.setMouseTracking(True)
        self.room: RoomFrame = room
        self.selected_wall_uid: str = room.walls[0].uid if room.walls else ""
        self.selected_vertex_uid: str = ""
        self.selected_obstacle_uid: str = ""

        # Камера 2D-вида: центр мировых координат (cx, cz) и масштаб (пикселей на мм)
        self._cam_x: float = 1800.0
        self._cam_z: float = 1500.0
        self._scale: float = 0.12  # px / mm
        self._grid_snap_mm: float = 10.0

        self._dragging_vertex_uid: str = ""
        self._drag_origin_xz: tuple[float, float] | None = None
        self._panning: bool = False
        self._pan_last_pos: QPointF | None = None

        # Режим ручного рисования произвольного замкнутого контура по точкам
        self.draw_mode: bool = False
        self._draft_points: list[tuple[float, float]] = []
        self._hover_world: tuple[float, float] | None = None

        self.fit_to_room()

    def set_room(self, room: RoomFrame, *, keep_view: bool = True) -> None:
        self.room = room
        if self.selected_wall_uid and room.get_wall(self.selected_wall_uid) is None:
            self.selected_wall_uid = room.walls[0].uid if room.walls else ""
        if self.selected_vertex_uid and room.get_vertex(self.selected_vertex_uid) is None:
            self.selected_vertex_uid = ""
        if not keep_view:
            self.fit_to_room()
        self.update()

    def set_draw_mode(self, enabled: bool) -> None:
        self.draw_mode = bool(enabled)
        self._draft_points.clear()
        self.setCursor(Qt.CursorShape.CrossCursor if self.draw_mode else Qt.CursorShape.ArrowCursor)
        self.update()

    def fit_to_room(self) -> None:
        (x0, _y0, z0), (x1, _y1, z1) = self.room.world_aabb()
        w_mm = max(500.0, x1 - x0)
        d_mm = max(500.0, z1 - z0)
        self._cam_x = 0.5 * (x0 + x1)
        self._cam_z = 0.5 * (z0 + z1)
        vw = max(200.0, float(self.width() or 540))
        vh = max(200.0, float(self.height() or 460))
        self._scale = min((vw * 0.72) / w_mm, (vh * 0.72) / d_mm)
        self._scale = max(0.01, min(2.0, self._scale))
        self.update()

    def _w2s(self, wx: float, wz: float) -> QPointF:
        cx = 0.5 * float(self.width())
        cy = 0.5 * float(self.height())
        sx = cx + (wx - self._cam_x) * self._scale
        sy = cy + (wz - self._cam_z) * self._scale
        return QPointF(sx, sy)

    def _s2w(self, pos: QPointF) -> tuple[float, float]:
        cx = 0.5 * float(self.width())
        cy = 0.5 * float(self.height())
        wx = self._cam_x + (pos.x() - cx) / max(self._scale, 1e-6)
        wz = self._cam_z + (pos.y() - cy) / max(self._scale, 1e-6)
        return (wx, wz)

    def _snap_world(self, wx: float, wz: float, *, modifiers: Qt.KeyboardModifier) -> tuple[float, float]:
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            return (round(wx, 1), round(wz, 1))
        step = self._grid_snap_mm
        return (round(wx / step) * step, round(wz / step) * step)

    def _pick_vertex(self, pos: QPointF, radius_px: float = 11.0) -> str:
        best_uid = ""
        best_d = radius_px
        for v in self.room.vertices:
            sp = self._w2s(v.x, v.z)
            d = math.hypot(sp.x() - pos.x(), sp.y() - pos.y())
            if d < best_d:
                best_d = d
                best_uid = v.uid
        return best_uid

    def _pick_wall(self, pos: QPointF, max_dist_px: float = 12.0) -> str:
        best_uid = ""
        best_d = max_dist_px
        for w in self.room.walls:
            info = self.room.wall_geometry(w)
            a = self._w2s(*info.start_xz)
            b = self._w2s(*info.end_xz)
            vx, vy = b.x() - a.x(), b.y() - a.y()
            l2 = vx * vx + vy * vy
            if l2 < 1e-6:
                continue
            t = max(0.0, min(1.0, ((pos.x() - a.x()) * vx + (pos.y() - a.y()) * vy) / l2))
            qx, qy = a.x() + t * vx, a.y() + t * vy
            d = math.hypot(pos.x() - qx, pos.y() - qy)
            if d < best_d:
                best_d = d
                best_uid = w.uid
        return best_uid

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            return
        pos = event.position()
        before = self._s2w(pos)
        factor = 1.15 if delta > 0 else (1.0 / 1.15)
        self._scale = max(0.008, min(3.0, self._scale * factor))
        after = self._s2w(pos)
        self._cam_x += before[0] - after[0]
        self._cam_z += before[1] - after[1]
        self.update()

    def mousePressEvent(self, event) -> None:
        pos = event.position()
        if event.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton):
            if self.draw_mode and event.button() == Qt.MouseButton.RightButton and self._draft_points:
                self._draft_points.pop()
                self.update()
                return
            self._panning = True
            self._pan_last_pos = pos
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return

        if event.button() != Qt.MouseButton.LeftButton:
            return

        if self.draw_mode:
            wx, wz = self._snap_world(*self._s2w(pos), modifiers=event.modifiers())
            # Если клик рядом с первой точкой при >=3 вершинах — замыкаем контур
            if len(self._draft_points) >= 3:
                first_sp = self._w2s(*self._draft_points[0])
                if math.hypot(first_sp.x() - pos.x(), first_sp.y() - pos.y()) <= 14.0:
                    pts = list(self._draft_points)
                    self._draft_points.clear()
                    self.draw_mode = False
                    self.setCursor(Qt.CursorShape.ArrowCursor)
                    self.polygon_drawn.emit(pts)
                    self.update()
                    return
            if self._draft_points:
                lx, lz = self._draft_points[-1]
                if math.hypot(wx - lx, wz - lz) < MIN_WALL_LENGTH_MM:
                    return
            self._draft_points.append((wx, wz))
            self.update()
            return

        v_uid = self._pick_vertex(pos)
        if v_uid:
            v = self.room.get_vertex(v_uid)
            if v is not None:
                self.selected_vertex_uid = v_uid
                self._dragging_vertex_uid = v_uid
                self._drag_origin_xz = (v.x, v.z)
                self.vertex_selected.emit(v_uid)
                self.update()
                return

        w_uid = self._pick_wall(pos)
        if w_uid:
            self.selected_wall_uid = w_uid
            self.selected_vertex_uid = ""
            self.wall_selected.emit(w_uid)
            self.update()

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        wx, wz = self._s2w(pos)
        self._hover_world = self._snap_world(wx, wz, modifiers=event.modifiers())
        self.cursor_coords_changed.emit(self._hover_world[0], self._hover_world[1])

        if self._panning and self._pan_last_pos is not None:
            dx = (pos.x() - self._pan_last_pos.x()) / max(self._scale, 1e-6)
            dy = (pos.y() - self._pan_last_pos.y()) / max(self._scale, 1e-6)
            self._cam_x -= dx
            self._cam_z -= dy
            self._pan_last_pos = pos
            self.update()
            return

        if self._dragging_vertex_uid:
            nx, nz = self._hover_world
            try:
                self.room.move_vertex(self._dragging_vertex_uid, nx, nz)
            except ValueError as exc:
                _log.debug("Позиция вершины при перетаскивании отклонена: %s", exc)
            self.update()
            return

        if self.draw_mode:
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if self._panning:
            self._panning = False
            self._pan_last_pos = None
            self.setCursor(Qt.CursorShape.CrossCursor if self.draw_mode else Qt.CursorShape.ArrowCursor)
            return
        if self._dragging_vertex_uid:
            uid = self._dragging_vertex_uid
            self._dragging_vertex_uid = ""
            v = self.room.get_vertex(uid)
            if v is not None and self._drag_origin_xz is not None:
                ox, oz = self._drag_origin_xz
                if math.hypot(v.x - ox, v.z - oz) > 0.1:
                    self.vertex_moved_finished.emit(uid, v.x, v.z)
            self._drag_origin_xz = None
            self.update()

    def paintEvent(self, event) -> None:
        t = current_theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.fillRect(self.rect(), QColor(t.bg_input))

        # 1. Координатная сетка
        self._draw_grid(p, t)

        # 2. Внутренний пол помещения
        poly_pts = self.room.ordered_polygon_xz()
        if len(poly_pts) >= 3:
            qpoly = QPolygonF([self._w2s(x, z) for x, z in poly_pts])
            floor_col = QColor(t.bg_panel)
            floor_col.setAlpha(185)
            p.setBrush(QBrush(floor_col))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawPolygon(qpoly)

        # 3. Препятствия
        for obs in self.room.obstacles:
            if not obs.visible:
                continue
            if obs.clearance_mm > 0.5:
                clr_poly = QPolygonF([self._w2s(x, z) for x, z in obstacle_world_corners_xz(obs, inflate_mm=obs.clearance_mm)])
                clr_pen = QPen(QColor(t.warning), 1.2, Qt.PenStyle.DashLine)
                p.setPen(clr_pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPolygon(clr_poly)
            obs_poly = QPolygonF([self._w2s(x, z) for x, z in obstacle_world_corners_xz(obs)])
            obs_fill = QColor(t.warning)
            obs_fill.setAlpha(70)
            p.setBrush(QBrush(obs_fill))
            p.setPen(QPen(QColor(t.warning), 1.6))
            p.drawPolygon(obs_poly)

        # 4. Стены, толщина, фактическая неровность и проёмы
        font_dim = QFont(self.font())
        font_dim.setPointSize(8)
        font_dim.setBold(True)
        p.setFont(font_dim)

        for w in self.room.walls:
            info = self.room.wall_geometry(w)
            x0, z0 = info.start_xz
            x1, z1 = info.end_xz
            ox, oz = info.outward_normal_xz
            tx, tz = info.tangent_xz
            nx, nz = info.inward_normal_xz
            thick = float(w.thickness_mm)

            is_sel = w.uid == self.selected_wall_uid
            shell = QPolygonF([
                self._w2s(x0, z0),
                self._w2s(x1, z1),
                self._w2s(x1 + ox * thick, z1 + oz * thick),
                self._w2s(x0 + ox * thick, z0 + oz * thick),
            ])
            wall_fill = QColor(t.accent if is_sel else t.border)
            wall_fill.setAlpha(110 if is_sel else 135)
            p.setBrush(QBrush(wall_fill))
            p.setPen(QPen(QColor(t.accent if is_sel else t.text_dim), 2.0 if is_sel else 1.2))
            p.drawPolygon(shell)

            # Если есть контрольные станции неровности — рисуем реальную искривлённую линию внутренней грани
            if w.deviation_stations:
                steps = max(12, int(math.ceil(info.length_mm / 150.0)))
                path = QPainterPath()
                mid_h = 0.5 * float(w.height_mm)
                for k in range(steps + 1):
                    s_val = info.length_mm * (k / steps)
                    off = self.room.evaluate_wall_offset(w, s_val, mid_h)
                    sp = self._w2s(x0 + tx * s_val + nx * off, z0 + tz * s_val + nz * off)
                    if k == 0:
                        path.moveTo(sp)
                    else:
                        path.lineTo(sp)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(t.warning), 2.0))
                p.drawPath(path)

            # Проёмы на стене
            for op in w.openings:
                s0 = float(op.offset_s_mm)
                s1 = s0 + float(op.width_mm)
                op_poly = QPolygonF([
                    self._w2s(x0 + tx * s0, z0 + tz * s0),
                    self._w2s(x0 + tx * s1, z0 + tz * s1),
                    self._w2s(x0 + tx * s1 + ox * thick, z0 + tz * s1 + oz * thick),
                    self._w2s(x0 + tx * s0 + ox * thick, z0 + tz * s0 + oz * thick),
                ])
                p.setBrush(QBrush(QColor(t.bg_input)))
                op_col = QColor(t.heading if op.kind == "window" else (t.accent_soft if op.kind == "door" else t.text_dim))
                p.setPen(QPen(op_col, 1.5))
                p.drawPolygon(op_poly)
                if op.kind == "door" and op.swing_angle_deg > 1.0:
                    sw = door_swing_geometry_xz(self.room, w, op)
                    h_pt = self._w2s(*sw["hinge_xz"])
                    o_pt = self._w2s(*sw["open_tip_xz"])
                    p.setPen(QPen(op_col, 1.8))
                    p.drawLine(h_pt, o_pt)
                    arc_path = QPainterPath()
                    for idx_a, ap in enumerate(sw["arc_points_xz"]):
                        sp_a = self._w2s(*ap)
                        if idx_a == 0:
                            arc_path.moveTo(sp_a)
                        else:
                            arc_path.lineTo(sp_a)
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.setPen(QPen(op_col, 1.2, Qt.PenStyle.DashLine))
                    p.drawPath(arc_path)

            # Подпись фактической длины стены
            mid_x = 0.5 * (x0 + x1) + ox * (thick + 140.0)
            mid_z = 0.5 * (z0 + z1) + oz * (thick + 140.0)
            sp_mid = self._w2s(mid_x, mid_z)
            lbl = f"{info.length_mm:.0f} мм"
            p.setPen(QColor(t.accent_soft if is_sel else t.text))
            p.drawText(QRectF(sp_mid.x() - 48, sp_mid.y() - 10, 96, 20), Qt.AlignmentFlag.AlignCenter, lbl)

        # 5. Узлы и подписи фактических углов (выделяем выбранный угол и непрямые углы != 90°)
        for _idx, v in enumerate(self.room.vertices, start=1):
            sp = self._w2s(v.x, v.z)
            is_v_sel = v.uid == self.selected_vertex_uid
            if is_v_sel:
                halo = QColor(t.accent)
                halo.setAlpha(65)
                p.setBrush(QBrush(halo))
                p.setPen(QPen(QColor(t.accent_soft), 1.4))
                p.drawEllipse(sp, 11.0, 11.0)
            r = 6.5 if is_v_sel else 4.8
            p.setBrush(QBrush(QColor(t.accent if is_v_sel else t.bg_panel)))
            p.setPen(QPen(QColor(t.accent_soft if is_v_sel else t.text), 1.8))
            p.drawEllipse(sp, r, r)

            if self.room.has_corner_angle(v.uid):
                ang = self.room.interior_angle_at_vertex(v.uid)
                is_non_90 = abs(ang - 90.0) > 0.2
                p.setPen(QColor(t.accent_soft if is_v_sel else (t.warning if is_non_90 else t.text_dim)))
                p.drawText(
                    QRectF(sp.x() + 9, sp.y() - 18, 66, 16),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    f"{ang:.1f}°",
                )

        # 6. Черновик ручного контура (в режиме рисования по точкам)
        if self.draw_mode and self._draft_points:
            p.setPen(QPen(QColor(t.accent_soft), 2.0))
            for i in range(len(self._draft_points) - 1):
                p.drawLine(self._w2s(*self._draft_points[i]), self._w2s(*self._draft_points[i + 1]))
            if self._hover_world is not None:
                last_pt = self._draft_points[-1]
                p.setPen(QPen(QColor(t.accent_soft), 1.5, Qt.PenStyle.DashLine))
                p.drawLine(self._w2s(*last_pt), self._w2s(*self._hover_world))
                seg_l = math.hypot(self._hover_world[0] - last_pt[0], self._hover_world[1] - last_pt[1])
                mp = self._w2s(0.5 * (last_pt[0] + self._hover_world[0]), 0.5 * (last_pt[1] + self._hover_world[1]))
                p.setPen(QColor(t.text_title))
                p.drawText(QRectF(mp.x() - 45, mp.y() - 20, 90, 18), Qt.AlignmentFlag.AlignCenter, f"{seg_l:.0f} мм")
            for idx_d, dp in enumerate(self._draft_points):
                sp_d = self._w2s(*dp)
                p.setBrush(QBrush(QColor(t.success if idx_d == 0 else t.accent)))
                p.setPen(QPen(QColor(t.text_title), 1.4))
                p.drawEllipse(sp_d, 5.5 if idx_d == 0 else 4.2, 5.5 if idx_d == 0 else 4.2)

        # Рамка области холста
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(t.border), 1.0))
        p.drawRect(QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0))

    def _draw_grid(self, p: QPainter, t) -> None:
        step = 500.0
        if step * self._scale < 22.0:
            step = 1000.0
        elif step * self._scale > 120.0:
            step = 100.0
        tl = self._s2w(QPointF(0.0, 0.0))
        br = self._s2w(QPointF(float(self.width()), float(self.height())))
        x_start = math.floor(min(tl[0], br[0]) / step) * step
        x_end = math.ceil(max(tl[0], br[0]) / step) * step
        z_start = math.floor(min(tl[1], br[1]) / step) * step
        z_end = math.ceil(max(tl[1], br[1]) / step) * step

        grid_col = QColor(t.border)
        grid_col.setAlpha(95)
        p.setPen(QPen(grid_col, 1.0))
        x = x_start
        while x <= x_end:
            sx = self._w2s(x, 0.0).x()
            p.drawLine(QPointF(sx, 0.0), QPointF(sx, float(self.height())))
            x += step
        z = z_start
        while z <= z_end:
            sy = self._w2s(0.0, z).y()
            p.drawLine(QPointF(0.0, sy), QPointF(float(self.width()), sy))
            z += step

        # Оси начала координат (0, 0)
        o = self._w2s(0.0, 0.0)
        p.setPen(QPen(QColor(t.error), 1.2))
        p.drawLine(o, QPointF(o.x() + 36.0, o.y()))
        p.setPen(QPen(QColor(t.accent_soft), 1.2))
        p.drawLine(o, QPointF(o.x(), o.y() + 36.0))


class SnapProductToWallDialog(QDialog):
    """Диалог привязки выбранного изделия к стене помещения с точным отступом."""

    def __init__(self, room: RoomFrame, product: PlacedProduct, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Привязать к стене: {product.name}")
        self.setMinimumWidth(400)
        self._room = room
        self._product = product

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(8)

        self.wall_combo = QComboBox(self)
        default_wall = find_nearest_wall_for_product(room, product)
        default_idx = 0
        for idx, w in enumerate(room.walls):
            info = room.wall_geometry(w)
            self.wall_combo.addItem(f"{w.name} ({info.length_mm:.0f} мм)", w.uid)
            if default_wall is not None and w.uid == default_wall.uid:
                default_idx = idx
        self.wall_combo.setCurrentIndex(default_idx)

        self.offset_spin = _make_spin(product.wall_offset_mm, 0.0, 5000.0, step=5.0)
        self.center_cb = QCheckBox("Отцентрировать вдоль стены", self)
        self.center_cb.setChecked(True)
        self.s_spin = _make_spin(0.0, 0.0, MAX_WALL_LENGTH_MM, step=50.0)
        self.s_spin.setEnabled(False)
        self.center_cb.toggled.connect(lambda checked: self.s_spin.setEnabled(not checked))
        self.elev_spin = _make_spin(max(0.0, product.y - room.floor_elevation_mm), 0.0, 10000.0, step=50.0)

        form.addRow("Стена привязки:", self.wall_combo)
        form.addRow("Монтажный отступ:", self.offset_spin)
        form.addRow("", self.center_cb)
        form.addRow("Отступ вдоль стены (s):", self.s_spin)
        form.addRow("Высота установки от пола:", self.elev_spin)
        root.addLayout(form)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        ok_btn = bb.button(QDialogButtonBox.StandardButton.Ok)
        cancel_btn = bb.button(QDialogButtonBox.StandardButton.Cancel)
        if ok_btn is not None:
            ok_btn.setText("Привязать")
        if cancel_btn is not None:
            cancel_btn.setText("Отмена")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        root.addWidget(bb)

    def get_snap_params(self) -> dict:
        return {
            "wall_uid": str(self.wall_combo.currentData() or ""),
            "offset_mm": float(self.offset_spin.value()),
            "s_position_mm": None if self.center_cb.isChecked() else float(self.s_spin.value()),
            "elevation_y_mm": float(self.elev_spin.value()),
        }


class WallGapReportDialog(QDialog):
    """Окно многоточечного анализа зазоров между выбранным изделием и неровной стеной."""

    def __init__(self, workspace: RoomWorkspace, product: PlacedProduct, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Анализ зазоров до стены — {product.name}")
        self.setMinimumSize(560, 420)
        self._workspace = workspace
        self._product = product
        self.last_report: WallGapReport | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        top = QFormLayout()
        self.wall_combo = QComboBox(self)
        nearest = find_nearest_wall_for_product(workspace.room_frame, product)
        def_idx = 0
        for idx, w in enumerate(workspace.room_frame.walls):
            self.wall_combo.addItem(f"{w.name} (замеров неровности: {len(w.deviation_stations)})", w.uid)
            if nearest is not None and w.uid == nearest.uid:
                def_idx = idx
        self.wall_combo.setCurrentIndex(def_idx)
        self.wall_combo.currentIndexChanged.connect(self._recompute)

        self.allowed_spin = _make_spin(workspace.allowed_gap_mm, 0.0, 200.0, step=1.0)
        self.allowed_spin.valueChanged.connect(self._recompute)

        top.addRow("Стена для замера:", self.wall_combo)
        top.addRow("Допустимый зазор:", self.allowed_spin)
        root.addLayout(top)

        self._summary_box = QLabel("", self)
        self._summary_box.setWordWrap(True)
        root.addWidget(self._summary_box)

        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(["Точка замера", "Отклонение стены, мм", "Зазор, мм", "Статус"])
        vhdr = self.table.verticalHeader()
        if vhdr is not None:
            vhdr.setVisible(False)
        hhdr = self.table.horizontalHeader()
        if hhdr is not None:
            hhdr.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.table, 1)

        self._note_lbl = QLabel(
            "Анализ носит справочный характер: размеры изделия не изменяются автоматически.",
            self,
        )
        self._note_lbl.setWordWrap(True)
        root.addWidget(self._note_lbl)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        close_btn = bb.button(QDialogButtonBox.StandardButton.Close)
        if close_btn is not None:
            close_btn.setText("Закрыть")
        bb.rejected.connect(self.accept)
        root.addWidget(bb)

        self._recompute()

    def _recompute(self) -> None:
        t = current_theme()
        wall_uid = str(self.wall_combo.currentData() or "")
        if not wall_uid:
            return
        rep = measure_product_wall_gaps(
            self._workspace.room_frame,
            self._product,
            wall_uid,
            samples_w=3,
            samples_h=3,
            allowed_gap_mm=self.allowed_spin.value(),
            tolerance_mm=self._workspace.collision_tolerance_mm,
        )
        self.last_report = rep
        self._workspace.allowed_gap_mm = float(self.allowed_spin.value())

        col = t.error if rep.has_collision else (t.warning if rep.has_excess_gap else t.success)
        self._summary_box.setText(rep.format_summary())
        self._summary_box.setStyleSheet(f"color: {col}; font-weight: 600;")
        self._note_lbl.setStyleSheet(f"color: {t.text_dim}; font-size: 11px;")

        status_map = {
            "collision": "Пересечение со стеной",
            "excess_gap": "Зазор > допуска",
            "ok": "В допуске",
        }
        self.table.setRowCount(len(rep.samples))
        for row, smp in enumerate(rep.samples):
            self.table.setItem(row, 0, QTableWidgetItem(smp.label))
            self.table.setItem(row, 1, QTableWidgetItem(f"{smp.wall_offset_mm:+.1f}"))
            self.table.setItem(row, 2, QTableWidgetItem(f"{smp.gap_mm:.1f}"))
            st_item = QTableWidgetItem(status_map.get(smp.status, smp.status))
            if smp.status == "collision":
                st_item.setForeground(QColor(t.error))
            elif smp.status == "excess_gap":
                st_item.setForeground(QColor(t.warning))
            else:
                st_item.setForeground(QColor(t.success))
            self.table.setItem(row, 3, st_item)
