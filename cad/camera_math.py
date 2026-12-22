"""Чистая 3D-математика орбитальной камеры (цель target + дистанция distance).

Модуль не зависит от Qt, OpenGL и не требует обязательного наличия numpy,
что позволяет проверять инварианты камеры быстрыми модульными тестами.
Единицы измерения: координаты и дистанция — мм, углы — градусы.
"""

from __future__ import annotations

import math
from typing import Sequence

Vec3 = tuple[float, float, float]
Mat3 = tuple[Vec3, Vec3, Vec3]

PITCH_MIN_DEG: float = -89.9
PITCH_MAX_DEG: float = 89.9
MIN_CAMERA_DISTANCE: float = 20.0
MAX_CAMERA_DISTANCE: float = 100000.0
DEFAULT_CAMERA_DISTANCE: float = 1800.0
DEFAULT_CAMERA_TARGET: Vec3 = (300.0, 350.0, 280.0)
ORBIT_DRAG_THRESHOLD_PX: float = 3.0
ORBIT_SENSITIVITY_DEG_PER_PX: float = 0.5
VIEWCUBE_SENSITIVITY_DEG_PER_PX: float = 0.65
WHEEL_NOTCH_DELTA: float = 120.0
WHEEL_DELTA_CLAMP: float = 600.0
ZOOM_LOG_STEP_PER_NOTCH: float = 0.16
ZOOM_FAST_MULTIPLIER: float = 2.2
ZOOM_FINE_MULTIPLIER: float = 0.4
DEFAULT_FOV_Y_DEG: float = 45.0
FIT_VIEW_PADDING: float = 1.18
MIN_FIT_DISTANCE: float = 120.0


def as_vec3(pt: Sequence[float]) -> Vec3:
    """Нормализует последовательность из 3 координат к кортежу float."""
    return (float(pt[0]), float(pt[1]), float(pt[2]))


def clamp_pitch(rot_x_deg: float) -> float:
    """Ограничивает вертикальный угол наклона камеры (градусы), исключая переворот через полюса."""
    val = float(rot_x_deg)
    if val < PITCH_MIN_DEG:
        return PITCH_MIN_DEG
    if val > PITCH_MAX_DEG:
        return PITCH_MAX_DEG
    return val


def clamp_distance(
    distance: float,
    min_dist: float = MIN_CAMERA_DISTANCE,
    max_dist: float = MAX_CAMERA_DISTANCE,
) -> float:
    """Ограничивает дистанцию от камеры до цели (мм) допустимым положительным интервалом."""
    d = abs(float(distance))
    lo = max(1.0, float(min_dist))
    hi = max(lo, float(max_dist))
    if d < lo:
        return lo
    if d > hi:
        return hi
    return d


def rotation_matrix_3x3(rot_x_deg: float, rot_y_deg: float) -> Mat3:
    """Матрица поворота 3×3: Rx(rot_x) @ Ry(rot_y) (world → view без сдвига)."""
    ax = math.radians(float(rot_x_deg))
    ay = math.radians(float(rot_y_deg))
    cx, sx = math.cos(ax), math.sin(ax)
    cy, sy = math.cos(ay), math.sin(ay)
    return (
        (cy, 0.0, sy),
        (sx * sy, cx, -sx * cy),
        (-cx * sy, sx, cx * cy),
    )


def mat3_mul_vec(mat: Mat3, vec: Vec3) -> Vec3:
    """Умножение матрицы 3×3 на вектор-столбец."""
    vx, vy, vz = float(vec[0]), float(vec[1]), float(vec[2])
    return (
        mat[0][0] * vx + mat[0][1] * vy + mat[0][2] * vz,
        mat[1][0] * vx + mat[1][1] * vy + mat[1][2] * vz,
        mat[2][0] * vx + mat[2][1] * vy + mat[2][2] * vz,
    )


def mat3_transpose_mul_vec(mat: Mat3, vec: Vec3) -> Vec3:
    """Умножение транспонированной матрицы 3×3 (R^T) на вектор-столбец."""
    vx, vy, vz = float(vec[0]), float(vec[1]), float(vec[2])
    return (
        mat[0][0] * vx + mat[1][0] * vy + mat[2][0] * vz,
        mat[0][1] * vx + mat[1][1] * vy + mat[2][1] * vz,
        mat[0][2] * vx + mat[1][2] * vy + mat[2][2] * vz,
    )


