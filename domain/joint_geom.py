"""Геометрия контакта панелей (AABB/OBB), проекция точек и пресеты крепежа стыков."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import threading
from typing import Any
import numpy as np

from domain.ports import get_catalog
from models.panel_core import parse_hole_axis

_log = logging.getLogger("nestcraft.joint")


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
    # Опциональный фрейм мебельной петли (90° обычная или 180° терминальная)
    hinge_frame: Any = None
    # Опциональная средняя перегородка для двухсторонней стяжки сквозь перегородку
    partition_panel: Any = None


@dataclass
class HingeFrame:
    """Геометрическая система координат мебельной петли (90° обычная или 180° терминальная).

    Все векторы — единичные в мировых координатах; координаты и зазоры — в мм.
    """

    mode: str  # "90" | "180"
    facade_side: str  # "a" | "b"
    facade_face: str  # "+X"|"-X"|"+Y"|"-Y"|"+Z"|"-Z"
    body_face: str  # "+X"|"-X"|"+Y"|"-Y"|"+Z"|"-Z"
    facade_inward_dir: np.ndarray  # от петельного края фасада вглубь фасада (направление Y, Y1)
    body_inward_dir: np.ndarray  # от переднего/смежного края боковины/фальш-панели вглубь (X1, X2, X3)
    facade_drill_dir: np.ndarray  # направление сверления чашки внутрь фасада
    body_drill_dir: np.ndarray  # направление сверления ответной планки внутрь боковины/фальш-панели
    facade_edge_origin: np.ndarray  # точка на внутренней пласти и петельном крае фасада при t=0
    body_edge_origin: np.ndarray  # точка на внутренней пласти и базовом крае боковины при t=0
    gap_mm: float = 0.0
    facade_panel: Any = None
    body_panel: Any = None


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

    # Полная 15-осевая SAT-проверка: 6 нормалей граней + 9 перекрёстных осей (ua[i] × ub[j])
    sat_axes: list[np.ndarray] = [ua[0], ua[1], ua[2], ub[0], ub[1], ub[2]]
    for i in range(3):
        for j in range(3):
            cross = np.cross(ua[i], ub[j])
            norm = float(np.linalg.norm(cross))
            if norm > 1e-6:
                sat_axes.append(cross / norm)

    for u in sat_axes:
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


def _cross3(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Векторное произведение двух 3D-векторов (работает и с headless-заглушкой numpy)."""
    ax, ay, az = float(a[0]), float(a[1]), float(a[2])
    bx, by, bz = float(b[0]), float(b[1]), float(b[2])
    return np.array(
        [ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx],
        dtype=float,
    )


def _panel_thin_axis_index(panel) -> int:
    """Возвращает индекс оси толщины детали (0=X, 1=Y, 2=Z)."""
    ta = getattr(panel, "thickness_axis", None)
    if ta is not None:
        if isinstance(ta, str) and ta.upper() in ("X", "Y", "Z"):
            return ("X", "Y", "Z").index(ta.upper())
        try:
            return int(ta) % 3
        except (TypeError, ValueError) as exc:
            _log.debug("Некорректное значение thickness_axis=%r: %s", ta, exc)
    dims = (float(panel.width), float(panel.height), float(panel.depth))
    return int(min(range(3), key=lambda i: dims[i]))


def _orient_unit_positive(vec: np.ndarray) -> np.ndarray:
    """Стабилизирует знак единичного вектора по его доминирующей мировой оси."""
    norm = float(np.linalg.norm(vec))
    if norm <= 1e-12:
        return np.array([0.0, 1.0, 0.0], dtype=float)
    v = vec / norm
    idx = int(np.argmax(np.abs(v)))
    if v[idx] < 0.0:
        v = -v
    return v


def _world_drill_to_local_face(panel, drill_dir_world: np.ndarray) -> str:
    """По мировому направлению сверления внутрь детали возвращает имя входной локальной грани."""
    d = np.asarray(drill_dir_world, dtype=float)
    if hasattr(panel, "has_rotation") and panel.has_rotation() and hasattr(panel, "unrotate_vector"):
        lx, ly, lz = panel.unrotate_vector(float(d[0]), float(d[1]), float(d[2]))
    else:
        lx, ly, lz = float(d[0]), float(d[1]), float(d[2])
    vals = (lx, ly, lz)
    idx = int(np.argmax([abs(lx), abs(ly), abs(lz)]))
    ax = ("X", "Y", "Z")[idx]
    # Сверление в +ось входит с грани -ось (координата 0); сверление в -ось — с грани +ось (span).
    return f"-{ax}" if vals[idx] >= 0.0 else f"+{ax}"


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
        cat = get_catalog(auto_init=True)
        return cat.get_fastener(fid) if cat is not None else None
    except Exception:  # noqa: BLE001 — граница каталога SQLite
        _log.exception("resolve_fastener(%s) failed", fid)
        return None


def _enrich_presets_from_catalog() -> None:
    """Один раз подставляет diameter/depth из каталога крепежа (для UI).

    Выполняется только в главном потоке, чтобы фоновые миграции (QThreadPool)
    не обращались к SQLite-соединению главного потока (sqlite3.ProgrammingError).
    """
    global _presets_enriched
    if _presets_enriched:
        return
    if threading.current_thread() is not threading.main_thread():
        return
    try:
        cat = get_catalog(auto_init=True)
        if cat is None:
            return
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
        _presets_enriched = True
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


def _hole_local_to_world_cylinder(panel, hole: tuple, part: str) -> dict[str, Any]:
    """Преобразует локальное отверстие панели ``(lx, ly, lz, r, depth, axis)`` в мировой цилиндр превью."""
    lx, ly, lz = float(hole[0]), float(hole[1]), float(hole[2])
    radius = float(hole[3])
    length = float(hole[4])
    loc_axis, axis_sign = parse_hole_axis(hole[5])
    s = float(axis_sign)

    if loc_axis == "X":
        ax_l, u_l, v_l = (s, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)
    elif loc_axis == "Y":
        ax_l, u_l, v_l = (0.0, s, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)
    else:
        ax_l, u_l, v_l = (0.0, 0.0, s), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)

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
