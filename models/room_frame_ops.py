"""Чистые геометрические и топологические операции над контуром стен помещения."""

from __future__ import annotations

import math
from typing import Any

from models.room_elements import (
    MAX_WALL_LENGTH_MM,
    MIN_WALL_LENGTH_MM,
    WALL_DEVIATION_TOLERANCE_MM,
    RoomVertex,
    RoomWall,
    WallDeviationStation,
    _bounded_float,
    _finite_float,
)


def is_contour_closed(vertices: list[RoomVertex], walls: list[RoomWall]) -> bool:
    """True, если стены образуют один замкнутый контур (минимум 3 стены)."""
    if len(walls) < 3:
        return False
    vmap = {v.uid: v for v in vertices}
    out_map: dict[str, list[RoomWall]] = {}
    in_count: dict[str, int] = {}
    for w in walls:
        if w.start_vertex_uid not in vmap or w.end_vertex_uid not in vmap:
            return False
        out_map.setdefault(w.start_vertex_uid, []).append(w)
        in_count[w.end_vertex_uid] = in_count.get(w.end_vertex_uid, 0) + 1
    if any(len(ws) != 1 for ws in out_map.values()):
        return False
    if any(in_count.get(v_uid, 0) != 1 for v_uid in out_map):
        return False
    start_v = walls[0].start_vertex_uid
    cur_v = start_v
    visited = 0
    while visited < len(walls):
        ws = out_map.get(cur_v)
        if not ws:
            return False
        cur_v = ws[0].end_vertex_uid
        visited += 1
        if cur_v == start_v:
            break
    return visited == len(walls) and cur_v == start_v


def build_ordered_vertex_chain(
    vertices: list[RoomVertex],
    walls: list[RoomWall],
) -> list[RoomVertex]:
    """Упорядоченная цепочка вершин по связям стен (корректно работает и для незамкнутых контуров)."""
    vmap = {v.uid: v for v in vertices}
    if not walls:
        return list(vertices)

    out_map: dict[str, list[RoomWall]] = {}
    in_deg: dict[str, int] = {}
    for w in walls:
        out_map.setdefault(w.start_vertex_uid, []).append(w)
        in_deg[w.end_vertex_uid] = in_deg.get(w.end_vertex_uid, 0) + 1

    # Для незамкнутого контура начинаем с вершины без входящей стены
    open_starts = [w.start_vertex_uid for w in walls if in_deg.get(w.start_vertex_uid, 0) == 0]
    start_uid = open_starts[0] if open_starts else walls[0].start_vertex_uid

    ordered_uids: list[str] = []
    used_walls: set[str] = set()

    def _walk_from(uid: str) -> None:
        cur = uid
        if cur in vmap and (not ordered_uids or ordered_uids[-1] != cur):
            ordered_uids.append(cur)
        while True:
            nxt_wall = next((w for w in out_map.get(cur, ()) if w.uid not in used_walls), None)
            if nxt_wall is None:
                break
            used_walls.add(nxt_wall.uid)
            cur = nxt_wall.end_vertex_uid
            if cur == uid and ordered_uids and ordered_uids[0] == uid:
                break
            if cur in vmap and cur not in ordered_uids:
                ordered_uids.append(cur)

    _walk_from(start_uid)
    for w in walls:
        if w.uid not in used_walls:
            _walk_from(w.start_vertex_uid)

    return [vmap[u] for u in ordered_uids if u in vmap]


def compute_signed_area_mm2(pts: list[tuple[float, float]]) -> float:
    """Знаковая площадь полигона в плоскости XZ (мм²)."""
    n = len(pts)
    if n < 3:
        return 0.0
    acc = 0.0
    for i in range(n):
        x0, z0 = pts[i]
        x1, z1 = pts[(i + 1) % n]
        acc += x0 * z1 - x1 * z0
    return 0.5 * acc


