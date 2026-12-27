"""Плоскость сечения, заглушки через stencil-буфер, режим призрака и живые пересечения."""

from __future__ import annotations

import numpy as np
from OpenGL.GL import (
    GL_ALWAYS,
    GL_ARRAY_BUFFER,
    GL_BACK,
    GL_BLEND,
    GL_CCW,
    GL_CLIP_DISTANCE0,
    GL_CULL_FACE,
    GL_DECR_WRAP,
    GL_DEPTH_TEST,
    GL_DYNAMIC_DRAW,
    GL_FALSE,
    GL_FRONT,
    GL_INCR_WRAP,
    GL_KEEP,
    GL_LEQUAL,
    GL_LESS,
    GL_NOTEQUAL,
    GL_POLYGON_OFFSET_FILL,
    GL_STENCIL_BUFFER_BIT,
    GL_STENCIL_TEST,
    GL_TRIANGLES,
    GL_TRUE,
    GL_UNSIGNED_INT,
    glBindBuffer,
    glBindVertexArray,
    glBufferData,
    glClear,
    glClearStencil,
    glColorMask,
    glCullFace,
    glDepthFunc,
    glDepthMask,
    glDisable,
    glDrawArrays,
    glDrawElements,
    glEnable,
    glFrontFace,
    glGetUniformLocation,
    glPolygonOffset,
    glStencilFunc,
    glStencilMask,
    glStencilOp,
    glStencilOpSeparate,
    glUniform1f,
    glUniform2f,
    glUniform3f,
    glUniform4f,
    glUniformMatrix4fv,
    glUseProgram,
)
from cad import math3d
from models.panel import Panel
from ui import gl_render_params


