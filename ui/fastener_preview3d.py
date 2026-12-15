"""3D-предпросмотр Конструктора параметрической фурнитуры."""

from __future__ import annotations
import math
from pathlib import Path
from PyQt6.QtCore import (
    Qt,
    QRectF,
)
from PyQt6.QtGui import (
    QColor,
    QPainter,
    QPen,
    QBrush,
    QFont,
)
from PyQt6.QtWidgets import (
    QSizePolicy,
    QWidget,
)
from domain.fastener_constructor import (
    ConfirmatParams,
    CornerBracketParams,
    DoubleMinifixParams,
    DowelParams,
    EccentricParams,
    HingeParams,
    ShelfPinParams,
    corner_bracket_row_offsets,
)
from ui.fastener_preview3d_double import build_double_minifix_preview_geometry
from ui.theme import current_theme

_ICONS = Path(__file__).resolve().parent / "icons" / "fasteners"
_SCHEME_FILES_BY_TYPE: dict[str, tuple[str, ...]] = {
    "hinge": ("hinge_scheme1.svg", "hinge_scheme2.svg"),
    "confirmat": ("group.svg", "group2.svg"),
    "minifix": ("minifix_scheme1.svg", "minifix_scheme2.svg"),
    "double_minifix": ("double_minifix_scheme1.svg",),
    "dowel": ("dowel_scheme1.svg", "dowel_scheme2.svg"),
    "shelf_pin": ("shelf_pin_scheme1.svg",),
    "corner_bracket": ("corner_bracket_scheme1.svg", "corner_bracket_scheme2.svg"),
}