def compute_interior_angle_at_vertex(
    vertices: list[RoomVertex],
    walls: list[RoomWall],
    vertex_uid: str,
    orient_sign: int,
) -> float:
    """Фактический внутренний угол между смежными стенами в вершине (градусы, 0..360)."""
    incoming: RoomWall | None = None
    outgoing: RoomWall | None = None
    for w in walls:
        if w.end_vertex_uid == vertex_uid:
            incoming = w
        if w.start_vertex_uid == vertex_uid:
            outgoing = w
    if incoming is None or outgoing is None:
        return 90.0
    vmap = {v.uid: v for v in vertices}
    vp = vmap.get(incoming.start_vertex_uid)
    vc = vmap.get(vertex_uid)
    vn = vmap.get(outgoing.end_vertex_uid)
    if vp is None or vc is None or vn is None:
        return 90.0

    # Векторы от вершины вдоль предыдущей и следующей стен
    ax, az = vp.x - vc.x, vp.z - vc.z
    bx, bz = vn.x - vc.x, vn.z - vc.z
    la = math.hypot(ax, az)
    lb = math.hypot(bx, bz)
    if la < 1e-9 or lb < 1e-9:
        return 90.0
    ax, az = ax / la, az / la
    bx, bz = bx / lb, bz / lb

    dot = max(-1.0, min(1.0, ax * bx + az * bz))
    cross = ax * bz - az * bx
    # В зависимости от ориентации контура определяем внутренний угол (включая > 180° для выступов)
    if orient_sign >= 0:
        ang = math.degrees(math.atan2(-cross, dot))
    else:
        ang = math.degrees(math.atan2(cross, dot))
    if ang <= 0.0:
        ang += 360.0
    return ang


def evaluate_wall_deviation_offset(
    stations: list[WallDeviationStation],
    wall_length_mm: float,
    wall_height_mm: float,
    s_mm: float,
    y_mm: float,
) -> float:
    """Интерполирует фактическое отклонение поверхности стены (мм) в точке `(s_mm, y_mm)`.

    Точность воспроизведения контрольных станций <= `WALL_DEVIATION_TOLERANCE_MM` (0.05 мм).
    """
    if not stations:
        return 0.0
    if len(stations) == 1:
        return float(stations[0].offset_mm)

    s = float(s_mm)
    y = float(y_mm)

    # Точное совпадение со станцией замера
    for st in stations:
        if math.hypot(s - st.s_mm, y - st.height_mm) <= WALL_DEVIATION_TOLERANCE_MM:
            return float(st.offset_mm)

    s_span = max(st.s_mm for st in stations) - min(st.s_mm for st in stations)
    y_span = max(st.height_mm for st in stations) - min(st.height_mm for st in stations)

    # Вырожденный 1D-случай по длине (все станции на одной высоте)
    if y_span <= 1.0 and s_span > 1.0:
        ordered = sorted(stations, key=lambda st: st.s_mm)
        if s <= ordered[0].s_mm:
            return float(ordered[0].offset_mm)
        if s >= ordered[-1].s_mm:
            return float(ordered[-1].offset_mm)
        for i in range(len(ordered) - 1):
            a, b = ordered[i], ordered[i + 1]
            if a.s_mm <= s <= b.s_mm:
                span = max(b.s_mm - a.s_mm, 1e-6)
                t = (s - a.s_mm) / span
                return float(a.offset_mm + (b.offset_mm - a.offset_mm) * t)

    # Вырожденный 1D-случай по высоте (завал стены от вертикали)
    if s_span <= 1.0 and y_span > 1.0:
        ordered = sorted(stations, key=lambda st: st.height_mm)
        if y <= ordered[0].height_mm:
            return float(ordered[0].offset_mm)
        if y >= ordered[-1].height_mm:
            return float(ordered[-1].offset_mm)
        for i in range(len(ordered) - 1):
            a, b = ordered[i], ordered[i + 1]
            if a.height_mm <= y <= b.height_mm:
                span = max(b.height_mm - a.height_mm, 1e-6)
                t = (y - a.height_mm) / span
                return float(a.offset_mm + (b.offset_mm - a.offset_mm) * t)

    # Общий 2D-случай: нормализованная обратная квадратичная весовая интерполяция (Shepard p=2)
    scale_s = max(s_span, float(wall_length_mm), 1.0)
    scale_y = max(y_span, float(wall_height_mm), 1.0)
    num = 0.0
    den = 0.0
    for st in stations:
        ds = (s - st.s_mm) / scale_s
        dy = (y - st.height_mm) / scale_y
        d2 = ds * ds + dy * dy
        if d2 < 1e-12:
            return float(st.offset_mm)
        weight = 1.0 / d2
        num += weight * float(st.offset_mm)
        den += weight
    return float(num / den) if den > 0.0 else 0.0


