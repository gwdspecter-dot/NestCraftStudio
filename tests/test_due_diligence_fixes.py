# -*- coding: utf-8 -*-
"""Тесты на исправления по итогам технического аудита (C1/H3, C2, H1).

1. C1/H3: `GeometryService.request_rebuild(panel, sync=False)` отправляет панели
   с отверстиями/пазами/обработками в фоновый пул, а не блокирует UI-поток.
2. C2: единый канонический контракт осей отверстий (`X` | `Y` | `Z`) между
   `cad/array_mirror.py` и `cad/cad_kernel.py`.
3. H1: валидация положительных и конечных габаритов на границе `Panel` и `CADKernel`.
"""

from __future__ import annotations

import math

import pytest

from app.geometry_service import GeometryService, RebuildRunnable
from cad.array_mirror import _mirror_panel_holes, build_mirror_panel
from cad.cad_kernel import CADKernel, normalize_hole_axis, parse_hole_axis
from models.panel import Panel
from models.panel_modifiers import PanelModifier


class _FakePool:
    """Минимальная заглушка QThreadPool для проверки асинхронной постановки задач."""

    def __init__(self) -> None:
        self.started: list[RebuildRunnable] = []

    def start(self, runnable: RebuildRunnable) -> None:
        self.started.append(runnable)

    def waitForDone(self, _timeout_ms: int = 0) -> bool:
        return True


def test_geometry_service_uses_async_pool_for_panels_with_features(monkeypatch) -> None:
    """C1/H3: панель с отверстиями/пазами/обработками при sync=False идёт в пул, а не в UI-поток."""
    GeometryService.reset()
    svc = GeometryService.instance()
    fake_pool = _FakePool()
    svc._pool = fake_pool

    sync_calls: list[tuple] = []
    orig_build = CADKernel.build_panel_solid_data

    def _spy_build(*args, **kwargs):
        sync_calls.append((args, kwargs))
        return orig_build(*args, **kwargs)

    monkeypatch.setattr(CADKernel, "build_panel_solid_data", staticmethod(_spy_build))

    try:
        panel = Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0, rebuild=False)
        panel.holes = [(0.0, 50.0, 50.0, 4.0, 12.0, "X")]
        panel.grooves = [(10.0, 0.0, 16.0, 6.0, 720.0, 4.0)]
        panel.modifiers = [
            PanelModifier(
                kind="groove",
                face="X+",
                mode="edge",
                edge_side="v0",
                params={"width_mm": 4.0, "depth_mm": 6.0, "offset_mm": 16.0},
            )
        ]

        svc.request_rebuild(panel, sync=False)

        assert len(sync_calls) == 0, "B-Rep не должен выполняться синхронно при sync=False"
        assert len(fake_pool.started) == 1, "Задача должна быть поставлена в фоновый пул"
        assert panel.geometry_pending is True

        # Прогоняем поставленную задачу воркера и применяем результат на UI
        runnable = fake_pool.started[0]
        runnable.run()
        svc._on_finished(runnable.snap.panel_id, runnable.snap.generation)

        assert len(sync_calls) == 1
        assert panel.geometry_pending is False
        assert panel.mesh_data is not None

        # Явный sync=True по-прежнему выполняет пересборку синхронно
        svc.request_rebuild(panel, sync=True)
        assert len(sync_calls) == 2
        assert len(fake_pool.started) == 1
        assert panel.geometry_pending is False
    finally:
        GeometryService.reset()


def test_parse_and_normalize_hole_axis() -> None:
    """C2: разбор осей корректно выделяет каноническую ось и направление (±1)."""
    assert parse_hole_axis("X") == ("X", 1)
    assert parse_hole_axis("+X") == ("X", 1)
    assert parse_hole_axis("-X") == ("X", -1)
    assert parse_hole_axis(" y ") == ("Y", 1)
    assert parse_hole_axis("-y") == ("Y", -1)
    assert parse_hole_axis("+Z") == ("Z", 1)
    assert parse_hole_axis("") == ("Z", 1)
    assert normalize_hole_axis("-X") == "X"


def test_mirror_holes_preserves_signed_axis_semantics_and_unsigned_depth() -> None:
    """C2: зеркало корректно отражает и беззнаковые ('X'), и знаковые ('+X'/'-X') оси."""
    # Беззнаковое глухое отверстие от X=0 глубиной 10 мм → [6..16]
    unsigned_mir = _mirror_panel_holes(
        [(0.0, 100.0, 50.0, 4.0, 10.0, "X")],
        axis="X",
        dims=(16.0, 720.0, 500.0),
    )
    assert unsigned_mir[0][0] == pytest.approx(6.0, abs=1e-4)
    assert unsigned_mir[0][5] == "X"

    # Знаковое отверстие от грани X=16 внутрь (-X) → отражается в грань X=0 внутрь (+X)
    signed_mir = _mirror_panel_holes(
        [(16.0, 100.0, 50.0, 4.0, 10.0, "-X")],
        axis="X",
        dims=(16.0, 720.0, 500.0),
    )
    assert signed_mir[0][0] == pytest.approx(0.0, abs=1e-4)
    assert signed_mir[0][5] == "+X"


