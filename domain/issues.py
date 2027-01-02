"""Единый реестр замечаний и проблем модели (ревизия 2, п. 1.8, 2.2 и 3.8)."""

from __future__ import annotations

import logging
import math
from typing import Callable

from domain.assoc import AssocRef, evaluate_assoc_ref
from domain.issue_holes import check_hole_bounds_and_depth_in_blocks
from domain.issue_utils import (
    _panel_thickness_axis_name,
    _panel_thickness_mm,
    check_fastener_thickness_issue as check_fastener_thickness_issue,
    record_panel_issue as record_panel_issue,
)
from domain.joint import check_hinge_assoc_drift, find_joint_for_record, is_hinge_joint_record
from domain.machining_geom import check_hole_against_modifier, validate_panel_modifiers_geometry
from domain.ports import get_catalog
from models.issue import Issue
from models.panel_core import parse_hole_axis

_log = logging.getLogger("nestcraft.issues")


# Минимальный технологический отступ от края отверстия (стенки цилиндра) до кромки детали, мм
DEFAULT_MIN_HOLE_EDGE_DISTANCE = 4.0

# Стандартный размер листа ЛДСП для проверки негабаритных деталей, мм
DEFAULT_MAX_SHEET_LENGTH = 2800.0
DEFAULT_MAX_SHEET_WIDTH = 2070.0


def _active_catalog():
    """Возвращает активный экземпляр каталога, если он уже инициализирован."""
    try:
        return get_catalog(auto_init=False)
    except Exception:  # noqa: BLE001 — граница провайдера каталога
        _log.exception("Failed to acquire active CatalogService in issues check")
        return None


def _iter_panels(blocks):
    for b in blocks or []:
        for p in getattr(b, "panels", []) or []:
            yield p


def check_fastener_issues_in_blocks(blocks) -> list[Issue]:
    """Собирает замечания по несовместимости крепежа с толщиной детали (п. 1.8 и 2.2)."""
    out: list[Issue] = []
    for p in _iter_panels(blocks):
        f_issues = getattr(p, "fastener_issues", None) or []
        if not f_issues:
            continue
        puid = str(getattr(p, "uid", "") or "")
        for iss in f_issues:
            out.append(
                Issue(
                    severity=iss.severity,
                    panel_uid=puid or iss.panel_uid,
                    code=iss.code,
                    message=iss.message,
                )
            )
    return out


def check_missing_materials_in_blocks(blocks) -> list[Issue]:
    """Проверяет отсутствующие в каталоге материалы и детали без материала (п. 2.2, 3.8)."""
    from models.panel import DEFAULT_MATERIAL_ID

    out: list[Issue] = []
    cat = _active_catalog()
    for p in _iter_panels(blocks):
        pname = str(getattr(p, "name", "") or "Панель")
        puid = str(getattr(p, "uid", "") or "")
        mid = str(getattr(p, "missing_material_id", "") or "").strip()
        if mid:
            out.append(
                Issue(
                    severity="warning",
                    panel_uid=puid,
                    code="missing_material",
                    message=f"Деталь «{pname}»: материал «{mid}» не найден в каталоге",
                )
            )
            continue

        cur_mid = str(getattr(p, "material_id", "") or "").strip()
        cur_mname = str(getattr(p, "material", "") or "").strip()
        if not cur_mid and not cur_mname:
            out.append(
                Issue(
                    severity="warning",
                    panel_uid=puid,
                    code="no_material",
                    message=f"Деталь «{pname}»: не назначен материал",
                )
            )
        elif cat is not None and cur_mid and cur_mid != DEFAULT_MATERIAL_ID:
            try:
                if cat.get_material(cur_mid) is None:
                    out.append(
                        Issue(
                            severity="warning",
                            panel_uid=puid,
                            code="missing_material",
                            message=f"Деталь «{pname}»: материал «{cur_mid}» не найден в каталоге",
                        )
                    )
            except Exception:
                _log.exception("Failed to check material %s in catalog", cur_mid)
    return out


