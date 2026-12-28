# -*- coding: utf-8 -*-
"""Тесты LRU-кэша локальных B-Rep сеток и рёбер (`cad/mesh_cache.py`, `app/geometry_service.py`)."""

from __future__ import annotations

import numpy as np
import pytest

from app.geometry_service import GeometryService, RebuildRunnable
from cad.cad_kernel import CADKernel
from cad.mesh_cache import (
    LocalMeshCache,
    make_local_geometry_key,
    transform_local_edges,
    transform_local_mesh,
)
from models.panel import Panel


class _CapturePool:
    def __init__(self) -> None:
        self.started: list[RebuildRunnable] = []

    def start(self, runnable: RebuildRunnable) -> None:
        self.started.append(runnable)

    def waitForDone(self, _timeout_ms: int = 0) -> bool:
        return True


def test_local_geometry_key_ignores_joint_uid_and_hole_order() -> None:
    """Ключ кэша не зависит от `joint_uid`, порядка отверстий и знака `+X` vs `X`."""
    k1 = make_local_geometry_key(
        16.0,
        720.0,
        560.0,
        0,
        [(10.0, 0.0, 16.0, 6.0, 720.0, 4.0)],
        [
            (0.0, 300.0, 50.0, 3.5, 16.0, "X", "joint-uid-1"),
            (0.0, 300.0, 510.0, 3.5, 16.0, "+X", "joint-uid-1"),
        ],
        [],
    )
    k2 = make_local_geometry_key(
        16.0,
        720.0,
        560.0,
        0,
        [(10.0, 0.0, 16.0, 6.0, 720.0, 4.0)],
        [
            (0.0, 300.0, 510.0, 3.5, 16.0, "X", "joint-uid-999"),
            (0.0, 300.0, 50.0, 3.5, 16.0, "X", "joint-uid-999"),
        ],
        [],
    )
    assert k1 == k2

    # Изменение глубины отверстия меняет ключ
    k3 = make_local_geometry_key(
        16.0,
        720.0,
        560.0,
        0,
        [(10.0, 0.0, 16.0, 6.0, 720.0, 4.0)],
        [
            (0.0, 300.0, 50.0, 3.5, 12.0, "X"),
            (0.0, 300.0, 510.0, 3.5, 16.0, "X"),
        ],
        [],
    )
    assert k1 != k3


def test_local_mesh_cache_lru_eviction() -> None:
    """LRU-кэш вытесняет самую давно использованную запись при превышении max_entries."""
    cache = LocalMeshCache(max_entries=2)
    cache.put(("a",), ("mesh_a",), None)
    cache.put(("b",), ("mesh_b",), None)
    assert cache.get(("a",)) is not None  # обновляет свежесть "a"
    cache.put(("c",), ("mesh_c",), None)  # вытесняет "b"

    assert len(cache) == 2
    assert cache.get(("b",)) is None
    assert cache.get(("a",)) is not None
    assert cache.get(("c",)) is not None
    assert cache.hits == 3
    assert cache.misses == 1


def test_transform_local_mesh_matches_panel_world_corners_with_compound_rotation() -> None:
    """Трансформация локальных вершин и рёбер совпадает с `Panel.world_corners()` (Extrinsic.XYZ)."""
    p = Panel(
        "Наклонная",
        120.0,
        45.0,
        -30.0,
        600.0,
        16.0,
        400.0,
        rx=23.0,
        ry=37.0,
        rz=51.0,
        rebuild=False,
    )
    local_corners = np.array(
        [
            [0.0, 0.0, 0.0],
            [600.0, 0.0, 0.0],
            [600.0, 16.0, 0.0],
            [0.0, 16.0, 0.0],
            [0.0, 0.0, 400.0],
            [600.0, 0.0, 400.0],
            [600.0, 16.0, 400.0],
            [0.0, 16.0, 400.0],
        ],
        dtype=float,
    )
    tris = np.array([[0, 1, 2]], dtype=int)
    normals = np.tile(np.array([[0.0, 1.0, 0.0]], dtype=float), (8, 1))

    v_w, _t_w, n_w = transform_local_mesh(
        (local_corners, tris, normals),
        p.x,
        p.y,
        p.z,
        p.width,
        p.height,
        p.depth,
        p.rx,
        p.ry,
        p.rz,
    )
    e_w = transform_local_edges(
        local_corners.astype(np.float32),
        p.x,
        p.y,
        p.z,
        p.width,
        p.height,
        p.depth,
        p.rx,
        p.ry,
        p.rz,
    )

    expected = np.asarray(p.world_corners(), dtype=float)
    assert np.allclose(v_w, expected, atol=1e-5)
    assert np.allclose(e_w, expected, atol=1e-3)
    # Нормали остаются единичной длины
    assert np.allclose(np.linalg.norm(n_w, axis=1), 1.0, atol=1e-6)


def test_geometry_service_reuses_cached_mesh_for_moved_and_duplicate_panels(monkeypatch) -> None:
    """GeometryService строит локальный B-Rep 1 раз для одинаковых/перемещённых панелей."""
    GeometryService.reset()
    svc = GeometryService.instance()
    pool = _CapturePool()
    svc._pool = pool

    build_calls = 0

    def _fake_build(*_args, **_kwargs):
        nonlocal build_calls
        build_calls += 1
        return "fake_solid"

    fake_mesh = (
        np.array([[0.0, 0.0, 0.0], [16.0, 0.0, 0.0], [16.0, 720.0, 0.0]], dtype=float),
        np.array([[0, 1, 2]], dtype=int),
        np.array([[0.0, 0.0, 1.0], [0.0, 0.0, 1.0], [0.0, 0.0, 1.0]], dtype=float),
    )
    monkeypatch.setattr(CADKernel, "build_panel_solid_data", staticmethod(_fake_build))
    monkeypatch.setattr(CADKernel, "get_render_mesh", staticmethod(lambda _s: fake_mesh))
    monkeypatch.setattr(CADKernel, "get_edge_segments", staticmethod(lambda _s: None))

    try:
        p1 = Panel("Боковина 1", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0, rebuild=False)
        p1.holes = [(0.0, 100.0, 50.0, 4.0, 12.0, "X", "j1")]
        p2 = Panel("Боковина 2", 650.0, 0.0, 0.0, 16.0, 720.0, 500.0, rebuild=False)
        p2.holes = [(0.0, 100.0, 50.0, 4.0, 12.0, "X", "j2")]

        svc.request_rebuild(p1, sync=False)
        svc.request_rebuild(p2, sync=False)
        assert len(pool.started) == 2

        for r in pool.started:
            r.run()
            panel_obj = svc._resolve(r.snap.panel_id)
            if panel_obj is not None and panel_obj.geometry_pending:
                svc._on_finished(r.snap.panel_id, r.snap.generation)

        assert build_calls == 1, "Вторая идентичная панель должна взять сетку из кэша без OCC"
        assert svc._mesh_cache.hits == 1
        assert svc._mesh_cache.misses == 1
        # Вершины p2 сдвинуты на x=650
        assert p2.mesh_data is not None
        assert float(p2.mesh_data[0][0][0]) == pytest.approx(650.0)
    finally:
        GeometryService.reset()
