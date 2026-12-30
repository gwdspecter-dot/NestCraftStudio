"""Расчёт сводной спецификации материалов, кромок и крепежа.

Слой ``domain/`` — без Qt, OpenGL и ФС.
Подсчёт крепежа использует единые функции ``domain.joint.get_joint_fastener_items``
и ``domain.joint.get_single_fastener_info``, чтобы 100% совпадать с деревом модели.
"""

from __future__ import annotations

import math
from typing import Any, Optional

from domain.joint import (
    get_joint_fastener_items,
    get_single_fastener_info,
    is_single_joint_record,
)
from domain.spec_builder import build_parts_spec, group_parts_by_material
from domain.spec_models import (
    CatalogLookup,
    EdgeSummaryRow,
    FastenerSummaryRow,
    MaterialSummaryRow,
    PartSpecRow,
    ProductSpecInput,
    ProductSpecResult,
    ProjectSpecBundle,
    SpecOptions,
)


def _edge_side_length_mm(row: PartSpecRow, side: str) -> float:
    """Длина стороны кромления (мм): top/bottom идут вдоль длины, left/right вдоль ширины."""
    if side in ("top", "bottom"):
        return float(row.length_mm)
    return float(row.width_mm)


def summarize_materials(
    part_rows: list[PartSpecRow],
    *,
    catalog: Optional[CatalogLookup] = None,
    options: Optional[SpecOptions] = None,
) -> list[MaterialSummaryRow]:
    """Считает расход листовых материалов (м² / листы, запас, стоимость)."""
    opts = options or SpecOptions()
    reserve_factor = 1.0 + max(0.0, float(opts.sheet_reserve_pct)) / 100.0
    sheet_area_m2 = max(
        0.01,
        (float(opts.default_sheet_width_mm) * float(opts.default_sheet_height_mm)) / 1_000_000.0,
    )

    acc: dict[tuple[str, float], dict[str, Any]] = {}
    for row in part_rows:
        key = (row.material_id, round(row.thickness_mm, 2))
        area_m2 = (float(row.length_mm) * float(row.width_mm) * int(row.qty)) / 1_000_000.0
        entry = acc.get(key)
        if entry is None:
            acc[key] = {
                "material_id": row.material_id,
                "name": row.material_name,
                "sku": row.material_sku,
                "thickness_mm": row.thickness_mm,
                "net_area_m2": area_m2,
                "missing": row.missing_material,
            }
        else:
            entry["net_area_m2"] += area_m2

    result: list[MaterialSummaryRow] = []
    for entry in sorted(acc.values(), key=lambda e: (str(e["name"]).lower(), float(e["thickness_mm"]))):
        mid = str(entry["material_id"])
        mat = catalog.get_material(mid) if (catalog is not None and not entry["missing"]) else None
        price_m2 = float(getattr(mat, "price_per_m2", 0.0) or 0.0) if mat is not None else 0.0
        currency = str(getattr(mat, "currency", "RUB") or "RUB") if mat is not None else "RUB"
        sku = str(getattr(mat, "sku", "") or entry["sku"]) if mat is not None else str(entry["sku"])
        missing = bool(entry["missing"] or (catalog is not None and mat is None))

        net_area = round(float(entry["net_area_m2"]), 4)
        gross_area = round(net_area * reserve_factor, 4)
        sheets_qty = max(1, int(math.ceil(gross_area / sheet_area_m2))) if gross_area > 0 else 0

        if opts.round_sheets:
            unit = "лист"
            qty = float(sheets_qty)
            unit_price = round(price_m2 * sheet_area_m2, 2)
        else:
            unit = "м²"
            qty = round(gross_area, 3)
            unit_price = round(price_m2, 2)

        total = round(qty * unit_price, 2)
        item_key = f"mat:{mid}:{round(float(entry['thickness_mm']), 2)}"
        result.append(
            MaterialSummaryRow(
                item_key=item_key,
                material_id=mid,
                sku=sku,
                name=str(entry["name"]),
                thickness_mm=float(entry["thickness_mm"]),
                net_area_m2=net_area,
                reserve_factor=reserve_factor,
                gross_area_m2=gross_area,
                sheet_area_m2=round(sheet_area_m2, 4),
                sheets_qty=sheets_qty,
                use_sheets=opts.round_sheets,
                unit=unit,
                qty=qty,
                price=unit_price,
                total=total,
                currency=currency,
                missing_in_catalog=missing,
                zero_price=(unit_price <= 0.0),
                included=(item_key not in opts.excluded_item_keys),
            )
        )
    return result


