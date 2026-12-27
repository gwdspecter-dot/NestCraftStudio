"""Камера, стандартные виды, анимация, матрицы проекции и лучи 3D-вьюпорта."""

from __future__ import annotations

import math
import time
import numpy as np
from cad import camera_math, math3d
from cad.room_geometry import product_world_corners_3d
from models.panel import Panel
from ui import gl_render_params
from ui.viewcube import ANIM_MS, ORTHO_HALF_TAN, blend_projection_matrices, pivot_from_pan


class ViewportCameraMixin:
    """Камера, стандартные виды, анимация, матрицы проекции и лучи 3D-вьюпорта."""

    def _get_camera_target(self) -> tuple[float, float, float]:
        """Текущая мировая 3D-цель камеры `(tx, ty, tz)`."""
        tgt = getattr(self, "camera_target", None)
        if tgt is not None and len(tgt) >= 3:
            return (float(tgt[0]), float(tgt[1]), float(tgt[2]))
        piv = getattr(self, "_focus_pivot", None)
        if piv is not None and len(piv) >= 3:
            return (float(piv[0]), float(piv[1]), float(piv[2]))
        return camera_math.DEFAULT_CAMERA_TARGET

    def _get_camera_distance(self) -> float:
        """Текущая положительная дистанция от глаза камеры до цели (мм)."""
        raw_zoom = float(getattr(self, "zoom", -camera_math.DEFAULT_CAMERA_DISTANCE))
        last_synced = getattr(self, "_last_synced_zoom", None)
        if last_synced is not None and abs(raw_zoom - float(last_synced)) > 1e-6:
            dist = camera_math.clamp_distance(abs(raw_zoom))
            self.camera_distance = dist
            self._last_synced_zoom = raw_zoom
            return dist
        dist_attr = getattr(self, "camera_distance", None)
        if dist_attr is not None:
            return camera_math.clamp_distance(float(dist_attr))
        return camera_math.clamp_distance(abs(raw_zoom))

    def _set_camera_state(
        self,
        *,
        rot_x: float | None = None,
        rot_y: float | None = None,
        target: tuple[float, float, float] | None = None,
        distance: float | None = None,
    ) -> None:
        """Единая точка обновления состояния орбитальной камеры с синхронизацией `pan_x/pan_y/zoom/_focus_pivot`."""
        rx = float(self.rot_x if rot_x is None else rot_x)
        ry = float(self.rot_y if rot_y is None else rot_y)
        tgt = self._get_camera_target() if target is None else camera_math.as_vec3(target)
        dist = self._get_camera_distance() if distance is None else camera_math.clamp_distance(distance)

        self.rot_x = rx
        self.rot_y = ry
        self.camera_target = tgt
        self.camera_distance = dist
        self.zoom = -dist
        self._last_synced_zoom = -dist
        self._focus_pivot = tgt
        self.pan_x, self.pan_y = camera_math.pan_xy_for_target(rx, ry, tgt)

    def _pan_camera_by_screen_delta(self, dx_px: float, dy_px: float) -> None:
        """Сдвигает цель камеры в картинной плоскости на экранное смещение `(dx_px, dy_px)`."""
        sp = self._pan_speed_per_pixel()
        self._shift_camera_target_view_xy(float(dx_px) * sp, -float(dy_px) * sp)

    def _shift_camera_target_view_xy(self, delta_pan_x: float, delta_pan_y: float) -> None:
        """Смещает цель камеры в плоскости экрана на `(delta_pan_x, delta_pan_y)` мм."""
        new_target = camera_math.pan_target_by_view_xy(
            self._get_camera_target(),
            delta_pan_x,
            delta_pan_y,
            float(self.rot_x),
            float(self.rot_y),
        )
        self._set_camera_state(target=new_target)

    def _panels_bounds(
        self,
        panels,
        *,
        only_visible: bool = False,
    ) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
        """Мировой габаритный бокс `(min_xyz, max_xyz)` набора панелей (с учётом поворота OBB)."""
        min_x = min_y = min_z = float("inf")
        max_x = max_y = max_z = float("-inf")
        found = False
        for p in panels or ():
            if only_visible and not getattr(p, "visible", True):
                continue
            found = True
            if hasattr(p, "world_aabb"):
                mn, mx = p.world_aabb()
                x0, y0, z0 = float(mn[0]), float(mn[1]), float(mn[2])
                x1, y1, z1 = float(mx[0]), float(mx[1]), float(mx[2])
            else:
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
        if not found:
            return None
        return (min_x, min_y, min_z), (max_x, max_y, max_z)

    def _selected_panels_center(self) -> tuple[float, float, float] | None:
        """Мировой 3D-центр габаритного бокса выделенных панелей (с учётом поворота OBB)."""
        bounds = self._panels_bounds(self.get_selected_panels())
        if bounds is None:
            return None
        mn, mx = bounds
        return (0.5 * (mn[0] + mx[0]), 0.5 * (mn[1] + mx[1]), 0.5 * (mn[2] + mx[2]))

    def _orbit_pivot_point(self) -> tuple[float, float, float]:
        """Опорная 3D-точка орбиты (как в Базисе): габаритная рамка или изделие.

        В режиме изделия: если есть видимая габаритная рамка и все видимые панели
        помещаются внутри неё — вращаем вокруг центра рамки; если изделие вышло за
        габарит или рамки нет — вокруг центра изделия.
        """
        if getattr(self, "workspace_mode", "product") == "room" and getattr(self, "room_workspace", None) is not None:
            scx, scy, scz, _srad = self._scene_center_and_radius()
            return (scx, scy, scz)

        product_bounds = self._panels_bounds(self.panels, only_visible=True)
        bf = getattr(self, "bounding_frame", None)
        frame_bounds = bf.world_aabb() if (bf is not None and getattr(bf, "visible", True)) else None
        pivot = camera_math.choose_product_or_frame_pivot(product_bounds, frame_bounds)
        if pivot is not None:
            return pivot
        scx, scy, scz, _srad = self._scene_center_and_radius()
        return (scx, scy, scz)

    def _begin_orbit(self, mx: int, my: int) -> None:
        """Фиксирует 3D-точку вращения (изделие или габаритная рамка) до старта орбиты ЛКМ."""
        del mx, my  # координаты клика не используются: вращение всегда вокруг изделия/рамки
        cur_target = self._get_camera_target()
        pivot = self._orbit_pivot_point()
        self._orbit_pivot = pivot
        self._orbit_delta_view = camera_math.orbit_delta_view(
            cur_target, pivot, float(self.rot_x), float(self.rot_y)
        )
        self._orbit_active = True

    def _orbit_step(self, dx_px: float, dy_px: float) -> None:
        """Поворачивает камеру вокруг зафиксированной 3D-точки `_orbit_pivot` без скачка на экране."""
        new_rx = camera_math.clamp_pitch(
            float(self.rot_x) + float(dy_px) * camera_math.ORBIT_SENSITIVITY_DEG_PER_PX
        )
        new_ry = float(self.rot_y) + float(dx_px) * camera_math.ORBIT_SENSITIVITY_DEG_PER_PX
        pivot = self._orbit_pivot if self._orbit_pivot is not None else self._get_camera_target()
        new_target = camera_math.target_from_orbit_delta(
            pivot, self._orbit_delta_view, new_rx, new_ry
        )
        self._set_camera_state(rot_x=new_rx, rot_y=new_ry, target=new_target)

    def _end_orbit(self) -> None:
        """Завершает текущую сессию орбиты ЛКМ."""
        self._orbit_active = False
        self._orbit_pivot = None
        self._orbit_delta_view = (0.0, 0.0, 0.0)

    def _focus_reference_point(self) -> tuple[float, float, float]:
        """Опорная 3D-точка для вращения камеры: центр выделенных деталей или центр всей сцены."""
        sel_center = self._selected_panels_center()
        if sel_center is not None:
            return sel_center
        cur_target = self._get_camera_target()
        scx, scy, scz, srad = self._scene_center_and_radius()
        dist = math.hypot(
            math.hypot(cur_target[0] - scx, cur_target[1] - scy),
            cur_target[2] - scz,
        )
        if dist <= srad * 1.35:
            return cur_target
        return (scx, scy, scz)

    def set_Standard_view(self, view_name: str, *, animate: bool = True):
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
            cur_piv = self._get_camera_target()
            scx, scy, scz, srad = self._scene_center_and_radius()
            dist = math.hypot(math.hypot(cur_piv[0] - scx, cur_piv[1] - scy), cur_piv[2] - scz)
            piv = cur_piv if dist <= srad * 1.35 else ref_pt
            self.is_ortho = ortho
            self._ortho_blend = 1.0 if ortho else 0.0
            self._set_camera_state(rot_x=rx, rot_y=ry, target=piv)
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
        dur = max(1, int(duration_ms if duration_ms is not None else ANIM_MS))
        rx0, ry0 = float(self.rot_x), float(self.rot_y)
        rx1, ry1 = float(rot_x), float(rot_y)
        ortho1 = bool(self.is_ortho if is_ortho is None else is_ortho)
        ortho_b0 = float(getattr(self, "_ortho_blend", 1.0 if self.is_ortho else 0.0))
        ortho_b1 = 1.0 if ortho1 else 0.0

        ref_pt = self._focus_reference_point()
        pivot0 = self._get_camera_target()
        dist0 = self._get_camera_distance()

        if target_pivot is not None:
            pivot1 = camera_math.as_vec3(target_pivot)
        elif pan_x is not None or pan_y is not None:
            px1 = float(self.pan_x if pan_x is None else pan_x)
            py1 = float(self.pan_y if pan_y is None else pan_y)
            pivot1 = pivot_from_pan(rx1, ry1, px1, py1, ref_pt)
        else:
            # Смена ракурса без явного смещения цели: вращаемся вокруг текущей 3D-цели (или центра сцены, если улетели далеко)
            scx, scy, scz, srad = self._scene_center_and_radius()
            dist_from_scene = math.hypot(math.hypot(pivot0[0] - scx, pivot0[1] - scy), pivot0[2] - scz)
            pivot1 = pivot0 if dist_from_scene <= srad * 1.35 else ref_pt

        dist1 = dist0 if zoom is None else camera_math.clamp_distance(abs(float(zoom)))
        self._focus_pivot = pivot1
        self._view_anim = {
            "t0": time.perf_counter(),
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
            "d0": dist0,
            "d1": dist1,
        }
        if not self._view_anim_timer.isActive():
            self._view_anim_timer.start()

    def _on_view_anim_tick(self) -> None:
        anim = self._view_anim
        if not anim:
            self._view_anim_timer.stop()
            return
        t = (time.perf_counter() - anim["t0"]) / max(anim["dur"], 1e-6)
        if t >= 1.0:
            self.is_ortho = anim["ortho1"]
            self._ortho_blend = anim["ob1"]
            self._set_camera_state(
                rot_x=anim["rx1"],
                rot_y=anim["ry1"],
                target=anim["piv1"],
                distance=anim["d1"],
            )
            self._view_anim = None
            self._view_anim_timer.stop()
            self.update()
            return
        # smoothstep
        u = t * t * (3.0 - 2.0 * t)
        rx_u = anim["rx0"] + (anim["rx1"] - anim["rx0"]) * u
        # кратчайший путь по yaw
        d_ry = anim["ry1"] - anim["ry0"]
        while d_ry > 180.0:
            d_ry -= 360.0
        while d_ry < -180.0:
            d_ry += 360.0
        ry_u = anim["ry0"] + d_ry * u

        # Удерживаем 3D-точку вращения (piv_u) в центре экрана на каждом шаге дуги поворота
        p0 = anim["piv0"]
        p1 = anim["piv1"]
        piv_u = (
            p0[0] + (p1[0] - p0[0]) * u,
            p0[1] + (p1[1] - p0[1]) * u,
            p0[2] + (p1[2] - p0[2]) * u,
        )
        dist_u = anim["d0"] + (anim["d1"] - anim["d0"]) * u
        self._ortho_blend = anim["ob0"] + (anim["ob1"] - anim["ob0"]) * u
        self.is_ortho = self._ortho_blend >= 0.5
        self._set_camera_state(rot_x=rx_u, rot_y=ry_u, target=piv_u, distance=dist_u)
        self.update()

    def go_home_view(self, *, animate: bool = True) -> None:
        """Изометрия + точный автофокус по 3D-центру и габариту сцены."""
        cx, cy, cz, radius = self._scene_center_and_radius()
        piv = (float(cx), float(cy), float(cz))
        dist = max(800.0, float(radius) * 2.35)
        if animate:
            self.view_name = "iso"
            self.animate_camera_to(25.0, -35.0, is_ortho=False, target_pivot=piv, zoom=-dist)
        else:
            self.view_name = "iso"
            self.is_ortho = False
            self._ortho_blend = 0.0
            self._set_camera_state(rot_x=25.0, rot_y=-35.0, target=piv, distance=dist)
            self.update()

    def fit_view(self, *, animate: bool = True) -> bool:
        """Вписывает выделение или всю сцену в экран с сохранением текущего ракурса и проекции."""
        bounds: tuple[tuple[float, float, float], tuple[float, float, float]] | None = None
        label = "вся сцена"
        if getattr(self, "workspace_mode", "product") == "room" and getattr(self, "room_workspace", None) is not None:
            sel_room = getattr(self, "selected_room_object", None)
            if sel_room is not None and len(sel_room) == 2:
                bounds = self._room_object_bounds(str(sel_room[0]), str(sel_room[1]))
                if bounds is not None:
                    label = "выделенный объект"
            if bounds is None:
                bounds = self._scene_bounds()
                label = "помещение"
        else:
            bounds = self._panels_bounds(self.get_selected_panels(), only_visible=True)
            if bounds is not None:
                label = "выделение"
            else:
                bounds = self._scene_bounds()

        if bounds is None:
            bounds = ((0.0, 0.0, 0.0), (600.0, 700.0, 560.0))
            label = "сцена по умолчанию"

        aspect = max(1, int(self.width())) / max(1, int(self.height()))
        center, dist = camera_math.fit_aabb_camera_target_and_distance(
            bounds[0],
            bounds[1],
            float(self.rot_x),
            float(self.rot_y),
            aspect,
            is_ortho=bool(self.is_ortho),
        )
        if animate:
            self.animate_camera_to(
                float(self.rot_x),
                float(self.rot_y),
                is_ortho=bool(self.is_ortho),
                target_pivot=center,
                zoom=-dist,
            )
        else:
            self._set_camera_state(target=center, distance=dist)
            self.update()
        msg_sig = getattr(self, "fastener_message", None)
        if msg_sig is not None and hasattr(msg_sig, "emit"):
            msg_sig.emit(f"Вписано в экран: {label}")
        return True

    def _scene_bounds(self) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
        """Мировой габаритный бокс `(min_xyz, max_xyz)` всех видимых панелей, рамки и помещения."""
        all_panels = [
            p
            for b in (getattr(self, "blocks", ()) or [])
            for p in (getattr(b, "panels", ()) or [])
        ]
        p_bounds = self._panels_bounds(all_panels, only_visible=True)
        if p_bounds is not None:
            (min_x, min_y, min_z), (max_x, max_y, max_z) = p_bounds
            found = True
        else:
            min_x = min_y = min_z = float("inf")
            max_x = max_y = max_z = float("-inf")
            found = False

        bf = getattr(self, "bounding_frame", None)
        if bf is not None and getattr(bf, "visible", True):
            (bx0, by0, bz0), (bx1, by1, bz1) = bf.world_aabb()
            found = True
            min_x, min_y, min_z = min(min_x, bx0, bx1), min(min_y, by0, by1), min(min_z, bz0, bz1)
            max_x, max_y, max_z = max(max_x, bx0, bx1), max(max_y, by0, by1), max(max_z, bz0, bz1)

        rw = getattr(self, "room_workspace", None)
        if getattr(self, "workspace_mode", "product") == "room" and rw is not None:
            (rx0, ry0, rz0), (rx1, ry1, rz1) = rw.room_frame.world_aabb()
            found = True
            min_x, min_y, min_z = min(min_x, rx0, rx1), min(min_y, ry0, ry1), min(min_z, rz0, rz1)
            max_x, max_y, max_z = max(max_x, rx0, rx1), max(max_y, ry0, ry1), max(max_z, rz0, rz1)
            for prod in rw.products:
                for px, py, pz in product_world_corners_3d(prod):
                    min_x, min_y, min_z = min(min_x, px), min(min_y, py), min(min_z, pz)
                    max_x, max_y, max_z = max(max_x, px), max(max_y, py), max(max_z, pz)

        if not found:
            return None
        return (min_x, min_y, min_z), (max_x, max_y, max_z)

    def _scene_center_and_radius(self) -> tuple[float, float, float, float]:
        """Точный 3D-центр и радиус охватывающей сферы по габаритным боксам всех видимых панелей."""
        bounds = self._scene_bounds()
        if bounds is None:
            return 300.0, 350.0, 280.0, 800.0
        (min_x, min_y, min_z), (max_x, max_y, max_z) = bounds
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
        # Опорная точка камеры — текущая 3D-цель camera_target
        cx, cy, cz = self._get_camera_target()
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
        p_bounds = self._panels_bounds(panels)
        if p_bounds is not None:
            (sx0, sy0, sz0), (sx1, sy1, sz1) = p_bounds
        else:
            sx0 = sy0 = sz0 = float("inf")
            sx1 = sy1 = sz1 = float("-inf")

        if has_bf and bf is not None:
            bmn, bmx = bf.world_aabb()
            extra_aabbs.append((bmn, bmx))
            sx0, sy0, sz0 = min(sx0, bmn[0]), min(sy0, bmn[1]), min(sz0, bmn[2])
            sx1, sy1, sz1 = max(sx1, bmx[0]), max(sy1, bmx[1]), max(sz1, bmx[2])

        if has_room and rw is not None:
            rmn, rmx = rw.room_frame.world_aabb()
            extra_aabbs.append((rmn, rmx))
            sx0, sy0, sz0 = min(sx0, rmn[0]), min(sy0, rmn[1]), min(sz0, rmn[2])
            sx1, sy1, sz1 = max(sx1, rmx[0]), max(sy1, rmx[1]), max(sz1, rmx[2])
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

        # Активный предпросмотр перемещения (G) — включаем смещённые боксы всех фантомов
        drag_panels = (
            self._active_drag_panels()
            if hasattr(self, "_active_drag_panels")
            else ([self.drag_panel] if getattr(self, "drag_panel", None) is not None else [])
        )
        if (
            getattr(self, "drag_mode", False)
            and getattr(self, "drag_stage", 0) == 2
            and drag_panels
            and getattr(self, "drag_base_point", None) is not None
            and getattr(self, "drag_target_point", None) is not None
        ):
            delta = self.drag_target_point - self.drag_base_point
            ddx, ddy, ddz = float(delta[0]), float(delta[1]), float(delta[2])
            for dp in drag_panels:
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
        aspect = w / max(1, h)
        target = self._get_camera_target()
        distance = self._get_camera_distance()
        zoom_signed = -distance
        # Орбитальная камера: T(0, 0, -distance) * Rx * Ry * T(-target) == T(tx, ty, tz) * Rx * Ry
        tx, ty, tz = camera_math.orbital_view_translation(
            target, distance, float(self.rot_x), float(self.rot_y)
        )
        self._view = math3d.mul(
            math3d.translate(tx, ty, tz),
            self._rotation_matrix(),
        )
        # Если is_ortho переключён напрямую (например, из тулбара/тестов без анимации), синхронизируем _ortho_blend
        if self._view_anim is None:
            self._ortho_blend = 1.0 if self.is_ortho else 0.0

        scene_radius = self._scene_bounding_radius()
        scale = distance * ORTHO_HALF_TAN
        if self._ortho_blend <= 1e-4:
            depth_bounds = self._scene_view_depth_bounds(self._view, is_ortho=False)
            z_near, z_far = gl_render_params.compute_adaptive_clip_planes(
                zoom_signed, False, scene_radius, view_depth_bounds=depth_bounds
            )
            self._proj = math3d.perspective(45.0, aspect, z_near, z_far)
        elif self._ortho_blend >= 1.0 - 1e-4:
            depth_bounds = self._scene_view_depth_bounds(self._view, is_ortho=True)
            z_near, z_far = gl_render_params.compute_adaptive_clip_planes(
                zoom_signed, True, scene_radius, view_depth_bounds=depth_bounds
            )
            self._proj = math3d.ortho(
                -scale * aspect, scale * aspect, -scale, scale, z_near, z_far
            )
        else:
            depth_p = self._scene_view_depth_bounds(self._view, is_ortho=False)
            depth_o = self._scene_view_depth_bounds(self._view, is_ortho=True)
            z_near_p, z_far_p = gl_render_params.compute_adaptive_clip_planes(
                zoom_signed, False, scene_radius, view_depth_bounds=depth_p
            )
            z_near_o, z_far_o = gl_render_params.compute_adaptive_clip_planes(
                zoom_signed, True, scene_radius, view_depth_bounds=depth_o
            )
            proj_p = math3d.perspective(45.0, aspect, z_near_p, z_far_p)
            proj_o = math3d.ortho(
                -scale * aspect, scale * aspect, -scale, scale, z_near_o, z_far_o
            )
            self._proj = blend_projection_matrices(proj_p, proj_o, self._ortho_blend, zoom_signed)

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
        """Скорость панорамы: 1 px мыши ≈ 1 px сцены на реальной дистанции до `camera_target`."""
        h = max(1, self.height())
        view_h = self._get_camera_distance() * 2.0 * ORTHO_HALF_TAN
        return view_h / h

    def _raycast_visible_panel_hit(
        self,
        origin: np.ndarray,
        direction: np.ndarray,
    ) -> tuple[float, np.ndarray] | None:
        """Ближайшее пересечение `(t, point)` луча с видимой панелью (с учётом сечения и призраков)."""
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
            return float(best_t), origin + best_t * direction
        return None

    def _raycast_visible_panel_point(self, mx: int, my: int) -> np.ndarray | None:
        """Ближайшая 3D-точка попадания луча `(mx, my)` в видимую панель."""
        origin, direction = self._mouse_ray(mx, my)
        hit = self._raycast_visible_panel_hit(origin, direction)
        return hit[1] if hit is not None else None

    def _raycast_visible_scene_hit(
        self,
        origin: np.ndarray,
        direction: np.ndarray,
    ) -> tuple[float, np.ndarray] | None:
        """Ближайшее пересечение `(t, point)` луча с панелью или видимой поверхностью помещения."""
        best = self._raycast_visible_panel_hit(origin, direction)
        if (
            getattr(self, "workspace_mode", "product") == "room"
            and getattr(self, "room_workspace", None) is not None
        ):
            room_hit = self._raycast_room_surface_point(origin, direction)
            if room_hit is not None and (best is None or room_hit[0] < best[0]):
                best = room_hit
        return best

    def _raycast_visible_scene_point(self, mx: int, my: int) -> np.ndarray | None:
        """Ближайшая 3D-точка попадания луча `(mx, my)` в видимую геометрию сцены или помещения."""
        origin, direction = self._mouse_ray(mx, my)
        hit = self._raycast_visible_scene_hit(origin, direction)
        return hit[1] if hit is not None else None

    def _cursor_focus_point(self, mx: int, my: int) -> np.ndarray:
        """Точная 3D-точка под курсором: сначала геометрия сцены/помещения, при промахе — плоскость цели."""
        origin, direction = self._mouse_ray(mx, my)
        hit = self._raycast_visible_scene_hit(origin, direction)
        if hit is not None:
            return hit[1]

        _right, _up, forward = self._camera_axes()
        tx, ty, tz = self._get_camera_target()
        focus = np.array([tx, ty, tz], dtype=float)
        dist = self._get_camera_distance()
        denom = float(np.dot(direction, forward))
        if abs(denom) < 1e-8:
            return origin + direction * max(dist, 100.0)
        t = float(np.dot(focus - origin, forward)) / denom
        if self.is_ortho:
            if not math.isfinite(t):
                t = max(dist, 100.0)
        elif not math.isfinite(t) or t <= 1.0:
            t = max(dist, 100.0)
        return origin + direction * t

    def _product_front_depth_min(self) -> float | None:
        """Минимальная положительная глубина видимых панелей изделия перед камерой (мм)."""
        panels = [
            p
            for b in (getattr(self, "blocks", ()) or ())
            for p in (getattr(b, "panels", ()) or ())
            if getattr(p, "visible", True)
        ]
        if not panels:
            return None
        bounds = gl_render_params.compute_scene_view_depth_bounds(panels, self._view)
        if bounds is None:
            return None
        d_min = float(bounds[0])
        return d_min if d_min > 0.0 else None

    def _zoom_camera_at_cursor(
        self,
        mx: int,
        my: int,
        raw_delta: float,
        *,
        fast: bool = False,
        fine: bool = False,
    ) -> None:
        """Аналитический зум к 3D-точке под курсором за один рейкаст без смены GL-контекста."""
        if self._view_anim_timer.isActive():
            self._view_anim = None
            self._view_anim_timer.stop()

        factor = camera_math.zoom_factor_from_wheel_delta(raw_delta, fast=fast, fine=fine)
        if abs(factor - 1.0) < 1e-12:
            return

        self._sync_viewport_matrices()
        anchor = self._cursor_focus_point(mx, my)
        front_depth_min = None if self.is_ortho else self._product_front_depth_min()
        new_target, new_dist = camera_math.zoom_camera_to_cursor(
            self._get_camera_target(),
            self._get_camera_distance(),
            float(self.rot_x),
            float(self.rot_y),
            (float(anchor[0]), float(anchor[1]), float(anchor[2])),
            factor,
            is_ortho=bool(self.is_ortho),
            front_depth_min=front_depth_min,
        )
        self._set_camera_state(target=new_target, distance=new_dist)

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