def camera_axes(rot_x_deg: float, rot_y_deg: float) -> tuple[Vec3, Vec3, Vec3]:
    """Возвращает мировые ортонормированные оси камеры `(right, up, forward)`."""
    r = rotation_matrix_3x3(rot_x_deg, rot_y_deg)
    right = (r[0][0], r[0][1], r[0][2])
    up = (r[1][0], r[1][1], r[1][2])
    forward = (-r[2][0], -r[2][1], -r[2][2])
    return right, up, forward


def pan_xy_for_target(rot_x_deg: float, rot_y_deg: float, target: Vec3) -> tuple[float, float]:
    """Совместимые экранные сдвиги `(pan_x, pan_y)` для заданной 3D-цели `target`."""
    r = rotation_matrix_3x3(rot_x_deg, rot_y_deg)
    rt = mat3_mul_vec(r, as_vec3(target))
    return -rt[0], -rt[1]


def orbital_view_translation(
    target: Vec3,
    distance: float,
    rot_x_deg: float,
    rot_y_deg: float,
) -> Vec3:
    """Вектор сдвига `(tx, ty, tz)` в пространстве камеры для `V = T(tx, ty, tz) * R`.

    Эквивалентен орбитальной матрице `T(0, 0, -distance) * R * T(-target)`:
    точка `target` всегда проецируется в `(0, 0, -distance)` независимо от углов и положения в мире.
    """
    r = rotation_matrix_3x3(rot_x_deg, rot_y_deg)
    rt = mat3_mul_vec(r, as_vec3(target))
    d = clamp_distance(distance)
    return (-rt[0], -rt[1], -rt[2] - d)


def world_to_view_point(
    point: Vec3,
    target: Vec3,
    distance: float,
    rot_x_deg: float,
    rot_y_deg: float,
) -> Vec3:
    """Переводит мировую точку `point` в координаты камеры `(vx, vy, vz)` (перед камерой `vz < 0`)."""
    p = as_vec3(point)
    t = as_vec3(target)
    r = rotation_matrix_3x3(rot_x_deg, rot_y_deg)
    rel = (p[0] - t[0], p[1] - t[1], p[2] - t[2])
    vr = mat3_mul_vec(r, rel)
    d = clamp_distance(distance)
    return (vr[0], vr[1], vr[2] - d)


def camera_eye_position(
    target: Vec3,
    distance: float,
    rot_x_deg: float,
    rot_y_deg: float,
) -> Vec3:
    """Мировые координаты глаза камеры (на сфере радиуса `distance` вокруг `target`)."""
    t = as_vec3(target)
    _right, _up, fwd = camera_axes(rot_x_deg, rot_y_deg)
    d = clamp_distance(distance)
    return (t[0] - fwd[0] * d, t[1] - fwd[1] * d, t[2] - fwd[2] * d)


def orbit_delta_view(
    target0: Vec3,
    pivot: Vec3,
    rot_x0_deg: float,
    rot_y0_deg: float,
) -> Vec3:
    """Смещение текущей цели `target0` относительно `pivot` в пространстве камеры до начала вращения."""
    t0 = as_vec3(target0)
    piv = as_vec3(pivot)
    r0 = rotation_matrix_3x3(rot_x0_deg, rot_y0_deg)
    return mat3_mul_vec(r0, (t0[0] - piv[0], t0[1] - piv[1], t0[2] - piv[2]))


def target_from_orbit_delta(
    pivot: Vec3,
    delta_view: Vec3,
    rot_x1_deg: float,
    rot_y1_deg: float,
) -> Vec3:
    """Новая 3D-цель `target1` после поворота камеры вокруг `pivot` с сохранением позиции `pivot` на экране."""
    piv = as_vec3(pivot)
    r1 = rotation_matrix_3x3(rot_x1_deg, rot_y1_deg)
    world_off = mat3_transpose_mul_vec(r1, as_vec3(delta_view))
    return (piv[0] + world_off[0], piv[1] + world_off[1], piv[2] + world_off[2])


