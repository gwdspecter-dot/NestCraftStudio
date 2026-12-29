"""Основной цикл paintGL, сетка, оси, габаритная рамка, рёбра, X-Ray и каркас отверстий."""

from __future__ import annotations

import math
import numpy as np
from models.panel_core import parse_hole_axis
from OpenGL.GL import (
    GL_ARRAY_BUFFER,
    GL_BLEND,
    GL_CCW,
    GL_CLIP_DISTANCE0,
    GL_COLOR_BUFFER_BIT,
    GL_CULL_FACE,
    GL_DEPTH_BUFFER_BIT,
    GL_DEPTH_TEST,
    GL_ELEMENT_ARRAY_BUFFER,
    GL_FALSE,
    GL_GREATER,
    GL_LEQUAL,
    GL_LESS,
    GL_ONE_MINUS_SRC_ALPHA,
    GL_POLYGON_OFFSET_FILL,
    GL_SCISSOR_TEST,
    GL_SRC_ALPHA,
    GL_STENCIL_BUFFER_BIT,
    GL_STENCIL_TEST,
    GL_TEXTURE0,
    GL_TEXTURE_2D,
    GL_TRUE,
    GL_UNPACK_ALIGNMENT,
    glActiveTexture,
    glBindBuffer,
    glBindTexture,
    glBindVertexArray,
    glBlendFunc,
    glClear,
    glClearColor,
    glClearStencil,
    glColorMask,
    glDepthFunc,
    glDepthMask,
    glDisable,
    glEnable,
    glFrontFace,
    glPixelStorei,
    glStencilMask,
    glUseProgram,
    glViewport,
)
from PyQt6.QtGui import QColor
from models.bounding_frame import BoundingFrame
from models.panel import Panel
from ui import gl_render_params
from ui.theme import current_theme


