# -*- coding: utf-8 -*-
"""Потокобезопасный LRU-кэш локальных B-Rep сеток и рёбер панелей.

Хранит тесселированную сетку `(V, T, N)` и сегменты рёбер `edge_data` в локальной
системе координат `(0, 0, 0)` без поворота. При попадании в кэш (одинаковые детали
в разных шкафах, перемещение или поворот панели) OpenCASCADE не вызывается —
выполняется только быстрая векторная трансформация `numpy` в мировые координаты.
"""

from __future__ import annotations

from collections import OrderedDict
import math
import threading
from typing import Any

from models.panel_core import parse_hole_axis

np: Any
try:
    import numpy as np
except ImportError:  # pragma: no cover
    np = None


def _rotation_matrix_extrinsic_xyz(rx_deg: float, ry_deg: float, rz_deg: float):
    """3×3 матрица поворота `R = Rz @ Ry @ Rx` (градусы, соглашение `Extrinsic.XYZ`)."""
    rx = math.radians(float(rx_deg))
    ry = math.radians(float(ry_deg))
    rz = math.radians(float(rz_deg))
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    r_x = np.array([[1.0, 0.0, 0.0], [0.0, cx, -sx], [0.0, sx, cx]], dtype=float)
    r_y = np.array([[cy, 0.0, sy], [0.0, 1.0, 0.0], [-sy, 0.0, cy]], dtype=float)
    r_z = np.array([[cz, -sz, 0.0], [sz, cz, 0.0], [0.0, 0.0, 1.0]], dtype=float)
    return r_z @ r_y @ r_x


def make_local_geometry_key(
    width: float,
    height: float,
    depth: float,
    thickness_axis: int,
    grooves: list | tuple,
    holes: list | tuple,
    modifiers: list | tuple,
) -> tuple[Any, ...]:
    """Строит хешируемый ключ локальной формы детали (не зависит от `x, y, z, rx, ry, rz` и `joint_uid`)."""
    grooves_sig: list[Any] = []
    for g in grooves or ():
        if isinstance(g, dict):
            grooves_sig.append(("dict", tuple(sorted((str(k), repr(v)) for k, v in g.items()))))
        elif g and len(g) >= 6:
            grooves_sig.append(tuple(round(float(g[i]), 4) for i in range(6)))

    holes_sig: list[Any] = []
    for h in holes or ():
        if h and len(h) >= 6:
            ax, sign = parse_hole_axis(h[5])
            holes_sig.append(
                (
                    round(float(h[0]), 4),
                    round(float(h[1]), 4),
                    round(float(h[2]), 4),
                    round(float(h[3]), 4),
                    round(float(h[4]), 4),
                    ax,
                    sign,
                )
            )
    # Порядок отверстий не влияет на итоговое булево вычитание
    holes_sig.sort()

    mods_sig: list[Any] = []
    for m in modifiers or ():
        if hasattr(m, "signature"):
            mods_sig.append(m.signature())
        elif isinstance(m, dict):
            mods_sig.append(tuple(sorted((str(k), repr(v)) for k, v in m.items())))
        else:
            mods_sig.append(repr(m))

    return (
        round(float(width), 4),
        round(float(height), 4),
        round(float(depth), 4),
        int(thickness_axis) % 3,
        tuple(grooves_sig),
        tuple(holes_sig),
        tuple(mods_sig),
    )