class ViewportSectionCollisionMixin:
    """Плоскость сечения, заглушки через stencil-буфер, режим призрака и живые пересечения."""

    # ------------------------------------------------------------------ Пакет 2: Сечение 3D-вида + Призраки окружения
    def current_section_bounds(self) -> tuple[float, float]:
        """Возвращает (min_coord, max_coord) сцены вдоль текущей оси сечения."""
        return math3d.compute_scene_axis_bounds(self.panels, self.section_axis)

    def current_section_offset(self) -> float:
        """Текущая мировая координата плоскости сечения (мм) по `section_ratio` (0..1)."""
        lo, hi = self.current_section_bounds()
        r = min(max(float(self.section_ratio), 0.0), 1.0)
        return float(lo + (hi - lo) * r)

    def current_section_plane(self) -> tuple[float, float, float, float] | None:
        """Возвращает 4D-уравнение плоскости сечения `(A, B, C, D)` или None, если сечение выключено."""
        if not getattr(self, "section_enabled", False):
            return None
        return math3d.compute_section_clip_plane(
            self.section_axis,
            self.current_section_offset(),
            bool(getattr(self, "section_flip", False)),
        )

    def _apply_clip_plane_uniform(self, prog: int, active_override: bool | None = None) -> None:
        """Передаёт `uClipPlane` в шейдер (`prog`). Если клиппинг выключен — `(0, 0, 0, 1)`."""
        uniform_loc = getattr(self, "_uniform_loc", None)
        cloc = uniform_loc(prog, "uClipPlane") if callable(uniform_loc) else glGetUniformLocation(prog, "uClipPlane")
        if cloc < 0:
            return
        is_active = self._clip_plane_active if active_override is None else bool(active_override)
        plane = self.current_section_plane() if is_active else None
        if plane is not None:
            glUniform4f(cloc, float(plane[0]), float(plane[1]), float(plane[2]), float(plane[3]))
        else:
            glUniform4f(cloc, 0.0, 0.0, 0.0, 1.0)

    def _get_focus_panels_set(self) -> set[Panel]:
        """Возвращает набор фокусных (непрозрачных) деталей для режима «Призраки окружения»."""
        focus: set[Panel] = set()
        for block in self.blocks:
            for p in block.panels:
                if p.selected or block.selected:
                    focus.add(p)
        if self.fastener_anchor is not None:
            focus.add(self.fastener_anchor)
        if self.fastener_joint is not None:
            if getattr(self.fastener_joint, "panel_a", None) is not None:
                focus.add(self.fastener_joint.panel_a)
            if getattr(self.fastener_joint, "panel_b", None) is not None:
                focus.add(self.fastener_joint.panel_b)
        drag_panels = (
            self._active_drag_panels()
            if hasattr(self, "_active_drag_panels")
            else ([self.drag_panel] if getattr(self, "drag_panel", None) is not None else [])
        )
        for dp in drag_panels:
            focus.add(dp)
        return focus

    def _is_panel_ghosted(self, p: Panel, focus_set: set[Panel] | None = None) -> bool:
        """True, если деталь должна рисоваться полупрозрачным призраком и пропускаться при обычном клике."""
        if not getattr(self, "ghost_others_mode", False):
            return False
        fset = self._get_focus_panels_set() if focus_set is None else focus_set
        if not fset:
            return False
        return p not in fset

    def toggle_section_mode(self, enabled: bool | None = None) -> bool:
        """Включает/выключает аппаратное 3D-сечение сцены (`GL_CLIP_DISTANCE0`)."""
        if enabled is None:
            self.section_enabled = not bool(self.section_enabled)
        else:
            self.section_enabled = bool(enabled)
        if self.section_enabled:
            off = self.current_section_offset()
            sign_str = "≥" if self.section_flip else "≤"
            self.fastener_message.emit(
                f"Сечение ВКЛ: ось {self.section_axis} {sign_str} {off:.0f} мм "
                f"({self.section_ratio * 100:.0f}%) | Alt+колесо — сдвиг плоскости"
            )
        else:
            self.fastener_message.emit("Сечение ВЫКЛ")
        self.update()
        return self.section_enabled

    def set_section_axis(self, axis: str) -> None:
        """Задаёт ось плоскости сечения ('X', 'Y' или 'Z')."""
        ax = str(axis or "Z").upper().strip()
        if ax not in ("X", "Y", "Z"):
            ax = "Z"
        self.section_axis = ax
        if self.section_enabled:
            off = self.current_section_offset()
            self.fastener_message.emit(
                f"Ось сечения: {self.section_axis} ({off:.0f} мм, {self.section_ratio * 100:.0f}%)"
            )
        self.update()

    def set_section_ratio(self, ratio: float) -> None:
        """Задаёт положение плоскости сечения в долях габарита сцены (0.0 .. 1.0)."""
        self.section_ratio = min(max(float(ratio), 0.0), 1.0)
        if self.section_enabled:
            off = self.current_section_offset()
            self.fastener_message.emit(
                f"Плоскость сечения {self.section_axis}: {off:.0f} мм ({self.section_ratio * 100:.0f}%)"
            )
        self.update()

    def flip_section_plane(self) -> bool:
        """Инвертирует направление отсечения (какую половину изделия скрывать)."""
        self.section_flip = not bool(self.section_flip)
        if self.section_enabled:
            off = self.current_section_offset()
            sign_str = "≥" if self.section_flip else "≤"
            self.fastener_message.emit(
                f"Направление сечения: оставляем {self.section_axis} {sign_str} {off:.0f} мм"
            )
        self.update()
        return self.section_flip

    def toggle_section_cap(self, enabled: bool | None = None) -> bool:
        """Включает/выключает сплошную stencil-заглушку среза со штриховкой деталей."""
        if enabled is None:
            self.section_cap_enabled = not bool(self.section_cap_enabled)
        else:
            self.section_cap_enabled = bool(enabled)
        if self.section_enabled:
            if self.section_cap_enabled and self._gl_ready and not self._has_stencil_buffer:
                self.fastener_message.emit(
                    "Заглушка сечения недоступна: драйвер OpenGL не выделил stencil-буфер (активен полый срез)"
                )
            else:
                state_str = "ВКЛ (штриховка)" if self.section_cap_enabled else "ВЫКЛ (полый срез)"
                self.fastener_message.emit(f"Заглушка сечения: {state_str}")
        self.update()
        return self.section_cap_enabled

    def _draw_section_caps(self, opaque_panels: list[tuple[Panel, bool]]) -> None:
        """Рисует сплошные «мясистые» заглушки сечения по stencil-буферу с индивидуальной штриховкой.

        Двухпроходный алгоритм на каждую разрезанную панель:
        1. Маска (GL_CLIP_DISTANCE0 ВКЛ, DEPTH_TEST ВЫКЛ, COLOR/DEPTH MASK = FALSE):
           задние грани +1 (GL_INCR_WRAP), передние -1 (GL_DECR_WRAP). Внутри материала
           на плоскости среза stencil != 0, а внутри отверстий/пазов — ровно 0.
        2. Заглушка (GL_CLIP_DISTANCE0 ВЫКЛ, DEPTH_TEST LEQUAL, DEPTH_MASK = TRUE,
           CULL_FACE = BACK, STENCIL != 0): рисует квад в плоскости среза с процедурной
           антиалиасинговой штриховкой (fwidth) и записывает точную глубину среза в Z-буфер.
        """
        if (
            not self._prog_section_mask
            or not self._prog_section_cap
            or not self._cap_vao
            or not self._cap_vbo
        ):
            return
        plane = self.current_section_plane()
        if plane is None:
            return

        axis = str(self.section_axis or "Z").upper()
        offset = self.current_section_offset()
        flip = bool(self.section_flip)
        key_dir, fill_dir, _view_dir = gl_render_params.compute_camera_studio_lights(
            self.rot_x, self.rot_y
        )

        # Кэшируем uniform-локации до цикла по панелям
        mask_mvp_loc = glGetUniformLocation(self._prog_section_mask, "uMVP")
        mask_clip_loc = glGetUniformLocation(self._prog_section_mask, "uClipPlane")

        cap_mvp_loc = glGetUniformLocation(self._prog_section_cap, "uMVP")
        cap_color_loc = glGetUniformLocation(self._prog_section_cap, "uCapColor")
        cap_hatch_loc = glGetUniformLocation(self._prog_section_cap, "uHatchColor")
        cap_norm_loc = glGetUniformLocation(self._prog_section_cap, "uCapNormal")
        cap_u_loc = glGetUniformLocation(self._prog_section_cap, "uHatchAxisU")
        cap_v_loc = glGetUniformLocation(self._prog_section_cap, "uHatchAxisV")
        cap_dir_loc = glGetUniformLocation(self._prog_section_cap, "uHatchDir")
        cap_sp_loc = glGetUniformLocation(self._prog_section_cap, "uHatchSpacing")
        cap_key_loc = glGetUniformLocation(self._prog_section_cap, "uKeyDir")
        cap_fill_loc = glGetUniformLocation(self._prog_section_cap, "uFillDir")

        colliding_set = self._live_colliding_panels if self.live_collision_mode else set()

        try:
            glEnable(GL_STENCIL_TEST)
            glDisable(GL_BLEND)
            for idx, (panel, is_selected) in enumerate(opaque_panels):
                if not math3d.panel_intersects_section_plane(panel, axis, offset):
                    continue
                gpu = self._panel_gpu.get(self._panel_gpu_key(panel))
                if gpu is None or not gpu.get("count"):
                    continue

                if hasattr(panel, "world_aabb"):
                    mn, mx = panel.world_aabb()
                else:
                    x0, y0, z0 = float(panel.x), float(panel.y), float(panel.z)
                    mn = (x0, y0, z0)
                    mx = (x0 + float(panel.width), y0 + float(panel.height), z0 + float(panel.depth))

                verts_6, cap_normal, u_axis, v_axis = math3d.compute_section_cap_quad(
                    axis, offset, flip, mn, mx, pad=20.0
                )
                style = gl_render_params.compute_section_cap_style(
                    panel,
                    panel_index=idx,
                    is_selected=is_selected,
                    is_colliding=(panel in colliding_set),
                )

                # --- Проход 1: заполнение stencil-маски для текущей панели ---
                glFrontFace(GL_CCW)
                glStencilMask(0xFF)
                glClearStencil(0)
                glClear(GL_STENCIL_BUFFER_BIT)
                glEnable(GL_CLIP_DISTANCE0)
                glDisable(GL_DEPTH_TEST)
                glDisable(GL_CULL_FACE)
                glDisable(GL_POLYGON_OFFSET_FILL)
                glColorMask(GL_FALSE, GL_FALSE, GL_FALSE, GL_FALSE)
                glDepthMask(GL_FALSE)
                glStencilFunc(GL_ALWAYS, 0, 0xFF)
                glStencilOpSeparate(GL_BACK, GL_KEEP, GL_KEEP, GL_INCR_WRAP)
                glStencilOpSeparate(GL_FRONT, GL_KEEP, GL_KEEP, GL_DECR_WRAP)

                glUseProgram(self._prog_section_mask)
                glUniformMatrix4fv(mask_mvp_loc, 1, GL_TRUE, self._mvp)
                glUniform4f(
                    mask_clip_loc,
                    float(plane[0]),
                    float(plane[1]),
                    float(plane[2]),
                    float(plane[3]),
                )
                glBindVertexArray(gpu["vao"])
                glDrawElements(GL_TRIANGLES, gpu["count"], GL_UNSIGNED_INT, None)

                # --- Проход 2: заливка и штриховка заглушки только там, где stencil != 0 ---
                glDisable(GL_CLIP_DISTANCE0)
                glColorMask(GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE)
                glDepthMask(GL_TRUE)
                glEnable(GL_DEPTH_TEST)
                glDepthFunc(GL_LEQUAL)
                glEnable(GL_CULL_FACE)
                glCullFace(GL_BACK)
                glEnable(GL_POLYGON_OFFSET_FILL)
                glPolygonOffset(1.0, 1.5)
                glStencilMask(0x00)
                glStencilFunc(GL_NOTEQUAL, 0, 0xFF)
                glStencilOp(GL_KEEP, GL_KEEP, GL_KEEP)

                cap_arr = np.ascontiguousarray(verts_6, dtype=np.float32)
                glUseProgram(self._prog_section_cap)
                glUniformMatrix4fv(cap_mvp_loc, 1, GL_TRUE, self._mvp)
                glUniform3f(cap_color_loc, *style["cap_color"])
                glUniform3f(cap_hatch_loc, *style["hatch_color"])
                glUniform3f(cap_norm_loc, *cap_normal)
                glUniform3f(cap_u_loc, *u_axis)
                glUniform3f(cap_v_loc, *v_axis)
                glUniform2f(cap_dir_loc, *style["hatch_dir"])
                glUniform1f(cap_sp_loc, float(style["hatch_spacing_mm"]))
                glUniform3f(cap_key_loc, *key_dir)
                glUniform3f(cap_fill_loc, *fill_dir)

                glBindVertexArray(self._cap_vao)
                glBindBuffer(GL_ARRAY_BUFFER, self._cap_vbo)
                glBufferData(GL_ARRAY_BUFFER, cap_arr.nbytes, cap_arr, GL_DYNAMIC_DRAW)
                glDrawArrays(GL_TRIANGLES, 0, 6)
        finally:
            glDisable(GL_STENCIL_TEST)
            glStencilMask(0xFF)
            glStencilFunc(GL_ALWAYS, 0, 0xFF)
            glStencilOp(GL_KEEP, GL_KEEP, GL_KEEP)
            glDisable(GL_CULL_FACE)
            glDisable(GL_POLYGON_OFFSET_FILL)
            glColorMask(GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE)
            glDepthMask(GL_TRUE)
            glEnable(GL_DEPTH_TEST)
            glDepthFunc(GL_LESS)
            if self.section_enabled:
                glEnable(GL_CLIP_DISTANCE0)
            glBindVertexArray(0)
            glUseProgram(0)

    def toggle_ghost_others_mode(self, enabled: bool | None = None) -> bool:
        """Включает/выключает режим «Призраки окружения» (Isolate / Ghost Others)."""
        if enabled is None:
            self.ghost_others_mode = not bool(self.ghost_others_mode)
        else:
            self.ghost_others_mode = bool(enabled)
        if self.ghost_others_mode:
            fset = self._get_focus_panels_set()
            if fset:
                self.fastener_message.emit(
                    f"Призраки окружения ВКЛ: в фокусе деталей — {len(fset)} (остальные прозрачны и пропускают клик)"
                )
            else:
                self.fastener_message.emit(
                    "Призраки окружения ВКЛ: выделите деталь или стык, чтобы приглушить остальные панели"
                )
        else:
            self.fastener_message.emit("Призраки окружения ВЫКЛ")
        self.update()
        return self.ghost_others_mode

    def _draw_section_plane_gizmo(self) -> None:
        """Рисует янтарную габаритную рамку плоскости сечения в 3D."""
        if not self.section_enabled:
            return
        x_lo, x_hi = math3d.compute_scene_axis_bounds(self.panels, "X")
        y_lo, y_hi = math3d.compute_scene_axis_bounds(self.panels, "Y")
        z_lo, z_hi = math3d.compute_scene_axis_bounds(self.panels, "Z")
        pad = 35.0
        x0, x1 = x_lo - pad, x_hi + pad
        y0, y1 = y_lo - pad, y_hi + pad
        z0, z1 = z_lo - pad, z_hi + pad
        off = self.current_section_offset()
        ax = self.section_axis.upper()
        if ax == "X":
            corners = [(off, y0, z0), (off, y1, z0), (off, y1, z1), (off, y0, z1)]
        elif ax == "Y":
            corners = [(x0, off, z0), (x1, off, z0), (x1, off, z1), (x0, off, z1)]
        else:
            corners = [(x0, y0, off), (x1, y0, off), (x1, y1, off), (x0, y1, off)]
        pts = []
        for i in range(4):
            pts.append(corners[i])
            pts.append(corners[(i + 1) % 4])
        self._draw_lines(np.asarray(pts, dtype=np.float32), (0.96, 0.58, 0.08), 1.5)

    def toggle_live_collision_mode(self, enabled: bool | None = None) -> bool:
        """Включает/выключает живую подсветку 3D-коллизий деталей в реальном времени."""
        if enabled is None:
            self.live_collision_mode = not bool(self.live_collision_mode)
        else:
            self.live_collision_mode = bool(enabled)
        self._live_collision_cache_key = None
        if self.live_collision_mode:
            hits = self._refresh_live_collisions()
            if hits:
                self.fastener_message.emit(
                    f"Живые коллизии ВКЛ: обнаружено пересечений — {len(hits)}"
                )
            else:
                self.fastener_message.emit("Живые коллизии ВКЛ: пересечений не обнаружено")
        else:
            self._live_collision_hits = []
            self._live_colliding_panels = set()
            self.fastener_message.emit("Живые коллизии ВЫКЛ")
        self.update()
        return self.live_collision_mode

    def _refresh_live_collisions(self) -> list[tuple[Panel, Panel, tuple[float, float, float, float, float, float], float]]:
        """Мгновенно обновляет список 3D-коллизий при изменении поз панелей (с кэшированием по pose_key)."""
        panels = self.panels
        key = tuple(
            (id(p), p.pose_key() if hasattr(p, "pose_key") else (p.x, p.y, p.z, p.width, p.height, p.depth))
            for p in panels
            if getattr(p, "visible", True)
        )
        if self._live_collision_cache_key == key:
            return self._live_collision_hits
        self._live_collision_cache_key = key
        hits = math3d.find_live_panel_collisions(panels)
        self._live_collision_hits = hits
        colliding: set[Panel] = set()
        for pa, pb, _box, _vol in hits:
            colliding.add(pa)
            colliding.add(pb)
        self._live_colliding_panels = colliding
        return hits

    def _draw_live_collision_zones(self) -> None:
        """Рисует ярко-красные 3D-боксы зон физического врезания деталей с диагональной штриховкой."""
        if not self._live_collision_hits:
            return
        glDisable(GL_DEPTH_TEST)
        pts: list[tuple[float, float, float]] = []
        edges = [
            (0, 1), (1, 2), (2, 3), (3, 0),
            (4, 5), (5, 6), (6, 7), (7, 4),
            (0, 4), (1, 5), (2, 6), (3, 7),
            # Диагонали граней для визуальной штриховки объёма коллизии
            (0, 2), (1, 3), (4, 6), (5, 7),
            (0, 5), (1, 4), (2, 7), (3, 6),
        ]
        for _pa, _pb, box, _vol in self._live_collision_hits:
            x, y, z, w, h, d = box
            x2, y2, z2 = x + w, y + h, z + d
            v = [
                (x, y, z), (x2, y, z), (x2, y2, z), (x, y2, z),
                (x, y, z2), (x2, y, z2), (x2, y2, z2), (x, y2, z2),
            ]
            for a, b in edges:
                pts.append(v[a])
                pts.append(v[b])
        if pts:
            self._draw_lines(np.asarray(pts, dtype=np.float32), (0.98, 0.12, 0.20), 2.0)
        glEnable(GL_DEPTH_TEST)
