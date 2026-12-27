"""Интерактивное перетаскивание деталей, копирование/вставка и призрачный предпросмотр."""

from __future__ import annotations

import numpy as np
from OpenGL.GL import (
    GL_BLEND,
    GL_DEPTH_TEST,
    GL_FALSE,
    GL_ONE_MINUS_SRC_ALPHA,
    GL_POLYGON_OFFSET_FILL,
    GL_SRC_ALPHA,
    GL_TRIANGLES,
    GL_TRUE,
    GL_UNSIGNED_INT,
    glBindVertexArray,
    glBlendFunc,
    glDepthMask,
    glDisable,
    glDrawElements,
    glEnable,
    glGetUniformLocation,
    glPolygonOffset,
    glUniform1f,
    glUniform3f,
    glUniformMatrix4fv,
    glUseProgram,
)
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QColor, QPainter, QPen
from app.clipboard import capture_selection, materialize, panel_dict_preview_corners
from app.undo import PasteBlocksCommand
from cad import math3d
from infra.logging_setup import get_logger
from models.panel import Panel

_log = get_logger("viewport")


class ViewportDragPasteMixin:
    """Интерактивное перетаскивание деталей, копирование/вставка и призрачный предпросмотр."""

    def _stop_machining_and_placement_modes(self) -> None:
        """Отключает конфликтующие режимы обработок, направляющих и постановки панелей."""
        if getattr(self, "machining_mode", False) and hasattr(self, "stop_machining_mode"):
            self.stop_machining_mode(quiet=True)
        if getattr(self, "panel_place_mode", False) and hasattr(self, "stop_panel_placement"):
            self.stop_panel_placement(quiet=True)
        if getattr(self, "auto_fastener_mode", False) and hasattr(self, "cancel_auto_fastener_mode"):
            self.cancel_auto_fastener_mode(quiet=True)
        if getattr(self, "guide_mode", False) and hasattr(self, "stop_guide_mode"):
            self.stop_guide_mode(quiet=True)
        if getattr(self, "stretch_mode", False) and hasattr(self, "cancel_stretch_mode"):
            self.cancel_stretch_mode(quiet=True)

    def _collect_movable_selection(self) -> tuple[list[Panel], list]:
        """Возвращает (выделенные_панели, целые_выделенные_блоки) для группового перемещения.

        Учитывает как отдельные выделенные панели (Shift+клик / рамка), так и целиком
        выделенные блоки/корпуса в дереве структуры (аналогично Ctrl+C).
        """
        panels: list[Panel] = []
        seen_ids: set[int] = set()
        whole_blocks: list = []

        for b in self.blocks:
            is_root = bool(getattr(b, "is_root", False))
            if not is_root and getattr(b, "selected", False):
                whole_blocks.append(b)
                for p in getattr(b, "panels", []) or []:
                    pid = id(p)
                    if pid not in seen_ids:
                        seen_ids.add(pid)
                        panels.append(p)

        for b in self.blocks:
            for p in getattr(b, "panels", []) or []:
                if getattr(p, "selected", False):
                    pid = id(p)
                    if pid not in seen_ids:
                        seen_ids.add(pid)
                        panels.append(p)

        # Если все панели не-корневого блока вошли в выборку, двигаем и origin блока (ParametricCabinet)
        whole_ids = {id(b) for b in whole_blocks}
        for b in self.blocks:
            if bool(getattr(b, "is_root", False)) or id(b) in whole_ids:
                continue
            b_panels = getattr(b, "panels", None) or []
            if b_panels and all(id(p) in seen_ids for p in b_panels):
                whole_blocks.append(b)
                whole_ids.add(id(b))

        return panels, whole_blocks

    def _active_drag_panels(self) -> list[Panel]:
        """Возвращает список панелей, участвующих в текущем интерактивном перемещении (G)."""
        panels = getattr(self, "drag_panels", None)
        if panels:
            return list(panels)
        dp = getattr(self, "drag_panel", None)
        return [dp] if dp is not None else []

    def start_drag_mode(
        self,
        panel: Panel | None = None,
        panels: list[Panel] | None = None,
    ):
        """Активирует режим перемещения выделенных деталей/блоков по клавише G:
        Порядок:
        1) Нажали G
        2) Однократный клик ЛКМ по точке за которую тащим (угол, ребро, центр)
        3) Выделенные детали сразу следуют за курсором (без зажатия кнопок!)
        4) Клик ЛКМ по целевой точке — детали зафиксированы
        """
        drag_blocks: list = []
        if panels is not None:
            drag_panels = [p for p in panels if p is not None]
        elif panel is not None:
            drag_panels = [panel]
        else:
            drag_panels, drag_blocks = self._collect_movable_selection()

        if not drag_panels:
            self.fastener_message.emit(
                "Перемещение (G): сначала выберите деталь или блок (ЛКМ), затем нажмите G"
            )
            return

        self.stop_measure_mode()
        self.stop_fastener_mode()
        self._stop_machining_and_placement_modes()
        self.setMouseTracking(True)

        primary = drag_panels[0]
        self.drag_mode = True
        self.drag_stage = 1  # ЭТАП 1: ожидание клика по точке зацепа!
        self.drag_panel = primary
        self.drag_panels = list(drag_panels)
        self.drag_blocks = list(drag_blocks)
        self.drag_orig_pos = (float(primary.x), float(primary.y), float(primary.z))
        self.drag_orig_positions = [
            (float(p.x), float(p.y), float(p.z)) for p in drag_panels
        ]
        self.drag_base_point = None
        self.drag_base_desc = ""
        self.drag_target_point = None
        self.drag_target_desc = ""

        # Сразу определяем точку под текущим положением курсора для быстрой подсветки
        mx = self.last_mouse_pos.x() if hasattr(self, "last_mouse_pos") and not self.last_mouse_pos.isNull() else self.width() // 2
        my = self.last_mouse_pos.y() if hasattr(self, "last_mouse_pos") and not self.last_mouse_pos.isNull() else self.height() // 2
        self.drag_hover_point, self.drag_hover_desc = self._find_base_snap_point(mx, my)

        if len(drag_panels) == 1:
            msg = f"[G] Выберите базовую точку [{primary.name}] (ЛКМ) | Esc — отмена"
        else:
            msg = (
                f"[G] Выберите базовую точку (выбрано деталей: {len(drag_panels)}) "
                "(ЛКМ) | Esc — отмена"
            )
        self.fastener_message.emit(msg)
        self.update()

    def cancel_drag_mode(self, quiet: bool = False):
        """Отменяет режим перемещения без изменения положения деталей."""
        self.drag_mode = False
        self.drag_stage = 0
        self.drag_panel = None
        self.drag_panels = []
        self.drag_blocks = []
        self.drag_orig_pos = None
        self.drag_orig_positions = []
        self.drag_base_point = None
        self.drag_base_desc = ""
        self.drag_target_point = None
        self.drag_target_desc = ""
        self.drag_hover_point = None
        self.drag_hover_desc = ""
        self.drag_axis_lock = None
        if not quiet:
            self.fastener_message.emit("Перемещение отменено")
        self.update()

    def copy_selection(self) -> None:
        """Ctrl+C: снимок выделения → ждём клик точки привязки."""
        self.cancel_drag_mode(quiet=True)
        self._stop_machining_and_placement_modes()
        if (
            getattr(self, "fastener_mode", False)
            or getattr(self, "fastener_pick_stage", 0) != 0
            or getattr(self, "fastener_pick_second", False)
        ):
            self.stop_fastener_mode()
        payload = capture_selection(self.blocks)
        if payload is None:
            self.fastener_message.emit("Копирование: сначала выделите панели или блок")
            return
        self.clipboard = payload
        self.clipboard_await_anchor = True
        self.paste_mode = False
        self.paste_target_point = None
        n = payload.count_panels
        b = payload.count_blocks
        self.fastener_message.emit(
            f"Скопировано: панелей {n}" + (f", блоков {b}" if b else "")
            + " — кликните точку привязки на оригинале, затем Ctrl+V"
        )
        self.update()

    def cancel_paste_mode(self, quiet: bool = False) -> None:
        self.clipboard_await_anchor = False
        self.paste_mode = False
        self.paste_target_point = None
        if not quiet:
            self.fastener_message.emit("Вставка отменена")
        self.update()

    def begin_paste_mode(self) -> None:
        """Ctrl+V: превью вставки (нужны буфер и точка привязки)."""
        if self.clipboard is None:
            self.fastener_message.emit("Буфер пуст — сначала Ctrl+C")
            return
        if self.clipboard.anchor is None:
            self.clipboard_await_anchor = True
            self.fastener_message.emit("Сначала кликните точку привязки на оригинале")
            return
        self.cancel_drag_mode(quiet=True)
        self._stop_machining_and_placement_modes()
        self.paste_mode = True
        self.clipboard_await_anchor = False
        self.setMouseTracking(True)
        self.fastener_message.emit(
            "Вставка: наведите курсор и кликните место размещения | Esc — отмена"
        )
        self.update()

    def _place_clipboard_at(self, target: np.ndarray) -> None:
        if self.clipboard is None or self.clipboard.anchor is None:
            return
        try:
            new_blocks = materialize(
                self.clipboard,
                (float(target[0]), float(target[1]), float(target[2])),
            )
        except Exception as exc:
            _log.exception("paste failed")
            self.fastener_message.emit(f"Ошибка вставки: {exc}")
            return
        if not new_blocks:
            self.fastener_message.emit("Нечего вставлять")
            return
        # снять выделение со старых
        for b in self.blocks:
            b.selected = False
            for p in b.panels:
                p.selected = False
        cmd = PasteBlocksCommand(self.blocks, new_blocks, description="Вставка")
        self.undo_stack.push(cmd, execute=True)
        self.paste_mode = False
        self.paste_target_point = None
        # буфер оставляем — можно вставлять ещё раз
        n = sum(len(b.panels) for b in new_blocks)
        self.fastener_message.emit(f"Вставлено панелей: {n}")
        self.scene_structure_changed.emit()
        self.update()

    def _draw_ghost_panel(self, p: Panel, dx: float, dy: float, dz: float):
        """Отрисовывает полупрозрачный 3D фантом панели со смещением (dx, dy, dz)."""
        if p.mesh_data is None:
            p.rebuild_geometry()
        gpu = self._upload_panel_gpu(p)
        if gpu is not None:
            glEnable(GL_BLEND)
            glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
            glEnable(GL_DEPTH_TEST)
            glDepthMask(GL_FALSE)
            glEnable(GL_POLYGON_OFFSET_FILL)
            glPolygonOffset(1.5, 2.0)
            glUseProgram(self._prog_solid)
            mvp_loc = glGetUniformLocation(self._prog_solid, "uMVP")
            t_mat = math3d.translate(dx, dy, dz)
            mvp_translated = math3d.mul(self._mvp, t_mat)
            glUniformMatrix4fv(mvp_loc, 1, GL_TRUE, mvp_translated)
            glUniform3f(glGetUniformLocation(self._prog_solid, "uColor"), 0.15, 0.78, 0.98)
            self._apply_studio_light_uniforms(self._prog_solid)
            self._apply_clip_plane_uniform(self._prog_solid, active_override=False)
            aloc = glGetUniformLocation(self._prog_solid, "uAlpha")
            if aloc >= 0:
                glUniform1f(aloc, 0.45)
            glBindVertexArray(gpu["vao"])
            glDrawElements(GL_TRIANGLES, gpu["count"], GL_UNSIGNED_INT, None)
            glBindVertexArray(0)
            glUseProgram(0)
            glDisable(GL_POLYGON_OFFSET_FILL)
            glDepthMask(GL_TRUE)
            glDisable(GL_BLEND)

        # Контуры рёбер и вырезов смещённого тела (с учётом поворота OBB)
        color = (0.05, 0.9, 1.0)
        if hasattr(p, "has_rotation") and p.has_rotation() and hasattr(p, "world_corners"):
            corners = [(cx + dx, cy + dy, cz + dz) for cx, cy, cz in p.world_corners()]
            self._draw_oriented_box_wireframe(corners, color, 1.5)
        else:
            self._draw_box_wireframe(p.x + dx, p.y + dy, p.z + dz, p.width, p.height, p.depth, color, 1.5)
        for gx, gy, gz, gw, gh, gd in getattr(p, "grooves", []):
            if hasattr(p, "has_rotation") and p.has_rotation() and hasattr(p, "local_to_world"):
                locals_g = [
                    (gx, gy, gz), (gx + gw, gy, gz), (gx + gw, gy + gh, gz), (gx, gy + gh, gz),
                    (gx, gy, gz + gd), (gx + gw, gy, gz + gd), (gx + gw, gy + gh, gz + gd), (gx, gy + gh, gz + gd),
                ]
                wc = []
                for c in locals_g:
                    wx, wy, wz = p.local_to_world(*c)
                    wc.append((wx + dx, wy + dy, wz + dz))
                self._draw_oriented_box_wireframe(wc, color, 1.2)
            else:
                self._draw_box_wireframe(p.x + dx + gx, p.y + dy + gy, p.z + dz + gz, gw, gh, gd, color, 1.2)
        for hole in getattr(p, "holes", []):
            hx, hy, hz, radius, length, axis = hole[:6]
            self._draw_panel_hole_wire(p, hx, hy, hz, radius, length, axis, color=color, dx=dx, dy=dy, dz=dz)

    def _draw_drag_preview(self):
        """Отрисовывает 3D вектор перемещения и полупрозрачные фантомы перетаскиваемых панелей."""
        drag_panels = self._active_drag_panels()
        if not self.drag_mode or not drag_panels:
            return

        if self.drag_stage == 2 and self.drag_base_point is not None and self.drag_target_point is not None:
            delta = self.drag_target_point - self.drag_base_point
            dx, dy, dz = float(delta[0]), float(delta[1]), float(delta[2])

            # 1. 3D вектор перемещения (линия от базы к цели)
            line_pts = np.array([
                self.drag_base_point,
                self.drag_target_point,
            ], dtype=np.float32)
            self._draw_lines(line_pts, (0.05, 0.85, 1.0), 1.5)

            # 2. Фантомные тела всех перетаскиваемых панелей
            for dp in drag_panels:
                self._draw_ghost_panel(dp, dx, dy, dz)

    def _draw_paste_preview(self):
        """Фантомы копируемых панелей со сдвигом anchor→target."""
        if not self.paste_mode or self.clipboard is None or self.clipboard.anchor is None:
            return
        if self.paste_target_point is None:
            return
        ax, ay, az = self.clipboard.anchor
        tpt = self.paste_target_point
        dx = float(tpt[0]) - float(ax)
        dy = float(tpt[1]) - float(ay)
        dz = float(tpt[2]) - float(az)
        # линия привязки
        line = np.array([[ax, ay, az], [float(tpt[0]), float(tpt[1]), float(tpt[2])]], dtype=np.float32)
        self._draw_lines(line, (0.2, 0.9, 0.35), 1.5)
        # фантомы из исходных панелей (до клонирования)
        ghosts = []
        for bd in self.clipboard.block_dicts:
            for pd in bd.get("panels") or []:
                ghosts.append(pd)
        ghosts.extend(self.clipboard.free_panel_dicts)
        for pd in ghosts:
            try:
                rx = float(pd.get("rx", 0.0) or 0.0)
                ry = float(pd.get("ry", 0.0) or 0.0)
                rz = float(pd.get("rz", 0.0) or 0.0)
                if abs(rx) > 1e-6 or abs(ry) > 1e-6 or abs(rz) > 1e-6:
                    corners = panel_dict_preview_corners(pd, dx, dy, dz)
                    self._draw_oriented_box_wireframe(corners, (0.15, 0.85, 0.35), 1.2)
                else:
                    x = float(pd.get("x", 0)) + dx
                    y = float(pd.get("y", 0)) + dy
                    z = float(pd.get("z", 0)) + dz
                    w = float(pd.get("width", 100))
                    h = float(pd.get("height", 16))
                    d = float(pd.get("depth", 100))
                    self._draw_box_wireframe(x, y, z, w, h, d, (0.15, 0.85, 0.35), 1.2)
            except Exception as exc:
                _log.debug("Paste preview wireframe skipped: %s", exc)
                continue

    def _draw_drag_overlay(self, painter: QPainter):
        """Отрисовывает только компактные 2D-маркеры базовой и целевой точек при перемещении (G)."""
        if not self.drag_mode:
            return

        dpr = float(self.devicePixelRatioF())
        vp = self._vp_size
        mvp = self._mvp

        if self.drag_stage == 1:
            # Маркер точки зацепа под курсором на выбранной детали
            if self.drag_hover_point is not None:
                pt = self.drag_hover_point
                try:
                    wx, wy, wz = math3d.project(pt[0], pt[1], pt[2], mvp, vp)
                    if 0.0 <= wz <= 1.0:
                        sx = int(wx / dpr)
                        sy = int((vp[3] - wy) / dpr)

                        painter.setPen(QPen(QColor(249, 115, 22), 2.0))
                        painter.setBrush(Qt.BrushStyle.NoBrush)
                        poly = [QPoint(sx, sy - 8), QPoint(sx + 8, sy), QPoint(sx, sy + 8), QPoint(sx - 8, sy)]
                        painter.drawPolygon(poly)
                except Exception as exc:
                    _log.debug("Ошибка отрисовки маркера зацепа (drag stage 1): %s", exc)
        elif self.drag_stage == 2:
            # Маркер исходной базовой точки
            if self.drag_base_point is not None:
                bpt = self.drag_base_point
                try:
                    wx, wy, wz = math3d.project(bpt[0], bpt[1], bpt[2], mvp, vp)
                    if 0.0 <= wz <= 1.0:
                        bsx = int(wx / dpr)
                        bsy = int((vp[3] - wy) / dpr)
                        painter.setPen(QPen(QColor(245, 115, 20), 2))
                        painter.setBrush(QColor(245, 115, 20, 60))
                        painter.drawEllipse(QPoint(bsx, bsy), 6, 6)
                        painter.setBrush(QColor(255, 255, 255))
                        painter.drawEllipse(QPoint(bsx, bsy), 2, 2)
                except Exception as exc:
                    _log.debug("Ошибка отрисовки базовой точки (drag stage 2): %s", exc)

            # Маркер целевой точки (перекрестие без всплывающей плашки)
            if self.drag_target_point is not None:
                tpt = self.drag_target_point
                try:
                    wx, wy, wz = math3d.project(tpt[0], tpt[1], tpt[2], mvp, vp)
                    if 0.0 <= wz <= 1.0:
                        tsx = int(wx / dpr)
                        tsy = int((vp[3] - wy) / dpr)
                        painter.setPen(QPen(QColor(0, 120, 212), 1.8))
                        painter.setBrush(QColor(0, 120, 212, 55))
                        painter.drawEllipse(QPoint(tsx, tsy), 7, 7)
                        painter.drawLine(tsx - 11, tsy, tsx + 11, tsy)
                        painter.drawLine(tsx, tsy - 11, tsx, tsy + 11)
                except Exception as exc:
                    _log.debug("Ошибка отрисовки целевого маркера перетаскивания: %s", exc)
