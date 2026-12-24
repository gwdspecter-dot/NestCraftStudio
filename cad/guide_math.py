"""Чистая геометрия направляющих (float64) и санитайзер координат.

Слой ``cad/``: зависит только от stdlib и ``models``. Без Qt, OpenGL и B-Rep.
"""

from __future__ import annotations

import math

from models.guide import WorkPlane

SNAP_ROUND_STEP_MM: float = 0.01
LINE_PARALLEL_EPS: float = 1e-9
ANGLE_SNAP_TOL_DEG: float = 0.5
STANDARD_SNAP_ANGLES_DEG: tuple[float, ...] = (
    -180.0,
    -135.0,
    -90.0,
    -45.0,
    0.0,
    45.0,
    90.0,
    135.0,
    180.0,
)


def snap_round(value: float, step: float = SNAP_ROUND_STEP_MM) -> float:
    """Округляет координату/размер (мм) к шагу ``step`` и устраняет ``-0.0`` и float-хвосты."""
    val = float(value)
    if not math.isfinite(val):
        return 0.0
    s = float(step)
    if s <= 0.0:
        s = SNAP_ROUND_STEP_MM
    rounded = round(val / s) * s
    if abs(rounded) < 1e-9:
        return 0.0
    return round(rounded, 4)


def snap_round_vec2(
    pt: tuple[float, float],
    step: float = SNAP_ROUND_STEP_MM,
) -> tuple[float, float]:
    """Прогоняет 2D-точку через ``snap_round``."""
    return (snap_round(pt[0], step=step), snap_round(pt[1], step=step))


def snap_round_vec3(
    pt: tuple[float, float, float],
    step: float = SNAP_ROUND_STEP_MM,
) -> tuple[float, float, float]:
    """Прогоняет 3D-точку через ``snap_round``."""
    return (
        snap_round(pt[0], step=step),
        snap_round(pt[1], step=step),
        snap_round(pt[2], step=step),
    )


def normalize_dir_2d(du: float, dv: float) -> tuple[float, float]:
    """Возвращает единичный 2D-вектор направления."""
    x = float(du)
    y = float(dv)
    ln = math.hypot(x, y)
    if ln < 1e-12:
        return (1.0, 0.0)
    nx = x / ln
    ny = y / ln
    if abs(nx) < 1e-12:
        nx = 0.0
    if abs(ny) < 1e-12:
        ny = 0.0
    return (nx, ny)


def quantize_angle_deg(angle_deg: float, tol_deg: float = ANGLE_SNAP_TOL_DEG) -> float:
    """Притягивает угол (градусы) к ближайшему из 0/45/90/135/180 в допуске ``±tol_deg``."""
    a = ((float(angle_deg) + 180.0) % 360.0) - 180.0
    best = a
    best_diff = float(tol_deg) + 1e-9
    for target in STANDARD_SNAP_ANGLES_DEG:
        diff = abs(a - target)
        if diff <= tol_deg and diff < best_diff:
            best_diff = diff
            best = target
    if abs(best + 180.0) < 1e-9:
        best = 180.0
    return 0.0 if abs(best) < 1e-9 else best


def quantize_direction_2d(
    du: float,
    dv: float,
    tol_deg: float = ANGLE_SNAP_TOL_DEG,
) -> tuple[float, float]:
    """Квантует 2D-направление к 0/45/90/135/180 градусам в допуске ``±tol_deg``."""
    nx, ny = normalize_dir_2d(du, dv)
    raw_deg = math.degrees(math.atan2(ny, nx))
    q_deg = quantize_angle_deg(raw_deg, tol_deg=tol_deg)
    rad = math.radians(q_deg)
    return normalize_dir_2d(math.cos(rad), math.sin(rad))


def intersect_lines_2d(
    o1: tuple[float, float],
    d1: tuple[float, float],
    o2: tuple[float, float],
    d2: tuple[float, float],
) -> tuple[float, float] | None:
    """Пересечение двух бесконечных прямых ``o1 + t*d1`` и ``o2 + s*d2`` на плоскости.

    Если ``|d1 × d2| < 1e-9``, возвращает ``None`` (прямые параллельны или совпадают).
    """
    d1x, d1y = normalize_dir_2d(d1[0], d1[1])
    d2x, d2y = normalize_dir_2d(d2[0], d2[1])
    det = d1x * d2y - d1y * d2x
    if abs(det) < LINE_PARALLEL_EPS:
        return None
    dx = float(o2[0]) - float(o1[0])
    dy = float(o2[1]) - float(o1[1])
    t = (dx * d2y - dy * d2x) / det
    return (float(o1[0]) + t * d1x, float(o1[1]) + t * d1y)


def intersect_line_segment_2d(
    line_origin: tuple[float, float],
    line_dir: tuple[float, float],
    seg_a: tuple[float, float],
    seg_b: tuple[float, float],
    *,
    seg_eps: float = 1e-5,
) -> tuple[float, float] | None:
    """Пересечение бесконечной направляющей с конечным 2D-отрезком ``[seg_a, seg_b]``."""
    ax, ay = float(seg_a[0]), float(seg_a[1])
    bx, by = float(seg_b[0]), float(seg_b[1])
    sx, sy = bx - ax, by - ay
    seg_len = math.hypot(sx, sy)
    if seg_len < 1e-9:
        return None
    d1x, d1y = normalize_dir_2d(line_dir[0], line_dir[1])
    d2x, d2y = sx / seg_len, sy / seg_len
    det = d1x * d2y - d1y * d2x
    if abs(det) < LINE_PARALLEL_EPS:
        return None
    rx = ax - float(line_origin[0])
    ry = ay - float(line_origin[1])
    s_norm = (rx * d1y - ry * d1x) / det
    u_param = s_norm / seg_len
    if u_param < -seg_eps or u_param > 1.0 + seg_eps:
        return None
    u_clamped = min(1.0, max(0.0, u_param))
    return (ax + u_clamped * sx, ay + u_clamped * sy)


