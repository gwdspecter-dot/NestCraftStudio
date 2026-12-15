"""3D-предпросмотр Конструктора обработок панели (скругления, фаски, пазы, вырезы)."""

from __future__ import annotations

import math
from pathlib import Path

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import QSizePolicy, QWidget

from domain.machining_params import CHOICE_LABELS, MACHINING_TYPE_TITLES, MachiningPresetRow
from ui.theme import current_theme

MACHINING_ICONS_DIR = Path(__file__).resolve().parent / "icons" / "machining"

SCHEME_FILES_BY_KIND: dict[str, str] = {
    "corner_fillet": "scheme_corner_fillet.svg",
    "corner_chamfer": "scheme_corner_chamfer.svg",
    "groove": "scheme_groove.svg",
    "rect_cutout": "scheme_rect_cutout.svg",
    "circle_cutout": "scheme_circle_cutout.svg",
    "corner_notch": "scheme_corner_notch.svg",
}


def _rounded_rect_points(
    cx: float,
    cy: float,
    w: float,
    h: float,
    r: float,
    arc_steps: int = 5,
) -> list[tuple[float, float]]:
    """2D-контур прямоугольника со скруглёнными углами (против часовой стрелки)."""
    hw, hh = max(1.0, w * 0.5), max(1.0, h * 0.5)
    rr = max(0.0, min(r, hw - 0.5, hh - 0.5))
    if rr <= 0.2:
        return [
            (cx - hw, cy - hh),
            (cx + hw, cy - hh),
            (cx + hw, cy + hh),
            (cx - hw, cy + hh),
        ]
    pts: list[tuple[float, float]] = []
    corners = [
        (cx + hw - rr, cy - hh + rr, -math.pi * 0.5, 0.0),
        (cx + hw - rr, cy + hh - rr, 0.0, math.pi * 0.5),
        (cx - hw + rr, cy + hh - rr, math.pi * 0.5, math.pi),
        (cx - hw + rr, cy - hh + rr, math.pi, math.pi * 1.5),
    ]
    for ccx, ccy, a0, a1 in corners:
        for i in range(arc_steps + 1):
            a = a0 + (a1 - a0) * (i / arc_steps)
            pts.append((ccx + rr * math.cos(a), ccy + rr * math.sin(a)))
    return pts


def _circle_points(cx: float, cy: float, r: float, steps: int = 24) -> list[tuple[float, float]]:
    rr = max(1.0, r)
    return [
        (cx + rr * math.cos(2.0 * math.pi * i / steps), cy + rr * math.sin(2.0 * math.pi * i / steps))
        for i in range(steps)
    ]