def _transform_points(
    pts: Any,
    x: float,
    y: float,
    z: float,
    w: float,
    h: float,
    d: float,
    rx: float,
    ry: float,
    rz: float,
    *,
    dtype: Any = None,
) -> Any:
    """Переносит и поворачивает массив точек `(K, 3)` из локальной СК в мировую (`Extrinsic.XYZ`)."""
    has_rot = abs(rx) > 1e-6 or abs(ry) > 1e-6 or abs(rz) > 1e-6
    if np is not None and hasattr(pts, "ndim"):
        arr = np.asarray(pts, dtype=float)
        if arr.size == 0:
            return arr.astype(dtype, copy=True) if dtype is not None else arr.copy()
        if has_rot:
            rot = _rotation_matrix_extrinsic_xyz(rx, ry, rz)
            center = np.array([w * 0.5, h * 0.5, d * 0.5], dtype=float)
            world_center = np.array([x + w * 0.5, y + h * 0.5, z + d * 0.5], dtype=float)
            out = (arr - center) @ rot.T + world_center
        else:
            out = arr + np.array([x, y, z], dtype=float)
        return out.astype(dtype, copy=False) if dtype is not None else out

    # Fallback без numpy
    if not has_rot:
        return [(float(p[0]) + x, float(p[1]) + y, float(p[2]) + z) for p in pts]
    cx, cy, cz = w * 0.5, h * 0.5, d * 0.5
    rad_x, rad_y, rad_z = math.radians(rx), math.radians(ry), math.radians(rz)
    c_x, s_x = math.cos(rad_x), math.sin(rad_x)
    c_y, s_y = math.cos(rad_y), math.sin(rad_y)
    c_z, s_z = math.cos(rad_z), math.sin(rad_z)
    out_list: list[tuple[float, float, float]] = []
    for p in pts:
        px, py, pz = float(p[0]) - cx, float(p[1]) - cy, float(p[2]) - cz
        # Rx
        y1, z1 = c_x * py - s_x * pz, s_x * py + c_x * pz
        x1 = px
        # Ry
        x2, z2 = c_y * x1 + s_y * z1, -s_y * x1 + c_y * z1
        y2 = y1
        # Rz
        x3, y3 = c_z * x2 - s_z * y2, s_z * x2 + c_z * y2
        z3 = z2
        out_list.append((x3 + x + cx, y3 + y + cy, z3 + z + cz))
    return out_list


def transform_local_mesh(
    local_mesh: Any,
    x: float,
    y: float,
    z: float,
    w: float,
    h: float,
    d: float,
    rx: float = 0.0,
    ry: float = 0.0,
    rz: float = 0.0,
) -> Any:
    """Трансформирует кэшированную локальную сетку `(V, T[, N])` в мировые координаты панели."""
    if local_mesh is None or not isinstance(local_mesh, (tuple, list)) or len(local_mesh) < 2:
        return None
    verts, tris = local_mesh[0], local_mesh[1]
    normals = local_mesh[2] if len(local_mesh) > 2 else None

    v_world = _transform_points(verts, x, y, z, w, h, d, rx, ry, rz)
    t_copy = tris.copy() if (np is not None and hasattr(tris, "copy")) else list(tris)
    if normals is None:
        return v_world, t_copy

    has_rot = abs(rx) > 1e-6 or abs(ry) > 1e-6 or abs(rz) > 1e-6
    if has_rot:
        if np is not None and hasattr(normals, "ndim"):
            n_arr = np.asarray(normals, dtype=float)
            rot = _rotation_matrix_extrinsic_xyz(rx, ry, rz)
            n_world = n_arr @ rot.T if n_arr.size else n_arr.copy()
        else:
            n_world = _transform_points(normals, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, rx, ry, rz)
    else:
        n_world = normals.copy() if (np is not None and hasattr(normals, "copy")) else list(normals)
    return v_world, t_copy, n_world


def transform_local_edges(
    local_edges: Any,
    x: float,
    y: float,
    z: float,
    w: float,
    h: float,
    d: float,
    rx: float = 0.0,
    ry: float = 0.0,
    rz: float = 0.0,
) -> Any:
    """Трансформирует кэшированные локальные сегменты рёбер `(2*K, 3)` в мировые координаты."""
    if local_edges is None:
        return None
    dtype = np.float32 if np is not None else None
    return _transform_points(local_edges, x, y, z, w, h, d, rx, ry, rz, dtype=dtype)


class LocalMeshCache:
    """Потокобезопасный LRU-кэш локальных мешей, рёбер и ошибок модификаторов."""

    def __init__(self, max_entries: int = 256) -> None:
        self._max_entries = max(1, int(max_entries))
        self._lock = threading.Lock()
        self._entries: OrderedDict[tuple[Any, ...], tuple[Any, Any, list[str]]] = OrderedDict()
        self.hits: int = 0
        self.misses: int = 0

    def get(self, key: tuple[Any, ...]) -> tuple[Any, Any, list[str]] | None:
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                self.misses += 1
                return None
            self._entries.move_to_end(key)
            self.hits += 1
            local_mesh, local_edges, mod_errors = entry
            return local_mesh, local_edges, list(mod_errors)

    def put(
        self,
        key: tuple[Any, ...],
        local_mesh: Any,
        local_edges: Any,
        mod_errors: list[str] | None = None,
    ) -> None:
        with self._lock:
            self._entries[key] = (local_mesh, local_edges, list(mod_errors or ()))
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self.hits = 0
            self.misses = 0

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)
