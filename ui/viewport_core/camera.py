"""Камера, стандартные виды, анимация, матрицы проекции и лучи 3D-вьюпорта."""

from __future__ import annotations

import math
import numpy as np
from cad import math3d
from cad.room_geometry import product_world_corners_3d
from models.panel import Panel
from ui import gl_render_params


class ViewportCameraMixin:
    """Камера, стандартные виды, анимация, матрицы проекции и лучи 3D-вьюпорта."""

    def _focus_reference_point(self) -> tuple[float, float, float]:
        """Опорная 3D-точка для вращения камеры: центр выделенных деталей или центр всей сцены."""
        sel = self.get_selected_panels()
        if sel:
            min_x = min(float(p.x) for p in sel)
            min_y = min(float(p.y) for p in sel)
            min_z = min(float(p.z) for p in sel)
            max_x = max(float(p.x) + float(p.width) for p in sel)
            max_y = max(float(p.y) + float(p.height) for p in sel)
            max_z = max(float(p.z) + float(p.depth) for p in sel)
            return (0.5 * (min_x + max_x), 0.5 * (min_y + max_y), 0.5 * (min_z + max_z))
        if self._focus_pivot is not None:
            scx, scy, scz, srad = self._scene_center_and_radius()
            dist = math.hypot(
                math.hypot(self._focus_pivot[0] - scx, self._focus_pivot[1] - scy),
                self._focus_pivot[2] - scz,
            )
            if dist <= srad * 1.35:
                return self._focus_pivot
        cx, cy, cz, _r = self._scene_center_and_radius()
        return (cx, cy, cz)

    def set_Standard_view(self, view_name: str, *, animate: bool = True):
        from ui.viewcube import pan_for_pivot, pivot_from_pan

        views = {
            "iso":    (25.0, -35.0, False),
            "front":  (0.0, 0.0, True),
            "back":   (0.0, 180.0, True),
            "left":   (0.0, 90.0, True),
            "right":  (0.0, -90.0, True),
            "top":    (90.0, 0.0, True),
            "bottom": (-90.0, 0.0, True),
        }
        if view_name not in views:
            return
        self.view_name = view_name
        rx, ry, ortho = views[view_name]
        if animate:
            self.animate_camera_to(rx, ry, is_ortho=ortho)
        else:
            ref_pt = self._focus_reference_point()
            cur_piv = pivot_from_pan(self.rot_x, self.rot_y, self.pan_x, self.pan_y, ref_pt)
            scx, scy, scz, srad = self._scene_center_and_radius()
            dist = math.hypot(math.hypot(cur_piv[0] - scx, cur_piv[1] - scy), cur_piv[2] - scz)
            piv = cur_piv if dist <= srad * 1.35 else ref_pt
            self._focus_pivot = piv
            self.rot_x, self.rot_y, self.is_ortho = rx, ry, ortho
            self._ortho_blend = 1.0 if ortho else 0.0
            self.pan_x, self.pan_y = pan_for_pivot(rx, ry, piv)
            self.update()

    def animate_camera_to(
        self,
        rot_x: float,
        rot_y: float,
        *,
        is_ortho: bool | None = None,
        pan_x: float | None = None,
        pan_y: float | None = None,
        zoom: float | None = None,
        target_pivot: tuple[float, float, float] | None = None,
        duration_ms: int = 150,
    ) -> None:
        """Плавный перелёт камеры (~150 мс) с удержанием 3D-точки вращения (pivot) и гладким переходом Ortho <-> Perspective."""
        import time as _time

        from ui.viewcube import ANIM_MS, pan_for_pivot, pivot_from_pan

        dur = max(1, int(duration_ms if duration_ms is not None else ANIM_MS))
        rx0, ry0 = float(self.rot_x), float(self.rot_y)
        rx1, ry1 = float(rot_x), float(rot_y)
        ortho1 = bool(self.is_ortho if is_ortho is None else is_ortho)
        ortho_b0 = float(getattr(self, "_ortho_blend", 1.0 if self.is_ortho else 0.0))
        ortho_b1 = 1.0 if ortho1 else 0.0

        ref_pt = self._focus_reference_point()
        # Точка pivot0 даёт точное совпадение с текущими (pan_x, pan_y) при t=0 (без рывка на старте)
        pivot0 = pivot_from_pan(rx0, ry0, float(self.pan_x), float(self.pan_y), ref_pt)

        if target_pivot is not None:
            pivot1 = (float(target_pivot[0]), float(target_pivot[1]), float(target_pivot[2]))
            px1, py1 = pan_for_pivot(rx1, ry1, pivot1)
        elif pan_x is not None or pan_y is not None:
            px1 = float(self.pan_x if pan_x is None else pan_x)
            py1 = float(self.pan_y if pan_y is None else pan_y)
            pivot1 = pivot_from_pan(rx1, ry1, px1, py1, ref_pt)
        else:
            # Смена ракурса без явного pan: вращаемся вокруг текущей 3D-точки взгляда (или центра сцены, если улетели далеко)
            scx, scy, scz, srad = self._scene_center_and_radius()
            dist = math.hypot(math.hypot(pivot0[0] - scx, pivot0[1] - scy), pivot0[2] - scz)
            pivot1 = pivot0 if dist <= srad * 1.35 else ref_pt
            px1, py1 = pan_for_pivot(rx1, ry1, pivot1)

        self._focus_pivot = pivot1
        self._view_anim = {
            "t0": _time.perf_counter(),
            "dur": dur / 1000.0,
            "rx0": rx0,
            "ry0": ry0,
            "rx1": rx1,
            "ry1": ry1,
            "ortho1": ortho1,
            "ob0": ortho_b0,
            "ob1": ortho_b1,
            "piv0": pivot0,
            "piv1": pivot1,
            "px0": float(self.pan_x),
            "py0": float(self.pan_y),
            "pz0": float(self.zoom),
            "px1": px1,
            "py1": py1,
            "pz1": float(self.zoom if zoom is None else zoom),
        }
        if not self._view_anim_timer.isActive():
            self._view_anim_timer.start()

    def _on_view_anim_tick(self) -> None:
        import time as _time

        from ui.viewcube import pan_for_pivot

        anim = self._view_anim
        if not anim:
            self._view_anim_timer.stop()
            return
        t = (_time.perf_counter() - anim["t0"]) / max(anim["dur"], 1e-6)
        if t >= 1.0:
            self.rot_x = anim["rx1"]
            self.rot_y = anim["ry1"]
            self.is_ortho = anim["ortho1"]
            self._ortho_blend = anim["ob1"]
            self.pan_x = anim["px1"]
            self.pan_y = anim["py1"]
            self.zoom = anim["pz1"]
            self._view_anim = None
            self._view_anim_timer.stop()
            self.update()
            return
        # smoothstep
        u = t * t * (3.0 - 2.0 * t)
        self.rot_x = anim["rx0"] + (anim["rx1"] - anim["rx0"]) * u
        # кратчайший путь по yaw
        d_ry = anim["ry1"] - anim["ry0"]
        while d_ry > 180.0:
            d_ry -= 360.0
        while d_ry < -180.0:
            d_ry += 360.0
        self.rot_y = anim["ry0"] + d_ry * u

        # Удерживаем 3D-точку вращения (piv_u) в центре экрана на каждом шаге дуги поворота
        p0 = anim["piv0"]
        p1 = anim["piv1"]
        piv_u = (
            p0[0] + (p1[0] - p0[0]) * u,
            p0[1] + (p1[1] - p0[1]) * u,
            p0[2] + (p1[2] - p0[2]) * u,
        )
        self.pan_x, self.pan_y = pan_for_pivot(self.rot_x, self.rot_y, piv_u)
        self.zoom = anim["pz0"] + (anim["pz1"] - anim["pz0"]) * u
        self._ortho_blend = anim["ob0"] + (anim["ob1"] - anim["ob0"]) * u
        self.is_ortho = self._ortho_blend >= 0.5
        self.update()

    def go_home_view(self, *, animate: bool = True) -> None:
        """Изометрия + точный автофокус по 3D-центру и габариту сцены."""
        from ui.viewcube import pan_for_pivot

        cx, cy, cz, radius = self._scene_center_and_radius()
        piv = (float(cx), float(cy), float(cz))
        self._focus_pivot = piv
        zoom = -max(800.0, float(radius) * 2.35)
        if animate:
            self.view_name = "iso"
            self.animate_camera_to(25.0, -35.0, is_ortho=False, target_pivot=piv, zoom=zoom)
        else:
            self.view_name = "iso"
            self.rot_x, self.rot_y, self.is_ortho = 25.0, -35.0, False
            self._ortho_blend = 0.0
            self.pan_x, self.pan_y = pan_for_pivot(25.0, -35.0, piv)
            self.zoom = zoom
            self.update()

    def _scene_center_and_radius(self) -> tuple[float, float, float, float]:
        """Точный 3D-центр и радиус охватывающей сферы по габаритным боксам всех видимых панелей."""
        min_x = min_y = min_z = float("inf")
        max_x = max_y = max_z = float("-inf")
        found = False
        for b in getattr(self, "blocks", ()) or []:
            for p in getattr(b, "panels", ()) or []:
                if not getattr(p, "visible", True):
                    continue
                found = True
                x0, y0, z0 = float(p.x), float(p.y), float(p.z)
                x1 = x0 + float(p.width)
                y1 = y0 + float(p.height)
                z1 = z0 + float(p.depth)
                min_x = min(min_x, x0, x1)
                min_y = min(min_y, y0, y1)
                min_z = min(min_z, z0, z1)
                max_x = max(max_x, x0, x1)
                max_y = max(max_y, y0, y1)
                max_z = max(max_z, z0, z1)
        bf = getattr(self, "bounding_frame", None)
        if bf is not None and getattr(bf, "visible", True):
            (bx0, by0, bz0), (bx1, by1, bz1) = bf.world_aabb()
            found = True
            min_x = min(min_x, bx0, bx1)
            min_y = min(min_y, by0, by1)
            min_z = min(min_z, bz0, bz1)
            max_x = max(max_x, bx0, bx1)
            max_y = max(max_y, by0, by1)
            max_z = max(max_z, bz0, bz1)
        rw = getattr(self, "room_workspace", None)
        if getattr(self, "workspace_mode", "product") == "room" and rw is not None:
            (rx0, ry0, rz0), (rx1, ry1, rz1) = rw.room_frame.world_aabb()
            found = True
            min_x = min(min_x, rx0, rx1)
            min_y = min(min_y, ry0, ry1)
            min_z = min(min_z, rz0, rz1)
            max_x = max(max_x, rx0, rx1)
            max_y = max(max_y, ry0, ry1)
            max_z = max(max_z, rz0, rz1)
            for prod in rw.products:
                for px, py, pz in product_world_corners_3d(prod):
                    min_x = min(min_x, px)
                    min_y = min(min_y, py)
                    min_z = min(min_z, pz)
                    max_x = max(max_x, px)
                    max_y = max(max_y, py)
                    max_z = max(max_z, pz)
        if not found:
            return 300.0, 350.0, 280.0, 800.0
        cx = 0.5 * (min_x + max_x)
        cy = 0.5 * (min_y + max_y)
        cz = 0.5 * (min_z + max_z)
        radius = 0.5 * math.hypot(math.hypot(max_x - min_x, max_y - min_y), max_z - min_z)
        return cx, cy, cz, max(radius, 350.0)

    def _rotation_matrix(self) -> np.ndarray:
        """Rx * Ry — поворот сцены (world → view без панорамирования)."""
        return math3d.mul(math3d.rotate_x(self.rot_x), math3d.rotate_y(self.rot_y))

    def _camera_axes(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Возвращает мировые ортонормированные оси камеры `(right, up, forward)`."""
        R3 = self._rotation_matrix()[:3, :3].T
        right = np.asarray(R3 @ np.array([1.0, 0.0, 0.0], dtype=float), dtype=float)
        up = np.asarray(R3 @ np.array([0.0, 1.0, 0.0], dtype=float), dtype=float)
        forward = np.asarray(R3 @ np.array([0.0, 0.0, -1.0], dtype=float), dtype=float)
        out = []
        for vec in (right, up, forward):
            n = float(np.linalg.norm(vec))
            out.append(vec / n if n > 1e-12 else vec)
        return out[0], out[1], out[2]

    @property
    def panels(self) -> list[Panel]:
        """Плоский список всех панелей во всех блоках сцены."""
        return [
            p
            for b in getattr(self, "blocks", ())
            for p in getattr(b, "panels", ())
        ]

    def _scene_bounding_radius(self) -> float:
        """Оценка радиуса охвата сцены вокруг опорной точки камеры для z_near / z_far."""
        blocks = getattr(self, "blocks", None)
        bf = getattr(self, "bounding_frame", None)
        has_bf = bf is not None and getattr(bf, "visible", True)
        if not blocks and not has_bf:
            return 2000.0
        # Опорная точка на оси взгляда в мировых координатах: R^T @ (-pan_x, -pan_y, 0)
        R3 = self._rotation_matrix()[:3, :3]
        px, py = -float(self.pan_x), -float(self.pan_y)
        cx = float(R3[0, 0]) * px + float(R3[1, 0]) * py
        cy = float(R3[0, 1]) * px + float(R3[1, 1]) * py
        cz = float(R3[0, 2]) * px + float(R3[1, 2]) * py
        max_r = 0.0
        for b in blocks or ():
            for p in getattr(b, "panels", ()):
                if not getattr(p, "visible", True):
                    continue
                if hasattr(p, "world_aabb"):
                    mn, mx = p.world_aabb()
                    mn_x, mn_y, mn_z = float(mn[0]), float(mn[1]), float(mn[2])
                    mx_x, mx_y, mx_z = float(mx[0]), float(mx[1]), float(mx[2])
                    pcx = 0.5 * (mn_x + mx_x)
                    pcy = 0.5 * (mn_y + mx_y)
                    pcz = 0.5 * (mn_z + mx_z)
                    half_diag = 0.5 * (
                        (mx_x - mn_x) ** 2 + (mx_y - mn_y) ** 2 + (mx_z - mn_z) ** 2
                    ) ** 0.5
                else:
                    w, h, d = float(p.width), float(p.height), float(p.depth)
                    pcx = float(p.x) + w * 0.5
                    pcy = float(p.y) + h * 0.5
                    pcz = float(p.z) + d * 0.5
                    half_diag = 0.5 * (w * w + h * h + d * d) ** 0.5
                dx, dy, dz = pcx - cx, pcy - cy, pcz - cz
                r = (dx * dx + dy * dy + dz * dz) ** 0.5 + half_diag
                if r > max_r:
                    max_r = r
        if has_bf and bf is not None:
            mn, mx = bf.world_aabb()
            bcx = 0.5 * (mn[0] + mx[0])
            bcy = 0.5 * (mn[1] + mx[1])
            bcz = 0.5 * (mn[2] + mx[2])
            b_half_diag = 0.5 * (
                (mx[0] - mn[0]) ** 2 + (mx[1] - mn[1]) ** 2 + (mx[2] - mn[2]) ** 2
            ) ** 0.5
            bdx, bdy, bdz = bcx - cx, bcy - cy, bcz - cz
            br = (bdx * bdx + bdy * bdy + bdz * bdz) ** 0.5 + b_half_diag
            if br > max_r:
                max_r = br
        return max(1000.0, max_r) if max_r > 0.0 else 2000.0

    def _scene_view_depth_bounds(
        self,
        view_matrix,
        is_ortho: bool,
    ) -> tuple[float, float] | None:
        """Точный интервал глубин `[d_min, d_max]` видимой сцены (и активных превью) вдоль оси взгляда."""
        blocks = getattr(self, "blocks", None)
        bf = getattr(self, "bounding_frame", None)
        has_bf = bf is not None and getattr(bf, "visible", True)
        rw = getattr(self, "room_workspace", None)
        has_room = getattr(self, "workspace_mode", "product") == "room" and rw is not None
        panels = [
            p
            for b in (blocks or ())
            for p in getattr(b, "panels", ()) or ()
            if getattr(p, "visible", True)
        ]
        if not panels and not has_bf and not has_room:
            return None

        extra_aabbs: list[tuple[tuple[float, float, float], tuple[float, float, float]]] = []
        sx0 = sy0 = sz0 = float("inf")
        sx1 = sy1 = sz1 = float("-inf")
        for p in panels:
            if hasattr(p, "world_aabb"):
                mn, mx = p.world_aabb()
                mn_x, mn_y, mn_z = float(mn[0]), float(mn[1]), float(mn[2])
                mx_x, mx_y, mx_z = float(mx[0]), float(mx[1]), float(mx[2])
            else:
                mn_x, mn_y, mn_z = float(p.x), float(p.y), float(p.z)
                mx_x = mn_x + float(p.width)
                mx_y = mn_y + float(p.height)
                mx_z = mn_z + float(p.depth)
            if mn_x < sx0:
                sx0 = mn_x
            if mn_y < sy0:
                sy0 = mn_y
            if mn_z < sz0:
                sz0 = mn_z
            if mx_x > sx1:
                sx1 = mx_x
            if mx_y > sy1:
                sy1 = mx_y
            if mx_z > sz1:
                sz1 = mx_z

        if has_bf and bf is not None:
            bmn, bmx = bf.world_aabb()
            extra_aabbs.append((bmn, bmx))
            sx0 = min(sx0, bmn[0])
            sy0 = min(sy0, bmn[1])
            sz0 = min(sz0, bmn[2])
            sx1 = max(sx1, bmx[0])
            sy1 = max(sy1, bmx[1])
            sz1 = max(sz1, bmx[2])

        if has_room and rw is not None:
            rmn, rmx = rw.room_frame.world_aabb()
            extra_aabbs.append((rmn, rmx))
            sx0 = min(sx0, rmn[0])
            sy0 = min(sy0, rmn[1])
            sz0 = min(sz0, rmn[2])
            sx1 = max(sx1, rmx[0])
            sy1 = max(sy1, rmx[1])
            sz1 = max(sz1, rmx[2])
            for obs in rw.room_frame.obstacles:
                if not obs.visible:
                    continue
                oc = self._oriented_box_corners(
                    obs.x, obs.y, obs.z, obs.width, obs.height, obs.depth, obs.rotation_y_deg
                )
                ox0 = min(pt[0] for pt in oc)
                oy0 = min(pt[1] for pt in oc)
                oz0 = min(pt[2] for pt in oc)
                ox1 = max(pt[0] for pt in oc)
                oy1 = max(pt[1] for pt in oc)
                oz1 = max(pt[2] for pt in oc)
                extra_aabbs.append(((ox0, oy0, oz0), (ox1, oy1, oz1)))
                sx0, sy0, sz0 = min(sx0, ox0), min(sy0, oy0), min(sz0, oz0)
                sx1, sy1, sz1 = max(sx1, ox1), max(sy1, oy1), max(sz1, oz1)
            for prod in rw.products:
                if not prod.visible:
                    continue
                pc = product_world_corners_3d(prod)
                px0 = min(pt[0] for pt in pc)
                py0 = min(pt[1] for pt in pc)
                pz0 = min(pt[2] for pt in pc)
                px1 = max(pt[0] for pt in pc)
                py1 = max(pt[1] for pt in pc)
                pz1 = max(pt[2] for pt in pc)
                extra_aabbs.append(((px0, py0, pz0), (px1, py1, pz1)))
                sx0, sy0, sz0 = min(sx0, px0), min(sy0, py0), min(sz0, pz0)
                sx1, sy1, sz1 = max(sx1, px1), max(sy1, py1), max(sz1, pz1)

        # Включаем мировые 3D-оси [0..300]^3, если они в пределах 3 м от сцены
        dx_ax = max(0.0, sx0 - 300.0, -sx1)
        dy_ax = max(0.0, sy0 - 300.0, -sy1)
        dz_ax = max(0.0, sz0 - 300.0, -sz1)
        if (dx_ax * dx_ax + dy_ax * dy_ax + dz_ax * dz_ax) <= 3000.0 * 3000.0:
            extra_aabbs.append(((0.0, 0.0, 0.0), (300.0, 300.0, 300.0)))

        # В 2D-ортографии сетка рисуется в плоскости через (0, 0, 0) — не даём ей обрезаться
        if is_ortho and getattr(self, "grid_enabled", False):
            extra_aabbs.append(((0.0, 0.0, 0.0), (0.0, 0.0, 0.0)))

        # Активный предпросмотр перемещения (G) — включаем смещённый бокс фантома
        if (
            getattr(self, "drag_mode", False)
            and getattr(self, "drag_stage", 0) == 2
            and getattr(self, "drag_panel", None) is not None
            and getattr(self, "drag_base_point", None) is not None
            and getattr(self, "drag_target_point", None) is not None
        ):
            dp = self.drag_panel
            delta = self.drag_target_point - self.drag_base_point
            ddx, ddy, ddz = float(delta[0]), float(delta[1]), float(delta[2])
            if hasattr(dp, "world_aabb"):
                dmn, dmx = dp.world_aabb()
                extra_aabbs.append((
                    (float(dmn[0]) + ddx, float(dmn[1]) + ddy, float(dmn[2]) + ddz),
                    (float(dmx[0]) + ddx, float(dmx[1]) + ddy, float(dmx[2]) + ddz),
                ))

        # Активный предпросмотр вставки (Ctrl+V) и ассоциативной точки
        pt_paste = getattr(self, "paste_target_point", None) if getattr(self, "paste_mode", False) else None
        if pt_paste is not None and len(pt_paste) >= 3:
            pp = (float(pt_paste[0]), float(pt_paste[1]), float(pt_paste[2]))
            extra_aabbs.append((pp, pp))

        pt_assoc = getattr(self, "assoc_preview_point", None)
        if pt_assoc is not None and len(pt_assoc) >= 3:
            pa = (float(pt_assoc[0]), float(pt_assoc[1]), float(pt_assoc[2]))
            extra_aabbs.append((pa, pa))

        return gl_render_params.compute_scene_view_depth_bounds(
            panels, view_matrix, extra_aabbs=extra_aabbs
        )

    def _rebuild_matrices(self, w: int, h: int):
        from ui.viewcube import ORTHO_HALF_TAN, blend_projection_matrices

        aspect = w / max(1, h)
        # Камера: T * Rx * Ry (считаем до проекции, чтобы точно обжать z_near / z_far по глубине сцены)
        self._view = math3d.mul(
            math3d.translate(self.pan_x, self.pan_y, self.zoom),
            self._rotation_matrix(),
        )
        # Если is_ortho переключён напрямую (например, из тулбара/тестов без анимации), синхронизируем _ortho_blend
        if self._view_anim is None:
            self._ortho_blend = 1.0 if self.is_ortho else 0.0

        scene_radius = self._scene_bounding_radius()
        scale = abs(self.zoom) * ORTHO_HALF_TAN
        if self._ortho_blend <= 1e-4:
            depth_bounds = self._scene_view_depth_bounds(self._view, is_ortho=False)
            z_near, z_far = gl_render_params.compute_adaptive_clip_planes(
                self.zoom, False, scene_radius, view_depth_bounds=depth_bounds
            )
            self._proj = math3d.perspective(45.0, aspect, z_near, z_far)
        elif self._ortho_blend >= 1.0 - 1e-4:
            depth_bounds = self._scene_view_depth_bounds(self._view, is_ortho=True)
            z_near, z_far = gl_render_params.compute_adaptive_clip_planes(
                self.zoom, True, scene_radius, view_depth_bounds=depth_bounds
            )
            self._proj = math3d.ortho(
                -scale * aspect, scale * aspect, -scale, scale, z_near, z_far
            )
        else:
            depth_p = self._scene_view_depth_bounds(self._view, is_ortho=False)
            depth_o = self._scene_view_depth_bounds(self._view, is_ortho=True)
            z_near_p, z_far_p = gl_render_params.compute_adaptive_clip_planes(
                self.zoom, False, scene_radius, view_depth_bounds=depth_p
            )
            z_near_o, z_far_o = gl_render_params.compute_adaptive_clip_planes(
                self.zoom, True, scene_radius, view_depth_bounds=depth_o
            )
            proj_p = math3d.perspective(45.0, aspect, z_near_p, z_far_p)
            proj_o = math3d.ortho(
                -scale * aspect, scale * aspect, -scale, scale, z_near_o, z_far_o
            )
            self._proj = blend_projection_matrices(proj_p, proj_o, self._ortho_blend, self.zoom)

        self._mvp = math3d.mul(self._proj, self._view)
        self._vp_size = (0, 0, max(1, w), max(1, h))

    def _sync_viewport_matrices(self):
        """Актуальные MVP под текущий размер виджета (для пикинга/зума вне paintGL)."""
        w, h = max(1, self.width()), max(1, self.height())
        dpr = float(self.devicePixelRatioF())
        pw, ph = int(w * dpr), int(h * dpr)
        self._rebuild_matrices(pw, ph)
        self._vp_size = (0, 0, pw, ph)

    def _pan_speed_per_pixel(self) -> float:
        """Скорость панорамы: 1 px мыши ≈ 1 px сцены на текущем зуме."""
        from ui.viewcube import ORTHO_HALF_TAN

        h = max(1, self.height())
        view_h = abs(self.zoom) * 2.0 * ORTHO_HALF_TAN
        return view_h / h

    def _cursor_focus_point(self, mx: int, my: int) -> np.ndarray:
        """Точная 3D-точка под курсором для фокуса по СКМ: сначала проверяем пересечение луча
        с видимыми деталями сцены, а при клике в пустой фон — плоскость через опорный центр сцены.
        """
        origin, direction = self._mouse_ray(mx, my)
        plane = self.current_section_plane()
        focus_set = self._get_focus_panels_set() if self.ghost_others_mode else set()
        has_ghosts = bool(self.ghost_others_mode and focus_set)

        min_t_opaque = float("inf")
        min_t_ghost = float("inf")
        for block in getattr(self, "blocks", ()) or []:
            for p in getattr(block, "panels", ()) or []:
                if not getattr(p, "visible", True):
                    continue
                t_hit = self._intersect_ray_panel(origin, direction, p)
                if t_hit is None:
                    continue
                hit_pt = origin + t_hit * direction
                if plane is not None and not math3d.point_passes_clip_plane(
                    float(hit_pt[0]), float(hit_pt[1]), float(hit_pt[2]), plane
                ):
                    continue
                if has_ghosts and p not in focus_set:
                    if t_hit < min_t_ghost:
                        min_t_ghost = t_hit
                else:
                    if t_hit < min_t_opaque:
                        min_t_opaque = t_hit

        best_t = min_t_opaque if math.isfinite(min_t_opaque) else min_t_ghost
        if math.isfinite(best_t):
            return origin + best_t * direction

        R = self._rotation_matrix()
        # В view space камера смотрит −Z; в world: Rᵀ * (0,0,−1)
        forward = R[:3, :3].T @ np.array([0.0, 0.0, -1.0], dtype=float)
        fn = float(np.linalg.norm(forward))
        if fn > 1e-12:
            forward = forward / fn
        rx, ry, rz = self._focus_reference_point()
        focus = np.array([rx, ry, rz], dtype=float)
        denom = float(np.dot(direction, forward))
        if abs(denom) < 1e-8:
            return origin + direction * max(abs(self.zoom), 100.0)
        t = float(np.dot(focus - origin, forward)) / denom
        if t < 10.0:
            t = max(abs(self.zoom), 100.0)
        return origin + direction * t

    def _mouse_ray(self, mx: int, my: int):
        """Луч из камеры в мир (origin, direction)."""
        dpr = float(self.devicePixelRatioF())
        vp = self._vp_size
        x = mx * dpr
        y = vp[3] - my * dpr
        near = math3d.unproject(x, y, 0.0, self._mvp, vp)
        far = math3d.unproject(x, y, 1.0, self._mvp, vp)
        origin = np.asarray(near, dtype=float)
        direction = np.asarray(far, dtype=float) - origin
        n = np.linalg.norm(direction)
        if n > 1e-12:
            direction = direction / n
        return origin, direction

    def _project_to_screen(self, pt: np.ndarray) -> tuple[float, float] | None:
        dpr = float(self.devicePixelRatioF())
        vp = self._vp_size
        wx, wy, wz = math3d.project(float(pt[0]), float(pt[1]), float(pt[2]), self._mvp, vp)
        if wz < -0.05 or wz > 1.05:
            return None
        return wx / dpr, (vp[3] - wy) / dpr
