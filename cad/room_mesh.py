"""2D/3D математика помещения, триангуляция, 3D-сетки стен/пола/потолка и проёмов."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from models.room_frame import (
    PlacedProduct,
    RoomFrame,
    RoomObstacle,
    RoomWall,
    WallOpening,
)

# Максимальный шаг разбиения сетки стены при наличии контрольных точек отклонения (мм)
DEVIATION_GRID_STEP_MM: float = 250.0
# Количество сегментов дуги открывания двери
DOOR_ARC_SEGMENTS: int = 18
# Допуск для проверки принадлежности точки полигону и коллизий (мм)
GEOM_EPS_MM: float = 1e-4

CAMERA_OCCLUSION_DOT_THRESHOLD: float = 0.08
TOP_DOWN_CAMERA_Y_THRESHOLD: float = 0.92


# ── Вспомогательная 2D/3D математика ──────────────────────────


def transform_point_y(
    lx: float,
    ly: float,
    lz: float,
    tx: float,
    ty: float,
    tz: float,
    rotation_y_deg: float,
) -> tuple[float, float, float]:
    """Переводит локальную точку изделия `(lx, ly, lz)` в мировые координаты помещения.

    Поворот выполняется вокруг вертикальной оси Y (`rotation_y_deg` в градусах):
    при `0°` локальная ось `+X` совпадает с мировой `+X`, `+Z` — с мировой `+Z`.
    """
    rad = math.radians(float(rotation_y_deg))
    c = math.cos(rad)
    s = math.sin(rad)
    wx = float(tx) + float(lx) * c + float(lz) * s
    wy = float(ty) + float(ly)
    wz = float(tz) - float(lx) * s + float(lz) * c
    return (wx, wy, wz)


def product_world_corners_xz(product: PlacedProduct) -> list[tuple[float, float]]:
    """4 угла основания габаритной рамки размещённого изделия в плоскости XZ (мм).

    Порядок: `[0: (0,0) зад-лево, 1: (W,0) зад-право, 2: (W,D) перед-право, 3: (0,D) перед-лево]`.
    """
    bf = product.bounding_frame
    bx0, bz0 = float(bf.x), float(bf.z)
    bx1, bz1 = bx0 + float(bf.width), bz0 + float(bf.depth)
    local = [(bx0, bz0), (bx1, bz0), (bx1, bz1), (bx0, bz1)]
    out: list[tuple[float, float]] = []
    for lx, lz in local:
        wx, _wy, wz = transform_point_y(lx, 0.0, lz, product.x, product.y, product.z, product.rotation_y_deg)
        out.append((wx, wz))
    return out


def product_world_corners_3d(product: PlacedProduct) -> list[tuple[float, float, float]]:
    """8 вершин габаритной рамки размещённого изделия в мировых координатах помещения."""
    bf = product.bounding_frame
    pts: list[tuple[float, float, float]] = []
    for lx, ly, lz in bf.corners():
        pts.append(transform_point_y(lx, ly, lz, product.x, product.y, product.z, product.rotation_y_deg))
    return pts


def product_world_y_range(product: PlacedProduct) -> tuple[float, float]:
    """Вертикальный интервал `[y_min, y_max]` размещённого изделия в помещении."""
    bf = product.bounding_frame
    y0 = float(product.y) + float(bf.y)
    return (y0, y0 + float(bf.height))


def obstacle_world_corners_xz(obs: RoomObstacle, *, inflate_mm: float = 0.0) -> list[tuple[float, float]]:
    """4 угла прямоугольного препятствия (с опциональным расширением на `inflate_mm`) в XZ."""
    pad = max(0.0, float(inflate_mm))
    local = [
        (-pad, -pad),
        (float(obs.width) + pad, -pad),
        (float(obs.width) + pad, float(obs.depth) + pad),
        (-pad, float(obs.depth) + pad),
    ]
    out: list[tuple[float, float]] = []
    for lx, lz in local:
        wx, _wy, wz = transform_point_y(lx, 0.0, lz, obs.x, obs.y, obs.z, obs.rotation_y_deg)
        out.append((wx, wz))
    return out


def _point_segment_dist_2d(
    px: float, pz: float, ax: float, az: float, bx: float, bz: float
) -> float:
    vx, vz = bx - ax, bz - az
    l2 = vx * vx + vz * vz
    if l2 <= 1e-12:
        return math.hypot(px - ax, pz - az)
    t = max(0.0, min(1.0, ((px - ax) * vx + (pz - az) * vz) / l2))
    qx = ax + t * vx
    qz = az + t * vz
    return math.hypot(px - qx, pz - qz)


def point_in_polygon_xz(px: float, pz: float, polygon: list[tuple[float, float]], *, tol: float = 0.5) -> bool:
    """Проверяет, лежит ли точка `(px, pz)` внутри (или в пределах `tol` от границы) полигона."""
    n = len(polygon)
    if n < 3:
        return False
    for i in range(n):
        x0, z0 = polygon[i]
        x1, z1 = polygon[(i + 1) % n]
        if _point_segment_dist_2d(px, pz, x0, z0, x1, z1) <= tol:
            return True
    inside = False
    j = n - 1
    for i in range(n):
        xi, zi = polygon[i]
        xj, zj = polygon[j]
        if ((zi > pz) != (zj > pz)) and (px < (xj - xi) * (pz - zi) / ((zj - zi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _project_poly_on_axis(poly: list[tuple[float, float]], ax: float, az: float) -> tuple[float, float]:
    vals = [p[0] * ax + p[1] * az for p in poly]
    return (min(vals), max(vals))


def convex_polygons_penetration_2d(
    poly_a: list[tuple[float, float]],
    poly_b: list[tuple[float, float]],
) -> float:
    """Глубина взаимного проникновения двух выпуклых 2D-полигонов (SAT).

    Возвращает `> 0`, если полигоны пересекаются; `<= 0` (отрицательное расстояние или 0 при касании),
    если пересечения нет.
    """
    if len(poly_a) < 3 or len(poly_b) < 3:
        return -1e9
    min_overlap = float("inf")
    for poly in (poly_a, poly_b):
        n = len(poly)
        for i in range(n):
            x0, z0 = poly[i]
            x1, z1 = poly[(i + 1) % n]
            ex, ez = x1 - x0, z1 - z0
            el = math.hypot(ex, ez)
            if el < 1e-9:
                continue
            nx, nz = -ez / el, ex / el
            a_min, a_max = _project_poly_on_axis(poly_a, nx, nz)
            b_min, b_max = _project_poly_on_axis(poly_b, nx, nz)
            overlap = min(a_max, b_max) - max(a_min, b_min)
            if overlap <= 0.0:
                return overlap
            if overlap < min_overlap:
                min_overlap = overlap
    return min_overlap if math.isfinite(min_overlap) else 0.0


def _y_overlap_mm(y_a: tuple[float, float], y_b: tuple[float, float]) -> float:
    return min(y_a[1], y_b[1]) - max(y_a[0], y_b[0])


# ── Триангуляция произвольного (в т.ч. невыпуклого) 2D-полигона ─


def _cross2(o: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _point_in_triangle_2d(
    p: tuple[float, float],
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
) -> bool:
    c1 = _cross2(a, b, p)
    c2 = _cross2(b, c, p)
    c3 = _cross2(c, a, p)
    has_neg = (c1 < -1e-6) or (c2 < -1e-6) or (c3 < -1e-6)
    has_pos = (c1 > 1e-6) or (c2 > 1e-6) or (c3 > 1e-6)
    return not (has_neg and has_pos)


def triangulate_polygon_xz(points: list[tuple[float, float]]) -> list[tuple[int, int, int]]:
    """Триангуляция простого (включая невыпуклого) полигона методом отсечения ушей (Ear Clipping)."""
    n = len(points)
    if n < 3:
        return []
    area2 = 0.0
    for i in range(n):
        x0, z0 = points[i]
        x1, z1 = points[(i + 1) % n]
        area2 += x0 * z1 - x1 * z0
    ccw = area2 > 0.0
    indices = list(range(n))
    tris: list[tuple[int, int, int]] = []
    guard = 0
    while len(indices) > 3 and guard < n * n + 10:
        guard += 1
        ear_found = False
        m = len(indices)
        for i in range(m):
            i_prev = indices[(i - 1) % m]
            i_curr = indices[i]
            i_next = indices[(i + 1) % m]
            a, b, c = points[i_prev], points[i_curr], points[i_next]
            cr = _cross2(a, b, c)
            if (ccw and cr <= 1e-6) or (not ccw and cr >= -1e-6):
                continue
            contains_other = False
            for j in indices:
                if j in (i_prev, i_curr, i_next):
                    continue
                if _point_in_triangle_2d(points[j], a, b, c):
                    contains_other = True
                    break
            if contains_other:
                continue
            tris.append((i_prev, i_curr, i_next))
            indices.pop(i)
            ear_found = True
            break
        if not ear_found:
            tris.append((indices[0], indices[1], indices[2]))
            indices.pop(1)
    if len(indices) == 3:
        tris.append((indices[0], indices[1], indices[2]))
    return tris


# ── Генерация 3D-геометрии помещения для OpenGL и 2D-плана ────


@dataclass
class SimpleMesh:
    """Лёгкая триангулированная 3D-сетка без зависимости от OpenGL/numpy."""

    vertices: list[tuple[float, float, float]] = field(default_factory=list)
    normals: list[tuple[float, float, float]] = field(default_factory=list)
    indices: list[int] = field(default_factory=list)
    edges: list[tuple[tuple[float, float, float], tuple[float, float, float]]] = field(default_factory=list)

    def add_quad(
        self,
        p0: tuple[float, float, float],
        p1: tuple[float, float, float],
        p2: tuple[float, float, float],
        p3: tuple[float, float, float],
        *,
        add_border_edges: bool = False,
    ) -> None:
        """Добавляет четырёхугольник `(p0, p1, p2, p3)` двумя треугольниками с плоской нормалью."""
        ux, uy, uz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        vx, vy, vz = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
        nx = uy * vz - uz * vy
        ny = uz * vx - ux * vz
        nz = ux * vy - uy * vx
        nl = math.sqrt(nx * nx + ny * ny + nz * nz)
        nrm = (nx / nl, ny / nl, nz / nl) if nl > 1e-9 else (0.0, 1.0, 0.0)
        base = len(self.vertices)
        self.vertices.extend([p0, p1, p2, p3])
        self.normals.extend([nrm, nrm, nrm, nrm])
        self.indices.extend([base, base + 1, base + 2, base, base + 2, base + 3])
        if add_border_edges:
            self.edges.extend([(p0, p1), (p1, p2), (p2, p3), (p3, p0)])

    def add_box(
        self,
        x0: float,
        y0: float,
        z0: float,
        w: float,
        h: float,
        d: float,
        *,
        tx: float = 0.0,
        ty: float = 0.0,
        tz: float = 0.0,
        rotation_y_deg: float = 0.0,
        add_edges: bool = True,
    ) -> None:
        """Добавляет ориентированный параллелепипед в сетку."""
        local = [
            (x0, y0, z0),
            (x0 + w, y0, z0),
            (x0 + w, y0, z0 + d),
            (x0, y0, z0 + d),
            (x0, y0 + h, z0),
            (x0 + w, y0 + h, z0),
            (x0 + w, y0 + h, z0 + d),
            (x0, y0 + h, z0 + d),
        ]
        c = [transform_point_y(px, py, pz, tx, ty, tz, rotation_y_deg) for px, py, pz in local]
        self.add_quad(c[0], c[3], c[2], c[1])  # низ
        self.add_quad(c[4], c[5], c[6], c[7])  # верх
        self.add_quad(c[0], c[1], c[5], c[4])  # зад
        self.add_quad(c[3], c[7], c[6], c[2])  # перед
        self.add_quad(c[0], c[4], c[7], c[3])  # лево
        self.add_quad(c[1], c[2], c[6], c[5])  # право
        if add_edges:
            for i, j in (
                (0, 1), (1, 2), (2, 3), (3, 0),
                (4, 5), (5, 6), (6, 7), (7, 4),
                (0, 4), (1, 5), (2, 6), (3, 7),
            ):
                self.edges.append((c[i], c[j]))


def _unique_sorted(values: list[float], tol: float = 0.5) -> list[float]:
    out: list[float] = []
    for val in sorted(values):
        if not out or abs(val - out[-1]) > tol:
            out.append(float(val))
    return out


def _opening_contains_cell(op: WallOpening, s_mid: float, y_mid: float) -> bool:
    return (
        op.offset_s_mm + 0.5 < s_mid < op.offset_s_mm + op.width_mm - 0.5
        and op.sill_height_mm + 0.5 < y_mid < op.sill_height_mm + op.height_mm - 0.5
    )


def build_wall_mesh(room: RoomFrame, wall: RoomWall) -> SimpleMesh:
    """Строит 3D-сетку стены с реальными вырезами проёмов и неровной внутренней поверхностью."""
    mesh = SimpleMesh()
    info = room.wall_geometry(wall)
    L = info.length_mm
    H = float(wall.height_mm)
    T = float(wall.thickness_mm)
    y_floor = float(room.floor_elevation_mm)
    x0, z0 = info.start_xz
    tx, tz = info.tangent_xz
    nx, nz = info.inward_normal_xz

    s_breaks = [0.0, L]
    y_breaks = [0.0, H]
    for op in wall.openings:
        s_breaks.extend([max(0.0, op.offset_s_mm), min(L, op.offset_s_mm + op.width_mm)])
        y_breaks.extend([max(0.0, op.sill_height_mm), min(H, op.sill_height_mm + op.height_mm)])

    if wall.deviation_stations:
        for st in wall.deviation_stations:
            s_breaks.append(max(0.0, min(L, st.s_mm)))
            y_breaks.append(max(0.0, min(H, st.height_mm)))
        n_s = max(2, int(math.ceil(L / DEVIATION_GRID_STEP_MM)))
        for k in range(1, n_s):
            s_breaks.append(L * k / n_s)
        n_y = max(2, int(math.ceil(H / DEVIATION_GRID_STEP_MM)))
        for k in range(1, n_y):
            y_breaks.append(H * k / n_y)

    s_grid = _unique_sorted(s_breaks)
    y_grid = _unique_sorted(y_breaks)

    def _pt_in(s: float, y_rel: float) -> tuple[float, float, float]:
        off = room.evaluate_wall_offset(wall, s, y_rel)
        return (x0 + tx * s + nx * off, y_floor + y_rel, z0 + tz * s + nz * off)

    def _pt_out(s: float, y_rel: float) -> tuple[float, float, float]:
        return (x0 + tx * s - nx * T, y_floor + y_rel, z0 + tz * s - nz * T)

    ns = len(s_grid) - 1
    ny = len(y_grid) - 1
    solid_cell: list[list[bool]] = [[True] * ny for _ in range(ns)]

    for i in range(ns):
        s_mid = 0.5 * (s_grid[i] + s_grid[i + 1])
        for j in range(ny):
            y_mid = 0.5 * (y_grid[j] + y_grid[j + 1])
            if any(_opening_contains_cell(op, s_mid, y_mid) for op in wall.openings):
                solid_cell[i][j] = False

    for i in range(ns):
        s0, s1 = s_grid[i], s_grid[i + 1]
        for j in range(ny):
            if not solid_cell[i][j]:
                continue
            y0, y1 = y_grid[j], y_grid[j + 1]
            in00, in10, in11, in01 = _pt_in(s0, y0), _pt_in(s1, y0), _pt_in(s1, y1), _pt_in(s0, y1)
            out00, out10, out11, out01 = _pt_out(s0, y0), _pt_out(s1, y0), _pt_out(s1, y1), _pt_out(s0, y1)

            mesh.add_quad(in00, in10, in11, in01)
            mesh.add_quad(out00, out01, out11, out10)

            if i == 0 or not solid_cell[i - 1][j]:
                mesh.add_quad(out00, in00, in01, out01, add_border_edges=True)
            if i == ns - 1 or not solid_cell[i + 1][j]:
                mesh.add_quad(in10, out10, out11, in11, add_border_edges=True)
            if j == 0 or not solid_cell[i][j - 1]:
                mesh.add_quad(out00, out10, in10, in00, add_border_edges=True)
            if j == ny - 1 or not solid_cell[i][j + 1]:
                mesh.add_quad(in01, in11, out11, out01, add_border_edges=True)

    if wall.deviation_stations:
        for j in (0, ny):
            yr = y_grid[j]
            for i in range(ns):
                mesh.edges.append((_pt_in(s_grid[i], yr), _pt_in(s_grid[i + 1], yr)))
        for i in (0, ns):
            sr = s_grid[i]
            for j in range(ny):
                mesh.edges.append((_pt_in(sr, y_grid[j]), _pt_in(sr, y_grid[j + 1])))
        for st in wall.deviation_stations:
            for i in range(ns):
                mesh.edges.append((_pt_in(s_grid[i], st.height_mm), _pt_in(s_grid[i + 1], st.height_mm)))
    return mesh


def build_floor_ceiling_meshes(room: RoomFrame) -> tuple[SimpleMesh, SimpleMesh]:
    """Строит 3D-сетки пола и потолка по произвольному замкнутому контуру помещения."""
    floor_mesh = SimpleMesh()
    ceil_mesh = SimpleMesh()
    pts = room.ordered_polygon_xz()
    if len(pts) < 3:
        return floor_mesh, ceil_mesh
    tris = triangulate_polygon_xz(pts)
    y_floor = float(room.floor_elevation_mm)
    y_ceil = y_floor + float(room.ceiling_height_mm)

    for px, pz in pts:
        floor_mesh.vertices.append((px, y_floor, pz))
        floor_mesh.normals.append((0.0, 1.0, 0.0))
        ceil_mesh.vertices.append((px, y_ceil, pz))
        ceil_mesh.normals.append((0.0, -1.0, 0.0))

    for i0, i1, i2 in tris:
        floor_mesh.indices.extend([i0, i1, i2])
        ceil_mesh.indices.extend([i0, i2, i1])

    n = len(pts)
    for i in range(n):
        a = pts[i]
        b = pts[(i + 1) % n]
        floor_mesh.edges.append(((a[0], y_floor, a[1]), (b[0], y_floor, b[1])))
        ceil_mesh.edges.append(((a[0], y_ceil, a[1]), (b[0], y_ceil, b[1])))
    return floor_mesh, ceil_mesh


def room_display_style(
    display_mode: str,
    *,
    wireframe_only: bool = False,
) -> str:
    """Возвращает канонический режим отрисовки стен помещения: ``wireframe`` | ``xray`` | ``drawing`` | ``solid``."""
    mode = str(display_mode or "solid").strip().lower()
    if mode == "wireframe" or wireframe_only:
        return "wireframe"
    if mode == "xray":
        return "xray"
    if mode == "drawing":
        return "drawing"
    return "solid"


def compute_room_wall_alpha(
    display_mode: str,
    *,
    wireframe_only: bool = False,
    walls_translucent: bool = False,
    custom_alpha: float = 0.38,
) -> float:
    """Возвращает прозрачность заливки стен для режима отображения."""
    style = room_display_style(display_mode, wireframe_only=wireframe_only)
    if style in ("wireframe", "xray"):
        return 0.0
    if walls_translucent:
        return max(0.05, min(1.0, float(custom_alpha)))
    return 1.0


def is_wall_occluding_camera(
    room: RoomFrame,
    wall: RoomWall,
    camera_forward_xyz: tuple[float, float, float],
    *,
    view_mode: str = "3d",
    dot_threshold: float = CAMERA_OCCLUSION_DOT_THRESHOLD,
) -> bool:
    """True, если стена находится перед камерой и заслоняет обзор внутрь помещения."""
    if str(view_mode or "3d").strip().lower() == "2d":
        return False
    fx, fy, fz = float(camera_forward_xyz[0]), float(camera_forward_xyz[1]), float(camera_forward_xyz[2])
    if abs(fy) > TOP_DOWN_CAMERA_Y_THRESHOLD:
        return False
    fl = math.hypot(fx, fz)
    if fl < 1e-6:
        return False
    vx, vz = fx / fl, fz / fl
    info = room.wall_geometry(wall)
    inx, inz = info.inward_normal_xz
    return (vx * inx + vz * inz) > float(dot_threshold)


def door_swing_geometry_xz(
    room: RoomFrame,
    wall: RoomWall,
    opening: WallOpening,
) -> dict[str, Any]:
    """Вычисляет геометрию открывания двери в 2D-плане XZ: петля, полотно, дуга и сектор."""
    info = room.wall_geometry(wall)
    x0, z0 = info.start_xz
    tx, tz = info.tangent_xz
    nx, nz = info.inward_normal_xz
    s0 = float(opening.offset_s_mm)
    w = float(opening.width_mm)
    s1 = s0 + w

    is_in = opening.swing_dir.startswith("in")
    is_left = opening.swing_dir.endswith("left")
    swing_n = (nx, nz) if is_in else (-nx, -nz)
    plane_shift = 0.0 if is_in else -float(wall.thickness_mm)

    hinge_s = s0 if is_left else s1
    tip_s = s1 if is_left else s0
    hx = x0 + tx * hinge_s + nx * plane_shift
    hz = z0 + tz * hinge_s + nz * plane_shift
    cx = x0 + tx * tip_s + nx * plane_shift
    cz = z0 + tz * tip_s + nz * plane_shift

    ux = (cx - hx) / max(w, 1e-6)
    uz = (cz - hz) / max(w, 1e-6)
    ang_rad = math.radians(max(0.0, min(180.0, float(opening.swing_angle_deg))))

    arc_pts: list[tuple[float, float]] = []
    steps = max(4, DOOR_ARC_SEGMENTS)
    for k in range(steps + 1):
        theta = ang_rad * (k / steps)
        px = hx + w * (math.cos(theta) * ux + math.sin(theta) * swing_n[0])
        pz = hz + w * (math.cos(theta) * uz + math.sin(theta) * swing_n[1])
        arc_pts.append((px, pz))

    sector_poly = [(hx, hz)] + arc_pts
    return {
        "hinge_xz": (hx, hz),
        "closed_tip_xz": (cx, cz),
        "open_tip_xz": arc_pts[-1],
        "arc_points_xz": arc_pts,
        "sector_polygon_xz": sector_poly,
    }


def opening_zone_polygon_xz(
    room: RoomFrame,
    wall: RoomWall,
    opening: WallOpening,
    *,
    clearance_inward_mm: float = 20.0,
) -> list[tuple[float, float]]:
    """Прямоугольник проёма в плане XZ (включая небольшую монтажную зону перед проёмом)."""
    info = room.wall_geometry(wall)
    x0, z0 = info.start_xz
    tx, tz = info.tangent_xz
    nx, nz = info.inward_normal_xz
    s0 = float(opening.offset_s_mm)
    s1 = s0 + float(opening.width_mm)
    out_d = -float(wall.thickness_mm)
    in_d = max(0.0, float(clearance_inward_mm))
    return [
        (x0 + tx * s0 + nx * out_d, z0 + tz * s0 + nz * out_d),
        (x0 + tx * s1 + nx * out_d, z0 + tz * s1 + nz * out_d),
        (x0 + tx * s1 + nx * in_d, z0 + tz * s1 + nz * in_d),
        (x0 + tx * s0 + nx * in_d, z0 + tz * s0 + nz * in_d),
    ]


def build_opening_visual_edges(
    room: RoomFrame,
    wall: RoomWall,
    opening: WallOpening,
) -> tuple[list[tuple[tuple[float, float, float], tuple[float, float, float]]], SimpleMesh]:
    """Строит 3D-рёбра (рама, подоконник, дуга двери) и вспомогательную сетку проёма."""
    edges: list[tuple[tuple[float, float, float], tuple[float, float, float]]] = []
    mesh = SimpleMesh()
    info = room.wall_geometry(wall)
    x0, z0 = info.start_xz
    tx, tz = info.tangent_xz
    nx, nz = info.inward_normal_xz
    y_floor = float(room.floor_elevation_mm)
    s0 = float(opening.offset_s_mm)
    s1 = s0 + float(opening.width_mm)
    y0 = y_floor + float(opening.sill_height_mm)
    y1 = y0 + float(opening.height_mm)
    T = float(wall.thickness_mm)

    def _p(s: float, y: float, n_shift: float) -> tuple[float, float, float]:
        return (x0 + tx * s + nx * n_shift, y, z0 + tz * s + nz * n_shift)

    for sh in (0.0, -T):
        a, b, c, d = _p(s0, y0, sh), _p(s1, y0, sh), _p(s1, y1, sh), _p(s0, y1, sh)
        edges.extend([(a, b), (b, c), (c, d), (d, a)])

    if opening.kind == "window":
        sd = max(10.0, float(opening.sill_depth_mm))
        sill_thick = 28.0
        p00 = _p(s0 - 20.0, y0 - sill_thick, -T)
        p10 = _p(s1 + 20.0, y0 - sill_thick, -T)
        p11 = _p(s1 + 20.0, y0 - sill_thick, sd)
        p01 = _p(s0 - 20.0, y0 - sill_thick, sd)
        q00 = _p(s0 - 20.0, y0, -T)
        q10 = _p(s1 + 20.0, y0, -T)
        q11 = _p(s1 + 20.0, y0, sd)
        q01 = _p(s0 - 20.0, y0, sd)
        mesh.add_quad(q00, q10, q11, q01, add_border_edges=True)
        mesh.add_quad(p01, p11, q11, q01, add_border_edges=True)
        mesh.add_quad(p00, p01, q01, q00)
        mesh.add_quad(p10, q10, q11, p11)
        sm = 0.5 * (s0 + s1)
        edges.append((_p(sm, y0, -0.5 * T), _p(sm, y1, -0.5 * T)))
    elif opening.kind == "door":
        sw = door_swing_geometry_xz(room, wall, opening)
        arc = sw["arc_points_xz"]
        hx, hz = sw["hinge_xz"]
        ox, oz = sw["open_tip_xz"]
        ya = y0 + 3.0
        for i in range(len(arc) - 1):
            edges.append(((arc[i][0], ya, arc[i][1]), (arc[i + 1][0], ya, arc[i + 1][1])))
        h0, h1 = (hx, y0, hz), (hx, y1, hz)
        o0, o1 = (ox, y0, oz), (ox, y1, oz)
        edges.extend([(h0, o0), (o0, o1), (o1, h1), (h1, h0)])
        mesh.add_quad(h0, o0, o1, h1)

    return edges, mesh
