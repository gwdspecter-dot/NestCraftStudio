"""Чистая 3D-математика: матрицы, проекции, секущие плоскости, OBB/SAT и перетаскивание."""

from __future__ import annotations

import math
from typing import Any

try:
    import numpy as np
except ImportError:  # pragma: no cover
    np = None  # type: ignore[assignment]


def identity() -> np.ndarray:
    return np.eye(4, dtype=np.float32)


def perspective(fovy_deg: float, aspect: float, z_near: float, z_far: float) -> np.ndarray:
    f = 1.0 / math.tan(math.radians(fovy_deg) * 0.5)
    m = np.zeros((4, 4), dtype=np.float32)
    m[0, 0] = f / max(aspect, 1e-12)
    m[1, 1] = f
    m[2, 2] = (z_far + z_near) / (z_near - z_far)
    m[2, 3] = (2.0 * z_far * z_near) / (z_near - z_far)
    m[3, 2] = -1.0
    return m


def ortho(left: float, right: float, bottom: float, top: float,
          z_near: float, z_far: float) -> np.ndarray:
    m = np.zeros((4, 4), dtype=np.float32)
    rl = right - left
    tb = top - bottom
    fn = z_far - z_near
    m[0, 0] = 2.0 / rl if abs(rl) > 1e-12 else 1.0
    m[1, 1] = 2.0 / tb if abs(tb) > 1e-12 else 1.0
    m[2, 2] = -2.0 / fn if abs(fn) > 1e-12 else 1.0
    m[0, 3] = -(right + left) / rl if abs(rl) > 1e-12 else 0.0
    m[1, 3] = -(top + bottom) / tb if abs(tb) > 1e-12 else 0.0
    m[2, 3] = -(z_far + z_near) / fn if abs(fn) > 1e-12 else 0.0
    m[3, 3] = 1.0
    return m


def translate(tx: float, ty: float, tz: float) -> np.ndarray:
    m = identity()
    m[0, 3] = tx
    m[1, 3] = ty
    m[2, 3] = tz
    return m


def rotate_x(deg: float) -> np.ndarray:
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    m = identity()
    m[1, 1] = c
    m[1, 2] = -s
    m[2, 1] = s
    m[2, 2] = c
    return m


def rotate_y(deg: float) -> np.ndarray:
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    m = identity()
    m[0, 0] = c
    m[0, 2] = s
    m[2, 0] = -s
    m[2, 2] = c
    return m