def check_missing_edges_in_blocks(blocks) -> list[Issue]:
    """Проверяет отсутствующие в каталоге кромки (п. 2.2)."""
    out: list[Issue] = []
    cat = _active_catalog()
    for p in _iter_panels(blocks):
        pname = str(getattr(p, "name", "") or "Панель")
        puid = str(getattr(p, "uid", "") or "")
        reported_sides: set[str] = set()

        missing = getattr(p, "missing_edges", None) or {}
        if isinstance(missing, dict):
            for side, eid in missing.items():
                if eid:
                    reported_sides.add(str(side))
                    out.append(
                        Issue(
                            severity="warning",
                            panel_uid=puid,
                            code="missing_edge",
                            message=f"Деталь «{pname}» ({side}): кромка «{eid}» не найдена в каталоге",
                        )
                    )

        if cat is not None:
            edges = getattr(p, "edges", None) or {}
            if isinstance(edges, dict):
                for side, eid in edges.items():
                    eid_str = str(eid or "").strip()
                    if not eid_str or str(side) in reported_sides:
                        continue
                    try:
                        if cat.get_edge(eid_str) is None:
                            out.append(
                                Issue(
                                    severity="warning",
                                    panel_uid=puid,
                                    code="missing_edge",
                                    message=f"Деталь «{pname}» ({side}): кромка «{eid_str}» не найдена в каталоге",
                                )
                            )
                    except Exception:
                        _log.exception("Failed to check edge %s in catalog", eid_str)
    return out


def check_edge_width_in_blocks(blocks) -> list[Issue]:
    """Проверяет, что ширина кромки не меньше толщины детали (п. 2.2, 3.8)."""
    out: list[Issue] = []
    cat = _active_catalog()
    if cat is None:
        return out

    for p in _iter_panels(blocks):
        edges = getattr(p, "edges", None) or {}
        if not isinstance(edges, dict):
            continue
        pname = str(getattr(p, "name", "") or "Панель")
        puid = str(getattr(p, "uid", "") or "")
        thickness = _panel_thickness_mm(p)
        for side, eid in edges.items():
            eid_str = str(eid or "").strip()
            if not eid_str:
                continue
            try:
                eb = cat.get_edge(eid_str)
            except Exception:
                _log.exception("Failed to load edge %s for width check", eid_str)
                eb = None
            if eb is None:
                continue
            w_mm = float(getattr(eb, "width_mm", 0.0) or 0.0)
            if w_mm > 0 and w_mm + 1e-6 < thickness:
                ename = getattr(eb, "display_name", None) or getattr(eb, "name", eid_str)
                out.append(
                    Issue(
                        severity="warning",
                        panel_uid=puid,
                        code="edge_width_too_small",
                        message=(
                            f"Деталь «{pname}» ({side}): ширина кромки «{ename}» "
                            f"({w_mm:g} мм) меньше толщины детали ({thickness:g} мм)"
                        ),
                    )
                )
    return out


# Допуск совпадения радиуса и штатного отступа чашки эксцентрика (например, VB20: Ø20 на X=9.5), мм
_CAM_HOLE_MATCH_TOL_MM = 0.25


def _collect_joint_cam_specs(blocks) -> dict[str, list[tuple[float, float]]]:
    """Собирает для каждого ``joint_uid`` пары ``(cam_radius, cam_offset_x)`` чашек стяжек."""
    specs: dict[str, list[tuple[float, float]]] = {}

    def _add_from(src, juid: str) -> None:
        if src is None:
            return
        if isinstance(src, dict):
            raw_d = src.get("cam_diameter")
            raw_x = src.get("cam_offset_x")
        else:
            raw_d = getattr(src, "cam_diameter", None)
            raw_x = getattr(src, "cam_offset_x", None)
        if raw_d is None or raw_x is None:
            return
        try:
            d_val = float(raw_d)
            x_val = float(raw_x)
        except (TypeError, ValueError):
            return
        if d_val > 1e-6 and x_val > 1e-6:
            specs.setdefault(juid, []).append((d_val * 0.5, x_val))

    for b in blocks or []:
        for jr in getattr(b, "joints", None) or []:
            juid = str(getattr(jr, "uid", "") or "").strip()
            if not juid:
                continue
            params = getattr(jr, "params", None)
            if not isinstance(params, dict):
                continue
            _add_from(params, juid)
            scheme = params.get("scheme")
            if isinstance(scheme, dict):
                _add_from(scheme.get("main_fastener"), juid)
                _add_from(scheme.get("aux_fastener"), juid)
    return specs