def test_cad_kernel_rotates_and_positions_cylinder_for_signed_hole_axes(monkeypatch) -> None:
    """C2: CADKernel.build_panel_solid_data обрабатывает +X/-X/+Y/-Y как X/Y с учётом знака."""
    import cad.cad_kernel as ck

    rot_calls: list[tuple[float, float, float]] = []
    pos_calls: list[tuple[float, float, float]] = []
    orig_rot = ck.Rot
    orig_pos = ck.Pos

    def _spy_rot(rx: float, ry: float, rz: float):
        rot_calls.append((rx, ry, rz))
        return orig_rot(rx, ry, rz)

    def _spy_pos(px: float, py: float, pz: float):
        pos_calls.append((px, py, pz))
        return orig_pos(px, py, pz)

    monkeypatch.setattr(ck, "Rot", _spy_rot)
    monkeypatch.setattr(ck, "Pos", _spy_pos)

    CADKernel.build_panel_solid_data(
        0.0,
        0.0,
        0.0,
        16.0,
        200.0,
        200.0,
        holes=[
            (0.0, 50.0, 50.0, 4.0, 10.0, "+X"),   # start=0 (on face → -0.5), end=10
            (16.0, 80.0, 50.0, 4.0, 10.0, "-X"),  # start=6, end=16 (on face → +0.5), px=6
            (8.0, 0.0, 50.0, 4.0, 10.0, "+Y"),    # start=0 (on face → -0.5)
            (8.0, 200.0, 50.0, 4.0, 10.0, "-Y"),  # start=190, end=200 (on face → +0.5), py=190
            (8.0, 50.0, 0.0, 4.0, 10.0, "+Z"),    # start=0 (on face → -0.5)
        ],
    )

    assert rot_calls == [(0, 90, 0), (0, 90, 0), (-90, 0, 0), (-90, 0, 0)]
    # Первые 5 Pos — цилиндры отверстий, последний Pos(0,0,0) — перенос панели
    hole_positions = pos_calls[:5]
    assert hole_positions[0] == pytest.approx((-0.5, 50.0, 50.0))
    assert hole_positions[1] == pytest.approx((6.0, 80.0, 50.0))
    assert hole_positions[2] == pytest.approx((8.0, -0.5, 50.0))
    assert hole_positions[3] == pytest.approx((8.0, 190.0, 50.0))
    assert hole_positions[4] == pytest.approx((8.0, 50.0, -0.5))


def test_mirror_then_cad_kernel_drills_expected_axis(monkeypatch) -> None:
    """C2 regression: зеркалирование отверстия со знаковой осью корректно проходит через CADKernel."""
    import cad.cad_kernel as ck

    rot_calls: list[tuple[float, float, float]] = []
    orig_rot = ck.Rot

    def _spy_rot(rx: float, ry: float, rz: float):
        rot_calls.append((rx, ry, rz))
        return orig_rot(rx, ry, rz)

    monkeypatch.setattr(ck, "Rot", _spy_rot)

    src = Panel("Стойка", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0, rebuild=False)
    src.holes = [(16.0, 50.0, 50.0, 4.0, 12.0, "-X")]
    mirrored = build_mirror_panel(src, axis="X", mode="custom", custom_coord=300.0, rebuild=False)

    assert mirrored.holes[0][0] == pytest.approx(0.0, abs=1e-4)
    assert mirrored.holes[0][5] == "+X"

    CADKernel.build_panel_solid(mirrored)
    assert rot_calls == [(0, 90, 0)]


@pytest.mark.parametrize(
    "w,h,d",
    [
        (0.0, 720.0, 500.0),
        (-16.0, 720.0, 500.0),
        (16.0, 0.0, 500.0),
        (16.0, 720.0, -5.0),
        (math.nan, 720.0, 500.0),
        (16.0, math.inf, 500.0),
    ],
)
def test_panel_rejects_non_positive_or_non_finite_dimensions(w: float, h: float, d: float) -> None:
    """H1: Panel отклоняет нулевые, отрицательные и нечисловые габариты на границе модели."""
    with pytest.raises(ValueError):
        Panel("Невалидная", 0.0, 0.0, 0.0, w, h, d, rebuild=False)


@pytest.mark.parametrize(
    "w,h,d",
    [
        (0.0, 720.0, 500.0),
        (-10.0, 720.0, 500.0),
        (16.0, math.nan, 500.0),
        (16.0, 720.0, math.inf),
    ],
)
def test_cad_kernel_rejects_non_positive_or_non_finite_dimensions(w: float, h: float, d: float) -> None:
    """H1: CADKernel.build_panel_solid_data отклоняет вырожденные габариты до вызова OCC Box."""
    with pytest.raises(ValueError):
        CADKernel.build_panel_solid_data(0.0, 0.0, 0.0, w, h, d)


def test_cad_kernel_batch_cut_falls_back_to_sequential_on_occ_error(monkeypatch) -> None:
    """При ошибке batch solid.cut(*cutters) ядро безопасно откатывается на поштучное вычитание."""
    import cad.cad_kernel as ck

    sub_calls: list[object] = []

    class _FakeSolid:
        def __init__(self, *_a, **_kw) -> None:
            pass

        def cut(self, *_cutters):
            raise RuntimeError("OCC batch boolean failure")

        def __sub__(self, other):
            sub_calls.append(other)
            return self

        def __rmul__(self, _other):
            return self

    monkeypatch.setattr(ck, "Box", _FakeSolid)

    res = CADKernel.build_panel_solid_data(
        0.0,
        0.0,
        0.0,
        16.0,
        200.0,
        200.0,
        holes=[
            (0.0, 50.0, 50.0, 4.0, 10.0, "X"),
            (0.0, 100.0, 50.0, 4.0, 10.0, "X"),
        ],
    )
    assert res is not None
    assert len(sub_calls) == 2