def summarize_edges(
    part_rows: list[PartSpecRow],
    *,
    catalog: Optional[CatalogLookup] = None,
    options: Optional[SpecOptions] = None,
) -> list[EdgeSummaryRow]:
    """Считает расход кромочных материалов (пог. м + запас + стоимость)."""
    opts = options or SpecOptions()
    reserve_factor = 1.0 + max(0.0, float(opts.edge_reserve_pct)) / 100.0

    acc: dict[str, dict[str, Any]] = {}
    for row in part_rows:
        for side, info in (row.edges or {}).items():
            if not info.edge_id:
                continue
            length_m = (_edge_side_length_mm(row, side) * int(row.qty)) / 1000.0
            entry = acc.get(info.edge_id)
            if entry is None:
                acc[info.edge_id] = {
                    "edge_id": info.edge_id,
                    "name": info.name,
                    "sku": info.sku,
                    "thickness_mm": info.thickness_mm,
                    "width_mm": info.width_mm,
                    "net_length_m": length_m,
                    "missing": info.missing,
                }
            else:
                entry["net_length_m"] += length_m

    result: list[EdgeSummaryRow] = []
    for entry in sorted(acc.values(), key=lambda e: str(e["name"]).lower()):
        eid = str(entry["edge_id"])
        eb = catalog.get_edge(eid) if (catalog is not None and not entry["missing"]) else None
        price_m = float(getattr(eb, "price_per_m", 0.0) or 0.0) if eb is not None else 0.0
        currency = str(getattr(eb, "currency", "RUB") or "RUB") if eb is not None else "RUB"
        sku = str(getattr(eb, "sku", "") or entry["sku"]) if eb is not None else str(entry["sku"])
        name = str(getattr(eb, "display_name", "") or entry["name"]) if eb is not None else str(entry["name"])
        missing = bool(entry["missing"] or (catalog is not None and eb is None))

        net_len = round(float(entry["net_length_m"]), 3)
        gross_len = round(net_len * reserve_factor, 2)
        total = round(gross_len * price_m, 2)
        item_key = f"edge:{eid}"
        result.append(
            EdgeSummaryRow(
                item_key=item_key,
                edge_id=eid,
                sku=sku,
                name=name,
                thickness_mm=float(entry["thickness_mm"]),
                width_mm=float(entry["width_mm"]),
                net_length_m=net_len,
                reserve_factor=reserve_factor,
                gross_length_m=gross_len,
                unit="пог. м",
                qty=gross_len,
                price=round(price_m, 2),
                total=total,
                currency=currency,
                missing_in_catalog=missing,
                zero_price=(price_m <= 0.0),
                included=(item_key not in opts.excluded_item_keys),
            )
        )
    return result


def summarize_fasteners(
    blocks: list[Any],
    *,
    catalog: Optional[CatalogLookup] = None,
    options: Optional[SpecOptions] = None,
    selected_block_uids: Optional[frozenset[str]] = None,
) -> list[FastenerSummaryRow]:
    """Считает расход крепежа и фурнитуры по всем стыкам и одиночному крепежу."""
    opts = options or SpecOptions()
    acc: dict[str, dict[str, Any]] = {}
    seen_joint_uids: set[str] = set()

    for blk in blocks or []:
        if blk is None:
            continue
        b_uid = str(getattr(blk, "uid", "") or "")
        if selected_block_uids is not None and b_uid not in selected_block_uids:
            continue
        for jr in getattr(blk, "joints", None) or []:
            juid = str(getattr(jr, "uid", "") or "")
            if juid and juid in seen_joint_uids:
                continue
            if juid:
                seen_joint_uids.add(juid)

            if is_single_joint_record(jr):
                info = get_single_fastener_info(jr, blocks)
                fid = str(getattr(jr, "fastener_id", "") or info.get("article") or info.get("name") or "fastener")
                name = str(info.get("name") or fid)
                sku = str(info.get("article") or "")
                _add_fastener_count(acc, fid, name, sku, 1)
            else:
                items = get_joint_fastener_items(jr, blocks)
                for item in items:
                    fid = str(item.get("fastener_id") or getattr(jr, "fastener_id", "") or "fastener")
                    raw_name = str(item.get("name") or fid)
                    # Убираем порядковый суффикс « #1», « #2» из названия экземпляра
                    clean_name = raw_name.rsplit(" #", 1)[0].strip() if " #" in raw_name else raw_name
                    sku = str(item.get("article") or "")
                    _add_fastener_count(acc, fid, clean_name, sku, 1)

    result: list[FastenerSummaryRow] = []
    for entry in sorted(acc.values(), key=lambda e: str(e["name"]).lower()):
        fid = str(entry["fastener_id"])
        fst = catalog.get_fastener(fid) if catalog is not None else None
        price = float(getattr(fst, "price", 0.0) or 0.0) if fst is not None else 0.0
        currency = str(getattr(fst, "currency", "RUB") or "RUB") if fst is not None else "RUB"
        pack_qty = max(1, int(getattr(fst, "pack_qty", 1) or 1)) if fst is not None else 1
        sku = str(getattr(fst, "sku", "") or entry["sku"]) if fst is not None else str(entry["sku"])
        name = str(getattr(fst, "display_name", "") or entry["name"]) if fst is not None else str(entry["name"])
        missing = bool(catalog is not None and fst is None)

        net_qty = int(entry["qty"])
        packs_qty = max(1, int(math.ceil(net_qty / pack_qty))) if net_qty > 0 else 0
        if opts.round_fastener_packs and pack_qty > 1:
            unit = f"уп. ({pack_qty} шт)"
            qty = float(packs_qty)
            unit_price = round(price * pack_qty, 2)
        else:
            unit = "шт"
            qty = float(net_qty)
            unit_price = round(price, 2)

        total = round(qty * unit_price, 2)
        item_key = f"fst:{fid}"
        result.append(
            FastenerSummaryRow(
                item_key=item_key,
                fastener_id=fid,
                sku=sku,
                name=name,
                net_qty=net_qty,
                pack_qty=pack_qty,
                packs_qty=packs_qty,
                use_packs=(opts.round_fastener_packs and pack_qty > 1),
                unit=unit,
                qty=qty,
                price=unit_price,
                total=total,
                currency=currency,
                missing_in_catalog=missing,
                zero_price=(unit_price <= 0.0),
                included=(item_key not in opts.excluded_item_keys),
            )
        )
    return result