def check_hole_edge_distance_in_blocks(
    blocks,
    min_edge_distance: float = DEFAULT_MIN_HOLE_EDGE_DISTANCE,
) -> list[Issue]:
    """Проверяет отверстия, расположенные ближе N мм к краю детали (п. 2.2, 3.8)."""
    out: list[Issue] = []
    min_dist = float(min_edge_distance)
    joint_cam_specs = _collect_joint_cam_specs(blocks)
    for p in _iter_panels(blocks):
        holes = getattr(p, "holes", None) or []
        if not holes:
            continue
        pname = str(getattr(p, "name", "") or "Панель")
        puid = str(getattr(p, "uid", "") or "")
        dims = {
            "X": float(getattr(p, "width", 0.0)),
            "Y": float(getattr(p, "height", 0.0)),
            "Z": float(getattr(p, "depth", 0.0)),
        }
        ta_axis = _panel_thickness_axis_name(p)

        for idx, h in enumerate(holes, start=1):
            if len(h) < 6:
                continue
            hx, hy, hz, radius, _depth, raw_axis = h[:6]
            joint_uid = str(h[6] or "").strip() if len(h) >= 7 else ""
            cam_specs = joint_cam_specs.get(joint_uid) if joint_uid else None
            axis, _ = parse_hole_axis(raw_axis)
            r = max(0.0, float(radius))
            coords = {"X": float(hx), "Y": float(hy), "Z": float(hz)}
            perp_axes = [a for a in ("X", "Y", "Z") if a != axis]

            for a in perp_axes:
                c = coords[a]
                span = dims[a]
                wall_dist = min(c - r, span - (c + r))
                # Для чашки эксцентриковой стяжки (например, VB20: Ø20 при X=9.5 мм,
                # остаток −0.5 мм) выход чашки на торец стыка является конструктивной нормой.
                if cam_specs and axis == ta_axis:
                    edge_dist = min(c, span - c)
                    if any(
                        abs(r - cam_r) <= _CAM_HOLE_MATCH_TOL_MM
                        and abs(edge_dist - cam_x) <= _CAM_HOLE_MATCH_TOL_MM
                        for cam_r, cam_x in cam_specs
                    ):
                        continue
                # При сверлении в торец (ось a == ось толщины) допустима стенка >= 1.0 мм;
                # для чашки мебельной петли (r >= 12 мм в пласть) технологическая стенка >= 3.0 мм;
                # для остальных отверстий вдоль габаритных краёв — min_dist (по умолчанию 4.0 мм).
                if a == ta_axis:
                    threshold = 1.0
                elif r >= 12.0 and axis == ta_axis:
                    threshold = min(min_dist, 3.0)
                else:
                    threshold = min_dist
                if wall_dist + 1e-6 < threshold:
                    out.append(
                        Issue(
                            severity="warning",
                            panel_uid=puid,
                            code="hole_near_edge",
                            message=(
                                f"Деталь «{pname}»: отверстие #{idx} слишком близко к краю "
                                f"(остаток {wall_dist:.1f} мм < {threshold:g} мм)"
                            ),
                        )
                    )
                    break
    return out