def apply_vertex_angle(room: Any, vertex_uid: str, target_interior_angle_deg: float) -> None:
    """Задаёт внутренний угол в вершине `vertex_uid`, подстраивая исходящую стену."""
    v = room.get_vertex(vertex_uid)
    if v is None:
        raise ValueError("Указанный угол (узел) не найден.")
    w_in = next((w for w in room.walls if w.end_vertex_uid == vertex_uid), None)
    w_out = next((w for w in room.walls if w.start_vertex_uid == vertex_uid), None)
    if w_in is None or w_out is None:
        raise ValueError("В выбранной точке нет двух смежных стен для задания угла.")

    angle = _bounded_float(target_interior_angle_deg, "Угол между стенами", min_val=15.0, max_val=345.0)
    cur_angle = room.interior_angle_at_vertex(vertex_uid)
    delta_deg = angle - cur_angle
    if abs(delta_deg) < 1e-6:
        return

    orient = room._effective_orientation_sign()
    sign = -1.0 if orient >= 0 else 1.0
    rad = math.radians(sign * delta_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)

    vmap = room.vertex_map()
    v_next = vmap.get(w_out.end_vertex_uid)
    if v_next is None:
        raise ValueError("Конечный узел исходящей стены не найден.")

    dx0 = v_next.x - v.x
    dz0 = v_next.z - v.z
    l_out = math.hypot(dx0, dz0)
    if l_out < 1e-9:
        raise ValueError("Исходящая стена имеет нулевую длину.")
    ux, uz = dx0 / l_out, dz0 / l_out
    u_new_x = ux * cos_a - uz * sin_a
    u_new_z = ux * sin_a + uz * cos_a

    saved_coords = {vt.uid: (vt.x, vt.z) for vt in room.vertices}
    room.orientation_sign = orient

    def _rollback() -> None:
        for vt in room.vertices:
            if vt.uid in saved_coords:
                vt.x, vt.z = saved_coords[vt.uid]

    # Случай 1: незамкнутый контур — жёсткий поворот всей последующей цепочки вершин вокруг v
    if not room.is_closed():
        downstream_uids: list[str] = []
        seen: set[str] = {vertex_uid}
        cur_u = w_out.end_vertex_uid
        while cur_u and cur_u not in seen:
            seen.add(cur_u)
            downstream_uids.append(cur_u)
            nxt_w = next((w for w in room.walls if w.start_vertex_uid == cur_u), None)
            cur_u = nxt_w.end_vertex_uid if nxt_w is not None else ""

        for du in downstream_uids:
            vt = vmap.get(du)
            if vt is None:
                continue
            rx = vt.x - v.x
            rz = vt.z - v.z
            vt.x = v.x + rx * cos_a - rz * sin_a
            vt.z = v.z + rx * sin_a + rz * cos_a

        for w in room.walls:
            if room.wall_length(w) < MIN_WALL_LENGTH_MM:
                _rollback()
                raise ValueError(
                    f"Длина стены «{w.name}» стала меньше {MIN_WALL_LENGTH_MM:g} мм."
                )
        return

    # Случай 2: замкнутый контур — пересекаем повёрнутый луч исходящей стены с линией следующей стены
    w_after = next((w for w in room.walls if w.start_vertex_uid == v_next.uid), None)
    moved_by_intersection = False
    if w_after is not None and w_after.end_vertex_uid != vertex_uid:
        v_after = vmap.get(w_after.end_vertex_uid)
        if v_after is not None:
            dax = v_next.x - v_after.x
            daz = v_next.z - v_after.z
            da_len = math.hypot(dax, daz)
            if da_len > 1e-6:
                det = u_new_z * dax - u_new_x * daz
                if abs(det) > 1e-4:
                    rx = v_after.x - v.x
                    rz = v_after.z - v.z
                    t = (rz * dax - rx * daz) / det
                    if MIN_WALL_LENGTH_MM <= t <= MAX_WALL_LENGTH_MM:
                        cand_x = v.x + t * u_new_x
                        cand_z = v.z + t * u_new_z
                        seg_after_len = math.hypot(cand_x - v_after.x, cand_z - v_after.z)
                        same_dir = (cand_x - v_after.x) * dax + (cand_z - v_after.z) * daz > 0.0
                        if MIN_WALL_LENGTH_MM <= seg_after_len <= MAX_WALL_LENGTH_MM and same_dir:
                            v_next.x = cand_x
                            v_next.z = cand_z
                            moved_by_intersection = True

    if not moved_by_intersection:
        v_next.x = v.x + u_new_x * l_out
        v_next.z = v.z + u_new_z * l_out

    for w in room.walls:
        if room.wall_length(w) < MIN_WALL_LENGTH_MM:
            _rollback()
            raise ValueError(
                f"Не удалось задать угол {angle:g}°: смежная стена «{w.name}» короче {MIN_WALL_LENGTH_MM:g} мм."
            )


