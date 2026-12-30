"""Планирование листов сборочного чертежа и автоматическая расстановка выносок позиций.

Слой ``domain/`` — чистая логика без Qt и OpenGL.
Поддерживает многоуровневую иерархию: Общая схема сборки → Блоки верхнего уровня → Подблоки.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from cad.drawing_projection import (
    DEFAULT_DRAWING_ANGLES,
    ProjectedDrawing2D,
    project_panels_2d,
)
from domain.spec_builder import build_parts_spec
from domain.spec_models import CatalogLookup, PartSpecRow, SpecOptions


@dataclass(frozen=True)
class Callout2D:
    """Одна выноска позиции на сборочном чертеже (в координатах проекции ``(u, v)``)."""

    label: str
    kind: str  # "part" | "subassembly"
    anchor_u: float
    anchor_v: float
    shelf_u: float
    shelf_v: float
    side: str  # "left" | "right" | "top" | "bottom"


@dataclass
class AssemblySheetItem:
    """Строка таблицы состава листа сборочного чертежа."""

    pos_num: str
    name: str
    qty: int
    length_mm: float
    width_mm: float
    material_name: str
    kind: str = "part"  # "part" | "subassembly"


@dataclass
class AssemblySheetPlan:
    """Готовый план одного листа сборочного PDF-чертежа."""

    sheet_id: str
    title: str
    subtitle: str
    sheet_code: str
    block_uid: str  # "" для общей схемы сборки
    is_overview: bool
    rot_x_deg: float
    rot_y_deg: float
    projection: ProjectedDrawing2D
    callouts: list[Callout2D] = field(default_factory=list)
    table_rows: list[AssemblySheetItem] = field(default_factory=list)


def _distribute_linear_positions(
    targets: list[tuple[float, int]],
    min_gap: float,
    lo_bound: float,
    hi_bound: float,
) -> dict[int, float]:
    """Разводит 1D-координаты полок выносок с минимальным зазором ``min_gap`` без наложений."""
    if not targets:
        return {}
    sorted_t = sorted(targets, key=lambda x: x[0])
    coords = [t[0] for t in sorted_t]
    n = len(coords)

    # Прямой проход: раздвигаем вверх/вправо
    for i in range(1, n):
        if coords[i] < coords[i - 1] + min_gap:
            coords[i] = coords[i - 1] + min_gap

    # Если вылезли за верхнюю границу — сдвигаем обратно, сохраняя зазор
    if coords[-1] > hi_bound:
        shift = coords[-1] - hi_bound
        coords = [c - shift for c in coords]
        for i in range(n - 2, -1, -1):
            if coords[i] > coords[i + 1] - min_gap:
                coords[i] = coords[i + 1] - min_gap

    # Если вылезли ниже нижней границы — центрируем по доступному диапазону
    if coords[0] < lo_bound:
        coords[0] = lo_bound
        for i in range(1, n):
            coords[i] = max(coords[i], coords[i - 1] + min_gap)

    return {sorted_t[i][1]: coords[i] for i in range(n)}


def layout_callouts_2d(
    raw_targets: list[tuple[str, str, float, float]],
    bounds_2d: tuple[float, float, float, float],
    *,
    margin_ratio: float = 0.14,
    min_gap_ratio: float = 0.065,
) -> list[Callout2D]:
    """Расставляет выноски ``(label, kind, anchor_u, anchor_v)`` по периметру без пересечений полок."""
    if not raw_targets:
        return []

    u_min, v_min, u_max, v_max = bounds_2d
    span_u = max(10.0, u_max - u_min)
    span_v = max(10.0, v_max - v_min)
    span = max(span_u, span_v)
    margin = max(25.0, span * margin_ratio)
    min_gap = max(14.0, span * min_gap_ratio)

    cu = 0.5 * (u_min + u_max)
    cv = 0.5 * (v_min + v_max)

    buckets: dict[str, list[tuple[int, str, str, float, float]]] = {
        "left": [],
        "right": [],
        "top": [],
        "bottom": [],
    }
    for idx, (label, kind, au, av) in enumerate(raw_targets):
        # Выбираем ближайшую сторону периметра в нормализованных координатах
        nu = (au - cu) / (0.5 * span_u)
        nv = (av - cv) / (0.5 * span_v)
        if abs(nu) >= abs(nv):
            side = "right" if nu >= 0.0 else "left"
        else:
            side = "top" if nv >= 0.0 else "bottom"
        buckets[side].append((idx, label, kind, au, av))

    result: list[Callout2D] = []

    for side in ("left", "right"):
        items = buckets[side]
        if not items:
            continue
        pos_map = _distribute_linear_positions(
            [(it[4], it[0]) for it in items],
            min_gap=min_gap,
            lo_bound=v_min - margin * 0.5,
            hi_bound=v_max + margin * 0.5,
        )
        shelf_u = (u_min - margin) if side == "left" else (u_max + margin)
        for idx, label, kind, au, av in items:
            result.append(Callout2D(label, kind, au, av, shelf_u, pos_map[idx], side))

    for side in ("top", "bottom"):
        items = buckets[side]
        if not items:
            continue
        pos_map = _distribute_linear_positions(
            [(it[3], it[0]) for it in items],
            min_gap=min_gap * 1.15,
            lo_bound=u_min - margin * 0.5,
            hi_bound=u_max + margin * 0.5,
        )
        shelf_v = (v_max + margin) if side == "top" else (v_min - margin)
        for idx, label, kind, au, av in items:
            result.append(Callout2D(label, kind, au, av, pos_map[idx], shelf_v, side))

    return result


def _collect_subtree_blocks(root_block: Any, children_map: dict[str, list[Any]]) -> list[Any]:
    """Возвращает блок и все его вложенные подблоки (в порядке обхода в глубину)."""
    out = [root_block]
    buid = str(getattr(root_block, "uid", "") or "")
    for ch in children_map.get(buid, ()):
        out.extend(_collect_subtree_blocks(ch, children_map))
    return out


def _panels_for_blocks(
    blocks: list[Any],
    *,
    only_visible: bool = False,
) -> list[tuple[Any, str]]:
    out: list[tuple[Any, str]] = []
    for blk in blocks:
        buid = str(getattr(blk, "uid", "") or "")
        for p in getattr(blk, "panels", None) or []:
            if only_visible and not bool(getattr(p, "visible", True)):
                continue
            out.append((p, buid))
    return out


def _group_anchor_center(
    panel_uids: list[str],
    proj: ProjectedDrawing2D,
) -> tuple[float, float] | None:
    pts = [proj.anchors[uid] for uid in panel_uids if uid in proj.anchors]
    if not pts:
        return None
    # Берём самую переднюю (максимальный depth) панель группы, чтобы выноска не указывала вглубь
    best = max(pts, key=lambda a: a.depth)
    return (best.u, best.v)


def _block_angles(block: Any, fallback: tuple[float, float]) -> tuple[float, float]:
    raw = getattr(block, "drawing_view_angles", None)
    if isinstance(raw, (tuple, list)) and len(raw) >= 2:
        return (float(raw[0]), float(raw[1]))
    return fallback


def build_assembly_sheet_plans(
    blocks: list[Any],
    *,
    project_name: str = "Изделие",
    order_number: str = "",
    catalog: Optional[CatalogLookup] = None,
    options: Optional[SpecOptions] = None,
    selected_block_uids: Optional[frozenset[str]] = None,
    include_overview: bool = True,
    default_angles: tuple[float, float] = DEFAULT_DRAWING_ANGLES,
    compute_hlr: bool = True,
) -> list[AssemblySheetPlan]:
    """Строит упорядоченный список листов сборочного чертежа для изделия."""
    opts = options or SpecOptions()
    active_blocks = [b for b in (blocks or []) if b is not None]
    if not active_blocks:
        return []

    by_uid: dict[str, Any] = {str(getattr(b, "uid", "") or ""): b for b in active_blocks}
    children_map: dict[str, list[Any]] = {}
    top_assemblies: list[Any] = []
    root_blocks: list[Any] = []

    for b in active_blocks:
        if bool(getattr(b, "is_root", False)):
            root_blocks.append(b)
            continue
        puid = str(getattr(b, "parent_uid", "") or "").strip()
        if puid and puid in by_uid and puid != str(getattr(b, "uid", "")):
            children_map.setdefault(puid, []).append(b)
        else:
            top_assemblies.append(b)

    sheets: list[AssemblySheetPlan] = []

    # 1. Общая схема сборки изделия
    if include_overview:
        overview_blocks = [
            b for b in active_blocks
            if selected_block_uids is None or str(getattr(b, "uid", "") or "") in selected_block_uids
        ]
        ov_panels = _panels_for_blocks(overview_blocks, only_visible=opts.only_visible_panels)
        if ov_panels:
            ov_angles = default_angles
            if root_blocks:
                ov_angles = _block_angles(root_blocks[0], default_angles)
            proj = project_panels_2d(
                ov_panels,
                rot_x_deg=ov_angles[0],
                rot_y_deg=ov_angles[1],
                compute_hlr=compute_hlr,
            )

            table_rows: list[AssemblySheetItem] = []
            callout_targets: list[tuple[str, str, float, float]] = []

            # Выноски на блоки верхнего уровня (подсборки)
            for idx, asm in enumerate(top_assemblies, start=1):
                asm_uid = str(getattr(asm, "uid", "") or "")
                if selected_block_uids is not None and asm_uid not in selected_block_uids:
                    continue
                subtree = _collect_subtree_blocks(asm, children_map)
                sub_panels = _panels_for_blocks(subtree, only_visible=opts.only_visible_panels)
                if not sub_panels:
                    continue
                pos = str(getattr(asm, "pos_num", "") or f"СБ{idx}")
                anchor = _group_anchor_center(
                    [str(getattr(p, "uid", "") or "") for p, _ in sub_panels], proj
                )
                if anchor is not None:
                    callout_targets.append((pos, "subassembly", anchor[0], anchor[1]))
                table_rows.append(
                    AssemblySheetItem(
                        pos_num=pos,
                        name=str(getattr(asm, "name", "") or f"Блок {idx}"),
                        qty=1,
                        length_mm=0.0,
                        width_mm=0.0,
                        material_name="Сборочная единица",
                        kind="subassembly",
                    )
                )

            # Выноски на свободные детали из корневого контейнера
            if root_blocks:
                root_uids = frozenset(str(getattr(rb, "uid", "") or "") for rb in root_blocks)
                free_rows, _ = build_parts_spec(
                    root_blocks,
                    catalog=catalog,
                    options=opts,
                    selected_block_uids=root_uids if selected_block_uids is None else (root_uids & selected_block_uids),
                    product_name=project_name,
                )
                _append_part_callouts_and_rows(free_rows, proj, callout_targets, table_rows)

            callouts = layout_callouts_2d(callout_targets, proj.bounds_2d)
            sheets.append(
                AssemblySheetPlan(
                    sheet_id="overview",
                    title=f"Схема сборки — {project_name}",
                    subtitle=f"Заказ {order_number}" if order_number else project_name,
                    sheet_code="СБ",
                    block_uid=str(getattr(root_blocks[0], "uid", "") or "") if root_blocks else "",
                    is_overview=True,
                    rot_x_deg=ov_angles[0],
                    rot_y_deg=ov_angles[1],
                    projection=proj,
                    callouts=callouts,
                    table_rows=table_rows,
                )
            )

    # 2. Рекурсивные листы на блоки и вложенные подблоки
    def _emit_block_sheets(blk: Any, fallback_code: str) -> None:
        buid = str(getattr(blk, "uid", "") or "")
        if selected_block_uids is not None and buid not in selected_block_uids:
            return
        if not bool(getattr(blk, "is_assembly", True)):
            return

        subtree = _collect_subtree_blocks(blk, children_map)
        blk_panels = _panels_for_blocks(subtree, only_visible=opts.only_visible_panels)
        if not blk_panels:
            return

        angles = _block_angles(blk, default_angles)
        proj = project_panels_2d(
            blk_panels,
            rot_x_deg=angles[0],
            rot_y_deg=angles[1],
            compute_hlr=compute_hlr,
        )

        table_rows: list[AssemblySheetItem] = []
        callout_targets: list[tuple[str, str, float, float]] = []

        # Собственные детали блока
        own_rows, _ = build_parts_spec(
            [blk],
            catalog=catalog,
            options=opts,
            product_name=project_name,
        )
        _append_part_callouts_and_rows(own_rows, proj, callout_targets, table_rows)

        # Прямые подблоки (выделяются цветом подсборки)
        direct_children = children_map.get(buid, [])
        for c_idx, child in enumerate(direct_children, start=1):
            c_uid = str(getattr(child, "uid", "") or "")
            if selected_block_uids is not None and c_uid not in selected_block_uids:
                continue
            c_subtree = _collect_subtree_blocks(child, children_map)
            c_panels = _panels_for_blocks(c_subtree, only_visible=opts.only_visible_panels)
            if not c_panels:
                continue
            c_pos = str(getattr(child, "pos_num", "") or f"{fallback_code}.{c_idx:02d}")
            anchor = _group_anchor_center(
                [str(getattr(p, "uid", "") or "") for p, _ in c_panels], proj
            )
            if anchor is not None:
                callout_targets.append((c_pos, "subassembly", anchor[0], anchor[1]))
            table_rows.append(
                AssemblySheetItem(
                    pos_num=c_pos,
                    name=str(getattr(child, "name", "") or f"Подсборка {c_idx}"),
                    qty=1,
                    length_mm=0.0,
                    width_mm=0.0,
                    material_name="Подсборка",
                    kind="subassembly",
                )
            )

        pos_code = str(getattr(blk, "pos_num", "") or fallback_code)
        bname = str(getattr(blk, "name", "") or f"Блок {pos_code}")
        callouts = layout_callouts_2d(callout_targets, proj.bounds_2d)
        sheets.append(
            AssemblySheetPlan(
                sheet_id=f"block:{buid}",
                title=f"Сборочный чертёж — {bname}",
                subtitle=project_name,
                sheet_code=pos_code,
                block_uid=buid,
                is_overview=False,
                rot_x_deg=angles[0],
                rot_y_deg=angles[1],
                projection=proj,
                callouts=callouts,
                table_rows=table_rows,
            )
        )

        # Отдельные листы для вложенных подблоков
        for c_idx, child in enumerate(direct_children, start=1):
            _emit_block_sheets(child, f"{pos_code}.{c_idx:02d}")

    for idx, asm in enumerate(top_assemblies, start=1):
        _emit_block_sheets(asm, str(idx))

    return sheets


def _append_part_callouts_and_rows(
    part_rows: list[PartSpecRow],
    proj: ProjectedDrawing2D,
    callout_targets: list[tuple[str, str, float, float]],
    table_rows: list[AssemblySheetItem],
) -> None:
    for row in part_rows:
        short_pos = row.pos_num.split(",")[0].strip() if "," in row.pos_num else row.pos_num
        anchor = _group_anchor_center(list(row.panel_uids), proj)
        if anchor is not None:
            callout_targets.append((short_pos, "part", anchor[0], anchor[1]))
        table_rows.append(
            AssemblySheetItem(
                pos_num=short_pos,
                name=row.name,
                qty=row.qty,
                length_mm=row.length_mm,
                width_mm=row.width_mm,
                material_name=row.material_name,
                kind="part",
            )
        )