class MachiningPreview3D(QWidget):
    """Интерактивный 3D-предпросмотр выбранной обработки на тестовой панели.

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

        self._row: MachiningPresetRow | None = None
        self._panel_thickness: float = 16.0
        self._yaw: float = 34.0
        self._pitch: float = 32.0
        self._zoom: float = 1.0
        self._drag_pos: tuple[float, float] | None = None
        self._theme_name: str = ""
        self._apply_theme_colors()

    def set_preset(
        self,
        row: MachiningPresetRow | None,
        *,
        panel_thickness: float | None = None,
    ) -> None:
        self._row = row.clone() if row is not None else None
        if panel_thickness is not None:
            self._panel_thickness = max(4.0, float(panel_thickness))
        self.update()

    def refresh_theme(self) -> None:
        self._apply_theme_colors()
        self.update()

    def _apply_theme_colors(self) -> None:
        c = current_theme()
        self._theme_name = c.name
        if c.name == "dark":
            self._bg = QColor(c.bg_alt)
            self._panel_fill = QColor(0x3D, 0x8F, 0x6A, 175)
            self._panel_edge = QColor(0x2B, 0x66, 0x4C)
            self._cut_fill = QColor(0x38, 0xBD, 0xF8, 130)
            self._cut_edge = QColor(0x38, 0xBD, 0xF8)
            self._ghost_edge = QColor(0x94, 0xA3, 0xB8, 140)
            self._text = QColor(c.text)
            self._hint = QColor(c.text_dim)
        else:
            self._bg = QColor(c.bg_panel)
            self._panel_fill = QColor(0x3A, 0x8A, 0x5C, 155)
            self._panel_edge = QColor(0x28, 0x60, 0x42)
            self._cut_fill = QColor(0x02, 0x84, 0xC7, 110)
            self._cut_edge = QColor(0x02, 0x84, 0xC7)
            self._ghost_edge = QColor(0x64, 0x74, 0x8B, 140)
            self._text = QColor(c.text)
            self._hint = QColor(c.text_dim)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = (event.position().x(), event.position().y())
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            x, y = event.position().x(), event.position().y()
            self._yaw += (x - self._drag_pos[0]) * 0.45
            self._pitch = max(-80.0, min(80.0, self._pitch + (y - self._drag_pos[1]) * 0.45))
            self._drag_pos = (x, y)
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._yaw = 34.0
            self._pitch = 32.0
            self._zoom = 1.0
            self.update()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event) -> None:  # noqa: N802
        delta = event.angleDelta().y()
        if delta:
            factor = 1.1 if delta > 0 else (1.0 / 1.1)
            self._zoom = max(0.4, min(3.0, self._zoom * factor))
            self.update()
            event.accept()
            return
        super().wheelEvent(event)

    def _project(
        self,
        x: float,
        y: float,
        z: float,
        cx: float,
        cy: float,
        scale: float,
    ) -> tuple[float, float, float]:
        yaw = math.radians(self._yaw)
        pitch = math.radians(self._pitch)
        cos_y, sin_y = math.cos(yaw), math.sin(yaw)
        x1 = x * cos_y + z * sin_y
        z1 = -x * sin_y + z * cos_y
        cos_p, sin_p = math.cos(pitch), math.sin(pitch)
        y2 = y * cos_p - z1 * sin_p
        z2 = y * sin_p + z1 * cos_p
        s = scale * self._zoom
        return cx + x1 * s, cy - y2 * s, z2

    def _build_panel_contour(
        self,
        pw: float,
        pd: float,
        row: MachiningPresetRow | None,
    ) -> list[tuple[float, float]]:
        """2D-контур образцовой панели в плоскости XZ (центр в 0,0)."""
        hw, hd = pw * 0.5, pd * 0.5
        if row is None or row.kind not in ("corner_fillet", "corner_chamfer", "corner_notch"):
            return [(-hw, -hd), (hw, -hd), (hw, hd), (-hw, hd)]

        vals = row.values
        # Обрабатываем передний левый угол (-hw, +hd) для наглядности в изометрии
        if row.kind == "corner_fillet":
            r = max(4.0, min(float(vals.get("radius_mm", 20.0)), pw * 0.42, pd * 0.42))
            pts: list[tuple[float, float]] = [(-hw, -hd), (hw, -hd), (hw, hd)]
            cx_a, cz_a = -hw + r, hd - r
            steps = 12
            for i in range(steps + 1):
                ang = math.pi * 0.5 + (math.pi * 0.5) * (i / steps)
                pts.append((cx_a + r * math.cos(ang), cz_a + r * math.sin(ang)))
            return pts

        if row.kind == "corner_chamfer":
            du = max(4.0, min(float(vals.get("d_u_mm", 30.0)), pw * 0.45))
            dv = max(4.0, min(float(vals.get("d_v_mm", 30.0)), pd * 0.45))
            return [(-hw, -hd), (hw, -hd), (hw, hd), (-hw + du, hd), (-hw, hd - dv)]

        # corner_notch
        su = max(6.0, min(float(vals.get("size_u_mm", 50.0)), pw * 0.48))
        sv = max(6.0, min(float(vals.get("size_v_mm", 50.0)), pd * 0.48))
        ir = max(0.0, min(float(vals.get("inner_radius_mm", 0.0)), su * 0.4, sv * 0.4))
        pts = [(-hw, -hd), (hw, -hd), (hw, hd), (-hw + su, hd)]
        if ir > 0.5:
            cx_i, cz_i = -hw + su - ir, hd - sv + ir
            for i in range(7):
                ang = 0.0 - (math.pi * 0.5) * (i / 6.0)
                pts.append((cx_i + ir * math.cos(ang), cz_i + ir * math.sin(ang)))
        else:
            pts.append((-hw + su, hd - sv))
        pts.append((-hw, hd - sv))
        return pts

    def _summary_lines(self) -> list[str]:
        row = self._row
        if row is None:
            return ["Выберите обработку"]
        title = MACHINING_TYPE_TITLES.get(row.kind, row.kind)
        v = row.values
        if row.kind == "corner_fillet":
            dim = f"R = {float(v.get('radius_mm', 0)):g} мм"
        elif row.kind == "corner_chamfer":
            dim = f"D1 = {float(v.get('d_u_mm', 0)):g} × D2 = {float(v.get('d_v_mm', 0)):g} мм"
        elif row.kind == "groove":
            mode = CHOICE_LABELS.get(str(v.get("mode", "edge")), str(v.get("mode", "")))
            dim = (
                f"W = {float(v.get('width_mm', 0)):g} · H = {float(v.get('depth_mm', 0)):g} · "
                f"Отступ {float(v.get('offset_mm', 0)):g} мм ({mode})"
            )
        elif row.kind == "rect_cutout":
            dep = float(v.get("depth_mm", 0.0))
            dep_txt = "насквозь" if dep <= 1e-6 else f"H = {dep:g} мм"
            dim = (
                f"A = {float(v.get('size_u_mm', 0)):g} × B = {float(v.get('size_v_mm', 0)):g} · "
                f"R = {float(v.get('corner_radius_mm', 0)):g} · {dep_txt}"
            )
        elif row.kind == "circle_cutout":
            dep = float(v.get("depth_mm", 0.0))
            dep_txt = "насквозь" if dep <= 1e-6 else f"H = {dep:g} мм"
            dim = f"Ø{float(v.get('diameter_mm', 0)):g} мм · {dep_txt}"
        else:
            dep = float(v.get("depth_mm", 0.0))
            dep_txt = "насквозь" if dep <= 1e-6 else f"H = {dep:g} мм"
            dim = (
                f"A = {float(v.get('size_u_mm', 0)):g} × B = {float(v.get('size_v_mm', 0)):g} · "
                f"R = {float(v.get('inner_radius_mm', 0)):g} · {dep_txt}"
            )
        return [f"{title}: {row.name}", dim, f"Плита t = {self._panel_thickness:g} мм"]

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self._theme_name != current_theme().name:
            self._apply_theme_colors()

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), self._bg)

        w, h = self.width(), self.height()
        cx, cy = w * 0.5, h * 0.52

        row = self._row
        t = max(4.0, float(self._panel_thickness))
        # Подбираем размер демонстрационной панели пропорционально параметрам
        pw, pd = 160.0, 120.0
        if row is not None:
            v = row.values
            if row.kind == "rect_cutout":
                pw = max(160.0, float(v.get("size_u_mm", 120.0)) * 1.45)
                pd = max(120.0, float(v.get("size_v_mm", 90.0)) * 1.45)
            elif row.kind == "circle_cutout":
                d = float(v.get("diameter_mm", 60.0))
                pw = max(160.0, d * 2.1)
                pd = max(120.0, d * 1.8)
            elif row.kind == "corner_fillet":
                r = float(v.get("radius_mm", 20.0))
                pw = max(160.0, r * 3.0)
                pd = max(120.0, r * 2.6)
            elif row.kind in ("corner_chamfer", "corner_notch"):
                a = float(v.get("d_u_mm", v.get("size_u_mm", 40.0)))
                b = float(v.get("d_v_mm", v.get("size_v_mm", 40.0)))
                pw = max(160.0, a * 2.6)
                pd = max(120.0, b * 2.4)

        base_scale = min(w, h) / (max(pw, pd) * 1.65)
        y_bot, y_top = -t * 0.5, t * 0.5

        faces: list[tuple[float, list[tuple[float, float]], QColor, QColor]] = []

        def add_extruded_poly(
            contour_xz: list[tuple[float, float]],
            y0: float,
            y1: float,
            fill: QColor,
            edge: QColor,
            draw_caps: bool = True,
        ) -> None:
            n = len(contour_xz)
            if n < 3:
                return
            bot = [self._project(x, y0, z, cx, cy, base_scale) for x, z in contour_xz]
            top = [self._project(x, y1, z, cx, cy, base_scale) for x, z in contour_xz]
            for i in range(n):
                j = (i + 1) % n
                quad = [
                    (bot[i][0], bot[i][1]),
                    (bot[j][0], bot[j][1]),
                    (top[j][0], top[j][1]),
                    (top[i][0], top[i][1]),
                ]
                depth = (bot[i][2] + bot[j][2] + top[i][2] + top[j][2]) * 0.25
                shade = 0.72 if (i % 2 == 0) else 0.84
                col = QColor(
                    min(255, int(fill.red() * shade)),
                    min(255, int(fill.green() * shade)),
                    min(255, int(fill.blue() * shade)),
                    fill.alpha(),
                )
                faces.append((depth, quad, col, edge))
            if draw_caps:
                bot_pts = [(pt[0], pt[1]) for pt in bot]
                top_pts = [(pt[0], pt[1]) for pt in top]
                faces.append((sum(pt[2] for pt in bot) / n, bot_pts, fill.darker(118), edge))
                faces.append((sum(pt[2] for pt in top) / n, top_pts, fill, edge))

        contour = self._build_panel_contour(pw, pd, row)
        add_extruded_poly(contour, y_bot, y_top, self._panel_fill, self._panel_edge)

        # Акцентное выделение зоны обработки (вырезанный объём / паз / карман)
        if row is not None:
            v = row.values
            if row.kind == "groove":
                gw = max(2.0, min(float(v.get("width_mm", 4.0)), pd * 0.35))
                gd = max(1.0, min(float(v.get("depth_mm", 6.0)), t))
                off = max(0.0, min(float(v.get("offset_mm", 16.0)), pd * 0.4))
                gz = -pd * 0.5 + off + gw * 0.5
                if str(v.get("mode", "edge")) == "segment":
                    g_poly = [
                        (-pw * 0.32, gz - gw * 0.5),
                        (pw * 0.32, gz - gw * 0.5),
                        (pw * 0.32, gz + gw * 0.5),
                        (-pw * 0.32, gz + gw * 0.5),
                    ]
                else:
                    g_poly = [
                        (-pw * 0.5, gz - gw * 0.5),
                        (pw * 0.5, gz - gw * 0.5),
                        (pw * 0.5, gz + gw * 0.5),
                        (-pw * 0.5, gz + gw * 0.5),
                    ]
                add_extruded_poly(g_poly, y_top - gd, y_top + 0.15, self._cut_fill, self._cut_edge)
            elif row.kind == "rect_cutout":
                su = max(8.0, min(float(v.get("size_u_mm", 80.0)), pw * 0.78))
                sv = max(8.0, min(float(v.get("size_v_mm", 60.0)), pd * 0.78))
                cr = max(0.0, float(v.get("corner_radius_mm", 0.0)))
                dep = float(v.get("depth_mm", 0.0))
                y0 = y_bot - 0.15 if dep <= 1e-6 or dep >= t else (y_top - dep)
                r_poly = _rounded_rect_points(0.0, 0.0, su, sv, cr)
                add_extruded_poly(r_poly, y0, y_top + 0.15, self._cut_fill, self._cut_edge)
            elif row.kind == "circle_cutout":
                rad = max(4.0, min(float(v.get("diameter_mm", 50.0)) * 0.5, min(pw, pd) * 0.38))
                dep = float(v.get("depth_mm", 0.0))
                y0 = y_bot - 0.15 if dep <= 1e-6 or dep >= t else (y_top - dep)
                c_poly = _circle_points(0.0, 0.0, rad)
                add_extruded_poly(c_poly, y0, y_top + 0.15, self._cut_fill, self._cut_edge)

        faces.sort(key=lambda item: item[0])
        for _depth, pts2, fill_col, edge_col in faces:
            poly = QPolygonF([QPointF(px, py) for px, py in pts2])
            p.setBrush(QBrush(fill_col))
            p.setPen(QPen(edge_col, 1.15))
            p.drawPolygon(poly)

        # Пунктирный исходный угол для угловых обработок
        if row is not None and row.kind in ("corner_fillet", "corner_chamfer", "corner_notch"):
            hw, hd = pw * 0.5, pd * 0.5
            c_top = self._project(-hw, y_top, hd, cx, cy, base_scale)
            a_top = self._project(-hw + pw * 0.35, y_top, hd, cx, cy, base_scale)
            b_top = self._project(-hw, y_top, hd - pd * 0.35, cx, cy, base_scale)
            pen = QPen(self._ghost_edge, 1.2, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawLine(QPointF(a_top[0], a_top[1]), QPointF(c_top[0], c_top[1]))
            p.drawLine(QPointF(b_top[0], b_top[1]), QPointF(c_top[0], c_top[1]))

        # Подпись параметров вверху и подсказка навигации внизу
        lines = self._summary_lines()
        font_title = QFont(self.font())
        font_title.setPointSize(9)
        font_title.setBold(True)
        p.setFont(font_title)
        p.setPen(self._text)
        p.drawText(10, 20, lines[0])

        font_sub = QFont(self.font())
        font_sub.setPointSize(8)
        p.setFont(font_sub)
        p.setPen(self._hint)
        if len(lines) > 1:
            p.drawText(10, 36, lines[1])
        if len(lines) > 2:
            p.drawText(10, 50, lines[2])
        p.drawText(10, h - 10, "ЛКМ: вращение · Колесо: масштаб · 2×ЛКМ: сброс")
        p.end()