def mul(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.asarray(a @ b, dtype=np.float32)


def transform_point(m: np.ndarray, x: float, y: float, z: float) -> tuple[float, float, float]:
    v = m @ np.array([x, y, z, 1.0], dtype=np.float32)
    return float(v[0]), float(v[1]), float(v[2])


def project(x: float, y: float, z: float, mvp: np.ndarray,
            viewport: tuple[int, int, int, int]) -> tuple[float, float, float]:
    """Мир → окно (как gluProject). viewport = (x, y, w, h)."""
    v = mvp @ np.array([x, y, z, 1.0], dtype=np.float64)
    if abs(v[3]) < 1e-12:
        return 0.0, 0.0, 0.0
    ndc = v[:3] / v[3]
    vx, vy, vw, vh = viewport
    win_x = vx + (ndc[0] + 1.0) * 0.5 * vw
    win_y = vy + (ndc[1] + 1.0) * 0.5 * vh
    win_z = (ndc[2] + 1.0) * 0.5
    return float(win_x), float(win_y), float(win_z)


def unproject(win_x: float, win_y: float, win_z: float, mvp: np.ndarray,
              viewport: tuple[int, int, int, int]) -> np.ndarray:
    """Окно → мир (как gluUnProject). Возвращает xyz."""
    inv = np.linalg.inv(np.asarray(mvp, dtype=np.float64))
    vx, vy, vw, vh = viewport
    ndc_x = (win_x - vx) / vw * 2.0 - 1.0
    ndc_y = (win_y - vy) / vh * 2.0 - 1.0
    ndc_z = win_z * 2.0 - 1.0
    clip = np.array([ndc_x, ndc_y, ndc_z, 1.0], dtype=np.float64)
    world = inv @ clip
    if abs(world[3]) < 1e-12:
        return world[:3].astype(float)
    return (world[:3] / world[3]).astype(float)




def _norm3(vx: float, vy: float, vz: float) -> tuple[float, float, float]:
    ln = math.sqrt(vx * vx + vy * vy + vz * vz)
    if ln < 1e-12:
        return (0.0, 0.0, 1.0)
    return (vx / ln, vy / ln, vz / ln)

def compute_section_clip_plane(
    axis: str,
    offset: float,
    flip: bool = False,
) -> tuple[float, float, float, float]:
    """Возвращает уравнение секущей плоскости `(nx, ny, nz, d)` для `GL_CLIP_DISTANCE0`.

    Условие видимости фрагмента в GLSL: `dot(worldPos, vec3(nx, ny, nz)) + d >= 0`.
    По умолчанию (`flip=False`) отсекается передняя/верхняя/правая часть (`coord > offset`),
    оставляя видимой внутренность шкафа (`coord <= offset`, т.е. `-coord + offset >= 0`).
    При `flip=True` остаётся видимой часть `coord >= offset` (`+coord - offset >= 0`).
    """
    ax = str(axis or "Z").upper()
    off = float(offset)
    sign = 1.0 if flip else -1.0
    d = -off if flip else off
    if ax == "X":
        return (sign, 0.0, 0.0, d)
    if ax == "Y":
        return (0.0, sign, 0.0, d)
    return (0.0, 0.0, sign, d)


def point_passes_clip_plane(
    x: float,
    y: float,
    z: float,
    plane: tuple[float, float, float, float] | None,
    eps: float = -1e-4,
) -> bool:
    """True, если мировая точка `(x, y, z)` не отсечена плоскостью сечения `plane`."""
    if plane is None:
        return True
    nx, ny, nz, d = float(plane[0]), float(plane[1]), float(plane[2]), float(plane[3])
    if nx * nx + ny * ny + nz * nz < 1e-8:
        return True
    return (x * nx + y * ny + z * nz + d) >= eps


def compute_scene_axis_bounds(
    panels: list[Any] | tuple[Any, ...],
    axis: str = "Z",
) -> tuple[float, float]:
    """Вычисляет габаритный интервал `[lo, hi]` всех видимых деталей сцены по оси `X`, `Y` или `Z`."""
    ax_idx = {"X": 0, "Y": 1, "Z": 2}.get(str(axis or "Z").upper(), 2)
    lo = float("inf")
    hi = float("-inf")
    for p in panels or ():
        if not getattr(p, "visible", True):
            continue
        if hasattr(p, "world_aabb"):
            mn, mx = p.world_aabb()
            c_lo, c_hi = float(mn[ax_idx]), float(mx[ax_idx])
        else:
            coords = (
                (float(p.x), float(p.x) + float(p.width)),
                (float(p.y), float(p.y) + float(p.height)),
                (float(p.z), float(p.z) + float(p.depth)),
            )[ax_idx]
            c_lo, c_hi = min(coords), max(coords)
        if c_lo < lo:
            lo = c_lo
        if c_hi > hi:
            hi = c_hi
    if lo == float("inf") or hi == float("-inf") or hi <= lo:
        defaults = {"X": (0.0, 600.0), "Y": (0.0, 820.0), "Z": (0.0, 560.0)}
        return defaults.get(str(axis or "Z").upper(), (0.0, 600.0))
    return (lo, hi)


def panel_intersects_section_plane(
    panel: Any,
    axis: str,
    offset: float,
    eps: float = 0.05,
) -> bool:
    """True, если видимая панель строго пересекается секущей плоскостью `axis == offset`.

    Исключает касательные грани (`<= eps`), чтобы не тратить stencil-проход на неразрезанные
    детали и не вызывать z-fighting на совпадающих с плоскостью гранях.
    """
    if panel is None or not getattr(panel, "visible", True):
        return False
    ax_idx = {"X": 0, "Y": 1, "Z": 2}.get(str(axis or "Z").upper(), 2)
    if hasattr(panel, "world_aabb"):
        mn, mx = panel.world_aabb()
        c_lo, c_hi = float(mn[ax_idx]), float(mx[ax_idx])
    else:
        coords = (
            (float(panel.x), float(panel.x) + float(panel.width)),
            (float(panel.y), float(panel.y) + float(panel.height)),
            (float(panel.z), float(panel.z) + float(panel.depth)),
        )[ax_idx]
        c_lo, c_hi = min(coords), max(coords)
    off = float(offset)
    tol = max(0.0, float(eps))
    return c_lo < (off - tol) and c_hi > (off + tol)


def compute_section_cap_quad(
    axis: str,
    offset: float,
    flip: bool,
    bounds_min: tuple[float, float, float],
    bounds_max: tuple[float, float, float],
    pad: float = 20.0,
) -> tuple[
    list[tuple[float, float, float]],
    tuple[float, float, float],
    tuple[float, float, float],
    tuple[float, float, float],
]:
    """Строит 2 треугольника (6 вершин) заглушки сечения в плоскости `axis == offset`.

    Ориентация вершин (CCW) строго согласована с внешней нормалью среза `cap_normal = -n_keep`,
    благодаря чему `GL_CULL_FACE` (GL_BACK) автоматически скрывает заглушку при взгляде
    с неразрезанной стороны модели.

    Возвращает `(verts_6, cap_normal, u_axis, v_axis)`, где `(u_axis, v_axis, cap_normal)` —
    правый ортонормированный базис плоскости среза.
    """
    ax = str(axis or "Z").upper()
    off = float(offset)
    p = float(pad)
    x0 = min(float(bounds_min[0]), float(bounds_max[0])) - p
    x1 = max(float(bounds_min[0]), float(bounds_max[0])) + p
    y0 = min(float(bounds_min[1]), float(bounds_max[1])) - p
    y1 = max(float(bounds_min[1]), float(bounds_max[1])) + p
    z0 = min(float(bounds_min[2]), float(bounds_max[2])) - p
    z1 = max(float(bounds_min[2]), float(bounds_max[2])) + p

    if ax == "X":
        if not flip:
            cap_normal = (1.0, 0.0, 0.0)
            u_axis = (0.0, 1.0, 0.0)
            v_axis = (0.0, 0.0, 1.0)
            c0 = (off, y0, z0)
            c1 = (off, y1, z0)
            c2 = (off, y1, z1)
            c3 = (off, y0, z1)
        else:
            cap_normal = (-1.0, 0.0, 0.0)
            u_axis = (0.0, 0.0, 1.0)
            v_axis = (0.0, 1.0, 0.0)
            c0 = (off, y0, z0)
            c1 = (off, y0, z1)
            c2 = (off, y1, z1)
            c3 = (off, y1, z0)
    elif ax == "Y":
        if not flip:
            cap_normal = (0.0, 1.0, 0.0)
            u_axis = (0.0, 0.0, 1.0)
            v_axis = (1.0, 0.0, 0.0)
            c0 = (x0, off, z0)
            c1 = (x0, off, z1)
            c2 = (x1, off, z1)
            c3 = (x1, off, z0)
        else:
            cap_normal = (0.0, -1.0, 0.0)
            u_axis = (1.0, 0.0, 0.0)
            v_axis = (0.0, 0.0, 1.0)
            c0 = (x0, off, z0)
            c1 = (x1, off, z0)
            c2 = (x1, off, z1)
            c3 = (x0, off, z1)
    else:
        if not flip:
            cap_normal = (0.0, 0.0, 1.0)
            u_axis = (1.0, 0.0, 0.0)
            v_axis = (0.0, 1.0, 0.0)
            c0 = (x0, y0, off)
            c1 = (x1, y0, off)
            c2 = (x1, y1, off)
            c3 = (x0, y1, off)
        else:
            cap_normal = (0.0, 0.0, -1.0)
            u_axis = (0.0, 1.0, 0.0)
            v_axis = (1.0, 0.0, 0.0)
            c0 = (x0, y0, off)
            c1 = (x0, y1, off)
            c2 = (x1, y1, off)
            c3 = (x1, y0, off)

    verts_6 = [c0, c1, c2, c0, c2, c3]
    return verts_6, cap_normal, u_axis, v_axis




def compute_panel_face_handles(
    p: Any,
    allow_axes: tuple[bool, bool, bool] = (True, True, True),
) -> list[tuple[tuple[int, int], Any, Any, str]]:
    """Возвращает ручки вытягивания рабочих торцов детали («Тянуть грань в 3D» / Push-Pull).

    Пропускает пласть вдоль `thickness_axis`, чтобы толщина плиты оставалась неизменной.
    Возвращает список `((axis_idx, side), world_center, world_outward_normal, label)`.
    """
    w, h, d = float(p.width), float(p.height), float(p.depth)
    wm, hm, dm = w * 0.5, h * 0.5, d * 0.5
    raw_tax = getattr(p, "thickness_axis", -1)
    if isinstance(raw_tax, str):
        tax = {"X": 0, "Y": 1, "Z": 2}.get(raw_tax.upper(), -1)
    else:
        try:
            tax = int(raw_tax)
        except (TypeError, ValueError):
            tax = -1
    has_ltw = hasattr(p, "local_to_world")
    has_rot = hasattr(p, "has_rotation") and p.has_rotation() and hasattr(p, "rotate_vector")

    def _vec3(x: float, y: float, z: float):
        if np is not None:
            return np.array([x, y, z], dtype=float)
        return (float(x), float(y), float(z))

    def to_world(lx: float, ly: float, lz: float):
        if has_ltw:
            wx, wy, wz = p.local_to_world(lx, ly, lz)
            return _vec3(wx, wy, wz)
        return _vec3(float(p.x) + lx, float(p.y) + ly, float(p.z) + lz)

    def to_world_dir(nx: float, ny: float, nz: float):
        if has_rot:
            rx, ry, rz = p.rotate_vector(nx, ny, nz)
            ux, uy, uz = _norm3(rx, ry, rz)
        else:
            ux, uy, uz = _norm3(nx, ny, nz)
        return _vec3(ux, uy, uz)

    defs = [
        ((0, 0), (0.0, hm, dm), (-1.0, 0.0, 0.0), "Левый торец (-X)"),
        ((0, 1), (w, hm, dm), (1.0, 0.0, 0.0), "Правый торец (+X)"),
        ((1, 0), (wm, 0.0, dm), (0.0, -1.0, 0.0), "Нижний торец (-Y)"),
        ((1, 1), (wm, h, dm), (0.0, 1.0, 0.0), "Верхний торец (+Y)"),
        ((2, 0), (wm, hm, 0.0), (0.0, 0.0, -1.0), "Задний торец (-Z)"),
        ((2, 1), (wm, hm, d), (0.0, 0.0, 1.0), "Передний торец (+Z)"),
    ]
    out = []
    for (ax_idx, side), lpt, lnrm, label in defs:
        if ax_idx == tax or not allow_axes[ax_idx]:
            continue
        out.append(((ax_idx, side), to_world(*lpt), to_world_dir(*lnrm), label))
    return out


def compute_face_push_pull_box(
    orig_box: tuple[float, float, float, float, float, float],
    face_id: tuple[int, int],
    new_len: float,
    panel: Any = None,
    min_size: float = 10.0,
) -> tuple[float, float, float, float, float, float]:
    """Вычисляет новые `(x, y, z, width, height, depth)` детали при вытягивании торца `face_id = (axis_idx, side)`
    до длины `new_len` при неподвижной в мире противоположной грани."""
    x0, y0, z0, w, h, d = [float(v) for v in orig_box]
    ax_idx, side = int(face_id[0]), int(face_id[1])
    clamped_len = max(float(min_size), float(new_len))
    dims = [w, h, d]
    new_dims = [w, h, d]
    new_dims[ax_idx] = clamped_len

    has_rot = (
        panel is not None
        and hasattr(panel, "has_rotation")
        and panel.has_rotation()
        and hasattr(panel, "rotate_vector")
    )
    if has_rot:
        sign = 1.0 if side == 1 else -1.0
        local_dir = [0.0, 0.0, 0.0]
        local_dir[ax_idx] = sign
        fixed_local = [w * 0.5, h * 0.5, d * 0.5]
        fixed_local[ax_idx] = 0.0 if side == 1 else dims[ax_idx]
        cx_orig, cy_orig, cz_orig = x0 + w * 0.5, y0 + h * 0.5, z0 + d * 0.5
        rfx, rfy, rfz = panel.rotate_vector(
            fixed_local[0] - w * 0.5,
            fixed_local[1] - h * 0.5,
            fixed_local[2] - d * 0.5,
        )
        fwx, fwy, fwz = cx_orig + rfx, cy_orig + rfy, cz_orig + rfz
        rdx, rdy, rdz = panel.rotate_vector(*local_dir)
        ax_x, ax_y, ax_z = _norm3(rdx, rdy, rdz)
        half_len = clamped_len * 0.5
        cx_new = fwx + ax_x * half_len
        cy_new = fwy + ax_y * half_len
        cz_new = fwz + ax_z * half_len
        nx = cx_new - new_dims[0] * 0.5
        ny = cy_new - new_dims[1] * 0.5
        nz = cz_new - new_dims[2] * 0.5
        return (nx, ny, nz, new_dims[0], new_dims[1], new_dims[2])

    coords = [x0, y0, z0]
    if side == 0:
        coords[ax_idx] = (coords[ax_idx] + dims[ax_idx]) - clamped_len
    return (coords[0], coords[1], coords[2], new_dims[0], new_dims[1], new_dims[2])


def compute_corner_push_pull_box(
    orig_box: tuple[float, float, float, float, float, float],
    corner: tuple[int, int, int],
    new_lens: dict[int, float],
    panel: Any = None,
    min_size: float = 10.0,
) -> tuple[float, float, float, float, float, float]:
    """Вычисляет новые `(x, y, z, width, height, depth)` детали при вытягивании угла `corner = (sx, sy, sz)`
    вдоль его рабочих осей (`new_lens = {axis_idx: length}`) по тому же принципу Push-Pull, что и для граней:
    противоположные грани и противоположный угол остаются строго неподвижными в мире, без переворота бокса."""
    cur_box: tuple[float, float, float, float, float, float] = (
        float(orig_box[0]),
        float(orig_box[1]),
        float(orig_box[2]),
        float(orig_box[3]),
        float(orig_box[4]),
        float(orig_box[5]),
    )
    raw_tax = getattr(panel, "thickness_axis", -1) if panel is not None else -1
    if isinstance(raw_tax, str):
        tax = {"X": 0, "Y": 1, "Z": 2}.get(raw_tax.upper(), -1)
    else:
        try:
            tax = int(raw_tax)
        except (TypeError, ValueError):
            tax = -1

    for ax_idx in (0, 1, 2):
        if ax_idx == tax or ax_idx not in new_lens:
            continue
        side = int(corner[ax_idx])
        cur_box = compute_face_push_pull_box(
            cur_box,
            (ax_idx, side),
            float(new_lens[ax_idx]),
            panel=panel,
            min_size=min_size,
        )
    return cur_box


def compute_aabb_intersection_box(
    a0: tuple[float, float, float],
    a1: tuple[float, float, float],
    b0: tuple[float, float, float],
    b1: tuple[float, float, float],
    eps: float = 0.05,
) -> tuple[float, float, float, float, float, float] | None:
    """Возвращает 3D-бокс зоны взаимного врезания `(x, y, z, w, h, d)` двух AABB или `None`,
    если детали лишь касаются гранями (`overlap <= eps`) либо не пересекаются."""
    ix0 = max(float(a0[0]), float(b0[0]))
    iy0 = max(float(a0[1]), float(b0[1]))
    iz0 = max(float(a0[2]), float(b0[2]))
    ix1 = min(float(a1[0]), float(b1[0]))
    iy1 = min(float(a1[1]), float(b1[1]))
    iz1 = min(float(a1[2]), float(b1[2]))
    iw = ix1 - ix0
    ih = iy1 - iy0
    id_ = iz1 - iz0
    if iw <= eps or ih <= eps or id_ <= eps:
        return None
    return (ix0, iy0, iz0, iw, ih, id_)


def _obb_sat_overlaps(pa: Any, pb: Any, eps: float = 0.05) -> bool:
    """Точная SAT-фильтрация для наклонных панелей (`has_rotation()`) по нормалям граней OBB."""
    if not (hasattr(pa, "obb") and hasattr(pb, "obb")):
        return True
    ca, axes_a, half_a = pa.obb()
    cb, axes_b, half_b = pb.obb()
    dx = float(cb[0]) - float(ca[0])
    dy = float(cb[1]) - float(ca[1])
    dz = float(cb[2]) - float(ca[2])

    for n in tuple(axes_a) + tuple(axes_b):
        nx, ny, nz = float(n[0]), float(n[1]), float(n[2])
        dist = abs(dx * nx + dy * ny + dz * nz)
        ra = sum(
            float(half_a[k]) * abs(float(axes_a[k][0]) * nx + float(axes_a[k][1]) * ny + float(axes_a[k][2]) * nz)
            for k in range(3)
        )
        rb = sum(
            float(half_b[k]) * abs(float(axes_b[k][0]) * nx + float(axes_b[k][1]) * ny + float(axes_b[k][2]) * nz)
            for k in range(3)
        )
        if (ra + rb) - dist <= eps:
            return False
    return True


def find_live_panel_collisions(
    panels: list[Any] | tuple[Any, ...],
    eps: float = 0.05,
    min_volume: float = 1.0,
) -> list[tuple[Any, Any, tuple[float, float, float, float, float, float], float]]:
    """Быстрый поиск живых 3D-коллизий деталей сцены в реальном времени (без блокировки UI).

    Возвращает список `(panel_a, panel_b, overlap_box_xyzwhd, volume_mm3)`:
    - Исключает касание смежных торцов/пластей (`overlap <= eps`);
    - Для повёрнутых панелей дополнительно выполняет SAT-проверку по осям OBB.
    """
    vis_panels = [p for p in (panels or ()) if getattr(p, "visible", True)]
    n = len(vis_panels)
    if n < 2:
        return []

    aabbs = []
    rots = []
    for p in vis_panels:
        if hasattr(p, "world_aabb"):
            aabbs.append(p.world_aabb())
        else:
            x0, y0, z0 = float(p.x), float(p.y), float(p.z)
            aabbs.append(((x0, y0, z0), (x0 + float(p.width), y0 + float(p.height), z0 + float(p.depth))))
        rots.append(bool(hasattr(p, "has_rotation") and p.has_rotation()))

    hits: list[tuple[Any, Any, tuple[float, float, float, float, float, float], float]] = []
    for i in range(n):
        a0, a1 = aabbs[i]
        pa = vis_panels[i]
        rot_a = rots[i]
        for j in range(i + 1, n):
            b0, b1 = aabbs[j]
            box = compute_aabb_intersection_box(a0, a1, b0, b1, eps=eps)
            if box is None:
                continue
            vol = box[3] * box[4] * box[5]
            if vol < min_volume:
                continue
            pb = vis_panels[j]
            if (rot_a or rots[j]) and not _obb_sat_overlaps(pa, pb, eps=eps):
                continue
            hits.append((pa, pb, box, float(vol)))
    return hits


def constrain_drag_delta_to_view(
    delta: np.ndarray | tuple[float, float, float] | list[float],
    axis_lock: str | None = None,
    is_ortho: bool = False,
    normal_axis: int | None = None,
    camera_forward: np.ndarray | tuple[float, float, float] | None = None,
) -> np.ndarray:
    """Ограничивает вектор перемещения `delta` выбранной осью (`X`/`Y`/`Z`) или плоскостью 2D-вида.

    В ортографическом 2D-виде (`is_ortho=True`) без явно заданной оси `axis_lock` обнуляет
    компоненту вдоль нормали плоскости вида (`normal_axis`: 2 в виде Спереди/Сзади, 0 Слева/Справа,
    1 Сверху/Снизу), чтобы перетаскиваемая деталь никогда не смещалась по скрытой оси глубины.
    """
    d = np.asarray(delta, dtype=float).copy()
    if axis_lock == "X":
        d[1] = 0.0
        d[2] = 0.0
        return d
    if axis_lock == "Y":
        d[0] = 0.0
        d[2] = 0.0
        return d
    if axis_lock == "Z":
        d[0] = 0.0
        d[1] = 0.0
        return d

    if is_ortho:
        if normal_axis in (0, 1, 2):
            d[int(normal_axis)] = 0.0
        elif camera_forward is not None:
            fwd = np.asarray(camera_forward, dtype=float)
            fn = float(np.linalg.norm(fwd))
            if fn > 1e-12:
                fwd = fwd / fn
                d = d - float(np.dot(d, fwd)) * fwd
    return d


def project_ray_to_drag_plane(
    origin: np.ndarray | tuple[float, float, float],
    ray_dir: np.ndarray | tuple[float, float, float],
    ref_pt: np.ndarray | tuple[float, float, float] | None = None,
    *,
    is_ortho: bool = False,
    normal_axis: int | None = None,
    camera_forward: np.ndarray | tuple[float, float, float] | None = None,
    axis_lock: str | None = None,
    fallback_pivot: np.ndarray | tuple[float, float, float] | None = None,
) -> tuple[np.ndarray, str]:
    """Вычисляет целевую 3D-точку на рабочей плоскости перемещения по лучу курсора `(origin, ray_dir)`.

    Исключает использование `origin + ray_dir * 500` от ближней плоскости отсечения (`z_near ≈ -8000 мм`),
    из-за которого в 2D-видах панель улетала далеко от камеры по оси глубины.
    """
    o = np.asarray(origin, dtype=float)
    v = np.asarray(ray_dir, dtype=float)
    vn = float(np.linalg.norm(v))
    if vn > 1e-12:
        v = v / vn

    anchor = (
        np.asarray(ref_pt, dtype=float)
        if ref_pt is not None
        else (
            np.asarray(fallback_pivot, dtype=float)
            if fallback_pivot is not None
            else np.zeros(3, dtype=float)
        )
    )

    fwd = np.asarray(camera_forward, dtype=float) if camera_forward is not None else v
    fn = float(np.linalg.norm(fwd))
    if fn > 1e-12:
        fwd = fwd / fn
    else:
        fwd = v

    # 1. Ортографический 2D-вид: движение строго в плоскости вида, проходящей через опорную точку `anchor`
    if is_ortho:
        if normal_axis in (0, 1, 2):
            n_ax = int(normal_axis)
            dv = float(v[n_ax])
            if abs(dv) > 1e-8:
                t = (float(anchor[n_ax]) - float(o[n_ax])) / dv
                pt = o + t * v
            else:
                pt = o.copy()
            pt[n_ax] = float(anchor[n_ax])
            return pt, "Плоскость 2D-вида"

        denom = float(np.dot(v, fwd))
        if abs(denom) > 1e-8:
            t = float(np.dot(anchor - o, fwd)) / denom
            return o + t * v, "Плоскость 2D-вида"
        return o + float(np.dot(anchor - o, v)) * v, "Плоскость 2D-вида"

    # 2. Перспективный 3D-вид при наличии базовой точки захвата `ref_pt`
    if ref_pt is not None:
        # При фиксации вертикальной оси Y или пологом взгляде используем картинную плоскость через `anchor`
        if axis_lock == "Y" or abs(float(v[1])) <= 0.15:
            denom = float(np.dot(v, fwd))
            if abs(denom) > 1e-8:
                t = float(np.dot(anchor - o, fwd)) / denom
                if t > 0.0:
                    return o + t * v, "Свободное перемещение"
            return o + float(np.dot(anchor - o, v)) * v, "Свободное перемещение"

        t_plane = (float(anchor[1]) - float(o[1])) / float(v[1])
        if t_plane > 0.0:
            pt_plane = o + t_plane * v
            pt_plane[1] = float(anchor[1])
            return pt_plane, "Свободное перемещение"

        denom = float(np.dot(v, fwd))
        if abs(denom) > 1e-8:
            t = float(np.dot(anchor - o, fwd)) / denom
            if t > 0.0:
                return o + t * v, "Свободное перемещение"
        return o + float(np.dot(anchor - o, v)) * v, "Свободное перемещение"

    # 3. 3D-вид без базовой точки (например, выбор опорной точки буфера в пустом месте)
    if abs(float(v[1])) > 1e-5:
        t_floor = (0.0 - float(o[1])) / float(v[1])
        if t_floor > 0.0:
            pt_floor = o + t_floor * v
            pt_floor[1] = 0.0
            return pt_floor, "Плоскость пола (Y=0)"

    denom = float(np.dot(v, fwd))
    if abs(denom) > 1e-8:
        t = float(np.dot(anchor - o, fwd)) / denom
        if t > 0.0:
            return o + t * v, "Пространство"
    return o + max(0.0, float(np.dot(anchor - o, v))) * v, "Пространство"
