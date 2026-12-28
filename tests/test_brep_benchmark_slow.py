# -*- coding: utf-8 -*-
"""Нагрузочный B-Rep-бенчмарк на реальном build123d / OpenCASCADE (M4).

В отличие от `tests/test_large_scene_benchmark.py` (который проверяет Python-логику
без OpenCASCADE), этот модуль измеряет реальные характеристики производительности:
- пересчёт стыков и присадки (`apply_joints_in_blocks`);
- время блокировки UI-потока при постановке пакета панелей с отверстиями/пазами
  в асинхронную пересборку (`GeometryService.request_rebuild(..., sync=False)`);
- реальное время построения B-Rep (`build_panel_solid_data`), триангуляции
  (`get_render_mesh`) и извлечения рёбер (`get_edge_segments`) на панелях с отверстиями и пазами;
- холодный и кэшированный поиск коллизий (`find_scene_collisions`) на реальных B-Rep телах.

По умолчанию в CI используется 10 шкафов (60 панелей с пазами и присадкой).
Для расширенного прогона можно задать `NESTCRAFT_BENCH_CABINETS=30` (180 панелей).
"""

from __future__ import annotations

import contextlib
import importlib
import logging
import os
import sys
import time

import pytest

import tests.conftest  # noqa: F401
from app.geometry_service import GeometryService, RebuildRunnable
from domain.joint import JointRecord, apply_joints_in_blocks, find_joint
from models.panel import Panel, ParametricCabinet

_log = logging.getLogger("nestcraft.bench.brep")