class ViewportSceneRenderMixin:
    """Основной цикл paintGL, сетка, оси, габаритная рамка, рёбра, X-Ray и каркас отверстий."""

    def paintGL(self):
        if not getattr(self, "_gl_ready", False):
            return
        # Контекст текущий — безопасно чистим отложенные VAO/VBO и осиротевшие записи
        self._reconcile_panel_gpu()
        self._flush_gpu_deletes()

        w, h = max(1, self.width()), max(1, self.height())
        # devicePixelRatio для HiDPI
        dpr = float(self.devicePixelRatioF())
        glViewport(0, 0, int(w * dpr), int(h * dpr))
        self._rebuild_matrices(int(w * dpr), int(h * dpr))
        # для unproject/project используем logical? Win coords in Qt are logical;
        # glViewport is physical. Store physical viewport, convert mouse with dpr.
        self._vp_size = (0, 0, int(w * dpr), int(h * dpr))

        # Сброс состояния GL после QPainter оверлея / предыдущих проходов
        glFrontFace(GL_CCW)
        glColorMask(GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE)
        glDepthMask(GL_TRUE)
        glStencilMask(0xFF)
        glDisable(GL_SCISSOR_TEST)
        glDisable(GL_STENCIL_TEST)
        glDisable(GL_BLEND)
        glDisable(GL_CULL_FACE)
        glDisable(GL_POLYGON_OFFSET_FILL)
        glClearColor(1.0, 1.0, 1.0, 1.0)
        glClearStencil(0)
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT | GL_STENCIL_BUFFER_BIT)
        glEnable(GL_DEPTH_TEST)
        glDepthFunc(GL_LESS)
        self._detect_stencil_buffer()

        self.draw_grid()
        self.draw_axes()

        # Активируем аппаратную плоскость сечения GL_CLIP_DISTANCE0 для геометрии деталей
        if self.section_enabled:
            glEnable(GL_CLIP_DISTANCE0)
            self._clip_plane_active = True
        else:
            glDisable(GL_CLIP_DISTANCE0)
            self._clip_plane_active = False

        # Обновляем быстрый список живых 3D-коллизий по текущим позам панелей
        if self.live_collision_mode:
            self._refresh_live_collisions()
        else:
            self._live_collision_hits = []
            self._live_colliding_panels = set()

        if self.display_mode == "xray":
            self._draw_scene_xray()
        else:
            focus_set = self._get_focus_panels_set() if self.ghost_others_mode else set()
            has_ghosts = bool(self.ghost_others_mode and focus_set)
            hover_panel = (
                self._fastener_hover_panel if self.fastener_pick_stage in (1, 2) else None
            )

            if self.display_mode in ("solid", "drawing") and not self.wireframe_only:
                glDepthMask(GL_TRUE)
                glDepthFunc(GL_LESS)
                glDisable(GL_BLEND)
                opaque_panels: list[tuple[Panel, bool]] = []
                # 1-й проход: непрозрачные (фокусные или все) панели
                self._begin_solid_pass()
                try:
                    for block in self.blocks:
                        for panel in block.panels:
                            if not getattr(panel, "visible", True):
                                continue
                            if has_ghosts and panel not in focus_set:
                                continue
                            is_selected = panel.selected or block.selected
                            is_hovered = panel is hover_panel
                            self._draw_panel_solid(
                                panel, is_selected, alpha=1.0, is_hovered=is_hovered
                            )
                            opaque_panels.append((panel, is_selected))
                finally:
                    self._end_solid_pass()

                # 1.5-й проход: «мясистая» stencil-заглушка среза с индивидуальной штриховкой каждой детали
                if (
                    self.section_enabled
                    and self.section_cap_enabled
                    and self._has_stencil_buffer
                    and opaque_panels
                ):
                    self._draw_section_caps(opaque_panels)

                # 2-й проход: полупрозрачные «призраки окружения» без записи в буфер глубины
                if has_ghosts:
                    glEnable(GL_BLEND)
                    glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
                    glDepthMask(GL_FALSE)
                    self._begin_solid_pass()
                    try:
                        for block in self.blocks:
                            for panel in block.panels:
                                if not getattr(panel, "visible", True):
                                    continue
                                if panel in focus_set:
                                    continue
                                is_hovered = panel is hover_panel
                                self._draw_panel_solid(
                                    panel,
                                    False,
                                    alpha=max(self.ghost_alpha, 0.55) if is_hovered else self.ghost_alpha,
                                    is_hovered=is_hovered,
                                )
                    finally:
                        self._end_solid_pass()
                    glDepthMask(GL_TRUE)
                    glDisable(GL_BLEND)

            glDepthFunc(GL_LEQUAL)
            is_drawing = gl_render_params.is_drawing_display_mode(
                self.display_mode, wireframe_only=bool(self.wireframe_only)
            )
            base_edge_col = gl_render_params.compute_panel_edge_color(
                display_mode=self.display_mode,
                wireframe_only=bool(self.wireframe_only),
                is_ghost=False,
            )
            ghost_edge_col = gl_render_params.compute_panel_edge_color(
                display_mode=self.display_mode,
                wireframe_only=bool(self.wireframe_only),
                is_ghost=True,
            )
            base_edge_items: list[tuple[Panel, tuple[float, ...], bool]] = []
            active_edge_items: list[tuple[Panel, tuple[float, ...], bool]] = []
            colliding_set = self._live_colliding_panels
            for block in self.blocks:
                for panel in block.panels:
                    if not getattr(panel, "visible", True):
                        continue
                    is_hovered = panel is hover_panel
                    if has_ghosts and panel not in focus_set:
                        base_edge_items.append((panel, ghost_edge_col, False))
                        if is_hovered:
                            active_edge_items.append((panel, (0.12, 0.52, 0.96), True))
                    else:
                        base_edge_items.append((panel, base_edge_col, True))
                        is_selected = panel.selected or block.selected
                        if panel in colliding_set:
                            active_edge_items.append((panel, (0.98, 0.08, 0.16), True))
                        elif is_selected:
                            active_edge_items.append((panel, (0.95, 0.1, 0.1), True))
                        elif is_hovered:
                            active_edge_items.append((panel, (0.12, 0.52, 0.96), True))
            cache_prefix = "drawing" if is_drawing else "solid"
            self._draw_cached_panel_edges(cache_prefix, base_edge_items)
            if active_edge_items:
                self._draw_cached_panel_edges(f"{cache_prefix}_active", active_edge_items)
            glDepthFunc(GL_LESS)

        # Отключаем клиппинг для вспомогательных гизмо, габаритной рамки, превью крепежа и размерных линий
        glDisable(GL_CLIP_DISTANCE0)
        self._clip_plane_active = False

        if (
            self.workspace_mode == "room"
            and self.room_workspace is not None
            and self.display_mode != "xray"
        ):
            self._draw_room_workspace()

        if self.bounding_frame is not None and self.bounding_frame.visible:
            self._draw_bounding_frame()

        if self.section_enabled:
            self._draw_section_plane_gizmo()

        if self.live_collision_mode and self._live_collision_hits:
            self._draw_live_collision_zones()

        if self.fastener_mode and self.fastener_joint is not None:
            self._draw_joint_and_preview()

        if getattr(self, "auto_fastener_mode", False):
            self._draw_auto_fastener_preview()

        if self._joint_drag_state is not None:
            self._draw_joint_drag_preview()

        if self.assoc_preview_point is not None:
            self._draw_assoc_preview()

        if self._hovered_hole is not None or self._active_hole_owner is not None:
            self._draw_highlighted_holes()

        self._draw_dimensions()

        if self.paste_mode:
            self._draw_paste_preview()
        if self.drag_mode:
            self._draw_drag_preview()
        if self.panel_place_mode:
            self._draw_panel_place_preview()
        if self.machining_mode or self.highlighted_modifier_uid:
            self._draw_machining_preview()

        if hasattr(self, "_draw_guides_3d"):
            self._draw_guides_3d()

        glActiveTexture(GL_TEXTURE0)
        glBindTexture(GL_TEXTURE_2D, 0)
        glPixelStorei(GL_UNPACK_ALIGNMENT, 4)
        glBindBuffer(GL_ARRAY_BUFFER, 0)
        glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, 0)
        glBindVertexArray(0)
        glUseProgram(0)
        glDepthMask(GL_TRUE)
        glDepthFunc(GL_LESS)
        glDisable(GL_BLEND)

    def set_bounding_frame(self, frame: BoundingFrame | None) -> None:
        """Устанавливает или снимает габаритную рамку изделия без изменения панелей."""
        self.bounding_frame = frame.clone() if frame is not None else None
        self.update()

    def set_bounding_frame_visible(self, visible: bool) -> bool:
        """Переключает видимость габаритной рамки без её удаления."""
        if self.bounding_frame is None:
            return False
        self.bounding_frame.visible = bool(visible)
        self.update()
        return self.bounding_frame.visible

    def _draw_bounding_frame(self) -> None:
        """Рисует тонкий контур габаритной рамки изделия без влияния на освещение и выделение."""
        bf = getattr(self, "bounding_frame", None)
        if bf is None or not getattr(bf, "visible", True):
            return
        verts: list[tuple[float, float, float]] = []
        for a, b in bf.edge_segments():
            verts.append(a)
            verts.append(b)
        if len(verts) < 2:
            return
        arr = np.asarray(verts, dtype=np.float32)
        glDepthFunc(GL_LEQUAL)
        glDepthMask(GL_FALSE)
        try:
            # Спокойный бирюзово-синий контур, отчётливо отличающийся от рёбер панелей и выделения
            self._draw_lines(arr, (0.04, 0.54, 0.72))
        finally:
            glDepthMask(GL_TRUE)
            glDepthFunc(GL_LESS)

    def draw_axes(self):
        pts = np.array([
            [0, 0, 0], [300, 0, 0],
            [0, 0, 0], [0, 300, 0],
            [0, 0, 0], [0, 0, 300],
        ], dtype=np.float32)
        # три цвета — три вызова
        self._draw_lines(pts[0:2], (0.9, 0.1, 0.1), 2.5)
        self._draw_lines(pts[2:4], (0.1, 0.8, 0.1), 2.5)
        self._draw_lines(pts[4:6], (0.1, 0.3, 0.9), 2.5)

    def _grid_pixels_per_step(self, step: float) -> float:
        """Сколько пикселей экрана приходится на один шаг сетки (по высоте вида)."""
        h = max(1, self.height())
        view_h = abs(float(self.zoom)) * 0.9  # ±scale, scale=|z|*0.45
        if view_h < 1e-6:
            return 1e6
        return float(step) * h / view_h

    def _build_view_grid_pts(self) -> tuple[np.ndarray | None, np.ndarray | None]:
        """
        «Бесконечная» сетка: покрывает весь видимый экран (углы → плоскость вида).
        Линии всегда k * grid_step через начало координат.
        LOD: если шаг мельче ~4–8 px — рисуем каждый N-й узел; если < 2 px — не рисуем.
        """
        axes = self._view_plane_axes()
        if axes is None:
            return None, None
        bounds = self._visible_plane_bounds()
        if bounds is None:
            return None, None
        lo_a, hi_a, lo_b, hi_b = bounds
        ax_a, ax_b = axes
        step = max(0.1, float(self.grid_step))

        px = self._grid_pixels_per_step(step)
        # Слишком мелко — рябь, сетку не показываем
        if px < 2.0:
            return None, None

        # Подбираем кратный шаг, чтобы линии были ≥ ~7 px
        min_px = 7.0
        if px >= min_px:
            mult = 1
        else:
            mult = max(1, int(math.ceil(min_px / max(px, 1e-9))))
        draw_step = step * mult

        # После огрубления всё ещё слишком плотно (огромный зум-аут)
        if self._grid_pixels_per_step(draw_step) < 2.0:
            return None, None

        key = (
            self.view_name,
            round(step, 4),
            mult,
            round(lo_a, 0),
            round(hi_a, 0),
            round(lo_b, 0),
            round(hi_b, 0),
            round(float(self.zoom), 1),
        )
        if self._grid_cache_key == key and isinstance(self._grid_cache_pts, tuple):
            return self._grid_cache_pts

        def indices(lo, hi, st):
            i0 = int(math.ceil(lo / st - 1e-12))
            i1 = int(math.floor(hi / st + 1e-12))
            # защита от взрыва
            if i1 - i0 > 4000:
                mid = (i0 + i1) // 2
                half = 2000
                i0, i1 = mid - half, mid + half
            return range(i0, i1 + 1)

        minor: list[float] = []
        major: list[float] = []
        # major ≈ каждые 10 исходных шагов сетки
        major_every = max(1, int(math.ceil(10.0 / mult)))

        def add_line(pts_list, va, axis_const, lo_t, hi_t, axis_t):
            p0 = [0.0, 0.0, 0.0]
            p1 = [0.0, 0.0, 0.0]
            p0[axis_const] = va
            p1[axis_const] = va
            p0[axis_t] = lo_t
            p1[axis_t] = hi_t
            pts_list.extend(p0)
            pts_list.extend(p1)

        for i in indices(lo_a, hi_a, draw_step):
            va = i * draw_step
            bucket = major if (i % major_every == 0) else minor
            add_line(bucket, va, ax_a, lo_b, hi_b, ax_b)
        for j in indices(lo_b, hi_b, draw_step):
            vb = j * draw_step
            bucket = major if (j % major_every == 0) else minor
            add_line(bucket, vb, ax_b, lo_a, hi_a, ax_a)

        minor_arr = np.asarray(minor, dtype=np.float32).reshape(-1, 3) if minor else None
        major_arr = np.asarray(major, dtype=np.float32).reshape(-1, 3) if major else None
        self._grid_cache_key = key
        self._grid_cache_pts = (minor_arr, major_arr)
        return minor_arr, major_arr

    def draw_grid(self):
        """Сетка только в ортогональном виде и только если включена."""
        if not self.is_ortho or not self.grid_enabled:
            return
        minor, major = self._build_view_grid_pts()
        if minor is None and major is None:
            return
        minor_col, major_col = gl_render_params.compute_grid_colors(self.display_mode)
        glDisable(GL_DEPTH_TEST)
        if minor is not None and len(minor) >= 2:
            self._draw_lines(minor, minor_col, 1.0)
        if major is not None and len(major) >= 2:
            self._draw_lines(major, major_col, 1.0)
        glEnable(GL_DEPTH_TEST)

    def _overlay_palette(self) -> tuple[QColor, QColor, QColor, QColor, QColor, QColor]:
        """Возвращает цвета текущей темы программы для 2D-оверлеев вьюпорта:
        ``(bg, border, text, text_dim, accent, warning)``.
        """
        t = current_theme()
        bg = QColor(t.bg_panel)
        bg.setAlpha(242)
        return (
            bg,
            QColor(t.border),
            QColor(t.text),
            QColor(t.text_dim),
            QColor(t.accent),
            QColor(t.warning),
        )

    def _draw_panel_edges(self, p: Panel, color, include_features: bool = True):
        """Контур панели (точные B-Rep рёбра или AABB/OBB с пазами) + внутренний каркас отверстий."""
        edge_data = getattr(p, "edge_data", None)
        has_brep_edges = edge_data is not None and len(edge_data) >= 2
        if has_brep_edges:
            self._draw_lines(edge_data, color, 1.0)
            if not include_features:
                return
            # Окружности отверстий уже есть в B-Rep edge_data — дорисовываем только образующие и ось,
            # чтобы отверстия и крепёж внутри детали оставались читаемыми в X-Ray и каркасном виде.
            for hole in getattr(p, "holes", []):
                hx, hy, hz, radius, length, axis = hole[:6]
                self._draw_panel_hole_wire(
                    p, hx, hy, hz, radius, length, axis,
                    segs=24, color=color, width=1.0, draw_circles=False,
                )
            return
        if hasattr(p, "has_rotation") and p.has_rotation() and hasattr(p, "world_corners"):
            corners = p.world_corners()
            self._draw_oriented_box_wireframe(corners, color, 1.0)
        else:
            self._draw_box_wireframe(p.x, p.y, p.z, p.width, p.height, p.depth, color, 1.0)
        if not include_features:
            return
        # Пазы/отверстия: при повороте переводим локальные точки в мир
        for gx, gy, gz, gw, gh, gd in getattr(p, "grooves", []):
            if hasattr(p, "has_rotation") and p.has_rotation() and hasattr(p, "local_to_world"):
                # Рисуем AABB паза в локали через 8 углов → мир (упрощённо — box по world-aabb паза)
                locals_g = [
                    (gx, gy, gz), (gx+gw, gy, gz), (gx+gw, gy+gh, gz), (gx, gy+gh, gz),
                    (gx, gy, gz+gd), (gx+gw, gy, gz+gd), (gx+gw, gy+gh, gz+gd), (gx, gy+gh, gz+gd),
                ]
                wc = [p.local_to_world(*c) for c in locals_g]
                self._draw_oriented_box_wireframe(wc, color, 1.0)
            else:
                self._draw_box_wireframe(p.x + gx, p.y + gy, p.z + gz, gw, gh, gd, color, 1.0)
        for hole in getattr(p, "holes", []):
            hx, hy, hz, radius, length, axis = hole[:6]
            self._draw_panel_hole_wire(p, hx, hy, hz, radius, length, axis, segs=16, color=color, width=1.0)

    def _draw_scene_xray(self):
        """
        Прозрачный вид со скрытыми рёбрами (единый для панелей и помещения):
        1) depth-prepass по заливам панелей и стен/пола/препятствий/мебели помещения
        2) скрытые рёбра (за геометрией) — светло-серые
        3) видимые рёбра — тёмно-серые / чёрные
        """
        panels = []
        for block in self.blocks:
            for panel in block.panels:
                if not getattr(panel, "visible", True):
                    continue
                panels.append((panel, panel.selected or block.selected))

        room_data = (
            self._collect_room_render_data()
            if self.workspace_mode == "room" and self.room_workspace is not None
            else None
        )

        try:
            # --- 1. Depth only (панели + геометрия помещения в едином буфере глубины) ---
            glDisable(GL_BLEND)
            glColorMask(GL_FALSE, GL_FALSE, GL_FALSE, GL_FALSE)
            glDepthMask(GL_TRUE)
            glEnable(GL_DEPTH_TEST)
            glDepthFunc(GL_LESS)
            if panels:
                self._begin_solid_pass()
                try:
                    for p, sel in panels:
                        self._draw_panel_solid(p, sel, alpha=1.0)
                finally:
                    self._end_solid_pass()
            if room_data is not None:
                rf = room_data["rf"]
                if rf.show_floor and room_data["floor_mesh"].vertices:
                    self._draw_simple_mesh(room_data["floor_mesh"], (1.0, 1.0, 1.0), alpha=1.0)
                for w_mesh, _is_sel in room_data["wall_meshes"]:
                    self._draw_simple_mesh(w_mesh, (1.0, 1.0, 1.0), alpha=1.0)
                for o_mesh, _is_sel in room_data["obstacle_meshes"]:
                    self._draw_simple_mesh(o_mesh, (1.0, 1.0, 1.0), alpha=1.0)
                for p_mesh, _rgb in room_data["product_panel_meshes"]:
                    self._draw_simple_mesh(p_mesh, (1.0, 1.0, 1.0), alpha=1.0)
            glColorMask(GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE)

            hover_panel = (
                self._fastener_hover_panel if self.fastener_pick_stage in (1, 2) else None
            )

            # --- 2. Hidden edges (behind surface) — контрастный сплошной контур ---
            glDepthFunc(GL_GREATER)
            glDepthMask(GL_FALSE)
            hid_base_col = gl_render_params.compute_xray_edge_color(hidden=True)
            hid_sel_col = gl_render_params.compute_xray_edge_color(hidden=True, is_selected=True)
            hid_hov_col = gl_render_params.compute_xray_edge_color(hidden=True, is_hovered=True)
            hidden_base: list[tuple[Panel, tuple[float, ...], bool]] = []
            hidden_active: list[tuple[Panel, tuple[float, ...], bool]] = []
            for p, sel in panels:
                hidden_base.append((p, hid_base_col, True))
                if sel:
                    hidden_active.append((p, hid_sel_col, True))
                elif p is hover_panel:
                    hidden_active.append((p, hid_hov_col, True))
            self._draw_cached_panel_edges("xray_hidden", hidden_base)
            if hidden_active:
                self._draw_cached_panel_edges("xray_hidden_active", hidden_active)
            if room_data is not None:
                self._begin_line_batch()
                try:
                    self._draw_room_edge_batches(room_data, hidden_pass=True)
                finally:
                    self._flush_line_batch()

            # --- 3. Visible edges — dark ---
            glDepthFunc(GL_LEQUAL)
            vis_base_col = gl_render_params.compute_xray_edge_color(hidden=False)
            vis_sel_col = gl_render_params.compute_xray_edge_color(hidden=False, is_selected=True)
            vis_hov_col = gl_render_params.compute_xray_edge_color(hidden=False, is_hovered=True)
            vis_base: list[tuple[Panel, tuple[float, ...], bool]] = []
            vis_active: list[tuple[Panel, tuple[float, ...], bool]] = []
            for p, sel in panels:
                vis_base.append((p, vis_base_col, True))
                if sel:
                    vis_active.append((p, vis_sel_col, True))
                elif p is hover_panel:
                    vis_active.append((p, vis_hov_col, True))
            self._draw_cached_panel_edges("xray_visible", vis_base)
            if vis_active:
                self._draw_cached_panel_edges("xray_visible_active", vis_active)
            if room_data is not None:
                self._begin_line_batch()
                try:
                    self._draw_room_edge_batches(room_data, hidden_pass=False)
                finally:
                    self._flush_line_batch()
        finally:
            glColorMask(GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE)
            glDepthMask(GL_TRUE)
            glDepthFunc(GL_LESS)
            glDisable(GL_BLEND)

    def draw_panel(self, p: Panel, is_selected: bool = False):
        if p.mesh_data is None:
            p.rebuild_geometry()

        # 1. Заливка — VBO/VAO + Phong / flat drawing shader
        if self.display_mode in ("solid", "drawing") and not self.wireframe_only:
            self._draw_panel_solid(p, is_selected, alpha=1.0)

        # 2. Контур AABB + пазы + отверстия
        if is_selected:
            color = (0.95, 0.1, 0.1)
        else:
            color = gl_render_params.compute_panel_edge_color(
                display_mode=self.display_mode,
                wireframe_only=bool(self.wireframe_only),
            )
        self._draw_panel_edges(p, color, include_features=True)

    def _draw_oriented_box_wireframe(self, corners, color=(0.15, 0.15, 0.15), width=1.2):
        """Рёбра OBB по 8 углам: 0..3 нижнее основание, 4..7 верхнее."""
        if not corners or len(corners) < 8:
            return
        edges = [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4),
                 (0, 4), (1, 5), (2, 6), (3, 7)]
        pts = []
        for a, b in edges:
            pts.append(corners[a])
            pts.append(corners[b])
        self._draw_lines(np.asarray(pts, dtype=np.float32), color, width)

    def _draw_box_wireframe(self, x, y, z, w, h, d, color=(0.15, 0.15, 0.15), width=1.2):
        x2, y2, z2 = x + w, y + h, z + d
        v = [
            (x, y, z), (x2, y, z), (x2, y2, z), (x, y2, z),
            (x, y, z2), (x2, y, z2), (x2, y2, z2), (x, y2, z2)
        ]
        edges = [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4),
                 (0, 4), (1, 5), (2, 6), (3, 7)]
        pts = []
        for a, b in edges:
            pts.append(v[a])
            pts.append(v[b])
        self._draw_lines(np.asarray(pts, dtype=np.float32), color, width)

    def _draw_cylinder_wire(self, cx, cy, cz, radius, length, axis, segs=20,
                            color=(0.95, 0.55, 0.05), axis_vec=None, u_vec=None, v_vec=None, width=2.0,
                            draw_circles: bool = True):
        r = max(float(radius), 0.5)
        L = float(length)
        if L < 1e-6:
            return

        if axis_vec is not None and u_vec is not None and v_vec is not None:
            ax_x, ax_y, ax_z = float(axis_vec[0]), float(axis_vec[1]), float(axis_vec[2])
            ux, uy, uz = float(u_vec[0]), float(u_vec[1]), float(u_vec[2])
            vx, vy, vz = float(v_vec[0]), float(v_vec[1]), float(v_vec[2])

            def circle(t0):
                bx = cx + ax_x * t0
                by = cy + ax_y * t0
                bz = cz + ax_z * t0
                pts = []
                for i in range(segs):
                    ang = 2.0 * math.pi * i / segs
                    ca, sa = math.cos(ang) * r, math.sin(ang) * r
                    pts.append((
                        bx + ux * ca + vx * sa,
                        by + uy * ca + vy * sa,
                        bz + uz * ca + vz * sa,
                    ))
                return pts

            c0 = circle(0.0)
            c1 = circle(L)
            pts = []
            if draw_circles:
                for i in range(segs):
                    j = (i + 1) % segs
                    pts.append(c0[i])
                    pts.append(c0[j])
                    pts.append(c1[i])
                    pts.append(c1[j])
            step = max(1, segs // 8)
            for i in range(0, segs, step):
                pts.append(c0[i])
                pts.append(c1[i])
            pts.append((cx, cy, cz))
            pts.append((cx + ax_x * L, cy + ax_y * L, cz + ax_z * L))
            self._draw_lines(np.asarray(pts, dtype=np.float32), color, width)
            return

        def circle(t0):
            pts = []
            for i in range(segs):
                ang = 2.0 * math.pi * i / segs
                ca, sa = math.cos(ang), math.sin(ang)
                if axis == "X":
                    pts.append((cx + t0, cy + r * ca, cz + r * sa))
                elif axis == "Y":
                    pts.append((cx + r * ca, cy + t0, cz + r * sa))
                else:
                    pts.append((cx + r * ca, cy + r * sa, cz + t0))
            return pts

        c0 = circle(0.0)
        c1 = circle(L)
        pts = []
        if draw_circles:
            # торцы как LINE_LOOP → пары сегментов
            for i in range(segs):
                j = (i + 1) % segs
                pts.append(c0[i])
                pts.append(c0[j])
                pts.append(c1[i])
                pts.append(c1[j])
        step = max(1, segs // 8)
        for i in range(0, segs, step):
            pts.append(c0[i])
            pts.append(c1[i])
        # ось
        if axis == "X":
            pts.append((cx, cy, cz))
            pts.append((cx + L, cy, cz))
        elif axis == "Y":
            pts.append((cx, cy, cz))
            pts.append((cx, cy + L, cz))
        else:
            pts.append((cx, cy, cz))
            pts.append((cx, cy, cz + L))
        self._draw_lines(np.asarray(pts, dtype=np.float32), color, width)

    def _draw_panel_hole_wire(self, p: Panel, hx: float, hy: float, hz: float, radius: float,
                              length: float, axis: str, segs: int = 20,
                              color=(0.95, 0.55, 0.05), width: float = 2.0,
                              dx: float = 0.0, dy: float = 0.0, dz: float = 0.0,
                              draw_circles: bool = True):
        """Отрисовка каркаса отверстия с учётом поворота панели (OBB)."""
        ax_letter, ax_sign = parse_hole_axis(axis)
        s = float(ax_sign)
        if hasattr(p, "has_rotation") and p.has_rotation() and hasattr(p, "local_to_world") and hasattr(p, "rotate_vector"):
            cx, cy, cz = p.local_to_world(hx, hy, hz)
            cx += dx
            cy += dy
            cz += dz
            if ax_letter == "X":
                axis_vec = p.rotate_vector(s, 0.0, 0.0)
                u_vec = p.rotate_vector(0.0, 1.0, 0.0)
                v_vec = p.rotate_vector(0.0, 0.0, 1.0)
            elif ax_letter == "Y":
                axis_vec = p.rotate_vector(0.0, s, 0.0)
                u_vec = p.rotate_vector(1.0, 0.0, 0.0)
                v_vec = p.rotate_vector(0.0, 0.0, 1.0)
            else:
                axis_vec = p.rotate_vector(0.0, 0.0, s)
                u_vec = p.rotate_vector(1.0, 0.0, 0.0)
                v_vec = p.rotate_vector(0.0, 1.0, 0.0)
            self._draw_cylinder_wire(
                cx, cy, cz, radius, length, ax_letter, segs=segs, color=color,
                axis_vec=axis_vec, u_vec=u_vec, v_vec=v_vec, width=width,
                draw_circles=draw_circles,
            )
        else:
            cx, cy, cz = p.x + dx + hx, p.y + dy + hy, p.z + dz + hz
            self._draw_cylinder_wire(
                cx, cy, cz, radius, length * s, ax_letter, segs=segs, color=color, width=width,
                draw_circles=draw_circles,
            )

    def _draw_hole_marker(self, p: Panel, hole: tuple):
        hx, hy, hz, radius, length, axis = hole[:6]
        self._draw_panel_hole_wire(p, hx, hy, hz, radius, length, axis, segs=24,
                                   color=(0.95, 0.55, 0.05), width=2.0)
