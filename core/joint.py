"""Поиск стыка двух осевых панелей и проекция точки на стык."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any
from uuid import uuid4
import numpy as np

from core.logging_setup import get_logger

_log = get_logger("joint")


@dataclass
class Joint:
    """Прямоугольный стык (контакт двух AABB-панелей)."""
    panel_a: Any
    panel_b: Any
    # Точка-начало стыка (мировые координаты)
    origin: np.ndarray  # shape (3,)
    # Ось скольжения крепежа (единичный)
    slide_dir: np.ndarray
    # Вторая ось в плоскости стыка (если стык-площадка; иначе ~0)
    slide_dir2: np.ndarray
    # Диапазоны параметра t вдоль slide_dir: position = origin + t * slide_dir + s * slide_dir2
    t_min: float
    t_max: float
    s_min: float
    s_max: float
    # Нормаль сверления: из A в B
    drill_dir: np.ndarray
    drill_axis: str  # "X" | "Y" | "Z"


def _overlap_1d(a0, a1, b0, b1, tol=0.5, min_len: float = 0.5):
    """Перекрытие двух отрезков.

    Возвращает (lo, hi) только если длина перекрытия строго >= min_len.
    Касание ребром/углом (нулевая длина) больше не считается стыком.
    Параметр tol сохранён для совместимости вызовов; на длину не влияет.
    """
    lo = max(float(a0), float(b0))
    hi = min(float(a1), float(b1))
    if hi - lo < float(min_len):
        return None
    return (lo, hi)


def _panel_obb_arrays(p):
    """Возвращает (center, axes_3x3, half_extents) как np.ndarray float."""
    if hasattr(p, "obb"):
        c, axes, half = p.obb()
        return (
            np.asarray(c, dtype=float),
            np.asarray(axes, dtype=float),
            np.asarray(half, dtype=float),
        )
    cx = float(p.x) + float(p.width) * 0.5
    cy = float(p.y) + float(p.height) * 0.5
    cz = float(p.z) + float(p.depth) * 0.5
    return (
        np.array([cx, cy, cz], dtype=float),
        np.eye(3, dtype=float),
        np.array([float(p.width) * 0.5, float(p.height) * 0.5, float(p.depth) * 0.5], dtype=float),
    )


def _obb_interval(center: np.ndarray, axes: np.ndarray, half: np.ndarray, unit_dir: np.ndarray) -> tuple[float, float]:
    """Проекция OBB на единичную ось unit_dir -> (lo, hi)."""
    c_proj = float(np.dot(center, unit_dir))
    r = float(
        half[0] * abs(np.dot(axes[0], unit_dir))
        + half[1] * abs(np.dot(axes[1], unit_dir))
        + half[2] * abs(np.dot(axes[2], unit_dir))
    )
    return c_proj - r, c_proj + r


def _find_joint_obb(panel_a, panel_b, tol: float = 2.5) -> Joint | None:
    """Поиск плоского стыка двух OBB-панелей (с поддержкой произвольных поворотов, план §1.5)."""
    ca, ua, ha = _panel_obb_arrays(panel_a)
    cb, ub, hb = _panel_obb_arrays(panel_b)

    # Быстрая проверка по разделяющим осям (6 нормалей граней OBB)
    for u in (ua[0], ua[1], ua[2], ub[0], ub[1], ub[2]):
        a0, a1 = _obb_interval(ca, ua, ha, u)
        b0, b1 = _obb_interval(cb, ub, hb, u)
        if a1 < b0 - tol or b1 < a0 - tol:
            return None

    best_joint: Joint | None = None
    best_gap = float(tol) + 1.0

    # Проверяем каждую грань панели A (и симметрично грани панели B) как плоскость контакта
    candidate_bases = [
        (ua[0], ua[1], ua[2]),
        (ua[1], ua[0], ua[2]),
        (ua[2], ua[0], ua[1]),
        (ub[0], ub[1], ub[2]),
        (ub[1], ub[0], ub[2]),
        (ub[2], ub[0], ub[1]),
    ]

    for un_raw, e1_raw, e2_raw in candidate_bases:
        un = un_raw / max(float(np.linalg.norm(un_raw)), 1e-12)
        e1 = e1_raw / max(float(np.linalg.norm(e1_raw)), 1e-12)
        e2 = e2_raw / max(float(np.linalg.norm(e2_raw)), 1e-12)

        # Обе панели должны иметь грань, коллинеарную un (косинус >= 0.985, т.е. ~10°)
        align_a = max(abs(float(np.dot(ua[m], un))) for m in range(3))
        align_b = max(abs(float(np.dot(ub[m], un))) for m in range(3))
        if align_a < 0.985 or align_b < 0.985:
            continue

        a_lo, a_hi = _obb_interval(ca, ua, ha, un)
        b_lo, b_hi = _obb_interval(cb, ub, hb, un)

        gap_ab = abs(a_hi - b_lo)
        gap_ba = abs(b_hi - a_lo)
        if gap_ab <= tol and gap_ab <= gap_ba:
            gap = gap_ab
            pn = 0.5 * (a_hi + b_lo)
            drill = un.copy()  # из A в B
        elif gap_ba <= tol:
            gap = gap_ba
            pn = 0.5 * (b_hi + a_lo)
            drill = -un.copy()  # из A в B
        else:
            continue

        # Перекрытие в касательной плоскости (e1, e2)
        a1_lo, a1_hi = _obb_interval(ca, ua, ha, e1)
        b1_lo, b1_hi = _obb_interval(cb, ub, hb, e1)
        o1 = _overlap_1d(a1_lo, a1_hi, b1_lo, b1_hi, tol)
        if o1 is None:
            continue

        a2_lo, a2_hi = _obb_interval(ca, ua, ha, e2)
        b2_lo, b2_hi = _obb_interval(cb, ub, hb, e2)
        o2 = _overlap_1d(a2_lo, a2_hi, b2_lo, b2_hi, tol)
        if o2 is None:
            continue

        u0, u1 = o1
        v0, v1 = o2
        len1 = u1 - u0
        len2 = v1 - v0
        if len1 >= len2:
            origin = pn * un + u0 * e1 + 0.5 * (v0 + v1) * e2
            slide = e1.copy()
            slide2 = e2.copy()
            t_min, t_max = 0.0, float(len1)
            s_min, s_max = -0.5 * float(len2), 0.5 * float(len2)
        else:
            origin = pn * un + 0.5 * (u0 + u1) * e1 + v0 * e2
            slide = e2.copy()
            slide2 = e1.copy()
            t_min, t_max = 0.0, float(len2)
            s_min, s_max = -0.5 * float(len1), 0.5 * float(len1)

        dom_idx = int(np.argmax(np.abs(drill)))
        dom_axis = ("X", "Y", "Z")[dom_idx]

        if gap < best_gap:
            best_gap = gap
            best_joint = Joint(
                panel_a, panel_b,
                origin, slide, slide2,
                t_min, t_max, s_min, s_max,
                drill, dom_axis,
            )

    return best_joint


def find_joint(panel_a, panel_b, tol: float = 2.5) -> Joint | None:
    """
    Ищет контакт двух панелей (AABB или OBB при повороте, план §1.5).
    Стык = одна ось с зазором ~0 (касание граней), две другие — перекрытие.
    """
    a, b = panel_a, panel_b
    if getattr(a, "has_rotation", lambda: False)() or getattr(b, "has_rotation", lambda: False)():
        return _find_joint_obb(a, b, tol=tol)
    ax0, ay0, az0 = a.x, a.y, a.z
    ax1, ay1, az1 = a.x + a.width, a.y + a.height, a.z + a.depth
    bx0, by0, bz0 = b.x, b.y, b.z
    bx1, by1, bz1 = b.x + b.width, b.y + b.height, b.z + b.depth

    # Касание по X?
    touch_x = abs(ax1 - bx0) <= tol or abs(bx1 - ax0) <= tol
    touch_y = abs(ay1 - by0) <= tol or abs(by1 - ay0) <= tol
    touch_z = abs(az1 - bz0) <= tol or abs(bz1 - az0) <= tol

    oy = _overlap_1d(ay0, ay1, by0, by1, tol)
    oz = _overlap_1d(az0, az1, bz0, bz1, tol)
    ox = _overlap_1d(ax0, ax1, bx0, bx1, tol)

    # Приоритет: явная грань касания
    if touch_x and oy and oz:
        # плоскость YZ
        if abs(ax1 - bx0) <= tol:
            x = 0.5 * (ax1 + bx0)
            drill = np.array([1.0, 0.0, 0.0])  # A -> B (A слева, B справа)
        else:
            x = 0.5 * (bx1 + ax0)
            drill = np.array([-1.0, 0.0, 0.0])  # A -> B (A справа, B слева)
        y0, y1 = oy
        z0, z1 = oz
        # Скольжение вдоль длинной стороны стыка
        if (y1 - y0) >= (z1 - z0):
            origin = np.array([x, y0, 0.5 * (z0 + z1)])
            slide = np.array([0.0, 1.0, 0.0])
            slide2 = np.array([0.0, 0.0, 1.0])
            t_min, t_max = 0.0, y1 - y0
            s_min, s_max = z0 - origin[2], z1 - origin[2]
        else:
            origin = np.array([x, 0.5 * (y0 + y1), z0])
            slide = np.array([0.0, 0.0, 1.0])
            slide2 = np.array([0.0, 1.0, 0.0])
            t_min, t_max = 0.0, z1 - z0
            s_min, s_max = y0 - origin[1], y1 - origin[1]
        return Joint(a, b, origin, slide, slide2, t_min, t_max, s_min, s_max, drill, "X")

    if touch_y and ox and oz:
        if abs(ay1 - by0) <= tol:
            y = 0.5 * (ay1 + by0)
            drill = np.array([0.0, 1.0, 0.0])
        else:
            y = 0.5 * (by1 + ay0)
            drill = np.array([0.0, -1.0, 0.0])
        x0, x1 = ox
        z0, z1 = oz
        if (x1 - x0) >= (z1 - z0):
            origin = np.array([x0, y, 0.5 * (z0 + z1)])
            slide = np.array([1.0, 0.0, 0.0])
            slide2 = np.array([0.0, 0.0, 1.0])
            t_min, t_max = 0.0, x1 - x0
            s_min, s_max = z0 - origin[2], z1 - origin[2]
        else:
            origin = np.array([0.5 * (x0 + x1), y, z0])
            slide = np.array([0.0, 0.0, 1.0])
            slide2 = np.array([1.0, 0.0, 0.0])
            t_min, t_max = 0.0, z1 - z0
            s_min, s_max = x0 - origin[0], x1 - origin[0]
        return Joint(a, b, origin, slide, slide2, t_min, t_max, s_min, s_max, drill, "Y")

    if touch_z and ox and oy:
        if abs(az1 - bz0) <= tol:
            z = 0.5 * (az1 + bz0)
            drill = np.array([0.0, 0.0, 1.0])
        else:
            z = 0.5 * (bz1 + az0)
            drill = np.array([0.0, 0.0, -1.0])
        x0, x1 = ox
        y0, y1 = oy
        if (x1 - x0) >= (y1 - y0):
            origin = np.array([x0, 0.5 * (y0 + y1), z])
            slide = np.array([1.0, 0.0, 0.0])
            slide2 = np.array([0.0, 1.0, 0.0])
            t_min, t_max = 0.0, x1 - x0
            s_min, s_max = y0 - origin[1], y1 - origin[1]
        else:
            origin = np.array([0.5 * (x0 + x1), y0, z])
            slide = np.array([0.0, 1.0, 0.0])
            slide2 = np.array([1.0, 0.0, 0.0])
            t_min, t_max = 0.0, y1 - y0
            s_min, s_max = x0 - origin[0], x1 - origin[0]
        return Joint(a, b, origin, slide, slide2, t_min, t_max, s_min, s_max, drill, "Z")

    return None


def _panel_local_drill_axis(panel, drill_dir, fallback_axis: str = "X") -> str:
    """Определяет локальную ось сверления ('X'|'Y'|'Z') панели по мировому вектору drill_dir."""
    if drill_dir is not None and hasattr(panel, "has_rotation") and panel.has_rotation() and hasattr(panel, "unrotate_vector"):
        lx, ly, lz = panel.unrotate_vector(float(drill_dir[0]), float(drill_dir[1]), float(drill_dir[2]))
        vals = (abs(lx), abs(ly), abs(lz))
        idx = 0 if (vals[0] >= vals[1] and vals[0] >= vals[2]) else (1 if vals[1] >= vals[2] else 2)
        return ("X", "Y", "Z")[idx]
    return fallback_axis


def _panel_thickness(panel) -> float:
    """Возвращает толщину детали через panel.get_thickness() (с fallback для тестовых стабов)."""
    if hasattr(panel, "get_thickness") and callable(panel.get_thickness):
        return float(panel.get_thickness())
    if getattr(panel, "thickness_axis", None) is not None:
        ta = panel.thickness_axis
        dims = (float(panel.width), float(panel.height), float(panel.depth))
        if isinstance(ta, str) and ta.upper() in ("X", "Y", "Z"):
            return dims[("X", "Y", "Z").index(ta.upper())]
        return dims[int(ta) % 3]
    return float(min(panel.width, panel.height, panel.depth))


def is_face_drilling(panel, axis: str) -> bool:
    """Определяет, сверлится ли деталь в пласть (вдоль оси толщины panel.get_thickness()) или в торец."""
    thickness = _panel_thickness(panel)
    dims = {"X": float(panel.width), "Y": float(panel.height), "Z": float(panel.depth)}
    if getattr(panel, "thickness_axis", None) is not None:
        ta = panel.thickness_axis
        if isinstance(ta, str) and ta.upper() in ("X", "Y", "Z"):
            ta_axis = ta.upper()
        else:
            ta_axis = ("X", "Y", "Z")[int(ta) % 3]
        if abs(dims[ta_axis] - thickness) < 1e-6:
            return axis == ta_axis
    if axis in dims and abs(dims[axis] - thickness) < 1e-6:
        return True
    min_dim_axis = min(dims, key=lambda k: dims[k])
    return axis == min_dim_axis


def clamp_joint_point(joint: Joint, world_point: np.ndarray, margin: float = 20.0) -> np.ndarray:
    """Проецирует точку на плоскость/отрезок стыка с отступами от краёв."""
    o = joint.origin
    d1 = joint.slide_dir
    d2 = joint.slide_dir2
    rel = world_point - o
    t = float(np.dot(rel, d1))
    s = float(np.dot(rel, d2)) if np.linalg.norm(d2) > 1e-9 else 0.0

    t0 = joint.t_min + margin
    t1 = joint.t_max - margin
    if t1 < t0:
        t = 0.5 * (joint.t_min + joint.t_max)
    else:
        t = min(max(t, t0), t1)

    s0 = joint.s_min + margin * 0.25
    s1 = joint.s_max - margin * 0.25
    if s1 < s0:
        s = 0.5 * (joint.s_min + joint.s_max)
    else:
        s = min(max(s, s0), s1)

    return o + t * d1 + s * d2


SINGLE_FASTENER_PRESET_ID = "single_fastener"
JOINT_SCHEME_PRESET_ID = "joint_scheme"
DEFAULT_SINGLE_EDGE_MARGIN_MM = 10.0


def single_joint_edge_margin(diameter: float = 7.0, margin: float | None = None) -> float:
    """Минимальный безопасный отступ одиночного крепежа от краёв стыка (мм)."""
    if margin is not None:
        return max(1.0, float(margin))
    return max(DEFAULT_SINGLE_EDGE_MARGIN_MM, float(diameter) * 0.5 + 2.0)


def project_point_on_joint_axis(
    joint: Joint,
    world_point,
    *,
    margin: float | None = None,
    diameter: float = 7.0,
) -> tuple[float, np.ndarray]:
    """Проецирует мировую точку на осевую линию стыка (t — вдоль стыка, s — строго по центру)."""
    pt = np.asarray(world_point, dtype=float)
    o = np.asarray(joint.origin, dtype=float)
    d1 = np.asarray(joint.slide_dir, dtype=float)
    d1_len = float(np.linalg.norm(d1))
    if d1_len > 1e-12:
        d1 = d1 / d1_len
    d2 = np.asarray(joint.slide_dir2, dtype=float)
    mid_s = 0.5 * (float(joint.s_min) + float(joint.s_max))

    eff_margin = single_joint_edge_margin(diameter=diameter, margin=margin)
    t0 = float(joint.t_min) + eff_margin
    t1 = float(joint.t_max) - eff_margin
    if t1 < t0:
        t = 0.5 * (float(joint.t_min) + float(joint.t_max))
    else:
        raw_t = float(np.dot(pt - o, d1))
        t = min(max(raw_t, t0), t1)

    world_pos = o + float(t) * d1 + mid_s * d2
    return float(t), world_pos


def project_ray_on_joint_axis(
    joint: Joint,
    ray_origin,
    ray_dir,
    *,
    margin: float | None = None,
    diameter: float = 7.0,
) -> tuple[float, np.ndarray]:
    """Находит ближайшую к лучу камеры точку на центральной линии стыка.

    Ось t свободно скользит вдоль ``joint.slide_dir`` (в безопасных границах),
    поперечная координата s всегда зафиксирована строго в середине стыка.
    Работает стабильно под любым углом камеры (включая ортовиды).
    """
    ro = np.asarray(ray_origin, dtype=float)
    rd = np.asarray(ray_dir, dtype=float)
    rd_len = float(np.linalg.norm(rd))
    o = np.asarray(joint.origin, dtype=float)
    d1 = np.asarray(joint.slide_dir, dtype=float)
    d1_len = float(np.linalg.norm(d1))
    d2 = np.asarray(joint.slide_dir2, dtype=float)
    mid_s = 0.5 * (float(joint.s_min) + float(joint.s_max))
    mid_t = 0.5 * (float(joint.t_min) + float(joint.t_max))

    if d1_len < 1e-12:
        return mid_t, o + mid_s * d2
    d1 = d1 / d1_len
    line_origin = o + mid_s * d2

    if rd_len < 1e-12:
        return project_point_on_joint_axis(joint, line_origin + mid_t * d1, margin=margin, diameter=diameter)
    d2_ray = rd / rd_len

    w0 = line_origin - ro
    b = float(np.dot(d1, d2_ray))
    d = float(np.dot(d1, w0))
    e = float(np.dot(d2_ray, w0))
    denom = 1.0 - b * b

    if abs(denom) < 1e-8:
        # Луч почти параллелен линии стыка — пробуем пересечение с плоскостью стыка
        n = np.asarray(joint.drill_dir, dtype=float)
        nn = float(np.linalg.norm(n))
        if nn > 1e-12:
            n = n / nn
            p_denom = float(np.dot(d2_ray, n))
            if abs(p_denom) > 1e-8:
                u_plane = float(np.dot(line_origin - ro, n)) / p_denom
                hit = ro + max(0.0, u_plane) * d2_ray
                return project_point_on_joint_axis(joint, hit, margin=margin, diameter=diameter)
        return project_point_on_joint_axis(joint, line_origin + mid_t * d1, margin=margin, diameter=diameter)

    u_ray = (e - b * d) / denom
    if u_ray < 0.0:
        raw_t = -d
    else:
        raw_t = (b * e - d) / denom

    eff_margin = single_joint_edge_margin(diameter=diameter, margin=margin)
    t0 = float(joint.t_min) + eff_margin
    t1 = float(joint.t_max) - eff_margin
    if t1 < t0:
        t = mid_t
    else:
        t = min(max(raw_t, t0), t1)

    return float(t), line_origin + float(t) * d1


# Пресеты крепежа по стыку: раскладка (шаг/число) + ссылка на каталог.
# diameter/depth подтягиваются из CatalogService при первом обращении (см. _enrich_presets).
FASTENER_PRESETS: dict[str, dict] = {
    SINGLE_FASTENER_PRESET_ID: {
        "label": "Одиночный крепёж",
        "fastener_id": "fst_conf_7x50",
        "diameter": 7.0,
        "depth": 42.0,
        "count": 1,
        "margin": DEFAULT_SINGLE_EDGE_MARGIN_MM,
        "pitch": None,
        "single": True,
    },
    "confirmat_3": {
        "label": "Конфирмат ×3 (отступ 50)",
        "fastener_id": "fst_conf_7x50",
        "diameter": 7.0,
        "depth": 42.0,
        "count": 3,
        "margin": 50.0,
        "pitch": None,
    },
    "confirmat_128": {
        "label": "Конфирмат шаг 128 (отступ 50)",
        "fastener_id": "fst_conf_7x50",
        "diameter": 7.0,
        "depth": 42.0,
        "count": None,
        "margin": 50.0,
        "pitch": 128.0,
    },
    "dowel_96": {
        "label": "Шкант Ø8 шаг 96 (отступ 50)",
        "fastener_id": "fst_dowel_8x30",
        "diameter": 8.0,
        "depth": 24.0,
        "count": None,
        "margin": 50.0,
        "pitch": 96.0,
    },
    "confirmat_2": {
        "label": "Конфирмат ×2 (отступ 50)",
        "fastener_id": "fst_conf_7x50",
        "diameter": 7.0,
        "depth": 42.0,
        "count": 2,
        "margin": 50.0,
        "pitch": None,
    },
}

FASTENER_PRESET_ORDER = [
    SINGLE_FASTENER_PRESET_ID,
    "confirmat_3",
    "confirmat_128",
    "dowel_96",
    "confirmat_2",
]

_presets_enriched = False


def resolve_fastener(fastener=None, fastener_id: str | None = None):
    """Достаёт объект Fastener из аргумента или каталога. None — если нет."""
    if fastener is not None:
        return fastener
    fid = (fastener_id or "").strip()
    if not fid or fid.startswith("ctor_"):
        return None
    try:
        from core.catalog import CatalogService
        return CatalogService.instance().get_fastener(fid)
    except Exception:  # noqa: BLE001 — граница каталога SQLite
        _log.exception("resolve_fastener(%s) failed", fid)
        return None


def _enrich_presets_from_catalog() -> None:
    """Один раз подставляет diameter/depth из каталога крепежа (для UI)."""
    global _presets_enriched
    if _presets_enriched:
        return
    _presets_enriched = True
    try:
        from core.catalog import CatalogService
        cat = CatalogService.instance()
        for preset in FASTENER_PRESETS.values():
            fid = preset.get("fastener_id")
            if not fid:
                continue
            f = cat.get_fastener(fid)
            if f is None:
                continue
            # UI-ориентир: диаметр пласти, глубина торца
            if f.drill_face_diameter > 0:
                preset["diameter"] = float(f.drill_face_diameter)
            elif f.diameter_mm > 0:
                preset["diameter"] = float(f.diameter_mm)
            if f.drill_edge_depth > 0:
                preset["depth"] = float(f.drill_edge_depth)
            elif f.length_mm > 0:
                preset["depth"] = float(f.length_mm)
    except Exception:  # noqa: BLE001 — граница каталога
        _log.exception("preset catalog enrich failed")


def get_fastener_preset(preset_id: str) -> dict:
    """Возвращает пресет с актуальными diameter/depth из каталога."""
    _enrich_presets_from_catalog()
    return FASTENER_PRESETS.get(preset_id, {})


def joint_array_points(
    joint: Joint,
    count: int | None = 3,
    margin: float | None = None,
    diameter: float = 7.0,
    center_t: float | None = None,
    pitch: float | None = None,
) -> list[np.ndarray]:
    """
    Массив точек крепежа вдоль стыка.

    - count: равномерно на [t_min+margin, t_max-margin]
    - pitch: шаг мм от t0; count игнорируется (или ограничивает число)
    - center_t: сдвиг группы к курсору в пределах стыка
    """
    if margin is None:
        margin = max(18.0, float(diameter) * 2.0)
    o = joint.origin
    d1 = joint.slide_dir
    d2 = joint.slide_dir2
    s = 0.5 * (joint.s_min + joint.s_max)
    t0 = joint.t_min + margin
    t1 = joint.t_max - margin
    if t1 < t0:
        tm = 0.5 * (joint.t_min + joint.t_max)
        return [o + tm * d1 + s * d2]

    span = t1 - t0
    ts: list[float] = []

    if pitch is not None and float(pitch) > 1e-6:
        p = float(pitch)
        t = t0
        while t <= t1 + 1e-6:
            ts.append(t)
            t += p
        if not ts:
            ts = [0.5 * (t0 + t1)]
        if count is not None and int(count) > 0 and len(ts) > int(count):
            # оставить count точек ближе к центру / center_t
            ref = float(center_t) if center_t is not None else 0.5 * (t0 + t1)
            ts.sort(key=lambda x: abs(x - ref))
            ts = sorted(ts[: int(count)])
    else:
        n = max(1, min(int(count or 3), 12))
        if n <= 1:
            ts = [0.5 * (t0 + t1)]
        else:
            ts = [t0 + span * i / (n - 1) for i in range(n)]

    if center_t is not None and ts:
        mid = 0.5 * (ts[0] + ts[-1])
        shift = float(center_t) - mid
        ts = [t + shift for t in ts]
        if ts[0] < t0:
            sh = t0 - ts[0]
            ts = [t + sh for t in ts]
        if ts[-1] > t1:
            sh = t1 - ts[-1]
            ts = [t + sh for t in ts]

    return [o + float(t) * d1 + s * d2 for t in ts]


def world_to_local_hole(panel, world_pt: np.ndarray, drill_axis: str, depth: float, radius: float, drill_dir=None):
    """Локальные координаты отверстия на панели (точка входа на грани)."""
    if hasattr(panel, "world_to_local") and getattr(panel, "has_rotation", lambda: False)():
        lx, ly, lz = panel.world_to_local(float(world_pt[0]), float(world_pt[1]), float(world_pt[2]))
    else:
        lx = float(world_pt[0] - panel.x)
        ly = float(world_pt[1] - panel.y)
        lz = float(world_pt[2] - panel.z)
    loc_axis = _panel_local_drill_axis(panel, drill_dir, drill_axis)
    # Прижимаем точку входа к соответствующей грани по оси сверления
    if loc_axis == "X":
        if lx < panel.width * 0.5:
            lx = 0.0
        else:
            lx = panel.width
        ly = min(max(ly, radius), panel.height - radius)
        lz = min(max(lz, radius), panel.depth - radius)
    elif loc_axis == "Y":
        if ly < panel.height * 0.5:
            ly = 0.0
        else:
            ly = panel.height
        lx = min(max(lx, radius), panel.width - radius)
        lz = min(max(lz, radius), panel.depth - radius)
    else:
        if lz < panel.depth * 0.5:
            lz = 0.0
        else:
            lz = panel.depth
        lx = min(max(lx, radius), panel.width - radius)
        ly = min(max(ly, radius), panel.height - radius)
    return (lx, ly, lz, radius, depth, loc_axis)


def _hole_dims_for_fastener(
    panel,
    axis: str,
    diameter: float,
    depth: float,
    fastener=None,
    issues: list | None = None,
    *,
    face_diameter: float | None = None,
    face_depth: float | None = None,
    edge_diameter: float | None = None,
    edge_depth: float | None = None,
):
    """Диаметр и глубина сверления для одной панели (пласть / торец).

    Приоритет:
    1) Явные переопределения конструктора крепежа (face_diameter / face_depth / edge_diameter / edge_depth);
    2) Правила Fastener из каталога (drill_face_* / drill_edge_* / drill_through);
    3) Legacy-эвристика по диаметру.
    """
    is_face = is_face_drilling(panel, axis)
    thickness = _panel_thickness(panel)
    f_dia_override = float(face_diameter) if (face_diameter is not None and float(face_diameter) > 0) else None
    f_dep_override = float(face_depth) if (face_depth is not None and float(face_depth) > 0) else None
    e_dia_override = float(edge_diameter) if (edge_diameter is not None and float(edge_diameter) > 0) else None
    e_dep_override = float(edge_depth) if (edge_depth is not None and float(edge_depth) > 0) else None

    if fastener is not None:
        # Совместимость с толщиной детали (п. 1.8: лог + сбор замечаний Issue)
        tmin = float(getattr(fastener, "min_panel_thickness", 0) or 0)
        tmax = float(getattr(fastener, "max_panel_thickness", 0) or 0)
        if tmin > 0 and thickness + 1e-6 < tmin:
            _log.warning(
                "Fastener %s: thickness %.1f < min %.1f",
                getattr(fastener, "id", "?"), thickness, tmin,
            )
        if tmax > 0 and thickness - 1e-6 > tmax:
            _log.warning(
                "Fastener %s: thickness %.1f > max %.1f",
                getattr(fastener, "id", "?"), thickness, tmax,
            )
        try:
            from core.issues import check_fastener_thickness_issue, record_panel_issue
            iss = check_fastener_thickness_issue(panel, fastener)
            if iss is not None:
                record_panel_issue(panel, iss)
                if issues is not None and not any(
                    x.code == iss.code and x.message == iss.message for x in issues
                ):
                    issues.append(iss)
        except Exception:  # noqa: BLE001 — не рвём сверление из-за issues
            _log.exception("Failed to record fastener thickness issue")

        if is_face:
            dia = f_dia_override if f_dia_override is not None else float(
                getattr(fastener, "drill_face_diameter", 0)
                or getattr(fastener, "diameter_mm", 0)
                or diameter
            )
            if f_dep_override is not None:
                dep = min(f_dep_override, thickness)
            elif getattr(fastener, "drill_through", False) or f_dia_override is not None:
                dep = thickness
            else:
                face_d = float(getattr(fastener, "drill_face_depth", 0) or 0)
                dep = min(face_d, thickness) if face_d > 0 else thickness
            return dia, float(dep)

        dia = e_dia_override if e_dia_override is not None else float(
            getattr(fastener, "drill_edge_diameter", 0)
            or getattr(fastener, "diameter_mm", 0)
            or diameter
        )
        if e_dep_override is not None:
            dep = e_dep_override
        else:
            edge_d = float(getattr(fastener, "drill_edge_depth", 0) or 0)
            dep = edge_d if edge_d > 0 else float(depth)
        return dia, float(dep)

    if (
        f_dia_override is not None
        or f_dep_override is not None
        or e_dia_override is not None
        or e_dep_override is not None
    ):
        if is_face:
            dep = min(f_dep_override, thickness) if f_dep_override is not None else thickness
            return float(f_dia_override if f_dia_override is not None else diameter), float(dep)
        return (
            float(e_dia_override if e_dia_override is not None else diameter),
            float(e_dep_override if e_dep_override is not None else depth),
        )

    # Legacy fallback (нет записи каталога)
    if abs(diameter - 7.0) < 0.6:  # конфирмат
        if is_face:
            return 7.0, thickness
        return 5.0, min(float(depth), 38.0)
    if abs(diameter - 8.0) < 0.6:  # шкант
        if is_face:
            return 8.0, min(max(1.0, thickness - 2.0), 12.0)
        return 8.0, 24.0
    if is_face:
        return float(diameter), thickness
    return float(diameter), float(depth)


def _place_hole_along_axis(panel, axis: str, lx, ly, lz, radius, actual_depth):
    """Ставит старт отверстия у ближайшей грани по оси сверления, клип поперёк."""
    if axis == "X":
        d = min(actual_depth, max(3.0, panel.width))
        if abs(lx - panel.width) <= abs(lx - 0.0):
            lx = max(0.0, panel.width - d)
        else:
            lx = 0.0
        ly = float(np.clip(ly, radius + 1.0, max(radius + 1.0, panel.height - radius - 1.0)))
        lz = float(np.clip(lz, radius + 1.0, max(radius + 1.0, panel.depth - radius - 1.0)))
    elif axis == "Y":
        d = min(actual_depth, max(3.0, panel.height))
        if abs(ly - panel.height) <= abs(ly - 0.0):
            ly = max(0.0, panel.height - d)
        else:
            ly = 0.0
        lx = float(np.clip(lx, radius + 1.0, max(radius + 1.0, panel.width - radius - 1.0)))
        lz = float(np.clip(lz, radius + 1.0, max(radius + 1.0, panel.depth - radius - 1.0)))
    else:
        d = min(actual_depth, max(3.0, panel.depth))
        if abs(lz - panel.depth) <= abs(lz - 0.0):
            lz = max(0.0, panel.depth - d)
        else:
            lz = 0.0
        lx = float(np.clip(lx, radius + 1.0, max(radius + 1.0, panel.width - radius - 1.0)))
        ly = float(np.clip(ly, radius + 1.0, max(radius + 1.0, panel.height - radius - 1.0)))
    return lx, ly, lz, d


def _avoid_grooves(panel, hole: tuple, max_passes: int = 3) -> tuple:
    """Сдвигает отверстие из паза. Работает по всем осям, с повторной проверкой.

    Возвращает скорректированный hole. Если безопасной позиции нет — исходный hole
    (вызывающий код может решить, принимать ли его).
    Сдвиг выполняется в мировых поперечных координатах внутри локальной СК панели.
    """
    if not hasattr(panel, "check_hole_groove_collision"):
        return hole
    if not panel.check_hole_groove_collision(hole):
        return hole

    lx, ly, lz, radius, depth, axis = hole[:6]
    grooves = list(getattr(panel, "grooves", []) or [])
    if not grooves:
        return hole

    for _ in range(max_passes):
        if not panel.check_hole_groove_collision((lx, ly, lz, radius, depth, axis)):
            break
        moved = False
        for g in grooves:
            gx, gy, gz, gw, gh, gd = g
            # AABB паза
            g_xmin, g_xmax = gx, gx + gw
            g_ymin, g_ymax = gy, gy + gh
            g_zmin, g_zmax = gz, gz + gd
            pad = float(radius) + 4.0

            # Сдвигаем поперёк оси сверления (вдоль осей, где паз имеет протяжённость)
            candidates = []
            # По X
            if lx + radius > g_xmin and lx - radius < g_xmax:
                candidates.append(("x", g_xmax + pad))
                candidates.append(("x", g_xmin - pad))
            # По Y
            if ly + radius > g_ymin and ly - radius < g_ymax:
                candidates.append(("y", g_ymax + pad))
                candidates.append(("y", g_ymin - pad))
            # По Z
            if lz + radius > g_zmin and lz - radius < g_zmax:
                candidates.append(("z", g_zmax + pad))
                candidates.append(("z", g_zmin - pad))

            for which, val in candidates:
                nlx, nly, nlz = lx, ly, lz
                if which == "x":
                    nlx = val
                elif which == "y":
                    nly = val
                else:
                    nlz = val
                # В пределах панели
                nlx = float(np.clip(nlx, radius + 1.0, max(radius + 1.0, panel.width - radius - 1.0)))
                nly = float(np.clip(nly, radius + 1.0, max(radius + 1.0, panel.height - radius - 1.0)))
                nlz = float(np.clip(nlz, radius + 1.0, max(radius + 1.0, panel.depth - radius - 1.0)))
                # Ось сверления не трогаем — старт уже на грани
                if axis == "X":
                    nlx = lx
                elif axis == "Y":
                    nly = ly
                else:
                    nlz = lz
                trial = (nlx, nly, nlz, radius, depth, axis)
                if not panel.check_hole_groove_collision(trial):
                    lx, ly, lz = nlx, nly, nlz
                    moved = True
                    break
            if moved:
                break
        if not moved:
            break

    return (lx, ly, lz, radius, depth, axis)


def make_joint_holes(
    joint: Joint,
    world_pt,
    diameter: float = 7.0,
    depth: float = 42.0,
    fastener=None,
    fastener_id: str | None = None,
    issues: list | None = None,
    *,
    face_diameter: float | None = None,
    face_depth: float | None = None,
    edge_diameter: float | None = None,
    edge_depth: float | None = None,
    butt_edge_depth: float | None = None,
):
    """
    Парные отверстия от плоскости стыка внутрь каждой панели.

    Правила сверления:
    - явные параметры конструктора (face_diameter / face_depth / edge_diameter / edge_depth / butt_edge_depth), если переданы;
    - для стыка торец-в-торец (обе панели сверлятся в торец) при заданном ``butt_edge_depth`` применяется глубина ``0,5 H``;
    - объект Fastener из каталога (или fastener_id);
    - diameter/depth — fallback, если каталог недоступен.

    Важно: поперечный сдвиг (защита от паза) применяется к ОБЕИМ панелям
    одинаково в мировых координатах — иначе крепёж получается несоосным.

    Формат: (lx, ly, lz, radius, depth, axis) — как в CADKernel.
    """
    axis = joint.drill_axis
    drill_dir = getattr(joint, "drill_dir", None)
    pt = np.asarray(world_pt, dtype=float).copy()
    fst = resolve_fastener(fastener=fastener, fastener_id=fastener_id)

    pa, pb = joint.panel_a, joint.panel_b
    loc_a0 = _panel_local_drill_axis(pa, drill_dir, axis)
    loc_b0 = _panel_local_drill_axis(pb, drill_dir, axis)
    is_butt_joint = (not is_face_drilling(pa, loc_a0)) and (not is_face_drilling(pb, loc_b0))
    eff_edge_depth = butt_edge_depth if (is_butt_joint and butt_edge_depth is not None) else edge_depth

    def build_raw(panel, world):
        if hasattr(panel, "world_to_local") and getattr(panel, "has_rotation", lambda: False)():
            lx, ly, lz = panel.world_to_local(float(world[0]), float(world[1]), float(world[2]))
        else:
            lx = float(world[0] - panel.x)
            ly = float(world[1] - panel.y)
            lz = float(world[2] - panel.z)
        loc_axis = _panel_local_drill_axis(panel, drill_dir, axis)
        is_face = is_face_drilling(panel, loc_axis)
        # Явный 0 в параметрах конструктора отключает соответствующее отверстие (например D=0, H=0 для VB20)
        if is_face:
            if (face_diameter is not None and float(face_diameter) <= 1e-6) or (
                face_depth is not None and float(face_depth) <= 1e-6
            ):
                return None
        else:
            if (edge_diameter is not None and float(edge_diameter) <= 1e-6) or (
                eff_edge_depth is not None and float(eff_edge_depth) <= 1e-6
            ):
                return None
        actual_dia, actual_depth = _hole_dims_for_fastener(
            panel,
            loc_axis,
            diameter,
            depth,
            fastener=fst,
            issues=issues,
            face_diameter=face_diameter,
            face_depth=face_depth,
            edge_diameter=edge_diameter,
            edge_depth=eff_edge_depth,
        )
        if actual_dia <= 1e-6 or actual_depth <= 1e-6:
            return None
        radius = actual_dia / 2.0
        lx, ly, lz, d = _place_hole_along_axis(panel, loc_axis, lx, ly, lz, radius, actual_depth)
        return (lx, ly, lz, radius, d, loc_axis)

    hole_a = build_raw(pa, pt)
    hole_b = build_raw(pb, pt)
    if hole_a is None and hole_b is None:
        return None, None
    if hole_a is None:
        return None, _avoid_grooves(pb, hole_b)
    if hole_b is None:
        return _avoid_grooves(pa, hole_a), None

    # Защита от паза: считаем желаемый мировой сдвиг поперечных координат
    # и применяем его к исходной world-точке, затем перестраиваем ОБЕ дырки.
    def transverse_world_delta(panel, hole_before, hole_after):
        """Дельта мировых координат, возникшая из сдвига локальных (кроме оси сверления)."""
        dx = (hole_after[0] - hole_before[0])
        dy = (hole_after[1] - hole_before[1])
        dz = (hole_after[2] - hole_before[2])
        loc_axis = hole_before[5] if len(hole_before) > 5 else axis
        # Ось сверления — локальный старт на грани, его не переносим в world-точку стыка
        if loc_axis == "X":
            dx = 0.0
        elif loc_axis == "Y":
            dy = 0.0
        else:
            dz = 0.0
        if hasattr(panel, "rotate_vector") and getattr(panel, "has_rotation", lambda: False)():
            wx, wy, wz = panel.rotate_vector(dx, dy, dz)
            return np.array([wx, wy, wz], dtype=float)
        return np.array([dx, dy, dz], dtype=float)

    shifted_pt = pt.copy()
    for panel, hole in ((pa, hole_a), (pb, hole_b)):
        avoided = _avoid_grooves(panel, hole)
        delta = transverse_world_delta(panel, hole, avoided)
        if np.linalg.norm(delta) > 1e-9:
            shifted_pt = shifted_pt + delta

    if np.linalg.norm(shifted_pt - pt) > 1e-9:
        # Перестраиваем оба отверстия из общей сдвинутой world-точки
        hole_a = build_raw(pa, shifted_pt)
        hole_b = build_raw(pb, shifted_pt)
        # Финальная проверка: если всё ещё конфликт — локальный avoid без ломки соосности
        # (сдвигаем оба одинаково ещё раз, если нужно)
        for _ in range(2):
            da = _avoid_grooves(pa, hole_a)
            db = _avoid_grooves(pb, hole_b)
            delta = transverse_world_delta(pa, hole_a, da) + transverse_world_delta(pb, hole_b, db)
            if np.linalg.norm(delta) < 1e-9:
                hole_a, hole_b = da, db
                break
            shifted_pt = shifted_pt + 0.5 * delta
            hole_a = build_raw(pa, shifted_pt)
            hole_b = build_raw(pb, shifted_pt)
        else:
            hole_a = _avoid_grooves(pa, hole_a)
            hole_b = _avoid_grooves(pb, hole_b)
    else:
        hole_a = _avoid_grooves(pa, hole_a)
        hole_b = _avoid_grooves(pb, hole_b)
        if not (getattr(pa, "has_rotation", lambda: False)() or getattr(pb, "has_rotation", lambda: False)()):
            # Если avoid сдвинул только одну — выровнять вторую по world
            wa = np.array([pa.x + hole_a[0], pa.y + hole_a[1], pa.z + hole_a[2]])
            wb = np.array([pb.x + hole_b[0], pb.y + hole_b[1], pb.z + hole_b[2]])
            # Поперечные координаты должны совпасть
            if axis == "X":
                mid_y, mid_z = 0.5 * (wa[1] + wb[1]), 0.5 * (wa[2] + wb[2])
                hole_a = (hole_a[0], mid_y - pa.y, mid_z - pa.z, hole_a[3], hole_a[4], hole_a[5])
                hole_b = (hole_b[0], mid_y - pb.y, mid_z - pb.z, hole_b[3], hole_b[4], hole_b[5])
            elif axis == "Y":
                mid_x, mid_z = 0.5 * (wa[0] + wb[0]), 0.5 * (wa[2] + wb[2])
                hole_a = (mid_x - pa.x, hole_a[1], mid_z - pa.z, hole_a[3], hole_a[4], hole_a[5])
                hole_b = (mid_x - pb.x, hole_b[1], mid_z - pb.z, hole_b[3], hole_b[4], hole_b[5])
            else:
                mid_x, mid_y = 0.5 * (wa[0] + wb[0]), 0.5 * (wa[1] + wb[1])
                hole_a = (mid_x - pa.x, mid_y - pa.y, hole_a[2], hole_a[3], hole_a[4], hole_a[5])
                hole_b = (mid_x - pb.x, mid_y - pb.y, hole_b[2], hole_b[3], hole_b[4], hole_b[5])

    return hole_a, hole_b


def make_joint_eccentric_cam_hole(
    joint: Joint,
    world_pt,
    *,
    cam_diameter: float,
    cam_depth: float,
    cam_offset_x: float,
) -> tuple[str | None, tuple | None]:
    """Строит перпендикулярное отверстие под чашку эксцентрика ``D2 × H2`` на расстоянии ``X`` от торца.

    Возвращает ``("a" | "b", (lx, ly, lz, radius, depth, cam_axis))`` для торцевой детали стыка
    или ``(None, None)``, если чашка не задана (``cam_diameter <= 0`` или ``cam_depth <= 0``)
    либо стык не является Т-образным (пласть ↔ торец).
    """
    dia = float(cam_diameter or 0.0)
    dep = float(cam_depth or 0.0)
    off_x = float(cam_offset_x or 0.0)
    if dia <= 1e-6 or dep <= 1e-6 or off_x <= 1e-6:
        return None, None

    axis = joint.drill_axis
    drill_dir = getattr(joint, "drill_dir", None)
    pa, pb = joint.panel_a, joint.panel_b
    loc_a = _panel_local_drill_axis(pa, drill_dir, axis)
    loc_b = _panel_local_drill_axis(pb, drill_dir, axis)
    face_a = is_face_drilling(pa, loc_a)
    face_b = is_face_drilling(pb, loc_b)

    if face_a and not face_b:
        target = "b"
        edge_panel = pb
        edge_axis = loc_b
    elif face_b and not face_a:
        target = "a"
        edge_panel = pa
        edge_axis = loc_a
    else:
        return None, None

    pt = np.asarray(world_pt, dtype=float)
    if hasattr(edge_panel, "world_to_local") and getattr(edge_panel, "has_rotation", lambda: False)():
        lx, ly, lz = edge_panel.world_to_local(float(pt[0]), float(pt[1]), float(pt[2]))
    else:
        lx = float(pt[0] - edge_panel.x)
        ly = float(pt[1] - edge_panel.y)
        lz = float(pt[2] - edge_panel.z)

    radius = dia * 0.5
    dims = {"X": float(edge_panel.width), "Y": float(edge_panel.height), "Z": float(edge_panel.depth)}
    # Смещаем центр чашки вглубь торцевой панели на точное расстояние X от плоскости стыка.
    # Для стяжек типа VB20 (X=9.5, D2=20, R=10) чашка штатно выходит на кромку, поэтому не
    # сдвигаем её искусственно на radius + 1.0 вдоль edge_axis.
    if edge_axis == "X":
        if abs(lx - dims["X"]) <= abs(lx - 0.0):
            lx = dims["X"] - off_x
        else:
            lx = off_x
        lx = float(np.clip(lx, 0.5, max(0.5, dims["X"] - 0.5)))
    elif edge_axis == "Y":
        if abs(ly - dims["Y"]) <= abs(ly - 0.0):
            ly = dims["Y"] - off_x
        else:
            ly = off_x
        ly = float(np.clip(ly, 0.5, max(0.5, dims["Y"] - 0.5)))
    else:
        if abs(lz - dims["Z"]) <= abs(lz - 0.0):
            lz = dims["Z"] - off_x
        else:
            lz = off_x
        lz = float(np.clip(lz, 0.5, max(0.5, dims["Z"] - 0.5)))

    # Ось сверления чашки — ось толщины торцевой панели (перпендикулярно плоскости детали)
    t_axis = str(getattr(edge_panel, "thickness_axis", "") or "").upper()
    if t_axis not in dims or t_axis == edge_axis:
        other_axes = [ax for ax in ("X", "Y", "Z") if ax != edge_axis]
        t_axis = min(other_axes, key=lambda ax: dims[ax])
    cam_axis = t_axis
    actual_depth = min(dep, max(2.0, dims[cam_axis]))

    # Чашка сверлится с базовой пласти (локальный 0 вдоль оси толщины) внутрь детали на глубину H2;
    # клип radius + 1.0 применяем только по продольной оси стыка (третьей оси), не трогая edge_axis.
    coords = {"X": float(lx), "Y": float(ly), "Z": float(lz)}
    coords[cam_axis] = 0.0
    slide_axes = [ax for ax in ("X", "Y", "Z") if ax not in (cam_axis, edge_axis)]
    for sax in slide_axes:
        coords[sax] = float(
            np.clip(coords[sax], radius + 1.0, max(radius + 1.0, dims[sax] - radius - 1.0))
        )

    return target, (coords["X"], coords["Y"], coords["Z"], float(radius), float(actual_depth), cam_axis)


def _hole_local_to_world_cylinder(panel, hole: tuple, part: str) -> dict[str, Any]:
    """Преобразует локальное отверстие панели ``(lx, ly, lz, r, depth, axis)`` в мировой цилиндр превью."""
    lx, ly, lz = float(hole[0]), float(hole[1]), float(hole[2])
    radius = float(hole[3])
    length = float(hole[4])
    loc_axis = str(hole[5] or "X").upper()

    if loc_axis == "X":
        ax_l, u_l, v_l = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)
    elif loc_axis == "Y":
        ax_l, u_l, v_l = (0.0, 1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)
    else:
        ax_l, u_l, v_l = (0.0, 0.0, 1.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)

    has_rot = hasattr(panel, "has_rotation") and panel.has_rotation()
    if has_rot and hasattr(panel, "local_to_world") and hasattr(panel, "rotate_vector"):
        start = np.asarray(panel.local_to_world(lx, ly, lz), dtype=float)
        axis_vec = np.asarray(panel.rotate_vector(*ax_l), dtype=float)
        u_vec = np.asarray(panel.rotate_vector(*u_l), dtype=float)
        v_vec = np.asarray(panel.rotate_vector(*v_l), dtype=float)
    else:
        start = np.array(
            [
                float(getattr(panel, "x", 0.0)) + lx,
                float(getattr(panel, "y", 0.0)) + ly,
                float(getattr(panel, "z", 0.0)) + lz,
            ],
            dtype=float,
        )
        axis_vec = np.asarray(ax_l, dtype=float)
        u_vec = np.asarray(u_l, dtype=float)
        v_vec = np.asarray(v_l, dtype=float)

    return {
        "part": part,
        "start": start,
        "axis_vec": axis_vec,
        "u_vec": u_vec,
        "v_vec": v_vec,
        "radius": radius,
        "length": length,
        "axis": loc_axis,
    }


def build_fastener_preview_cylinders(
    joint: Joint,
    world_pt,
    *,
    diameter: float = 7.0,
    depth: float = 42.0,
    fastener_id: str | None = None,
    face_diameter: float | None = None,
    face_depth: float | None = None,
    edge_diameter: float | None = None,
    edge_depth: float | None = None,
    butt_edge_depth: float | None = None,
    cam_diameter: float | None = None,
    cam_depth: float | None = None,
    cam_offset_x: float | None = None,
) -> list[dict[str, Any]]:
    """Строит точный набор 3D-цилиндров (мировые координаты) для превью крепежа на стыке.

    Использует ту же геометрию сверления, что и ``make_joint_holes`` / ``make_joint_eccentric_cam_hole``:
    - для конфирмата: ступенчатое отверстие в пласть ØD1×t и в торец ØD2×H1;
    - для эксцентриковой стяжки: шпилька ØD1×H1 в пласть, шток ØD×H в торец и чашка ØD2×H2 на X;
    - для VB20 (D=0, H=0): только шпилька ØD1×H1 и чашка ØD2×H2 без торцевого штока;
    - для шканта: ØD×H1 в пласть и ØD×H2 в торец (или по 0,5 H в стыке торец-торец).
    """
    if joint is None or world_pt is None:
        return []
    ha, hb = make_joint_holes(
        joint,
        world_pt,
        float(diameter),
        float(depth),
        fastener_id=fastener_id or None,
        face_diameter=face_diameter,
        face_depth=face_depth,
        edge_diameter=edge_diameter,
        edge_depth=edge_depth,
        butt_edge_depth=butt_edge_depth,
    )
    out: list[dict[str, Any]] = []
    if ha is not None:
        part_a = "face" if is_face_drilling(joint.panel_a, str(ha[5])) else "edge"
        out.append(_hole_local_to_world_cylinder(joint.panel_a, ha, part_a))
    if hb is not None:
        part_b = "face" if is_face_drilling(joint.panel_b, str(hb[5])) else "edge"
        out.append(_hole_local_to_world_cylinder(joint.panel_b, hb, part_b))

    if (
        cam_diameter is not None
        and cam_depth is not None
        and cam_offset_x is not None
        and float(cam_diameter) > 1e-6
        and float(cam_depth) > 1e-6
        and float(cam_offset_x) > 1e-6
    ):
        cam_side, cam_hole = make_joint_eccentric_cam_hole(
            joint,
            world_pt,
            cam_diameter=float(cam_diameter),
            cam_depth=float(cam_depth),
            cam_offset_x=float(cam_offset_x),
        )
        if cam_hole is not None and cam_side in ("a", "b"):
            cam_panel = joint.panel_a if cam_side == "a" else joint.panel_b
            out.append(_hole_local_to_world_cylinder(cam_panel, cam_hole, "cam"))
    return out


# ── Параметрические стыки (ревизия 2, п. 3.1) ─────────────────


@dataclass
class JointRecord:
    """Параметрическая запись стыка двух панелей внутри блока (ревизия 2, п. 3.1).

    Поля:
    - `uid`: уникальный идентификатор записи стыка;
    - `panel_a_uid`: uid первой панели стыка;
    - `panel_b_uid`: uid второй панели стыка;
    - `preset_id`: идентификатор пресета раскладки (например, `"confirmat_3"`, `"confirmat_128"`, `"dowel_96"`, `"confirmat_2"`);
    - `fastener_id`: канонический id крепежа из каталога (`"fst_conf_7x50"`, `"fst_dowel_8x30"`, …);
    - `params`: словарь параметров раскладки (`count`, `margin`, `pitch`, `diameter`, `depth`, `center_ratio`).
    """

    uid: str = ""
    panel_a_uid: str = ""
    panel_b_uid: str = ""
    preset_id: str = "confirmat_3"
    fastener_id: str = ""
    params: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.uid = str(self.uid or "").strip() or str(uuid4())
        self.panel_a_uid = str(self.panel_a_uid or "").strip()
        self.panel_b_uid = str(self.panel_b_uid or "").strip()
        self.preset_id = str(self.preset_id or "confirmat_3").strip() or "confirmat_3"

        raw_params = dict(self.params) if isinstance(self.params, dict) else {}
        preset = get_fastener_preset(self.preset_id) or FASTENER_PRESETS.get(self.preset_id, {})

        if not self.fastener_id:
            self.fastener_id = str(
                raw_params.get("fastener_id")
                or preset.get("fastener_id")
                or "fst_conf_7x50"
            )
        else:
            self.fastener_id = str(self.fastener_id).strip()

        if "margin" not in raw_params or raw_params["margin"] is None:
            m_val = preset.get("margin")
            raw_params["margin"] = float(m_val) if m_val is not None else 50.0
        else:
            raw_params["margin"] = float(raw_params["margin"])

        if "pitch" not in raw_params:
            p_val = preset.get("pitch")
            raw_params["pitch"] = float(p_val) if p_val is not None else None
        elif raw_params["pitch"] is not None:
            p_f = float(raw_params["pitch"])
            raw_params["pitch"] = p_f if p_f > 1e-6 else None

        if "count" not in raw_params:
            c_val = preset.get("count")
            raw_params["count"] = int(c_val) if c_val is not None else None
        elif raw_params["count"] is not None:
            c_i = int(raw_params["count"])
            raw_params["count"] = c_i if c_i > 0 else None

        if "d1" in raw_params and raw_params["d1"] is not None:
            raw_params["d1"] = float(raw_params["d1"])
            raw_params.setdefault("drill_face_diameter", raw_params["d1"])
        if "d2" in raw_params and raw_params["d2"] is not None:
            raw_params["d2"] = float(raw_params["d2"])
            raw_params.setdefault("drill_edge_diameter", raw_params["d2"])
        if "drill_face_diameter" in raw_params and raw_params["drill_face_diameter"] is not None:
            raw_params["drill_face_diameter"] = float(raw_params["drill_face_diameter"])
        if "drill_edge_diameter" in raw_params and raw_params["drill_edge_diameter"] is not None:
            raw_params["drill_edge_diameter"] = float(raw_params["drill_edge_diameter"])
        if "drill_edge_depth" in raw_params and raw_params["drill_edge_depth"] is not None:
            raw_params["drill_edge_depth"] = float(raw_params["drill_edge_depth"])
        if "h" in raw_params and raw_params["h"] is not None:
            raw_params["h"] = float(raw_params["h"])
        if "h1" in raw_params and raw_params["h1"] is not None:
            raw_params["h1"] = float(raw_params["h1"])

        if "diameter" not in raw_params or raw_params["diameter"] is None:
            raw_params["diameter"] = float(
                raw_params.get("drill_face_diameter")
                or raw_params.get("d1")
                or preset.get("diameter")
                or 7.0
            )
        else:
            raw_params["diameter"] = float(raw_params["diameter"])

        if "depth" not in raw_params or raw_params["depth"] is None:
            raw_params["depth"] = float(
                raw_params.get("drill_edge_depth")
                or preset.get("depth")
                or 42.0
            )
        else:
            raw_params["depth"] = float(raw_params["depth"])

        if "center_ratio" in raw_params and raw_params["center_ratio"] is not None:
            raw_params["center_ratio"] = float(raw_params["center_ratio"])

        if "center_offset" in raw_params and raw_params["center_offset"] is not None:
            raw_params["center_offset"] = float(raw_params["center_offset"])

        if "position_t" in raw_params and raw_params["position_t"] is not None:
            raw_params["position_t"] = float(raw_params["position_t"])

        is_scheme = (
            self.preset_id == JOINT_SCHEME_PRESET_ID
            or isinstance(raw_params.get("scheme"), dict)
            or bool(raw_params.get("scheme_id"))
        )
        if not is_scheme and (self.preset_id == SINGLE_FASTENER_PRESET_ID or bool(raw_params.get("single"))):
            raw_params["single"] = True
            raw_params["count"] = 1
            raw_params["pitch"] = None

        self.params = raw_params

    @property
    def margin(self) -> float:
        m_val = self.params.get("margin")
        return float(m_val) if m_val is not None else 50.0

    @margin.setter
    def margin(self, value: float) -> None:
        self.params["margin"] = float(value)

    @property
    def pitch(self) -> float | None:
        val = self.params.get("pitch")
        return float(val) if (val is not None and float(val) > 1e-6) else None

    @pitch.setter
    def pitch(self, value: float | None) -> None:
        self.params["pitch"] = float(value) if (value is not None and float(value) > 1e-6) else None

    @property
    def count(self) -> int | None:
        val = self.params.get("count")
        return int(val) if (val is not None and int(val) > 0) else None

    @count.setter
    def count(self, value: int | None) -> None:
        self.params["count"] = int(value) if (value is not None and int(value) > 0) else None

    @property
    def diameter(self) -> float:
        return float(self.params.get("diameter") or 7.0)

    @diameter.setter
    def diameter(self, value: float) -> None:
        self.params["diameter"] = float(value)

    @property
    def depth(self) -> float:
        return float(self.params.get("depth") or 42.0)

    @depth.setter
    def depth(self, value: float) -> None:
        self.params["depth"] = float(value)

    def apply_preset(self, preset_id: str) -> bool:
        """Обновляет пресет, `fastener_id` и параметры раскладки из справочника `FASTENER_PRESETS`."""
        preset = get_fastener_preset(preset_id) or FASTENER_PRESETS.get(preset_id, {})
        if not preset:
            return False
        self.preset_id = str(preset_id)
        if preset.get("fastener_id"):
            self.fastener_id = str(preset["fastener_id"])
        m_val = preset.get("margin")
        self.params["margin"] = float(m_val) if m_val is not None else 50.0
        p_val = preset.get("pitch")
        self.params["pitch"] = float(p_val) if p_val is not None else None
        c_val = preset.get("count")
        self.params["count"] = int(c_val) if c_val is not None else None
        self.params["diameter"] = float(preset.get("diameter") or self.diameter)
        self.params["depth"] = float(preset.get("depth") or self.depth)
        self.params.pop("scheme", None)
        self.params.pop("scheme_id", None)
        self.params.pop("scheme_name", None)
        if self.preset_id == SINGLE_FASTENER_PRESET_ID or bool(preset.get("single")):
            self.params["single"] = True
            self.params["count"] = 1
            self.params["pitch"] = None
        else:
            self.params.pop("single", None)
            self.params.pop("position_t", None)
        return True

    def snapshot_state(self) -> dict[str, Any]:
        """Возвращает полный словарь состояния записи для команд Undo/Redo."""
        return {
            "preset_id": str(self.preset_id),
            "fastener_id": str(self.fastener_id),
            "params": dict(self.params),
        }

    def restore_state(self, state: dict[str, Any]) -> None:
        """Восстанавливает состояние записи из снимка."""
        if "preset_id" in state:
            self.preset_id = str(state["preset_id"])
        if "fastener_id" in state:
            self.fastener_id = str(state["fastener_id"])
        if isinstance(state.get("params"), dict):
            self.params = dict(state["params"])

    def clone(self, *, new_id: bool = True) -> "JointRecord":
        return JointRecord(
            uid="" if new_id else self.uid,
            panel_a_uid=self.panel_a_uid,
            panel_b_uid=self.panel_b_uid,
            preset_id=self.preset_id,
            fastener_id=self.fastener_id,
            params=dict(self.params),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "uid": str(self.uid),
            "panel_a_uid": str(self.panel_a_uid),
            "panel_b_uid": str(self.panel_b_uid),
            "preset_id": str(self.preset_id),
            "fastener_id": str(self.fastener_id),
            "params": dict(self.params),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "JointRecord":
        if isinstance(data, cls):
            return data.clone(new_id=False)
        return cls(
            uid=str(data.get("uid") or ""),
            panel_a_uid=str(data.get("panel_a_uid") or ""),
            panel_b_uid=str(data.get("panel_b_uid") or ""),
            preset_id=str(data.get("preset_id") or "confirmat_3"),
            fastener_id=str(data.get("fastener_id") or ""),
            params=dict(data.get("params") or {}) if isinstance(data.get("params"), dict) else {},
        )

    @classmethod
    def from_scheme(
        cls,
        scheme: Any,
        panel_a_uid: str,
        panel_b_uid: str,
        *,
        uid: str = "",
    ) -> "JointRecord":
        """Создаёт ``JointRecord`` из параметрической схемы стыка ``JointScheme``."""
        from core.joint_schemes import JointScheme

        sch = scheme if isinstance(scheme, JointScheme) else JointScheme.from_dict(scheme)
        main_ref = sch.main_fastener
        params: dict[str, Any] = {
            "scheme_id": sch.id,
            "scheme_name": sch.name,
            "scheme": sch.to_dict(force_embed_model=True),
            "margin": float(sch.edge_offset_mm),
            "pitch": None,
            "count": None,
            "diameter": main_ref.effective_diameter(fallback=7.0),
            "depth": main_ref.effective_depth(fallback=42.0),
        }
        if main_ref.drill_face_diameter is not None:
            params["drill_face_diameter"] = float(main_ref.drill_face_diameter)
        if main_ref.drill_edge_diameter is not None:
            params["drill_edge_diameter"] = float(main_ref.drill_edge_diameter)
        if main_ref.drill_edge_depth is not None:
            params["drill_edge_depth"] = float(main_ref.drill_edge_depth)
        return cls(
            uid=uid,
            panel_a_uid=panel_a_uid,
            panel_b_uid=panel_b_uid,
            preset_id=JOINT_SCHEME_PRESET_ID,
            fastener_id=main_ref.fastener_id,
            params=params,
        )


def holes_equal(a: tuple, b: tuple, tol: float = 1e-4) -> bool:
    """Сравнивает два кортежа отверстий `(lx, ly, lz, radius, depth, axis)` с допуском `tol`."""
    if len(a) < 6 or len(b) < 6:
        return False
    if str(a[5]).upper() != str(b[5]).upper():
        return False
    return all(abs(float(a[i]) - float(b[i])) <= tol for i in range(5))


def _contains_hole(holes_list: list[tuple], target: tuple, tol: float = 1e-4) -> bool:
    return any(holes_equal(h, target, tol=tol) for h in holes_list)


def hole_geometry(hole) -> tuple:
    """Первые 6 полей отверстия (lx, ly, lz, radius, depth, axis)."""
    h = tuple(hole)
    if len(h) < 6:
        raise ValueError("hole must have at least 6 fields")
    return (float(h[0]), float(h[1]), float(h[2]), float(h[3]), float(h[4]), str(h[5]))


def hole_joint_uid(hole) -> str:
    """Метка стыка (7-й элемент), если есть; иначе пустая строка.

    Метки ассоциативных ссылок (`a:<uid>`) не считаются joint-метками.
    """
    if hole is None or len(hole) < 7:
        return ""
    raw = str(hole[6] or "").strip()
    if not raw or raw.startswith("a:"):
        return ""
    return raw


def tag_joint_hole(hole, joint_uid: str) -> tuple:
    """Возвращает отверстие с меткой joint_uid (геометрия без изменений)."""
    g = hole_geometry(hole)
    uid = str(joint_uid or "").strip()
    if not uid:
        return g
    # Не допускаем путаницу с assoc-префиксом
    if uid.startswith("a:"):
        uid = uid[2:]
    return g + (uid,)


def extract_manual_holes(panel) -> list[tuple]:
    """Возвращает отверстия, поставленные вручную (не JointRecord и не AssocRef).

    Приоритет: 7-й элемент owner-метки (формат ≥0.0.8).
    Fallback: совпадение координат с ``panel.joint_hole_map`` (legacy ≤0.0.7).
    """
    raw_holes = list(getattr(panel, "holes", []) or [])
    jmap = getattr(panel, "joint_hole_map", None) or {}

    remaining_joint_holes: list[tuple] = []
    for hlist in jmap.values():
        for jh in hlist or []:
            if len(jh) >= 6:
                remaining_joint_holes.append(hole_geometry(jh))

    manual: list[tuple] = []
    for h in raw_holes:
        if len(h) < 6:
            continue
        # Явная метка стыка — не ручное
        if hole_joint_uid(h):
            continue
        # Метка ассоциативной ссылки (a:<uid>) — не ручное
        raw_tag = str(h[6] or "").strip() if len(h) >= 7 else ""
        if raw_tag.startswith("a:"):
            continue
        h6 = hole_geometry(h)
        matched_idx = None
        for idx, jh in enumerate(remaining_joint_holes):
            if holes_equal(h6, jh):
                matched_idx = idx
                break
        if matched_idx is not None:
            remaining_joint_holes.pop(matched_idx)
        else:
            # Сохраняем полный кортеж (без метки) как ручное
            manual.append(h6)
    return manual


def is_scheme_joint_record(record: JointRecord | None) -> bool:
    """True, если запись стыка построена по схеме стыка (``JointScheme``)."""
    if record is None:
        return False
    params = record.params if isinstance(record.params, dict) else {}
    return (
        str(getattr(record, "preset_id", "")) == JOINT_SCHEME_PRESET_ID
        or isinstance(params.get("scheme"), dict)
        or bool(params.get("scheme_id"))
    )


def resolve_joint_scheme(record: JointRecord | None):
    """Возвращает ``JointScheme`` для записи стыка (из встроенного снимка или библиотеки)."""
    if record is None or not is_scheme_joint_record(record):
        return None
    from core.joint_schemes import JointScheme, get_joint_scheme_by_id

    params = record.params if isinstance(record.params, dict) else {}
    raw_scheme = params.get("scheme")
    if isinstance(raw_scheme, dict):
        return JointScheme.from_dict(raw_scheme)
    sid = str(params.get("scheme_id") or "").strip()
    if sid:
        return get_joint_scheme_by_id(sid)
    return None


def is_single_joint_record(record: JointRecord | None) -> bool:
    """True, если запись стыка описывает одиночный перемещаемый крепёж (1 шт вдоль стыка)."""
    if record is None or is_scheme_joint_record(record):
        return False
    params = record.params if isinstance(record.params, dict) else {}
    if bool(params.get("single")) or str(getattr(record, "preset_id", "")) == SINGLE_FASTENER_PRESET_ID:
        return True
    return record.pitch is None and record.count == 1


def update_single_joint_position_state(
    record: JointRecord,
    joint: Joint,
    t_pos: float,
) -> dict[str, Any]:
    """Строит новое состояние ``JointRecord`` после перемещения одиночного крепежа вдоль стыка.

    ``t_pos`` — координата вдоль ``joint.slide_dir`` (в координатах ``[t_min, t_max]``, мм).
    Поперечная координата всегда остаётся в середине стыка.
    """
    params = record.params if isinstance(record.params, dict) else {}
    diameter = float(params.get("diameter") or 7.0)
    raw_margin = params.get("margin")
    eff_margin = single_joint_edge_margin(
        diameter=diameter,
        margin=float(raw_margin) if raw_margin is not None else None,
    )
    t0 = float(joint.t_min) + eff_margin
    t1 = float(joint.t_max) - eff_margin
    if t1 < t0:
        t_clamped = 0.5 * (float(joint.t_min) + float(joint.t_max))
    else:
        t_clamped = min(max(float(t_pos), t0), t1)

    mid_t = 0.5 * (float(joint.t_min) + float(joint.t_max))
    new_state = record.to_dict()
    new_params = dict(new_state.get("params") or {})
    new_params["single"] = True
    new_params["count"] = 1
    new_params["pitch"] = None
    new_params["margin"] = float(eff_margin)
    new_params["position_t"] = round(float(t_clamped - float(joint.t_min)), 2)
    new_params["center_offset"] = round(float(t_clamped - mid_t), 2)
    new_params.pop("center_ratio", None)
    new_params.pop("center_t", None)
    new_state["params"] = new_params
    return new_state


def get_joint_slot_overrides(record: JointRecord | None) -> dict[str, float]:
    """Возвращает словарь ручных смещений отдельных крепежей стыка ``{slot_key: t_offset_mm}``."""
    if record is None or not isinstance(record.params, dict):
        return {}
    raw = record.params.get("fastener_offsets")
    if not isinstance(raw, dict):
        return {}
    out: dict[str, float] = {}
    for k, v in raw.items():
        sk = str(k or "").strip()
        if not sk:
            continue
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if math.isfinite(fv):
            out[sk] = fv
    return out


def compute_joint_record_points(joint: Joint, record: JointRecord) -> list[np.ndarray]:
    """Вычисляет мировые точки сверления на стыке `joint` по параметрам `record`."""
    if is_scheme_joint_record(record):
        scheme = resolve_joint_scheme(record)
        if scheme is None:
            return []
        from core.joint_schemes import evaluate_scheme_fasteners

        return [
            np.asarray(pl.point, dtype=float)
            for pl in evaluate_scheme_fasteners(
                joint, scheme, slot_overrides=get_joint_slot_overrides(record)
            )
        ]

    preset = get_fastener_preset(record.preset_id) if record.preset_id else {}
    params = record.params if isinstance(record.params, dict) else {}

    diameter = float(params.get("diameter") or preset.get("diameter") or 7.0)

    # Одиночный крепёж: 1 точка строго по центру стыка (mid_s), свободно позиционируемая вдоль slide_dir
    if is_single_joint_record(record):
        raw_margin = params.get("margin")
        eff_margin = single_joint_edge_margin(
            diameter=diameter,
            margin=float(raw_margin) if raw_margin is not None else None,
        )
        mid_t = 0.5 * (float(joint.t_min) + float(joint.t_max))
        mid_s = 0.5 * (float(joint.s_min) + float(joint.s_max))
        if params.get("position_t") is not None:
            raw_t = float(joint.t_min) + float(params["position_t"])
        elif params.get("center_t") is not None:
            raw_t = float(params["center_t"])
        elif params.get("center_offset") is not None:
            raw_t = mid_t + float(params["center_offset"])
        elif params.get("center_ratio") is not None:
            ratio = min(max(float(params["center_ratio"]), 0.0), 1.0)
            raw_t = float(joint.t_min) + ratio * float(joint.t_max - joint.t_min)
        else:
            raw_t = mid_t

        t0 = float(joint.t_min) + eff_margin
        t1 = float(joint.t_max) - eff_margin
        t = mid_t if t1 < t0 else min(max(raw_t, t0), t1)
        return [
            np.asarray(joint.origin, dtype=float)
            + float(t) * np.asarray(joint.slide_dir, dtype=float)
            + mid_s * np.asarray(joint.slide_dir2, dtype=float)
        ]

    p_margin = params.get("margin")
    pr_margin = preset.get("margin")
    margin = (
        float(p_margin)
        if p_margin is not None
        else (float(pr_margin) if pr_margin is not None else 50.0)
    )
    pitch_val = params.get("pitch") if "pitch" in params else preset.get("pitch")
    pitch = float(pitch_val) if (pitch_val is not None and float(pitch_val) > 1e-6) else None

    count_val = params.get("count") if "count" in params else preset.get("count")
    count = int(count_val) if (count_val is not None and int(count_val) > 0) else None

    center_t: float | None = None
    if params.get("center_ratio") is not None:
        ratio = min(max(float(params["center_ratio"]), 0.0), 1.0)
        center_t = float(joint.t_min) + ratio * float(joint.t_max - joint.t_min)
    elif params.get("center_t") is not None:
        center_t = float(params["center_t"])
    elif params.get("center_offset") is not None:
        mid_t = 0.5 * (float(joint.t_min) + float(joint.t_max))
        center_t = mid_t + float(params["center_offset"])

    pts = joint_array_points(
        joint,
        count=count,
        margin=margin,
        diameter=diameter,
        center_t=center_t,
        pitch=pitch,
    )
    overrides = get_joint_slot_overrides(record)
    if not overrides:
        return pts

    origin = np.asarray(joint.origin, dtype=float)
    sdir = np.asarray(joint.slide_dir, dtype=float)
    sdir2 = np.asarray(joint.slide_dir2, dtype=float)
    mid_s = 0.5 * (float(joint.s_min) + float(joint.s_max))
    mid_t = 0.5 * (float(joint.t_min) + float(joint.t_max))
    safe_edge = single_joint_edge_margin(diameter=diameter)
    t0 = float(joint.t_min) + safe_edge
    t1 = float(joint.t_max) - safe_edge
    shifted: list[np.ndarray] = []
    for idx, pt in enumerate(pts, start=1):
        sk = f"main:{idx}"
        if sk in overrides:
            t_val = mid_t if t1 < t0 else min(max(float(joint.t_min) + overrides[sk], t0), t1)
            shifted.append(origin + float(t_val) * sdir + mid_s * sdir2)
        else:
            shifted.append(pt)
    return shifted


def compute_joint_record_placements(joint: Joint, record: JointRecord) -> list[dict[str, Any]]:
    """Возвращает полный список позиций крепежа (с параметрами сверления) для записи ``record``.

    Для схем стыков (``JointScheme``) возвращает как основную, так и дополнительную фурнитуру
    со своими ``slot_key``, ``fastener_id``, диаметрами, глубинами, именами и артикулами.
    """
    if is_scheme_joint_record(record):
        scheme = resolve_joint_scheme(record)
        if scheme is None:
            return []
        from core.joint_schemes import evaluate_scheme_fasteners

        return [
            {
                "role": pl.role,
                "slot_key": str(pl.slot_key),
                "point": np.asarray(pl.point, dtype=float),
                "t": float(pl.t),
                "main_index": int(pl.main_index),
                "fastener_id": str(pl.fastener_id),
                "name": str(pl.name),
                "article": str(pl.article),
                "diameter": float(pl.diameter),
                "depth": float(pl.depth),
                "face_diameter": pl.face_diameter,
                "face_depth": getattr(pl, "face_depth", None),
                "edge_diameter": pl.edge_diameter,
                "edge_depth": pl.edge_depth,
                "butt_edge_depth": getattr(pl, "butt_edge_depth", None),
                "cam_diameter": getattr(pl, "cam_diameter", None),
                "cam_depth": getattr(pl, "cam_depth", None),
                "cam_offset_x": getattr(pl, "cam_offset_x", None),
                "edge_offset_y": getattr(pl, "edge_offset_y", None),
                "face_offset_a": getattr(pl, "face_offset_a", None),
            }
            for pl in evaluate_scheme_fasteners(
                joint, scheme, slot_overrides=get_joint_slot_overrides(record)
            )
        ]

    preset = get_fastener_preset(record.preset_id) if record.preset_id else {}
    params = record.params if isinstance(record.params, dict) else {}
    fastener_id = str(record.fastener_id or preset.get("fastener_id") or "")
    diameter = float(params.get("diameter") or preset.get("diameter") or 7.0)
    depth = float(params.get("depth") or preset.get("depth") or 42.0)
    raw_face_dia = (
        params.get("drill_face_diameter")
        if params.get("drill_face_diameter") is not None
        else params.get("d1")
    )
    raw_face_dep = params.get("drill_face_depth")
    raw_edge_dia = (
        params.get("drill_edge_diameter")
        if params.get("drill_edge_diameter") is not None
        else params.get("d2")
    )
    raw_edge_dep = params.get("drill_edge_depth")
    raw_butt_dep = params.get("drill_butt_depth")
    face_dia = max(0.0, float(raw_face_dia)) if raw_face_dia is not None else None
    face_dep = max(0.0, float(raw_face_dep)) if raw_face_dep is not None else None
    edge_dia = max(0.0, float(raw_edge_dia)) if raw_edge_dia is not None else None
    edge_dep = max(0.0, float(raw_edge_dep)) if raw_edge_dep is not None else None
    butt_dep = max(0.0, float(raw_butt_dep)) if raw_butt_dep is not None else None
    raw_cam_d = params.get("cam_diameter")
    raw_cam_h = params.get("cam_depth")
    raw_cam_x = params.get("cam_offset_x")
    cam_dia = float(raw_cam_d) if (raw_cam_d is not None and float(raw_cam_d) > 0) else None
    cam_dep = float(raw_cam_h) if (raw_cam_h is not None and float(raw_cam_h) > 0) else None
    cam_off_x = float(raw_cam_x) if (raw_cam_x is not None and float(raw_cam_x) > 0) else None
    base_name = _fastener_display_name(record)
    article = str(params.get("article") or params.get("sku") or "").strip()

    origin = np.asarray(joint.origin, dtype=float)
    sdir = np.asarray(joint.slide_dir, dtype=float)
    pts = compute_joint_record_points(joint, record)
    out: list[dict[str, Any]] = []
    for idx, pt in enumerate(pts, start=1):
        pt_arr = np.asarray(pt, dtype=float)
        t_val = float(np.dot(pt_arr - origin, sdir))
        out.append(
            {
                "role": "main",
                "slot_key": f"main:{idx}",
                "point": pt_arr,
                "t": t_val,
                "main_index": idx,
                "fastener_id": fastener_id,
                "name": base_name,
                "article": article,
                "diameter": diameter,
                "depth": depth,
                "face_diameter": face_dia,
                "face_depth": face_dep,
                "edge_diameter": edge_dia,
                "edge_depth": edge_dep,
                "butt_edge_depth": butt_dep,
                "cam_diameter": cam_dia,
                "cam_depth": cam_dep,
                "cam_offset_x": cam_off_x,
            }
        )
    return out


def find_joint_placement_for_hole(
    joint: Joint,
    record: JointRecord,
    panel,
    hole: tuple,
    *,
    tol: float = 2.0,
) -> dict[str, Any] | None:
    """Находит позицию крепежа (включая ``slot_key``) в стыке ``record``, соответствующую отверстию ``hole``."""
    if joint is None or record is None or panel is None or hole is None or len(hole) < 3:
        return None
    lx, ly, lz = float(hole[0]), float(hole[1]), float(hole[2])
    if hasattr(panel, "local_to_world"):
        world = np.asarray(panel.local_to_world(lx, ly, lz), dtype=float)
    else:
        world = np.array(
            [
                float(getattr(panel, "x", 0.0)) + lx,
                float(getattr(panel, "y", 0.0)) + ly,
                float(getattr(panel, "z", 0.0)) + lz,
            ],
            dtype=float,
        )
    origin = np.asarray(joint.origin, dtype=float)
    sdir = np.asarray(joint.slide_dir, dtype=float)
    t_hole = float(np.dot(world - origin, sdir))

    placements = compute_joint_record_placements(joint, record)
    best: dict[str, Any] | None = None
    best_dist = float(tol) + 1e-6
    for pl in placements:
        dist = abs(float(pl.get("t", 0.0)) - t_hole)
        if dist < best_dist:
            best_dist = dist
            best = pl
    return best


def clamp_joint_slot_position(
    joint: Joint,
    t_pos: float,
    *,
    diameter: float = 8.0,
    margin: float | None = None,
    other_slots: list[tuple[float, float]] | None = None,
    fallback_t: float | None = None,
) -> tuple[float, np.ndarray]:
    """Ограничивает координату ``t_pos`` (мм вдоль ``joint.slide_dir``) границами стыка и соседними отверстиями.

    ``other_slots`` — список пар ``(other_t, min_center_dist_mm)`` для остальных крепежей стыка.
    Возвращает ``(t_clamped, world_point)`` строго на центральной линии стыка (середина по ``s``).
    """
    eff_margin = single_joint_edge_margin(diameter=float(diameter), margin=margin)
    t0 = float(joint.t_min) + eff_margin
    t1 = float(joint.t_max) - eff_margin
    mid_t = 0.5 * (float(joint.t_min) + float(joint.t_max))
    cur_t = mid_t if fallback_t is None else float(fallback_t)

    if t1 < t0:
        t_clamped = mid_t
    else:
        t_desired = min(max(float(t_pos), t0), t1)
        others = list(other_slots or [])

        def _is_clear(cand: float) -> bool:
            if cand < t0 - 1e-6 or cand > t1 + 1e-6:
                return False
            return all(abs(cand - ot) >= sep - 1e-6 for ot, sep in others)

        if not others or _is_clear(t_desired):
            t_clamped = t_desired
        else:
            # Ищем ближайшую допустимую границу свободного интервала рядом с t_desired
            candidates: list[float] = [t0, t1]
            for ot, sep in others:
                candidates.append(ot - sep)
                candidates.append(ot + sep)
            valid = [c for c in candidates if _is_clear(c)]
            if valid:
                t_clamped = min(valid, key=lambda c: abs(c - t_desired))
            else:
                t_clamped = cur_t

    mid_s = 0.5 * (float(joint.s_min) + float(joint.s_max))
    origin = np.asarray(joint.origin, dtype=float)
    sdir = np.asarray(joint.slide_dir, dtype=float)
    sdir2 = np.asarray(joint.slide_dir2, dtype=float)
    world_pt = origin + float(t_clamped) * sdir + mid_s * sdir2
    return float(t_clamped), world_pt


def update_joint_fastener_slot_state(
    record: JointRecord,
    joint: Joint,
    slot_key: str,
    t_pos: float,
    *,
    min_wall_mm: float = 2.0,
) -> dict[str, Any]:
    """Строит новое состояние ``JointRecord`` после независимого сдвига одного крепежа стыка ``slot_key``.

    - Для одиночного крепежа делегирует в ``update_single_joint_position_state``.
    - Для стыка со множеством крепежей (схема или массив) двигает **только** выбранный слот
      вдоль оси стыка (поперечная координата зафиксирована в середине стыка), не сдвигая
      остальные крепежи и не допуская выхода за края или наезда на соседние отверстия.
    """
    if is_single_joint_record(record):
        return update_single_joint_position_state(record, joint, t_pos)

    sk = str(slot_key or "").strip()
    placements = compute_joint_record_placements(joint, record)
    target = next((pl for pl in placements if str(pl.get("slot_key") or "") == sk), None)
    if target is None:
        return record.to_dict()

    target_dia = float(target.get("diameter") or 8.0)
    mid_t = 0.5 * (float(joint.t_min) + float(joint.t_max))
    cur_t = float(target.get("t", mid_t))
    others = [
        (
            float(pl.get("t", 0.0)),
            0.5 * (target_dia + float(pl.get("diameter") or 8.0)) + max(0.0, float(min_wall_mm)),
        )
        for pl in placements
        if str(pl.get("slot_key") or "") != sk
    ]
    t_clamped, _world_pt = clamp_joint_slot_position(
        joint,
        t_pos,
        diameter=target_dia,
        other_slots=others,
        fallback_t=cur_t,
    )

    new_state = record.to_dict()
    new_params = dict(new_state.get("params") or {})
    offsets = get_joint_slot_overrides(record)
    offsets[sk] = round(float(t_clamped - float(joint.t_min)), 2)
    new_params["fastener_offsets"] = offsets
    new_state["params"] = new_params
    return new_state


_UNSET = object()


def build_joint_scheme_update_state(
    record: JointRecord,
    new_scheme: Any,
    *,
    reset_offsets: bool = True,
) -> dict[str, Any]:
    """Строит новое состояние ``JointRecord`` при замене схемы стыка на ``new_scheme`` (сохраняя uid и панели)."""
    replaced = JointRecord.from_scheme(
        new_scheme,
        str(record.panel_a_uid),
        str(record.panel_b_uid),
        uid=str(record.uid),
    )
    new_state = replaced.to_dict()
    if not reset_offsets:
        old_offsets = get_joint_slot_overrides(record)
        if old_offsets:
            new_params = dict(new_state.get("params") or {})
            new_params["fastener_offsets"] = old_offsets
            new_state["params"] = new_params
    return new_state


def build_joint_property_update_state(
    record: JointRecord,
    *,
    main_fastener: Any = _UNSET,
    aux_fastener: Any = _UNSET,
    edge_offset_mm: float | None = None,
    step_multiple_mm: float | None = None,
    aux_offset_mm: float | None = None,
) -> dict[str, Any]:
    """Строит новое состояние ``JointRecord`` после локальной правки свойств стыка в стиле БАЗИС.

    Не изменяет пресет схемы в библиотеке ``JointSchemeLibrary`` — правит только снимок
    конкретного экземпляра стыка на сцене.
    """
    from core.joint_schemes import (
        FastenerRef,
        JointScheme,
        LengthCountRule,
        default_constructor_fastener_ref,
    )

    scheme = resolve_joint_scheme(record)
    if scheme is None:
        # Для легаси-стыка создаём эквивалентную схему на базе текущих параметров
        base_ref = default_constructor_fastener_ref()
        params = record.params if isinstance(record.params, dict) else {}
        legacy_count = max(1, int(record.count or 2))
        raw_margin = params.get("margin")
        edge_off = float(raw_margin) if raw_margin is not None else 50.0
        scheme = JointScheme(
            id=str(record.preset_id or "legacy_joint"),
            name=str(params.get("scheme_name") or _fastener_display_name(record)),
            main_fastener=base_ref,
            edge_offset_mm=edge_off,
            length_rules=[LengthCountRule(100000.0, legacy_count)],
        )
    else:
        scheme = scheme.clone(new_id=False)

    offsets = get_joint_slot_overrides(record)
    reset_all_offsets = False
    reset_aux_offsets = False

    if main_fastener is not _UNSET:
        parsed_main = FastenerRef.from_dict(main_fastener)
        if parsed_main is not None:
            scheme.main_fastener = parsed_main
            scheme.save_model_in_scheme = True

    if aux_fastener is not _UNSET:
        scheme.aux_fastener = FastenerRef.from_dict(aux_fastener)
        if scheme.aux_fastener is None:
            reset_aux_offsets = True
        else:
            scheme.save_model_in_scheme = True

    if edge_offset_mm is not None:
        scheme.edge_offset_mm = max(0.0, float(edge_offset_mm))
        scheme.edge_offset_percent = False
        scheme.fix_edge_offset = True
        reset_all_offsets = True

    if step_multiple_mm is not None:
        scheme.step_multiple_mm = max(0.0, float(step_multiple_mm))
        reset_all_offsets = True

    if aux_offset_mm is not None:
        scheme.aux_offset_mm = max(0.0, float(aux_offset_mm))
        reset_aux_offsets = True

    new_state = build_joint_scheme_update_state(record, scheme, reset_offsets=True)
    new_params = dict(new_state.get("params") or {})
    if offsets and not reset_all_offsets:
        kept = {
            k: v
            for k, v in offsets.items()
            if not (reset_aux_offsets and k.startswith("aux:"))
        }
        if kept:
            new_params["fastener_offsets"] = kept
    new_state["params"] = new_params
    return new_state


def _resolve_joint_scene_blocks(block, all_blocks=None) -> list:
    """Возвращает список блоков сцены для межоперационного разрешения панелей стыков."""
    if isinstance(all_blocks, (list, tuple)) and all_blocks:
        seq = [b for b in all_blocks if b is not None]
        if block is not None and block not in seq:
            seq.append(block)
        return seq
    scene_blocks = getattr(block, "_scene_blocks", None) if block is not None else None
    if isinstance(scene_blocks, list) and scene_blocks and (block is None or block in scene_blocks):
        return [b for b in scene_blocks if b is not None]
    return [block] if block is not None else []


def apply_joints_in_blocks(blocks, *, rebuild_geometry: bool = True) -> list:
    """Пересчитывает параметрические стыки по всем блокам сцены (включая межблочные).

    Снимает старые стыковые отверстия, сохраняя ручные и ассоциативные (``a:...``),
    затем применяет все ``JointRecord`` из каждого блока по единому индексу ``panel.uid``.
    """
    scene_blocks = [b for b in (blocks or []) if b is not None]
    if not scene_blocks:
        return []

    panels: list = []
    seen_panel_ids: set[int] = set()
    all_joints: list[JointRecord] = []
    has_assocs = False

    for blk in scene_blocks:
        raw_joints = list(getattr(blk, "joints", []) or [])
        norm_joints: list[JointRecord] = []
        for item in raw_joints:
            if isinstance(item, JointRecord):
                norm_joints.append(item)
            elif isinstance(item, dict):
                norm_joints.append(JointRecord.from_dict(item))
        blk.joints = norm_joints
        all_joints.extend(norm_joints)
        if getattr(blk, "assoc_refs", None):
            has_assocs = True

        for p in list(getattr(blk, "panels", []) or []):
            if id(p) in seen_panel_ids:
                continue
            seen_panel_ids.add(id(p))
            try:
                p._block = blk
            except Exception as exc:  # noqa: BLE001 — optional back-ref
                _log.debug("Could not bind _block on panel: %s", exc)
            panels.append(p)

    old_holes_by_id: dict[int, list[tuple]] = {}
    for p in panels:
        old_holes_by_id[id(p)] = [hole_geometry(h) for h in (getattr(p, "holes", []) or []) if len(h) >= 6]
        manual = extract_manual_holes(p)
        # Сохраняем ассоциативные отверстия (a:<uid>) — ими управляет apply_assoc_refs
        assoc_kept: list[tuple] = []
        for h in list(getattr(p, "holes", []) or []):
            if len(h) >= 7 and str(h[6] or "").startswith("a:"):
                assoc_kept.append(tuple(h))
        p.holes = list(manual) + assoc_kept
        p.joint_hole_map = {}
        if hasattr(p, "fastener_issues"):
            p.fastener_issues = []

    by_uid = {
        str(getattr(p, "uid", "") or ""): p
        for p in panels
        if str(getattr(p, "uid", "") or "")
    }

    all_issues: list = []
    for jr in all_joints:
        pa = by_uid.get(jr.panel_a_uid)
        pb = by_uid.get(jr.panel_b_uid)
        if pa is None or pb is None or pa is pb:
            continue

        joint = find_joint(pa, pb)
        if joint is None:
            joint = find_joint(pa, pb, tol=3.0)
        if joint is None:
            continue

        placements = compute_joint_record_placements(joint, jr)
        holes_a_for_jr: list[tuple] = []
        holes_b_for_jr: list[tuple] = []
        for pl in placements:
            ha, hb = make_joint_holes(
                joint,
                pl["point"],
                diameter=float(pl["diameter"]),
                depth=float(pl["depth"]),
                fastener_id=pl["fastener_id"] or None,
                issues=all_issues,
                face_diameter=pl["face_diameter"],
                face_depth=pl.get("face_depth"),
                edge_diameter=pl["edge_diameter"],
                edge_depth=pl["edge_depth"],
                butt_edge_depth=pl.get("butt_edge_depth"),
            )
            if ha is not None:
                ha_t = tag_joint_hole(ha, jr.uid)
                holes_a_for_jr.append(ha_t)
                if not _contains_hole(pa.holes, ha_t):
                    pa.holes.append(ha_t)
            if hb is not None:
                hb_t = tag_joint_hole(hb, jr.uid)
                holes_b_for_jr.append(hb_t)
                if not _contains_hole(pb.holes, hb_t):
                    pb.holes.append(hb_t)

            # Перпендикулярная чашка эксцентриковой стяжки D2 × H2 на расстоянии X от торца
            cam_d = pl.get("cam_diameter")
            cam_h = pl.get("cam_depth")
            cam_x = pl.get("cam_offset_x")
            if cam_d and cam_h and cam_x:
                cam_side, cam_h_raw = make_joint_eccentric_cam_hole(
                    joint,
                    pl["point"],
                    cam_diameter=float(cam_d),
                    cam_depth=float(cam_h),
                    cam_offset_x=float(cam_x),
                )
                if cam_side is not None and cam_h_raw is not None:
                    cam_t = tag_joint_hole(cam_h_raw, jr.uid)
                    if cam_side == "a":
                        holes_a_for_jr.append(cam_t)
                        if not _contains_hole(pa.holes, cam_t):
                            pa.holes.append(cam_t)
                    else:
                        holes_b_for_jr.append(cam_t)
                        if not _contains_hole(pb.holes, cam_t):
                            pb.holes.append(cam_t)

        pa.joint_hole_map.setdefault(jr.uid, []).extend(holes_a_for_jr)
        pb.joint_hole_map.setdefault(jr.uid, []).extend(holes_b_for_jr)

    if rebuild_geometry:
        for p in panels:
            cur_holes = [hole_geometry(h) for h in (getattr(p, "holes", []) or []) if len(h) >= 6]
            old_holes = old_holes_by_id.get(id(p), [])
            if len(cur_holes) != len(old_holes) or any(
                not holes_equal(a, b) for a, b in zip(cur_holes, old_holes)
            ):
                p._gl_arrays = None
                if hasattr(p, "rebuild_geometry"):
                    p.rebuild_geometry()

    # Ассоциативные отверстия пересчитываются после стыков (общая точка входа после rebuild).
    if has_assocs:
        try:
            from core.assoc import apply_assoc_refs_in_blocks

            apply_assoc_refs_in_blocks(scene_blocks, rebuild_geometry=rebuild_geometry)
        except Exception as exc:  # noqa: BLE001 — не ломаем стыки из-за assoc
            _log.exception("apply_assoc_refs_in_blocks after joints failed: %s", exc)

    return all_issues


def apply_joints(block, *, rebuild_geometry: bool = True, all_blocks=None) -> list:
    """Пересчитывает параметрические стыки блока (или всей сцены, если блок привязан к сцене)."""
    if block is None and not all_blocks:
        return []
    scene_blocks = _resolve_joint_scene_blocks(block, all_blocks=all_blocks)
    return apply_joints_in_blocks(scene_blocks, rebuild_geometry=rebuild_geometry)


def _fastener_display_name(jr: JointRecord) -> str:
    """Человекочитаемое название одиночной фурнитуры для элемента стыка в структуре модели."""
    params = jr.params if isinstance(jr.params, dict) else {}
    custom_name = str(params.get("custom_name") or "").strip()
    if custom_name:
        return custom_name
    preset = get_fastener_preset(jr.preset_id) if jr.preset_id else {}
    fid = str(jr.fastener_id or preset.get("fastener_id") or "").lower()
    if "minifix" in fid or "eccentric" in fid:
        return "Эксцентрик (Minifix)"
    if "dowel" in fid or str(jr.preset_id or "").startswith("dowel"):
        return "Шкант"
    if "confirmat" in fid or str(jr.preset_id or "").startswith("confirmat"):
        return "Конфирмат"
    if "screw" in fid:
        return "Саморез"
    label = str(preset.get("label") or "").strip()
    if label:
        return label.split("·")[0].split("(")[0].strip() or "Фурнитура"
    return "Фурнитура"


def get_joint_fastener_items(jr: JointRecord, blocks) -> list[dict]:
    """Возвращает список одиночной фурнитуры, входящей в стык ``jr`` (без номеров позиций)."""
    by_uid: dict[str, Any] = {}
    for blk in blocks or []:
        for p in getattr(blk, "panels", None) or []:
            uid = str(getattr(p, "uid", "") or "")
            if uid:
                by_uid[uid] = p

    pa = by_uid.get(str(jr.panel_a_uid or ""))
    pb = by_uid.get(str(jr.panel_b_uid or ""))
    base_name = _fastener_display_name(jr)
    preset = get_fastener_preset(jr.preset_id) if jr.preset_id else {}
    params = jr.params if isinstance(jr.params, dict) else {}
    fastener_id = str(jr.fastener_id or preset.get("fastener_id") or "")

    placements: list[dict[str, Any]] = []
    if pa is not None and pb is not None and pa is not pb:
        joint = find_joint(pa, pb)
        if joint is None:
            joint = find_joint(pa, pb, tol=3.0)
        if joint is not None:
            placements = compute_joint_record_placements(joint, jr)

    if placements:
        role_counters: dict[str, int] = {}
        items: list[dict[str, Any]] = []
        for idx, pl in enumerate(placements, start=1):
            role = str(pl.get("role") or "main")
            role_counters[role] = role_counters.get(role, 0) + 1
            num = role_counters[role]
            pt = pl["point"]
            fname = str(pl.get("name") or base_name)
            items.append(
                {
                    "index": idx,
                    "slot_key": str(pl.get("slot_key") or f"{role}:{num}"),
                    "name": f"{fname} #{num}",
                    "fastener_id": str(pl.get("fastener_id") or fastener_id),
                    "article": str(pl.get("article") or ""),
                    "role": role,
                    "t": float(pl.get("t", 0.0)),
                    "point": (float(pt[0]), float(pt[1]), float(pt[2])),
                }
            )
        return items

    # Фолбэк, если панели разошлись или стык временно не найден
    fallback_count = int(params.get("count") or preset.get("count") or 0)
    if fallback_count <= 0 and pa is not None:
        fallback_count = len((getattr(pa, "joint_hole_map", None) or {}).get(jr.uid, []))
    fallback_count = max(0, fallback_count)
    return [
        {
            "index": idx,
            "name": f"{base_name} #{idx}",
            "fastener_id": fastener_id,
            "point": None,
        }
        for idx in range(1, fallback_count + 1)
    ]


def get_single_fastener_info(jr: JointRecord, blocks=None) -> dict[str, Any]:
    """Возвращает имя, артикул и мировые координаты одиночного крепежа ``jr``.

    Используется панелями «Структура модели» и «Свойства» без привязки к Qt.
    """
    params = jr.params if isinstance(jr.params, dict) else {}
    preset = get_fastener_preset(jr.preset_id) if jr.preset_id else {}
    fastener_id = str(jr.fastener_id or preset.get("fastener_id") or "")
    name = _fastener_display_name(jr)

    article = str(params.get("article") or params.get("sku") or "").strip()
    if not article and fastener_id:
        fst = resolve_fastener(fastener_id=fastener_id)
        if fst is not None:
            article = str(getattr(fst, "sku", "") or "").strip()

    point: tuple[float, float, float] | None = None
    if blocks:
        by_uid: dict[str, Any] = {}
        for blk in blocks:
            for p in getattr(blk, "panels", None) or []:
                uid = str(getattr(p, "uid", "") or "")
                if uid:
                    by_uid[uid] = p
        pa = by_uid.get(str(jr.panel_a_uid or ""))
        pb = by_uid.get(str(jr.panel_b_uid or ""))
        if pa is not None and pb is not None and pa is not pb:
            joint = find_joint(pa, pb)
            if joint is None:
                joint = find_joint(pa, pb, tol=3.0)
            if joint is not None:
                pts = compute_joint_record_points(joint, jr)
                if pts:
                    pt0 = pts[0]
                    point = (float(pt0[0]), float(pt0[1]), float(pt0[2]))

    return {
        "uid": str(jr.uid),
        "name": name,
        "article": article,
        "fastener_id": fastener_id,
        "point": point,
        "panel_a_uid": str(jr.panel_a_uid or ""),
        "panel_b_uid": str(jr.panel_b_uid or ""),
    }


def explain_empty_scheme_on_joint(joint: Joint, scheme: Any) -> str:
    """Возвращает понятную причину, почему схема не поставила ни одного крепежа на стыке."""
    joint_len = max(0.0, float(joint.t_max) - float(joint.t_min))
    joint_width = abs(float(joint.s_max) - float(joint.s_min))
    min_len = float(getattr(scheme, "min_joint_length_mm", 0.0) or 0.0)
    min_w = float(getattr(scheme, "min_joint_width_mm", 0.0) or 0.0)
    name = str(getattr(scheme, "name", "") or "Схема стыка")

    if joint_len + 1e-6 < min_len:
        return (
            f"Схема «{name}»: длина стыка ({joint_len:.1f} мм) "
            f"меньше минимальной ({min_len:.1f} мм)"
        )
    if min_w > 1e-6 and joint_width + 1e-6 < min_w:
        return (
            f"Схема «{name}»: ширина стыка ({joint_width:.1f} мм) "
            f"меньше минимальной ({min_w:.1f} мм)"
        )
    return f"Схема «{name}»: нет подходящих правил для стыка длиной {joint_len:.1f} мм"


def build_scheme_joint_commit(
    joint: Joint,
    scheme: Any,
    *,
    existing_uid: str = "",
) -> tuple[JointRecord | None, list[Any], list[tuple], list[tuple], list]:
    """Подготавливает запись стыка ``JointRecord`` и списки отверстий для применения схемы.

    Возвращает ``(joint_record, placements, new_holes_a, new_holes_b, joint_issues)``.
    Если схема не даёт ни одной позиции на данном стыке — ``joint_record`` равен ``None``.
    """
    from core.joint_schemes import evaluate_scheme_fasteners

    placements = evaluate_scheme_fasteners(joint, scheme)
    if not placements:
        return None, [], list(joint.panel_a.holes), list(joint.panel_b.holes), []

    pa_uid = str(getattr(joint.panel_a, "uid", "") or "")
    pb_uid = str(getattr(joint.panel_b, "uid", "") or "")
    joint_record = JointRecord.from_scheme(scheme, pa_uid, pb_uid, uid=existing_uid)

    holes_a = [
        h for h in joint.panel_a.holes
        if not (existing_uid and hole_joint_uid(h) == existing_uid)
    ]
    holes_b = [
        h for h in joint.panel_b.holes
        if not (existing_uid and hole_joint_uid(h) == existing_uid)
    ]

    joint_issues: list = []
    for pl in placements:
        ha, hb = make_joint_holes(
            joint,
            pl.point,
            diameter=float(pl.diameter),
            depth=float(pl.depth),
            fastener_id=pl.fastener_id or None,
            issues=joint_issues,
            face_diameter=pl.face_diameter,
            face_depth=getattr(pl, "face_depth", None),
            edge_diameter=pl.edge_diameter,
            edge_depth=pl.edge_depth,
            butt_edge_depth=getattr(pl, "butt_edge_depth", None),
        )
        if ha is not None:
            holes_a.append(tag_joint_hole(ha, joint_record.uid))
        if hb is not None:
            holes_b.append(tag_joint_hole(hb, joint_record.uid))
        cam_d = getattr(pl, "cam_diameter", None)
        cam_h = getattr(pl, "cam_depth", None)
        cam_x = getattr(pl, "cam_offset_x", None)
        if cam_d and cam_h and cam_x:
            cam_side, cam_hole = make_joint_eccentric_cam_hole(
                joint,
                pl.point,
                cam_diameter=float(cam_d),
                cam_depth=float(cam_h),
                cam_offset_x=float(cam_x),
            )
            if cam_hole is not None:
                tagged_cam = tag_joint_hole(cam_hole, joint_record.uid)
                if cam_side == "a":
                    holes_a.append(tagged_cam)
                elif cam_side == "b":
                    holes_b.append(tagged_cam)

    return joint_record, placements, holes_a, holes_b, joint_issues