def project_point_to_line_2d(
    p: tuple[float, float],
    origin: tuple[float, float],
    direction: tuple[float, float],
) -> tuple[float, float]:
    """Ортогональная проекция 2D-точки ``p`` на бесконечную линию ``(origin, direction)``."""
    dx, dy = normalize_dir_2d(direction[0], direction[1])
    vx = float(p[0]) - float(origin[0])
    vy = float(p[1]) - float(origin[1])
    t = vx * dx + vy * dy
    return (float(origin[0]) + t * dx, float(origin[1]) + t * dy)


def point_to_segment_distance_2d(
    p: tuple[float, float],
    seg_a: tuple[float, float],
    seg_b: tuple[float, float],
) -> tuple[float, tuple[float, float]]:
    """Возвращает ``(distance, closest_point)`` от 2D-точки ``p`` до отрезка ``[seg_a, seg_b]``."""
    ax, ay = float(seg_a[0]), float(seg_a[1])
    bx, by = float(seg_b[0]), float(seg_b[1])
    sx, sy = bx - ax, by - ay
    denom = sx * sx + sy * sy
    if denom < 1e-18:
        return (math.hypot(float(p[0]) - ax, float(p[1]) - ay), (ax, ay))
    t = ((float(p[0]) - ax) * sx + (float(p[1]) - ay) * sy) / denom
    t = min(1.0, max(0.0, t))
    cx, cy = ax + t * sx, ay + t * sy
    return (math.hypot(float(p[0]) - cx, float(p[1]) - cy), (cx, cy))


def line_normal_2d(direction: tuple[float, float]) -> tuple[float, float]:
    """Единичная левая нормаль к 2D-направлению ``(du, dv)`` -> ``(-dv, du)``."""
    dx, dy = normalize_dir_2d(direction[0], direction[1])
    return (-dy, dx)


def signed_offset_from_line_2d(
    origin: tuple[float, float],
    direction: tuple[float, float],
    point: tuple[float, float],
) -> float:
    """Расстояние со знаком от прямой ``(origin, direction)`` до точки вдоль левой нормали."""
    nx, ny = line_normal_2d(direction)
    return (float(point[0]) - float(origin[0])) * nx + (float(point[1]) - float(origin[1])) * ny


def compute_parallel_offset(
    origin: tuple[float, float],
    direction: tuple[float, float],
    side_point: tuple[float, float],
    offset_mm: float,
) -> tuple[float, float]:
    """Вычисляет новую точку ``origin`` параллельной линии на расстоянии ``offset_mm`` в сторону ``side_point``."""
    nx, ny = line_normal_2d(direction)
    signed = signed_offset_from_line_2d(origin, direction, side_point)
    sign = 1.0 if signed >= 0.0 else -1.0
    dist = float(offset_mm) * sign
    return (float(origin[0]) + nx * dist, float(origin[1]) + ny * dist)


def clip_infinite_line_to_rect_2d(
    origin: tuple[float, float],
    direction: tuple[float, float],
    u_min: float,
    v_min: float,
    u_max: float,
    v_max: float,
) -> tuple[tuple[float, float], tuple[float, float]] | None:
    """Обрезает бесконечную 2D-линию по прямоугольнику ``[u_min, u_max] × [v_min, v_max]`` (Liang-Barsky)."""
    dx, dy = normalize_dir_2d(direction[0], direction[1])
    ox, oy = float(origin[0]), float(origin[1])
    lo_u, hi_u = min(float(u_min), float(u_max)), max(float(u_min), float(u_max))
    lo_v, hi_v = min(float(v_min), float(v_max)), max(float(v_min), float(v_max))

    t0 = -1e12
    t1 = 1e12
    for p_val, q_val in (
        (-dx, ox - lo_u),
        (dx, hi_u - ox),
        (-dy, oy - lo_v),
        (dy, hi_v - oy),
    ):
        if abs(p_val) < 1e-12:
            if q_val < 0.0:
                return None
        else:
            r = q_val / p_val
            if p_val < 0.0:
                if r > t1:
                    return None
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return None
                if r < t1:
                    t1 = r
    if t1 < t0:
        return None
    return (
        (ox + t0 * dx, oy + t0 * dy),
        (ox + t1 * dx, oy + t1 * dy),
    )


def intersect_ray_workplane(
    ray_origin: tuple[float, float, float],
    ray_dir: tuple[float, float, float],
    plane: WorkPlane,
) -> tuple[float, float, float] | None:
    """Пересечение 3D-луча с рабочей плоскостью ``WorkPlane``. Возвращает ``None``, если луч параллелен."""
    nx, ny, nz = plane.normal
    denom = float(ray_dir[0]) * nx + float(ray_dir[1]) * ny + float(ray_dir[2]) * nz
    if abs(denom) < 1e-8:
        return None
    dx = plane.origin[0] - float(ray_origin[0])
    dy = plane.origin[1] - float(ray_origin[1])
    dz = plane.origin[2] - float(ray_origin[2])
    t = (dx * nx + dy * ny + dz * nz) / denom
    if t < 0.0 or not math.isfinite(t):
        return None
    return (
        float(ray_origin[0]) + t * float(ray_dir[0]),
        float(ray_origin[1]) + t * float(ray_dir[1]),
        float(ray_origin[2]) + t * float(ray_dir[2]),
    )
