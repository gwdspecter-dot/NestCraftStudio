"""Угловые и граневые ручки изменения размеров (Push/Pull) и их отрисовка."""

from __future__ import annotations

import math
import numpy as np
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QColor, QPainter, QPen
from cad import math3d
from cad.cad_kernel import CADKernel
from cad.guide_math import snap_round
from models.panel import Panel


class ViewportResizeHandlesMixin:
    """Угловые и граневые ручки изменения размеров (Push/Pull) и их отрисовка."""

    def _panel_corners(self, p: Panel) -> list[tuple[tuple[int, int, int], np.ndarray]]:
        """8 углов панели: ((sx,sy,sz), world_xyz). sx/sy/sz = 0|1 (min|max) в локальных координатах детали."""
        w, h, d = float(p.width), float(p.height), float(p.depth)
        lxs, lys, lzs = (0.0, w), (0.0, h), (0.0, d)
        has_ltw = hasattr(p, "local_to_world")
        out = []
        for sx in (0, 1):
            for sy in (0, 1):
                for sz in (0, 1):
                    if has_ltw:
                        wx, wy, wz = p.local_to_world(lxs[sx], lys[sy], lzs[sz])
                    else:
                        wx, wy, wz = float(p.x) + lxs[sx], float(p.y) + lys[sy], float(p.z) + lzs[sz]
                    out.append(((sx, sy, sz), np.array([wx, wy, wz], dtype=float)))
        return out

    def _resize_active_axes(self) -> tuple[bool, bool, bool]:
        """Какие оси можно менять в текущем виде (X,Y,Z)."""
        if not self.is_ortho:
            return True, True, True
        name = getattr(self, "view_name", "iso")
        if name in ("front", "back"):
            return True, True, False
        if name == "top":
            return True, False, True
        if name in ("left", "right"):
            return False, True, True
        return True, True, True

    def _panel_face_handles(
        self, p: Panel
    ) -> list[tuple[tuple[int, int], np.ndarray, np.ndarray, str]]:
        """Ручки вытягивания 4 рабочих торцов детали («Тянуть грань в 3D» / Push-Pull).

        Пропускает пласть вдоль `thickness_axis`, чтобы толщина материала оставалась неизменной.
        Возвращает список `((axis_idx, side), world_center, world_outward_normal, label)`.
        """
        w, h, d = float(p.width), float(p.height), float(p.depth)
        wm, hm, dm = w * 0.5, h * 0.5, d * 0.5
        tax = int(getattr(p, "thickness_axis", -1))
        allow_axes = self._resize_active_axes()
        has_ltw = hasattr(p, "local_to_world")
        has_rot = hasattr(p, "has_rotation") and p.has_rotation() and hasattr(p, "rotate_vector")

        def to_world(lx: float, ly: float, lz: float) -> np.ndarray:
            if has_ltw:
                wx, wy, wz = p.local_to_world(lx, ly, lz)
                return np.array([wx, wy, wz], dtype=float)
            return np.array([float(p.x) + lx, float(p.y) + ly, float(p.z) + lz], dtype=float)

        def to_world_dir(nx: float, ny: float, nz: float) -> np.ndarray:
            if has_rot:
                rx, ry, rz = p.rotate_vector(nx, ny, nz)
                v = np.array([rx, ry, rz], dtype=float)
            else:
                v = np.array([nx, ny, nz], dtype=float)
            vn = float(np.linalg.norm(v))
            return v / vn if vn > 1e-12 else np.array([nx, ny, nz], dtype=float)

        defs = [
            ((0, 0), (0.0, hm, dm), (-1.0, 0.0, 0.0), "Левый торец (-X)"),
            ((0, 1), (w, hm, dm), (1.0, 0.0, 0.0), "Правый торец (+X)"),
            ((1, 0), (wm, 0.0, dm), (0.0, -1.0, 0.0), "Нижний торец (-Y)"),
            ((1, 1), (wm, h, dm), (0.0, 1.0, 0.0), "Верхний торец (+Y)"),
            ((2, 0), (wm, hm, 0.0), (0.0, 0.0, -1.0), "Задний торец (-Z)"),
            ((2, 1), (wm, hm, d), (0.0, 0.0, 1.0), "Передний торец (+Z)"),
        ]
        out = []
        for (ax_idx, side), lpt, lnrm, label in defs:
            if ax_idx == tax or not allow_axes[ax_idx]:
                continue
            out.append(((ax_idx, side), to_world(*lpt), to_world_dir(*lnrm), label))
        return out

    def _panel_face_corners_world(self, p: Panel, face_id: tuple[int, int]) -> list[np.ndarray]:
        """Возвращает 4 мировых угла грани `face_id = (axis_idx, side)` в порядке обхода контура."""
        w, h, d = float(p.width), float(p.height), float(p.depth)
        ax_idx, side = face_id
        if ax_idx == 0:
            x = w if side == 1 else 0.0
            local_pts = [(x, 0.0, 0.0), (x, h, 0.0), (x, h, d), (x, 0.0, d)]
        elif ax_idx == 1:
            y = h if side == 1 else 0.0
            local_pts = [(0.0, y, 0.0), (w, y, 0.0), (w, y, d), (0.0, y, d)]
        else:
            z = d if side == 1 else 0.0
            local_pts = [(0.0, 0.0, z), (w, 0.0, z), (w, h, z), (0.0, h, z)]
        has_ltw = hasattr(p, "local_to_world")
        out = []
        for lx, ly, lz in local_pts:
            if has_ltw:
                wx, wy, wz = p.local_to_world(lx, ly, lz)
            else:
                wx, wy, wz = float(p.x) + lx, float(p.y) + ly, float(p.z) + lz
            out.append(np.array([wx, wy, wz], dtype=float))
        return out

    def _find_face_handle(self, mx: int, my: int, panel: Panel | None = None):
        """Ближайшая ручка торца («Тянуть грань в 3D») в радиусе курсора."""
        panels = [panel] if panel is not None else self.get_selected_panels()
        if not panels:
            return None
        self._sync_viewport_matrices()
        best = None
        best_d = self.resize_handle_px + 3.5
        for p in panels:
            for face_id, wpt, wnrm, label in self._panel_face_handles(p):
                scr = self._project_to_screen(wpt)
                if scr is None:
                    continue
                d = math.hypot(scr[0] - mx, scr[1] - my)
                if d < best_d:
                    best_d = d
                    best = (p, face_id, wpt, wnrm, label)
        return best

    def _find_resize_handle(self, mx: int, my: int, panel: Panel | None = None):
        """Ближайший угол выделенной панели в радиусе ручки. (panel, corner, world_pt) | None."""
        panels = [panel] if panel is not None else self.get_selected_panels()
        if not panels:
            return None
        self._sync_viewport_matrices()
        best = None
        best_d = self.resize_handle_px + 3.5
        for p in panels:
            for corner, wpt in self._panel_corners(p):
                scr = self._project_to_screen(wpt)
                if scr is None:
                    continue
                d = math.hypot(scr[0] - mx, scr[1] - my)
                if d < best_d:
                    best_d = d
                    best = (p, corner, wpt)
        return best

    def _cursor_on_resize_plane(
        self,
        mx: int,
        my: int,
        fixed_pt: np.ndarray,
        plane_normal: np.ndarray | None = None,
    ) -> np.ndarray:
        """Точка под курсором на рабочей плоскости детали (или плоскости, параллельной экрану) через fixed_pt.

        Если задана `plane_normal` (нормаль рабочей плоскости плиты), луч пересекается с плоскостью детали,
        а при скользящих углах обзора (< 20°) нормаль плавно стабилизируется к направлению взгляда камеры,
        чтобы исключить скачки и уход точки на бесконечность.
        """
        origin, direction = self._mouse_ray(mx, my)
        v = np.asarray(direction, dtype=float)
        vn = float(np.linalg.norm(v))
        if vn > 1e-12:
            v = v / vn
        R = self._rotation_matrix()
        forward = R[:3, :3].T @ np.array([0.0, 0.0, -1.0], dtype=float)
        fn = float(np.linalg.norm(forward))
        if fn > 1e-12:
            forward = forward / fn

        n_cam = -v
        if plane_normal is not None:
            n_s = np.asarray(plane_normal, dtype=float)
            ns_norm = float(np.linalg.norm(n_s))
            if ns_norm > 1e-12:
                n_s = n_s / ns_norm
                if float(np.dot(n_s, n_cam)) < 0.0:
                    n_s = -n_s
                c = float(np.dot(n_s, n_cam))
                min_cos = 0.35
                if c >= min_cos:
                    normal = n_s
                else:
                    t_perp = n_s - c * n_cam
                    tn = float(np.linalg.norm(t_perp))
                    if tn > 1e-9:
                        t_unit = t_perp / tn
                        normal = min_cos * n_cam + math.sqrt(max(0.0, 1.0 - min_cos * min_cos)) * t_unit
                    else:
                        normal = n_cam
            else:
                normal = forward
        else:
            normal = forward

        denom = float(np.dot(v, normal))
        if abs(denom) < 1e-10:
            return np.asarray(fixed_pt, dtype=float)
        t = float(np.dot(np.asarray(fixed_pt, dtype=float) - origin, normal)) / denom
        return origin + v * t

    def _corner_active_axes_and_dirs(
        self,
        panel: Panel,
        corner: tuple[int, int, int],
        orig_box: tuple[float, float, float, float, float, float],
    ) -> tuple[list[int], dict[int, np.ndarray], dict[int, np.ndarray], np.ndarray, np.ndarray]:
        """Возвращает для угла `corner = (sx, sy, sz)`:
        - `active_axes`: список рабочих осей детали (без `thickness_axis` и заблокированных осей 2D-вида);
        - `axis_worlds`: единичные мировые векторы вытягивания от неподвижной грани к тянущемуся углу;
        - `fixed_face_pts`: опорные мировые точки неподвижных противоположных граней для каждой рабочей оси;
        - `grab_world`: исходная мировая точка захваченного угла;
        - `sheet_normal`: мировая нормаль плоскости плиты.
        """
        x0, y0, z0, w, h, d = [float(v) for v in orig_box]
        dims = [w, h, d]
        sx, sy, sz = int(corner[0]), int(corner[1]), int(corner[2])
        sides = (sx, sy, sz)

        allow_axes = self._resize_active_axes()
        raw_tax = getattr(panel, "thickness_axis", -1)
        if isinstance(raw_tax, str):
            tax = {"X": 0, "Y": 1, "Z": 2}.get(raw_tax.upper(), -1)
        else:
            try:
                tax = int(raw_tax)
            except (TypeError, ValueError):
                tax = -1

        active_axes = [ax for ax in (0, 1, 2) if ax != tax and allow_axes[ax]]

        has_rot = (
            hasattr(panel, "has_rotation")
            and panel.has_rotation()
            and hasattr(panel, "rotate_vector")
        )
        cx_orig = x0 + w * 0.5
        cy_orig = y0 + h * 0.5
        cz_orig = z0 + d * 0.5

        def local_to_world_orig(lx: float, ly: float, lz: float) -> np.ndarray:
            if has_rot:
                rx, ry, rz = panel.rotate_vector(lx - w * 0.5, ly - h * 0.5, lz - d * 0.5)
                return np.array([cx_orig + rx, cy_orig + ry, cz_orig + rz], dtype=float)
            return np.array([x0 + lx, y0 + ly, z0 + lz], dtype=float)

        def dir_to_world(dx: float, dy: float, dz: float) -> np.ndarray:
            if has_rot:
                rx, ry, rz = panel.rotate_vector(dx, dy, dz)
                v = np.array([rx, ry, rz], dtype=float)
            else:
                v = np.array([dx, dy, dz], dtype=float)
            vn = float(np.linalg.norm(v))
            return v / vn if vn > 1e-12 else v

        grab_local = [
            w if sx == 1 else 0.0,
            h if sy == 1 else 0.0,
            d if sz == 1 else 0.0,
        ]
        grab_world = local_to_world_orig(grab_local[0], grab_local[1], grab_local[2])

        axis_worlds: dict[int, np.ndarray] = {}
        fixed_face_pts: dict[int, np.ndarray] = {}
        for ax in active_axes:
            sign = 1.0 if sides[ax] == 1 else -1.0
            ldir = [0.0, 0.0, 0.0]
            ldir[ax] = sign
            u_ax = dir_to_world(ldir[0], ldir[1], ldir[2])
            axis_worlds[ax] = u_ax
            # Точка на противоположной (неподвижной) грани на линии ребра, идущего в grab_world
            fixed_face_pts[ax] = grab_world - dims[ax] * u_ax

        if tax in (0, 1, 2):
            tn = [0.0, 0.0, 0.0]
            tn[tax] = 1.0
            sheet_normal = dir_to_world(tn[0], tn[1], tn[2])
        elif len(active_axes) >= 2:
            c_vec = np.cross(axis_worlds[active_axes[0]], axis_worlds[active_axes[1]])
            cn = float(np.linalg.norm(c_vec))
            sheet_normal = c_vec / cn if cn > 1e-12 else np.array([0.0, 1.0, 0.0], dtype=float)
        else:
            sheet_normal = np.array([0.0, 1.0, 0.0], dtype=float)

        return active_axes, axis_worlds, fixed_face_pts, grab_world, sheet_normal

    def _apply_corner_resize(self, panel: Panel, corner: tuple[int, int, int], new_pt: np.ndarray, live: bool = True) -> None:
        """Растягивает панель за угол `corner = (sx, sy, sz)` по принципу Push-Pull:
        противоположные грани и противоположный угол остаются строго неподвижными в мире."""
        box = self.resize_orig_box
        if box is None:
            box = (panel.x, panel.y, panel.z, panel.width, panel.height, panel.depth)
        x0, y0, z0, w, h, d = [float(v) for v in box]
        min_size = 10.0

        active_axes, axis_worlds, fixed_face_pts, _grab_world, _sheet_normal = (
            self._corner_active_axes_and_dirs(panel, corner, (x0, y0, z0, w, h, d))
        )
        if not active_axes:
            return

        pt = np.asarray(new_pt, dtype=float)
        new_lens: dict[int, float] = {}
        for ax in active_axes:
            raw_len = float(np.dot(pt - fixed_face_pts[ax], axis_worlds[ax]))
            clamped_len = max(min_size, raw_len)
            if self.grid_enabled and self.is_ortho:
                step = max(0.1, float(self.grid_step))
                side = int(corner[ax])
                moving_coord = (
                    ([x0, y0, z0][ax] + clamped_len)
                    if side == 1
                    else ([x0 + w, y0 + h, z0 + d][ax] - clamped_len)
                )
                snapped_coord = round(moving_coord / step) * step
                cand_len = (
                    (snapped_coord - [x0, y0, z0][ax])
                    if side == 1
                    else ([x0 + w, y0 + h, z0 + d][ax] - snapped_coord)
                )
                if cand_len >= min_size:
                    clamped_len = cand_len
            new_lens[ax] = clamped_len

        nx, ny, nz, nw, nh, nd = math3d.compute_corner_push_pull_box(
            (x0, y0, z0, w, h, d),
            corner,
            new_lens,
            panel=panel,
            min_size=min_size,
        )
        panel.x, panel.y, panel.z = snap_round(nx), snap_round(ny), snap_round(nz)
        panel.width, panel.height, panel.depth = snap_round(nw), snap_round(nh), snap_round(nd)
        if hasattr(panel, "lock_thickness_to_material"):
            panel.lock_thickness_to_material()

        panel.mesh_data = CADKernel.make_aabb_mesh(
            panel.x,
            panel.y,
            panel.z,
            panel.width,
            panel.height,
            panel.depth,
            getattr(panel, "rx", 0.0),
            getattr(panel, "ry", 0.0),
            getattr(panel, "rz", 0.0),
        )
        panel._gl_arrays = None
        panel.geometry_generation = int(getattr(panel, "geometry_generation", 0)) + 1
        panel.geometry_pending = True

    def _apply_corner_push_pull(
        self,
        panel: Panel,
        corner: tuple[int, int, int],
        mx: int,
        my: int,
    ) -> str:
        """Вытягивает угол `corner = (sx, sy, sz)` одновременно вдоль его рабочих торцов в 3D (Push-Pull),
        идентично вытягиванию грани (`_apply_face_push_pull`):
        - Если активна только 1 рабочая ось (например, в 2D-виде с торца) — делегирует `_apply_face_push_pull`;
        - Поддерживает магнитную привязку к углам, рёбрам и точкам соседних деталей (или с `[Ctrl]`);
        - Проецирует луч курсора на 3D-плоскость самой плиты через захваченный угол (без начального скачка и без переворота бокса);
        - При скользящем ракурсе камеры проецирует луч на 3D-оси рёбер угла (ближайшая точка скрещивающихся прямых).
        """
        box = self.resize_orig_box
        if box is None:
            box = (panel.x, panel.y, panel.z, panel.width, panel.height, panel.depth)
        x0, y0, z0, w, h, d = [float(v) for v in box]
        min_size = 10.0

        active_axes, axis_worlds, fixed_face_pts, grab_world, sheet_normal = (
            self._corner_active_axes_and_dirs(panel, corner, (x0, y0, z0, w, h, d))
        )
        if not active_axes:
            return ""

        if len(active_axes) == 1:
            ax_only = active_axes[0]
            return self._apply_face_push_pull(panel, (ax_only, int(corner[ax_only])), mx, my)

        # 1. Магнитная привязка к точкам других панелей сцены (если включён «Магнит» или зажат [Ctrl])
        best_snap_pt, best_snap_label = self._find_magnetic_snap_point(
            mx, my, exclude_panel=panel, base_radius=18.0
        )

        snapped_axes: set[int] = set()
        new_lens: dict[int, float] = {}
        snap_desc = ""

        if best_snap_pt is not None:
            snap_vec = np.asarray(best_snap_pt, dtype=float)
            for ax in active_axes:
                proj_len = float(np.dot(snap_vec - fixed_face_pts[ax], axis_worlds[ax]))
                if proj_len >= min_size:
                    new_lens[ax] = proj_len
                    snapped_axes.add(ax)
            if snapped_axes:
                snap_desc = best_snap_label

        # 2. Точная проекция луча мыши на рабочую плоскость плиты через grab_world
        origin, ray_dir = self._mouse_ray(mx, my)
        v = np.asarray(ray_dir, dtype=float)
        vn = float(np.linalg.norm(v))
        if vn > 1e-12:
            v = v / vn

        hit_pt = self._cursor_on_resize_plane(mx, my, grab_world, plane_normal=sheet_normal)

        for ax in active_axes:
            if ax in snapped_axes:
                continue
            u_ax = axis_worlds[ax]
            f_pt = fixed_face_pts[ax]
            raw_len = float(np.dot(hit_pt - f_pt, u_ax))
            clamped_len = max(min_size, raw_len)

            if not snap_desc and self.grid_enabled and self.is_ortho:
                step = max(0.1, float(self.grid_step))
                side = int(corner[ax])
                moving_coord = (
                    ([x0, y0, z0][ax] + clamped_len)
                    if side == 1
                    else ([x0 + w, y0 + h, z0 + d][ax] - clamped_len)
                )
                snapped_coord = round(moving_coord / step) * step
                cand_len = (
                    (snapped_coord - [x0, y0, z0][ax])
                    if side == 1
                    else ([x0 + w, y0 + h, z0 + d][ax] - snapped_coord)
                )
                if cand_len >= min_size:
                    clamped_len = cand_len

            new_lens[ax] = clamped_len

        nx, ny, nz, nw, nh, nd = math3d.compute_corner_push_pull_box(
            (x0, y0, z0, w, h, d),
            corner,
            new_lens,
            panel=panel,
            min_size=min_size,
        )
        panel.x, panel.y, panel.z = snap_round(nx), snap_round(ny), snap_round(nz)
        panel.width, panel.height, panel.depth = snap_round(nw), snap_round(nh), snap_round(nd)

        if hasattr(panel, "lock_thickness_to_material"):
            panel.lock_thickness_to_material()

        panel.mesh_data = CADKernel.make_aabb_mesh(
            panel.x,
            panel.y,
            panel.z,
            panel.width,
            panel.height,
            panel.depth,
            getattr(panel, "rx", 0.0),
            getattr(panel, "ry", 0.0),
            getattr(panel, "rz", 0.0),
        )
        panel._gl_arrays = None
        panel.geometry_generation = int(getattr(panel, "geometry_generation", 0)) + 1
        panel.geometry_pending = True
        self.resize_face_snap_desc = snap_desc
        return snap_desc

    def _cursor_on_face_axis(
        self,
        mx: int,
        my: int,
        fixed_pt: np.ndarray,
        axis_dir: np.ndarray,
        panel: Panel,
    ) -> tuple[float, str]:
        """Вычисляет длину детали вдоль `axis_dir` от неподвижного торца `fixed_pt` по положению мыши.

        Поддерживает:
        - Точную проекцию луча камеры на 3D-ось нормали грани (ближайшая точка скрещивающихся прямых);
        - Магнитную привязку к точкам/граням соседних деталей при наведении (или с зажатым `[Ctrl]`).
        """
        u = np.asarray(axis_dir, dtype=float)
        un = float(np.linalg.norm(u))
        if un > 1e-12:
            u = u / un

        # Магнитная привязка к точкам других панелей сцены (если включён «Магнит» или зажат [Ctrl])
        best_snap_pt, best_snap_label = self._find_magnetic_snap_point(
            mx, my, exclude_panel=panel, base_radius=18.0
        )
        if best_snap_pt is not None:
            proj_len = float(np.dot(np.asarray(best_snap_pt, dtype=float) - fixed_pt, u))
            if proj_len >= 10.0:
                return proj_len, best_snap_label

        # Ближайшая точка на прямой F(s) = fixed_pt + s * u к лучу R(t) = origin + t * ray_dir
        origin, ray_dir = self._mouse_ray(mx, my)
        v = np.asarray(ray_dir, dtype=float)
        vn = float(np.linalg.norm(v))
        if vn > 1e-12:
            v = v / vn
        w0 = np.asarray(fixed_pt, dtype=float) - np.asarray(origin, dtype=float)
        b = float(np.dot(u, v))
        d_dot = float(np.dot(u, w0))
        e_dot = float(np.dot(v, w0))
        denom = 1.0 - b * b
        if denom > 1e-5:
            s = (b * e_dot - d_dot) / denom
            return float(s), ""

        # Fallback, если луч почти параллелен оси грани
        pt_plane = self._cursor_on_resize_plane(mx, my, fixed_pt)
        return float(np.dot(pt_plane - fixed_pt, u)), ""

    def _apply_face_push_pull(
        self,
        panel: Panel,
        face_id: tuple[int, int],
        mx: int,
        my: int,
    ) -> str:
        """Вытягивает грань `face_id = (axis_idx, side)` строго вдоль её нормали в 3D (Push-Pull)."""
        ax_idx, side = face_id
        tax = int(getattr(panel, "thickness_axis", -1))
        if ax_idx == tax:
            return ""

        box = self.resize_orig_box
        if box is None:
            box = (panel.x, panel.y, panel.z, panel.width, panel.height, panel.depth)
        x0, y0, z0, w, h, d = [float(v) for v in box]
        dims = [w, h, d]
        min_size = 10.0

        # Локальный вектор от фиксированной грани к тянущейся грани
        sign = 1.0 if side == 1 else -1.0
        local_dir = [0.0, 0.0, 0.0]
        local_dir[ax_idx] = sign

        # Центр фиксированной (противоположной) грани в локальных координатах исходного бокса
        fixed_local = [w * 0.5, h * 0.5, d * 0.5]
        fixed_local[ax_idx] = 0.0 if side == 1 else dims[ax_idx]

        has_rot = (
            hasattr(panel, "has_rotation")
            and panel.has_rotation()
            and hasattr(panel, "rotate_vector")
        )
        cx_orig = x0 + w * 0.5
        cy_orig = y0 + h * 0.5
        cz_orig = z0 + d * 0.5

        if has_rot:
            rfx, rfy, rfz = panel.rotate_vector(
                fixed_local[0] - w * 0.5,
                fixed_local[1] - h * 0.5,
                fixed_local[2] - d * 0.5,
            )
            fixed_world = np.array([cx_orig + rfx, cy_orig + rfy, cz_orig + rfz], dtype=float)
            rdx, rdy, rdz = panel.rotate_vector(*local_dir)
            axis_world = np.array([rdx, rdy, rdz], dtype=float)
        else:
            fixed_world = np.array(
                [x0 + fixed_local[0], y0 + fixed_local[1], z0 + fixed_local[2]], dtype=float
            )
            axis_world = np.array(local_dir, dtype=float)

        norm_a = float(np.linalg.norm(axis_world))
        if norm_a > 1e-12:
            axis_world = axis_world / norm_a

        raw_len, snap_desc = self._cursor_on_face_axis(mx, my, fixed_world, axis_world, panel)
        new_len = max(min_size, float(raw_len))

        if not snap_desc and self.grid_enabled and self.is_ortho:
            step = max(0.1, float(self.grid_step))
            # Привязываем положение движущегося торца к шагу сетки
            moving_coord = (
                ([x0, y0, z0][ax_idx] + new_len)
                if side == 1
                else ([x0 + w, y0 + h, z0 + d][ax_idx] - new_len)
            )
            snapped_coord = round(moving_coord / step) * step
            cand_len = (
                (snapped_coord - [x0, y0, z0][ax_idx])
                if side == 1
                else ([x0 + w, y0 + h, z0 + d][ax_idx] - snapped_coord)
            )
            if cand_len >= min_size:
                new_len = cand_len

        new_dims = [w, h, d]
        new_dims[ax_idx] = new_len

        if has_rot:
            # Центр новой детали отстоит от фиксированной грани на new_len * 0.5 вдоль axis_world
            center_new = fixed_world + axis_world * (new_len * 0.5)
            panel.width = snap_round(new_dims[0])
            panel.height = snap_round(new_dims[1])
            panel.depth = snap_round(new_dims[2])
            panel.x = snap_round(float(center_new[0]) - panel.width * 0.5)
            panel.y = snap_round(float(center_new[1]) - panel.height * 0.5)
            panel.z = snap_round(float(center_new[2]) - panel.depth * 0.5)
        else:
            coords = [x0, y0, z0]
            if side == 0:
                coords[ax_idx] = (coords[ax_idx] + dims[ax_idx]) - new_len
            panel.x, panel.y, panel.z = (
                snap_round(coords[0]),
                snap_round(coords[1]),
                snap_round(coords[2]),
            )
            panel.width, panel.height, panel.depth = (
                snap_round(new_dims[0]),
                snap_round(new_dims[1]),
                snap_round(new_dims[2]),
            )

        if hasattr(panel, "lock_thickness_to_material"):
            panel.lock_thickness_to_material()

        panel.mesh_data = CADKernel.make_aabb_mesh(
            panel.x,
            panel.y,
            panel.z,
            panel.width,
            panel.height,
            panel.depth,
            getattr(panel, "rx", 0.0),
            getattr(panel, "ry", 0.0),
            getattr(panel, "rz", 0.0),
        )
        panel._gl_arrays = None
        panel.geometry_generation = int(getattr(panel, "geometry_generation", 0)) + 1
        panel.geometry_pending = True
        self.resize_face_snap_desc = snap_desc
        return snap_desc

    def _draw_resize_handles(self, painter: QPainter):
        """Отрисовывает:
        - Оранжевые ромбики без заливки в центрах торцов («Тянуть грань в 3D» / Push-Pull)
          — тот же стиль, что у угловых точек и Ctrl-магнита;
        - Оранжевые ромбы углов панели с подсветкой прилегающих рабочих граней и векторов вытягивания.
        """
        if self.drag_mode or self.fastener_mode or self.fastener_pick_stage != 0 or self.measure_mode:
            return
        panels = self.get_selected_panels()
        if not panels:
            return
        self._sync_viewport_matrices()
        orange = QColor(249, 115, 22)

        for p in panels:
            # 1. Торцевые ручки «Тянуть грань в 3D» (Push-Pull) — оранжевые ромбики без заливки
            for face_id, wpt, wnrm, _label in self._panel_face_handles(p):
                scr = self._project_to_screen(wpt)
                if scr is None:
                    continue
                sx, sy = int(round(scr[0])), int(round(scr[1]))
                hover = self.resize_hover_face == face_id and self.resize_panel is p
                active = self.resize_mode and self.resize_face == face_id and self.resize_panel is p

                # При наведении или вытягивании — контур грани и ось (тонкий оранжевый акцент)
                if hover or active:
                    fcorners = self._panel_face_corners_world(p, face_id)
                    scr_pts = []
                    for fc in fcorners:
                        sp = self._project_to_screen(fc)
                        if sp is not None:
                            scr_pts.append(QPoint(int(round(sp[0])), int(round(sp[1]))))
                    if len(scr_pts) == 4:
                        painter.setPen(QPen(orange, 2.0 if active else 1.6, Qt.PenStyle.SolidLine))
                        painter.setBrush(Qt.BrushStyle.NoBrush)
                        painter.drawPolygon(scr_pts)

                    tip_world = wpt + wnrm * 42.0
                    scr_tip = self._project_to_screen(tip_world)
                    if scr_tip is not None:
                        tx, ty = int(round(scr_tip[0])), int(round(scr_tip[1]))
                        painter.setPen(QPen(orange, 1.8))
                        painter.drawLine(sx, sy, tx, ty)
                        # Кончик оси — маленький ромб без заливки
                        tip_r = 4
                        tip_poly = [
                            QPoint(tx, ty - tip_r),
                            QPoint(tx + tip_r, ty),
                            QPoint(tx, ty + tip_r),
                            QPoint(tx - tip_r, ty),
                        ]
                        painter.setBrush(Qt.BrushStyle.NoBrush)
                        painter.drawPolygon(tip_poly)

                # Точка захвата — оранжевый ромбик без заливки (как у углов)
                r = 10 if active else (9 if hover else 8)
                poly = [
                    QPoint(sx, sy - r),
                    QPoint(sx + r, sy),
                    QPoint(sx, sy + r),
                    QPoint(sx - r, sy),
                ]
                if active:
                    painter.setPen(QPen(orange, 2.4))
                elif hover:
                    painter.setPen(QPen(orange, 2.2))
                else:
                    painter.setPen(QPen(orange, 2.0))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPolygon(poly)

            # 2. Угловые ручки — оранжевые ромбы (с подсветкой рабочих граней и осей Push-Pull)
            for corner, wpt in self._panel_corners(p):
                scr = self._project_to_screen(wpt)
                if scr is None:
                    continue
                sx, sy = int(round(scr[0])), int(round(scr[1]))
                hover = self.resize_hover_corner == corner and self.resize_panel is p
                active = self.resize_mode and self.resize_corner == corner and self.resize_panel is p

                if hover or active:
                    cur_box = (
                        float(p.x), float(p.y), float(p.z),
                        float(p.width), float(p.height), float(p.depth),
                    )
                    act_axes, ax_worlds, _f_pts, _g_w, _s_n = self._corner_active_axes_and_dirs(
                        p, corner, cur_box
                    )
                    for ax_idx in act_axes:
                        fcorners = self._panel_face_corners_world(p, (ax_idx, int(corner[ax_idx])))
                        scr_pts = []
                        for fc in fcorners:
                            sp = self._project_to_screen(fc)
                            if sp is not None:
                                scr_pts.append(QPoint(int(round(sp[0])), int(round(sp[1]))))
                        if len(scr_pts) == 4:
                            painter.setPen(QPen(orange, 2.0 if active else 1.5, Qt.PenStyle.SolidLine))
                            painter.setBrush(Qt.BrushStyle.NoBrush)
                            painter.drawPolygon(scr_pts)

                        wnrm = ax_worlds[ax_idx]
                        tip_world = wpt + wnrm * 38.0
                        scr_tip = self._project_to_screen(tip_world)
                        if scr_tip is not None:
                            tx, ty = int(round(scr_tip[0])), int(round(scr_tip[1]))
                            painter.setPen(QPen(orange, 1.8))
                            painter.drawLine(sx, sy, tx, ty)
                            tip_r = 4
                            tip_poly = [
                                QPoint(tx, ty - tip_r),
                                QPoint(tx + tip_r, ty),
                                QPoint(tx, ty + tip_r),
                                QPoint(tx - tip_r, ty),
                            ]
                            painter.setBrush(Qt.BrushStyle.NoBrush)
                            painter.drawPolygon(tip_poly)

                r = 10 if active else (9 if hover else 8)
                poly = [
                    QPoint(sx, sy - r),
                    QPoint(sx + r, sy),
                    QPoint(sx, sy + r),
                    QPoint(sx - r, sy),
                ]
                # Единый стиль: контур без заливки (как Ctrl-магнит и торцы)
                if active:
                    painter.setPen(QPen(orange, 2.4))
                elif hover:
                    painter.setPen(QPen(orange, 2.2))
                else:
                    painter.setPen(QPen(orange, 2.0))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPolygon(poly)

    def _pick_closest_resize_or_face_handle(self, mx: int, my: int, panel: Panel | None = None):
        """Выбирает ближайшую к курсору `(mx, my)` ручку — торец (`face`) или угол (`corner`),
        чтобы на узких деталях ручка центра грани не перехватывала клик у угла."""
        face_hit = self._find_face_handle(mx, my, panel=panel)
        corner_hit = self._find_resize_handle(mx, my, panel=panel)
        if face_hit is not None and corner_hit is not None:
            f_scr = self._project_to_screen(face_hit[2])
            c_scr = self._project_to_screen(corner_hit[2])
            d_f = math.hypot(f_scr[0] - mx, f_scr[1] - my) if f_scr is not None else float("inf")
            d_c = math.hypot(c_scr[0] - mx, c_scr[1] - my) if c_scr is not None else float("inf")
            if d_c <= d_f:
                return ("corner", corner_hit)
            return ("face", face_hit)
        if face_hit is not None:
            return ("face", face_hit)
        if corner_hit is not None:
            return ("corner", corner_hit)
        return None
