"""Расчёт отверстий присадки, избегание пазов и 3D-превью крепежа на стыке."""

from __future__ import annotations

import logging
from typing import Any
import numpy as np

from domain.issue_utils import check_fastener_thickness_issue, record_panel_issue
from domain.joint_geom import (
    Joint,
    _hole_local_to_world_cylinder,
    _panel_local_drill_axis,
    _panel_thickness,
    is_face_drilling,
    resolve_fastener,
)
from domain.joint_corner_bracket import build_corner_bracket_preview_cylinders
from domain.joint_double_minifix import build_double_minifix_preview_cylinders
from domain.joint_hinge import build_hinge_preview_cylinders
from models.panel_core import parse_hole_axis
from models.panel_modifiers import groove_modifier_local_box

_log = logging.getLogger("nestcraft.joint")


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
    grooves: list[tuple[float, float, float, float, float, float]] = [
        (float(g[0]), float(g[1]), float(g[2]), float(g[3]), float(g[4]), float(g[5]))
        for g in (getattr(panel, "grooves", []) or [])
        if g and len(g) >= 6
    ]
    tax = int(getattr(panel, "thickness_axis", 0)) % 3
    for m in getattr(panel, "modifiers", None) or ():
        if getattr(m, "enabled", True) and getattr(m, "kind", "") == "groove":
            box = groove_modifier_local_box(
                m, float(panel.width), float(panel.height), float(panel.depth), tax
            )
            if box is not None:
                grooves.append(box)
    if not grooves:
        return hole
    base_axis, _ = parse_hole_axis(axis)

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
                if base_axis == "X":
                    nlx = lx
                elif base_axis == "Y":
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