def orbit_target_around_pivot(
    target0: Vec3,
    pivot: Vec3,
    rot_x0_deg: float,
    rot_y0_deg: float,
    rot_x1_deg: float,
    rot_y1_deg: float,
) -> Vec3:
    """Поворачивает орбитальную цель вокруг произвольной 3D-точки `pivot` без скачка на экране."""
    dv = orbit_delta_view(target0, pivot, rot_x0_deg, rot_y0_deg)
    return target_from_orbit_delta(pivot, dv, rot_x1_deg, rot_y1_deg)


def pan_target_by_view_xy(
    target: Vec3,
    delta_pan_x: float,
    delta_pan_y: float,
    rot_x_deg: float,
    rot_y_deg: float,
) -> Vec3:
    """Сдвигает мировую цель `target` в картинной плоскости на `(delta_pan_x, delta_pan_y)` мм.

    Положительный `delta_pan_x` смещает сцену на экране вправо (цель двигается влево по `-right`);
    положительный `delta_pan_y` смещает сцену вверх (цель двигается вниз по `-up`).
    """
    t = as_vec3(target)
    right, up, _fwd = camera_axes(rot_x_deg, rot_y_deg)
    dx_v = float(delta_pan_x)
    dy_v = float(delta_pan_y)
    return (
        t[0] - right[0] * dx_v - up[0] * dy_v,
        t[1] - right[1] * dx_v - up[1] * dy_v,
        t[2] - right[2] * dx_v - up[2] * dy_v,
    )


def _dist3(a: Vec3, b: Vec3) -> float:
    return math.hypot(math.hypot(a[0] - b[0], a[1] - b[1]), a[2] - b[2])


def _aabb_center(bounds: tuple[Vec3, Vec3]) -> Vec3:
    mn, mx = bounds
    return (
        0.5 * (float(mn[0]) + float(mx[0])),
        0.5 * (float(mn[1]) + float(mx[1])),
        0.5 * (float(mn[2]) + float(mx[2])),
    )


def choose_product_or_frame_pivot(
    product_bounds: tuple[Vec3, Vec3] | None,
    frame_bounds: tuple[Vec3, Vec3] | None,
    *,
    tolerance_mm: float = 0.5,
) -> Vec3 | None:
    """Опорная точка вращения (как в Базисе): габаритная рамка или изделие.

    Если видимая габаритная рамка задана и все видимые панели помещаются внутри неё
    (с допуском `tolerance_mm`), вращаем вокруг центра габаритной рамки.
    Если изделие вышло за габаритную рамку или рамка отсутствует — вокруг центра изделия.
    """
    if product_bounds is not None and frame_bounds is not None:
        p_mn, p_mx = product_bounds
        f_mn, f_mx = frame_bounds
        tol = max(0.0, float(tolerance_mm))
        fits_inside = all(
            float(p_mn[i]) >= float(f_mn[i]) - tol
            and float(p_mx[i]) <= float(f_mx[i]) + tol
            for i in range(3)
        )
        return _aabb_center(frame_bounds if fits_inside else product_bounds)
    if frame_bounds is not None:
        return _aabb_center(frame_bounds)
    if product_bounds is not None:
        return _aabb_center(product_bounds)
    return None


def choose_orbit_pivot(
    current_target: Vec3,
    distance: float,
    rot_x_deg: float,
    rot_y_deg: float,
    *,
    selection_center: Vec3 | None = None,
    cursor_hit: Vec3 | None = None,
    scene_center: Vec3 | None = None,
    scene_radius: float = 800.0,
) -> Vec3:
    """Выбирает опорную 3D-точку вращения при старте орбиты ЛКМ.

    Приоритет:
    1. Центр выделенных деталей (если он находится перед камерой);
    2. Точка попадания луча под курсором по детали (если перед камерой);
    3. Текущая цель камеры `current_target`, если она не улетела далеко от сцены;
    4. Центр видимой сцены `scene_center` (если перед камерой), иначе `current_target`.
    """
    cur = as_vec3(current_target)

    def _in_front(pt: Vec3) -> bool:
        _vx, _vy, vz = world_to_view_point(pt, cur, distance, rot_x_deg, rot_y_deg)
        return (-vz) > 1.0

    if selection_center is not None:
        sel = as_vec3(selection_center)
        if _in_front(sel):
            return sel

    if cursor_hit is not None:
        hit = as_vec3(cursor_hit)
        if _in_front(hit):
            return hit

    if scene_center is not None:
        sc = as_vec3(scene_center)
        max_drift = max(float(scene_radius) * 2.5, 1000.0)
        if _dist3(cur, sc) > max_drift and _in_front(sc):
            return sc

    return cur