@contextlib.contextmanager
def _real_b123d_kernel():
    """Загружает `cad.cad_kernel` и `cad.panel_modifiers_brep` на реальном build123d."""
    saved_b123d = sys.modules.get("build123d")
    saved_kernel = sys.modules.get("cad.cad_kernel")
    saved_mods = sys.modules.get("cad.panel_modifiers_brep")
    try:
        if saved_b123d is not None and not getattr(saved_b123d, "__file__", None):
            sys.modules.pop("build123d", None)

        real_b123d = pytest.importorskip(
            "build123d",
            reason="Real build123d (OpenCASCADE) is required for slow B-Rep benchmark",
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


class _CapturingPool:
    """Синхронный сборщик задач QThreadPool для замера чистого UI-thread dispatch time."""

    def __init__(self) -> None:
        self.queue: list[RebuildRunnable] = []

    def start(self, runnable: RebuildRunnable) -> None:
        self.queue.append(runnable)

    def waitForDone(self, _timeout_ms: int = 0) -> bool:
        return True


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return ordered[idx]


def _build_drilled_scene(cabinet_count: int) -> tuple[list[ParametricCabinet], list[Panel]]:
    """Создаёт `cabinet_count` шкафов с пазами под ХДФ и стыками конфирматов по всем контактам."""
    cabinets: list[ParametricCabinet] = []
    for idx in range(cabinet_count):
        cab = ParametricCabinet(
            name=f"Шкаф_{idx + 1}",
            x=idx * 650.0,
            y=0.0,
            z=0.0,
            width=600.0,
            height=720.0,
            depth=500.0,
            thickness=16.0,
            shelves_count=2,
            has_groove=True,
        )
        # Добавляем стыки на все касающиеся пары внутри корпуса
        n = len(cab.panels)
        for i in range(n):
            for j in range(i + 1, n):
                pa, pb = cab.panels[i], cab.panels[j]
                if find_joint(pa, pb) is not None:
                    cab.joints.append(
                        JointRecord(
                            panel_a_uid=pa.uid,
                            panel_b_uid=pb.uid,
                            preset_id="confirmat_3",
                        )
                    )
        cabinets.append(cab)

    all_panels = [p for c in cabinets for p in c.panels]
    return cabinets, all_panels


@pytest.mark.slow
def test_real_brep_scene_benchmark_ui_dispatch_worker_and_collisions(monkeypatch) -> None:
    """Замеряет реальный B-Rep, UI-thread dispatch, apply_joints и коллизии на сцене с присадкой."""
    import app.geometry_service as gs_mod

    cab_count = max(2, int(os.environ.get("NESTCRAFT_BENCH_CABINETS", "10")))

    with _real_b123d_kernel() as real_kernel:
        monkeypatch.setattr(gs_mod, "CADKernel", real_kernel)
        GeometryService.reset()
        svc = GeometryService.instance()
        pool = _CapturingPool()
        svc._pool = pool

        try:
            cabinets, panels = _build_drilled_scene(cab_count)
            assert len(panels) >= cab_count * 5

            # 1. Массовый пересчёт стыков (генерация отверстий) без блокирующего B-Rep
            t_j0 = time.perf_counter()
            apply_joints_in_blocks(cabinets, rebuild_geometry=False)
            dt_joints_ms = (time.perf_counter() - t_j0) * 1000.0

            total_holes = sum(len(p.holes) for p in panels)
            total_grooves = sum(len(p.grooves) for p in panels)
            panels_with_features = sum(1 for p in panels if p.holes or p.grooves or p.modifiers)
            assert total_holes > 0
            assert panels_with_features > 0

            # 2. Замер UI-thread dispatch time (постановка всех панелей с features в async-пул)
            pool.queue.clear()
            ui_dispatch_ms: list[float] = []
            t_ui_total0 = time.perf_counter()
            for p in panels:
                t0 = time.perf_counter()
                svc.request_rebuild(p, sync=False)
                ui_dispatch_ms.append((time.perf_counter() - t0) * 1000.0)
            dt_ui_total_ms = (time.perf_counter() - t_ui_total0) * 1000.0
            ui_p95_ms = _percentile(ui_dispatch_ms, 95.0)

            assert len(pool.queue) == len(panels), (
                "Все панели (включая панели с отверстиями и пазами) должны уходить в async-пул"
            )

            # 3. Выполнение всех B-Rep задач воркера (Box + пазы + отверстия + mesh + edges)
            worker_panel_ms: list[float] = []
            t_w_total0 = time.perf_counter()
            for runnable in pool.queue:
                t0 = time.perf_counter()
                runnable.run()
                # В режиме без Qt-цикла DirectConnection мог не сработать — доприменяем вручную
                panel_obj = svc._resolve(runnable.snap.panel_id)
                if panel_obj is not None and panel_obj.geometry_pending:
                    svc._on_finished(runnable.snap.panel_id, runnable.snap.generation)
                worker_panel_ms.append((time.perf_counter() - t0) * 1000.0)
            dt_worker_total_ms = (time.perf_counter() - t_w_total0) * 1000.0
            worker_p95_ms = _percentile(worker_panel_ms, 95.0)

            assert all(not p.geometry_pending for p in panels)
            assert all(p.mesh_data is not None for p in panels)

            # 4. Поиск коллизий на реальных B-Rep телах (добавляем 1 намеренное пересечение)
            probe = Panel(
                "Пробник_коллизии",
                10.0,
                100.0,
                100.0,
                50.0,
                50.0,
                50.0,
                rebuild=False,
            )
            panels_for_col = [*panels, probe]

            real_kernel.clear_collision_cache()
            t_c0 = time.perf_counter()
            hits_cold = real_kernel.find_scene_collisions(panels_for_col)
            dt_col_cold_ms = (time.perf_counter() - t_c0) * 1000.0

            t_c1 = time.perf_counter()
            hits_warm = real_kernel.find_scene_collisions(panels_for_col)
            dt_col_warm_ms = (time.perf_counter() - t_c1) * 1000.0

            assert len(hits_cold) >= 1, "Намеренное пересечение с пробником должно обнаруживаться"
            assert len(hits_warm) == len(hits_cold)

            _log.info(
                "BREP BENCH (%d cab, %d panels, %d holes, %d grooves): "
                "apply_joints=%.1f ms | ui_dispatch_total=%.1f ms (p95=%.2f ms) | "
                "worker_brep_total=%.1f ms (avg=%.1f ms, p95=%.1f ms) | "
                "collision_cold=%.1f ms | collision_warm=%.1f ms",
                cab_count,
                len(panels),
                total_holes,
                total_grooves,
                dt_joints_ms,
                dt_ui_total_ms,
                ui_p95_ms,
                dt_worker_total_ms,
                dt_worker_total_ms / max(1, len(panels)),
                worker_p95_ms,
                dt_col_cold_ms,
                dt_col_warm_ms,
            )

            # Бюджеты производительности:
            # UI-поток не должен блокироваться B-Rep (p95 на постановку 1 панели < 15 мс)
            assert ui_p95_ms < 15.0, f"UI dispatch p95 слишком высок: {ui_p95_ms:.2f} мс"
            assert dt_ui_total_ms < 500.0, f"Суммарный UI dispatch слишком долог: {dt_ui_total_ms:.1f} мс"
            # Кэшированные коллизии должны быть существенно быстрее холодных
            assert dt_col_warm_ms < 250.0, f"Кэшированный поиск коллизий слишком долог: {dt_col_warm_ms:.1f} мс"
        finally:
            GeometryService.reset()
