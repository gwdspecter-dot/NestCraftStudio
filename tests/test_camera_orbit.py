"""Тесты Шага 1 камеры: орбитальная модель (target + distance), вращение вокруг 3D-pivot и панорама."""

from __future__ import annotations

import math
from pathlib import Path

from cad import camera_math


def _dist3(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return math.hypot(math.hypot(a[0] - b[0], a[1] - b[1]), a[2] - b[2])


def test_off_origin_target_stays_centered_and_in_front_at_all_angles() -> None:
    """Шкаф, смещённый на 5 м от нуля, при любом повороте остаётся в (0, 0, -distance) и не улетает за камеру."""
    cabinet_center = (5000.0, 360.0, 4000.0)
    distance = 1800.0
    angles = [
        (0.0, 0.0),
        (0.0, 180.0),
        (0.0, 90.0),
        (0.0, -90.0),
        (90.0, 0.0),
        (-90.0, 0.0),
        (25.0, -35.0),
        (42.5, 137.0),
        (-60.0, -145.0),
    ]
    for rx, ry in angles:
        vx, vy, vz = camera_math.world_to_view_point(cabinet_center, cabinet_center, distance, rx, ry)
        assert abs(vx) < 1e-9
        assert abs(vy) < 1e-9
        assert abs(vz - (-distance)) < 1e-9

        # Проверяем эквивалентность V = T(tx, ty, tz) * R и T(0, 0, -d) * R * T(-target)
        tx, ty, tz = camera_math.orbital_view_translation(cabinet_center, distance, rx, ry)
        r = camera_math.rotation_matrix_3x3(rx, ry)
        rp = camera_math.mat3_mul_vec(r, cabinet_center)
        assert abs(rp[0] + tx) < 1e-9
        assert abs(rp[1] + ty) < 1e-9
        assert abs((rp[2] + tz) - (-distance)) < 1e-9

        # Расстояние от глаза камеры до цели строго равно distance
        eye = camera_math.camera_eye_position(cabinet_center, distance, rx, ry)
        assert abs(_dist3(eye, cabinet_center) - distance) < 1e-6


def test_orbit_around_off_center_pivot_has_zero_jump_and_pins_pivot() -> None:
    """Орбита вокруг смещённой 3D-точки (например, угла выделенной детали) не даёт скачка на старте
    и удерживает pivot в той же точке пространства камеры при произвольных поворотах.
    """
    target0 = (5300.0, 360.0, 4280.0)
    pivot = (5010.0, 710.0, 4550.0)
    distance = 1600.0
    rx0, ry0 = 25.0, -35.0

    # В начале вращения (углы не изменились) цель совпадает с target0 без рывка
    dv = camera_math.orbit_delta_view(target0, pivot, rx0, ry0)
    t_same = camera_math.target_from_orbit_delta(pivot, dv, rx0, ry0)
    assert _dist3(t_same, target0) < 1e-9

    piv_view_0 = camera_math.world_to_view_point(pivot, target0, distance, rx0, ry0)
    eye0 = camera_math.camera_eye_position(target0, distance, rx0, ry0)
    r_eye_0 = _dist3(eye0, pivot)

    for rx1, ry1 in [(10.0, 55.0), (65.0, 145.0), (-30.0, -160.0), (89.9, 220.0)]:
        target1 = camera_math.target_from_orbit_delta(pivot, dv, rx1, ry1)
        piv_view_1 = camera_math.world_to_view_point(pivot, target1, distance, rx1, ry1)
        assert abs(piv_view_1[0] - piv_view_0[0]) < 1e-6
        assert abs(piv_view_1[1] - piv_view_0[1]) < 1e-6
        assert abs(piv_view_1[2] - piv_view_0[2]) < 1e-6

        eye1 = camera_math.camera_eye_position(target1, distance, rx1, ry1)
        assert abs(_dist3(eye1, pivot) - r_eye_0) < 1e-6


def test_clamp_pitch_and_distance() -> None:
    """Ограничители pitch и distance не допускают переворота через полюса и нулевой/отрицательной дистанции."""
    assert camera_math.clamp_pitch(120.0) == camera_math.PITCH_MAX_DEG
    assert camera_math.clamp_pitch(-135.0) == camera_math.PITCH_MIN_DEG
    assert camera_math.clamp_pitch(25.0) == 25.0

    assert camera_math.clamp_distance(5.0) == camera_math.MIN_CAMERA_DISTANCE
    assert camera_math.clamp_distance(-5.0) == camera_math.MIN_CAMERA_DISTANCE
    assert camera_math.clamp_distance(250000.0) == camera_math.MAX_CAMERA_DISTANCE
    assert camera_math.clamp_distance(-1800.0) == 1800.0


def test_pan_target_moves_scene_in_screen_plane_without_depth_drift() -> None:
    """Панорамирование сдвигает сцену в плоскости экрана на точное число мм без изменения глубины цели."""
    target0 = (4200.0, 500.0, 3100.0)
    distance = 2200.0
    rx, ry = 32.0, -48.0
    dx_v, dy_v = 140.0, -85.0

    p0_view = camera_math.world_to_view_point(target0, target0, distance, rx, ry)
    px0, py0 = camera_math.pan_xy_for_target(rx, ry, target0)

    target1 = camera_math.pan_target_by_view_xy(target0, dx_v, dy_v, rx, ry)
    px1, py1 = camera_math.pan_xy_for_target(rx, ry, target1)
    assert abs((px1 - px0) - dx_v) < 1e-6
    assert abs((py1 - py0) - dy_v) < 1e-6

    # Старая точка target0 в новой системе камеры сместилась ровно на (+dx_v, +dy_v) без сдвига по Z
    p0_in_new_view = camera_math.world_to_view_point(target0, target1, distance, rx, ry)
    assert abs((p0_in_new_view[0] - p0_view[0]) - dx_v) < 1e-6
    assert abs((p0_in_new_view[1] - p0_view[1]) - dy_v) < 1e-6
    assert abs(p0_in_new_view[2] - p0_view[2]) < 1e-6


def test_choose_orbit_pivot_priority_rules() -> None:
    """Выбор опорной точки вращения: выделение > попадание под курсором > текущая цель > центр сцены."""
    cur_target = (5000.0, 360.0, 4000.0)
    distance = 1800.0
    rx, ry = 25.0, -35.0
    sel_center = (5100.0, 400.0, 4100.0)
    cursor_hit = (4900.0, 200.0, 4200.0)
    scene_center = (5050.0, 350.0, 4050.0)

    # 1. Выделение перед камерой имеет высший приоритет
    piv1 = camera_math.choose_orbit_pivot(
        cur_target,
        distance,
        rx,
        ry,
        selection_center=sel_center,
        cursor_hit=cursor_hit,
        scene_center=scene_center,
        scene_radius=900.0,
    )
    assert piv1 == sel_center

    # 2. Если выделение позади камеры — переходим к точке под курсором
    eye = camera_math.camera_eye_position(cur_target, distance, rx, ry)
    _r, _u, fwd = camera_math.camera_axes(rx, ry)
    behind_cam = (eye[0] - fwd[0] * 500.0, eye[1] - fwd[1] * 500.0, eye[2] - fwd[2] * 500.0)
    piv2 = camera_math.choose_orbit_pivot(
        cur_target,
        distance,
        rx,
        ry,
        selection_center=behind_cam,
        cursor_hit=cursor_hit,
        scene_center=scene_center,
        scene_radius=900.0,
    )
    assert piv2 == cursor_hit

    # 3. Без выделения используется попадание луча по детали
    piv3 = camera_math.choose_orbit_pivot(
        cur_target,
        distance,
        rx,
        ry,
        selection_center=None,
        cursor_hit=cursor_hit,
        scene_center=scene_center,
        scene_radius=900.0,
    )
    assert piv3 == cursor_hit

    # 4. Клик в пустое место рядом со сценой сохраняет текущую цель без скачка
    piv4 = camera_math.choose_orbit_pivot(
        cur_target,
        distance,
        rx,
        ry,
        selection_center=None,
        cursor_hit=None,
        scene_center=scene_center,
        scene_radius=900.0,
    )
    assert piv4 == cur_target

    # 5. Если цель улетела слишком далеко от сцены, но сцена видна впереди — возвращаемся к центру сцены
    drifted_target = (20000.0, 360.0, 4000.0)
    # Смотрим примерно в сторону сцены (rx=0, ry=90 -> forward=(+1, 0, 0), смотрим влево -X при ry=-90)
    piv5 = camera_math.choose_orbit_pivot(
        drifted_target,
        20000.0,
        0.0,
        -90.0,
        selection_center=None,
        cursor_hit=None,
        scene_center=scene_center,
        scene_radius=900.0,
    )
    assert piv5 == scene_center


def test_viewport_uses_orbital_camera_instead_of_origin_rotation() -> None:
    """Проверяем, что вьюпорт переведён на орбитальную матрицу и не вращает сцену ЛКМ вокруг (0, 0, 0)."""
    root = Path(__file__).resolve().parent.parent
    cam_src = (root / "ui" / "viewport_core" / "camera.py").read_text(encoding="utf-8")
    mouse_src = (root / "ui" / "viewport_core" / "mouse_press_move.py").read_text(encoding="utf-8")
    release_src = (root / "ui" / "viewport_core" / "mouse_release_pick.py").read_text(encoding="utf-8")

    assert "orbital_view_translation" in cam_src
    assert "def _begin_orbit" in cam_src
    assert "def _orbit_step" in cam_src
    assert "def _end_orbit" in cam_src
    assert "def _pan_camera_by_screen_delta" in cam_src

    assert "self._begin_orbit(" in mouse_src
    assert "self._orbit_step(dx, dy)" in mouse_src
    assert "self._pan_camera_by_screen_delta(dx, dy)" in mouse_src
    assert "self.rot_x += dy * 0.5" not in mouse_src
    assert "self._end_orbit()" in release_src


def test_choose_product_or_frame_pivot_rules() -> None:
    """Орбита как в Базисе: вокруг габаритной рамки, пока изделие внутри; при выходе — вокруг изделия."""
    frame = ((0.0, 0.0, 0.0), (1000.0, 2000.0, 600.0))
    frame_center = (500.0, 1000.0, 300.0)

    # Изделие внутри рамки — вращаем вокруг центра рамки
    prod_inside = ((100.0, 0.0, 50.0), (700.0, 1200.0, 500.0))
    assert camera_math.choose_product_or_frame_pivot(prod_inside, frame) == frame_center

    # Изделие слегка касается рамки в пределах допуска — всё ещё центр рамки
    prod_touch = ((-0.3, 0.0, 0.0), (1000.2, 2000.0, 600.0))
    assert camera_math.choose_product_or_frame_pivot(prod_touch, frame) == frame_center

    # Изделие вышло за рамку — вращаем вокруг центра изделия
    prod_outside = ((200.0, 0.0, 0.0), (1300.0, 1600.0, 600.0))
    assert camera_math.choose_product_or_frame_pivot(prod_outside, frame) == (750.0, 800.0, 300.0)

    # Рамки нет — центр изделия; изделий нет — центр рамки; ничего нет — None
    assert camera_math.choose_product_or_frame_pivot(prod_outside, None) == (750.0, 800.0, 300.0)
    assert camera_math.choose_product_or_frame_pivot(None, frame) == frame_center
    assert camera_math.choose_product_or_frame_pivot(None, None) is None


def test_begin_orbit_uses_product_or_frame_and_mouse_skips_hover_while_dragging() -> None:
    """_begin_orbit не делает рейкаст под курсором и использует _orbit_pivot_point;
    mouseMoveEvent не вызывает _pick_closest_resize_or_face_handle при зажатых кнопках мыши.
    """
    root = Path(__file__).resolve().parent.parent
    cam_src = (root / "ui" / "viewport_core" / "camera.py").read_text(encoding="utf-8")
    mouse_src = (root / "ui" / "viewport_core" / "mouse_press_move.py").read_text(encoding="utf-8")

    assert "def _orbit_pivot_point" in cam_src
    assert "choose_product_or_frame_pivot" in cam_src
    begin_idx = cam_src.index("def _begin_orbit(")
    end_idx = cam_src.index("def _orbit_step(", begin_idx)
    begin_body = cam_src[begin_idx:end_idx]
    assert "self._orbit_pivot_point()" in begin_body
    assert "_raycast_visible_scene_point" not in begin_body

    hover_idx = mouse_src.index("# Hover ручек торцов")
    pick_idx = mouse_src.index("_pick_closest_resize_or_face_handle", hover_idx)
    assert "not event.buttons()" in mouse_src[hover_idx:pick_idx]