def check_holes_in_grooves_in_blocks(blocks) -> list[Issue]:
    """Проверяет попадание отверстий присадки в пазы детали (п. 2.2, 3.8)."""
    out: list[Issue] = []
    for p in _iter_panels(blocks):
        if not getattr(p, "holes", None):
            continue
        has_legacy = bool(getattr(p, "grooves", None))
        has_mod_groove = any(
            getattr(m, "kind", "") == "groove" and getattr(m, "enabled", True)
            for m in (getattr(p, "modifiers", None) or ())
        )
        if not has_legacy and not has_mod_groove:
            continue
        if not hasattr(p, "check_hole_groove_collision"):
            continue
        pname = str(getattr(p, "name", "") or "Панель")
        puid = str(getattr(p, "uid", "") or "")
        for idx, h in enumerate(p.holes, start=1):
            if p.check_hole_groove_collision(h):
                out.append(
                    Issue(
                        severity="warning",
                        panel_uid=puid,
                        code="hole_in_groove",
                        message=f"Деталь «{pname}»: отверстие #{idx} пересекает паз",
                    )
                )
    return out


def check_panel_modifiers_in_blocks(blocks) -> list[Issue]:
    """Проверяет геометрию обработок панелей, ошибки B-Rep и конфликты с присадкой/стыками."""
    out: list[Issue] = []
    for p in _iter_panels(blocks):
        pname = str(getattr(p, "name", "") or "Панель")
        puid = str(getattr(p, "uid", "") or "")

        for err_msg in getattr(p, "modifier_brep_errors", None) or ():
            if err_msg:
                out.append(
                    Issue(
                        severity="error",
                        panel_uid=puid,
                        code="modifier_brep_failed",
                        message=f"Деталь «{pname}»: {err_msg}",
                    )
                )

        mods = [m for m in (getattr(p, "modifiers", None) or ()) if getattr(m, "enabled", True)]
        if not mods:
            continue

        for severity, code, msg in validate_panel_modifiers_geometry(p):
            out.append(Issue(severity=severity, panel_uid=puid, code=code, message=msg))

        holes = getattr(p, "holes", None) or []
        if not holes:
            continue
        for idx, h in enumerate(holes, start=1):
            if len(h) < 6:
                continue
            is_joint_hole = len(h) >= 7 and bool(str(h[6] or "").strip())
            for mod in mods:
                if mod.kind == "groove" and not is_joint_hole:
                    # Обычные отверстия в пазу уже отлавливает check_holes_in_grooves_in_blocks
                    continue
                hit = check_hole_against_modifier(p, h, mod)
                if hit is None:
                    continue
                status, wall = hit
                mtitle = mod.display_title() if hasattr(mod, "display_title") else str(mod.kind)
                if status == "inside":
                    if is_joint_hole:
                        out.append(
                            Issue(
                                severity="error",
                                panel_uid=puid,
                                code="joint_clipped_by_modifier",
                                message=(
                                    f"Деталь «{pname}»: отверстие стыка #{idx} попадает в зону "
                                    f"обработки «{mtitle}»"
                                ),
                            )
                        )
                    else:
                        out.append(
                            Issue(
                                severity="error",
                                panel_uid=puid,
                                code="hole_in_cutout",
                                message=(
                                    f"Деталь «{pname}»: отверстие #{idx} попадает в вырез "
                                    f"«{mtitle}»"
                                ),
                            )
                        )
                elif status == "near_edge":
                    out.append(
                        Issue(
                            severity="warning",
                            panel_uid=puid,
                            code="hole_near_cutout_edge",
                            message=(
                                f"Деталь «{pname}»: отверстие #{idx} слишком близко к краю "
                                f"обработки «{mtitle}» (остаток {wall:.1f} мм)"
                            ),
                        )
                    )
    return out


def _hole_segment_and_aabb(hole: tuple):
    hx, hy, hz, radius, length, raw_axis = hole[:6]
    hx, hy, hz = float(hx), float(hy), float(hz)
    r = max(0.0, float(radius))
    length = max(0.0, float(length))
    axis, axis_sign = parse_hole_axis(raw_axis)
    if axis == "X":
        x0, x1 = (hx - length, hx) if axis_sign < 0 else (hx, hx + length)
        p0 = (x0, hy, hz)
        p1 = (x1, hy, hz)
        mn = (x0, hy - r, hz - r)
        mx = (x1, hy + r, hz + r)
    elif axis == "Y":
        y0, y1 = (hy - length, hy) if axis_sign < 0 else (hy, hy + length)
        p0 = (hx, y0, hz)
        p1 = (hx, y1, hz)
        mn = (hx - r, y0, hz - r)
        mx = (hx + r, y1, hz + r)
    else:
        z0, z1 = (hz - length, hz) if axis_sign < 0 else (hz, hz + length)
        p0 = (hx, hy, z0)
        p1 = (hx, hy, z1)
        mn = (hx - r, hy - r, z0)
        mx = (hx + r, hy + r, z1)
    return p0, p1, r, mn, mx