def apply_split_wall(room: Any, wall_uid: str, ratio: float = 0.5) -> tuple[RoomVertex, RoomWall, RoomWall]:
    """Разбивает стену на два последовательных сегмента, добавляя новый узел."""
    idx = next((i for i, w in enumerate(room.walls) if w.uid == wall_uid), -1)
    if idx < 0:
        raise ValueError("Стена не найдена.")
    w = room.walls[idx]
    r = _bounded_float(ratio, "Точка разбиения", min_val=0.05, max_val=0.95)
    info = room.wall_geometry(w)
    split_s = info.length_mm * r
    if split_s < MIN_WALL_LENGTH_MM or (info.length_mm - split_s) < MIN_WALL_LENGTH_MM:
        raise ValueError("Стена слишком короткая для разбиения.")
    mx = info.start_xz[0] + (info.end_xz[0] - info.start_xz[0]) * r
    mz = info.start_xz[1] + (info.end_xz[1] - info.start_xz[1]) * r
    new_v = RoomVertex(x=mx, z=mz)

    start_v_idx = next(
        (i for i, v in enumerate(room.vertices) if v.uid == w.start_vertex_uid),
        len(room.vertices) - 1,
    )
    room.vertices.insert(start_v_idx + 1, new_v)

    w1 = RoomWall(
        start_vertex_uid=w.start_vertex_uid,
        end_vertex_uid=new_v.uid,
        name=w.name,
        thickness_mm=w.thickness_mm,
        height_mm=w.height_mm,
        visible=w.visible,
    )
    w2 = RoomWall(
        start_vertex_uid=new_v.uid,
        end_vertex_uid=w.end_vertex_uid,
        name=f"Стена {len(room.walls) + 1}",
        thickness_mm=w.thickness_mm,
        height_mm=w.height_mm,
        visible=w.visible,
    )
    for st in w.deviation_stations:
        if st.s_mm <= split_s:
            w1.deviation_stations.append(st.clone())
        else:
            w2.deviation_stations.append(
                WallDeviationStation(s_mm=st.s_mm - split_s, height_mm=st.height_mm, offset_mm=st.offset_mm)
            )
    for op in w.openings:
        if op.offset_s_mm + op.width_mm <= split_s:
            w1.openings.append(op.clone())
        elif op.offset_s_mm >= split_s:
            op2 = op.clone()
            op2.offset_s_mm -= split_s
            w2.openings.append(op2)

    room.walls[idx : idx + 1] = [w1, w2]
    return new_v, w1, w2


