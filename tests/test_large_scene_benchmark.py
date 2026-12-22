"""Нагрузочный тест большой сцены (30 параметрических шкафов / 150+ панелей).

Проверяет без OpenCASCADE и OpenGL, что базовые операции сцены масштабируются
предсказуемо и не имеют квадратичных провалов или потерь инвариантов:
- сборка и `rebuild()` 30 шкафов с сохранением `uid` панелей;
- пакетный поиск коллизий `CADKernel.find_scene_collisions` (холодный и кэшированный прогон);
- круговое сохранение и загрузка проекта `.ncs` (`save_project` → `load_project`).
"""

from __future__ import annotations

import time
from pathlib import Path

from cad.cad_kernel import CADKernel
from domain.joint import find_joint
from infra.project_io import load_project, save_project
from models.panel import ParametricCabinet


def _build_large_scene(cabinet_count: int = 30) -> list[ParametricCabinet]:
    """Создаёт ряд из `cabinet_count` параметрических корпусов без взаимных коллизий."""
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
        )
        cabinets.append(cab)
    return cabinets


def test_large_scene_rebuild_joints_collisions_and_io(tmp_path: Path) -> None:
    """Сцена из 30 шкафов (180+ панелей): rebuild, стыки, коллизии с LRU-кэшем и save/load."""
    CADKernel.clear_collision_cache()
    cabinets = _build_large_scene(30)
    all_panels = [p for c in cabinets for p in c.panels]
    assert len(all_panels) >= 150

    uids_before = [p.uid for p in all_panels]

    # 1. Массовый rebuild() не теряет uid и укладывается в разумное время
    t0 = time.perf_counter()
    for cab in cabinets:
        cab.width = 620.0
        cab.rebuild()
    dt_rebuild = time.perf_counter() - t0
    assert dt_rebuild < 5.0, f"rebuild() 30 шкафов занял {dt_rebuild:.2f} с"

    all_panels_after = [p for c in cabinets for p in c.panels]
    assert [p.uid for p in all_panels_after] == uids_before

    # 2. Поиск стыков внутри каждого корпуса (боковина <-> крыша/дно/полки)
    t1 = time.perf_counter()
    joints_found = 0
    for cab in cabinets:
        n = len(cab.panels)
        for i in range(n):
            for j in range(i + 1, n):
                if find_joint(cab.panels[i], cab.panels[j]) is not None:
                    joints_found += 1
    dt_joints = time.perf_counter() - t1
    assert joints_found >= 30 * 4
    assert dt_joints < 5.0, f"Поиск стыков по 30 шкафам занял {dt_joints:.2f} с"

    # 3. Пакетный анализ коллизий (холодный и повторный кэшированный прогон)
    t2 = time.perf_counter()
    hits_cold = CADKernel.find_scene_collisions(all_panels_after)
    dt_cold = time.perf_counter() - t2

    t3 = time.perf_counter()
    hits_warm = CADKernel.find_scene_collisions(all_panels_after)
    dt_warm = time.perf_counter() - t3

    assert hits_cold == hits_warm
    assert dt_cold < 5.0, f"Холодный анализ коллизий ({len(all_panels_after)} панелей) занял {dt_cold:.2f} с"
    assert dt_warm < 5.0, f"Кэшированный анализ коллизий занял {dt_warm:.2f} с"

    # 4. Круговая сериализация save_project → load_project
    proj_file = tmp_path / "large_scene.ncs"
    t4 = time.perf_counter()
    save_project(str(proj_file), cabinets, project_name="LargeScene")
    loaded = load_project(str(proj_file))
    dt_io = time.perf_counter() - t4

    assert dt_io < 5.0, f"save+load большой сцены занял {dt_io:.2f} с"
    assert loaded.name == "LargeScene"
    assert len(loaded.blocks) == len(cabinets)
    loaded_uids = [p.uid for b in loaded.blocks for p in b.panels]
    assert loaded_uids == uids_before