def _shelf_up_vector(panel, exclude_axis: str = "") -> np.ndarray:
    """Возвращает мировой единичный вектор вдоль толщины полки, ориентированный вверх (+Y)."""
    dims = {
        "X": float(getattr(panel, "width", 16.0)),
        "Y": float(getattr(panel, "height", 16.0)),
        "Z": float(getattr(panel, "depth", 16.0)),
    }
    t_axis = str(getattr(panel, "thickness_axis", "") or "").upper()
    if t_axis not in dims or (exclude_axis and t_axis == exclude_axis):
        others = [ax for ax in ("X", "Y", "Z") if ax != exclude_axis]
        t_axis = min(others, key=lambda ax: dims[ax])
    if t_axis == "X":
        lv = (1.0, 0.0, 0.0)
    elif t_axis == "Y":
        lv = (0.0, 1.0, 0.0)
    else:
        lv = (0.0, 0.0, 1.0)
    if hasattr(panel, "rotate_vector") and getattr(panel, "has_rotation", lambda: False)():
        vec = np.asarray(panel.rotate_vector(*lv), dtype=float)
    else:
        vec = np.asarray(lv, dtype=float)
    norm = float(np.linalg.norm(vec))
    if norm > 1e-9:
        vec = vec / norm
    if abs(vec[1]) > 0.25:
        if vec[1] < 0.0:
            vec = -vec
    else:
        dom = int(np.argmax(np.abs(vec)))
        if vec[dom] < 0.0:
            vec = -vec
    return vec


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
    shelf_pin_offset_y: float | None = None,
):
    """
    Парные отверстия от плоскости стыка внутрь каждой панели.

    Правила сверления:
    - явные параметры конструктора (face_diameter / face_depth / edge_diameter / edge_depth / butt_edge_depth / shelf_pin_offset_y), если переданы;
    - для полкодержателя (``shelf_pin_offset_y is not None``) на Т-стыке сверлится только глухое отверстие в пласть боковины со смещением ``Y`` от нижней пласти полки (+ вниз, - вверх);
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
    face_a0 = is_face_drilling(pa, loc_a0)
    face_b0 = is_face_drilling(pb, loc_b0)
    is_butt_joint = (not face_a0) and (not face_b0)
    is_t_joint = (face_a0 and not face_b0) or (face_b0 and not face_a0)
    eff_edge_depth = butt_edge_depth if (is_butt_joint and butt_edge_depth is not None) else edge_depth

    is_shelf_pin_mode = shelf_pin_offset_y is not None and is_t_joint
    if shelf_pin_offset_y is not None and is_t_joint:
        shelf_panel = pb if (face_a0 and not face_b0) else pa
        shelf_axis = loc_b0 if (face_a0 and not face_b0) else loc_a0
        shelf_up = _shelf_up_vector(shelf_panel, exclude_axis=shelf_axis)
        shelf_t = _panel_thickness(shelf_panel)
        pt = pt - (0.5 * shelf_t + float(shelf_pin_offset_y)) * shelf_up

    def build_raw(panel, world):
        if hasattr(panel, "world_to_local") and getattr(panel, "has_rotation", lambda: False)():
            lx, ly, lz = panel.world_to_local(float(world[0]), float(world[1]), float(world[2]))
        else:
            lx = float(world[0] - panel.x)
            ly = float(world[1] - panel.y)
            lz = float(world[2] - panel.z)
        loc_axis = _panel_local_drill_axis(panel, drill_dir, axis)
        is_face = is_face_drilling(panel, loc_axis)
        # Полкодержатель сверлит только глухое отверстие в пласть боковины (торец полки не сверлится)
        if is_shelf_pin_mode and not is_face:
            return None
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
    cam_side: int | None = None,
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

    # Чашка сверлится с базовой пласти (0, cam_side <= 0) либо с противоположной пласти
    # (dims[cam_axis] - actual_depth, cam_side > 0) внутрь детали на глубину H2;
    # клип radius + 1.0 применяем только по продольной оси стыка (третьей оси), не трогая edge_axis.
    coords = {"X": float(lx), "Y": float(ly), "Z": float(lz)}
    if cam_side is not None and int(cam_side) > 0:
        coords[cam_axis] = max(0.0, float(dims[cam_axis]) - float(actual_depth))
    else:
        coords[cam_axis] = 0.0
    slide_axes = [ax for ax in ("X", "Y", "Z") if ax not in (cam_axis, edge_axis)]
    for sax in slide_axes:
        coords[sax] = float(
            np.clip(coords[sax], radius + 1.0, max(radius + 1.0, dims[sax] - radius - 1.0))
        )

    return target, (coords["X"], coords["Y"], coords["Z"], float(radius), float(actual_depth), cam_axis)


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
    cam_side: int | None = None,
    shelf_pin_offset_y: float | None = None,
    hinge_params: dict[str, Any] | None = None,
    corner_bracket_params: dict[str, Any] | None = None,
    double_minifix_params: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Строит точный набор 3D-цилиндров (мировые координаты) для превью крепежа на стыке.

    Использует ту же геометрию сверления, что и ``make_joint_holes`` / ``make_joint_eccentric_cam_hole`` / ``make_hinge_holes``:
    - для конфирмата: ступенчатое отверстие в пласть ØD1×t и в торец ØD2×H1;
    - для эксцентриковой стяжки: шпилька ØD1×H1 в пласть, шток ØD×H в торец и чашка ØD2×H2 на X;
    - для VB20 (D=0, H=0): только шпилька ØD1×H1 и чашка ØD2×H2 без торцевого штока;
    - для шканта: ØD×H1 в пласть и ØD×H2 в торец (или по 0,5 H в стыке торец-торец);
    - для полкодержателя: глухое отверстие ØD×H в пласть боковины со смещением Y от низа полки,
      центральный буртик и опорный штифт под полкой;
    - для уголка: глухие отверстия двух независимых крыльев на внутреннем угле Т-стыка;
    - для двухсторонней стяжки: шток ØD в торцы (и сквозь перегородку) + две чашки ØD1×H1;
    - для мебельной петли (90° и 180°): чашка ØD×H, винты ØD1×H1 и ответная планка ØD2×H2 / ØD3×H3.
    """
    if joint is None or world_pt is None:
        return []
    if isinstance(hinge_params, dict) and hinge_params and getattr(joint, "hinge_frame", None) is not None:
        return build_hinge_preview_cylinders(joint, world_pt, hinge_params)
    if isinstance(corner_bracket_params, dict) and corner_bracket_params:
        return build_corner_bracket_preview_cylinders(joint, world_pt, corner_bracket_params)
    if isinstance(double_minifix_params, dict) and double_minifix_params:
        return build_double_minifix_preview_cylinders(joint, world_pt, double_minifix_params)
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
        shelf_pin_offset_y=shelf_pin_offset_y,
    )
    out: list[dict[str, Any]] = []
    face_cyl: dict[str, Any] | None = None
    shelf_panel = None
    if ha is not None:
        part_a = "face" if is_face_drilling(joint.panel_a, str(ha[5])) else "edge"
        cyl_a = _hole_local_to_world_cylinder(joint.panel_a, ha, part_a)
        out.append(cyl_a)
        if part_a == "face":
            face_cyl = cyl_a
            shelf_panel = joint.panel_b
    if hb is not None:
        part_b = "face" if is_face_drilling(joint.panel_b, str(hb[5])) else "edge"
        cyl_b = _hole_local_to_world_cylinder(joint.panel_b, hb, part_b)
        out.append(cyl_b)
        if part_b == "face":
            face_cyl = cyl_b
            shelf_panel = joint.panel_a

    # Выступающий буртик и опорный штифт полкодержателя под полкой для наглядного 3D-превью
    if shelf_pin_offset_y is not None and face_cyl is not None and shelf_panel is not None:
        p0 = np.asarray(face_cyl["start"], dtype=float)
        ax_vec = np.asarray(face_cyl["axis_vec"], dtype=float)
        p1 = p0 + float(face_cyl["length"]) * ax_vec
        mid = 0.5 * (p0 + p1)
        if hasattr(shelf_panel, "local_to_world") and getattr(shelf_panel, "has_rotation", lambda: False)():
            sh_c = np.asarray(
                shelf_panel.local_to_world(
                    shelf_panel.width * 0.5,
                    shelf_panel.height * 0.5,
                    shelf_panel.depth * 0.5,
                ),
                dtype=float,
            )
        else:
            sh_c = np.array(
                [
                    float(getattr(shelf_panel, "x", 0.0)) + float(getattr(shelf_panel, "width", 0.0)) * 0.5,
                    float(getattr(shelf_panel, "y", 0.0)) + float(getattr(shelf_panel, "height", 0.0)) * 0.5,
                    float(getattr(shelf_panel, "z", 0.0)) + float(getattr(shelf_panel, "depth", 0.0)) * 0.5,
                ],
                dtype=float,
            )
        toward_pos = float(np.dot(sh_c - mid, ax_vec)) >= 0.0
        face_pt = p1 if toward_pos else p0
        out_dir = ax_vec if toward_pos else -ax_vec
        pin_r = float(face_cyl["radius"])
        collar_len = max(1.2, min(2.4, pin_r * 0.7))
        collar_r = pin_r * 1.38
        support_len = max(6.0, min(10.0, pin_r * 3.2))
        out.append(
            {
                "part": "collar",
                "start": face_pt,
                "axis_vec": out_dir,
                "u_vec": face_cyl["u_vec"],
                "v_vec": face_cyl["v_vec"],
                "radius": collar_r,
                "length": collar_len,
                "axis": face_cyl["axis"],
            }
        )
        out.append(
            {
                "part": "pin_support",
                "start": face_pt + collar_len * out_dir,
                "axis_vec": out_dir,
                "u_vec": face_cyl["u_vec"],
                "v_vec": face_cyl["v_vec"],
                "radius": pin_r,
                "length": support_len,
                "axis": face_cyl["axis"],
            }
        )

    if (
        cam_diameter is not None
        and cam_depth is not None
        and cam_offset_x is not None
        and float(cam_diameter) > 1e-6
        and float(cam_depth) > 1e-6
        and float(cam_offset_x) > 1e-6
    ):
        cam_target, cam_hole = make_joint_eccentric_cam_hole(
            joint,
            world_pt,
            cam_diameter=float(cam_diameter),
            cam_depth=float(cam_depth),
            cam_offset_x=float(cam_offset_x),
            cam_side=cam_side,
        )
        if cam_hole is not None and cam_target in ("a", "b"):
            cam_panel = joint.panel_a if cam_target == "a" else joint.panel_b
            out.append(_hole_local_to_world_cylinder(cam_panel, cam_hole, "cam"))
    return out