def _segments_distance_3d(p0, p1, q0, q1) -> float:
    """Кратчайшее расстояние между двумя 3D-отрезками [p0, p1] и [q0, q1]."""
    ux, uy, uz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
    vx, vy, vz = q1[0] - q0[0], q1[1] - q0[1], q1[2] - q0[2]
    wx, wy, wz = p0[0] - q0[0], p0[1] - q0[1], p0[2] - q0[2]

    a = ux * ux + uy * uy + uz * uz
    b = ux * vx + uy * vy + uz * vz
    c = vx * vx + vy * vy + vz * vz
    d = ux * wx + uy * wy + uz * wz
    e = vx * wx + vy * wy + vz * wz
    denom = a * c - b * b

    s_n, s_d = denom, denom
    t_n, t_d = denom, denom

    if denom < 1e-12:
        s_n = 0.0
        s_d = 1.0
        t_n = e
        t_d = c
    else:
        s_n = b * e - c * d
        t_n = a * e - b * d
        if s_n < 0.0:
            s_n = 0.0
            t_n = e
            t_d = c
        elif s_n > s_d:
            s_n = s_d
            t_n = e + b
            t_d = c

    if t_n < 0.0:
        t_n = 0.0
        if -d < 0.0:
            s_n = 0.0
        elif -d > a:
            s_n = s_d
        else:
            s_n = -d
            s_d = a
    elif t_n > t_d:
        t_n = t_d
        if (-d + b) < 0.0:
            s_n = 0.0
        elif (-d + b) > a:
            s_n = s_d
        else:
            s_n = -d + b
            s_d = a

    sc = 0.0 if abs(s_n) < 1e-12 else s_n / s_d
    tc = 0.0 if abs(t_n) < 1e-12 else t_n / t_d

    dx = wx + sc * ux - tc * vx
    dy = wy + sc * uy - tc * vy
    dz = wz + sc * uz - tc * vz
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def _is_intentional_joint_hole_pair(h1: tuple, h2: tuple, *, align_tol_mm: float = 1.0) -> bool:
    """True для конструктивно пересекающихся перпендикулярных отверстий одного крепежа.

    Пример: канал штока (ось X) и чашка эксцентрика (ось Y) в одной эксцентриковой стяжке
    (одиночной или в схеме/массиве стыка). У такой пары:
    1) одинаковый непустой ``joint_uid`` (не ассоциация ``a:*``),
    2) ортогональные оси сверления (``axis1 != axis2``),
    3) центры совпадают по третьей (продольной) оси стыка в пределах ``align_tol_mm``.

    Параллельные пересечения (например, два штока, две чашки, или шкант, наехавший на шток),
    а также смещённый шкант, задевший чашку эксцентрика по продольной оси, по-прежнему
    остаются предупреждениями.
    """
    if len(h1) < 7 or len(h2) < 7:
        return False
    uid1 = str(h1[6] or "").strip()
    uid2 = str(h2[6] or "").strip()
    if not uid1 or uid1 != uid2 or uid1.startswith("a:"):
        return False
    ax1, _ = parse_hole_axis(h1[5])
    ax2, _ = parse_hole_axis(h2[5])
    if ax1 == ax2:
        return False
    # Третья ось — направление вдоль линии стыка: у сопряжённых отверстий одного крепежа координаты совпадают
    other_idx = {"X": 0, "Y": 1, "Z": 2}[({"X", "Y", "Z"} - {ax1, ax2}).pop()]
    return abs(float(h1[other_idx]) - float(h2[other_idx])) <= float(align_tol_mm)


