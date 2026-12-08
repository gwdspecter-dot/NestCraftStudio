"""Привязки мебели в помещении, анализ зазоров до неровных стен и диагностика коллизий."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from cad.room_mesh import (
    _point_segment_dist_2d,
    _y_overlap_mm,
    convex_polygons_penetration_2d,
    door_swing_geometry_xz,
    obstacle_world_corners_xz,
    opening_zone_polygon_xz,
    point_in_polygon_xz,
    product_world_corners_3d,
    product_world_corners_xz,
    product_world_y_range,
    transform_point_y,
)
from models.issue import Issue
from models.room_frame import (
    DEFAULT_ALLOWED_GAP_MM,
    DEFAULT_COLLISION_TOLERANCE_MM,
    PlacedProduct,
    RoomFrame,
    RoomWall,
    RoomWorkspace,
)

# ── Точки привязки и позиционирование мебели ──────────────────


def collect_room_snap_points(
    workspace: RoomWorkspace,
) -> list[tuple[tuple[float, float, float], str, str, None, dict[str, Any]]]:
    """Собирает цели привязки помещения и размещённой мебели в формате `Viewport3D`.

    Формат каждого элемента совпадает с `BoundingFrame.snap_points()`:
    `(point_xyz, description, kind, owner_panel=None, meta_dict)`.
    """
    out: list[tuple[tuple[float, float, float], str, str, None, dict[str, Any]]] = []
    room = workspace.room_frame
    y_floor = float(room.floor_elevation_mm)

    # 1. Углы стен (на полу и у потолка)
    for idx, v in enumerate(room.vertices, start=1):
        out.append(
            (
                (v.x, y_floor, v.z),
                f"Угол помещения {idx} (пол)",
                "corner",
                None,
                {"source": "room_vertex", "vertex_uid": v.uid},
            )
        )
        out.append(
            (
                (v.x, y_floor + float(room.ceiling_height_mm), v.z),
                f"Угол помещения {idx} (потолок)",
                "corner",
                None,
                {"source": "room_vertex", "vertex_uid": v.uid},
            )
        )

    # 2. Внутренние поверхности стен, середины рёбер и проёмы
    if room.show_walls:
        for w in room.walls:
            if not w.visible:
                continue
            info = room.wall_geometry(w)
            x0, z0 = info.start_xz
            tx, tz = info.tangent_xz
            nx, nz = info.inward_normal_xz
            mid_s = 0.5 * info.length_mm
            mid_h = 0.5 * float(w.height_mm)
            off_floor = room.evaluate_wall_offset(w, mid_s, 0.0)
            off_mid = room.evaluate_wall_offset(w, mid_s, mid_h)
            out.append(
                (
                    (x0 + tx * mid_s + nx * off_floor, y_floor, z0 + tz * mid_s + nz * off_floor),
                    f"Низ стены [{w.name}]",
                    "edge_mid",
                    None,
                    {"source": "room_wall", "wall_uid": w.uid},
                )
            )
            out.append(
                (
                    (x0 + tx * mid_s + nx * off_mid, y_floor + mid_h, z0 + tz * mid_s + nz * off_mid),
                    f"Поверхность стены [{w.name}]",
                    "face_center",
                    None,
                    {"source": "room_wall", "wall_uid": w.uid},
                )
            )
            if room.show_openings:
                for op in w.openings:
                    for tag, s_pos in (("левый край", op.offset_s_mm), ("правый край", op.offset_s_mm + op.width_mm)):
                        oy = y_floor + float(op.sill_height_mm)
                        out.append(
                            (
                                (x0 + tx * s_pos, oy, z0 + tz * s_pos),
                                f"{op.name}: {tag}",
                                "corner",
                                None,
                                {"source": "room_opening", "opening_uid": op.uid, "wall_uid": w.uid},
                            )
                        )

    # 3. Препятствия
    if room.show_obstacles:
        for obs in room.obstacles:
            if not obs.visible:
                continue
            for c_idx, (cx, cz) in enumerate(obstacle_world_corners_xz(obs), start=1):
                out.append(
                    (
                        (cx, float(obs.y), cz),
                        f"Угол {c_idx} [{obs.name}]",
                        "corner",
                        None,
                        {"source": "room_obstacle", "obstacle_uid": obs.uid},
                    )
                )

    # 4. Размещённые изделия (их габаритные рамки)
    if room.show_furniture:
        for prod in workspace.products:
            if not prod.visible:
                continue
            for c_idx, pt in enumerate(product_world_corners_3d(prod), start=1):
                out.append(
                    (
                        pt,
                        f"Угол {c_idx} [{prod.name}]",
                        "corner",
                        None,
                        {"source": "room_product", "product_uid": prod.uid},
                    )
                )

    return out


def snap_product_to_wall(
    room: RoomFrame,
    product: PlacedProduct,
    wall_uid: str,
    *,
    offset_mm: float = 0.0,
    s_position_mm: float | None = None,
    elevation_y_mm: float | None = None,
) -> PlacedProduct:
    """Привязывает изделие к внутренней плоскости выбранной стены с точным отступом и ориентацией.

    Изделие поворачивается так, чтобы его задняя грань (`local z = bf.z`) была параллельна стене,
    фасад (`local +Z`) смотрел внутрь помещения, а локальная ось `+X` (ширина изделия) шла вдоль
    направления стены. Локальная геометрия панелей и `bounding_frame` изделия не изменяются.
    """
    wall = room.get_wall(wall_uid)
    if wall is None:
        raise ValueError("Стена для привязки изделия не найдена.")
    info = room.wall_geometry(wall)
    tx, tz = info.tangent_xz
    nx, nz = info.inward_normal_xz
    x0, z0 = info.start_xz

    rot_rad = math.atan2(nx, nz)
    rot_deg = math.degrees(rot_rad)

    local_x_world = (math.cos(rot_rad), -math.sin(rot_rad))
    dot_tx = local_x_world[0] * tx + local_x_world[1] * tz

    bf = product.bounding_frame
    eff_s = (
        float(s_position_mm)
        if s_position_mm is not None
        else max(0.0, 0.5 * (info.length_mm - float(bf.width)))
    )
    eff_off = float(offset_mm)

    if dot_tx >= 0.0:
        anchor_s = eff_s
    else:
        anchor_s = eff_s + float(bf.width)

    target_wx = x0 + tx * anchor_s + nx * eff_off
    target_wz = z0 + tz * anchor_s + nz * eff_off

    bx_wx, _by, bx_wz = transform_point_y(bf.x, 0.0, bf.z, 0.0, 0.0, 0.0, rot_deg)
    product.x = target_wx - bx_wx
    product.z = target_wz - bx_wz
    if elevation_y_mm is not None:
        product.y = float(room.floor_elevation_mm) + float(elevation_y_mm) - float(bf.y)
    else:
        product.y = float(room.floor_elevation_mm) - float(bf.y)
    product.rotation_y_deg = round(rot_deg, 4)
    product.anchor_wall_uid = wall.uid
    product.wall_offset_mm = eff_off
    return product


# ── Анализ зазоров до неровной стены (ТЗ §8.2) ────────────────


@dataclass
class WallGapSample:
    """Результат замера зазора между мебелью и фактической поверхностью стены в одной точке."""

    label: str
    s_mm: float
    y_mm: float
    gap_mm: float
    wall_offset_mm: float
    furniture_point: tuple[float, float, float]
    wall_point: tuple[float, float, float]
    status: str  # "collision" | "ok" | "excess_gap"


@dataclass
class WallGapReport:
    """Сводка многоточечного анализа зазоров между изделием и стеной."""

    product_uid: str
    product_name: str
    wall_uid: str
    wall_name: str
    side_label: str
    allowed_gap_mm: float
    tolerance_mm: float
    samples: list[WallGapSample] = field(default_factory=list)
    min_gap_mm: float = 0.0
    max_gap_mm: float = 0.0
    delta_gap_mm: float = 0.0
    has_collision: bool = False
    has_excess_gap: bool = False

    def format_summary(self) -> str:
        """Форматирует понятную сводку зазоров (например: слева / центр / справа + мин/макс/разница)."""
        if not self.samples:
            return f"«{self.product_name}» ↔ «{self.wall_name}»: нет общих точек проекции вдоль стены."
        mid_row = [s for s in self.samples if "центр(H)" in s.label] or self.samples[:3]
        parts = " / ".join(f"{s.gap_mm:.1f} мм" for s in mid_row)
        return (
            f"«{self.product_name}» ({self.side_label}) ↔ «{self.wall_name}»: {parts} "
            f"(мин {self.min_gap_mm:.1f} мм, макс {self.max_gap_mm:.1f} мм, перепад {self.delta_gap_mm:.1f} мм)"
        )


def _select_closest_product_face_to_wall(
    room: RoomFrame,
    product: PlacedProduct,
    wall: RoomWall,
) -> tuple[str, tuple[float, float], tuple[float, float]]:
    """Выбирает сторону изделия (задняя/передняя/левая/правая), ближайшую к стене."""
    info = room.wall_geometry(wall)
    x0, z0 = info.start_xz
    nx, nz = info.inward_normal_xz
    corners = product_world_corners_xz(product)
    sides = [
        ("задняя плоскость", corners[0], corners[1]),
        ("правая боковина", corners[1], corners[2]),
        ("передняя плоскость", corners[2], corners[3]),
        ("левая боковина", corners[3], corners[0]),
    ]
    best = sides[0]
    best_dist = float("inf")
    for label, a, b in sides:
        mx, mz = 0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1])
        d = abs((mx - x0) * nx + (mz - z0) * nz)
        if d < best_dist:
            best_dist = d
            best = (label, a, b)
    return best


def measure_product_wall_gaps(
    room: RoomFrame,
    product: PlacedProduct,
    wall_uid: str,
    *,
    samples_w: int = 3,
    samples_h: int = 3,
    allowed_gap_mm: float = DEFAULT_ALLOWED_GAP_MM,
    tolerance_mm: float = DEFAULT_COLLISION_TOLERANCE_MM,
) -> WallGapReport:
    """Измеряет расстояние от ближайшей стороны мебели до фактической (неровной) поверхности стены."""
    wall = room.get_wall(wall_uid)
    if wall is None:
        raise ValueError("Стена для анализа зазоров не найдена.")
    info = room.wall_geometry(wall)
    x0, z0 = info.start_xz
    tx, tz = info.tangent_xz
    nx, nz = info.inward_normal_xz
    y_floor = float(room.floor_elevation_mm)

    side_label, pt_a, pt_b = _select_closest_product_face_to_wall(room, product, wall)
    y_min, y_max = product_world_y_range(product)

    nw = max(2, int(samples_w))
    nh = max(1, int(samples_h))
    w_labels = ["слева", "центр", "справа"] if nw == 3 else [f"W{i + 1}" for i in range(nw)]
    h_labels = ["низ(H)", "центр(H)", "верх(H)"] if nh == 3 else [f"H{j + 1}" for j in range(nh)]

    samples: list[WallGapSample] = []
    for j in range(nh):
        vh = 0.5 if nh == 1 else j / (nh - 1)
        wy = y_min + (y_max - y_min) * vh
        y_rel = max(0.0, min(float(wall.height_mm), wy - y_floor))
        for i in range(nw):
            vw = i / (nw - 1)
            fx = pt_a[0] + (pt_b[0] - pt_a[0]) * vw
            fz = pt_a[1] + (pt_b[1] - pt_a[1]) * vw
            s = (fx - x0) * tx + (fz - z0) * tz
            if s < -tolerance_mm or s > info.length_mm + tolerance_mm:
                continue
            s_clamped = max(0.0, min(info.length_mm, s))
            base_dist = (fx - x0) * nx + (fz - z0) * nz
            wall_off = room.evaluate_wall_offset(wall, s_clamped, y_rel)
            gap = base_dist - wall_off
            wall_pt = (
                x0 + tx * s_clamped + nx * wall_off,
                wy,
                z0 + tz * s_clamped + nz * wall_off,
            )
            if gap < -tolerance_mm:
                status = "collision"
            elif gap > allowed_gap_mm + tolerance_mm:
                status = "excess_gap"
            else:
                status = "ok"
            samples.append(
                WallGapSample(
                    label=f"{w_labels[i]} / {h_labels[j]}",
                    s_mm=s_clamped,
                    y_mm=y_rel,
                    gap_mm=gap,
                    wall_offset_mm=wall_off,
                    furniture_point=(fx, wy, fz),
                    wall_point=wall_pt,
                    status=status,
                )
            )

    if samples:
        gaps = [s.gap_mm for s in samples]
        min_g = min(gaps)
        max_g = max(gaps)
        delta_g = max_g - min_g
        has_col = any(s.status == "collision" for s in samples)
        has_exc = any(s.status == "excess_gap" for s in samples)
    else:
        min_g = max_g = delta_g = 0.0
        has_col = has_exc = False

    return WallGapReport(
        product_uid=product.uid,
        product_name=product.name,
        wall_uid=wall.uid,
        wall_name=wall.name,
        side_label=side_label,
        allowed_gap_mm=float(allowed_gap_mm),
        tolerance_mm=float(tolerance_mm),
        samples=samples,
        min_gap_mm=min_g,
        max_gap_mm=max_g,
        delta_gap_mm=delta_g,
        has_collision=has_col,
        has_excess_gap=has_exc,
    )


def find_nearest_wall_for_product(room: RoomFrame, product: PlacedProduct) -> RoomWall | None:
    """Возвращает привязанную или геометрически ближайшую стену помещения для изделия."""
    if product.anchor_wall_uid:
        anchored = room.get_wall(product.anchor_wall_uid)
        if anchored is not None:
            return anchored
    corners = product_world_corners_xz(product)
    cx = sum(p[0] for p in corners) / 4.0
    cz = sum(p[1] for p in corners) / 4.0
    best_wall: RoomWall | None = None
    best_d = float("inf")
    for w in room.walls:
        info = room.wall_geometry(w)
        d = _point_segment_dist_2d(cx, cz, info.start_xz[0], info.start_xz[1], info.end_xz[0], info.end_xz[1])
        if d < best_d:
            best_d = d
            best_wall = w
    return best_wall


# ── Полная диагностика помещения (ТЗ §8.1, §8.3) ──────────────


def _wall_solid_polygon_xz(room: RoomFrame, wall: RoomWall) -> list[tuple[float, float]]:
    """Базовый 2D-прямоугольник тела стены (от внутренней линии к внешней толщине)."""
    info = room.wall_geometry(wall)
    x0, z0 = info.start_xz
    x1, z1 = info.end_xz
    ox, oz = info.outward_normal_xz
    t = float(wall.thickness_mm)
    return [
        (x0, z0),
        (x1, z1),
        (x1 + ox * t, z1 + oz * t),
        (x0 + ox * t, z0 + oz * t),
    ]


def check_room_issues(workspace: RoomWorkspace) -> list[Issue]:
    """Выполняет все проверки соответствия мебели помещению и возвращает список `Issue`."""
    issues: list[Issue] = []
    room = workspace.room_frame
    tol = float(workspace.collision_tolerance_mm)
    allowed_gap = float(workspace.allowed_gap_mm)
    poly_room = room.ordered_polygon_xz()
    y_floor = float(room.floor_elevation_mm)
    y_ceil = y_floor + float(room.ceiling_height_mm)

    visible_products = [p for p in workspace.products if p.visible]

    for prod in visible_products:
        p_poly = product_world_corners_xz(prod)
        p_yr = product_world_y_range(prod)

        # 1. Выход за границы помещения
        if room.is_closed():
            outside_corners = sum(
                1 for cx, cz in p_poly if not point_in_polygon_xz(cx, cz, poly_room, tol=tol + 0.5)
            )
            if outside_corners > 0:
                issues.append(
                    Issue(
                        severity="error",
                        panel_uid=prod.uid,
                        code="room_outside_bounds",
                        message=(
                            f"Изделие «{prod.name}» выходит за внутренние границы помещения "
                            f"(углов вне контура: {outside_corners})"
                        ),
                    )
                )
        if p_yr[0] < y_floor - tol:
            issues.append(
                Issue(
                    severity="error",
                    panel_uid=prod.uid,
                    code="room_below_floor",
                    message=(
                        f"Изделие «{prod.name}» заглублено ниже отметки пола на "
                        f"{(y_floor - p_yr[0]):.1f} мм"
                    ),
                )
            )
        if p_yr[1] > y_ceil + tol:
            issues.append(
                Issue(
                    severity="error",
                    panel_uid=prod.uid,
                    code="room_above_ceiling",
                    message=(
                        f"Изделие «{prod.name}» превышает высоту потолка на "
                        f"{(p_yr[1] - y_ceil):.1f} мм"
                    ),
                )
            )

        # 2. Проверка по стенам (тело стены + неровность + проёмы + зона открывания двери)
        for wall in room.walls:
            w_yr = (y_floor, y_floor + float(wall.height_mm))
            if _y_overlap_mm(p_yr, w_yr) <= tol:
                continue

            wall_pen = convex_polygons_penetration_2d(p_poly, _wall_solid_polygon_xz(room, wall))
            gap_rep = measure_product_wall_gaps(
                room,
                prod,
                wall.uid,
                samples_w=5,
                samples_h=3,
                allowed_gap_mm=allowed_gap,
                tolerance_mm=tol,
            )
            min_gap_pen = -gap_rep.min_gap_mm if (gap_rep.samples and gap_rep.min_gap_mm < -tol) else 0.0
            eff_pen = max(wall_pen if wall_pen > tol else 0.0, min_gap_pen)
            if eff_pen > tol:
                issues.append(
                    Issue(
                        severity="error",
                        panel_uid=prod.uid,
                        code="room_wall_collision",
                        message=(
                            f"Изделие «{prod.name}» пересекает стену «{wall.name}» "
                            f"(врезание {eff_pen:.1f} мм)"
                        ),
                    )
                )

            for op in wall.openings:
                op_yr = (y_floor + float(op.sill_height_mm), y_floor + float(op.sill_height_mm + op.height_mm))
                if _y_overlap_mm(p_yr, op_yr) <= tol:
                    continue
                op_poly = opening_zone_polygon_xz(room, wall, op, clearance_inward_mm=25.0)
                if convex_polygons_penetration_2d(p_poly, op_poly) > tol:
                    issues.append(
                        Issue(
                            severity="warning",
                            panel_uid=prod.uid,
                            code="room_opening_blocked",
                            message=(
                                f"Изделие «{prod.name}» перекрывает проём «{op.name}» "
                                f"на стене «{wall.name}»"
                            ),
                        )
                    )
                if op.kind == "door" and op.swing_angle_deg > 1.0:
                    sw = door_swing_geometry_xz(room, wall, op)
                    sector = sw["sector_polygon_xz"]
                    hinge = sector[0]
                    hit_swing = False
                    for k in range(1, len(sector) - 1):
                        tri = [hinge, sector[k], sector[k + 1]]
                        if convex_polygons_penetration_2d(p_poly, tri) > tol:
                            hit_swing = True
                            break
                    if hit_swing:
                        issues.append(
                            Issue(
                                severity="warning",
                                panel_uid=prod.uid,
                                code="room_door_swing_blocked",
                                message=(
                                    f"Изделие «{prod.name}» попадает в зону открывания двери «{op.name}» "
                                    f"(стена «{wall.name}»)"
                                ),
                            )
                        )

        # 3. Препятствия и инженерные элементы
        for obs in room.obstacles:
            if not obs.visible:
                continue
            obs_yr = (float(obs.y), float(obs.y) + float(obs.height))
            if _y_overlap_mm(p_yr, obs_yr) <= tol:
                continue
            pen_core = convex_polygons_penetration_2d(p_poly, obstacle_world_corners_xz(obs, inflate_mm=0.0))
            if pen_core > tol:
                issues.append(
                    Issue(
                        severity="error",
                        panel_uid=prod.uid,
                        code="room_obstacle_collision",
                        message=(
                            f"Изделие «{prod.name}» пересекает препятствие «{obs.name}» "
                            f"(врезание {pen_core:.1f} мм)"
                        ),
                    )
                )
            elif obs.clearance_mm > tol:
                pen_clr = convex_polygons_penetration_2d(
                    p_poly, obstacle_world_corners_xz(obs, inflate_mm=obs.clearance_mm)
                )
                if pen_clr > tol:
                    issues.append(
                        Issue(
                            severity="warning",
                            panel_uid=prod.uid,
                            code="room_obstacle_clearance",
                            message=(
                                f"Изделие «{prod.name}» нарушает зону зазора ({obs.clearance_mm:g} мм) "
                                f"препятствия «{obs.name}»"
                            ),
                        )
                    )

        # 4. Превышение допустимого зазора до привязанной / ближайшей неровной стены
        ref_wall = find_nearest_wall_for_product(room, prod)
        if ref_wall is not None and (ref_wall.deviation_stations or prod.anchor_wall_uid == ref_wall.uid):
            rep = measure_product_wall_gaps(
                room,
                prod,
                ref_wall.uid,
                samples_w=5,
                samples_h=3,
                allowed_gap_mm=allowed_gap,
                tolerance_mm=tol,
            )
            if rep.samples and not rep.has_collision and rep.max_gap_mm > allowed_gap + tol and rep.delta_gap_mm > tol:
                issues.append(
                    Issue(
                        severity="warning",
                        panel_uid=prod.uid,
                        code="room_wall_excess_gap",
                        message=(
                            f"Неравномерный зазор «{prod.name}» ↔ «{ref_wall.name}»: "
                            f"мин {rep.min_gap_mm:.1f} мм, макс {rep.max_gap_mm:.1f} мм "
                            f"(перепад {rep.delta_gap_mm:.1f} мм > допуска {allowed_gap:g} мм)"
                        ),
                    )
                )

    # 5. Пересечение изделий мебели между собой
    n_prod = len(visible_products)
    for i in range(n_prod):
        pa = visible_products[i]
        poly_a = product_world_corners_xz(pa)
        yr_a = product_world_y_range(pa)
        for j in range(i + 1, n_prod):
            pb = visible_products[j]
            yr_b = product_world_y_range(pb)
            if _y_overlap_mm(yr_a, yr_b) <= tol:
                continue
            pen = convex_polygons_penetration_2d(poly_a, product_world_corners_xz(pb))
            if pen > tol:
                issues.append(
                    Issue(
                        severity="error",
                        panel_uid=pa.uid,
                        code="room_furniture_collision",
                        message=(
                            f"Пересечение изделий «{pa.name}» и «{pb.name}» "
                            f"(врезание {pen:.1f} мм)"
                        ),
                    )
                )

    return issues
