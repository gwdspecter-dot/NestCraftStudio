"""Тесты Шага 4 камеры: вписывание вида (fit_view) с сохранением ракурса, клавиша F и двойной клик СКМ."""

from __future__ import annotations

import ast
import math
from pathlib import Path

from cad import camera_math


def _box_corners(mn: tuple[float, float, float], mx: tuple[float, float, float]) -> list[tuple[float, float, float]]:
    return [
        (x, y, z)
        for x in (mn[0], mx[0])
        for y in (mn[1], mx[1])
        for z in (mn[2], mx[2])
    ]


def test_fit_aabb_perspective_keeps_all_8_corners_inside_frustum_with_padding() -> None:
    """В перспективе все 8 вершин бокса (включая удалённый от нуля и вытянутый) попадают в кадр с запасом."""
    mn = (4800.0, 0.0, 3400.0)
    mx = (7200.0, 2200.0, 4000.0)
    aspect = 16.0 / 9.0
    tan_y = math.tan(math.radians(camera_math.DEFAULT_FOV_Y_DEG * 0.5))
    tan_x = tan_y * aspect
    pad = camera_math.FIT_VIEW_PADDING

    for rx, ry in [(25.0, -35.0), (0.0, 0.0), (0.0, 90.0), (60.0, 145.0), (-20.0, -120.0)]:
        center, dist = camera_math.fit_aabb_camera_target_and_distance(
            mn, mx, rx, ry, aspect, is_ortho=False
        )
        assert abs(center[0] - 6000.0) < 1e-9
        assert abs(center[1] - 1100.0) < 1e-9
        assert abs(center[2] - 3700.0) < 1e-9

        max_ndc = 0.0
        for corner in _box_corners(mn, mx):
            vx, vy, vz = camera_math.world_to_view_point(corner, center, dist, rx, ry)
            z = -vz
            assert z >= camera_math.MIN_CAMERA_DISTANCE - 1e-6
            ndc_x = abs(vx) / (z * tan_x)
            ndc_y = abs(vy) / (z * tan_y)
            max_ndc = max(max_ndc, ndc_x, ndc_y)

        # Бокс плотно вписан с заданным запасом: максимальная координата ≈ 1 / padding
        assert abs(max_ndc - (1.0 / pad)) < 1e-6


def test_fit_aabb_ortho_keeps_all_8_corners_inside_viewport_with_padding() -> None:
    """В ортографии (спереди/сверху/сбоку/под углом) проекция бокса ровно вписывается с запасом."""
    mn = (1200.0, 100.0, 500.0)
    mx = (3600.0, 900.0, 1100.0)
    aspect = 4.0 / 3.0
    tan_y = math.tan(math.radians(camera_math.DEFAULT_FOV_Y_DEG * 0.5))
    tan_x = tan_y * aspect
    pad = camera_math.FIT_VIEW_PADDING

    for rx, ry in [(0.0, 0.0), (90.0, 0.0), (0.0, 90.0), (0.0, -90.0), (25.0, -35.0)]:
        center, dist = camera_math.fit_aabb_camera_target_and_distance(
            mn, mx, rx, ry, aspect, is_ortho=True
        )
        assert abs(center[0] - 2400.0) < 1e-9
        assert abs(center[1] - 500.0) < 1e-9
        assert abs(center[2] - 800.0) < 1e-9

        max_ndc = 0.0
        for corner in _box_corners(mn, mx):
            vx, vy, _vz = camera_math.world_to_view_point(corner, center, dist, rx, ry)
            ndc_x = abs(vx) / (dist * tan_x)
            ndc_y = abs(vy) / (dist * tan_y)
            max_ndc = max(max_ndc, ndc_x, ndc_y)

        assert abs(max_ndc - (1.0 / pad)) < 1e-6


def test_fit_aabb_small_part_respects_min_distance_and_inverted_bounds() -> None:
    """Очень маленькая деталь не приближает камеру ближе MIN_FIT_DISTANCE, а перевёрнутые границы нормализуются."""
    center, dist = camera_math.fit_aabb_camera_target_and_distance(
        (510.0, 210.0, 310.0),
        (500.0, 200.0, 300.0),
        25.0,
        -35.0,
        1.5,
        is_ortho=False,
    )
    assert center == (505.0, 205.0, 305.0)
    assert dist >= camera_math.MIN_FIT_DISTANCE


def test_fit_aabb_narrow_aspect_requires_larger_distance_than_wide_aspect() -> None:
    """Узкое окно требует большей дистанции для вписывания широкого шкафа, чем широкое."""
    mn = (0.0, 0.0, 0.0)
    mx = (3000.0, 720.0, 600.0)
    _, d_wide = camera_math.fit_aabb_camera_target_and_distance(mn, mx, 0.0, 0.0, 2.0, is_ortho=True)
    _, d_narrow = camera_math.fit_aabb_camera_target_and_distance(mn, mx, 0.0, 0.0, 0.6, is_ortho=True)
    assert d_narrow > d_wide * 2.5


def test_fit_view_wired_to_f_menu_and_middle_double_click_not_left_double_click() -> None:
    """fit_view привязан к одному QAction ('F'), клавише F и двойному клику СКМ; двойной клик ЛКМ не затронут."""
    root = Path(__file__).resolve().parent.parent
    cam_src = (root / "ui" / "viewport_core" / "camera.py").read_text(encoding="utf-8")
    rel_src = (root / "ui" / "viewport_core" / "mouse_release_pick.py").read_text(encoding="utf-8")
    kb_src = (root / "ui" / "viewport_core" / "keyboard_events.py").read_text(encoding="utf-8")
    menu_src = (root / "ui" / "main_window_core" / "menus_toolbars.py").read_text(encoding="utf-8")
    ctrl_src = (root / "ui" / "main_window_core" / "room_view_controls.py").read_text(encoding="utf-8")
    room_src = (root / "ui" / "viewport_core" / "room_render.py").read_text(encoding="utf-8")

    assert "def fit_view(" in cam_src
    assert "fit_aabb_camera_target_and_distance" in cam_src
    assert "def _room_object_bounds(" in room_src
    assert "def _fit_current_view(" in ctrl_src

    # Один QAction с шорткатом "F" в меню «Вид» (без дублирования)
    assert menu_src.count('QKeySequence("F")') == 1
    assert "self.act_fit_view" in menu_src
    assert "self._fit_current_view" in menu_src

    # В keyPressEvent есть обработка Key_F -> fit_view
    assert "Qt.Key.Key_F" in kb_src
    assert "self.fit_view(animate=True)" in kb_src

    # В mouseDoubleClickEvent fit_view вызывается только по MiddleButton, не в ветке LeftButton
    tree = ast.parse(rel_src)
    dbl_fn = next(
        n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "mouseDoubleClickEvent"
    )
    middle_calls_fit = False
    left_calls_fit = False
    for stmt in dbl_fn.body:
        if isinstance(stmt, ast.If):
            cond_src = ast.unparse(stmt.test)
            body_src = "\n".join(ast.unparse(s) for s in stmt.body)
            if "MiddleButton" in cond_src and "fit_view" in body_src:
                middle_calls_fit = True
                assert "_middle_press_pos = None" in body_src
            if "LeftButton" in cond_src and "fit_view" in body_src:
                left_calls_fit = True
    assert middle_calls_fit
    assert not left_calls_fit
