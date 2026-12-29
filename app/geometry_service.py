"""B-Rep rebuild: фоновый QThreadPool (1 поток) для асинхронной пересборки геометрии панелей."""

from __future__ import annotations

import threading
import weakref
from dataclasses import dataclass, field
from typing import Any, Optional

from infra._qt_compat import (
    HAS_PYQT as _HAS_PYQT,
    QObject,
    QRunnable,
    QThreadPool,
    pyqtSignal,
    pyqtSlot,
)
from cad.cad_kernel import CADKernel, OCC_LOCK as _OCC_LOCK
from cad.mesh_cache import (
    LocalMeshCache,
    make_local_geometry_key,
    transform_local_edges,
    transform_local_mesh,
)
from infra.logging_setup import get_logger

_log = get_logger("geometry")

def _detach_mesh(mesh):
    """Копия mesh в numpy/list без ссылок на OCC (безопасно между потоками)."""
    if mesh is None:
        return None
    np: Any
    try:
        import numpy as np
    except ImportError:
        np = None
    if not isinstance(mesh, (tuple, list)) or len(mesh) < 2:
        return None
    verts, tris = mesh[0], mesh[1]
    normals = mesh[2] if len(mesh) > 2 else None
    if np is not None:
        verts = np.array(verts, dtype=float, copy=True)
        tris = np.array(tris, dtype=int, copy=True)
        if normals is not None:
            normals = np.array(normals, dtype=float, copy=True)
            return verts, tris, normals
        return verts, tris
    # pure python fallback
    verts = [tuple(map(float, v)) for v in verts]
    tris = [tuple(map(int, t)) for t in tris]
    if normals is not None:
        normals = [tuple(map(float, n)) for n in normals]
        return verts, tris, normals
    return verts, tris


def _detach_edge_data(edge_data):
    """Копия массива B-Rep сегментов рёбер без ссылок на OCC (безопасно между потоками)."""
    if edge_data is None:
        return None
    np: Any
    try:
        import numpy as np
    except ImportError:
        np = None
    if len(edge_data) < 2:
        return None
    if np is not None:
        return np.array(edge_data, dtype=np.float32, copy=True)
    return [tuple(map(float, p)) for p in edge_data]





@dataclass
class PanelSnapshot:
    """Снимок параметров панели для worker (без живых ссылок OCC)."""
    panel_id: int
    generation: int
    x: float
    y: float
    z: float
    width: float
    height: float
    depth: float
    grooves: list = field(default_factory=list)
    holes: list = field(default_factory=list)
    modifiers: list = field(default_factory=list)
    thickness_axis: int = 0
    rx: float = 0.0
    ry: float = 0.0
    rz: float = 0.0