def _add_fastener_count(acc: dict[str, dict[str, Any]], fid: str, name: str, sku: str, count: int) -> None:
    entry = acc.get(fid)
    if entry is None:
        acc[fid] = {"fastener_id": fid, "name": name, "sku": sku, "qty": count}
    else:
        entry["qty"] += count


def build_project_spec_bundle(
    products_input: list[ProductSpecInput],
    *,
    catalog: Optional[CatalogLookup] = None,
    options: Optional[SpecOptions] = None,
) -> ProjectSpecBundle:
    """Формирует полный пакет спецификаций по одному или нескольким изделиям."""
    opts = options or SpecOptions()
    multi = len(products_input) > 1
    product_results: list[ProductSpecResult] = []
    all_parts: list[PartSpecRow] = []
    all_blocks_for_fasteners: list[tuple[list[Any], Optional[frozenset[str]]]] = []

    for idx, inp in enumerate(products_input, start=1):
        prefix = inp.product_prefix or (f"И{idx}" if multi else "")
        rows, groups = build_parts_spec(
            inp.blocks,
            catalog=catalog,
            options=opts,
            selected_block_uids=inp.selected_block_uids,
            product_name=inp.project_name,
            product_prefix=prefix,
        )
        mats = summarize_materials(rows, catalog=catalog, options=opts)
        edges = summarize_edges(rows, catalog=catalog, options=opts)
        fsts = summarize_fasteners(
            inp.blocks,
            catalog=catalog,
            options=opts,
            selected_block_uids=inp.selected_block_uids,
        )
        product_results.append(
            ProductSpecResult(
                project_name=inp.project_name,
                order_number=inp.order_number,
                product_prefix=prefix,
                part_rows=rows,
                part_groups=groups,
                materials=mats,
                edges=edges,
                fasteners=fsts,
            )
        )
        all_parts.extend(rows)
        all_blocks_for_fasteners.append((inp.blocks, inp.selected_block_uids))

    # Агрегируем сводные таблицы по всем изделиям
    all_groups = group_parts_by_material(all_parts)
    all_mats = summarize_materials(all_parts, catalog=catalog, options=opts)
    all_edges = summarize_edges(all_parts, catalog=catalog, options=opts)

    if len(product_results) == 1:
        all_fasteners = list(product_results[0].fasteners)
    else:
        combined_blocks: list[Any] = []
        for blks, sel in all_blocks_for_fasteners:
            if sel is None:
                combined_blocks.extend(blks or [])
            else:
                combined_blocks.extend(b for b in (blks or []) if str(getattr(b, "uid", "") or "") in sel)
        all_fasteners = summarize_fasteners(
            combined_blocks,
            catalog=catalog,
            options=opts,
            selected_block_uids=None,
        )

    first = products_input[0] if products_input else None
    bundle_name = first.project_name if first is not None else "Проект"
    if multi:
        bundle_name = f"{bundle_name} (+{len(products_input) - 1})"
    bundle_order = first.order_number if first is not None else ""

    return ProjectSpecBundle(
        project_name=bundle_name,
        order_number=bundle_order,
        options=opts,
        products=product_results,
        all_part_rows=all_parts,
        all_part_groups=all_groups,
        all_materials=all_mats,
        all_edges=all_edges,
        all_fasteners=all_fasteners,
    )
