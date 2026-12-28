"""Расширенные интеграционные B-Rep тесты на реальном build123d / OpenCASCADE.

Покрывают инварианты из AGENTS.md §4.3:
- слепые отверстия по всем 3 осям (X/Y/Z) не пробивают деталь насквозь;
- сквозные отверстия вырезают точный объём;
- повороты (Extrinsic.XYZ) не искажают объём пазов и отверстий;
- пересекающиеся паз и отверстие дают стабильный валидный B-Rep и меш;
- касающиеся грань-в-грань панели (стык без врезания) дают объём коллизии 0.0;
- пересечение и разведение повёрнутых панелей;
- параметрический модификатор `rect_cutout` вычитает точный объём выреза.
"""

from __future__ import annotations

import contextlib
import importlib
import math
import sys

import pytest

import tests.conftest  # noqa: F401


@contextlib.contextmanager
def _real_b123d_kernel():
    """Загружает `cad.cad_kernel.CADKernel` и `cad.panel_modifiers_brep` на реальном build123d."""
    saved_b123d = sys.modules.get("build123d")
    saved_kernel = sys.modules.get("cad.cad_kernel")
    saved_mods = sys.modules.get("cad.panel_modifiers_brep")
    try:
        if saved_b123d is not None and not getattr(saved_b123d, "__file__", None):
            sys.modules.pop("build123d", None)

        real_b123d = pytest.importorskip(
            "build123d",
            reason="Real build123d (OpenCASCADE) is required for slow B-Rep tests",
        )
        if not getattr(real_b123d, "__file__", None):
            pytest.skip("build123d is a stub, real OpenCASCADE package is not installed")

        sys.modules.pop("cad.panel_modifiers_brep", None)
        sys.modules.pop("cad.cad_kernel", None)
        importlib.import_module("cad.panel_modifiers_brep")
        cad_kernel_mod = importlib.import_module("cad.cad_kernel")
        cad_kernel_mod.CADKernel.clear_collision_cache()
        yield cad_kernel_mod.CADKernel
    finally:
        if saved_b123d is not None:
            sys.modules["build123d"] = saved_b123d
        if saved_mods is not None:
            sys.modules["cad.panel_modifiers_brep"] = saved_mods
        if saved_kernel is not None:
            sys.modules["cad.cad_kernel"] = saved_kernel
        cad_pkg = sys.modules.get("cad")
        if cad_pkg is not None:
            if saved_mods is not None:
                cad_pkg.panel_modifiers_brep = saved_mods
            if saved_kernel is not None:
                cad_pkg.cad_kernel = saved_kernel


@pytest.mark.slow
@pytest.mark.parametrize(
    ("dims", "hole"),
    [
        ((16.0, 100.0, 100.0), (0.0, 50.0, 50.0, 4.0, 11.0, "X")),
        ((100.0, 16.0, 100.0), (50.0, 0.0, 50.0, 4.0, 11.0, "Y")),
        ((100.0, 100.0, 16.0), (50.0, 50.0, 0.0, 4.0, 11.0, "Z")),
    ],
)
def test_blind_hole_exact_volume_all_axes(dims, hole) -> None:
    """Глухие отверстия по осям X, Y, Z вычитают ровно pi * r^2 * depth без overshoot на дне."""
    w, h, d = dims
    with _real_b123d_kernel() as CADKernel:
        solid = CADKernel.build_panel_solid_data(0.0, 0.0, 0.0, w, h, d, holes=[hole])
        assert solid is not None
        expected = w * h * d - math.pi * (hole[3] ** 2) * hole[4]
        assert abs(float(solid.volume) - expected) < 1.5


@pytest.mark.slow
def test_through_hole_exact_volume() -> None:
    """Сквозное отверстие по всей толщине 18 мм вычитает ровно pi * r^2 * 18."""
    with _real_b123d_kernel() as CADKernel:
        solid = CADKernel.build_panel_solid_data(
            0.0, 0.0, 0.0, 18.0, 120.0, 120.0,
            holes=[(0.0, 60.0, 60.0, 5.0, 18.0, "X")],
        )
        assert solid is not None
        expected = 18.0 * 120.0 * 120.0 - math.pi * (5.0 ** 2) * 18.0
        assert abs(float(solid.volume) - expected) < 1.5