def zoom_factor_from_wheel_delta(
    delta: float,
    *,
    fast: bool = False,
    fine: bool = False,
) -> float:
    """Переводит дельту колеса мыши или тачпада в мультипликативный коэффициент зума.

    `delta > 0` (приближение) → коэффициент `< 1.0`; `delta < 0` (отдаление) → `> 1.0`.
    Ограничивает разовый всплеск `delta` и поддерживает модификаторы ускорения (`fast`) и точности (`fine`).
    """
    raw = float(delta)
    if not math.isfinite(raw) or abs(raw) < 1e-9:
        return 1.0
    clamped = max(-WHEEL_DELTA_CLAMP, min(WHEEL_DELTA_CLAMP, raw))
    notches = clamped / WHEEL_NOTCH_DELTA
    mult = ZOOM_FAST_MULTIPLIER if fast else (ZOOM_FINE_MULTIPLIER if fine else 1.0)
    return math.exp(-notches * ZOOM_LOG_STEP_PER_NOTCH * mult)


def zoom_camera_to_cursor(
    target0: Vec3,
    distance0: float,
    rot_x_deg: float,
    rot_y_deg: float,
    anchor_world: Vec3,
    zoom_factor: float,
    *,
    is_ortho: bool = False,
    min_distance: float = MIN_CAMERA_DISTANCE,
    max_distance: float = MAX_CAMERA_DISTANCE,
    front_depth_min: float | None = None,
) -> tuple[Vec3, float]:
    """Аналитический зум к мировой точке `anchor_world` под курсором без повторного рейкаста.

    - В ортографии масштабирует `distance` и сдвигает `target` в картинной плоскости так,
      чтобы проекция `anchor_world` оставалась в том же пикселе экрана.
    - В перспективе двигает глаз камеры вдоль луча `eye -> anchor_world` пропорционально
      реальной глубине `z0` до `anchor_world` (при приближении) или `max(z0, distance0)` (при отдалении),
      удерживая `anchor_world` под курсором с машинной точностью и подстраивая `distance1 = z1`.
    - Если в перспективе передан `front_depth_min` (минимальная глубина изделия перед камерой),
      при приближении глаз останавливается на расстоянии `min_distance` перед ближайшей гранью,
      чтобы не проходить сквозь изделие.
    """
    t0 = as_vec3(target0)
    d0 = clamp_distance(distance0, min_distance, max_distance)
    f = float(zoom_factor)
    if not math.isfinite(f) or f <= 0.0 or abs(f - 1.0) < 1e-12:
        return t0, d0

    anchor = as_vec3(anchor_world)
    px, py, pz = world_to_view_point(anchor, t0, d0, rot_x_deg, rot_y_deg)

    if is_ortho:
        d1 = clamp_distance(d0 * f, min_distance, max_distance)
        ratio = d1 / d0
        delta_pan_x = (ratio - 1.0) * px
        delta_pan_y = (ratio - 1.0) * py
        t1 = pan_target_by_view_xy(t0, delta_pan_x, delta_pan_y, rot_x_deg, rot_y_deg)
        return t1, d1

    z0 = -pz
    if z0 <= 1.0:
        # Опорная точка оказалась позади камеры — безопасно масштабируем дистанцию к текущей цели
        d1 = clamp_distance(d0 * f, min_distance, max_distance)
        return t0, d1

    lo = max(1.0, float(min_distance))
    hi = max(lo, float(max_distance))
    if f < 1.0:
        if z0 <= lo:
            return t0, d0
        z1 = max(z0 * f, lo)
        if front_depth_min is not None and math.isfinite(float(front_depth_min)):
            d_front = float(front_depth_min)
            if d_front <= lo:
                return t0, d0
            max_advance = d_front - lo
            if (z0 - z1) > max_advance:
                z1 = z0 - max_advance
    else:
        step_ref = max(z0, d0)
        z1 = min(z0 + (f - 1.0) * step_ref, hi)

    ratio = z1 / z0
    e0 = camera_eye_position(t0, d0, rot_x_deg, rot_y_deg)
    e1 = (
        anchor[0] - ratio * (anchor[0] - e0[0]),
        anchor[1] - ratio * (anchor[1] - e0[1]),
        anchor[2] - ratio * (anchor[2] - e0[2]),
    )
    d1 = clamp_distance(z1, lo, hi)
    _right, _up, fwd = camera_axes(rot_x_deg, rot_y_deg)
    t1 = (
        e1[0] + fwd[0] * d1,
        e1[1] + fwd[1] * d1,
        e1[2] + fwd[2] * d1,
    )
    return t1, d1