class ConfirmatPreview3D(QWidget):
    """Интерактивный 3D-предпросмотр конфирмата между двумя панелями.

    ЛКМ + перетаскивание — вращение, колесо — масштаб, двойной клик — сброс вида.
    Рисуется через QPainter с сортировкой граней по глубине.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(280, 240)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("ЛКМ — вращать · колесо — масштаб · двойной клик — сброс")

        self._params: (
            ConfirmatParams
            | EccentricParams
            | DoubleMinifixParams
            | DowelParams
            | HingeParams
            | ShelfPinParams
            | CornerBracketParams
        ) = ConfirmatParams()
        self._panel_thickness = 16.0
        self._hinge_preview_mode: str = "90"
        self._double_minifix_preview_mode: str = "butt"
        # Камера: углы в градусах, zoom
        self._yaw = 35.0
        self._pitch = 25.0
        self._zoom = 1.0
        self._drag_pos: tuple[float, float] | None = None
        self._theme_name: str = ""
        self._apply_theme_colors()

    def set_params(
        self,
        p: (
            ConfirmatParams
            | EccentricParams
            | DoubleMinifixParams
            | DowelParams
            | HingeParams
            | ShelfPinParams
            | CornerBracketParams
        ),
        *,
        panel_thickness: float | None = None,
    ) -> None:
        self._params = p
        if panel_thickness is not None:
            self._panel_thickness = max(4.0, float(panel_thickness))
        self.update()

    def set_hinge_mode(self, mode: str) -> None:
        """Переключает режим 3D-предпросмотра петли: ``'90'`` (обычная) или ``'180'`` (терминальная)."""
        norm = "180" if str(mode).strip() == "180" else "90"
        if norm != self._hinge_preview_mode:
            self._hinge_preview_mode = norm
            self.update()

    def set_double_minifix_mode(self, mode: str) -> None:
        """Переключает режим 3D-предпросмотра двойной стяжки: ``'butt'`` или ``'partition'``."""
        norm = "partition" if str(mode).strip() == "partition" else "butt"
        if norm != self._double_minifix_preview_mode:
            self._double_minifix_preview_mode = norm
            self.update()

    def refresh_theme(self) -> None:
        """Обновляет палитру 3D-предпросмотра при смене светлой/тёмной темы."""
        self._apply_theme_colors()
        self.update()

    def _apply_theme_colors(self) -> None:
        """Фон и цвета модели под текущую тему — приглушённый зелёный, без «кислоты»."""
        c = current_theme()
        self._theme_name = c.name
        if c.name == "dark":
            self._bg = QColor(c.bg_alt)
            # Приглушённый success/heading, без неонового #4AD06E
            self._panel = QColor(0x3D, 0x8F, 0x6A, 160)
            self._panel_edge = QColor(0x2F, 0x6E, 0x52)
            self._screw = QColor(0x5A, 0xA8, 0x7A)
            self._screw_edge = QColor(0x3A, 0x7A, 0x58)
            self._dim = QColor(c.text)
            self._hint = QColor(c.text_dim)
        else:
            self._bg = QColor(c.bg_panel)
            self._panel = QColor(0x3A, 0x8A, 0x5C, 150)
            self._panel_edge = QColor(0x2A, 0x6A, 0x48)
            self._screw = QColor(0x2E, 0x7A, 0x52)
            self._screw_edge = QColor(0x1E, 0x5A, 0x3C)
            self._dim = QColor(c.text)
            self._hint = QColor(c.text_dim)

    # ── mouse / wheel ───────────────────────────────────────────────

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = (event.position().x(), event.position().y())
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            x, y = event.position().x(), event.position().y()
            dx = x - self._drag_pos[0]
            dy = y - self._drag_pos[1]
            self._yaw += dx * 0.45
            self._pitch = max(-80.0, min(80.0, self._pitch + dy * 0.45))
            self._drag_pos = (x, y)
            self.update()
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._yaw = 35.0
            self._pitch = 25.0
            self._zoom = 1.0
            self.update()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event) -> None:  # noqa: N802
        delta = event.angleDelta().y()
        if delta:
            factor = 1.1 if delta > 0 else 1 / 1.1
            self._zoom = max(0.4, min(3.0, self._zoom * factor))
            self.update()
            event.accept()
        else:
            super().wheelEvent(event)

    # ── projection ──────────────────────────────────────────────────

    def _project(self, x: float, y: float, z: float, cx: float, cy: float, scale: float):
        """Поворот (yaw/pitch) + простая перспективная проекция → (sx, sy, depth)."""
        yaw = math.radians(self._yaw)
        pitch = math.radians(self._pitch)
        # yaw around Y
        cos_y, sin_y = math.cos(yaw), math.sin(yaw)
        x1 = x * cos_y + z * sin_y
        z1 = -x * sin_y + z * cos_y
        y1 = y
        # pitch around X
        cos_p, sin_p = math.cos(pitch), math.sin(pitch)
        y2 = y1 * cos_p - z1 * sin_p
        z2 = y1 * sin_p + z1 * cos_p
        x2 = x1
        # orthographic-ish with slight perspective
        s = scale * self._zoom
        return cx + x2 * s, cy - y2 * s, z2

    # ── paint ───────────────────────────────────────────────────────

    def paintEvent(self, _event) -> None:  # noqa: N802
        from PyQt6.QtGui import QPolygonF
        from PyQt6.QtCore import QPointF

        if self._theme_name != current_theme().name:
            self._apply_theme_colors()

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), self._bg)

        w, h = self.width(), self.height()
        cx, cy = w * 0.5, h * 0.52
        # Базовый масштаб от размера виджета (мм → px при zoom=1)
        base_scale = min(w, h) / 160.0

        pr = self._params
        t = max(4.0, float(self._panel_thickness))  # толщина панелей, мм

        faces: list[tuple[float, list[tuple[float, float]], QColor, QColor]] = []

        def add_box(x0, y0, z0, dx, dy, dz, fill: QColor, edge: QColor) -> None:
            corners = [
                (x0, y0, z0),
                (x0 + dx, y0, z0),
                (x0 + dx, y0 + dy, z0),
                (x0, y0 + dy, z0),
                (x0, y0, z0 + dz),
                (x0 + dx, y0, z0 + dz),
                (x0 + dx, y0 + dy, z0 + dz),
                (x0, y0 + dy, z0 + dz),
            ]
            proj = [self._project(c[0], c[1], c[2], cx, cy, base_scale) for c in corners]
            face_idx = [
                (0, 1, 2, 3), (4, 5, 6, 7),
                (0, 1, 5, 4), (3, 2, 6, 7),
                (0, 3, 7, 4), (1, 2, 6, 5),
            ]
            normals = [
                (0, 0, -1), (0, 0, 1),
                (0, -1, 0), (0, 1, 0),
                (-1, 0, 0), (1, 0, 0),
            ]
            light = (0.35, 0.75, 0.45)
            light_len = math.sqrt(sum(v * v for v in light))
            for fi, idx in enumerate(face_idx):
                pts2 = [(proj[i][0], proj[i][1]) for i in idx]
                depth = sum(proj[i][2] for i in idx) / 4.0
                nx, ny, nz = normals[fi]
                yaw = math.radians(self._yaw)
                pitch = math.radians(self._pitch)
                cos_y, sin_y = math.cos(yaw), math.sin(yaw)
                nx1 = nx * cos_y + nz * sin_y
                nz1 = -nx * sin_y + nz * cos_y
                ny1 = ny
                cos_p, sin_p = math.cos(pitch), math.sin(pitch)
                ny2 = ny1 * cos_p - nz1 * sin_p
                nz2 = ny1 * sin_p + nz1 * cos_p
                nx2 = nx1
                if nz2 < -0.05:
                    continue
                ndot = (nx2 * light[0] + ny2 * light[1] + nz2 * light[2]) / light_len
                shade = 0.55 + 0.45 * max(0.0, ndot)
                col = QColor(
                    min(255, int(fill.red() * shade)),
                    min(255, int(fill.green() * shade)),
                    min(255, int(fill.blue() * shade)),
                    fill.alpha(),
                )
                faces.append((depth, pts2, col, edge))

        def add_cylinder(x0, y0, z0, length_mm, radius, fill, edge, n=14) -> None:
            """Цилиндр вдоль +X, ось в (y0,z0)."""
            if length_mm <= 0.01 or radius <= 0.05:
                return
            rings = []
            for end in (0.0, length_mm):
                ring = []
                for i in range(n):
                    a = 2 * math.pi * i / n
                    yy = y0 + radius * math.sin(a)
                    zz = z0 + radius * math.cos(a)
                    ring.append(self._project(x0 + end, yy, zz, cx, cy, base_scale))
                rings.append(ring)
            for i in range(n):
                j = (i + 1) % n
                r0, r1 = rings[0], rings[1]
                pts2 = [
                    (r0[i][0], r0[i][1]),
                    (r0[j][0], r0[j][1]),
                    (r1[j][0], r1[j][1]),
                    (r1[i][0], r1[i][1]),
                ]
                depth = (r0[i][2] + r0[j][2] + r1[j][2] + r1[i][2]) / 4.0
                shade = 0.62 + 0.38 * abs(math.cos(2 * math.pi * i / n))
                col = QColor(
                    min(255, int(fill.red() * shade)),
                    min(255, int(fill.green() * shade)),
                    min(255, int(fill.blue() * shade)),
                    fill.alpha(),
                )
                faces.append((depth, pts2, col, edge))
            for ring in rings:
                pts2 = [(pt[0], pt[1]) for pt in ring]
                depth = sum(pt[2] for pt in ring) / len(ring)
                col = QColor(fill).lighter(108)
                faces.append((depth, pts2, col, edge))

        def add_cylinder_y(cx0, y0, z0, length_y, radius, fill, edge, n=16) -> None:
            """Вертикальный цилиндр вдоль +Y (корпус эксцентрика D2×H2), ось в (cx0, z0)."""
            if length_y <= 0.01 or radius <= 0.05:
                return
            rings = []
            for end in (0.0, length_y):
                ring = []
                for i in range(n):
                    a = 2 * math.pi * i / n
                    xx = cx0 + radius * math.cos(a)
                    zz = z0 + radius * math.sin(a)
                    ring.append(self._project(xx, y0 + end, zz, cx, cy, base_scale))
                rings.append(ring)
            for i in range(n):
                j = (i + 1) % n
                r0, r1 = rings[0], rings[1]
                pts2 = [
                    (r0[i][0], r0[i][1]),
                    (r0[j][0], r0[j][1]),
                    (r1[j][0], r1[j][1]),
                    (r1[i][0], r1[i][1]),
                ]
                depth = (r0[i][2] + r0[j][2] + r1[j][2] + r1[i][2]) / 4.0
                shade = 0.58 + 0.42 * abs(math.cos(2 * math.pi * i / n - 0.6))
                col = QColor(
                    min(255, int(fill.red() * shade)),
                    min(255, int(fill.green() * shade)),
                    min(255, int(fill.blue() * shade)),
                    fill.alpha(),
                )
                faces.append((depth, pts2, col, edge))
            for ring in rings:
                pts2 = [(pt[0], pt[1]) for pt in ring]
                depth = sum(pt[2] for pt in ring) / len(ring)
                col = QColor(fill).lighter(110)
                faces.append((depth, pts2, col, edge))

        def add_cylinder_z(cx0, cy0, z0, length_z, radius, fill, edge, n=16) -> None:
            """Цилиндр вдоль +Z (чашка/планка петли 180°), ось в (cx0, cy0)."""
            if length_z <= 0.01 or radius <= 0.05:
                return
            rings = []
            for end in (0.0, length_z):
                ring = []
                for i in range(n):
                    a = 2 * math.pi * i / n
                    xx = cx0 + radius * math.cos(a)
                    yy = cy0 + radius * math.sin(a)
                    ring.append(self._project(xx, yy, z0 + end, cx, cy, base_scale))
                rings.append(ring)
            for i in range(n):
                j = (i + 1) % n
                r0, r1 = rings[0], rings[1]
                pts2 = [
                    (r0[i][0], r0[i][1]),
                    (r0[j][0], r0[j][1]),
                    (r1[j][0], r1[j][1]),
                    (r1[i][0], r1[i][1]),
                ]
                depth = (r0[i][2] + r0[j][2] + r1[j][2] + r1[i][2]) / 4.0
                shade = 0.58 + 0.42 * abs(math.cos(2 * math.pi * i / n - 0.5))
                col = QColor(
                    min(255, int(fill.red() * shade)),
                    min(255, int(fill.green() * shade)),
                    min(255, int(fill.blue() * shade)),
                    fill.alpha(),
                )
                faces.append((depth, pts2, col, edge))
            for ring in rings:
                pts2 = [(pt[0], pt[1]) for pt in ring]
                depth = sum(pt[2] for pt in ring) / len(ring)
                col = QColor(fill).lighter(110)
                faces.append((depth, pts2, col, edge))

        def add_cone(x0, y0, z0, length_mm, radius, fill, edge, n=12) -> None:
            tip = self._project(x0 + length_mm, y0, z0, cx, cy, base_scale)
            ring = []
            for i in range(n):
                a = 2 * math.pi * i / n
                yy = y0 + radius * math.sin(a)
                zz = z0 + radius * math.cos(a)
                ring.append(self._project(x0, yy, zz, cx, cy, base_scale))
            for i in range(n):
                j = (i + 1) % n
                pts2 = [
                    (ring[i][0], ring[i][1]),
                    (ring[j][0], ring[j][1]),
                    (tip[0], tip[1]),
                ]
                depth = (ring[i][2] + ring[j][2] + tip[2]) / 3.0
                shade = 0.58 + 0.42 * abs(math.cos(2 * math.pi * i / n))
                col = QColor(
                    min(255, int(fill.red() * shade)),
                    min(255, int(fill.green() * shade)),
                    min(255, int(fill.blue() * shade)),
                    fill.alpha(),
                )
                faces.append((depth, pts2, col, edge))

        # Отверстия: чуть темнее / контрастнее панелей (вырезы)
        hole_fill = QColor(self._bg)
        if hole_fill.lightness() > 140:
            hole_fill = QColor(0x30, 0x30, 0x30, 200)
        else:
            hole_fill = QColor(0x10, 0x10, 0x10, 210)
        hole_edge = QColor(self._panel_edge).darker(130)

        if isinstance(pr, HingeParams):
            # ── 3D-геометрия петли (90° обычная или 180° терминальная для фальш-панели) ──
            d_cup = max(float(pr.d), 0.0)
            h_cup = max(float(pr.h), 0.0)
            y_cup = max(float(pr.y), 0.0)
            d1 = max(float(pr.d1), 0.0)
            h1 = max(float(pr.h1), 0.0)
            y1 = float(pr.y1)
            a1 = max(float(pr.a1), 0.0)
            d2 = max(float(pr.d2), 0.0)
            h2 = max(float(pr.h2), 0.0)
            a2 = max(float(pr.a2), 0.0)
            x1 = max(float(pr.x1), 0.0)
            x2 = max(float(pr.x2), 0.0)
            x3 = max(float(pr.x3), 0.0)
            d3 = max(float(pr.d3), 0.0)
            h3 = max(float(pr.h3), 0.0)

            has_cup = d_cup > 0.05 and h_cup > 0.05
            has_cup_screws = d1 > 0.05 and h1 > 0.05
            has_plate = d2 > 0.05 and h2 > 0.05
            has_center = d3 > 0.05 and h3 > 0.05 and x2 > 0.05

            h_cup_vis = min(h_cup, t) if has_cup else 0.0
            h1_vis = min(h1, t) if has_cup_screws else 0.0
            h2_vis = min(h2, t) if has_plate else 0.0
            h3_vis = min(h3, t) if has_center else 0.0

            plate_pts: list[tuple[float, float, float, float]] = []
            if has_plate:
                if x1 > 0.05:
                    plate_pts.append((x1, 0.0, d2, h2_vis))
                if x3 > 0.05:
                    plate_pts.append((x3, 0.0, d2, h2_vis))
                if x2 > 0.05:
                    if a2 > 0.05:
                        plate_pts.append((x2, +0.5 * a2, d2, h2_vis))
                        plate_pts.append((x2, -0.5 * a2, d2, h2_vis))
                    else:
                        plate_pts.append((x2, 0.0, d2, h2_vis))
            if has_center:
                plate_pts.append((x2, 0.0, d3, h3_vis))

            max_x = max([x1, x2, x3, 37.0])
            span_z = max(62.0, d_cup + 20.0, a1 + 16.0, a2 + 18.0)

            if self._hinge_preview_mode == "180":
                # 180°: две компланарные панели (фальш-панель слева + фасад справа) с зазором 2 мм
                gap_mm = 2.0
                false_w = max(max_x + 18.0, 52.0)
                fac_w = max(y_cup + d_cup * 0.5 + max(0.0, y1) + 14.0, 56.0)
                ox = -0.5 * (fac_w - false_w)

                # Фальш-панель: x ∈ [-false_w, 0], y ∈ [-span_z/2, span_z/2], z ∈ [-t, 0]
                add_box(ox - false_w, -span_z * 0.5, -t, false_w, span_z, t, self._panel, self._panel_edge)
                # Фасад: x ∈ [gap_mm, gap_mm + fac_w]
                add_box(ox + gap_mm, -span_z * 0.5, -t, fac_w, span_z, t, self._panel, self._panel_edge)

                # Чашка и винты чашки на фасаде (Y от кромки фальш-панели x=0 через зазор)
                cup_x = ox + y_cup
                if has_cup:
                    add_cylinder_z(cup_x, 0.0, -h_cup_vis, h_cup_vis, d_cup * 0.5, hole_fill, hole_edge, n=22)
                    add_cylinder_z(cup_x, 0.0, -h_cup_vis, h_cup_vis, d_cup * 0.47, self._screw, self._screw_edge, n=22)
                if has_cup_screws:
                    sx = cup_x + y1
                    screw_ys = (+0.5 * a1, -0.5 * a1) if a1 > 0.05 else (0.0,)
                    for sy in screw_ys:
                        add_cylinder_z(sx, sy, -h1_vis, h1_vis, d1 * 0.5, hole_fill, hole_edge, n=12)
                        add_cylinder_z(sx, sy, -h1_vis, h1_vis, d1 * 0.46, self._screw, self._screw_edge, n=12)

                # Ответная планка на фальш-панели (X1/X2/X3 влево от кромки x=0)
                for px_off, py_off, pd, ph in plate_pts:
                    px = ox - px_off
                    add_cylinder_z(px, py_off, -ph, ph, pd * 0.5, hole_fill, hole_edge, n=12)
                    add_cylinder_z(px, py_off, -ph, ph, pd * 0.46, self._screw, self._screw_edge, n=12)

                mode_txt = "180° фальш-панель"
            else:
                # 90°: вертикальный фасад слева (x ∈ [-t, 0]) + горизонтальная боковина справа (y ∈ [-t, 0])
                fac_top = max(y_cup - t + d_cup * 0.5 + max(0.0, y1) + 12.0, 44.0)
                fac_h = fac_top + t
                body_len = max(max_x + 18.0, 64.0)
                ox = -0.32 * body_len
                oy = -0.22 * fac_h

                # Фасад: внутренняя пласть на x = ox, кромка навески на y = oy - t
                add_box(ox - t, oy - t, -span_z * 0.5, t, fac_h, span_z, self._panel, self._panel_edge)
                # Боковина корпуса: передний торец на x = ox, внутренняя пласть на y = oy
                add_box(ox, oy - t, -span_z * 0.5, body_len, t, span_z, self._panel, self._panel_edge)

                cup_y = oy - t + y_cup
                if has_cup:
                    add_cylinder(ox - h_cup_vis, cup_y, 0.0, h_cup_vis, d_cup * 0.5, hole_fill, hole_edge, n=22)
                    add_cylinder(ox - h_cup_vis, cup_y, 0.0, h_cup_vis, d_cup * 0.47, self._screw, self._screw_edge, n=22)
                if has_cup_screws:
                    sy = cup_y + y1
                    screw_zs = (+0.5 * a1, -0.5 * a1) if a1 > 0.05 else (0.0,)
                    for sz in screw_zs:
                        add_cylinder(ox - h1_vis, sy, sz, h1_vis, d1 * 0.5, hole_fill, hole_edge, n=12)
                        add_cylinder(ox - h1_vis, sy, sz, h1_vis, d1 * 0.46, self._screw, self._screw_edge, n=12)

                for px_off, pz_off, pd, ph in plate_pts:
                    px = ox + px_off
                    add_cylinder_y(px, oy - ph, pz_off, ph, pd * 0.5, hole_fill, hole_edge, n=12)
                    add_cylinder_y(px, oy - ph, pz_off, ph, pd * 0.46, self._screw, self._screw_edge, n=12)

                mode_txt = "90° обычная"

            label_line1 = f"D={pr.d:g}×H={pr.h:g} · Y={pr.y:g} · D2={pr.d2:g}×H2={pr.h2:g}"
            x_parts: list[str] = []
            if x1 > 0.05:
                x_parts.append(f"X1={pr.x1:g}")
            if x2 > 0.05:
                x_parts.append(f"X2={pr.x2:g}")
            if x3 > 0.05:
                x_parts.append(f"X3={pr.x3:g}")
            if a2 > 0.05 and x2 > 0.05:
                x_parts.append(f"A2={pr.a2:g}")
            if x_parts:
                label_line1 += " · " + " ".join(x_parts)
            label_line2 = f"{mode_txt} · Плита t={t:g} мм · отверстий планки: {len(plate_pts)}"
        elif isinstance(pr, EccentricParams):
            # ── 3D-геометрия эксцентриковой стяжки ──────────────────
            # Панель A: вертикальная стойка слева, толщина по X (x ∈ [-t, 0])
            # Панель B: горизонтальная полка справа, толщина по Y (y ∈ [-t/2, t/2])
            d1 = max(float(pr.d1), 0.0)
            h1 = max(float(pr.h1), 0.0)
            d_sh = max(float(pr.d), 0.0)
            h_sh = max(float(pr.h), 0.0)
            d2 = max(float(pr.d2), 0.0)
            h2 = max(float(pr.h2), 0.0)
            x_cam = max(float(pr.x), 0.0)
            y_off = float(pr.y)
            a_off = float(pr.a)

            has_face = d1 > 0.05 and h1 > 0.05
            has_edge = d_sh > 0.05 and h_sh > 0.05
            has_cam = d2 > 0.05 and h2 > 0.05

            stand_h = max(84.0, t * 4.5)
            stand_w = max(36.0, d2 * 2.2, d1 * 2.0)
            shelf_len = max(
                (h_sh + 14.0) if has_edge else 0.0,
                (x_cam + d2 * 0.5 + 14.0) if has_cam else 0.0,
                54.0,
            )

            panel_a = (-t, -stand_h * 0.5, -stand_w * 0.5, t, stand_h, stand_w)
            panel_b = (0.0, -t * 0.5, -stand_w * 0.5, shelf_len, t, stand_w)

            add_box(*panel_a, self._panel, self._panel_edge)
            add_box(*panel_b, self._panel, self._panel_edge)

            # Ось штока в полке B на высоте Y от нижней пласти полки (y = -t/2 + Y)
            y_axis = -t * 0.5 + y_off
            y_pin = y_axis - a_off
            h1_vis = min(h1, t) if has_face else 0.0
            h2_vis = min(h2, t) if has_cam else 0.0

            # Вырезы отверстий (рисуем только активные с диаметром > 0 и глубиной > 0)
            if has_face:
                add_cylinder(-h1_vis, y_pin, 0.0, h1_vis, d1 * 0.5, hole_fill, hole_edge)
            if has_edge:
                add_cylinder(0.0, y_axis, 0.0, h_sh, d_sh * 0.5, hole_fill, hole_edge)
            if has_cam:
                add_cylinder_y(x_cam, -t * 0.5, 0.0, h2_vis, d2 * 0.5, hole_fill, hole_edge)

            # Тело крепежа: активные элементы (шпилька в A / шток в B / чашка эксцентрика D2×H2)
            if has_face:
                add_cylinder(-h1_vis, y_pin, 0.0, h1_vis, d1 * 0.46, self._screw, self._screw_edge)
            if has_edge:
                shaft_len = min(h_sh, x_cam) if (has_cam and x_cam > 0.1) else h_sh
                add_cylinder(0.0, y_axis, 0.0, shaft_len, d_sh * 0.46, self._screw, self._screw_edge)
            if has_cam:
                add_cylinder_y(
                    x_cam,
                    -t * 0.5,
                    0.0,
                    h2_vis,
                    d2 * 0.48,
                    self._screw,
                    self._screw_edge,
                )

            label_line1 = (
                f"D1={pr.d1:g}×H1={pr.h1:g} · D={pr.d:g}×H={pr.h:g}"
                f" · D2={pr.d2:g}×H2={pr.h2:g} · X={pr.x:g} · Y={pr.y:g}"
            )
            if pr.a or pr.has_formula("a"):
                label_line1 += f" · A={pr.a:g}"
            parts_info: list[str] = [f"Плита t={t:g} мм"]
            if has_face:
                parts_info.append(f"пласть {h1_vis:g} мм")
            if has_edge:
                parts_info.append(f"торец {h_sh:g} мм")
            if has_cam:
                parts_info.append(f"чашка на X={x_cam:g} мм")
            label_line2 = " · ".join(parts_info)
        elif isinstance(pr, DoubleMinifixParams):
            label_line1, label_line2 = build_double_minifix_preview_geometry(
                pr,
                panel_thickness=t,
                preview_mode=self._double_minifix_preview_mode,
                add_box=add_box,
                add_cylinder=add_cylinder,
                add_cylinder_y=add_cylinder_y,
                add_cylinder_z=add_cylinder_z,
                panel_color=self._panel,
                panel_edge=self._panel_edge,
                screw_color=self._screw,
                screw_edge=self._screw_edge,
                hole_fill=hole_fill,
                hole_edge=hole_edge,
            )
        elif isinstance(pr, DowelParams):
            # ── 3D-геометрия шканта (стойка + полка + цилиндрический шкант со швом на x=0) ─
            d_dia = max(float(pr.d), 0.0)
            h_tot = max(float(pr.h), 0.0)
            h1 = max(float(pr.h1), 0.0)
            h2 = max(float(pr.h2), 0.0)
            y_off = float(pr.y)

            has_face = d_dia > 0.05 and h1 > 0.05
            has_edge = d_dia > 0.05 and h2 > 0.05

            stand_h = max(84.0, t * 4.5)
            stand_w = max(36.0, d_dia * 3.5)
            shelf_len = max((h2 + 16.0) if has_edge else 0.0, 54.0)

            panel_a = (-t, -stand_h * 0.5, -stand_w * 0.5, t, stand_h, stand_w)
            panel_b = (0.0, -t * 0.5, -stand_w * 0.5, shelf_len, t, stand_w)

            add_box(*panel_a, self._panel, self._panel_edge)
            add_box(*panel_b, self._panel, self._panel_edge)

            y_axis = -t * 0.5 + y_off
            h1_vis = min(h1, t) if has_face else 0.0
            h2_vis = h2 if has_edge else 0.0

            # Вырезы отверстий в пласти (H1) и в торце (H2)
            if has_face:
                add_cylinder(-h1_vis, y_axis, 0.0, h1_vis, d_dia * 0.5, hole_fill, hole_edge)
            if has_edge:
                add_cylinder(0.0, y_axis, 0.0, h2_vis, d_dia * 0.5, hole_fill, hole_edge)

            # Тело шканта — два стыкующихся цилиндра со швом на плоскости x=0
            if has_face:
                add_cylinder(-h1_vis, y_axis, 0.0, h1_vis, d_dia * 0.47, self._screw, self._screw_edge)
            if has_edge:
                add_cylinder(0.0, y_axis, 0.0, h2_vis, d_dia * 0.47, self._screw, self._screw_edge)

            label_line1 = (
                f"D={pr.d:g} · H={pr.h:g} · H1={pr.h1:g} · H2={pr.h2:g} · Y={pr.y:g}"
            )
            parts_info_d: list[str] = [f"Плита t={t:g} мм"]
            if has_face:
                parts_info_d.append(f"пласть {h1_vis:g} мм")
            if has_edge:
                parts_info_d.append(f"торец {h2_vis:g} мм")
            if h_tot > 0.05:
                parts_info_d.append(f"торец-торец 0,5 H={0.5 * h_tot:g} мм")
            label_line2 = " · ".join(parts_info_d)
        elif isinstance(pr, ShelfPinParams):
            # ── 3D-геометрия полкодержателя (боковина + полка с зазором + штифт с буртиком) ─
            d_dia = max(float(pr.d), 0.0)
            h_dep = max(float(pr.h), 0.0)
            y_off = float(pr.y)
            has_pin = d_dia > 0.05 and h_dep > 0.05

            gap_mm = 1.5
            stand_h = max(84.0, t * 4.5, abs(y_off) * 2.0 + 48.0)
            stand_w = max(36.0, d_dia * 4.0)
            shelf_len = 54.0

            panel_a = (-t, -stand_h * 0.5, -stand_w * 0.5, t, stand_h, stand_w)
            panel_b = (gap_mm, -t * 0.5, -stand_w * 0.5, shelf_len, t, stand_w)
            add_box(*panel_a, self._panel, self._panel_edge)
            add_box(*panel_b, self._panel, self._panel_edge)

            # Ось полкодержателя на расстоянии Y вниз от нижней пласти полки (y = -t/2 - Y)
            y_axis = -t * 0.5 - y_off
            h_vis = min(h_dep, t) if has_pin else 0.0
            if has_pin:
                add_cylinder(-h_vis, y_axis, 0.0, h_vis, d_dia * 0.5, hole_fill, hole_edge)
                add_cylinder(-h_vis, y_axis, 0.0, h_vis, d_dia * 0.46, self._screw, self._screw_edge)
                collar_len = max(1.2, min(2.2, gap_mm))
                collar_r = max(d_dia * 0.66, d_dia * 0.5 + 0.8)
                support_len = max(6.0, min(10.0, d_dia * 1.6))
                add_cylinder(0.0, y_axis, 0.0, collar_len, collar_r, self._screw, self._screw_edge)
                add_cylinder(
                    collar_len, y_axis, 0.0, support_len, d_dia * 0.46, self._screw, self._screw_edge
                )

            label_line1 = f"D={pr.d:g} · H={pr.h:g} · Y={pr.y:g} мм"
            label_line2 = (
                f"Плита t={t:g} мм · глубина в боковину {h_vis:g} мм"
                if has_pin
                else f"Плита t={t:g} мм · отверстие отключено"
            )
        elif isinstance(pr, CornerBracketParams):
            # ── 3D-геометрия уголка (внутренний угол 90° + L-уголок + 2 независимых крыла) ─
            w1_rows = [v for v in (float(pr.x1), float(pr.b1)) if v > 0.05]
            w2_rows = [v for v in (float(pr.x2), float(pr.b2)) if v > 0.05]
            z1_offs = corner_bracket_row_offsets(pr.n1, pr.a1) if (pr.d1 > 0.05 and pr.h1 > 0.05) else ()
            z2_offs = corner_bracket_row_offsets(pr.n2, pr.a2) if (pr.d2 > 0.05 and pr.h2 > 0.05) else ()
            has_w1 = bool(w1_rows and z1_offs)
            has_w2 = bool(w2_rows and z2_offs)

            max_y1 = max(w1_rows) if w1_rows else 20.0
            max_x2 = max(w2_rows) if w2_rows else 20.0
            span_z = max(
                max((abs(v) for v in z1_offs), default=0.0),
                max((abs(v) for v in z2_offs), default=0.0),
            )
            leg1 = max(20.0, max_y1 + max(float(pr.d1) * 0.5, 3.0) + 6.0)
            leg2 = max(20.0, max_x2 + max(float(pr.d2) * 0.5, 3.0) + 6.0)
            bw = max(18.0, span_z * 2.0 + max(float(pr.d1), float(pr.d2), 5.0) + 10.0)
            wall = 2.6

            side_h = max(leg1 + 20.0, 56.0)
            shelf_len = max(leg2 + 20.0, 56.0)
            panel_w = max(bw + 24.0, 52.0)

            # Вертикальная боковина (Крыло 1) и горизонтальная полка (Крыло 2), внутренний угол (0, 0)
            add_box(-t, -side_h, -panel_w * 0.5, t, side_h + t, panel_w, self._panel, self._panel_edge)
            add_box(0.0, 0.0, -panel_w * 0.5, shelf_len, t, panel_w, self._panel, self._panel_edge)

            # Тело L-уголка во внутреннем углу (x >= 0, y <= 0)
            add_box(0.0, -leg1, -bw * 0.5, wall, leg1, bw, self._screw, self._screw_edge)
            add_box(wall, -wall, -bw * 0.5, max(1.0, leg2 - wall), wall, bw, self._screw, self._screw_edge)

            if has_w1:
                h1_vis = min(float(pr.h1), t)
                r1 = max(float(pr.d1) * 0.5, 0.5)
                for row_y in w1_rows:
                    for z_off in z1_offs:
                        add_cylinder(-h1_vis, -row_y, z_off, h1_vis, r1, hole_fill, hole_edge, n=12)
                        add_cylinder(0.0, -row_y, z_off, wall + 0.6, r1 * 0.85, self._screw, self._screw_edge, n=12)

            if has_w2:
                h2_vis = min(float(pr.h2), t)
                r2 = max(float(pr.d2) * 0.5, 0.5)
                for row_x in w2_rows:
                    for z_off in z2_offs:
                        add_cylinder_y(row_x, 0.0, z_off, h2_vis, r2, hole_fill, hole_edge, n=12)
                        add_cylinder_y(row_x, -(wall + 0.6), z_off, wall + 0.6, r2 * 0.85, self._screw, self._screw_edge, n=12)

            c1 = len(w1_rows) * len(z1_offs) if has_w1 else 0
            c2 = len(w2_rows) * len(z2_offs) if has_w2 else 0
            label_line1 = (
                f"К1: Ø{pr.d1:g}×{pr.h1:g} ({c1} отв.) · "
                f"К2: Ø{pr.d2:g}×{pr.h2:g} ({c2} отв.)"
            )
            label_line2 = (
                f"Плита t={t:g} мм · X1={pr.x1:g}"
                + (f"/B1={pr.b1:g}" if pr.b1 > 0.05 else "")
                + f" · X2={pr.x2:g}"
                + (f"/B2={pr.b2:g}" if pr.b2 > 0.05 else "")
                + " мм"
            )
        else:
            d1 = max(float(pr.d1), 0.0)      # Ø пласть (сквозное; 0 = отключено)
            d2 = max(float(pr.d2), 0.0)      # Ø торец (глухое; 0 = отключено)
            length = max(float(pr.h), 0.0)   # общая длина конфирмата
            has_face = d1 > 0.05
            has_edge = d2 > 0.05 and length > 0.05

            face_h = 56.0
            half = face_h * 0.5
            edge_depth = pr.edge_depth(t) if has_edge else 0.0

            panel_a = (-t, -half, -half, t, face_h, face_h)
            panel_b_len = max(edge_depth + 18.0, 40.0)
            panel_b = (0.0, -half, -t * 0.5, panel_b_len, face_h, t)

            add_box(*panel_a, self._panel, self._panel_edge)
            add_box(*panel_b, self._panel, self._panel_edge)

            if has_face:
                add_cylinder(-t, 0.0, 0.0, t, d1 * 0.5, hole_fill, hole_edge)
            if has_edge:
                add_cylinder(0.0, 0.0, 0.0, edge_depth, d2 * 0.5, hole_fill, hole_edge)

            if has_face and has_edge:
                head_len = max(d1 * 0.4, 2.0)
                tip_len = max(d2 * 1.0, 3.5)
                x_head = -t - head_len * 0.15
                total_body = max(length - head_len - tip_len, t + 6.0)
                add_cylinder(x_head, 0.0, 0.0, head_len, d1 * 0.55, self._screw, self._screw_edge)
                add_cylinder(x_head + head_len, 0.0, 0.0, total_body, d2 * 0.5, self._screw, self._screw_edge)
                add_cone(
                    x_head + head_len + total_body, 0.0, 0.0,
                    tip_len, d2 * 0.5, self._screw, self._screw_edge,
                )
            elif has_face:
                add_cylinder(-t, 0.0, 0.0, t, d1 * 0.46, self._screw, self._screw_edge)
            elif has_edge:
                add_cylinder(0.0, 0.0, 0.0, edge_depth, d2 * 0.46, self._screw, self._screw_edge)

            label_line1 = f"D1={pr.d1:g} (пласть) · D2={pr.d2:g} (торец) · H={pr.h:g}"
            if pr.h1 or pr.has_formula("h1"):
                h1_expr = pr.formula_for("h1")
                label_line1 += f" · H1={pr.h1:g} (={h1_expr})" if h1_expr else f" · H1={pr.h1:g}"
            label_line2 = f"Плита t={t:g} мм · глубина в торец {edge_depth:g} мм"

        faces.sort(key=lambda f: f[0])
        for _depth, pts2, col, edge in faces:
            poly = QPolygonF([QPointF(x, y) for x, y in pts2])
            p.setBrush(QBrush(col))
            p.setPen(QPen(edge, 1.0))
            p.drawPolygon(poly)

        # Подписи (с переносом/учётом ширины превью, чтобы не обрезались справа)
        p.setPen(self._dim)
        font = QFont()
        font.setPointSize(8)
        p.setFont(font)
        p.drawText(
            QRectF(12, 8, max(40.0, w - 24), 18),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            label_line1,
        )
        p.setPen(self._hint)
        p.drawText(
            QRectF(12, 26, max(40.0, w - 24), 18),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            label_line2,
        )
        p.drawText(
            QRectF(12, max(44.0, h - 24), max(40.0, w - 24), 18),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            "ЛКМ: вращать · колесо: зум · 2×ЛКМ: сброс",
        )
        p.end()