@pytest.mark.slow
def test_rotated_panel_with_groove_and_hole_preserves_volume() -> None:
    """Поворот панели (Extrinsic.XYZ) не искажает объём вычитаемых паза и глухого отверстия."""
    with _real_b123d_kernel() as CADKernel:
        groove = (0.0, 0.0, 10.0, 6.0, 200.0, 4.0)  # объём 6 * 200 * 4 = 4800 мм³
        hole = (0.0, 100.0, 60.0, 4.0, 12.0, "X")    # объём pi * 16 * 12 ≈ 603.19 мм³
        solid_axis = CADKernel.build_panel_solid_data(
            0.0, 0.0, 0.0, 16.0, 200.0, 100.0,
            grooves=[groove], holes=[hole],
        )
        solid_rot = CADKernel.build_panel_solid_data(
            15.0, -20.0, 30.0, 16.0, 200.0, 100.0,
            grooves=[groove], holes=[hole],
            rx=25.0, ry=-35.0, rz=45.0,
        )
        assert solid_axis is not None and solid_rot is not None
        expected = 16.0 * 200.0 * 100.0 - 4800.0 - math.pi * (4.0 ** 2) * 12.0
        assert abs(float(solid_axis.volume) - expected) < 2.0
        assert abs(float(solid_rot.volume) - float(solid_axis.volume)) < 1.0


@pytest.mark.slow
def test_intersecting_hole_and_groove_boolean_stable() -> None:
    """Пересечение паза и отверстия даёт валидный B-Rep и непустую триангуляцию."""
    with _real_b123d_kernel() as CADKernel:
        groove = (0.0, 0.0, 48.0, 6.0, 100.0, 4.0)
        solid_groove_only = CADKernel.build_panel_solid_data(
            0.0, 0.0, 0.0, 16.0, 100.0, 100.0,
            grooves=[groove],
        )
        solid_both = CADKernel.build_panel_solid_data(
            0.0, 0.0, 0.0, 16.0, 100.0, 100.0,
            grooves=[groove],
            holes=[(0.0, 50.0, 50.0, 5.0, 12.0, "X")],
        )
        assert solid_groove_only is not None and solid_both is not None
        assert float(solid_both.volume) < float(solid_groove_only.volume)
        verts, tris, normals = CADKernel.get_render_mesh(solid_both)
        assert len(verts) > 0 and len(tris) > 12 and len(normals) == len(verts)


@pytest.mark.slow
def test_touching_panels_have_zero_collision_volume() -> None:
    """Две панели, состыкованные грань-в-грань без зазора и врезания, не дают ложной коллизии."""
    with _real_b123d_kernel() as CADKernel:
        from models.panel import Panel

        side = Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0, rebuild=False)
        shelf = Panel("Полка", 16.0, 300.0, 0.0, 568.0, 16.0, 500.0, rebuild=False)
        side.solid = CADKernel.build_panel_solid(side)
        shelf.solid = CADKernel.build_panel_solid(shelf)
        side.geometry_pending = False
        shelf.geometry_pending = False

        vol = CADKernel.check_collision(side, shelf)
        assert vol == pytest.approx(0.0, abs=1e-3)


@pytest.mark.slow
def test_rotated_panels_collision_overlap_and_separated() -> None:
    """Повёрнутые на 45° панели: положительный объём при пересечении и 0.0 при разведении."""
    with _real_b123d_kernel() as CADKernel:
        from models.panel import Panel

        p1 = Panel("R1", 0.0, 0.0, 0.0, 100.0, 16.0, 100.0, rz=45.0, rebuild=False)
        p2 = Panel("R2", 10.0, 0.0, 0.0, 100.0, 16.0, 100.0, rz=-45.0, rebuild=False)
        p3 = Panel("R3", 300.0, 0.0, 0.0, 100.0, 16.0, 100.0, rz=-45.0, rebuild=False)
        for p in (p1, p2, p3):
            p.solid = CADKernel.build_panel_solid(p)
            p.geometry_pending = False

        assert CADKernel.check_collision(p1, p2) > 100.0
        assert CADKernel.check_collision(p1, p3) == 0.0


@pytest.mark.slow
def test_panel_rect_cutout_modifier_brep_volume() -> None:
    """Параметрический модификатор rect_cutout (сквозной) вычитает точный объём в B-Rep."""
    with _real_b123d_kernel() as CADKernel:
        from models.panel_modifiers import PanelModifier

        mod = PanelModifier(
            kind="rect_cutout",
            face="Z+",
            anchor="center",
            params={
                "size_u_mm": 60.0,
                "size_v_mm": 40.0,
                "offset_u_mm": 0.0,
                "offset_v_mm": 0.0,
                "corner_radius_mm": 0.0,
                "through": True,
            },
        )
        errors: list[str] = []
        solid = CADKernel.build_panel_solid_data(
            0.0, 0.0, 0.0, 200.0, 150.0, 16.0,
            modifiers=[mod],
            thickness_axis=2,
            modifier_errors_out=errors,
        )
        assert not errors, f"Неожиданные ошибки модификатора: {errors}"
        assert solid is not None
        expected = 200.0 * 150.0 * 16.0 - 60.0 * 40.0 * 16.0
        assert abs(float(solid.volume) - expected) < 2.0