def fit_aabb_camera_target_and_distance(
    aabb_min: Sequence[float],
    aabb_max: Sequence[float],
    rot_x_deg: float,
    rot_y_deg: float,
    aspect: float,
    *,
    is_ortho: bool = False,
    fov_y_deg: float = DEFAULT_FOV_Y_DEG,
    padding: float = FIT_VIEW_PADDING,
    min_distance: float = MIN_FIT_DISTANCE,
    max_distance: float = MAX_CAMERA_DISTANCE,
) -> tuple[Vec3, float]:
    """Вычисляет `(target, distance)` для вписывания 3D-бокса `[aabb_min, aabb_max]` в кадр.

    Сохраняет текущую ориентацию `(rot_x_deg, rot_y_deg)` и режим проекции (`is_ortho`).
    Вписывает все 8 вершин габаритного бокса с визуальным запасом `padding` (по умолчанию +18%).
    """
    x0, x1 = min(float(aabb_min[0]), float(aabb_max[0])), max(float(aabb_min[0]), float(aabb_max[0]))
    y0, y1 = min(float(aabb_min[1]), float(aabb_max[1])), max(float(aabb_min[1]), float(aabb_max[1]))
    z0, z1 = min(float(aabb_min[2]), float(aabb_max[2])), max(float(aabb_min[2]), float(aabb_max[2]))

    center: Vec3 = (0.5 * (x0 + x1), 0.5 * (y0 + y1), 0.5 * (z0 + z1))
    hx = 0.5 * (x1 - x0)
    hy = 0.5 * (y1 - y0)
    hz = 0.5 * (z1 - z0)

    right, up, forward = camera_axes(rot_x_deg, rot_y_deg)
    asp = max(0.1, float(aspect)) if math.isfinite(float(aspect)) else 1.0
    fov = max(1.0, min(170.0, float(fov_y_deg)))
    tan_y = math.tan(math.radians(fov * 0.5))
    tan_x = tan_y * asp
    pad = max(1.0, float(padding))

    lo_fit = max(MIN_CAMERA_DISTANCE, float(min_distance))
    req_dist = lo_fit

    for sx in (-1.0, 1.0):
        dx = sx * hx
        for sy in (-1.0, 1.0):
            dy = sy * hy
            for sz in (-1.0, 1.0):
                dz = sz * hz
                u = dx * right[0] + dy * right[1] + dz * right[2]
                v = dx * up[0] + dy * up[1] + dz * up[2]
                w = dx * forward[0] + dy * forward[1] + dz * forward[2]
                if is_ortho:
                    need_x = abs(u) * pad / tan_x
                    need_y = abs(v) * pad / tan_y
                    req_dist = max(req_dist, need_x, need_y)
                else:
                    # Глубина вершины от глаза: z = d + w (ближайшие к камере вершины имеют w < 0)
                    need_x = abs(u) * pad / tan_x - w
                    need_y = abs(v) * pad / tan_y - w
                    need_front = -w + MIN_CAMERA_DISTANCE
                    req_dist = max(req_dist, need_x, need_y, need_front)

    return center, clamp_distance(req_dist, MIN_CAMERA_DISTANCE, max_distance)
