"""Построение деталировки (спецификации деталей) и классификация обработок панелей.

Слой ``domain/`` — чистая логика без Qt, OpenGL и ФС.
Пильные размеры всегда берутся из ``Panel.get_saw_dimensions()`` (единый источник правды).
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from domain.spec_models import (
    CatalogLookup,
    EdgeSideInfo,
    MaterialSpecGroup,
    OperationFlags,
    PartSpecRow,
    SpecOptions,
)
from models.panel_core import panel_length_width_axes, parse_hole_axis
from models.panel_modifiers import normalize_modifiers_list

_log = logging.getLogger("nestcraft.spec_builder")

_EDGE_SIDES: tuple[str, ...] = ("top", "bottom", "left", "right")
_THROUGH_HOLE_EPS_MM: float = 0.5
_AXIS_NAMES: tuple[str, str, str] = ("X", "Y", "Z")


def _panel_thickness_axis(panel: Any) -> int:
    """Возвращает индекс оси толщины (0=X, 1=Y, 2=Z) для панели."""
    tax = getattr(panel, "thickness_axis", None)
    if tax is not None:
        return int(tax) % 3
    dims = (float(panel.width), float(panel.height), float(panel.depth))
    return int(min(range(3), key=lambda i: dims[i]))


def _panel_plane_dimensions(panel: Any) -> tuple[float, float, float, float, float]:
    """Возвращает ``(length_mm, width_mm, thickness_mm, saw_length_mm, saw_width_mm)``."""
    dims = {"X": float(panel.width), "Y": float(panel.height), "Z": float(panel.depth)}
    tax = _panel_thickness_axis(panel)
    l_axis, w_axis = panel_length_width_axes(panel.width, panel.height, panel.depth, tax)
    t_axis = _AXIS_NAMES[tax]

    sx, sy, sz = panel.get_saw_dimensions()
    saw_map = {"X": float(sx), "Y": float(sy), "Z": float(sz)}
    return (
        round(dims[l_axis], 2),
        round(dims[w_axis], 2),
        round(dims[t_axis], 2),
        round(saw_map[l_axis], 2),
        round(saw_map[w_axis], 2),
    )


def classify_panel_operations(
    panel: Any,
    *,
    small_part_threshold_mm: float = 70.0,
) -> OperationFlags:
    """Определяет флаги технологических операций панели по её отверстиям, пазам и модификаторам."""
    tax = _panel_thickness_axis(panel)
    t_axis_name = _AXIS_NAMES[tax]
    dims = (float(panel.width), float(panel.height), float(panel.depth))
    thickness = dims[tax]

    drill_face_a = False
    drill_face_b = False
    drill_edge = False

    for hole in getattr(panel, "holes", None) or ():
        if not hole or len(hole) < 6:
            continue
        hx, hy, hz = float(hole[0]), float(hole[1]), float(hole[2])
        depth = abs(float(hole[4]))
        axis, sign = parse_hole_axis(hole[5])
        if axis == t_axis_name:
            if depth >= thickness - _THROUGH_HOLE_EPS_MM:
                drill_face_a = True
            else:
                coord = (hx, hy, hz)[tax]
                # Вход со стороны +T (coord ближе к thickness, сверление внутрь sign < 0) → пласть А,
                # вход со стороны 0 (coord ближе к 0, сверление внутрь sign > 0) → пласть Б.
                if coord >= 0.5 * thickness or (abs(coord - 0.5 * thickness) < 1e-3 and sign <= 0):
                    drill_face_a = True
                else:
                    drill_face_b = True
        else:
            drill_edge = True

    has_groove = bool(getattr(panel, "grooves", None))
    has_contour = False
    for mod in normalize_modifiers_list(getattr(panel, "modifiers", None) or ()):
        if not getattr(mod, "enabled", True):
            continue
        if mod.kind == "groove":
            has_groove = True
        else:
            has_contour = True

    l_axis, w_axis = panel_length_width_axes(panel.width, panel.height, panel.depth, tax)
    dims_map = {"X": dims[0], "Y": dims[1], "Z": dims[2]}
    min_plane_dim = min(dims_map[l_axis], dims_map[w_axis])
    is_small = small_part_threshold_mm > 0.0 and min_plane_dim <= small_part_threshold_mm + 1e-6

    return OperationFlags(
        drill_face_a=drill_face_a,
        drill_face_b=drill_face_b,
        drill_edge=drill_edge,
        has_groove=has_groove,
        has_contour=has_contour,
        is_small_part=is_small,
    )


def resolve_panel_edges(
    panel: Any,
    catalog: Optional[CatalogLookup] = None,
) -> dict[str, EdgeSideInfo]:
    """Собирает метаданные кромок панели по четырём сторонам."""
    raw_edges = getattr(panel, "edges", None) or {}
    missing_edges = getattr(panel, "missing_edges", None) or {}
    result: dict[str, EdgeSideInfo] = {}

    for side in _EDGE_SIDES:
        eid = str(raw_edges.get(side) or "").strip()
        if not eid:
            miss_id = str(missing_edges.get(side) or "").strip()
            if miss_id:
                result[side] = EdgeSideInfo(edge_id=miss_id, name=f"[Нет в каталоге: {miss_id}]", missing=True)
            else:
                result[side] = EdgeSideInfo()
            continue

        eb = catalog.get_edge(eid) if catalog is not None else None
        if eb is not None:
            result[side] = EdgeSideInfo(
                edge_id=eid,
                name=str(getattr(eb, "name", "") or eid),
                sku=str(getattr(eb, "sku", "") or ""),
                thickness_mm=float(getattr(eb, "thickness_mm", 0.0) or 0.0),
                width_mm=float(getattr(eb, "width_mm", 0.0) or 0.0),
                missing=False,
            )
        else:
            t_fallback = float(panel.get_edge_thickness(side)) if hasattr(panel, "get_edge_thickness") else 0.0
            result[side] = EdgeSideInfo(
                edge_id=eid,
                name=eid,
                thickness_mm=t_fallback,
                missing=bool(catalog is not None),
            )
    return result


def _canonical_holes_signature(panel: Any) -> tuple[tuple[float, float, float, float, float, str], ...]:
    """Канонический отпечаток всех отверстий детали (для группировки полностью идентичных деталей)."""
    sigs: list[tuple[float, float, float, float, float, str]] = []
    for h in getattr(panel, "holes", None) or ():
        if not h or len(h) < 6:
            continue
        axis, sign = parse_hole_axis(h[5])
        sigs.append(
            (
                round(float(h[0]), 2),
                round(float(h[1]), 2),
                round(float(h[2]), 2),
                round(float(h[3]), 2),
                round(float(h[4]), 2),
                f"{'-' if sign < 0 else '+'}{axis}",
            )
        )
    sigs.sort()
    return tuple(sigs)


def _canonical_modifiers_signature(panel: Any) -> tuple[tuple[Any, ...], ...]:
    """Канонический отпечаток пазов и параметрических обработок панели."""
    sigs: list[tuple[Any, ...]] = []
    for g in getattr(panel, "grooves", None) or ():
        if g and len(g) >= 6:
            sigs.append(("raw_groove", *(round(float(v), 2) for v in g[:6])))
    for mod in normalize_modifiers_list(getattr(panel, "modifiers", None) or ()):
        if not getattr(mod, "enabled", True):
            continue
        d = mod.to_dict()
        d.pop("uid", None)
        sigs.append(("mod", mod.kind, tuple(sorted((str(k), str(v)) for k, v in d.items()))))
    sigs.sort()
    return tuple(sigs)


def _identical_part_key(row: PartSpecRow, panel: Any) -> tuple[Any, ...]:
    """Ключ группировки полностью идентичных деталей."""
    edge_key = tuple(
        (side, row.edges[side].edge_id, round(row.edges[side].thickness_mm, 2))
        for side in _EDGE_SIDES
    )
    return (
        row.material_id,
        row.material_name,
        round(row.thickness_mm, 2),
        round(row.length_mm, 1),
        round(row.width_mm, 1),
        round(row.saw_length_mm, 1),
        round(row.saw_width_mm, 1),
        row.texture_direction,
        edge_key,
        _canonical_holes_signature(panel),
        _canonical_modifiers_signature(panel),
    )


def _resolve_material_meta(
    panel: Any,
    catalog: Optional[CatalogLookup],
) -> tuple[str, str, str, bool]:
    """Возвращает ``(material_id, material_name, material_sku, missing_material)``."""
    miss_id = str(getattr(panel, "missing_material_id", "") or "").strip()
    if miss_id:
        return miss_id, f"[Нет в каталоге: {miss_id}]", "", True

    mid = str(getattr(panel, "material_id", "") or "").strip()
    mat = catalog.get_material(mid) if (catalog is not None and mid) else None
    if mat is not None:
        disp = str(getattr(mat, "display_name", "") or getattr(mat, "name", "") or mid)
        sku = str(getattr(mat, "sku", "") or "")
        return mid, disp, sku, False

    fallback_name = str(getattr(panel, "material", "") or "").strip() or mid or "Без материала"
    missing = bool(catalog is not None and mid)
    return mid or fallback_name, fallback_name, "", missing


def build_parts_spec(
    blocks: list[Any],
    *,
    catalog: Optional[CatalogLookup] = None,
    options: Optional[SpecOptions] = None,
    selected_block_uids: Optional[frozenset[str]] = None,
    product_name: str = "",
    product_prefix: str = "",
) -> tuple[list[PartSpecRow], list[MaterialSpecGroup]]:
    """Строит деталировку и группировку по материалам для списка блоков изделия."""
    opts = options or SpecOptions()
    raw_rows: list[tuple[PartSpecRow, Any]] = []

    auto_idx = 1
    for blk in blocks or []:
        if blk is None:
            continue
        b_uid = str(getattr(blk, "uid", "") or "")
        if selected_block_uids is not None and b_uid not in selected_block_uids:
            continue
        b_name = str(getattr(blk, "name", "") or "")
        for panel in getattr(blk, "panels", None) or []:
            if opts.only_visible_panels and not bool(getattr(panel, "visible", True)):
                continue
            length_mm, width_mm, thickness_mm, saw_l, saw_w = _panel_plane_dimensions(panel)
            mid, mname, msku, m_missing = _resolve_material_meta(panel, catalog)
            edges = resolve_panel_edges(panel, catalog)
            ops = classify_panel_operations(
                panel,
                small_part_threshold_mm=opts.small_part_threshold_mm,
            )
            raw_pos = str(getattr(panel, "pos_num", "") or "").strip()
            if not raw_pos:
                raw_pos = str(auto_idx)
            auto_idx += 1
            pos_str = f"{product_prefix}-{raw_pos}" if product_prefix else raw_pos

            row = PartSpecRow(
                pos_num=pos_str,
                name=str(getattr(panel, "name", "") or "Деталь"),
                block_uid=b_uid,
                block_name=b_name,
                product_name=product_name,
                material_id=mid,
                material_name=mname,
                material_sku=msku,
                thickness_mm=thickness_mm,
                qty=1,
                length_mm=length_mm,
                width_mm=width_mm,
                saw_length_mm=saw_l,
                saw_width_mm=saw_w,
                edges=edges,
                texture_direction=str(getattr(panel, "texture_direction", "auto") or "auto"),
                operations=ops,
                panel_uids=(str(getattr(panel, "uid", "") or ""),),
                missing_material=m_missing,
            )
            raw_rows.append((row, panel))

    if opts.group_identical_parts:
        grouped: dict[tuple[Any, ...], PartSpecRow] = {}
        order: list[tuple[Any, ...]] = []
        for row, panel in raw_rows:
            key = _identical_part_key(row, panel)
            existing = grouped.get(key)
            if existing is None:
                grouped[key] = row
                order.append(key)
            else:
                existing.qty += 1
                existing.panel_uids = existing.panel_uids + row.panel_uids
                if row.pos_num and row.pos_num not in existing.pos_num.split(", "):
                    existing.pos_num = f"{existing.pos_num}, {row.pos_num}"
        final_rows = [grouped[k] for k in order]
    else:
        final_rows = [r for r, _p in raw_rows]

    groups = group_parts_by_material(final_rows)
    return final_rows, groups


def group_parts_by_material(rows: list[PartSpecRow]) -> list[MaterialSpecGroup]:
    """Разбивает строки деталировки по листовым материалам с сортировкой по имени и размерам."""
    by_mat: dict[tuple[str, float], MaterialSpecGroup] = {}
    for row in rows:
        key = (row.material_id, round(row.thickness_mm, 2))
        grp = by_mat.get(key)
        if grp is None:
            grp = MaterialSpecGroup(
                material_id=row.material_id,
                material_name=row.material_name,
                material_sku=row.material_sku,
                thickness_mm=row.thickness_mm,
                missing_material=row.missing_material,
            )
            by_mat[key] = grp
        grp.rows.append(row)

    groups = sorted(by_mat.values(), key=lambda g: (g.material_name.lower(), g.thickness_mm))
    for grp in groups:
        grp.rows.sort(key=lambda r: (-r.length_mm, -r.width_mm, r.name.lower(), r.pos_num))
    return groups
