# -*- coding: utf-8 -*-
"""Тесты Пакет 1 улучшений 3D-движка (ревизия 0.0.19):
- Привязанный к камере студийный свет (Key + Fill + Ambient) и разделение тонов взаимно перпендикулярных граней
- Адаптивные плоскости отсечения z_near / z_far (высокая точность буфера глубины вблизи и отсутствие клиппинга вдали)
- Шейдер _SOLID_FS со стабилизацией нормалей (dFdx/dFdy) и аппаратным Polygon Offset
"""
from __future__ import annotations

import os
import unittest

from cad import math3d
from ui import gl_render_params


class TestRenderEngineV019(unittest.TestCase):
    def test_orthogonal_faces_part_in_light(self):
        """Как в faces_part_in_light из QymCAD: три видимые ортогональные грани панели
        при изометрических и рабочих ракурсах камеры всегда имеют различную яркость."""
        camera_angles = [
            (25.0, -35.0),
            (30.0, 45.0),
            (20.0, 135.0),
            (35.0, -125.0),
            (-25.0, 40.0),
        ]
        normals = [
            (1.0, 0.0, 0.0),
            (0.0, 1.0, 0.0),
            (0.0, 0.0, 1.0),
        ]
        for rx, ry in camera_angles:
            key_dir, fill_dir, view_dir = gl_render_params.compute_camera_studio_lights(rx, ry)
            # Ориентируем нормали трёх ортогональных граней лицом к камере
            visible_normals = []
            for nx, ny, nz in normals:
                dot_v = nx * view_dir[0] + ny * view_dir[1] + nz * view_dir[2]
                if dot_v >= 0.0:
                    visible_normals.append((nx, ny, nz))
                else:
                    visible_normals.append((-nx, -ny, -nz))

            lumas = []
            for n in visible_normals:
                r, g, b = gl_render_params.shade_face_studio(n, key_dir, fill_dir, view_dir, (0.8, 0.8, 0.8))
                luma = 0.299 * r + 0.587 * g + 0.114 * b
                lumas.append(luma)

            # Каждая пара из трёх видимых ортогональных граней должна заметно отличаться по тону
            diff_01 = abs(lumas[0] - lumas[1])
            diff_12 = abs(lumas[1] - lumas[2])
            diff_02 = abs(lumas[0] - lumas[2])
            self.assertGreater(
                min(diff_01, diff_12, diff_02),
                0.035,
                f"Грани сливаются по тону при камере ({rx}, {ry}): lumas={lumas}",
            )

    def test_opposite_faces_differ_in_tone(self):
        """Противоположные грани (+N и -N) больше не имеют идентичной яркости (как было при abs(dot))."""
        key_dir, fill_dir, view_dir = gl_render_params.compute_camera_studio_lights(25.0, -35.0)
        front = gl_render_params.shade_face_studio((0.0, 1.0, 0.0), key_dir, fill_dir, view_dir)
        back = gl_render_params.shade_face_studio((0.0, -1.0, 0.0), key_dir, fill_dir, view_dir)
        self.assertGreater(abs(front[0] - back[0]), 0.15)

    def test_adaptive_clip_planes_precision_and_far_range(self):
        """Адаптивный расчёт z_near / z_far сужает диапазон на ближнем зуме и расширяет для далёких деталей."""
        # Ближний план (осмотр крепежа с расстояния 300 мм)
        z_near_close, z_far_close = gl_render_params.compute_adaptive_clip_planes(
            zoom=-300.0, is_ortho=False, scene_radius=800.0
        )
        self.assertGreaterEqual(z_near_close, 1.0)
        ratio_close = z_far_close / z_near_close
        # Раньше фиксированный диапазон 10..50000 давал ratio = 5000; теперь существенно плотнее
        self.assertLess(ratio_close, 1200.0)

        # Огромная сцена (детали разнесены на 40 метров)
        z_near_far, z_far_far = gl_render_params.compute_adaptive_clip_planes(
            zoom=-15000.0, is_ortho=False, scene_radius=45000.0
        )
        self.assertGreater(z_far_far, 100000.0)
        self.assertGreater(z_near_far, 50.0)

        # Ортографическая проекция — симметричный охват при 3-аргументном вызове
        ortho_near, ortho_far = gl_render_params.compute_adaptive_clip_planes(
            zoom=-1800.0, is_ortho=True, scene_radius=2000.0
        )
        self.assertEqual(ortho_near, -ortho_far)
        self.assertGreaterEqual(ortho_far, 2000.0)

        # Сферический fallback при камере снаружи сферы подтягивает z_near к передней границе
        z_near_ext, z_far_ext = gl_render_params.compute_adaptive_clip_planes(
            zoom=-5000.0, is_ortho=False, scene_radius=1000.0
        )
        self.assertGreater(z_near_ext, 2500.0)
        self.assertLess(z_far_ext / z_near_ext, 3.0)

    def test_view_space_depth_bounds_and_tight_clip_planes(self):
        """Точный обжим z_near / z_far по view_matrix: высокая точность Z-буфера снаружи,
        безопасный пол внутри шкафа, невырожденный Persp<->Ortho переход и учёт OBB повёрнутых деталей.
        """
        import numpy as np
        from models.panel import Panel
        from ui.viewcube import ORTHO_HALF_TAN, blend_projection_matrices

        Panel._controller_unbound = True
        try:
            # Стандартный корпус 600×720×560 у начала координат + скрытая панель вдалеке
            p_left = Panel("Левая", 0.0, 0.0, 0.0, 16.0, 720.0, 560.0, rebuild=False)
            p_right = Panel("Правая", 584.0, 0.0, 0.0, 16.0, 720.0, 560.0, rebuild=False)
            p_hidden = Panel("Скрытая", 50000.0, 0.0, 0.0, 16.0, 720.0, 560.0, rebuild=False)
            p_hidden.visible = False

            # Камера в изометрии на zoom=-1800, наведена на центр корпуса (300, 360, 280)
            rot = math3d.mul(math3d.rotate_x(25.0), math3d.rotate_y(-35.0))
            center_v = rot @ np.array([300.0, 360.0, 280.0, 1.0], dtype=float)
            view = math3d.mul(
                math3d.translate(-float(center_v[0]), -float(center_v[1]), -1800.0),
                rot,
            )

            bounds = gl_render_params.compute_scene_view_depth_bounds([p_left, p_right, p_hidden], view)
            self.assertIsNotNone(bounds)
            d_min, d_max = bounds
            # Скрытая панель на x=50000 не должна влиять; d_min/d_max совпадают с точным перебором всех углов
            all_ds = []
            for p in (p_left, p_right):
                for c in p.world_corners():
                    vpt = view @ np.array([float(c[0]), float(c[1]), float(c[2]), 1.0], dtype=float)
                    all_ds.append(-float(vpt[2]))
            self.assertAlmostEqual(d_min, min(all_ds), places=3)
            self.assertAlmostEqual(d_max, max(all_ds), places=3)
            self.assertGreater(d_min, 700.0)
            self.assertLess(d_max, 2800.0)

            z_near, z_far = gl_render_params.compute_adaptive_clip_planes(
                zoom=-1800.0, is_ortho=False, scene_radius=1200.0, view_depth_bounds=bounds
            )
            # Ни одна видимая вершина не обрезается, при этом отношение z_far/z_near < 4 (против >40 раньше)
            self.assertLess(z_near, d_min - 35.0)
            self.assertGreater(z_far, d_max + 150.0)
            self.assertLess(z_far / z_near, 4.0)

            # Повёрнутая на 45° деталь: OBB-проекция через world_corners() точнее, чем грубый AABB
            p_rot = Panel("Диагональ", 0.0, 0.0, 0.0, 16.0, 100.0, 600.0, rebuild=False)
            p_rot.ry = 45.0
            view_front = math3d.translate(0.0, 0.0, -2000.0)
            rot_bounds = gl_render_params.compute_scene_view_depth_bounds([p_rot], view_front)
            self.assertIsNotNone(rot_bounds)
            corners = p_rot.world_corners()
            expected_ds = [2000.0 - float(c[2]) for c in corners]
            self.assertAlmostEqual(rot_bounds[0], min(expected_ds), places=3)
            self.assertAlmostEqual(rot_bounds[1], max(expected_ds), places=3)

            # Камера внутри шкафа (d_min < 0 < d_max): z_near строго положительный и держит max_depth_ratio
            z_near_in, z_far_in = gl_render_params.compute_adaptive_clip_planes(
                zoom=-120.0, is_ortho=False, view_depth_bounds=(-250.0, 900.0), max_depth_ratio=5000.0
            )
            self.assertGreaterEqual(z_near_in, 0.5)
            self.assertGreater(z_far_in, 900.0)
            self.assertLessEqual(z_far_in / z_near_in, 5000.0 + 1e-6)

            # Вся геометрия за спиной камеры (d_max <= 0): валидный положительный frustum
            z_near_back, z_far_back = gl_render_params.compute_adaptive_clip_planes(
                zoom=-500.0, is_ortho=False, view_depth_bounds=(-1200.0, -50.0)
            )
            self.assertGreater(z_near_back, 0.0)
            self.assertGreater(z_far_back, z_near_back)

            # Ортографический режим с view_depth_bounds: плотный охват без обрезки, даже если d_min < 0
            o_near, o_far = gl_render_params.compute_adaptive_clip_planes(
                zoom=-1200.0, is_ortho=True, view_depth_bounds=(-400.0, 1600.0)
            )
            self.assertLess(o_near, -400.0)
            self.assertGreater(o_far, 1600.0)
            self.assertLess(o_far - o_near, 4000.0)

            # Плавный переход Persp <-> Ortho: раздельные (z_near_p, z_far_p) и (z_near_o, z_far_o)
            # гарантируют отсутствие обрезки и инверсии на всех шагах анимации ortho_blend ∈ [0..1]
            z_np, z_fp = gl_render_params.compute_adaptive_clip_planes(
                zoom=-1800.0, is_ortho=False, view_depth_bounds=bounds
            )
            z_no, z_fo = gl_render_params.compute_adaptive_clip_planes(
                zoom=-1800.0, is_ortho=True, view_depth_bounds=bounds
            )
            scale = 1800.0 * ORTHO_HALF_TAN
            aspect = 16.0 / 9.0
            proj_p = math3d.perspective(45.0, aspect, z_np, z_fp)
            proj_o = math3d.ortho(-scale * aspect, scale * aspect, -scale, scale, z_no, z_fo)
            for b in (0.0, 0.25, 0.5, 0.75, 1.0):
                proj_b = blend_projection_matrices(proj_p, proj_o, b, -1800.0)
                for d_sample in (d_min, 0.5 * (d_min + d_max), d_max):
                    clip = proj_b @ np.array([0.0, 0.0, -d_sample, 1.0], dtype=float)
                    self.assertGreater(float(clip[3]), 0.0)
                    ndc_z = float(clip[2]) / float(clip[3])
                    self.assertGreaterEqual(ndc_z, -1.0)
                    self.assertLessEqual(ndc_z, 1.0)
        finally:
            Panel._controller_unbound = False

    def test_viewport_shader_has_studio_lights_and_polygon_offset(self):
        """Проверяем наличие dFdx/dFdy, uKeyDir/uFillDir, _scene_bounding_radius по self.blocks и _apply_studio_light_uniforms."""
        ui_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "ui",
        )
        vp_core_dir = os.path.join(ui_dir, "viewport_core")
        vp_paths = [os.path.join(ui_dir, "viewport.py")] + sorted(
            os.path.join(vp_core_dir, fn)
            for fn in os.listdir(vp_core_dir)
            if fn.endswith(".py")
        )
        srcs = []
        for p in vp_paths:
            with open(p, "r", encoding="utf-8") as f:
                srcs.append((p, f.read()))
        src = "\n".join(text for _, text in srcs)
        self.assertIn("cross(dFdx(vPos), dFdy(vPos))", src)
        self.assertIn("uniform vec3 uKeyDir;", src)
        self.assertIn("uniform vec3 uFillDir;", src)
        self.assertIn("def _apply_studio_light_uniforms", src)
        self.assertIn("compute_adaptive_clip_planes", src)
        self.assertIn("def _scene_view_depth_bounds", src)
        self.assertIn("view_depth_bounds=", src)
        self.assertIn('blocks = getattr(self, "blocks", None)', src)
        self.assertIn("def panels(self)", src)
        # Пакет 3: Screen-Space BBox Cull, кэш точек привязки и удержание VAO/VBO без мигания
        self.assertIn("def _panel_within_screen_radius", src)
        self.assertIn("p.snap_cache_token(label_prefix)", src)
        self.assertIn('entry["dirty"] = True', src)
        self.assertIn('entry.get("pose") == pose', src)
        # Пакет 2: Сечение 3D-вида (GL_CLIP_DISTANCE0) + Призраки окружения (Isolate / Ghost Others)
        self.assertIn("GL_CLIP_DISTANCE0", src)
        self.assertIn("gl_ClipDistance[0] = dot(vec4(aPos, 1.0), uClipPlane);", src)
        self.assertIn("def toggle_section_mode", src)
        self.assertIn("def toggle_ghost_others_mode", src)
        self.assertIn("def _draw_section_plane_gizmo", src)
        # Умные поля ввода с формулами + Тянуть грань в 3D (Direct Face Push-Pull)
        self.assertIn("def _panel_face_handles", src)
        self.assertIn("def _panel_face_corners_world", src)
        self.assertIn("def _find_face_handle", src)
        self.assertIn("def _cursor_on_face_axis", src)
        self.assertIn("def _apply_face_push_pull", src)
        self.assertIn("def _corner_active_axes_and_dirs", src)
        self.assertIn("def _apply_corner_push_pull", src)
        self.assertIn("def _pick_closest_resize_or_face_handle", src)
        self.assertIn("def _camera_axes", src)
        self.assertIn("def _find_magnetic_snap_point", src)
        self.assertNotIn("def _face_to_face_snap", src)

        import ast

        vp_methods: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
        for p, text in srcs:
            tree = ast.parse(text, filename=p)
            for n in tree.body:
                if isinstance(n, ast.ClassDef) and (n.name == "Viewport3D" or n.name.startswith("Viewport")):
                    for m in n.body:
                        if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            vp_methods[m.name] = m
        qt_inherited = {"devicePixelRatioF", "width", "height", "update", "setFocus", "setCursor", "unsetCursor"}
        for mname in (
            "_camera_axes",
            "_apply_axis_lock",
            "_view_plane_axes",
            "_view_plane_normal_axis",
            "_find_magnetic_snap_point",
            "_find_target_snap_point",
            "_cursor_on_face_axis",
            "_apply_corner_push_pull",
        ):
            fn = vp_methods[mname]
            for node in ast.walk(fn):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "self"
                ):
                    attr = node.func.attr
                    self.assertIn(
                        attr,
                        set(vp_methods) | qt_inherited,
                        f"Метод Viewport3D.{mname} вызывает несуществующий self.{attr}",
                    )

    def test_smart_formula_evaluator_v019(self):
        """Проверяем безопасное вычисление арифметических формул и контекстных переменных детали (w, h, d, t, cur)."""
        from domain.formula import context_vars_from_object, eval_math_expression, is_formula_text
        from models.panel import Panel

        self.assertEqual(eval_math_expression("600 - 32"), 568.0)
        self.assertEqual(eval_math_expression("720 / 3"), 240.0)
        self.assertEqual(eval_math_expression("(800 - 3 * 16) / 2"), 376.0)
        self.assertEqual(eval_math_expression("= 568,5 + 15,5"), 584.0)
        self.assertEqual(eval_math_expression("+= 50", current_value=400.0), 450.0)
        self.assertEqual(eval_math_expression("-= 32", current_value=600.0), 568.0)
        self.assertEqual(eval_math_expression("*= 2", current_value=150.0), 300.0)
        self.assertEqual(eval_math_expression("/= 2", current_value=500.0), 250.0)
        self.assertTrue(is_formula_text("600 - 32"))
        self.assertTrue(is_formula_text("+= 50"))
        self.assertFalse(is_formula_text("568"))

        Panel._controller_unbound = True
        try:
            p = Panel("Полка", 16.0, 350.0, 0.0, 568.0, 16.0, 540.0, rebuild=False)
            p.thickness_axis = 1
            ctx = context_vars_from_object(p, current_value=p.width)
            self.assertEqual(ctx["w"], 568.0)
            self.assertEqual(ctx["t"], 16.0)
            self.assertEqual(eval_math_expression("w - 2 * t", variables=ctx), 536.0)
            self.assertEqual(eval_math_expression("cur + t", variables=ctx, current_value=568.0), 584.0)
        finally:
            Panel._controller_unbound = False

    def test_face_push_pull_handles_and_resize_v019(self):
        """Проверяем расчёт центров граней compute_panel_face_handles и растяжение compute_face_push_pull_box / compute_corner_push_pull_box."""
        from models.panel import Panel

        Panel._controller_unbound = True
        try:
            p = Panel("Полка", 16.0, 350.0, 0.0, 568.0, 16.0, 500.0, rebuild=False)
            p.thickness_axis = 1

            handles = math3d.compute_panel_face_handles(p)
            # Ось толщины Y (1) пропускается -> остаётся 4 рабочих торца: (-X), (+X), (-Z), (+Z)
            face_ids = [h[0] for h in handles]
            self.assertEqual(face_ids, [(0, 0), (0, 1), (2, 0), (2, 1)])

            orig_box = (p.x, p.y, p.z, p.width, p.height, p.depth)
            # Вытягивание правого торца (+X, face_id=(0, 1)) до длины 600 мм (левый торец x=16.0 остаётся на месте)
            nx, ny, nz, nw, nh, nd = math3d.compute_face_push_pull_box(orig_box, (0, 1), 600.0, panel=p)
            self.assertAlmostEqual(nx, 16.0)
            self.assertAlmostEqual(nw, 600.0)
            self.assertAlmostEqual(ny, 350.0)
            self.assertAlmostEqual(nh, 16.0)

            # Вытягивание левого торца (-X, face_id=(0, 0)) наружу до длины 584 мм (правый торец x+w=584.0 неподвижен, x -> 0.0)
            nx2, ny2, nz2, nw2, nh2, nd2 = math3d.compute_face_push_pull_box(orig_box, (0, 0), 584.0, panel=p)
            self.assertAlmostEqual(nx2, 0.0)
            self.assertAlmostEqual(nw2, 584.0)
            self.assertAlmostEqual(nx2 + nw2, 584.0)

            # Вытягивание за угол (0, 1, 1) — левый передний угол полки (-X, +Z):
            # правый торец x+w=584.0 и задний торец z=0.0 остаются неподвижными, толщина Y=16.0 не меняется
            cx1, cy1, cz1, cw1, ch1, cd1 = math3d.compute_corner_push_pull_box(
                orig_box, (0, 1, 1), {0: 584.0, 1: 999.0, 2: 560.0}, panel=p
            )
            self.assertAlmostEqual(cx1, 0.0)
            self.assertAlmostEqual(cw1, 584.0)
            self.assertAlmostEqual(cx1 + cw1, 584.0)
            self.assertAlmostEqual(cy1, 350.0)
            self.assertAlmostEqual(ch1, 16.0)
            self.assertAlmostEqual(cz1, 0.0)
            self.assertAlmostEqual(cd1, 560.0)

            # Вытягивание за угол повёрнутой детали (rz = 45°): противоположный угол в мире остаётся строго на месте
            p_rot = Panel("Полка 45", 100.0, 200.0, 30.0, 400.0, 300.0, 16.0, rebuild=False)
            p_rot.thickness_axis = 2
            p_rot.rz = 45.0
            rot_orig = (p_rot.x, p_rot.y, p_rot.z, p_rot.width, p_rot.height, p_rot.depth)
            fixed_before = p_rot.local_to_world(400.0, 0.0, 16.0)  # противоположный углу (0, 1, 1) по X и Y
            rx, ry, rz, rw, rh, rd = math3d.compute_corner_push_pull_box(
                rot_orig, (0, 1, 1), {0: 520.0, 1: 380.0}, panel=p_rot
            )
            p_rot.x, p_rot.y, p_rot.z, p_rot.width, p_rot.height, p_rot.depth = rx, ry, rz, rw, rh, rd
            fixed_after = p_rot.local_to_world(520.0, 0.0, 16.0)
            for a, b in zip(fixed_before, fixed_after):
                self.assertAlmostEqual(a, b, places=5)
        finally:
            Panel._controller_unbound = False

    def test_section_clip_plane_and_axis_bounds_v019(self):
        """Проверяем расчёт плоскости сечения compute_section_clip_plane, фильтр point_passes_clip_plane и габариты compute_scene_axis_bounds."""
        from models.panel import Panel

        # По умолчанию (flip=False) оставляем область coord <= offset: -coord + offset >= 0
        plane_z = math3d.compute_section_clip_plane("Z", 300.0, flip=False)
        self.assertEqual(plane_z, (0.0, 0.0, -1.0, 300.0))
        self.assertTrue(math3d.point_passes_clip_plane(100.0, 200.0, 150.0, plane_z))
        self.assertTrue(math3d.point_passes_clip_plane(100.0, 200.0, 300.0, plane_z))
        self.assertFalse(math3d.point_passes_clip_plane(100.0, 200.0, 420.0, plane_z))

        # При flip=True оставляем область coord >= offset: +coord - offset >= 0
        plane_z_flip = math3d.compute_section_clip_plane("Z", 300.0, flip=True)
        self.assertEqual(plane_z_flip, (0.0, 0.0, 1.0, -300.0))
        self.assertFalse(math3d.point_passes_clip_plane(100.0, 200.0, 150.0, plane_z_flip))
        self.assertTrue(math3d.point_passes_clip_plane(100.0, 200.0, 420.0, plane_z_flip))

        Panel._controller_unbound = True
        try:
            p1 = Panel("Левая", 0.0, 0.0, 0.0, 16.0, 720.0, 560.0, rebuild=False)
            p2 = Panel("Правая", 584.0, 0.0, 0.0, 16.0, 720.0, 560.0, rebuild=False)
            self.assertEqual(math3d.compute_scene_axis_bounds([p1, p2], "X"), (0.0, 600.0))
            self.assertEqual(math3d.compute_scene_axis_bounds([p1, p2], "Y"), (0.0, 720.0))
            self.assertEqual(math3d.compute_scene_axis_bounds([p1, p2], "Z"), (0.0, 560.0))
        finally:
            Panel._controller_unbound = False

    def test_panel_spatial_and_snap_cache_v019(self):
        """Проверяем кэширование world_corners(), pose_key(), snap_cache_token() и инвалидацию при rebuild_geometry()."""
        from models.panel import Panel

        Panel._controller_unbound = True
        try:
            p = Panel("Боковина", 10, 20, 30, 16, 720, 560, rebuild=False)
            c1 = p.world_corners()
            self.assertEqual(len(c1), 8)
            self.assertEqual(p._corners_cache_key, p.pose_key())
            # Повторный вызов возвращает данные из кэша по тому же ключу
            c2 = p.world_corners()
            self.assertEqual(c1, c2)

            tok1 = p.snap_cache_token("Боковина")
            p.holes.append((8.0, 100.0, 50.0, 3.5, 16.0, "X"))
            tok2 = p.snap_cache_token("Боковина")
            self.assertNotEqual(tok1, tok2)

            p._snap_cache_key = tok2
            p._snap_cache_data = [("dummy",)]
            p.rebuild_geometry()
            self.assertIsNone(p._snap_cache_key)
            self.assertIsNone(p._snap_cache_data)
            self.assertIsNone(p._corners_cache_key)
        finally:
            Panel._controller_unbound = False

    def test_live_panel_collisions_v019(self):
        """Проверяем быстрый расчёт 3D-пересечений find_live_panel_collisions (касание 0 мм не является коллизией, врезание возвращает бокс пересечения)."""
        from models.panel import Panel

        Panel._controller_unbound = True
        try:
            # Левая стойка [0..16] и полка [16..584] ровно встык — коллизий быть не должно
            left = Panel("Боковина Л", 0.0, 0.0, 0.0, 16.0, 720.0, 560.0, rebuild=False)
            shelf_touch = Panel("Полка встык", 16.0, 350.0, 0.0, 568.0, 16.0, 540.0, rebuild=False)
            hits_touch = math3d.find_live_panel_collisions([left, shelf_touch])
            self.assertEqual(len(hits_touch), 0)

            # Полка врезается в левую боковину на 8 мм (x=8.0 -> бокс пересечения x=8, y=350, z=0, w=8, h=16, d=540)
            shelf_overlap = Panel("Полка с врезанием", 8.0, 350.0, 0.0, 568.0, 16.0, 540.0, rebuild=False)
            hits_overlap = math3d.find_live_panel_collisions([left, shelf_overlap])
            self.assertEqual(len(hits_overlap), 1)
            pa, pb, ibox, vol = hits_overlap[0]
            self.assertIs(pa, left)
            self.assertIs(pb, shelf_overlap)
            self.assertEqual(ibox, (8.0, 350.0, 0.0, 8.0, 16.0, 540.0))
            self.assertAlmostEqual(vol, 8.0 * 16.0 * 540.0)
        finally:
            Panel._controller_unbound = False

    def test_mirror_panel_and_linear_array_v019(self):
        """Проверяем зеркальное копирование детали (с отражением кромок, пазов и сверловки) и линейный массив (шаг, просвет, деление проёма)."""
        from cad.array_mirror import (
            build_linear_array_panels,
            build_mirror_panel,
            compute_mirror_plane_coord,
        )
        from models.panel import Block, Panel

        Panel._controller_unbound = True
        try:
            blk = Block("Корпус 600", "1", "01.00")
            blk.x = 0.0
            blk.width = 600.0
            left_side = Panel("Боковина левая", 0.0, 0.0, 0.0, 16.0, 720.0, 560.0, rebuild=False)
            left_side.edges = {"left": "ПВХ 2 мм", "right": "ПВХ 0.4 мм", "front": "ПВХ 2 мм"}
            left_side.holes = [(16.0, 100.0, 50.0, 4.0, 12.0, "-X")]
            left_side.grooves = [{"face": "right", "axis": "Y", "offset": 20.0, "width": 4.0, "depth": 8.0}]
            blk.add_panel(left_side)

            plane_x = compute_mirror_plane_coord(left_side, "X", "cabinet", block=blk)
            self.assertAlmostEqual(plane_x, 300.0)

            right_side = build_mirror_panel(
                left_side,
                axis="X",
                plane_coord=plane_x,
                new_name="Боковина правая",
                new_pos_num="1.2",
                mirror_features=True,
            )
            # X: 2*300 - (0 + 16) = 584 мм; для боковины 16×720×560 ось X — толщина,
            # поэтому кромки по периметру Y/Z (left/right, top/bottom) не переворачиваются
            self.assertAlmostEqual(right_side.x, 584.0)
            self.assertEqual(right_side.edges.get("left"), "ПВХ 2 мм")
            self.assertEqual(right_side.edges.get("right"), "ПВХ 0.4 мм")
            # Отверстие на x=16 со стороны -X отражается в x=0 со стороны +X
            self.assertEqual(right_side.holes[0][0], 0.0)
            self.assertEqual(right_side.holes[0][5], "+X")
            # Паз на правой грани отражается на левую грань
            self.assertEqual(right_side.grooves[0]["face"], "left")

            # Линейный массив полок: 3 полки в проёме 688 мм (равные ниши по высоте)
            base_shelf = Panel("Полка", 16.0, 0.0, 0.0, 568.0, 16.0, 540.0, rebuild=False)
            shelves_span = build_linear_array_panels(
                base_shelf,
                axis="Y",
                count=3,
                mode="divide_span",
                value=688.0,
                include_ends=False,
            )
            self.assertEqual(len(shelves_span), 3)
            # Просвет одной ниши: (688 - 3 * 16) / 4 = 640 / 4 = 160 мм -> шаги: 160, 336, 512
            self.assertAlmostEqual(shelves_span[0].y, 160.0)
            self.assertAlmostEqual(shelves_span[1].y, 336.0)
            self.assertAlmostEqual(shelves_span[2].y, 512.0)

            # Линейный массив с чистым просветом 200 мм (шаг = 200 + 16 = 216 мм)
            shelves_gap = build_linear_array_panels(
                base_shelf,
                axis="Y",
                count=2,
                mode="clear_gap",
                value=200.0,
            )
            self.assertEqual(len(shelves_gap), 2)
            self.assertAlmostEqual(shelves_gap[0].y, 216.0)
            self.assertAlmostEqual(shelves_gap[1].y, 432.0)
        finally:
            Panel._controller_unbound = False

    def test_ortho_2d_drag_preserves_depth_axis(self):
        """В 2D-видах (Спереди, Слева, Сверху/Снизу) перетаскивание детали не уносит её вдоль оси глубины камеры."""
        import numpy as np

        # 1. Вид Спереди (XY, normal_axis=2): origin на z_near = +8000 мм, луч смотрит вдоль -Z
        base_front = np.array([100.0, 350.0, 560.0], dtype=float)
        origin_front = np.array([280.0, 420.0, 8000.0], dtype=float)
        ray_front = np.array([0.0, 0.0, -1.0], dtype=float)
        target_front, desc_front = math3d.project_ray_to_drag_plane(
            origin_front,
            ray_front,
            base_front,
            is_ortho=True,
            normal_axis=2,
            camera_forward=ray_front,
        )
        self.assertEqual(desc_front, "Плоскость 2D-вида")
        self.assertAlmostEqual(float(target_front[0]), 280.0)
        self.assertAlmostEqual(float(target_front[1]), 420.0)
        self.assertAlmostEqual(float(target_front[2]), 560.0)

        delta_front = math3d.constrain_drag_delta_to_view(
            target_front - base_front,
            axis_lock=None,
            is_ortho=True,
            normal_axis=2,
        )
        self.assertAlmostEqual(float(delta_front[0]), 180.0)
        self.assertAlmostEqual(float(delta_front[1]), 70.0)
        self.assertAlmostEqual(float(delta_front[2]), 0.0)

        # Даже если в 2D-виде курсор примагнитился к точке задней стенки (Z=0), смещение по Z строго 0
        snapped_back_wall = np.array([220.0, 390.0, 0.0], dtype=float)
        delta_snapped = math3d.constrain_drag_delta_to_view(
            snapped_back_wall - base_front,
            axis_lock=None,
            is_ortho=True,
            normal_axis=2,
        )
        self.assertAlmostEqual(float(delta_snapped[0]), 120.0)
        self.assertAlmostEqual(float(delta_snapped[1]), 40.0)
        self.assertAlmostEqual(float(delta_snapped[2]), 0.0)

        # 2. Вид Слева (ZY, normal_axis=0): origin на x_near = -8000 мм, луч вдоль +X
        base_left = np.array([16.0, 500.0, 200.0], dtype=float)
        origin_left = np.array([-8000.0, 620.0, 340.0], dtype=float)
        ray_left = np.array([1.0, 0.0, 0.0], dtype=float)
        target_left, _ = math3d.project_ray_to_drag_plane(
            origin_left,
            ray_left,
            base_left,
            is_ortho=True,
            normal_axis=0,
            camera_forward=ray_left,
        )
        self.assertAlmostEqual(float(target_left[0]), 16.0)
        self.assertAlmostEqual(float(target_left[1]), 620.0)
        self.assertAlmostEqual(float(target_left[2]), 340.0)

        # 3. Вид Сверху (XZ, normal_axis=1): верхняя крышка на высоте Y=1800 мм остаётся на Y=1800 мм (не падает на пол Y=0)
        base_top = np.array([300.0, 1800.0, 250.0], dtype=float)
        origin_top = np.array([450.0, 8000.0, 310.0], dtype=float)
        ray_top = np.array([0.0, -1.0, 0.0], dtype=float)
        target_top, _ = math3d.project_ray_to_drag_plane(
            origin_top,
            ray_top,
            base_top,
            is_ortho=True,
            normal_axis=1,
            camera_forward=ray_top,
        )
        self.assertAlmostEqual(float(target_top[0]), 450.0)
        self.assertAlmostEqual(float(target_top[1]), 1800.0)
        self.assertAlmostEqual(float(target_top[2]), 310.0)

        # 4. В 3D-виде (is_ortho=False) при захвате полки на высоте Y=1500 мм свободное движение идёт в плоскости Y=1500 мм
        base_3d = np.array([200.0, 1500.0, 250.0], dtype=float)
        origin_3d = np.array([350.0, 2000.0, 1250.0], dtype=float)
        ray_3d = np.array([0.0, -0.5, -1.0], dtype=float)
        target_3d, desc_3d = math3d.project_ray_to_drag_plane(
            origin_3d,
            ray_3d,
            base_3d,
            is_ortho=False,
            normal_axis=None,
            camera_forward=ray_3d,
        )
        self.assertEqual(desc_3d, "Свободное перемещение")
        self.assertAlmostEqual(float(target_3d[1]), 1500.0)
        self.assertAlmostEqual(float(target_3d[0]), 350.0)
        self.assertAlmostEqual(float(target_3d[2]), 250.0)

    def test_toggleable_magnetic_snap_replaces_face_to_face(self):
        """Кнопка «Магнит» (face_snap_enabled) с SVG-иконкой включает и отключает магнитную привязку для перемещения и растягивания."""
        root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        mw_files = [os.path.join(root_dir, "ui", "main_window.py")]
        core_dir = os.path.join(root_dir, "ui", "main_window_core")
        if os.path.isdir(core_dir):
            for fname in sorted(os.listdir(core_dir)):
                if fname.endswith(".py"):
                    mw_files.append(os.path.join(core_dir, fname))
        mw_chunks = []
        for fpath in mw_files:
            with open(fpath, "r", encoding="utf-8") as f:
                mw_chunks.append(f.read())
        mw_src = "\n".join(mw_chunks)
        self.assertIn('QAction("Магнит", self)', mw_src)
        self.assertIn("tool_magnet.svg", mw_src)
        self.assertNotIn("📐 Грань↔грань", mw_src)


if __name__ == "__main__":
    unittest.main()