class RebuildRunnable(QRunnable):
    """Считает B-Rep + mesh в фоне; результат шлёт сигналами GeometryService (main thread)."""

    def __init__(self, snap: PanelSnapshot, service: "GeometryService"):
        super().__init__()
        self.snap = snap
        self._service = service
        self.setAutoDelete(True)

    def run(self):
        s = self.snap
        if not self._service.is_generation_current(s.panel_id, s.generation):
            return
        try:
            # Весь OCC (solid + tessellate) только в этом потоке; в UI уходит копия mesh.
            has_features = bool(s.grooves or s.holes or s.modifiers)
            cache_key = make_local_geometry_key(
                s.width,
                s.height,
                s.depth,
                s.thickness_axis,
                s.grooves,
                s.holes,
                s.modifiers,
            )
            cached = self._service._mesh_cache.get(cache_key)
            if cached is not None:
                local_mesh, local_edges, mod_errors = cached
            else:
                mod_errors = []
                with _OCC_LOCK:
                    solid = CADKernel.build_panel_solid_data(
                        0.0,
                        0.0,
                        0.0,
                        s.width,
                        s.height,
                        s.depth,
                        s.grooves,
                        s.holes,
                        0.0,
                        0.0,
                        0.0,
                        modifiers=s.modifiers,
                        thickness_axis=s.thickness_axis,
                        modifier_errors_out=mod_errors,
                    )
                    local_mesh = _detach_mesh(CADKernel.get_render_mesh(solid))
                    local_edges = (
                        _detach_edge_data(CADKernel.get_edge_segments(solid))
                        if has_features
                        else None
                    )
                    # solid не передаём между потоками — OCC thread-affine
                if GeometryService._is_non_empty_mesh(local_mesh):
                    self._service._mesh_cache.put(cache_key, local_mesh, local_edges, mod_errors)

            mesh = transform_local_mesh(
                local_mesh, s.x, s.y, s.z, s.width, s.height, s.depth, s.rx, s.ry, s.rz
            )
            edge_data = (
                transform_local_edges(
                    local_edges, s.x, s.y, s.z, s.width, s.height, s.depth, s.rx, s.ry, s.rz
                )
                if has_features
                else None
            )
            self._service.store_rebuild_result(
                s.panel_id, s.generation, mesh, None, mod_errors, edge_data=edge_data
            )
            if _qt_obj_alive(self._service):
                try:
                    self._service.worker_finished.emit(s.panel_id, s.generation)
                except RuntimeError as emit_err:
                    _log.warning("worker_finished emit skipped: %s", emit_err)
        except Exception as e:
            _log.exception("B-Rep rebuild failed panel_id=%s gen=%s", s.panel_id, s.generation)
            if _qt_obj_alive(self._service):
                try:
                    self._service.worker_failed.emit(s.panel_id, s.generation, str(e))
                except RuntimeError as emit_err:
                    _log.warning("worker_failed emit skipped: %s", emit_err)



def _qt_obj_alive(obj: Any) -> bool:
    """True, если обёртка PyQt6 всё ещё связана с живым C++-объектом."""
    if obj is None:
        return False
    try:
        from PyQt6 import sip

        return not sip.isdeleted(obj)
    except Exception as exc:
        _log.debug("sip.isdeleted unavailable: %s", exc)
    # headless / без sip: считаем живым
    return True


