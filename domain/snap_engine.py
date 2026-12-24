"""Движок привязок (Snap Engine) и плоский кэш геометрии сцены.

Слой ``domain/``: не обращается к B-Rep OpenCASCADE в горячем цикле,
не зависит от Qt и OpenGL. Использует ``cad.math3d`` и ``cad.guide_math``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import IntEnum
from typing import Any, Callable, Sequence

from cad import math3d
from cad.guide_math import (
    intersect_line_segment_2d,
    intersect_lines_2d,
    point_to_segment_distance_2d,
    project_point_to_line_2d,
    snap_round,
    snap_round_vec2,
    snap_round_vec3,
)
from domain.guides import GuideManager
from models.guide import WorkPlane

DEFAULT_SNAP_RADIUS_PX: float = 14.0
HYSTERESIS_CURSOR_MOVE_PX: float = 2.0
HYSTERESIS_BONUS: float = 5.0
COPLANAR_TOL_MM: float = 1.0

# 12 рёбер параллелепипеда в порядке ``Panel.world_corners()`` / ``BoundingFrame.corners()``
_BOX_EDGE_PAIRS: tuple[tuple[int, int], ...] = (
    (0, 1), (1, 2), (2, 3), (3, 0),
    (4, 5), (5, 6), (6, 7), (7, 4),
    (0, 4), (1, 5), (2, 6), (3, 7),
)


class SnapType(IntEnum):
    """Типы привязок и их базовые приоритеты."""

    GRID = 20
    GUIDE_EDGE = 50
    PERPENDICULAR = 70
    MIDPOINT = 80
    VERTEX = 90
    INTERSECTION = 100


@dataclass(frozen=True, slots=True)
class SnapResult:
    """Итог привязки курсора в мировых, локальных и экранных координатах."""

    snap_type: SnapType
    world_pos: tuple[float, float, float]
    plane_uv: tuple[float, float]
    screen_pos: tuple[float, float]
    target_id: str
    label: str = ""
    score: float = 0.0


def _panel_world_corners(panel: Any) -> list[tuple[float, float, float]]:
    if hasattr(panel, "world_corners") and callable(panel.world_corners):
        return [
            (float(c[0]), float(c[1]), float(c[2]))
            for c in panel.world_corners()
        ]
    x0, y0, z0 = float(panel.x), float(panel.y), float(panel.z)
    x1, y1, z1 = x0 + float(panel.width), y0 + float(panel.height), z0 + float(panel.depth)
    return [
        (x0, y0, z0),
        (x1, y0, z0),
        (x1, y1, z0),
        (x0, y1, z0),
        (x0, y0, z1),
        (x1, y0, z1),
        (x1, y1, z1),
        (x0, y1, z1),
    ]


def _panel_token(panel: Any) -> tuple:
    return (
        str(getattr(panel, "uid", "") or id(panel)),
        round(float(panel.x), 4),
        round(float(panel.y), 4),
        round(float(panel.z), 4),
        round(float(panel.width), 4),
        round(float(panel.height), 4),
        round(float(panel.depth), 4),
        round(float(getattr(panel, "rx", 0.0) or 0.0), 4),
        round(float(getattr(panel, "ry", 0.0) or 0.0), 4),
        round(float(getattr(panel, "rz", 0.0) or 0.0), 4),
        bool(getattr(panel, "visible", True)),
    )


def _bf_token(bf: Any) -> tuple | None:
    if bf is None or not getattr(bf, "visible", True):
        return None
    return (
        round(float(bf.x), 4),
        round(float(bf.y), 4),
        round(float(bf.z), 4),
        round(float(bf.width), 4),
        round(float(bf.height), 4),
        round(float(bf.depth), 4),
        True,
    )


class SceneSnapCache:
    """Плоский кэш вершин, середин рёбер и отрезков рёбер сцены в мировых координатах."""

    def __init__(self) -> None:
        self.vertices: list[tuple[tuple[float, float, float], str, str]] = []
        self.midpoints: list[tuple[tuple[float, float, float], str, str]] = []
        self.edges: list[tuple[tuple[float, float, float], tuple[float, float, float], str, str]] = []
        self._cache_token: tuple | None = None

    def invalidate(self) -> None:
        """Сбрасывает кэш для гарантированного пересчёта на следующем запросе."""
        self._cache_token = None

    def sync(
        self,
        blocks: Sequence[Any],
        *,
        bounding_frame: Any = None,
        section_plane: tuple[float, float, float, float] | None = None,
    ) -> None:
        """Актуализирует кэш по сигнатуре панелей, рамки и плоскости сечения."""
        panel_tokens: list[tuple] = []
        panels: list[Any] = []
        for blk in blocks or ():
            for p in getattr(blk, "panels", None) or ():
                if not getattr(p, "visible", True):
                    continue
                panels.append(p)
                panel_tokens.append(_panel_token(p))
        sec_tok = (
            tuple(round(float(v), 4) for v in section_plane)
            if section_plane is not None
            else None
        )
        token = (tuple(panel_tokens), _bf_token(bounding_frame), sec_tok)
        if token == self._cache_token:
            return

        verts: list[tuple[tuple[float, float, float], str, str]] = []
        mids: list[tuple[tuple[float, float, float], str, str]] = []
        edges: list[tuple[tuple[float, float, float], tuple[float, float, float], str, str]] = []

        def _passes_clip(pt: tuple[float, float, float]) -> bool:
            if section_plane is None:
                return True
            return math3d.point_passes_clip_plane(pt[0], pt[1], pt[2], section_plane)

        for p in panels:
            pid = str(getattr(p, "uid", "") or id(p))
            pname = str(getattr(p, "name", "") or "Панель")
            corners = _panel_world_corners(p)
            for idx, c in enumerate(corners):
                if _passes_clip(c):
                    verts.append((c, f"panel_v:{pid}:{idx}", f"{pname}: Угол"))
            for e_idx, (i0, i1) in enumerate(_BOX_EDGE_PAIRS):
                a = corners[i0]
                b = corners[i1]
                if not (_passes_clip(a) or _passes_clip(b)):
                    continue
                edges.append((a, b, f"panel_e:{pid}:{e_idx}", f"{pname}: Ребро"))
                mid = (
                    0.5 * (a[0] + b[0]),
                    0.5 * (a[1] + b[1]),
                    0.5 * (a[2] + b[2]),
                )
                if _passes_clip(mid):
                    mids.append((mid, f"panel_m:{pid}:{e_idx}", f"{pname}: Середина ребра"))

        if bounding_frame is not None and getattr(bounding_frame, "visible", True):
            bf_corners = [
                (float(c[0]), float(c[1]), float(c[2]))
                for c in bounding_frame.corners()
            ]
            for idx, c in enumerate(bf_corners):
                if _passes_clip(c):
                    verts.append((c, f"bf_v:{idx}", "Рамка: Угол"))
            for e_idx, (a, b) in enumerate(bounding_frame.edge_segments()):
                pa = (float(a[0]), float(a[1]), float(a[2]))
                pb = (float(b[0]), float(b[1]), float(b[2]))
                if not (_passes_clip(pa) or _passes_clip(pb)):
                    continue
                edges.append((pa, pb, f"bf_e:{e_idx}", "Рамка: Ребро"))
                mid = (
                    0.5 * (pa[0] + pb[0]),
                    0.5 * (pa[1] + pb[1]),
                    0.5 * (pa[2] + pb[2]),
                )
                if _passes_clip(mid):
                    mids.append((mid, f"bf_m:{e_idx}", "Рамка: Середина ребра"))

        self.vertices = verts
        self.midpoints = mids
        self.edges = edges
        self._cache_token = token

    def edges_on_plane_2d(
        self,
        plane: WorkPlane,
        *,
        project_all: bool = True,
        tol_mm: float = COPLANAR_TOL_MM,
    ) -> list[tuple[tuple[float, float], tuple[float, float], str, str]]:
        """Возвращает отрезки рёбер в локальных координатах ``(u, v)`` рабочей плоскости."""
        out: list[tuple[tuple[float, float], tuple[float, float], str, str]] = []
        seen: set[tuple[tuple[float, float], tuple[float, float]]] = set()
        for a, b, eid, label in self.edges:
            if not project_all:
                if (
                    abs(plane.signed_distance(a[0], a[1], a[2])) > tol_mm
                    or abs(plane.signed_distance(b[0], b[1], b[2])) > tol_mm
                ):
                    continue
            ua, va = plane.world_to_local(a[0], a[1], a[2])
            ub, vb = plane.world_to_local(b[0], b[1], b[2])
            if math.hypot(ub - ua, vb - va) < 1e-4:
                continue
            p0 = (round(ua, 4), round(va, 4))
            p1 = (round(ub, 4), round(vb, 4))
            key = (p0, p1) if p0 <= p1 else (p1, p0)
            if key in seen:
                continue
            seen.add(key)
            out.append(((ua, va), (ub, vb), eid, label))
        return out


ProjectFn = Callable[[tuple[float, float, float]], tuple[float, float, float] | None]


def _build_screen_projector(camera: Any) -> ProjectFn:
    """Создаёт функцию проекции ``world_xyz -> (sx, sy, depth)`` из камеры или кортежа матриц."""
    if callable(camera):
        return camera

    if hasattr(camera, "project") and callable(camera.project):
        def _obj_proj(pt: tuple[float, float, float]) -> tuple[float, float, float] | None:
            res = camera.project(pt)
            if res is None:
                return None
            return (float(res[0]), float(res[1]), float(res[2]) if len(res) > 2 else 0.5)
        return _obj_proj

    # Ожидается кортеж (mvp, vp_size, dpr) из Viewport3D
    mvp, vp, dpr = camera
    dpr_f = max(1e-6, float(dpr))

    def _mvp_proj(pt: tuple[float, float, float]) -> tuple[float, float, float] | None:
        wx, wy, wz = math3d.project(pt[0], pt[1], pt[2], mvp, vp)
        if wz < 0.0 or wz > 1.0:
            return None
        sx = wx / dpr_f
        sy = (vp[3] - wy) / dpr_f
        return (sx, sy, wz)

    return _mvp_proj


class SnapEngine:
    """Приоритизирующий движок привязок в screen-space с гистерезисом."""

    def __init__(self) -> None:
        self.last_snap_id: str | None = None
        self.last_cursor_pos: tuple[float, float] | None = None

    def reset_hysteresis(self) -> None:
        """Сбрасывает историю последнего захвата при смене инструмента/режима."""
        self.last_snap_id = None
        self.last_cursor_pos = None

    def resolve(
        self,
        cursor_screen_pos: tuple[float, float],
        active_plane: WorkPlane,
        camera: Any,
        *,
        guide_manager: GuideManager | None = None,
        snap_cache: SceneSnapCache | None = None,
        snap_radius_px: float = DEFAULT_SNAP_RADIUS_PX,
        grid_enabled: bool = False,
        grid_step_mm: float = 50.0,
        ref_uv: tuple[float, float] | None = None,
        cursor_world_on_plane: tuple[float, float, float] | None = None,
        project_edges_in_2d: bool = True,
        disable_snaps: bool = False,
    ) -> SnapResult | None:
        """Возвращает лучшую привязку в радиусе ``snap_radius_px`` или ``GRID`` / ``None``."""
        cx, cy = float(cursor_screen_pos[0]), float(cursor_screen_pos[1])
        radius = max(1.0, float(snap_radius_px))
        projector = _build_screen_projector(camera)

        if disable_snaps:
            self.last_snap_id = None
            self.last_cursor_pos = (cx, cy)
            if cursor_world_on_plane is None:
                return None
            wpos = snap_round_vec3(cursor_world_on_plane)
            uv = snap_round_vec2(active_plane.world_to_local(wpos[0], wpos[1], wpos[2]))
            return SnapResult(
                snap_type=SnapType.GRID,
                world_pos=wpos,
                plane_uv=uv,
                screen_pos=(cx, cy),
                target_id="free",
                label="Свободно [Shift]",
                score=0.0,
            )

        hysteresis_active = (
            self.last_snap_id is not None
            and self.last_cursor_pos is not None
            and math.hypot(cx - self.last_cursor_pos[0], cy - self.last_cursor_pos[1])
            <= HYSTERESIS_CURSOR_MOVE_PX
        )

        # (snap_type, world_pos, plane_uv, target_id, label)
        candidates: list[tuple[SnapType, tuple[float, float, float], tuple[float, float], str, str]] = []

        if snap_cache is not None:
            for wpt, vid, label in snap_cache.vertices:
                uv = active_plane.world_to_local(wpt[0], wpt[1], wpt[2])
                candidates.append((SnapType.VERTEX, wpt, uv, vid, label))
            for wpt, mid_id, label in snap_cache.midpoints:
                uv = active_plane.world_to_local(wpt[0], wpt[1], wpt[2])
                candidates.append((SnapType.MIDPOINT, wpt, uv, mid_id, label))

        guides = (
            guide_manager.guides_for_plane(active_plane.plane_id, only_visible=True)
            if guide_manager is not None
            else []
        )

        # Пересечения направляющих между собой
        for i in range(len(guides)):
            g1 = guides[i]
            for j in range(i + 1, len(guides)):
                g2 = guides[j]
                ipt = intersect_lines_2d(g1.origin, g1.direction, g2.origin, g2.direction)
                if ipt is None:
                    continue
                wpt = active_plane.local_to_world(ipt[0], ipt[1])
                pair_id = f"x_gg:{min(g1.id, g2.id)}:{max(g1.id, g2.id)}"
                candidates.append(
                    (SnapType.INTERSECTION, wpt, ipt, pair_id, "Пересечение направляющих")
                )

        # Пересечения направляющих с рёбрами деталей (и рамки) на активной плоскости
        plane_edges = (
            snap_cache.edges_on_plane_2d(active_plane, project_all=project_edges_in_2d)
            if snap_cache is not None
            else []
        )
        if guides and plane_edges:
            for g in guides:
                for seg_a, seg_b, eid, _elabel in plane_edges:
                    ipt = intersect_line_segment_2d(g.origin, g.direction, seg_a, seg_b)
                    if ipt is None:
                        continue
                    wpt = active_plane.local_to_world(ipt[0], ipt[1])
                    candidates.append(
                        (
                            SnapType.INTERSECTION,
                            wpt,
                            ipt,
                            f"x_ge:{g.id}:{eid}",
                            "Пересечение линии и ребра",
                        )
                    )

        # Перпендикуляр от опорной точки ref_uv к направляющей или ребру
        if ref_uv is not None:
            for g in guides:
                ppt = project_point_to_line_2d(ref_uv, g.origin, g.direction)
                wpt = active_plane.local_to_world(ppt[0], ppt[1])
                candidates.append(
                    (SnapType.PERPENDICULAR, wpt, ppt, f"perp_g:{g.id}", "Перпендикуляр к линии")
                )
            for seg_a, seg_b, eid, _elabel in plane_edges:
                s_dx = seg_b[0] - seg_a[0]
                s_dy = seg_b[1] - seg_a[1]
                ln = math.hypot(s_dx, s_dy)
                if ln < 1e-6:
                    continue
                t_val = ((ref_uv[0] - seg_a[0]) * s_dx + (ref_uv[1] - seg_a[1]) * s_dy) / (ln * ln)
                if 0.0 <= t_val <= 1.0:
                    ppt = (seg_a[0] + t_val * s_dx, seg_a[1] + t_val * s_dy)
                    wpt = active_plane.local_to_world(ppt[0], ppt[1])
                    candidates.append(
                        (SnapType.PERPENDICULAR, wpt, ppt, f"perp_e:{eid}", "Перпендикуляр к ребру")
                    )

        # Привязка к самой направляющей (GUIDE_EDGE) — проекция курсора на линию
        if guides and cursor_world_on_plane is not None:
            cur_uv = active_plane.world_to_local(
                cursor_world_on_plane[0],
                cursor_world_on_plane[1],
                cursor_world_on_plane[2],
            )
            for g in guides:
                lpt = project_point_to_line_2d(cur_uv, g.origin, g.direction)
                wpt = active_plane.local_to_world(lpt[0], lpt[1])
                candidates.append(
                    (SnapType.GUIDE_EDGE, wpt, lpt, f"guide:{g.id}", "Направляющая")
                )

        best_result: SnapResult | None = None
        best_score = float("-inf")

        for stype, wpt, uv, tid, label in candidates:
            proj = projector(wpt)
            if proj is None:
                continue
            sx, sy, wz = float(proj[0]), float(proj[1]), float(proj[2])
            if wz < 0.0 or wz > 1.0:
                continue
            d_px = math.hypot(sx - cx, sy - cy)
            if d_px > radius:
                continue
            hyst = HYSTERESIS_BONUS if (hysteresis_active and tid == self.last_snap_id) else 0.0
            score = float(int(stype)) + hyst - 10.0 * (d_px / radius) - 1e-3 * wz
            if score > best_score:
                best_score = score
                best_result = SnapResult(
                    snap_type=stype,
                    world_pos=snap_round_vec3(wpt),
                    plane_uv=snap_round_vec2(uv),
                    screen_pos=(round(sx, 2), round(sy, 2)),
                    target_id=tid,
                    label=label,
                    score=score,
                )

        if best_result is not None:
            if best_result.target_id != self.last_snap_id:
                self.last_snap_id = best_result.target_id
                self.last_cursor_pos = (cx, cy)
            return best_result

        self.last_snap_id = None
        self.last_cursor_pos = (cx, cy)

        if grid_enabled and cursor_world_on_plane is not None:
            step = max(0.1, float(grid_step_mm))
            cu, cv = active_plane.world_to_local(
                cursor_world_on_plane[0],
                cursor_world_on_plane[1],
                cursor_world_on_plane[2],
            )
            gu = snap_round(round(cu / step) * step)
            gv = snap_round(round(cv / step) * step)
            gw = snap_round_vec3(active_plane.local_to_world(gu, gv))
            g_proj = projector(gw)
            g_scr = (
                (round(float(g_proj[0]), 2), round(float(g_proj[1]), 2))
                if g_proj is not None
                else (cx, cy)
            )
            return SnapResult(
                snap_type=SnapType.GRID,
                world_pos=gw,
                plane_uv=(gu, gv),
                screen_pos=g_scr,
                target_id=f"grid:{gu:g}:{gv:g}",
                label=f"Сетка ({step:g} мм)",
                score=float(int(SnapType.GRID)),
            )

        return None

    @staticmethod
    def pick_nearest_edge_2d(
        cursor_uv: tuple[float, float],
        active_plane: WorkPlane,
        *,
        guide_manager: GuideManager | None = None,
        snap_cache: SceneSnapCache | None = None,
        max_dist_mm: float = 25.0,
        project_edges_in_2d: bool = True,
    ) -> tuple[tuple[float, float], tuple[float, float], str, str] | None:
        """Находит ближайшую направляющую или ребро панели на ``active_plane`` для ``DRAG_PARALLEL``.

        Возвращает ``(origin_uv, dir_uv, source_id, description)`` или ``None``.
        """
        best: tuple[tuple[float, float], tuple[float, float], str, str] | None = None
        best_dist = float(max_dist_mm)

        if guide_manager is not None:
            for g in guide_manager.guides_for_plane(active_plane.plane_id, only_visible=True):
                proj = project_point_to_line_2d(cursor_uv, g.origin, g.direction)
                dist = math.hypot(cursor_uv[0] - proj[0], cursor_uv[1] - proj[1])
                if dist < best_dist:
                    best_dist = dist
                    best = (g.origin, g.direction, g.id, "Направляющая")

        if snap_cache is not None:
            for seg_a, seg_b, eid, elabel in snap_cache.edges_on_plane_2d(
                active_plane, project_all=project_edges_in_2d
            ):
                dist, _closest = point_to_segment_distance_2d(cursor_uv, seg_a, seg_b)
                if dist < best_dist:
                    du = seg_b[0] - seg_a[0]
                    dv = seg_b[1] - seg_a[1]
                    ln = math.hypot(du, dv)
                    if ln > 1e-6:
                        best_dist = dist
                        best = (seg_a, (du / ln, dv / ln), eid, elabel)

        return best

    @staticmethod
    def pick_nearest_edge_screen(
        cursor_screen_pos: tuple[float, float],
        active_plane: WorkPlane,
        camera: Any,
        *,
        guide_manager: GuideManager | None = None,
        snap_cache: SceneSnapCache | None = None,
        cursor_world_on_plane: tuple[float, float, float] | None = None,
        max_dist_px: float = DEFAULT_SNAP_RADIUS_PX,
        project_edges_in_2d: bool = True,
    ) -> tuple[tuple[float, float], tuple[float, float], str, str] | None:
        """Находит ближайшую к курсору (в пикселях) направляющую или ребро панели на ``active_plane``."""
        cx, cy = float(cursor_screen_pos[0]), float(cursor_screen_pos[1])
        projector = _build_screen_projector(camera)
        best: tuple[tuple[float, float], tuple[float, float], str, str] | None = None
        best_px = float(max_dist_px)

        if guide_manager is not None and cursor_world_on_plane is not None:
            cur_uv = active_plane.world_to_local(
                cursor_world_on_plane[0],
                cursor_world_on_plane[1],
                cursor_world_on_plane[2],
            )
            for g in guide_manager.guides_for_plane(active_plane.plane_id, only_visible=True):
                lpt = project_point_to_line_2d(cur_uv, g.origin, g.direction)
                proj = projector(active_plane.local_to_world(lpt[0], lpt[1]))
                if proj is None or proj[2] < 0.0 or proj[2] > 1.0:
                    continue
                d_px = math.hypot(float(proj[0]) - cx, float(proj[1]) - cy)
                if d_px < best_px:
                    best_px = d_px
                    best = (g.origin, g.direction, g.id, "Направляющая")

        if snap_cache is not None:
            for seg_a, seg_b, eid, elabel in snap_cache.edges_on_plane_2d(
                active_plane, project_all=project_edges_in_2d
            ):
                pa = projector(active_plane.local_to_world(seg_a[0], seg_a[1]))
                pb = projector(active_plane.local_to_world(seg_b[0], seg_b[1]))
                if pa is None or pb is None:
                    continue
                if pa[2] < 0.0 or pa[2] > 1.0 or pb[2] < 0.0 or pb[2] > 1.0:
                    continue
                d_px, _closest = point_to_segment_distance_2d(
                    (cx, cy), (float(pa[0]), float(pa[1])), (float(pb[0]), float(pb[1]))
                )
                if d_px < best_px:
                    du = seg_b[0] - seg_a[0]
                    dv = seg_b[1] - seg_a[1]
                    ln = math.hypot(du, dv)
                    if ln > 1e-6:
                        best_px = d_px
                        best = (seg_a, (du / ln, dv / ln), eid, elabel)

        return best
