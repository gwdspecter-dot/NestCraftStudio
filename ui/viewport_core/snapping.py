"""Привязки к сетке, магнитная привязка, плоскости вида и коллизии при перетаскивании."""

from __future__ import annotations

import math
import numpy as np
from cad import math3d
from cad.cad_kernel import CADKernel
from cad.guide_math import snap_round_vec3
from cad.room_geometry import collect_room_snap_points
from domain.dimension import build_measure_target
from domain.snap_engine import SnapType
from infra.logging_setup import get_logger
from models.panel import Panel

_log = get_logger("viewport")


class ViewportSnappingMixin:
    """Привязки к сетке, магнитная привязка, плоскости вида и коллизии при перетаскивании."""

    def _apply_axis_lock(self, delta: np.ndarray) -> np.ndarray:
        """Обнуляет компоненты смещения вне зафиксированной оси (Grab) или вне плоскости 2D-вида."""
        is_ortho = bool(getattr(self, "is_ortho", False))
        n_ax = self._view_plane_normal_axis() if is_ortho else None
        cam_fwd = self._camera_axes()[2] if (is_ortho and n_ax is None) else None
        return math3d.constrain_drag_delta_to_view(
            delta,
            axis_lock=self.drag_axis_lock,
            is_ortho=is_ortho,
            normal_axis=n_ax,
            camera_forward=cam_fwd,
        )

    def _view_plane_axes(self) -> tuple[int, int] | None:
        """Оси плоскости текущего 2D-вида: 0=X, 1=Y, 2=Z."""
        name = getattr(self, "view_name", "iso")
        if name in ("front", "back"):
            return (0, 1)
        if name in ("left", "right"):
            return (2, 1)
        if name in ("top", "bottom"):
            return (0, 2)
        if getattr(self, "is_ortho", False):
            rx = float(getattr(self, "rot_x", 0.0)) % 360.0
            ry = float(getattr(self, "rot_y", 0.0)) % 360.0
            if rx > 180.0:
                rx -= 360.0
            if ry > 180.0:
                ry -= 360.0
            if abs(abs(rx) - 90.0) < 1e-2:
                return (0, 2)
            if abs(rx) < 1e-2:
                if abs(ry) < 1e-2 or abs(abs(ry) - 180.0) < 1e-2:
                    return (0, 1)
                if abs(abs(ry) - 90.0) < 1e-2:
                    return (2, 1)
        return None

    def _view_plane_normal_axis(self) -> int | None:
        axes = self._view_plane_axes()
        if axes is None:
            return None
        return ({0, 1, 2} - set(axes)).pop()

    def _intersect_ray_with_view_plane(self, origin: np.ndarray, direction: np.ndarray) -> np.ndarray | None:
        """Пересечение луча с плоскостью 2D-вида, проходящей через 0."""
        n_ax = self._view_plane_normal_axis()
        if n_ax is None:
            return None
        d = float(direction[n_ax])
        o = np.asarray(origin, dtype=float)
        if abs(d) < 1e-12:
            pt = o.copy()
            pt[n_ax] = 0.0
            return pt
        t = (0.0 - float(o[n_ax])) / d
        return o + t * np.asarray(direction, dtype=float)

    def _visible_plane_bounds(self) -> tuple[float, float, float, float] | None:
        """
        Мировые границы видимой области на плоскости вида (ax_a, ax_b).
        Углы экрана → unproject → пересечение с плоскостью. Сетка покрывает всё окно.
        """
        axes = self._view_plane_axes()
        if axes is None:
            return None
        ax_a, ax_b = axes
        w = max(1, self.width())
        h = max(1, self.height())
        # Небольшой запас за краями, чтобы при панораме не мелькало
        margin = 0.05
        samples = [
            (-margin * w, -margin * h),
            ((1.0 + margin) * w, -margin * h),
            ((1.0 + margin) * w, (1.0 + margin) * h),
            (-margin * w, (1.0 + margin) * h),
            (0.5 * w, 0.5 * h),
        ]
        vals_a = []
        vals_b = []
        for sx, sy in samples:
            origin, direction = self._mouse_ray(int(sx), int(sy))
            pt = self._intersect_ray_with_view_plane(origin, direction)
            if pt is None:
                continue
            vals_a.append(float(pt[ax_a]))
            vals_b.append(float(pt[ax_b]))
        if not vals_a:
            return None
        return min(vals_a), max(vals_a), min(vals_b), max(vals_b)

    def _snap_point_to_grid(self, pt: np.ndarray) -> np.ndarray:
        """Привязка точки к узлам сетки в плоскости 2D-вида. В 3D и при выкл. сетке — без изменений."""
        if not (self.grid_enabled and self.is_ortho):
            return np.asarray(pt, dtype=float)
        axes = self._view_plane_axes()
        if not axes:
            return np.asarray(pt, dtype=float)
        step = max(0.1, float(self.grid_step))
        out = np.asarray(pt, dtype=float).copy()
        for ax in axes:
            out[ax] = round(float(out[ax]) / step) * step
        return out

    def _find_magnetic_snap_point(
        self,
        mx: int,
        my: int,
        exclude_panel: Panel | None = None,
        base_radius: float = 20.0,
    ) -> tuple[np.ndarray | None, str]:
        """Ищет ближайшую к курсору `(mx, my)` магнитную точку привязки на других деталях сцены.

        Управляется переключателем `self.face_snap_enabled` (кнопка «Магнит» на верхней панели)
        или временным удержанием клавиши `[Ctrl]`.
        """
        is_ctrl = bool(getattr(self, "ctrl_held", False))
        if not (bool(getattr(self, "face_snap_enabled", True)) or is_ctrl):
            return None, ""

        dpr = float(self.devicePixelRatioF())
        vp = self._vp_size
        mvp = self._mvp
        snap_radius = 52.0 if is_ctrl else float(base_radius)
        plane = self.current_section_plane()

        best_pt: np.ndarray | None = None
        best_desc = ""
        min_d = snap_radius

        excluded_ids: set[int] = set()
        if exclude_panel is not None:
            if isinstance(exclude_panel, (list, tuple, set, frozenset)):
                excluded_ids = {id(ep) for ep in exclude_panel if ep is not None}
            else:
                excluded_ids = {id(exclude_panel)}

        for block in self.blocks:
            for other in block.panels:
                if not getattr(other, "visible", True):
                    continue
                if id(other) in excluded_ids:
                    continue
                if not self._panel_within_screen_radius(other, mx, my, snap_radius, mvp, vp, dpr):
                    continue
                for item in self._collect_panel_snap_points(other, label_prefix=other.name):
                    pt, desc = item[0], item[1]
                    if plane is not None and not math3d.point_passes_clip_plane(
                        float(pt[0]), float(pt[1]), float(pt[2]), plane
                    ):
                        continue
                    try:
                        wx, wy, wz = math3d.project(pt[0], pt[1], pt[2], mvp, vp)
                        if wz < 0.0 or wz > 1.0:
                            continue
                        sx = wx / dpr
                        sy = (vp[3] - wy) / dpr
                        dist = math.hypot(sx - mx, sy - my)
                        if dist < min_d:
                            min_d = dist
                            best_pt = np.asarray(pt, dtype=float).copy()
                            best_desc = desc
                    except Exception as exc:
                        _log.debug("Ошибка проекции точки магнитной привязки: %s", exc)

        bf = getattr(self, "bounding_frame", None)
        if bf is not None and getattr(bf, "visible", True):
            for item in bf.snap_points():
                pt, desc = item[0], item[1]
                if plane is not None and not math3d.point_passes_clip_plane(
                    float(pt[0]), float(pt[1]), float(pt[2]), plane
                ):
                    continue
                try:
                    wx, wy, wz = math3d.project(pt[0], pt[1], pt[2], mvp, vp)
                    if wz < 0.0 or wz > 1.0:
                        continue
                    sx = wx / dpr
                    sy = (vp[3] - wy) / dpr
                    dist = math.hypot(sx - mx, sy - my)
                    if dist < min_d:
                        min_d = dist
                        best_pt = np.asarray(pt, dtype=float).copy()
                        best_desc = desc
                except Exception as exc:
                    _log.debug("Ошибка проекции точки привязки габаритной рамки: %s", exc)

        rw = getattr(self, "room_workspace", None)
        if getattr(self, "workspace_mode", "product") == "room" and rw is not None:
            for item in collect_room_snap_points(rw):
                pt, desc = item[0], item[1]
                if plane is not None and not math3d.point_passes_clip_plane(
                    float(pt[0]), float(pt[1]), float(pt[2]), plane
                ):
                    continue
                try:
                    wx, wy, wz = math3d.project(pt[0], pt[1], pt[2], mvp, vp)
                    if wz < 0.0 or wz > 1.0:
                        continue
                    sx = wx / dpr
                    sy = (vp[3] - wy) / dpr
                    dist = math.hypot(sx - mx, sy - my)
                    if dist < min_d:
                        min_d = dist
                        best_pt = np.asarray(pt, dtype=float).copy()
                        best_desc = desc
                except Exception as exc:
                    _log.debug("Ошибка проекции точки привязки помещения: %s", exc)

        if best_pt is not None:
            prefix = "Магнит [Ctrl]: " if is_ctrl else "Магнит: "
            return best_pt, f"{prefix}{best_desc}"
        return None, ""

    def _check_panel_collisions(self, panel: Panel, vol_eps: float = 0.1) -> list[tuple]:
        """Список (other_panel, volume_mm3) пересечений с panel."""
        return self._check_panels_collisions([panel], vol_eps=vol_eps)

    def _check_panels_collisions(
        self,
        panels: list[Panel],
        vol_eps: float = 0.1,
    ) -> list[tuple]:
        """Список (other_panel, volume_mm3) пересечений группы панелей с остальной сценой."""
        moved_ids = {id(p) for p in panels}
        hits_by_id: dict[int, tuple] = {}
        for moved in panels:
            for b in self.blocks:
                for p in b.panels:
                    if id(p) in moved_ids:
                        continue
                    try:
                        vol = CADKernel.check_collision(moved, p)
                    except Exception:
                        _log.exception("Ошибка проверки коллизии панелей %s и %s", moved.name, p.name)
                        vol = 0.0
                    if vol > vol_eps:
                        pid = id(p)
                        prev = hits_by_id.get(pid)
                        if prev is None or float(vol) > prev[1]:
                            hits_by_id[pid] = (p, float(vol))
        return list(hits_by_id.values())

    def _collect_panel_snap_points(self, p: Panel, label_prefix: str = "") -> list[tuple]:
        token = p.snap_cache_token(label_prefix) if hasattr(p, "snap_cache_token") else None
        if token is not None and getattr(p, "_snap_cache_key", None) == token:
            cached = getattr(p, "_snap_cache_data", None)
            if cached is not None:
                return cached

        prefix = f"{label_prefix}: " if label_prefix else ""
        candidates: list[tuple] = []
        w, h, d = float(p.width), float(p.height), float(p.depth)
        wm, hm, dm = w * 0.5, h * 0.5, d * 0.5

        def to_world(lx: float, ly: float, lz: float) -> np.ndarray:
            if hasattr(p, "local_to_world"):
                wx, wy, wz = p.local_to_world(lx, ly, lz)
                return np.array([wx, wy, wz], dtype=float)
            return np.array([float(p.x) + lx, float(p.y) + ly, float(p.z) + lz], dtype=float)

        # 8 углов панели (в локальных координатах → мир через local_to_world)
        for lx in (0.0, w):
            for ly in (0.0, h):
                for lz in (0.0, d):
                    candidates.append((to_world(lx, ly, lz), f"{prefix}Угол детали", "corner", p, {}))

        # 12 середин рёбер (с сохранением длины ребра)
        for ly in (0.0, h):
            for lz in (0.0, d):
                candidates.append(
                    (to_world(wm, ly, lz), f"{prefix}Середина ребра ({w:.0f} мм)", "edge_mid", p, {"edge_length": w})
                )
        for lx in (0.0, w):
            for lz in (0.0, d):
                candidates.append(
                    (to_world(lx, hm, lz), f"{prefix}Середина ребра ({h:.0f} мм)", "edge_mid", p, {"edge_length": h})
                )
        for lx in (0.0, w):
            for ly in (0.0, h):
                candidates.append(
                    (to_world(lx, ly, dm), f"{prefix}Середина ребра ({d:.0f} мм)", "edge_mid", p, {"edge_length": d})
                )

        # 6 центров граней
        candidates.append((to_world(wm, hm, 0.0), f"{prefix}Центр задней грани", "face_center", p, {"face_id": "back"}))
        candidates.append((to_world(wm, hm, d), f"{prefix}Центр передней грани", "face_center", p, {"face_id": "front"}))
        candidates.append((to_world(0.0, hm, dm), f"{prefix}Центр левой грани", "face_center", p, {"face_id": "left"}))
        candidates.append((to_world(w, hm, dm), f"{prefix}Центр правой грани", "face_center", p, {"face_id": "right"}))
        candidates.append((to_world(wm, 0.0, dm), f"{prefix}Центр нижней грани", "face_center", p, {"face_id": "bottom"}))
        candidates.append((to_world(wm, h, dm), f"{prefix}Центр верхней грани", "face_center", p, {"face_id": "top"}))

        # Центр детали
        candidates.append((to_world(wm, hm, dm), f"{prefix}Центр детали", "center", p, {}))

        # Отверстия присадки (с метаданными диаметра, глубины и оси)
        for hole in getattr(p, "holes", []):
            hx, hy, hz = float(hole[0]), float(hole[1]), float(hole[2])
            diam = float(hole[3]) * 2.0 if len(hole) > 3 else 8.0
            depth = float(hole[4]) if len(hole) > 4 else 13.0
            candidates.append(
                (
                    to_world(hx, hy, hz),
                    f"{prefix}Отверстие Ø{diam:.1f}×{depth:.0f}",
                    "hole",
                    p,
                    {"hole": hole},
                )
            )

        if token is not None:
            p._snap_cache_key = token
            p._snap_cache_data = candidates
        return candidates

    def _panel_within_screen_radius(
        self,
        p: Panel,
        mx: float,
        my: float,
        radius_px: float,
        mvp: np.ndarray,
        vp: tuple[int, int, int, int],
        dpr: float,
    ) -> bool:
        """Быстрое экранное отсечение по 8 углам бокса (Screen-Space BBox Cull).

        Проецирует 8 мировых углов детали на экран и проверяет, попадает ли курсор `(mx, my)`
        в расширенную на `radius_px` 2D-рамку детали. Если деталь пересекает ближнюю плоскость
        камеры (часть углов позади, часть спереди), консервативно возвращает True.
        """
        if not getattr(p, "visible", True):
            return False
        corners = (
            p.world_corners()
            if hasattr(p, "world_corners")
            else [
                (float(p.x), float(p.y), float(p.z)),
                (float(p.x) + float(p.width), float(p.y), float(p.z)),
                (float(p.x) + float(p.width), float(p.y) + float(p.height), float(p.z)),
                (float(p.x), float(p.y) + float(p.height), float(p.z)),
                (float(p.x), float(p.y), float(p.z) + float(p.depth)),
                (float(p.x) + float(p.width), float(p.y), float(p.z) + float(p.depth)),
                (float(p.x) + float(p.width), float(p.y) + float(p.height), float(p.z) + float(p.depth)),
                (float(p.x), float(p.y) + float(p.height), float(p.z) + float(p.depth)),
            ]
        )
        min_sx = float("inf")
        max_sx = float("-inf")
        min_sy = float("inf")
        max_sy = float("-inf")
        in_front = 0
        behind = 0
        for cx, cy, cz in corners:
            try:
                wx, wy, wz = math3d.project(cx, cy, cz, mvp, vp)
            except Exception:
                # Не удалось спроецировать угол — не отсекаем деталь (консервативно), но фиксируем причину
                _log.debug("Ошибка проекции угла детали при экранном отсечении", exc_info=True)
                return True
            if wz < 0.0:
                behind += 1
                continue
            if wz > 1.0:
                continue
            in_front += 1
            sx = wx / dpr
            sy = (vp[3] - wy) / dpr
            if sx < min_sx:
                min_sx = sx
            if sx > max_sx:
                max_sx = sx
            if sy < min_sy:
                min_sy = sy
            if sy > max_sy:
                max_sy = sy

        if in_front == 0:
            return False
        if behind > 0:
            # Деталь пересекает плоскость камеры вблизи — не отсекаем
            return True

        margin = float(radius_px) + 8.0
        return (
            (min_sx - margin) <= mx <= (max_sx + margin)
            and (min_sy - margin) <= my <= (max_sy + margin)
        )

    def _collect_snap_candidates(
        self,
        mx: float | None = None,
        my: float | None = None,
        radius_px: float = 54.0,
    ) -> list[tuple]:
        candidates = []
        use_cull = mx is not None and my is not None
        dpr = float(self.devicePixelRatioF()) if use_cull else 1.0
        vp = self._vp_size
        mvp = self._mvp
        plane = self.current_section_plane()
        for block in self.blocks:
            for p in block.panels:
                if not getattr(p, "visible", True):
                    continue
                if use_cull and not self._panel_within_screen_radius(
                    p, float(mx), float(my), radius_px, mvp, vp, dpr
                ):
                    continue
                pts = self._collect_panel_snap_points(p, label_prefix=p.name)
                if plane is not None:
                    pts = [
                        item for item in pts
                        if math3d.point_passes_clip_plane(float(item[0][0]), float(item[0][1]), float(item[0][2]), plane)
                    ]
                candidates.extend(pts)
        bf = getattr(self, "bounding_frame", None)
        if bf is not None and getattr(bf, "visible", True):
            bf_pts = [
                (np.asarray(pt, dtype=float), desc, kind, owner, meta)
                for pt, desc, kind, owner, meta in bf.snap_points()
            ]
            if plane is not None:
                bf_pts = [
                    item for item in bf_pts
                    if math3d.point_passes_clip_plane(float(item[0][0]), float(item[0][1]), float(item[0][2]), plane)
                ]
            candidates.extend(bf_pts)
        rw = getattr(self, "room_workspace", None)
        if getattr(self, "workspace_mode", "product") == "room" and rw is not None:
            rw_pts = [
                (np.asarray(pt, dtype=float), desc, kind, owner, meta)
                for pt, desc, kind, owner, meta in collect_room_snap_points(rw)
            ]
            if plane is not None:
                rw_pts = [
                    item for item in rw_pts
                    if math3d.point_passes_clip_plane(float(item[0][0]), float(item[0][1]), float(item[0][2]), plane)
                ]
            candidates.extend(rw_pts)
        return candidates

    def _find_nearest_snap_point(self, mx: int, my: int, max_dist_px: float = 24.0, ctrl_boost: bool = False):
        """
        Ищет ближайшую точку привязки (угол, ребро, отверстие, центр) по ВСЕМ деталям сцены без необходимости их выделения.
        Использует Screen-Space BBox Cull по 8 углам бокса перед проверкой отверстий и рёбер.
        При ctrl_boost=True радиус захвата увеличивается до 54px и приоритет отдаётся точным углам/рёбрам/отверстиям.
        Также сохраняет распознанный `MeasureTarget` в `self.measure_current_target`.
        """
        effective_max = 54.0 if ctrl_boost else max_dist_px
        dpr = float(self.devicePixelRatioF())
        vp = self._vp_size
        mvp = self._mvp
        candidates = self._collect_snap_candidates(mx=mx, my=my, radius_px=effective_max)

        best_pt = None
        best_desc = ""
        best_kind = "space"
        best_screen_pt = None
        best_panel = None
        best_meta: dict = {}
        min_screen_dist = effective_max

        for item in candidates:
            pt = item[0]
            desc = item[1]
            kind = item[2] if len(item) > 2 else "point"
            panel = item[3] if len(item) > 3 else None
            meta = item[4] if len(item) > 4 and isinstance(item[4], dict) else {}
            try:
                wx, wy, wz = math3d.project(pt[0], pt[1], pt[2], mvp, vp)
                if wz < 0.0 or wz > 1.0:
                    continue
                sx = wx / dpr
                sy = (vp[3] - wy) / dpr
                dist = math.hypot(sx - mx, sy - my)
                # Если зажат Ctrl, даём приоритет отверстиям, углам и рёбрам
                weighted_dist = dist
                if ctrl_boost and kind in ("corner", "hole"):
                    weighted_dist *= 0.85
                elif ctrl_boost and kind == "edge_mid":
                    weighted_dist *= 0.92

                if weighted_dist < min_screen_dist:
                    min_screen_dist = weighted_dist
                    best_pt = pt
                    best_desc = desc
                    best_kind = kind
                    best_screen_pt = (int(sx), int(sy))
                    best_panel = panel
                    best_meta = meta
            except Exception as exc:
                _log.debug("Ошибка проекции точки привязки: %s", exc)

        if best_pt is not None and best_screen_pt is not None:
            dist_real = math.hypot(best_screen_pt[0] - mx, best_screen_pt[1] - my)
            target = build_measure_target(best_pt, best_desc, best_kind, best_panel, best_meta)
            self.measure_current_target = target
            return best_pt, target.format_hover_summary(), best_kind, best_screen_pt, True, dist_real, best_panel

        # Пересечение луча с поверхностью детали (с учётом Screen-Space BBox Cull, OBB поворота и плоскости сечения)
        origin, ray_dir = self._mouse_ray(mx, my)
        plane = self.current_section_plane()
        min_t = float("inf")
        hit_pt = None
        hit_panel = None
        for block in self.blocks:
            for p in block.panels:
                if not getattr(p, "visible", True):
                    continue
                if not self._panel_within_screen_radius(p, mx, my, 4.0, mvp, vp, dpr):
                    continue
                t_hit = self._intersect_ray_panel(origin, ray_dir, p)
                if t_hit is not None and t_hit < min_t:
                    cand_pt = origin + t_hit * ray_dir
                    if plane is not None and not math3d.point_passes_clip_plane(
                        float(cand_pt[0]), float(cand_pt[1]), float(cand_pt[2]), plane
                    ):
                        continue
                    min_t = t_hit
                    hit_pt = cand_pt
                    hit_panel = p

        if hit_pt is not None:
            s_hit = None
            try:
                wx, wy, wz = math3d.project(hit_pt[0], hit_pt[1], hit_pt[2], mvp, vp)
                if 0.0 <= wz <= 1.0:
                    s_hit = (int(wx / dpr), int((vp[3] - wy) / dpr))
            except Exception as exc:
                _log.debug("Ошибка проекции точки пересечения с поверхностью: %s", exc)
            pname = f"{hit_panel.name}: " if hit_panel else ""
            target = build_measure_target(hit_pt, f"{pname}Поверхность детали", "surface", hit_panel)
            self.measure_current_target = target
            return hit_pt, target.format_hover_summary(), "surface", s_hit, False, 0.0, hit_panel

        if getattr(self, "is_ortho", False):
            vp_pt = self._intersect_ray_with_view_plane(origin, ray_dir)
            if vp_pt is not None:
                self.measure_current_target = build_measure_target(vp_pt, "Плоскость 2D-вида", "space", None)
                return vp_pt, "Плоскость 2D-вида", "space", None, False, 0.0, None

        # Плоскость пола Y=0
        if abs(ray_dir[1]) > 1e-6:
            t = (0.0 - origin[1]) / ray_dir[1]
            if t > 0:
                f_pt = origin + t * ray_dir
                self.measure_current_target = build_measure_target(f_pt, "Плоскость пола", "floor", None)
                return f_pt, "Плоскость пола", "floor", None, False, 0.0, None

        sp_pt = origin + ray_dir * 500.0
        self.measure_current_target = build_measure_target(sp_pt, "Пространство", "space", None)
        return sp_pt, "Пространство", "space", None, False, 0.0, None

    def _find_base_snap_point(self, mx: int, my: int) -> tuple[np.ndarray, str]:
        drag_panels = (
            self._active_drag_panels()
            if hasattr(self, "_active_drag_panels")
            else ([self.drag_panel] if getattr(self, "drag_panel", None) is not None else [])
        )
        if not drag_panels:
            return np.zeros(3, dtype=float), "Точка"
        dpr = float(self.devicePixelRatioF())
        vp = self._vp_size
        mvp = self._mvp
        multi = len(drag_panels) > 1

        best_pt = None
        best_desc = ""
        min_screen_dist = 24.0

        for p in drag_panels:
            candidates = self._collect_panel_snap_points(p, label_prefix=p.name if multi else "")
            for item in candidates:
                pt, desc = item[0], item[1]
                try:
                    wx, wy, wz = math3d.project(pt[0], pt[1], pt[2], mvp, vp)
                    if wz < 0.0 or wz > 1.0:
                        continue
                    sx = wx / dpr
                    sy = (vp[3] - wy) / dpr
                    dist = math.hypot(sx - mx, sy - my)
                    if dist < min_screen_dist:
                        min_screen_dist = dist
                        best_pt = pt
                        best_desc = desc
                except Exception as exc:
                    _log.debug("Ошибка проекции базовой точки захвата панели: %s", exc)

        if best_pt is not None:
            return best_pt, best_desc

        origin, ray_dir = self._mouse_ray(mx, my)
        best_t = float("inf")
        best_hit_panel: Panel | None = None
        for p in drag_panels:
            t_hit = self._intersect_ray_panel(origin, ray_dir, p)
            if t_hit is not None and t_hit < best_t:
                best_t = t_hit
                best_hit_panel = p
        if best_hit_panel is not None:
            label = f"{best_hit_panel.name}: Поверхность детали" if multi else "Поверхность детали"
            return origin + best_t * ray_dir, label

        if multi:
            xs, ys, zs = [], [], []
            for p in drag_panels:
                if hasattr(p, "world_aabb"):
                    mn, mx_pt = p.world_aabb()
                    xs.extend((float(mn[0]), float(mx_pt[0])))
                    ys.extend((float(mn[1]), float(mx_pt[1])))
                    zs.extend((float(mn[2]), float(mx_pt[2])))
                else:
                    xs.extend((float(p.x), float(p.x + p.width)))
                    ys.extend((float(p.y), float(p.y + p.height)))
                    zs.extend((float(p.z), float(p.z + p.depth)))
            return (
                np.array([(min(xs) + max(xs)) * 0.5, (min(ys) + max(ys)) * 0.5, (min(zs) + max(zs)) * 0.5], dtype=float),
                "Центр выделения",
            )

        p = drag_panels[0]
        if hasattr(p, "world_center"):
            wc = p.world_center()
            return np.array([wc[0], wc[1], wc[2]], dtype=float), "Центр детали"
        return np.array([p.x + p.width * 0.5, p.y + p.height * 0.5, p.z + p.depth * 0.5], dtype=float), "Центр детали"

    def _ray_hit_workplane(self, mx: int, my: int) -> np.ndarray | None:
        """Точка на полу Y=0 или вдоль луча (fallback для вставки)."""
        pt, _desc = self._find_target_snap_point(mx, my)
        return pt

    def _find_target_snap_point(self, mx: int, my: int) -> tuple[np.ndarray, str]:
        dpr = float(self.devicePixelRatioF())
        vp = self._vp_size
        mvp = self._mvp
        is_ctrl = bool(getattr(self, "ctrl_held", False))
        snap_active = bool(getattr(self, "face_snap_enabled", True)) or is_ctrl
        plane = self.current_section_plane()

        is_ortho = bool(getattr(self, "is_ortho", False))
        n_ax = self._view_plane_normal_axis() if is_ortho else None
        cam_fwd = self._camera_axes()[2]
        ref_pt: np.ndarray | None = None
        if self.drag_mode and self.drag_base_point is not None:
            ref_pt = np.asarray(self.drag_base_point, dtype=float)
        elif self.paste_mode and self.clipboard is not None and self.clipboard.anchor is not None:
            ref_pt = np.asarray(self.clipboard.anchor, dtype=float)

        guide_snap = None
        if hasattr(self, "_resolve_snap_at_screen") and hasattr(self, "guide_manager"):
            if self.guide_manager.count() > 0 and bool(getattr(self, "guides_visible", True)):
                wp = self._active_workplane()
                g_ref_uv = (
                    wp.world_to_local(float(ref_pt[0]), float(ref_pt[1]), float(ref_pt[2]))
                    if ref_pt is not None
                    else None
                )
                guide_snap, _ = self._resolve_snap_at_screen(mx, my, plane=wp, ref_uv=g_ref_uv)
                if guide_snap is not None and guide_snap.snap_type == SnapType.INTERSECTION:
                    out_pt = np.asarray(guide_snap.world_pos, dtype=float).copy()
                    if is_ortho and ref_pt is not None and self.drag_axis_lock is None:
                        if n_ax in (0, 1, 2):
                            out_pt[int(n_ax)] = float(ref_pt[int(n_ax)])
                        else:
                            out_pt = out_pt - float(np.dot(out_pt - ref_pt, cam_fwd)) * cam_fwd
                    return out_pt, f"Привязка: {guide_snap.label}"

        drag_panels = (
            self._active_drag_panels()
            if hasattr(self, "_active_drag_panels")
            else ([self.drag_panel] if getattr(self, "drag_panel", None) is not None else [])
        )
        excluded_arg = (
            None
            if not drag_panels
            else (drag_panels[0] if len(drag_panels) == 1 else tuple(drag_panels))
        )
        excluded_ids = {id(dp) for dp in drag_panels}

        best_pt, best_label = self._find_magnetic_snap_point(
            mx, my, exclude_panel=excluded_arg, base_radius=24.0
        )
        if best_pt is not None:
            sx_r, sy_r, sz_r = snap_round_vec3((float(best_pt[0]), float(best_pt[1]), float(best_pt[2])))
            out_pt = np.array([sx_r, sy_r, sz_r], dtype=float)
            if is_ortho and ref_pt is not None and self.drag_axis_lock is None:
                if n_ax in (0, 1, 2):
                    out_pt[int(n_ax)] = float(ref_pt[int(n_ax)])
                else:
                    out_pt = out_pt - float(np.dot(out_pt - ref_pt, cam_fwd)) * cam_fwd
            return out_pt, best_label

        if guide_snap is not None and guide_snap.snap_type in (
            SnapType.GUIDE_EDGE,
            SnapType.PERPENDICULAR,
        ):
            out_pt = np.asarray(guide_snap.world_pos, dtype=float).copy()
            if is_ortho and ref_pt is not None and self.drag_axis_lock is None:
                if n_ax in (0, 1, 2):
                    out_pt[int(n_ax)] = float(ref_pt[int(n_ax)])
                else:
                    out_pt = out_pt - float(np.dot(out_pt - ref_pt, cam_fwd)) * cam_fwd
            return out_pt, f"Привязка: {guide_snap.label}"

        origin, ray_dir = self._mouse_ray(mx, my)

        # Пересечение с поверхностью другой детали (активно только при включённой магнитной привязке или с Ctrl)
        if snap_active:
            min_t = float("inf")
            hit_pt = None
            hit_panel_name = ""
            hit_desc = ""
            for block in self.blocks:
                for p in block.panels:
                    if not getattr(p, "visible", True):
                        continue
                    if id(p) in excluded_ids:
                        continue
                    if not self._panel_within_screen_radius(p, mx, my, 4.0, mvp, vp, dpr):
                        continue
                    t_hit = self._intersect_ray_panel(origin, ray_dir, p)
                    if t_hit is not None and t_hit < min_t:
                        cand_pt = origin + t_hit * ray_dir
                        if plane is not None and not math3d.point_passes_clip_plane(
                            float(cand_pt[0]), float(cand_pt[1]), float(cand_pt[2]), plane
                        ):
                            continue
                        min_t = t_hit
                        hit_pt = cand_pt
                        hit_panel_name = str(p.name)
                        prefix = "Магнит [Ctrl]: " if is_ctrl else "Магнит: "
                        hit_desc = f"{prefix}Поверхность [{hit_panel_name}]"

            if hit_pt is not None:
                out_hit = np.asarray(hit_pt, dtype=float).copy()
                if is_ortho and ref_pt is not None and self.drag_axis_lock is None:
                    if n_ax in (0, 1, 2):
                        out_hit[int(n_ax)] = float(ref_pt[int(n_ax)])
                    else:
                        out_hit = out_hit - float(np.dot(out_hit - ref_pt, cam_fwd)) * cam_fwd
                if is_ortho and bool(getattr(self, "grid_enabled", False)) and not is_ctrl:
                    step = max(0.1, float(getattr(self, "grid_step", 50.0)))
                    return (
                        self._snap_point_to_grid(out_hit),
                        f"Сетка ({step:g} мм) • [{hit_panel_name}]",
                    )
                return out_hit, hit_desc

        return math3d.project_ray_to_drag_plane(
            origin,
            ray_dir,
            ref_pt,
            is_ortho=is_ortho,
            normal_axis=n_ax,
            camera_forward=cam_fwd,
            axis_lock=self.drag_axis_lock,
            fallback_pivot=self._focus_reference_point(),
        )