class GeometryService(QObject):
    """Синглтон: ставит rebuild в пул, применяет результат на UI-потоке."""

    # Внутренние сигналы (worker → UI): только POD — без OCC-объектов в очереди Qt
    worker_finished = pyqtSignal(int, int)  # panel_id, gen
    worker_failed = pyqtSignal(int, int, str)

    # Публичные
    panel_geometry_updated = pyqtSignal(object)  # Panel
    rebuild_failed = pyqtSignal(object, str)  # Panel | None, message

    _instance: Optional["GeometryService"] = None

    def __init__(self, parent=None):
        # Всегда parent=None: процессный синглтон не должен умирать вместе
        # с временным QApplication из GUI-тестов (иначе «wrapped C/C++ object … deleted»).
        super().__init__()
        self._pool: QThreadPool | None
        if _HAS_PYQT:
            # Отдельный пул на 1 поток: OCC нельзя гонять параллельно
            self._pool = QThreadPool(self)
            self._pool.setMaxThreadCount(1)
            self._pool.setObjectName("NestCraftBRepPool")
        else:
            self._pool = None
        self._panel_refs: dict[int, weakref.ref] = {}
        self._panel_refs_lock = threading.Lock()
        self._next_panel_token: int = 1
        self._result_store: dict[tuple[int, int], tuple[Any, Any, list[str], Any]] = {}
        self._result_lock = threading.Lock()
        self._mesh_cache = LocalMeshCache(max_entries=256)

        self.worker_finished.connect(self._on_finished)
        self.worker_failed.connect(self._on_failed)

    def store_rebuild_result(
        self,
        panel_id: int,
        generation: int,
        mesh,
        solid,
        modifier_errors: list[str] | None = None,
        *,
        edge_data=None,
    ) -> None:
        with self._result_lock:
            self._result_store[(int(panel_id), int(generation))] = (
                mesh,
                solid,
                list(modifier_errors or ()),
                edge_data,
            )

    def take_rebuild_result(self, panel_id: int, generation: int):
        with self._result_lock:
            return self._result_store.pop((int(panel_id), int(generation)), None)

    def _safe_emit(self, signal, *args) -> None:
        """emit с защитой от уже удалённого C++-объекта (тесты / shutdown)."""
        if not _qt_obj_alive(self):
            _log.warning("GeometryService C++ object deleted — skip emit")
            return
        try:
            signal.emit(*args)
        except RuntimeError as e:
            # «wrapped C/C++ object of type GeometryService has been deleted»
            _log.warning("GeometryService emit failed: %s", e)

    @classmethod
    def instance(cls) -> "GeometryService":
        inst = cls._instance
        if inst is not None and not _qt_obj_alive(inst):
            # Зомби после уничтожения QApplication-родителя (старые версии) или deleteLater
            cls._instance = None
            inst = None
        if inst is None:
            # parent всегда None — см. __init__
            inst = GeometryService(None)
            cls._instance = inst
        return inst

    @classmethod
    def reset(cls) -> None:
        """Сброс синглтона (unit-тесты). Пул дожидается завершения задач."""
        inst = cls._instance
        if inst is not None:
            pool = getattr(inst, "_pool", None)
            if pool is not None and _qt_obj_alive(inst):
                try:
                    pool.waitForDone(2000)
                except Exception as exc:
                    _log.debug("GeometryService.reset waitForDone: %s", exc)
            try:
                if _qt_obj_alive(inst):
                    with inst._panel_refs_lock:
                        inst._panel_refs.clear()
                    inst._mesh_cache.clear()
                    with inst._result_lock:
                        inst._result_store.clear()
            except Exception as exc:
                _log.debug("GeometryService.reset clear refs: %s", exc)
        cls._instance = None

    def _register(self, panel) -> int:
        with self._panel_refs_lock:
            token = getattr(panel, "_geo_service_token", None)
            if not isinstance(token, int) or token <= 0:
                token = self._next_panel_token
                self._next_panel_token += 1
                panel._geo_service_token = token
            self._panel_refs[token] = weakref.ref(panel)
            return token

    def is_generation_current(self, panel_id: int, generation: int) -> bool:
        """Проверяет из воркера, актуально ли ещё поколение пересборки (без мутаций UI)."""
        with self._panel_refs_lock:
            ref = self._panel_refs.get(panel_id)
        if ref is None:
            return False
        panel = ref()
        if panel is None:
            return False
        return int(getattr(panel, "geometry_generation", -1)) == int(generation)

    def _resolve(self, panel_id: int):
        with self._panel_refs_lock:
            ref = self._panel_refs.get(panel_id)
        if ref is None:
            return None
        panel = ref()
        if panel is None:
            with self._panel_refs_lock:
                self._panel_refs.pop(panel_id, None)
        return panel

    @staticmethod
    def _panel_pose_key(panel) -> tuple:
        if hasattr(panel, "pose_key"):
            return panel.pose_key()
        return (
            round(float(panel.x), 4),
            round(float(panel.y), 4),
            round(float(panel.z), 4),
            round(float(panel.width), 4),
            round(float(panel.height), 4),
            round(float(panel.depth), 4),
            round(float(getattr(panel, "rx", 0.0)), 4),
            round(float(getattr(panel, "ry", 0.0)), 4),
            round(float(getattr(panel, "rz", 0.0)), 4),
        )

    def request_rebuild(self, panel, sync: bool = False) -> None:
        """
        Low-poly превью сразу (если габарит/поза сменились или меша ещё нет);
        если меняются только отверстия/пазы на той же позе — удерживаем предыдущий меш без мигания в AABB.
        Точный B-Rep+mesh — в пуле (или sync на текущем потоке).
        """
        if hasattr(panel, "invalidate_spatial_caches"):
            panel.invalidate_spatial_caches()
        panel.geometry_generation = int(getattr(panel, "geometry_generation", 0)) + 1
        gen = panel.geometry_generation
        panel.geometry_pending = True

        new_pose = self._panel_pose_key(panel)
        prev_pose = getattr(panel, "_mesh_pose_key", None)
        has_valid_prev_mesh = self._is_non_empty_mesh(getattr(panel, "mesh_data", None))

        if not has_valid_prev_mesh or prev_pose != new_pose:
            # Мгновенное превью — AABB/OBB-mesh (без OCC), с учётом поворота
            panel.mesh_data = CADKernel.make_aabb_mesh(
                panel.x, panel.y, panel.z, panel.width, panel.height, panel.depth,
                float(getattr(panel, "rx", 0.0)),
                float(getattr(panel, "ry", 0.0)),
                float(getattr(panel, "rz", 0.0)),
            )
            panel.edge_data = None
            panel._mesh_pose_key = new_pose
            panel.solid = None
            panel._gl_arrays = None
            self._safe_emit(self.panel_geometry_updated, panel)
        else:
            # Удерживаем предыдущий меш и GPU-буфер до завершения B-Rep (бесшовный ребилд без мигания)
            panel.solid = None

        snap = PanelSnapshot(
            panel_id=self._register(panel),
            generation=gen,
            x=float(panel.x),
            y=float(panel.y),
            z=float(panel.z),
            width=float(panel.width),
            height=float(panel.height),
            depth=float(panel.depth),
            grooves=[tuple(g) for g in getattr(panel, "grooves", [])],
            holes=[tuple(h) for h in getattr(panel, "holes", [])],
            modifiers=[
                m.clone(new_uid=False) if hasattr(m, "clone") else dict(m)
                for m in (getattr(panel, "modifiers", None) or ())
            ],
            thickness_axis=int(getattr(panel, "thickness_axis", 0)) % 3,
            rx=float(getattr(panel, "rx", 0.0)),
            ry=float(getattr(panel, "ry", 0.0)),
            rz=float(getattr(panel, "rz", 0.0)),
        )

        has_features = bool(snap.grooves or snap.holes or snap.modifiers)
        # При наличии пула все панели (включая детали с пазами/отверстиями/обработками)
        # пересобираются асинхронно в однопоточном QThreadPool под _OCC_LOCK,
        # не блокируя UI-поток; синхронный путь остаётся для явного sync=True
        # или headless-режима без Qt (self._pool is None).
        if sync or self._pool is None:
            try:
                _log.info(
                    "B-Rep rebuild sync panel_id=%s gen=%s grooves=%s holes=%s mods=%s",
                    snap.panel_id, gen, len(snap.grooves), len(snap.holes), len(snap.modifiers),
                )
                mod_errors: list[str] = []
                with _OCC_LOCK:
                    solid = CADKernel.build_panel_solid_data(
                        snap.x, snap.y, snap.z, snap.width, snap.height, snap.depth,
                        snap.grooves, snap.holes, snap.rx, snap.ry, snap.rz,
                        modifiers=snap.modifiers,
                        thickness_axis=snap.thickness_axis,
                        modifier_errors_out=mod_errors,
                    )
                    mesh = CADKernel.get_render_mesh(solid)
                    mesh = _detach_mesh(mesh)
                    edge_data = (
                        _detach_edge_data(CADKernel.get_edge_segments(solid))
                        if has_features
                        else None
                    )
                self._apply(snap.panel_id, gen, mesh, solid, mod_errors, edge_data=edge_data)
            except Exception as e:
                _log.exception("Sync B-Rep rebuild failed panel_id=%s", snap.panel_id)
                self._apply_fallback_aabb(panel, f"Ошибка B-Rep: {e}")
                panel.geometry_pending = False
                self._safe_emit(self.rebuild_failed, panel, str(e))
                self._safe_emit(self.panel_geometry_updated, panel)
            return

        _log.info("B-Rep rebuild async panel_id=%s gen=%s", snap.panel_id, gen)
        self._pool.start(RebuildRunnable(snap, self))

    @pyqtSlot(int, int)
    def _on_finished(self, panel_id: int, generation: int):
        data = self.take_rebuild_result(panel_id, generation)
        if data is None:
            panel = self._resolve(panel_id)
            if panel is not None and generation == getattr(panel, "geometry_generation", -1):
                panel.geometry_pending = False
                _log.warning(
                    "Rebuild finished without stored result panel_id=%s gen=%s",
                    panel_id,
                    generation,
                )
            return
        if len(data) == 4:
            mesh, solid, mod_errors, edge_data = data
        elif len(data) == 3:
            mesh, solid, mod_errors = data
            edge_data = None
        else:
            mesh, solid = data
            mod_errors = []
            edge_data = None
        self._apply(panel_id, generation, mesh, solid, mod_errors, edge_data=edge_data)

    @pyqtSlot(int, int, str)
    def _on_failed(self, panel_id: int, generation: int, message: str):
        # на всякий случай вычистить склад
        self.take_rebuild_result(panel_id, generation)
        panel = self._resolve(panel_id)
        if panel is None:
            return
        if generation != getattr(panel, "geometry_generation", -1):
            return
        self._apply_fallback_aabb(panel, f"Ошибка B-Rep: {message}")
        panel.geometry_pending = False
        self._safe_emit(self.rebuild_failed, panel, message)
        self._safe_emit(self.panel_geometry_updated, panel)

    def _apply_fallback_aabb(self, panel, error_message: str) -> None:
        """Сбрасывает устаревшую сетку к AABB и фиксирует сообщение об ошибке B-Rep."""
        panel.mesh_data = CADKernel.make_aabb_mesh(
            panel.x, panel.y, panel.z, panel.width, panel.height, panel.depth,
            float(getattr(panel, "rx", 0.0)),
            float(getattr(panel, "ry", 0.0)),
            float(getattr(panel, "rz", 0.0)),
        )
        panel.edge_data = None
        panel._mesh_pose_key = self._panel_pose_key(panel)
        panel._gl_arrays = None
        if hasattr(panel, "modifier_brep_errors") and not panel.modifier_brep_errors:
            panel.modifier_brep_errors = [error_message]

    @staticmethod
    def _is_non_empty_mesh(mesh) -> bool:
        if mesh is None or not isinstance(mesh, (tuple, list)) or len(mesh) < 2:
            return False
        verts, tris = mesh[0], mesh[1]
        if verts is None or tris is None:
            return False
        return len(verts) > 0 and len(tris) > 0

    def _apply(
        self,
        panel_id: int,
        generation: int,
        mesh,
        solid,
        modifier_errors: list[str] | None = None,
        *,
        edge_data=None,
    ) -> None:
        panel = self._resolve(panel_id)
        if panel is None:
            return
        if generation != getattr(panel, "geometry_generation", -1):
            return  # устаревший результат — отбрасываем

        if hasattr(panel, "modifier_brep_errors"):
            panel.modifier_brep_errors = list(modifier_errors or ())

        if self._is_non_empty_mesh(mesh):
            panel.mesh_data = mesh
            panel.edge_data = edge_data
            panel._mesh_pose_key = self._panel_pose_key(panel)
        else:
            # При пустом B-Rep никогда не оставляем устаревшую сетку молча (AGENTS.md §4.3):
            # откатываемся к AABB, фиксируем замечание и уведомляем через rebuild_failed.
            err_msg = "B-Rep вернул пустую сетку при построении детали"
            self._apply_fallback_aabb(panel, err_msg)
            _log.warning(
                "B-Rep mesh empty for panel_id=%s gen=%s (grooves=%s holes=%s mods=%s) — AABB fallback",
                panel_id,
                generation,
                len(getattr(panel, "grooves", []) or []),
                len(getattr(panel, "holes", []) or []),
                len(getattr(panel, "modifiers", []) or []),
            )
            self._safe_emit(self.rebuild_failed, panel, err_msg)
        panel.solid = solid
        panel._gl_arrays = None
        panel.geometry_pending = False
        self._safe_emit(self.panel_geometry_updated, panel)