def check_holes_intersection_in_blocks(blocks) -> list[Issue]:
    """Проверяет пересечение отверстий между собой внутри одной детали (п. 2.2, 3.8)."""
    hinge_uids: set[str] = set()
    for blk in blocks or []:
        if blk is None:
            continue
        for jr in getattr(blk, "joints", None) or []:
            if is_hinge_joint_record(jr):
                juid = str(getattr(jr, "uid", "") or "").strip()
                if juid:
                    hinge_uids.add(juid)

    out: list[Issue] = []
    for p in _iter_panels(blocks):
        holes = getattr(p, "holes", None) or []
        if len(holes) < 2:
            continue
        pname = str(getattr(p, "name", "") or "Панель")
        puid = str(getattr(p, "uid", "") or "")
        valid_holes = [h for h in holes if len(h) >= 6]
        geom = [_hole_segment_and_aabb(h) for h in valid_holes]
        n = len(geom)
        for i in range(n):
            p0, p1, r1, mn1, mx1 = geom[i]
            for j in range(i + 1, n):
                if _is_intentional_joint_hole_pair(valid_holes[i], valid_holes[j]):
                    continue
                if hinge_uids and len(valid_holes[i]) >= 7 and len(valid_holes[j]) >= 7:
                    u1 = str(valid_holes[i][6] or "").strip()
                    u2 = str(valid_holes[j][6] or "").strip()
                    if u1 and u1 == u2 and u1 in hinge_uids and abs(r1 - geom[j][2]) > 0.25:
                        # Конструктивное соседство разнотипных отверстий одной петли (например чашка + винт или D2 + D3)
                        continue
                q0, q1, r2, mn2, mx2 = geom[j]
                if not (
                    mn1[0] < mx2[0] - 1e-6 and mx1[0] > mn2[0] + 1e-6 and
                    mn1[1] < mx2[1] - 1e-6 and mx1[1] > mn2[1] + 1e-6 and
                    mn1[2] < mx2[2] - 1e-6 and mx1[2] > mn2[2] + 1e-6
                ):
                    continue
                dist = _segments_distance_3d(p0, p1, q0, q1)
                if dist + 1e-4 < (r1 + r2):
                    out.append(
                        Issue(
                            severity="warning",
                            panel_uid=puid,
                            code="holes_intersect",
                            message=f"Деталь «{pname}»: отверстия #{i + 1} и #{j + 1} пересекаются",
                        )
                    )
    return out


def check_oversized_panels_in_blocks(
    blocks,
    max_length: float = DEFAULT_MAX_SHEET_LENGTH,
    max_width: float = DEFAULT_MAX_SHEET_WIDTH,
) -> list[Issue]:
    """Проверяет, не превышает ли пильный габарит детали стандартный лист (п. 2.2, 3.8)."""
    out: list[Issue] = []
    lim_l = max(float(max_length), float(max_width))
    lim_w = min(float(max_length), float(max_width))
    for p in _iter_panels(blocks):
        if hasattr(p, "get_saw_dimensions") and callable(p.get_saw_dimensions):
            dims = sorted([float(x) for x in p.get_saw_dimensions()], reverse=True)
        else:
            dims = sorted([float(p.width), float(p.height), float(p.depth)], reverse=True)
        if len(dims) < 2:
            continue
        length, width = dims[0], dims[1]
        if length > lim_l + 1e-6 or width > lim_w + 1e-6:
            pname = str(getattr(p, "name", "") or "Панель")
            puid = str(getattr(p, "uid", "") or "")
            out.append(
                Issue(
                    severity="warning",
                    panel_uid=puid,
                    code="oversized_panel",
                    message=(
                        f"Деталь «{pname}»: габарит {length:g}×{width:g} мм "
                        f"превышает размер стандартного листа ({lim_l:g}×{lim_w:g} мм)"
                    ),
                )
            )
    return out