def apply_insert_niche_or_protrusion(
    room: Any,
    wall_uid: str,
    start_s_mm: float,
    width_mm: float,
    depth_mm: float,
) -> list[RoomWall]:
    """Врезает нишу (`depth_mm < 0`) или выступ (`depth_mm > 0`) в стену (5 связанных стен)."""
    idx = next((i for i, w in enumerate(room.walls) if w.uid == wall_uid), -1)
    if idx < 0:
        raise ValueError("Стена не найдена.")
    w = room.walls[idx]
    info = room.wall_geometry(w)
    s0 = _bounded_float(start_s_mm, "Отступ начала", min_val=MIN_WALL_LENGTH_MM)
    nw = _bounded_float(width_mm, "Ширина ниши/выступа", min_val=MIN_WALL_LENGTH_MM)
    nd = _finite_float(depth_mm, "Глубина ниши/выступа")
    if abs(nd) < MIN_WALL_LENGTH_MM:
        raise ValueError(f"Модуль глубины ниши/выступа должен быть не меньше {MIN_WALL_LENGTH_MM:g} мм.")
    if s0 + nw > info.length_mm - MIN_WALL_LENGTH_MM:
        raise ValueError("Ниша/выступ выходит за пределы длины стены (нужны отступы по краям >= 50 мм).")

    tx, tz = info.tangent_xz
    nx, nz = info.inward_normal_xz
    x0, z0 = info.start_xz

    p1 = RoomVertex(x=x0 + tx * s0, z=z0 + tz * s0)
    p2 = RoomVertex(x=p1.x + nx * nd, z=p1.z + nz * nd)
    p3 = RoomVertex(x=p2.x + tx * nw, z=p2.z + tz * nw)
    p4 = RoomVertex(x=x0 + tx * (s0 + nw), z=z0 + tz * (s0 + nw))

    start_v_idx = next(
        (i for i, v in enumerate(room.vertices) if v.uid == w.start_vertex_uid),
        len(room.vertices) - 1,
    )
    for offset_i, nv in enumerate((p1, p2, p3, p4), start=1):
        room.vertices.insert(start_v_idx + offset_i, nv)

    kind_lbl = "Выступ" if nd > 0 else "Ниша"
    base_num = len(room.walls)
    new_walls = [
        RoomWall(w.start_vertex_uid, p1.uid, name=w.name, thickness_mm=w.thickness_mm, height_mm=w.height_mm),
        RoomWall(p1.uid, p2.uid, name=f"{kind_lbl} (бок 1)", thickness_mm=w.thickness_mm, height_mm=w.height_mm),
        RoomWall(p2.uid, p3.uid, name=f"{kind_lbl} (задняя)", thickness_mm=w.thickness_mm, height_mm=w.height_mm),
        RoomWall(p3.uid, p4.uid, name=f"{kind_lbl} (бок 2)", thickness_mm=w.thickness_mm, height_mm=w.height_mm),
        RoomWall(p4.uid, w.end_vertex_uid, name=f"Стена {base_num + 4}", thickness_mm=w.thickness_mm, height_mm=w.height_mm),
    ]
    room.walls[idx : idx + 1] = new_walls
    return new_walls


def apply_delete_vertex(room: Any, vertex_uid: str) -> RoomWall:
    """Удаляет узел контура: для внутреннего угла объединяет смежные стены, для свободного края удаляет стену."""
    in_idx = next((i for i, w in enumerate(room.walls) if w.end_vertex_uid == vertex_uid), -1)
    out_idx = next((i for i, w in enumerate(room.walls) if w.start_vertex_uid == vertex_uid), -1)
    if in_idx < 0 and out_idx < 0:
        raise ValueError("Указанный узел не связан со стенами.")

    if in_idx < 0 or out_idx < 0:
        if len(room.walls) <= 1:
            raise ValueError("Невозможно удалить узел: должна остаться минимум 1 стена.")
        rem_idx = in_idx if in_idx >= 0 else out_idx
        room.delete_wall(room.walls[rem_idx].uid)
        return room.walls[0]

    if in_idx == out_idx:
        raise ValueError("Указанный узел не связан с двумя разными стенами.")
    if room.is_closed() and (len(room.vertices) <= 3 or len(room.walls) <= 3):
        raise ValueError(
            "Для замкнутого контура из 3 стен удалите отдельную стену («Удалить стену»), чтобы разомкнуть контур."
        )

    w_in = room.walls[in_idx]
    w_out = room.walls[out_idx]
    vmap = room.vertex_map()
    v_prev = vmap.get(w_in.start_vertex_uid)
    v_next = vmap.get(w_out.end_vertex_uid)
    if v_prev is None or v_next is None or v_prev.uid == v_next.uid:
        raise ValueError("Удаление узла приведёт к вырожденному контуру.")
    if math.hypot(v_next.x - v_prev.x, v_next.z - v_prev.z) < MIN_WALL_LENGTH_MM:
        raise ValueError("Результирующая стена после удаления узла короче допустимого минимума.")

    merged = RoomWall(
        start_vertex_uid=w_in.start_vertex_uid,
        end_vertex_uid=w_out.end_vertex_uid,
        name=w_in.name,
        thickness_mm=w_in.thickness_mm,
        height_mm=w_in.height_mm,
        visible=w_in.visible,
    )
    room.walls[in_idx] = merged
    room.walls.pop(out_idx)
    room.vertices = [v for v in room.vertices if v.uid != vertex_uid]
    return merged
