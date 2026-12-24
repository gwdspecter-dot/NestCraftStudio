"""Инструмент 3D-измерений (линейка/угол) и 2D-оверлей размерных выносок."""

from __future__ import annotations

import math
import numpy as np
from OpenGL.GL import GL_DEPTH_TEST, glDisable, glEnable
from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from cad import math3d
from domain.dimension import (
    DimensionAngle,
    DimensionLine,
    build_measure_target,
    compute_smart_measurement,
)
from infra.logging_setup import get_logger

_log = get_logger("viewport")


class ViewportMeasureMixin:
    """Инструмент 3D-измерений (линейка/угол) и 2D-оверлей размерных выносок."""

    # ------------------------------------------------------------------ Инструмент «Рулетка / Размерные линии и углы»
    def start_measure_mode(self):
        """Включает режим умной 3D-рулетки (точки, рёбра, грани в свету, отверстия, углы)."""
        self.stop_fastener_mode()
        if getattr(self, "panel_place_mode", False) and hasattr(self, "stop_panel_placement"):
            self.stop_panel_placement(quiet=True)
        if getattr(self, "guide_mode", False) and hasattr(self, "stop_guide_mode"):
            self.stop_guide_mode(quiet=True)
        if getattr(self, "auto_fastener_mode", False) and hasattr(self, "cancel_auto_fastener_mode"):
            self.cancel_auto_fastener_mode(quiet=True)
        self.measure_mode = True
        self.measure_pt1 = None
        self.measure_pt2 = None
        self.measure_current_pt = None
        self.measure_target1 = None
        self.measure_current_target = None
        self.measure_preview_dim = None
        self.measure_preview_angle = None
        self.measure_snap_info = None
        self.measure_mouse_pos = None
        self.measure_snap_screen_pos = None
        self.measure_is_magnetic = False
        self.measure_snap_category = "space"
        self.measure_snap_dist_px = 0.0
        self.ctrl_held = False
        self.setCursor(Qt.CursorShape.CrossCursor)
        msg = (
            "Умная 3D-линейка: наведите на грань, отверстие, ребро или угол | "
            "2 грани → в свету / угол | 2 отверстия → шаг | [Ctrl] — магнит | Esc — выход"
        )
        self.measurement_updated.emit(msg)
        self.fastener_message.emit(msg)
        self.update()

    def stop_measure_mode(self):
        """Выключает режим рулетки."""
        self.measure_mode = False
        self.measure_pt1 = None
        self.measure_pt2 = None
        self.measure_current_pt = None
        self.measure_target1 = None
        self.measure_current_target = None
        self.measure_preview_dim = None
        self.measure_preview_angle = None
        self.measure_snap_info = None
        self.measure_mouse_pos = None
        self.measure_snap_screen_pos = None
        self.measure_is_magnetic = False
        self.measure_snap_category = "space"
        self.measure_snap_dist_px = 0.0
        self.ctrl_held = False
        self.unsetCursor()
        self.measurement_updated.emit("")
        self.update()

    def toggle_measure_mode(self) -> bool:
        """Переключает режим рулетки."""
        if self.measure_mode:
            self.stop_measure_mode()
            return False
        else:
            self.start_measure_mode()
            return True

    def clear_dimensions(self):
        """Удаляет все проставленные размерные линии и углы."""
        self.dimensions.clear()
        self.angles.clear()
        self.measure_pt1 = None
        self.measure_pt2 = None
        self.measure_current_pt = None
        self.measure_target1 = None
        self.measure_current_target = None
        self.measure_preview_dim = None
        self.measure_preview_angle = None
        self.measure_snap_info = None
        self.measure_mouse_pos = None
        self.measure_snap_screen_pos = None
        self.measure_is_magnetic = False
        self.measure_snap_category = "space"
        self.measure_snap_dist_px = 0.0
        self.fastener_message.emit("Размерные линии и углы очищены")
        self.measurement_updated.emit("Размерные линии и углы очищены")
        self.update()

    def _update_measure_hover(self, mx: int, my: int, ctrl_held: bool = False):
        self.measure_mouse_pos = (mx, my)
        self.ctrl_held = ctrl_held

        snap_pt, snap_desc, snap_kind, snap_screen_pt, is_magnetic, snap_dist, snap_panel = self._find_nearest_snap_point(
            mx, my, ctrl_boost=ctrl_held
        )
        cur_target = self.measure_current_target or build_measure_target(snap_pt, snap_desc, snap_kind, snap_panel)
        self.measure_snap_info = (snap_pt, snap_desc)
        self.measure_snap_screen_pos = snap_screen_pt
        self.measure_is_magnetic = is_magnetic
        self.measure_snap_category = snap_kind
        self.measure_snap_dist_px = snap_dist
        self.measure_snap_panel = snap_panel

        ctrl_badge = " [Ctrl захват]" if (ctrl_held and is_magnetic) else ""

        if self.measure_mode:
            if self.measure_pt1 is not None and self.measure_pt2 is not None:
                # Третья точка: измерение угла между лучом pt2->pt1 и pt2->snap_pt
                self.measure_current_pt = snap_pt
                self.measure_preview_dim = DimensionLine(self.measure_pt2, snap_pt, color=(0.1, 0.85, 0.95))
                ang_tmp = DimensionAngle(self.measure_pt1, self.measure_pt2, snap_pt, color=(0.2, 0.9, 0.95))
                self.measure_preview_angle = ang_tmp
                deg = ang_tmp.angle_deg
                l1 = ang_tmp.distance1
                l2 = ang_tmp.distance2
                right_tag = " [Прямой угол 90°]" if ang_tmp.is_right_angle else ""
                msg = f"Угол: {deg:.1f}°{right_tag} (L1: {l1:.1f} мм, L2: {l2:.1f} мм){ctrl_badge} | ЛКМ — зафиксировать угол | Esc — оставить отрезок"
                self.measurement_updated.emit(msg)
                self.fastener_message.emit(msg)
            elif self.measure_pt1 is not None:
                # Вторая цель: умное контекстное измерение между target1 и cur_target
                self.measure_current_pt = snap_pt
                t1 = self.measure_target1 or build_measure_target(self.measure_pt1, "Точка 1", "point")
                smart = compute_smart_measurement(t1, cur_target)
                preview_dim = DimensionLine(
                    pt1=smart.dimension_line.pt1,
                    pt2=smart.dimension_line.pt2,
                    color=(0.1, 0.85, 0.95),
                    name=smart.dimension_line.name,
                    sub_label=smart.dimension_line.sub_label,
                )
                self.measure_preview_dim = preview_dim
                self.measure_preview_angle = smart.angle_dimension
                msg = f"{smart.status_message}{ctrl_badge} | ЛКМ — зафиксировать"
                self.measurement_updated.emit(msg)
                self.fastener_message.emit(msg)
            else:
                self.measure_preview_dim = None
                self.measure_preview_angle = None
                if cur_target.is_hole:
                    msg = f"Отверстие: {snap_desc}{ctrl_badge} | ЛКМ — замерить шаг до другого отверстия или отступ до грани"
                elif cur_target.is_edge:
                    msg = f"{snap_desc}{ctrl_badge} ({snap_pt[0]:.1f}, {snap_pt[1]:.1f}, {snap_pt[2]:.1f}) | ЛКМ — первая точка"
                elif cur_target.is_face:
                    msg = f"Грань: {snap_desc} | ЛКМ — кликните 2 грани для замера в свету или угла"
                elif is_magnetic:
                    msg = f"Привязка [{snap_desc}]{ctrl_badge} ({snap_pt[0]:.1f}, {snap_pt[1]:.1f}, {snap_pt[2]:.1f}) | ЛКМ — первая точка"
                else:
                    msg = f"Рулетка: [{snap_desc}] ({snap_pt[0]:.1f}, {snap_pt[1]:.1f}, {snap_pt[2]:.1f}) | Зажмите [Ctrl] для магнитного захвата углов/рёбер/отверстий"
                self.measurement_updated.emit(msg)
        else:
            # Общий режим (рулетка выключена): примагничивание по нажатию Ctrl без выделения панели
            if is_magnetic:
                msg = f"Магнитная привязка [Ctrl]: {snap_desc} ({snap_pt[0]:.1f}, {snap_pt[1]:.1f}, {snap_pt[2]:.1f} мм) | ЛКМ — выделить деталь"
                self.fastener_message.emit(msg)
                self.coordinates_changed.emit(float(snap_pt[0]), float(snap_pt[1]), float(snap_pt[2]))
            elif ctrl_held:
                msg = "Магнитный захват [Ctrl] активен (54px) — наведите на угол, ребро или отверстие детали"
                self.fastener_message.emit(msg)

        self.update()

    def _handle_measure_click(self, mx: int, my: int, ctrl_held: bool = False):
        snap_pt, snap_desc, snap_kind, _spt, _is_mag, _dist, snap_panel = self._find_nearest_snap_point(
            mx, my, ctrl_boost=ctrl_held
        )
        cur_target = self.measure_current_target or build_measure_target(snap_pt, snap_desc, snap_kind, snap_panel)

        if self.measure_pt1 is None:
            # Выбор первой цели (точки, грани, отверстия, ребра)
            self.measure_pt1 = snap_pt
            self.measure_pt2 = None
            self.measure_current_pt = snap_pt
            self.measure_target1 = cur_target
            self.measure_preview_dim = None
            self.measure_preview_angle = None
            if cur_target.is_face:
                msg = f"Выбрана грань 1 ({snap_desc}). Кликните вторую грань (в свету / угол) или отверстие."
            elif cur_target.is_hole:
                msg = f"Выбрано отверстие 1 ({snap_desc}). Кликните второе отверстие (шаг) или грань (отступ)."
            else:
                msg = f"Точка 1 ({snap_desc}): ({snap_pt[0]:.1f}, {snap_pt[1]:.1f}, {snap_pt[2]:.1f}). Кликните точку 2."
            self.measurement_updated.emit(msg)
            self.fastener_message.emit(msg)
        elif self.measure_pt2 is None:
            # Выбор второй цели: вычисляем умное измерение
            t1 = self.measure_target1 or build_measure_target(self.measure_pt1, "Точка 1", "point")
            smart = compute_smart_measurement(t1, cur_target)
            if smart.dimension_line.distance < 0.2 and smart.angle_dimension is None:
                return  # повторный клик в ту же точку

            self.dimensions.append(smart.dimension_line)
            if smart.angle_dimension is not None:
                self.angles.append(smart.angle_dimension)

            if not smart.allows_third_point_angle:
                # Умное измерение 2 объектов (грани в свету, угол граней, шаг отверстий, отступ от грани) завершено
                msg = f"{smart.status_message}"
                self.measurement_updated.emit(msg)
                self.fastener_message.emit(msg)
                self.measure_pt1 = None
                self.measure_pt2 = None
                self.measure_current_pt = None
                self.measure_target1 = None
                self.measure_preview_dim = None
                self.measure_preview_angle = None
            else:
                # Обычные точки/углы/рёбра: можно кликнуть 3-ю точку для измерения угла
                self.measure_pt2 = snap_pt
                self.measure_current_pt = snap_pt
                self.measure_preview_dim = None
                self.measure_preview_angle = None
                msg = (
                    f"Точка 2 установлена: L1 = {smart.dimension_line.distance:.1f} мм. "
                    f"Кликните Точку 3 для замера УГЛА (или Esc / ПКМ — оставить линейный размер)."
                )
                self.measurement_updated.emit(msg)
                self.fastener_message.emit(msg)
        else:
            # Выбор третьей точки (завершение 3-точечного угла)
            dist2 = float(np.linalg.norm(snap_pt - self.measure_pt2))
            if dist2 < 0.5:
                # Кликнули в вершину повторно — завершаем без угла
                self.measure_pt1 = None
                self.measure_pt2 = None
                self.measure_current_pt = None
                self.measure_target1 = None
                self.measure_preview_dim = None
                self.measure_preview_angle = None
                return

            dim2 = DimensionLine(self.measure_pt2, snap_pt)
            self.dimensions.append(dim2)
            ang = DimensionAngle(self.measure_pt1, self.measure_pt2, snap_pt)
            self.angles.append(ang)
            deg = ang.angle_deg
            right_tag = " [Прямой угол 90°]" if ang.is_right_angle else ""
            msg = f"Угол зафиксирован: {deg:.1f}°{right_tag} (L1: {ang.distance1:.1f} мм, L2: {ang.distance2:.1f} мм)"
            self.measurement_updated.emit(msg)
            self.fastener_message.emit(msg)
            self.measure_pt1 = None
            self.measure_pt2 = None
            self.measure_current_pt = None
            self.measure_target1 = None
            self.measure_preview_dim = None
            self.measure_preview_angle = None

        self.update()

    def _draw_dimensions(self):
        """Отрисовывает 3D линии размеров, засечки и дуги углов."""
        all_dims = list(self.dimensions)
        if self.measure_mode:
            if self.measure_preview_dim is not None:
                all_dims.append(self.measure_preview_dim)
            elif self.measure_pt1 is not None and self.measure_pt2 is None and self.measure_current_pt is not None:
                all_dims.append(DimensionLine(self.measure_pt1, self.measure_current_pt, color=(0.1, 0.85, 0.95)))
            elif self.measure_pt2 is not None and self.measure_current_pt is not None:
                all_dims.append(DimensionLine(self.measure_pt2, self.measure_current_pt, color=(0.1, 0.85, 0.95)))

        glDisable(GL_DEPTH_TEST)

        # 1. Линейные размеры с 45° засечками
        pts = []
        for dim in all_dims:
            p1, p2 = dim.pt1, dim.pt2
            pts.extend([p1[0], p1[1], p1[2], p2[0], p2[1], p2[2]])

            v = p2 - p1
            nv = np.linalg.norm(v)
            if nv > 1e-6:
                tick_len = 16.0
                u = v / nv
                up = np.array([0.0, 1.0, 0.0]) if abs(u[1]) < 0.9 else np.array([1.0, 0.0, 0.0])
                perp = np.cross(u, up)
                np_len = np.linalg.norm(perp)
                if np_len > 1e-6:
                    perp = perp / np_len
                    tick = (u + perp) * 0.7071 * tick_len
                    pts.extend([p1[0] - tick[0], p1[1] - tick[1], p1[2] - tick[2],
                                p1[0] + tick[0], p1[1] + tick[1], p1[2] + tick[2]])
                    pts.extend([p2[0] - tick[0], p2[1] - tick[1], p2[2] - tick[2],
                                p2[0] + tick[0], p2[1] + tick[1], p2[2] + tick[2]])

        if pts:
            arr = np.asarray(pts, dtype=np.float32).reshape(-1, 3)
            self._draw_lines(arr, (0.96, 0.45, 0.12), 2.5)

        # 2. Дуги углов в 3D
        all_angles = list(self.angles)
        if self.measure_mode:
            if self.measure_preview_angle is not None:
                all_angles.append(self.measure_preview_angle)
            elif self.measure_pt1 is not None and self.measure_pt2 is not None and self.measure_current_pt is not None:
                all_angles.append(DimensionAngle(self.measure_pt1, self.measure_pt2, self.measure_current_pt, color=(0.2, 0.9, 0.95)))

        arc_lines = []
        for ang in all_angles:
            apts = ang.arc_points()
            if len(apts) >= 2:
                for k in range(len(apts) - 1):
                    arc_lines.extend([apts[k][0], apts[k][1], apts[k][2],
                                      apts[k + 1][0], apts[k + 1][1], apts[k + 1][2]])
        if arc_lines:
            arc_arr = np.asarray(arc_lines, dtype=np.float32).reshape(-1, 3)
            self._draw_lines(arc_arr, (0.98, 0.73, 0.01), 3.0)

        # 3. Ортогональные направляющие проекции
        if self.measure_mode and self.measure_pt1 is not None and self.measure_current_pt is not None:
            active_p1 = self.measure_pt2 if self.measure_pt2 is not None else self.measure_pt1
            p2 = self.measure_preview_dim.pt2 if self.measure_preview_dim is not None else self.measure_current_pt
            dx = abs(p2[0] - active_p1[0])
            dy = abs(p2[1] - active_p1[1])
            dz = abs(p2[2] - active_p1[2])
            guide_pts = []
            if dx > 1.0 and (dy > 1.0 or dz > 1.0):
                corner_x = np.array([p2[0], active_p1[1], active_p1[2]])
                guide_pts.extend([active_p1[0], active_p1[1], active_p1[2], corner_x[0], corner_x[1], corner_x[2]])
                if dy > 1.0:
                    corner_xy = np.array([p2[0], p2[1], active_p1[2]])
                    guide_pts.extend([corner_x[0], corner_x[1], corner_x[2], corner_xy[0], corner_xy[1], corner_xy[2]])
                    if dz > 1.0:
                        guide_pts.extend([corner_xy[0], corner_xy[1], corner_xy[2], p2[0], p2[1], p2[2]])
            if guide_pts:
                g_arr = np.asarray(guide_pts, dtype=np.float32).reshape(-1, 3)
                self._draw_lines(g_arr, (0.4, 0.7, 0.9), 1.0)

        glEnable(GL_DEPTH_TEST)

    def _draw_dimensions_overlay(self, painter: QPainter):
        """Отрисовывает 2D маркеры и бейджи размеров в стиле темы программы."""
        dpr = float(self.devicePixelRatioF())
        vp = self._vp_size
        mvp = self._mvp
        bg, border, text_col, text_dim, theme_accent, theme_warning = self._overlay_palette()
        fixed_dim_accent = QColor(217, 119, 6)

        # --- 1. Отрисовка бейджей линейных размеров ---
        all_dims = []
        for dim in self.dimensions:
            all_dims.append((dim, False))
        if self.measure_mode:
            if self.measure_preview_dim is not None:
                all_dims.append((self.measure_preview_dim, True))
            elif self.measure_pt1 is not None and self.measure_pt2 is None and self.measure_current_pt is not None:
                all_dims.append((DimensionLine(self.measure_pt1, self.measure_current_pt), True))
            elif self.measure_pt2 is not None and self.measure_current_pt is not None:
                all_dims.append((DimensionLine(self.measure_pt2, self.measure_current_pt), True))

        for dim, is_active in all_dims:
            mid = dim.midpoint
            try:
                wx, wy, wz = math3d.project(mid[0], mid[1], mid[2], mvp, vp)
                if wz < 0.0 or wz > 1.0:
                    continue
                sx = int(wx / dpr)
                sy = int((vp[3] - wy) / dpr)
            except Exception:
                _log.debug("Ошибка проекции середины размерной линии", exc_info=True)
                continue

            stripe_col = theme_accent if is_active else fixed_dim_accent
            for pt in (dim.pt1, dim.pt2):
                try:
                    px, py, pz = math3d.project(pt[0], pt[1], pt[2], mvp, vp)
                    if 0.0 <= pz <= 1.0:
                        psx, psy = int(px / dpr), int((vp[3] - py) / dpr)
                        painter.setPen(QPen(bg, 1.5))
                        painter.setBrush(stripe_col)
                        painter.drawEllipse(QPoint(psx, psy), 4, 4)
                except Exception as exc:
                    _log.debug("Ошибка отрисовки маркера размерной точки: %s", exc)

            main_text = dim.main_badge_text()
            sub_text = dim.sub_badge_text()

            font_main = QFont("Segoe UI", 8, QFont.Weight.DemiBold)
            font_sub = QFont("Segoe UI", 7, QFont.Weight.Normal)

            painter.setFont(font_main)
            fm_main = painter.fontMetrics()
            w1 = fm_main.horizontalAdvance(main_text)
            h1 = fm_main.height()

            painter.setFont(font_sub)
            fm_sub = painter.fontMetrics()
            w2 = fm_sub.horizontalAdvance(sub_text)
            h2 = fm_sub.height()

            stripe_w = 3
            box_w = max(w1, w2) + 16 + stripe_w
            box_h = h1 + h2 + 6
            rect_x = sx - box_w // 2
            rect_y = sy - box_h // 2

            badge_rect = QRect(rect_x, rect_y, box_w, box_h)
            painter.setPen(QPen(theme_accent if is_active else border, 1.0))
            painter.setBrush(bg)
            painter.drawRoundedRect(badge_rect, 3, 3)
            painter.fillRect(QRect(rect_x + 1, rect_y + 2, 2, max(1, box_h - 4)), stripe_col)

            text_rect_w = box_w - stripe_w
            painter.setFont(font_main)
            painter.setPen(text_col)
            painter.drawText(
                QRect(rect_x + stripe_w, rect_y + 3, text_rect_w, h1),
                Qt.AlignmentFlag.AlignCenter,
                main_text,
            )

            painter.setFont(font_sub)
            painter.setPen(text_dim)
            painter.drawText(
                QRect(rect_x + stripe_w, rect_y + 4 + h1, text_rect_w, h2),
                Qt.AlignmentFlag.AlignCenter,
                sub_text,
            )

        # --- 2. Отрисовка бейджей углов (DimensionAngle) ---
        all_angles_list = []
        for ang in self.angles:
            all_angles_list.append((ang, False))
        if self.measure_mode:
            if self.measure_preview_angle is not None:
                all_angles_list.append((self.measure_preview_angle, True))
            elif self.measure_pt1 is not None and self.measure_pt2 is not None and self.measure_current_pt is not None:
                all_angles_list.append((DimensionAngle(self.measure_pt1, self.measure_pt2, self.measure_current_pt), True))

        for ang, is_active in all_angles_list:
            bpos = ang.bisector_point(distance=45.0)
            try:
                wx, wy, wz = math3d.project(bpos[0], bpos[1], bpos[2], mvp, vp)
                if wz < 0.0 or wz > 1.0:
                    continue
                asx = int(wx / dpr)
                asy = int((vp[3] - wy) / dpr)
            except Exception:
                _log.debug("Ошибка проекции биссектрисы углового размера", exc_info=True)
                continue

            ang_stripe = theme_accent if is_active else theme_warning
            try:
                vx, vy, vz = math3d.project(ang.vertex[0], ang.vertex[1], ang.vertex[2], mvp, vp)
                if 0.0 <= vz <= 1.0:
                    vsx, vsy = int(vx / dpr), int((vp[3] - vy) / dpr)
                    painter.setPen(QPen(bg, 1.5))
                    painter.setBrush(ang_stripe)
                    painter.drawEllipse(QPoint(vsx, vsy), 4, 4)
            except Exception as exc:
                _log.debug("Ошибка отрисовки маркера вершины угла: %s", exc)

            deg = ang.angle_deg
            angle_title = ang.name if ang.name else f"∠ {deg:.1f}°"
            if not ang.name and ang.is_right_angle:
                angle_title = "∠ 90.0° [Прямой]"

            angle_sub = f"L1: {ang.distance1:.0f}  L2: {ang.distance2:.0f} мм"

            font_angle = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
            font_ang_sub = QFont("Segoe UI", 7, QFont.Weight.Normal)

            painter.setFont(font_angle)
            fm_ang = painter.fontMetrics()
            w_ang = fm_ang.horizontalAdvance(angle_title)
            h_ang = fm_ang.height()

            painter.setFont(font_ang_sub)
            fm_ang_sub = painter.fontMetrics()
            w_ang_sub = fm_ang_sub.horizontalAdvance(angle_sub)
            h_ang_sub = fm_ang_sub.height()

            stripe_w = 3
            abox_w = max(w_ang, w_ang_sub) + 16 + stripe_w
            abox_h = h_ang + h_ang_sub + 6
            arect_x = asx - abox_w // 2
            arect_y = asy - abox_h // 2

            abadge_rect = QRect(arect_x, arect_y, abox_w, abox_h)
            painter.setPen(QPen(theme_accent if is_active else border, 1.0))
            painter.setBrush(bg)
            painter.drawRoundedRect(abadge_rect, 3, 3)
            painter.fillRect(QRect(arect_x + 1, arect_y + 2, 2, max(1, abox_h - 4)), ang_stripe)

            atext_w = abox_w - stripe_w
            painter.setFont(font_angle)
            painter.setPen(text_col)
            painter.drawText(
                QRect(arect_x + stripe_w, arect_y + 3, atext_w, h_ang),
                Qt.AlignmentFlag.AlignCenter,
                angle_title,
            )

            painter.setFont(font_ang_sub)
            painter.setPen(text_dim)
            painter.drawText(
                QRect(arect_x + stripe_w, arect_y + 4 + h_ang, atext_w, h_ang_sub),
                Qt.AlignmentFlag.AlignCenter,
                angle_sub,
            )

        # --- 3. Отрисовка маркера привязки, силового луча [Ctrl] и компактной подсказки цели ---
        if (self.measure_mode or getattr(self, "ctrl_held", False)) and self.measure_snap_info is not None:
            snap_pt, _snap_desc = self.measure_snap_info
            is_mag = getattr(self, "measure_is_magnetic", False)
            is_ctrl = getattr(self, "ctrl_held", False)
            mouse_pos = getattr(self, "measure_mouse_pos", None)
            screen_pos = getattr(self, "measure_snap_screen_pos", None)

            if screen_pos is None:
                try:
                    wx, wy, wz = math3d.project(snap_pt[0], snap_pt[1], snap_pt[2], mvp, vp)
                    if 0.0 <= wz <= 1.0:
                        screen_pos = (int(wx / dpr), int((vp[3] - wy) / dpr))
                except Exception as exc:
                    _log.debug("Ошибка вычисления экранных координат привязки: %s", exc)

            if screen_pos is not None:
                sx, sy = screen_pos

                if mouse_pos is not None:
                    mx, my = mouse_pos
                    dist_px = math.hypot(sx - mx, sy - my)
                    if dist_px >= 2.0 and is_mag:
                        if is_ctrl:
                            painter.setPen(QPen(QColor(249, 115, 22, 60), 4, Qt.PenStyle.SolidLine))
                            painter.drawLine(mx, my, sx, sy)
                            painter.setPen(QPen(QColor(249, 115, 22, 220), 1.8, Qt.PenStyle.DashLine))
                            painter.drawLine(mx, my, sx, sy)

                            painter.setPen(QPen(QColor(249, 115, 22), 1.5))
                            painter.setBrush(Qt.BrushStyle.NoBrush)
                            painter.drawEllipse(QPoint(mx, my), 3, 3)
                        else:
                            painter.setPen(QPen(QColor(249, 115, 22, 140), 1.4, Qt.PenStyle.DashLine))
                            painter.drawLine(mx, my, sx, sy)

                if is_mag:
                    orange_col = QColor(249, 115, 22)
                    r_sz = 9 if is_ctrl else 8
                    poly = [QPoint(sx, sy - r_sz), QPoint(sx + r_sz, sy), QPoint(sx, sy + r_sz), QPoint(sx - r_sz, sy)]
                    painter.setPen(QPen(orange_col, 2.0))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawPolygon(poly)
                else:
                    painter.setPen(QPen(QColor(249, 115, 22, 180), 1.5))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawEllipse(QPoint(sx, sy), 3, 3)

                # Компактная подсказка элемента под курсором в стиле системной темы
                cur_t = self.measure_current_target
                if self.measure_mode and cur_t is not None and (cur_t.is_hole or cur_t.is_edge or cur_t.is_face):
                    info_text = cur_t.format_hover_summary()
                    font_tip = QFont("Segoe UI", 8)
                    painter.setFont(font_tip)
                    fm_tip = painter.fontMetrics()
                    stripe_w = 3
                    pad_x, pad_y = 7, 3
                    tw = fm_tip.horizontalAdvance(info_text) + pad_x * 2 + stripe_w
                    th = fm_tip.height() + pad_y * 2
                    tx = min(max(8, sx + 14), max(8, self.width() - tw - 8))
                    ty = max(8, sy - th - 10)
                    tip_rect = QRect(tx, ty, tw, th)
                    painter.setPen(QPen(border, 1.0))
                    painter.setBrush(bg)
                    painter.drawRoundedRect(tip_rect, 3, 3)
                    painter.fillRect(QRect(tx + 1, ty + 2, 2, max(1, th - 4)), theme_accent)
                    painter.setPen(text_col)
                    painter.drawText(
                        tip_rect.adjusted(pad_x + stripe_w, 0, -pad_x, 0),
                        Qt.AlignmentFlag.AlignVCenter,
                        info_text,
                    )