def issues_from_collision_hits(hits: list) -> list[Issue]:
    """Преобразует результаты CADKernel.find_scene_collisions в список Issue (п. 2.2)."""
    from cad.cad_kernel import CADKernel

    out: list[Issue] = []
    for p1, p2, vol in hits or []:
        puid = str(getattr(p1, "uid", "") or getattr(p2, "uid", "") or "")
        text = CADKernel.format_collision_hit(p1, p2, vol)
        clean_msg = text.strip()
        if vol is None or (isinstance(vol, float) and math.isnan(vol)):
            out.append(
                Issue(
                    severity="warning",
                    panel_uid=puid,
                    code="collision_check_failed",
                    message=clean_msg,
                )
            )
        else:
            out.append(
                Issue(
                    severity="error",
                    panel_uid=puid,
                    code="panel_collision",
                    message=clean_msg,
                )
            )
    return out


def check_collisions_in_blocks(blocks, min_volume: float = 0.1) -> list[Issue]:
    """Проверяет 3D-пересечения деталей сцены и возвращает список Issue (п. 2.2).

    Пересечения считает ``CADKernel.find_scene_collisions`` (тот же путь, что в UI).
    """
    from cad.cad_kernel import CADKernel

    panels = list(_iter_panels(blocks))
    if len(panels) < 2:
        return []

    hits = list(CADKernel.find_scene_collisions(panels, min_volume=min_volume))
    return issues_from_collision_hits(hits)


def check_broken_joints_in_blocks(blocks) -> list[Issue]:
    """Стыки, у которых панели пропали или больше не касаются (ревизия 3 §1.3).

    Панели ищутся по всей сцене (включая межблочные стыки и корневой контейнер).
    """
    scene_blocks = [b for b in (blocks or []) if b is not None]
    by_uid = {
        str(getattr(p, "uid", "") or ""): p
        for blk in scene_blocks
        for p in (getattr(blk, "panels", None) or [])
        if str(getattr(p, "uid", "") or "")
    }
    all_panels = list(by_uid.values())

    issues: list[Issue] = []
    for b in scene_blocks:
        for jr in getattr(b, "joints", None) or []:
            a_uid = str(getattr(jr, "panel_a_uid", "") or "")
            b_uid = str(getattr(jr, "panel_b_uid", "") or "")
            pa = by_uid.get(a_uid)
            pb = by_uid.get(b_uid)
            if pa is None or pb is None:
                ref = pa or pb or b
                ref_uid = str(getattr(ref, "uid", "") or "")
                missing = []
                if pa is None:
                    missing.append(a_uid or "?")
                if pb is None:
                    missing.append(b_uid or "?")
                issues.append(
                    Issue(
                        severity="warning",
                        panel_uid=ref_uid,
                        code="joint_panel_missing",
                        message=(
                            f"Стык ссылается на удалённую деталь "
                            f"(uid: {', '.join(missing)})"
                        ),
                    )
                )
                continue

            if getattr(jr, "unknown_preset", False):
                na = str(getattr(pa, "name", "") or "A")
                nb = str(getattr(pb, "name", "") or "B")
                issues.append(
                    Issue(
                        severity="warning",
                        panel_uid=str(getattr(pa, "uid", "") or ""),
                        code="joint_unknown_preset",
                        message=(
                            f"Стык «{na}» — «{nb}»: неизвестный пресет крепежа "
                            f"«{getattr(jr, 'preset_id', '')}», применены параметры по умолчанию"
                        ),
                    )
                )

            joint = find_joint_for_record(pa, pb, jr, all_panels=all_panels)
            if joint is None:
                na = str(getattr(pa, "name", "") or "A")
                nb = str(getattr(pb, "name", "") or "B")
                issues.append(
                    Issue(
                        severity="warning",
                        panel_uid=str(getattr(pa, "uid", "") or ""),
                        code="joint_broken",
                        message=(
                            f"Стык «{na}» — «{nb}»: детали не касаются, "
                            f"присадка стыка снята"
                        ),
                    )
                )
                continue

            if is_hinge_joint_record(jr):
                drift_msg = check_hinge_assoc_drift(joint, jr)
                if drift_msg:
                    issues.append(
                        Issue(
                            severity="warning",
                            panel_uid=str(getattr(pa, "uid", "") or ""),
                            code="hinge_face_drift",
                            message=drift_msg,
                        )
                    )
    return issues


