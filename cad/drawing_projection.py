"""Векторная 3D→2D ортографическая проекция панелей с удалением невидимых линий (HLR).

Слой ``cad/`` — чистая математика (stdlib + numpy + cad.camera_math), без Qt и OpenGL.
Углы камеры ``(rot_x_deg, rot_y_deg)`` полностью совпадают с 3D-вьюпортом NestCraft.
Единицы измерения: координаты — мм, углы — градусы.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Sequence

from cad.camera_math import mat3_mul_vec, rotation_matrix_3x3

# Стандартные пресеты ракурсов (rot_x_deg, rot_y_deg)
VIEW_ANGLE_PRESETS: dict[str, tuple[str, tuple[float, float]]] = {
    "iso_front_right": ("Изометрия 3/4 справа", (22.0, -32.0)),
    "iso_front_left": ("Изометрия 3/4 слева", (22.0, 32.0)),
    "iso_back_right": ("Изометрия сзади", (22.0, -148.0)),
    "iso_top": ("Изометрия сверху", (52.0, -30.0)),
    "front": ("Вид спереди", (0.0, 0.0)),
}

DEFAULT_DRAWING_ANGLES: tuple[float, float] = (22.0, -32.0)

# 6 граней OBB по индексам 8 углов (локальный порядок: x0/x1, y0/y1, z0/z1)
# Индексы вершин:
# 0:(0,0,0), 1:(1,0,0), 2:(1,1,0), 3:(0,1,0),
# 4:(0,0,1), 5:(1,0,1), 6:(1,1,1), 7:(0,1,1)
_OBB_FACES: tuple[tuple[int, int, int, int], ...] = (
    (0, 3, 2, 1),  # Z- (задняя)
    (4, 5, 6, 7),  # Z+ (передняя)
    (0, 1, 5, 4),  # Y- (нижняя)
    (3, 7, 6, 2),  # Y+ (верхняя)
    (0, 4, 7, 3),  # X- (левая)
    (1, 2, 6, 5),  # X+ (правая)
)

_OBB_EDGES: tuple[tuple[int, int], ...] = (
    (0, 1), (1, 2), (2, 3), (3, 0),
    (4, 5), (5, 6), (6, 7), (7, 4),
    (0, 4), (1, 5), (2, 6), (3, 7),
)

_DEPTH_EPS: float = 0.35
_SEG_EPS: float = 1e-4
_PARALLEL_EPS: float = 1e-9


@dataclass(frozen=True)
class ProjectedSegment:
    """Один 2D-отрезок спроецированного ребра панели."""

    u0: float
    v0: float
    u1: float
    v1: float
    visible: bool
    panel_uid: str
    block_uid: str


@dataclass(frozen=True)
class OverallDim2D:
    """Проекция габаритного размера (Ш, В или Г) для отрисовки размерной линии."""

    axis: str  # "W" | "H" | "D"
    value_mm: float
    u0: float
    v0: float
    u1: float
    v1: float
    offset_dir: tuple[float, float]


@dataclass
class PanelAnchor2D:
    """Видимая 2D-точка привязки выноски для панели."""

    panel_uid: str
    block_uid: str
    u: float
    v: float
    depth: float
    bbox: tuple[float, float, float, float]  # (u_min, v_min, u_max, v_max)


@dataclass
class ProjectedDrawing2D:
    """Полный результат 3D→2D проекции набора панелей."""

    rot_x_deg: float
    rot_y_deg: float
    segments: list[ProjectedSegment] = field(default_factory=list)
    anchors: dict[str, PanelAnchor2D] = field(default_factory=dict)
    overall_dims: list[OverallDim2D] = field(default_factory=list)
    bounds_2d: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0)  # u_min, v_min, u_max, v_max
    size_xyz_mm: tuple[float, float, float] = (0.0, 0.0, 0.0)


@dataclass
class _Face2D:
    """Внутреннее представление передней грани панели в 2D + уравнение глубины z(u, v)."""

    panel_idx: int
    pts: tuple[tuple[float, float], ...]
    u_min: float
    v_min: float
    u_max: float
    v_max: float
    # z = a*u + b*v + c
    za: float
    zb: float
    zc: float
    max_z: float


def _panel_obb_world_corners(panel: Any) -> list[tuple[float, float, float]]:
    """Возвращает 8 мировых вершин OBB панели в каноническом порядке."""
    x0 = float(panel.x)
    y0 = float(panel.y)
    z0 = float(panel.z)
    w = float(panel.width)
    h = float(panel.height)
    d = float(panel.depth)
    cx = x0 + 0.5 * w
    cy = y0 + 0.5 * h
    cz = z0 + 0.5 * d
    hw, hh, hd = 0.5 * w, 0.5 * h, 0.5 * d

    local = (
        (-hw, -hh, -hd),
        (hw, -hh, -hd),
        (hw, hh, -hd),
        (-hw, hh, -hd),
        (-hw, -hh, hd),
        (hw, -hh, hd),
        (hw, hh, hd),
        (-hw, hh, hd),
    )

    rx = math.radians(float(getattr(panel, "rx", 0.0) or 0.0))
    ry = math.radians(float(getattr(panel, "ry", 0.0) or 0.0))
    rz = math.radians(float(getattr(panel, "rz", 0.0) or 0.0))

    if abs(rx) < 1e-9 and abs(ry) < 1e-9 and abs(rz) < 1e-9:
        return [(cx + lx, cy + ly, cz + lz) for lx, ly, lz in local]

    crx, srx = math.cos(rx), math.sin(rx)
    cry, sry = math.cos(ry), math.sin(ry)
    crz, srz = math.cos(rz), math.sin(rz)

    # Extrinsic XYZ = Rz @ Ry @ Rx
    r00 = crz * cry
    r01 = crz * sry * srx - srz * crx
    r02 = crz * sry * crx + srz * srx
    r10 = srz * cry
    r11 = srz * sry * srx + crz * crx
    r12 = srz * sry * crx - crz * srx
    r20 = -sry
    r21 = cry * srx
    r22 = cry * crx

    out: list[tuple[float, float, float]] = []
    for lx, ly, lz in local:
        wx = cx + r00 * lx + r01 * ly + r02 * lz
        wy = cy + r10 * lx + r11 * ly + r12 * lz
        wz = cz + r20 * lx + r21 * ly + r22 * lz
        out.append((wx, wy, wz))
    return out


def _point_in_convex_quad(u: float, v: float, pts: tuple[tuple[float, float], ...]) -> bool:
    """Проверяет попадание точки ``(u, v)`` внутрь выпуклого 2D-четырёхугольника."""
    sign = 0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        cross = (x2 - x1) * (v - y1) - (y2 - y1) * (u - x1)
        if abs(cross) <= 1e-7:
            continue
        cur = 1 if cross > 0.0 else -1
        if sign == 0:
            sign = cur
        elif cur != sign:
            return False
    return sign != 0


def _segment_intersection_t(
    ax: float, ay: float, bx: float, by: float,
    cx: float, cy: float, dx: float, dy: float,
) -> float | None:
    """Параметр ``t ∈ (0, 1)`` пересечения отрезка AB с отрезком CD."""
    abx, aby = bx - ax, by - ay
    cdx, cdy = dx - cx, dy - cy
    denom = abx * cdy - aby * cdx
    if abs(denom) < _PARALLEL_EPS:
        return None
    acx, acy = cx - ax, cy - ay
    t = (acx * cdy - acy * cdx) / denom
    s = (acx * aby - acy * abx) / denom
    if 1e-5 < t < 1.0 - 1e-5 and -1e-5 <= s <= 1.0 + 1e-5:
        return t
    return None


def _build_front_face(panel_idx: int, vpts: Sequence[tuple[float, float, float]]) -> _Face2D | None:
    """Строит 2D-представление передней грани (если нормаль направлена к камере ``nz > 0``)."""
    p0, p1, p2 = vpts[0], vpts[1], vpts[2]
    e1x, e1y, e1z = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
    e2x, e2y, e2z = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
    nx = e1y * e2z - e1z * e2y
    ny = e1z * e2x - e1x * e2z
    nz = e1x * e2y - e1y * e2x
    if nz <= 1e-6:
        return None

    # Плоскость: nx*u + ny*v + nz*z = d  =>  z = (-nx/nz)*u + (-ny/nz)*v + d/nz
    d = nx * p0[0] + ny * p0[1] + nz * p0[2]
    za = -nx / nz
    zb = -ny / nz
    zc = d / nz

    pts_2d = tuple((p[0], p[1]) for p in vpts)
    us = [p[0] for p in pts_2d]
    vs = [p[1] for p in pts_2d]
    zs = [p[2] for p in vpts]
    return _Face2D(
        panel_idx=panel_idx,
        pts=pts_2d,
        u_min=min(us),
        v_min=min(vs),
        u_max=max(us),
        v_max=max(vs),
        za=za,
        zb=zb,
        zc=zc,
        max_z=max(zs),
    )


def project_panels_2d(
    panels_with_blocks: Sequence[tuple[Any, str]],
    *,
    rot_x_deg: float = DEFAULT_DRAWING_ANGLES[0],
    rot_y_deg: float = DEFAULT_DRAWING_ANGLES[1],
    compute_hlr: bool = True,
) -> ProjectedDrawing2D:
    """Проецирует список пар ``(panel, block_uid)`` в 2D-векторный чертёж с HLR."""
    if not panels_with_blocks:
        return ProjectedDrawing2D(rot_x_deg=rot_x_deg, rot_y_deg=rot_y_deg)

    rmat = rotation_matrix_3x3(rot_x_deg, rot_y_deg)

    all_world_corners: list[list[tuple[float, float, float]]] = []
    min_wx = min_wy = min_wz = float("inf")
    max_wx = max_wy = max_wz = float("-inf")

    for panel, _buid in panels_with_blocks:
        wc = _panel_obb_world_corners(panel)
        all_world_corners.append(wc)
        for wx, wy, wz in wc:
            min_wx = min(min_wx, wx)
            min_wy = min(min_wy, wy)
            min_wz = min(min_wz, wz)
            max_wx = max(max_wx, wx)
            max_wy = max(max_wy, wy)
            max_wz = max(max_wz, wz)

    cx = 0.5 * (min_wx + max_wx)
    cy = 0.5 * (min_wy + max_wy)
    cz = 0.5 * (min_wz + max_wz)

    # Перевод в view-пространство (u = X_view, v = Y_view, z = Z_view, больше z — ближе к камере)
    view_corners: list[list[tuple[float, float, float]]] = []
    front_faces: list[_Face2D] = []
    anchors: dict[str, PanelAnchor2D] = {}

    u_min_all = v_min_all = float("inf")
    u_max_all = v_max_all = float("-inf")

    for p_idx, ((panel, buid), wc) in enumerate(zip(panels_with_blocks, all_world_corners, strict=True)):
        vc = [mat3_mul_vec(rmat, (wx - cx, wy - cy, wz - cz)) for wx, wy, wz in wc]
        view_corners.append(vc)
        us = [p[0] for p in vc]
        vs = [p[1] for p in vc]
        p_u_min, p_u_max = min(us), max(us)
        p_v_min, p_v_max = min(vs), max(vs)
        u_min_all = min(u_min_all, p_u_min)
        u_max_all = max(u_max_all, p_u_max)
        v_min_all = min(v_min_all, p_v_min)
        v_max_all = max(v_max_all, p_v_max)

        best_face_center: tuple[float, float, float] | None = None
        best_face_area = -1.0

        for f_idxs in _OBB_FACES:
            f_pts = [vc[i] for i in f_idxs]
            face = _build_front_face(p_idx, f_pts)
            if face is not None:
                front_faces.append(face)
                # Выбираем крупнейшую видимую грань для якоря выноски
                area = abs(
                    (f_pts[1][0] - f_pts[0][0]) * (f_pts[2][1] - f_pts[0][1])
                    - (f_pts[1][1] - f_pts[0][1]) * (f_pts[2][0] - f_pts[0][0])
                )
                if area > best_face_area:
                    best_face_area = area
                    best_face_center = (
                        0.25 * sum(p[0] for p in f_pts),
                        0.25 * sum(p[1] for p in f_pts),
                        0.25 * sum(p[2] for p in f_pts),
                    )

        puid = str(getattr(panel, "uid", "") or f"p_{p_idx}")
        if best_face_center is None:
            best_face_center = (
                0.5 * (p_u_min + p_u_max),
                0.5 * (p_v_min + p_v_max),
                sum(p[2] for p in vc) / 8.0,
            )
        anchors[puid] = PanelAnchor2D(
            panel_uid=puid,
            block_uid=buid,
            u=best_face_center[0],
            v=best_face_center[1],
            depth=best_face_center[2],
            bbox=(p_u_min, p_v_min, p_u_max, p_v_max),
        )

    segments: list[ProjectedSegment] = []
    for p_idx, ((panel, buid), vc) in enumerate(zip(panels_with_blocks, view_corners, strict=True)):
        puid = str(getattr(panel, "uid", "") or f"p_{p_idx}")
        for i0, i1 in _OBB_EDGES:
            a = vc[i0]
            b = vc[i1]
            du, dv = b[0] - a[0], b[1] - a[1]
            if du * du + dv * dv < _SEG_EPS:
                continue

            if not compute_hlr:
                segments.append(ProjectedSegment(a[0], a[1], b[0], b[1], True, puid, buid))
                continue

            e_umin = min(a[0], b[0])
            e_umax = max(a[0], b[0])
            e_vmin = min(a[1], b[1])
            e_vmax = max(a[1], b[1])
            e_min_z = min(a[2], b[2])

            candidate_faces: list[_Face2D] = []
            ts: list[float] = [0.0, 1.0]

            for face in front_faces:
                if face.max_z < e_min_z - _DEPTH_EPS:
                    continue
                if face.u_max < e_umin - 1e-4 or face.u_min > e_umax + 1e-4:
                    continue
                if face.v_max < e_vmin - 1e-4 or face.v_min > e_vmax + 1e-4:
                    continue
                candidate_faces.append(face)
                pts = face.pts
                for k in range(4):
                    c = pts[k]
                    d = pts[(k + 1) % 4]
                    t = _segment_intersection_t(a[0], a[1], b[0], b[1], c[0], c[1], d[0], d[1])
                    if t is not None:
                        ts.append(t)

            ts.sort()
            # Схлопываем близкие параметры t
            clean_ts: list[float] = [ts[0]]
            for t in ts[1:]:
                if t - clean_ts[-1] > 1e-4:
                    clean_ts.append(t)

            for k in range(len(clean_ts) - 1):
                t0, t1 = clean_ts[k], clean_ts[k + 1]
                tm = 0.5 * (t0 + t1)
                mu = a[0] + tm * du
                mv = a[1] + tm * dv
                mz = a[2] + tm * (b[2] - a[2])

                occluded = False
                for face in candidate_faces:
                    if not (face.u_min - 1e-4 <= mu <= face.u_max + 1e-4 and face.v_min - 1e-4 <= mv <= face.v_max + 1e-4):
                        continue
                    z_face = face.za * mu + face.zb * mv + face.zc
                    if z_face > mz + _DEPTH_EPS and _point_in_convex_quad(mu, mv, face.pts):
                        occluded = True
                        break

                su0 = a[0] + t0 * du
                sv0 = a[1] + t0 * dv
                su1 = a[0] + t1 * du
                sv1 = a[1] + t1 * dv
                segments.append(
                    ProjectedSegment(su0, sv0, su1, sv1, not occluded, puid, buid)
                )

    # Габаритные размеры Ш×В×Г (в 2D-проекции по мировому AABB)
    overall_dims = _compute_overall_dims_2d(
        rmat, (min_wx, min_wy, min_wz), (max_wx, max_wy, max_wz), (cx, cy, cz)
    )
    size_xyz = (
        round(max_wx - min_wx, 1),
        round(max_wy - min_wy, 1),
        round(max_wz - min_wz, 1),
    )

    return ProjectedDrawing2D(
        rot_x_deg=rot_x_deg,
        rot_y_deg=rot_y_deg,
        segments=segments,
        anchors=anchors,
        overall_dims=overall_dims,
        bounds_2d=(u_min_all, v_min_all, u_max_all, v_max_all),
        size_xyz_mm=size_xyz,
    )


def _compute_overall_dims_2d(
    rmat: Any,
    mn: tuple[float, float, float],
    mx: tuple[float, float, float],
    center: tuple[float, float, float],
) -> list[OverallDim2D]:
    """Строит 2D-проекции габаритных отрезков Ширины (X), Высоты (Y) и Глубины (Z)."""
    x0, y0, z0 = mn
    x1, y1, z1 = mx
    cx, cy, cz = center

    def proj(pt: tuple[float, float, float]) -> tuple[float, float]:
        v = mat3_mul_vec(rmat, (pt[0] - cx, pt[1] - cy, pt[2] - cz))
        return v[0], v[1]

    dims: list[OverallDim2D] = []
    # Ширина (X) по передней нижней кромке
    w_val = round(x1 - x0, 1)
    if w_val > 1.0:
        a, b = proj((x0, y0, z1)), proj((x1, y0, z1))
        if math.hypot(b[0] - a[0], b[1] - a[1]) > 5.0:
            dims.append(OverallDim2D("W", w_val, a[0], a[1], b[0], b[1], (0.0, -1.0)))

    # Высота (Y) по левой/правой передней вертикали
    h_val = round(y1 - y0, 1)
    if h_val > 1.0:
        a_l, b_l = proj((x0, y0, z1)), proj((x0, y1, z1))
        a_r, b_r = proj((x1, y0, z1)), proj((x1, y1, z1))
        if a_l[0] <= a_r[0]:
            a, b, odir = a_l, b_l, (-1.0, 0.0)
        else:
            a, b, odir = a_r, b_r, (1.0, 0.0)
        if math.hypot(b[0] - a[0], b[1] - a[1]) > 5.0:
            dims.append(OverallDim2D("H", h_val, a[0], a[1], b[0], b[1], odir))

    # Глубина (Z) по нижней правой/левой кромке
    d_val = round(z1 - z0, 1)
    if d_val > 1.0:
        a, b = proj((x1, y0, z0)), proj((x1, y0, z1))
        if math.hypot(b[0] - a[0], b[1] - a[1]) > 5.0:
            dims.append(OverallDim2D("D", d_val, a[0], a[1], b[0], b[1], (0.7, -0.7)))

    return dims
