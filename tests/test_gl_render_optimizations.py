"""Юнит-тесты оптимизаций OpenGL-рендера вьюпорта.

Проверяют без реального GPU-контекста (через моки PyOpenGL):
- кэширование позиций uniform-переменных (`_uniform_loc`);
- статический кэш VBO линий рёбер (`StaticLineBatchCache`, `build_panel_edges_cache_key`);
- отложенную сверку GPU-кэша панелей (`_reconcile_panel_gpu` с флагом `_gpu_reconcile_dirty`);
- пакетный solid-проход (`_begin_solid_pass` / `_draw_panel_solid` / `_end_solid_pass`).
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np

from ui.viewport_core import gl_line_cache, gl_resources
from ui.viewport_core.gl_line_cache import (
    StaticLineBatchCache,
    build_panel_edges_cache_key,
    normalize_line_color,
    pack_line_batches,
)
from ui.viewport_core.gl_resources import ViewportGpuMixin


class _DummyViewport(ViewportGpuMixin):
    """Минимальный носитель ViewportGpuMixin для юнит-тестов без QOpenGLWidget."""

    def __init__(self) -> None:
        self._prog_solid = 11
        self._prog_line = 22
        self._mvp = np.eye(4, dtype=np.float32)
        self._light_dir = np.array([0.4, 0.9, 0.6], dtype=np.float32)
        self.rot_x = 25.0
        self.rot_y = -35.0
        self.live_collision_mode = False
        self._live_colliding_panels: set = set()
        self.textures_enabled = False
        self._gl_texture_cache = None
        self.blocks: list = []
        self._panel_gpu: dict[int, dict] = {}
        self._gpu_delete_queue: list[dict] = []
        self._scene_gpu_ids: set[int] = set()
        self._scene_gpu_ids_token = None
        self._uniform_cache: dict[tuple[int, str], int] = {}
        self._gpu_reconcile_dirty = True
        self._solid_pass_active = False
        self._static_line_cache = StaticLineBatchCache()
        self._clip_calls: list[int] = []

    def _apply_clip_plane_uniform(self, prog: int, active_override: bool | None = None) -> None:
        self._clip_calls.append(int(prog))


def _make_fake_panel(
    uid_val: int,
    *,
    x: float = 0.0,
    gen: int = 1,
    holes: int = 0,
) -> SimpleNamespace:
    return SimpleNamespace(
        _gpu_id=uid_val,
        x=x,
        y=0.0,
        z=0.0,
        width=600.0,
        height=720.0,
        depth=16.0,
        color=(0.8, 0.7, 0.6),
        mesh_data=(np.zeros((3, 3), dtype=np.float32), np.array([[0, 1, 2]], dtype=np.int32)),
        edge_data=None,
        geometry_generation=gen,
        geometry_pending=False,
        holes=[(10, 10, 0, 2.5, 12, "Z")] * holes,
        grooves=[],
        pose_key=lambda: (x, 0.0, 0.0, 600.0, 720.0, 16.0, 0.0, 0.0, 0.0),
    )


def test_uniform_loc_caches_per_program_and_resets(monkeypatch) -> None:
    calls: list[tuple[int, str]] = []

    def fake_get_loc(prog: int, name: str) -> int:
        calls.append((int(prog), name))
        return int(prog) * 100 + len(name)

    monkeypatch.setattr(gl_resources, "glGetUniformLocation", fake_get_loc)
    vp = _DummyViewport()

    assert vp._uniform_loc(11, "uMVP") == 1104
    assert vp._uniform_loc(11, "uMVP") == 1104
    assert vp._uniform_loc(22, "uMVP") == 2204
    assert calls == [(11, "uMVP"), (22, "uMVP")]

    vp._uniform_cache.clear()
    assert vp._uniform_loc(11, "uMVP") == 1104
    assert len(calls) == 3


def test_static_line_batch_cache_pack_upload_draw_and_drain(monkeypatch) -> None:
    next_id = iter([101, 202, 303, 404])
    gen_vao = MagicMock(side_effect=lambda _n: next(next_id))
    gen_vbo = MagicMock(side_effect=lambda _n: next(next_id))
    buf_data = MagicMock()
    draw_arrays = MagicMock()

    monkeypatch.setattr(gl_line_cache, "glGenVertexArrays", gen_vao)
    monkeypatch.setattr(gl_line_cache, "glGenBuffers", gen_vbo)
    monkeypatch.setattr(gl_line_cache, "glBindVertexArray", MagicMock())
    monkeypatch.setattr(gl_line_cache, "glBindBuffer", MagicMock())
    monkeypatch.setattr(gl_line_cache, "glBufferData", buf_data)
    monkeypatch.setattr(gl_line_cache, "glEnableVertexAttribArray", MagicMock())
    monkeypatch.setattr(gl_line_cache, "glVertexAttribPointer", MagicMock())
    monkeypatch.setattr(gl_line_cache, "glDrawArrays", draw_arrays)

    c1 = normalize_line_color((0.15, 0.15, 0.15))
    c2 = normalize_line_color((0.95, 0.1, 0.1))
    seg_a = np.array([[0, 0, 0], [10, 0, 0]], dtype=np.float32)
    seg_b = np.array([[0, 10, 0], [10, 10, 0]], dtype=np.float32)
    seg_c = np.array([[0, 0, 10], [10, 0, 10]], dtype=np.float32)

    packed, ranges = pack_line_batches({c1: [seg_a, seg_b], c2: [seg_c]})
    assert packed.shape == (6, 3)
    assert ranges == [(c1, 0, 4), (c2, 4, 2)]

    cache = StaticLineBatchCache()
    key = ("frame_key", 1)
    assert not cache.has_valid_slot("solid", key)

    cache.update_slot("solid", key, {c1: [seg_a, seg_b], c2: [seg_c]})
    assert cache.has_valid_slot("solid", key)
    assert buf_data.call_count == 1

    # Повторный кадр с тем же ключом не вызывает glBufferData
    if not cache.has_valid_slot("solid", key):
        cache.update_slot("solid", key, {c1: [seg_a, seg_b], c2: [seg_c]})
    assert buf_data.call_count == 1

    colors_set: list[tuple[float, ...]] = []
    draws = cache.draw_slot("solid", lambda *c: colors_set.append(c))
    assert draws == 2
    assert colors_set == [c1, c2]
    assert draw_arrays.call_count == 2
    assert draw_arrays.call_args_list[0].args[1:] == (0, 4)
    assert draw_arrays.call_args_list[1].args[1:] == (4, 2)

    entries = cache.drain_gl_entries()
    assert entries == [{"vao": 101, "vbo": 202, "ebo": 0}]
    assert not cache.has_valid_slot("solid", key)

    # reset_without_gl очищает слоты без возврата записей
    cache.update_slot("solid", key, {c1: [seg_a]})
    cache.reset_without_gl()
    assert not cache.has_valid_slot("solid", key)
    assert cache.drain_gl_entries() == []


def test_build_panel_edges_cache_key_detects_changes() -> None:
    p = _make_fake_panel(1, x=0.0, gen=1, holes=0)
    k1 = build_panel_edges_cache_key([(p, (0.15, 0.15, 0.15), True)], lambda obj: obj._gpu_id)
    k2 = build_panel_edges_cache_key([(p, (0.15, 0.15, 0.15), True)], lambda obj: obj._gpu_id)
    assert k1 == k2

    p.geometry_generation = 2
    k3 = build_panel_edges_cache_key([(p, (0.15, 0.15, 0.15), True)], lambda obj: obj._gpu_id)
    assert k3 != k1

    k4 = build_panel_edges_cache_key([(p, (0.95, 0.1, 0.1), True)], lambda obj: obj._gpu_id)
    assert k4 != k3


def test_reconcile_panel_gpu_skips_when_clean_and_cleans_when_dirty() -> None:
    vp = _DummyViewport()
    p1 = _make_fake_panel(10)
    p2 = _make_fake_panel(20)
    vp.blocks = [SimpleNamespace(panels=[p1])]
    vp._panel_gpu = {
        10: {"vao": 1, "vbo": 2, "ebo": 3, "count": 3},
        20: {"vao": 4, "vbo": 5, "ebo": 6, "count": 3},
    }

    # Когда флаг сброшен — сверка пропускается
    vp._gpu_reconcile_dirty = False
    vp._reconcile_panel_gpu()
    assert 20 in vp._panel_gpu
    assert vp._gpu_delete_queue == []

    # После _rebuild_scene_gpu_ids флаг поднимается и осиротевшая панель удаляется
    vp._rebuild_scene_gpu_ids()
    assert vp._gpu_reconcile_dirty is True
    vp._reconcile_panel_gpu()
    assert vp._gpu_reconcile_dirty is False
    assert list(vp._panel_gpu.keys()) == [10]
    assert vp._gpu_delete_queue == [{"vao": 4, "vbo": 5, "ebo": 6}]

    # force=True выполняет сверку даже при сброшенном флаге
    vp.blocks = [SimpleNamespace(panels=[p2])]
    vp._reconcile_panel_gpu(force=True)
    assert vp._panel_gpu == {}
    assert len(vp._gpu_delete_queue) == 2


def test_solid_pass_batches_shader_and_lights_once_for_multiple_panels(monkeypatch) -> None:
    use_prog = MagicMock()
    draw_elements = MagicMock()
    lights_mock = MagicMock(
        return_value=((0.1, 0.2, 0.3), (-0.1, 0.2, 0.3), (0.0, 0.0, 1.0))
    )

    monkeypatch.setattr(gl_resources, "glEnable", MagicMock())
    monkeypatch.setattr(gl_resources, "glDisable", MagicMock())
    monkeypatch.setattr(gl_resources, "glPolygonOffset", MagicMock())
    monkeypatch.setattr(gl_resources, "glUseProgram", use_prog)
    monkeypatch.setattr(gl_resources, "glGetUniformLocation", lambda _p, _n: 1)
    monkeypatch.setattr(gl_resources, "glUniformMatrix4fv", MagicMock())
    monkeypatch.setattr(gl_resources, "glUniform3f", MagicMock())
    monkeypatch.setattr(gl_resources, "glUniform1f", MagicMock())
    monkeypatch.setattr(gl_resources, "glUniform1i", MagicMock())
    monkeypatch.setattr(gl_resources, "glBindVertexArray", MagicMock())
    monkeypatch.setattr(gl_resources, "glDrawElements", draw_elements)
    monkeypatch.setattr(gl_resources.gl_render_params, "compute_camera_studio_lights", lights_mock)

    vp = _DummyViewport()
    panels = [_make_fake_panel(i) for i in (1, 2, 3)]
    monkeypatch.setattr(vp, "_upload_panel_gpu", lambda p: {"vao": p._gpu_id, "count": 36})

    vp._begin_solid_pass()
    try:
        for p in panels:
            vp._draw_panel_solid(p, is_selected=False, alpha=1.0)
    finally:
        vp._end_solid_pass()

    # Шейдер активирован 1 раз и сброшен 1 раз; свет вычислен 1 раз; draw — 3 раза
    assert use_prog.call_args_list == [((11,), {}), ((0,), {})]
    assert lights_mock.call_count == 1
    assert vp._clip_calls == [11]
    assert draw_elements.call_count == 3

    # Одиночный вызов вне прохода работает автономно
    use_prog.reset_mock()
    lights_mock.reset_mock()
    draw_elements.reset_mock()
    vp._clip_calls.clear()

    vp._draw_panel_solid(panels[0], is_selected=True, alpha=0.5)
    assert use_prog.call_args_list == [((11,), {}), ((0,), {})]
    assert lights_mock.call_count == 1
    assert vp._clip_calls == [11]
    assert draw_elements.call_count == 1


def test_properties_dock_reuses_panel_widgets_and_caches_catalog() -> None:
    """Переключение между панелями переиспользует комбобоксы и не перечитывает SQLite-каталог."""
    from PyQt6.QtWidgets import QApplication
    from models.panel import Panel
    from ui.panels.properties_panel import PropertiesDock

    _app = QApplication.instance() or QApplication([])

    mat_calls = 0
    edge_calls = 0

    class _FakeCatalog:
        def __init__(self) -> None:
            self.revision = 1
            self._mats = [
                SimpleNamespace(id="m1", material_type="ldsp", thickness_mm=16.0, name="Белый", display_name="Белый 16"),
                SimpleNamespace(id="m2", material_type="ldsp", thickness_mm=16.0, name="Дуб", display_name="Дуб 16"),
            ]
            self._edges = [
                SimpleNamespace(id="e1", display_name="ПВХ Белый", thickness_mm=0.4),
                SimpleNamespace(id="e2", display_name="ПВХ Дуб", thickness_mm=2.0),
            ]

        def list_materials(self, *, active_only: bool = True):
            nonlocal mat_calls
            mat_calls += 1
            return list(self._mats)

        def default_material(self):
            return self._mats[0]

        def list_edge_bands(self):
            nonlocal edge_calls
            edge_calls += 1
            return list(self._edges)

    fake_cat = _FakeCatalog()
    dock = PropertiesDock(context=SimpleNamespace(catalog=fake_cat))
    # Сбрасываем счётчики после первичной инициализации встроенных панелей
    mat_calls = 0
    edge_calls = 0

    p1 = Panel("Боковина", 0, 0, 0, 16, 720, 560, thickness_axis=0)
    p1.material_id = "m1"
    p1.edges = {"top": "e1", "bottom": "", "left": "", "right": "e2"}

    p2 = Panel("Полка", 16, 300, 0, 568, 16, 540, thickness_axis=1)
    p2.material_id = "m2"
    p2.edges = {"top": "e2", "bottom": "e1", "left": "missing_edge", "right": ""}

    dock.show_object_properties(p1)
    assert mat_calls == 1
    assert edge_calls == 1
    mat_combo_1 = dock.table.cellWidget(1, 1)
    edge_top_1 = dock._panel_edge_combos["top"]

    # Переключение на вторую панель не дергает каталог и не пересоздаёт комбобоксы
    dock.show_object_properties(p2)
    assert mat_calls == 1
    assert edge_calls == 1
    assert dock.table.cellWidget(1, 1) is mat_combo_1
    assert dock._panel_edge_combos["top"] is edge_top_1
    assert dock.table.item(0, 1).text() == "Полка"
    assert dock._panel_mat_combo.currentData() == "m2"
    assert dock._panel_edge_combos["top"].currentData() == "e2"
    assert dock._panel_edge_combos["left"].currentData() == "missing_edge"

    # При росте ревизии каталога списки перезагружаются
    fake_cat.revision = 2
    dock.show_object_properties(p1)
    assert mat_calls == 2
    assert edge_calls == 2
    assert dock._panel_mat_combo.currentData() == "m1"
    assert dock._panel_edge_combos["left"].currentData() == ""


def test_catalog_service_increments_revision_on_commit(tmp_path) -> None:
    """CatalogService увеличивает revision при открытии, коммите и откате."""
    from infra.catalog.catalog_service import CatalogService

    svc = CatalogService(tmp_path / "catalog.db")
    assert svc.revision == 0
    svc.open()
    rev_after_open = svc.revision
    assert rev_after_open > 0
    svc.commit()
    assert svc.revision == rev_after_open + 1
    svc.rollback()
    assert svc.revision == rev_after_open + 2
    svc.close()
    assert svc.revision == rev_after_open + 3