def check_broken_assocs_in_blocks(blocks) -> list[Issue]:
    """Ассоциативные ссылки с ошибками, дрейфом грани или выходом за габариты (face-attachments.md)."""
    scene_blocks = [b for b in (blocks or []) if b is not None]
    issues: list[Issue] = []
    for b in scene_blocks:
        for raw in getattr(b, "assoc_refs", None) or []:
            ref = raw if isinstance(raw, AssocRef) else AssocRef.from_dict(raw)
            st = evaluate_assoc_ref(b, ref, all_blocks=scene_blocks)
            if st.severity == "ok":
                continue
            panel_uid = str(ref.target_uid or ref.source_uid or getattr(b, "uid", "") or "")
            msg = st.message
            if st.remedy:
                msg = f"{msg} — {st.remedy}"
            issues.append(
                Issue(
                    severity=st.severity,
                    panel_uid=panel_uid,
                    code=st.code or "assoc_broken",
                    message=msg,
                )
            )
    return issues


# Реестр проверок модели: список функций check(blocks) -> list[Issue] (ревизия 2, п. 2.2)
ISSUE_CHECKS: list[Callable[[list], list[Issue]]] = [
    check_missing_materials_in_blocks,
    check_missing_edges_in_blocks,
    check_edge_width_in_blocks,
    check_fastener_issues_in_blocks,
    check_hole_edge_distance_in_blocks,
    check_hole_bounds_and_depth_in_blocks,
    check_holes_in_grooves_in_blocks,
    check_panel_modifiers_in_blocks,
    check_holes_intersection_in_blocks,
    check_oversized_panels_in_blocks,
    check_broken_joints_in_blocks,
    check_broken_assocs_in_blocks,
    check_collisions_in_blocks,
]

CHECKS = ISSUE_CHECKS


def register_issue_check(fn: Callable[[list], list[Issue]]) -> Callable[[list], list[Issue]]:
    """Регистрирует функцию проверки check(blocks) -> list[Issue] в общем реестре."""
    if fn not in ISSUE_CHECKS:
        ISSUE_CHECKS.append(fn)
    return fn


def check_scene_issues(blocks, *, include_collisions: bool = True) -> list[Issue]:
    """Запускает все зарегистрированные проверки сцены и возвращает список Issue без дубликатов."""
    issues: list[Issue] = []
    seen: set[tuple[str, str, str]] = set()
    for fn in ISSUE_CHECKS:
        if not include_collisions and fn is check_collisions_in_blocks:
            continue
        for iss in fn(blocks):
            key = (iss.panel_uid, iss.code, iss.message)
            if key not in seen:
                seen.add(key)
                issues.append(iss)
    return issues


def check(blocks) -> list[Issue]:
    """Единая точка входа проверки блоков сцены (алиас check_scene_issues)."""
    return check_scene_issues(blocks, include_collisions=True)


__all__ = [
    "CHECKS",
    "DEFAULT_MAX_SHEET_LENGTH",
    "DEFAULT_MAX_SHEET_WIDTH",
    "DEFAULT_MIN_HOLE_EDGE_DISTANCE",
    "ISSUE_CHECKS",
    "Issue",
    "check",
    "check_broken_assocs_in_blocks",
    "check_broken_joints_in_blocks",
    "check_collisions_in_blocks",
    "check_edge_width_in_blocks",
    "check_fastener_issues_in_blocks",
    "check_fastener_thickness_issue",
    "check_hole_bounds_and_depth_in_blocks",
    "check_hole_edge_distance_in_blocks",
    "check_holes_in_grooves_in_blocks",
    "check_holes_intersection_in_blocks",
    "check_missing_edges_in_blocks",
    "check_missing_materials_in_blocks",
    "check_oversized_panels_in_blocks",
    "check_panel_modifiers_in_blocks",
    "check_scene_issues",
    "issues_from_collision_hits",
    "record_panel_issue",
    "register_issue_check",
]
