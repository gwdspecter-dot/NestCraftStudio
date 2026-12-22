"""Тесты Шага 2 камеры: аналитический зум к курсору, нормализация колеса/тачпада и рейкаст помещения."""

from __future__ import annotations

import ast
import math
from pathlib import Path

from cad import camera_math


def _dist3(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return math.hypot(math.hypot(a[0] - b[0], a[1] - b[1]), a[2] - b[2])


def test_zoom_factor_wheel_normalization_symmetry_and_modifiers() -> None:
    """Коэффициент зума симметричен, ограничивает всплески и учитывает Shift (быстрее) / Ctrl (точнее)."""
    assert camera_math.zoom_factor_from_wheel_delta(0.0) == 1.0
    assert camera_math.zoom_factor_from_wheel_delta(float("nan")) == 1.0

    f_in = camera_math.zoom_factor_from_wheel_delta(120.0)
    f_out = camera_math.zoom_factor_from_wheel_delta(-120.0)
    assert 0.0 < f_in < 1.0
    assert f_out > 1.0
    assert abs(f_in * f_out - 1.0) < 1e-12

    # Мелкая дельта тачпада (например, 15 единиц) даёт пропорционально плавный шаг
    f_small = camera_math.zoom_factor_from_wheel_delta(15.0)
    assert abs((f_small**8) - f_in) < 1e-12

    # Всплеск свыше WHEEL_DELTA_CLAMP обрезается
    f_clamp = camera_math.zoom_factor_from_wheel_delta(camera_math.WHEEL_DELTA_CLAMP)
    f_huge = camera_math.zoom_factor_from_wheel_delta(camera_math.WHEEL_DELTA_CLAMP * 10.0)
    assert abs(f_clamp - f_huge) < 1e-12

    # Shift ускоряет, Ctrl делает шаг более точным
    f_fast = camera_math.zoom_factor_from_wheel_delta(120.0, fast=True)
    f_fine = camera_math.zoom_factor_from_wheel_delta(120.0, fine=True)
    assert f_fast < f_in < f_fine < 1.0


def test_perspective_zoom_pins_cursor_anchor_off_origin() -> None:
    """В перспективе 3D-точка под курсором (даже далеко от (0,0,0)) остаётся в том же пикселе."""
    target0 = (5200.0, 400.0, 4100.0)
    dist0 = 1900.0
    rx, ry = 28.0, -42.0
    # Нецентральная точка на углу дальнего шкафа
    anchor = (5650.0, 720.0, 3850.0)

    px0, py0, pz0 = camera_math.world_to_view_point(anchor, target0, dist0, rx, ry)
    z0 = -pz0
    assert z0 > 100.0
    ndc_x0 = px0 / z0
    ndc_y0 = py0 / z0

    # Приближение и отдаление удерживают точку на том же луче (ndc_x, ndc_y) с машинной точностью
    for delta in (120.0, 240.0, -120.0, -360.0):
        factor = camera_math.zoom_factor_from_wheel_delta(delta)
        t1, d1 = camera_math.zoom_camera_to_cursor(
            target0, dist0, rx, ry, anchor, factor, is_ortho=False
        )
        px1, py1, pz1 = camera_math.world_to_view_point(anchor, t1, d1, rx, ry)
        z1 = -pz1
        assert z1 > 0.0
        assert abs(px1 / z1 - ndc_x0) < 1e-9
        assert abs(py1 / z1 - ndc_y0) < 1e-9

    # Обратимость: шаг вперёд, затем шаг назад при anchor на глубине target возвращает исходный глаз
    t_fwd, d_fwd = camera_math.zoom_camera_to_cursor(
        target0, dist0, rx, ry, anchor, camera_math.zoom_factor_from_wheel_delta(120.0)
    )
    t_back, d_back = camera_math.zoom_camera_to_cursor(
        t_fwd, d_fwd, rx, ry, anchor, camera_math.zoom_factor_from_wheel_delta(-120.0)
    )
    eye0 = camera_math.camera_eye_position(target0, dist0, rx, ry)
    eye_back = camera_math.camera_eye_position(t_back, d_back, rx, ry)
    assert _dist3(eye0, eye_back) < 1e-6


def test_perspective_zoom_speed_adapts_to_cursor_surface_depth() -> None:
    """Шаг приближения пропорционален реальной глубине точки под курсором, а не «залипает» на старом d0."""
    rx, ry = 0.0, 0.0  # forward = (0, 0, -1)
    factor_in = camera_math.zoom_factor_from_wheel_delta(120.0)

    # Сценарий 1: ранее приближались вплотную (d0 = 40 мм), затем навели курсор на дальнюю стену в 3000 мм
    target_near = (0.0, 0.0, 0.0)
    d_small = 40.0
    far_wall_pt = (200.0, 100.0, -2960.0)  # глаз на z=+40 -> глубина z0 = 3000 мм
    eye0 = camera_math.camera_eye_position(target_near, d_small, rx, ry)
    t1, d1 = camera_math.zoom_camera_to_cursor(
        target_near, d_small, rx, ry, far_wall_pt, factor_in, is_ortho=False
    )
    eye1 = camera_math.camera_eye_position(t1, d1, rx, ry)
    step_mm = _dist3(eye0, eye1)
    # Должны продвинуться ~15% от 3000 мм (~440 мм), а не «ползти» на 6 мм от d0=40
    assert step_mm > 350.0
    assert abs(d1 - 3000.0 * factor_in) < 1e-6

    # Сценарий 2: общий вид (d0 = 3000 мм), навели курсор на близкую петлю в 150 мм от глаза
    target_far = (0.0, 0.0, 0.0)
    d_large = 3000.0
    close_hinge_pt = (10.0, 5.0, 2850.0)  # глаз на z=+3000 -> глубина z0 = 150 мм
    eye_far0 = camera_math.camera_eye_position(target_far, d_large, rx, ry)
    t2, d2 = camera_math.zoom_camera_to_cursor(
        target_far, d_large, rx, ry, close_hinge_pt, factor_in, is_ortho=False
    )
    eye_far1 = camera_math.camera_eye_position(t2, d2, rx, ry)
    step_close = _dist3(eye_far0, eye_far1)
    # Мягкий шаг ~22 мм, камера не пробивает поверхность петли
    assert 10.0 < step_close < 40.0
    assert d2 >= camera_math.MIN_CAMERA_DISTANCE
    _vx, _vy, vz_after = camera_math.world_to_view_point(close_hinge_pt, t2, d2, rx, ry)
    assert (-vz_after) > 100.0

    # Сценарий 3: отдаление при курсоре на близкой кромке (z0 = 150 мм), когда общий масштаб d0 = 2500 мм
    factor_out = camera_math.zoom_factor_from_wheel_delta(-120.0)
    close_edge_pt = (15.0, -10.0, 2350.0)  # глаз на z=+2500 -> z0 = 150 мм
    eye_out0 = camera_math.camera_eye_position(target_far, 2500.0, rx, ry)
    t3, d3 = camera_math.zoom_camera_to_cursor(
        target_far, 2500.0, rx, ry, close_edge_pt, factor_out, is_ortho=False
    )
    eye_out1 = camera_math.camera_eye_position(t3, d3, rx, ry)
    # Отдаление не должно застревать на 25 мм, а шагает соразмерно d0 (~430 мм) и держит точку под курсором
    assert _dist3(eye_out0, eye_out1) > 300.0
    p0 = camera_math.world_to_view_point(close_edge_pt, target_far, 2500.0, rx, ry)
    p1 = camera_math.world_to_view_point(close_edge_pt, t3, d3, rx, ry)
    assert abs(p0[0] / (-p0[2]) - p1[0] / (-p1[2])) < 1e-9
    assert abs(p0[1] / (-p0[2]) - p1[1] / (-p1[2])) < 1e-9


def test_perspective_zoom_respects_min_distance_without_punch_through() -> None:
    """На минимальной дистанции приближение аккуратно останавливается и не улетает сквозь деталь."""
    target = (1000.0, 500.0, 800.0)
    rx, ry = 15.0, 20.0
    factor_in = camera_math.zoom_factor_from_wheel_delta(240.0, fast=True)
    # Точка прямо перед камерой на расстоянии MIN_CAMERA_DISTANCE + 5 мм
    d0 = camera_math.MIN_CAMERA_DISTANCE + 5.0
    t1, d1 = camera_math.zoom_camera_to_cursor(
        target, d0, rx, ry, target, factor_in, is_ortho=False
    )
    assert abs(d1 - camera_math.MIN_CAMERA_DISTANCE) < 1e-9

    # Повторное приближение на упоре не смещает глаз и не пробивает поверхность
    eye1 = camera_math.camera_eye_position(t1, d1, rx, ry)
    t2, d2 = camera_math.zoom_camera_to_cursor(
        t1, d1, rx, ry, target, factor_in, is_ortho=False
    )
    eye2 = camera_math.camera_eye_position(t2, d2, rx, ry)
    assert _dist3(eye1, eye2) < 1e-9
    assert abs(d2 - camera_math.MIN_CAMERA_DISTANCE) < 1e-9


def test_ortho_zoom_pins_cursor_anchor_and_has_zero_drift_at_clamp() -> None:
    """В ортографии точка под курсором сохраняет экранные координаты (px/d, py/d), а на упоре нет дрейфа."""
    target0 = (4300.0, 720.0, 2900.0)
    dist0 = 2400.0
    rx, ry = 90.0, 0.0  # вид сверху
    anchor = (4850.0, 720.0, 2450.0)

    px0, py0, _pz0 = camera_math.world_to_view_point(anchor, target0, dist0, rx, ry)
    u0, v0 = px0 / dist0, py0 / dist0

    for delta in (120.0, 300.0, -120.0, -240.0):
        factor = camera_math.zoom_factor_from_wheel_delta(delta)
        t1, d1 = camera_math.zoom_camera_to_cursor(
            target0, dist0, rx, ry, anchor, factor, is_ortho=True
        )
        px1, py1, _pz1 = camera_math.world_to_view_point(anchor, t1, d1, rx, ry)
        assert abs(px1 / d1 - u0) < 1e-9
        assert abs(py1 / d1 - v0) < 1e-9

    # На упоре MIN_CAMERA_DISTANCE дальнейшее приближение не сдвигает target
    t_min, d_min = camera_math.zoom_camera_to_cursor(
        target0,
        camera_math.MIN_CAMERA_DISTANCE,
        rx,
        ry,
        anchor,
        camera_math.zoom_factor_from_wheel_delta(120.0),
        is_ortho=True,
    )
    assert d_min == camera_math.MIN_CAMERA_DISTANCE
    assert _dist3(t_min, target0) < 1e-9


def test_wheel_event_uses_single_raycast_and_room_surface_support() -> None:
    """wheelEvent делегирует зум в _zoom_camera_at_cursor без makeCurrent() и двойного рейкаста, а помещение участвует в луче."""
    root = Path(__file__).resolve().parent.parent
    mouse_src = (root / "ui" / "viewport_core" / "mouse_press_move.py").read_text(encoding="utf-8")
    cam_src = (root / "ui" / "viewport_core" / "camera.py").read_text(encoding="utf-8")
    room_src = (root / "ui" / "viewport_core" / "room_render.py").read_text(encoding="utf-8")

    tree = ast.parse(mouse_src)
    wheel_fn = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "wheelEvent":
            wheel_fn = node
            break
    assert wheel_fn is not None

    wheel_calls = {
        node.func.attr
        for node in ast.walk(wheel_fn)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "_zoom_camera_at_cursor" in wheel_calls
    assert "makeCurrent" not in wheel_calls
    assert "_cursor_focus_point" not in wheel_calls
    assert "pixelDelta" in wheel_calls

    assert "def _zoom_camera_at_cursor" in cam_src
    assert "def _raycast_visible_scene_hit" in cam_src
    assert "_raycast_room_surface_point" in cam_src
    assert "def _raycast_room_surface_point" in room_src
    assert "point_in_polygon_xz" in room_src


def test_perspective_zoom_respects_product_front_depth_without_passing_through() -> None:
    """При зуме к задней стенке камера останавливается перед передней гранью изделия на MIN_CAMERA_DISTANCE."""
    rx, ry = 0.0, 0.0  # forward = (0, 0, -1)
    target0 = (0.0, 0.0, 0.0)
    dist0 = 1000.0
    # Глаз на z = +1000; задняя стенка на z = 0 (z0 = 1000), передняя грань на z = +900 (front_depth_min = 100)
    anchor_back = (120.0, -80.0, 0.0)
    front_depth_min = 100.0
    factor_in = camera_math.zoom_factor_from_wheel_delta(240.0, fast=True)

    px0, py0, pz0 = camera_math.world_to_view_point(anchor_back, target0, dist0, rx, ry)
    ndc_x0, ndc_y0 = px0 / (-pz0), py0 / (-pz0)

    t1, d1 = camera_math.zoom_camera_to_cursor(
        target0,
        dist0,
        rx,
        ry,
        anchor_back,
        factor_in,
        is_ortho=False,
        front_depth_min=front_depth_min,
    )
    eye0 = camera_math.camera_eye_position(target0, dist0, rx, ry)
    eye1 = camera_math.camera_eye_position(t1, d1, rx, ry)
    # Продвижение по forward равно ровно front_depth_min - MIN_CAMERA_DISTANCE = 80 мм
    advance = eye0[2] - eye1[2]
    assert abs(advance - (front_depth_min - camera_math.MIN_CAMERA_DISTANCE)) < 1e-9

    # Точка под курсором остаётся на том же пикселе экрана
    px1, py1, pz1 = camera_math.world_to_view_point(anchor_back, t1, d1, rx, ry)
    assert abs(px1 / (-pz1) - ndc_x0) < 1e-9
    assert abs(py1 / (-pz1) - ndc_y0) < 1e-9

    # Повторное приближение на упоре не двигает камеру сквозь изделие
    t2, d2 = camera_math.zoom_camera_to_cursor(
        t1,
        d1,
        rx,
        ry,
        anchor_back,
        factor_in,
        is_ortho=False,
        front_depth_min=camera_math.MIN_CAMERA_DISTANCE,
    )
    eye2 = camera_math.camera_eye_position(t2, d2, rx, ry)
    assert _dist3(eye1, eye2) < 1e-9

    # Отдаление от упора работает свободно
    factor_out = camera_math.zoom_factor_from_wheel_delta(-120.0)
    t3, d3 = camera_math.zoom_camera_to_cursor(
        t1,
        d1,
        rx,
        ry,
        anchor_back,
        factor_out,
        is_ortho=False,
        front_depth_min=camera_math.MIN_CAMERA_DISTANCE,
    )
    eye3 = camera_math.camera_eye_position(t3, d3, rx, ry)
    assert eye3[2] > eye1[2] + 50.0
