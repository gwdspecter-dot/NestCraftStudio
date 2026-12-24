"""Поиск стыка двух панелей, расчёт присадки и применение записей JointRecord к сцене."""

from __future__ import annotations

import logging
from typing import Any
import numpy as np

from domain.joint_drilling import (
    _avoid_grooves,
    _hole_dims_for_fastener,
    _place_hole_along_axis,
    build_fastener_preview_cylinders,
    make_joint_eccentric_cam_hole,
    make_joint_holes,
    world_to_local_hole,
)
from domain.joint_geom import (
    DEFAULT_SINGLE_EDGE_MARGIN_MM,
    FASTENER_PRESET_ORDER,
    FASTENER_PRESETS,
    HingeFrame,
    JOINT_SCHEME_PRESET_ID,
    Joint,
    SINGLE_FASTENER_PRESET_ID,
    _cross3,
    _enrich_presets_from_catalog,
    _find_joint_obb,
    _hole_local_to_world_cylinder,
    _obb_interval,
    _orient_unit_positive,
    _overlap_1d,
    _panel_local_drill_axis,
    _panel_obb_arrays,
    _panel_thickness,
    _panel_thin_axis_index,
    _world_drill_to_local_face,
    clamp_joint_point,
    find_joint,
    get_fastener_preset,
    is_face_drilling,
    joint_array_points,
    project_point_on_joint_axis,
    project_ray_on_joint_axis,
    resolve_fastener,
    single_joint_edge_margin,
)
from domain.joint_corner_bracket import (
    build_corner_bracket_preview_cylinders,
    corner_bracket_is_asymmetric,
    make_corner_bracket_holes,
    next_corner_bracket_orientation,
)
from domain.joint_double_minifix import (
    build_double_minifix_preview_cylinders,
    find_double_minifix_joint,
    make_double_minifix_holes,
    resolve_double_minifix_dimensions,
)
from domain.joint_hinge import (
    _make_blind_face_hole,
    _name_score_body,
    _name_score_facade,
    build_hinge_preview_cylinders,
    capture_hinge_assoc,
    check_hinge_assoc_drift,
    find_hinge_joint,
    make_hinge_holes,
)
from domain.hole_utils import (
    _contains_hole,
    extract_manual_holes,
    hole_geometry,
    hole_joint_uid,
    holes_equal,
    tag_joint_hole,
)
from domain.joint_records import (
    JointRecord,
    _fastener_display_name,
    compute_joint_record_placements,
    compute_joint_record_points,
    find_joint_for_record,
    get_joint_slot_overrides,
    is_corner_bracket_joint_record,
    is_double_minifix_joint_record,
    is_hinge_joint_record,
    is_scheme_joint_record,
    is_single_joint_record,
    resolve_joint_scheme,
    update_single_joint_position_state,
)
from domain.ports import reapply_assocs_in_blocks
from models.hooks import register_joint_hooks

_log = logging.getLogger("nestcraft.joint")

__all__ = [
    "DEFAULT_SINGLE_EDGE_MARGIN_MM", "FASTENER_PRESET_ORDER", "FASTENER_PRESETS",
    "HingeFrame", "JOINT_SCHEME_PRESET_ID", "Joint", "JointRecord",
    "SINGLE_FASTENER_PRESET_ID", "_avoid_grooves", "_contains_hole", "_cross3",
    "_enrich_presets_from_catalog", "_fastener_display_name", "_find_joint_obb",
    "_hole_dims_for_fastener", "_hole_local_to_world_cylinder", "_make_blind_face_hole",
    "_name_score_body", "_name_score_facade", "_obb_interval", "_orient_unit_positive",
    "_overlap_1d", "_panel_local_drill_axis", "_panel_obb_arrays", "_panel_thickness",
    "_panel_thin_axis_index", "_place_hole_along_axis", "_world_drill_to_local_face",
    "apply_joints", "apply_joints_in_blocks", "build_corner_bracket_preview_cylinders",
    "build_double_minifix_preview_cylinders", "build_fastener_preview_cylinders",
    "build_hinge_preview_cylinders", "build_joint_property_update_state",
    "build_joint_scheme_update_state", "build_scheme_joint_commit", "capture_hinge_assoc",
    "check_hinge_assoc_drift", "clamp_joint_point", "clamp_joint_slot_position",
    "compute_joint_record_placements", "compute_joint_record_points",
    "corner_bracket_is_asymmetric", "explain_empty_scheme_on_joint", "extract_manual_holes",
    "find_double_minifix_joint", "find_hinge_joint", "find_joint", "find_joint_for_record",
    "find_joint_placement_for_hole", "get_fastener_preset", "get_joint_fastener_items",
    "get_joint_slot_overrides", "get_single_fastener_info", "hole_geometry", "hole_joint_uid",
    "holes_equal", "is_corner_bracket_joint_record", "is_double_minifix_joint_record",
    "is_face_drilling", "is_hinge_joint_record", "is_scheme_joint_record",
    "is_single_joint_record", "joint_array_points", "make_corner_bracket_holes",
    "make_double_minifix_holes", "make_hinge_holes", "make_joint_eccentric_cam_hole",
    "make_joint_holes", "next_corner_bracket_orientation", "project_point_on_joint_axis",
    "project_ray_on_joint_axis", "resolve_double_minifix_dimensions", "resolve_fastener",
    "resolve_joint_scheme", "single_joint_edge_margin", "tag_joint_hole",
    "update_joint_fastener_slot_state", "update_single_joint_position_state",
    "world_to_local_hole",
]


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
    eff_tol = float(tol)
    if is_hinge_joint_record(record):
        # Отверстия винтов чашки (±A1/2) и ответной планки (±A2/2) смещены от центра петли вдоль t
        max_span = 26.0
        for pl in placements:
            hp = pl.get("hinge_params")
            if isinstance(hp, dict):
                max_span = max(
                    max_span,
                    0.5 * float(hp.get("a1", 0.0) or 0.0) + 4.0,
                    0.5 * float(hp.get("a2", 0.0) or 0.0) + 4.0,
                    0.5 * float(hp.get("d", 0.0) or 0.0) + 4.0,
                )
        eff_tol = max(eff_tol, max_span)
    elif is_corner_bracket_joint_record(record):
        max_span = 12.0
        for pl in placements:
            cb = pl.get("corner_bracket_params")
            if isinstance(cb, dict):
                n1 = max(1, int(round(float(cb.get("n1", 1.0) or 1.0))))
                n2 = max(1, int(round(float(cb.get("n2", 1.0) or 1.0))))
                span1 = 0.5 * max(0, n1 - 1) * float(cb.get("a1", 0.0) or 0.0) + 4.0
                span2 = 0.5 * max(0, n2 - 1) * float(cb.get("a2", 0.0) or 0.0) + 4.0
                max_span = max(max_span, span1, span2)
        eff_tol = max(eff_tol, max_span)

    best: dict[str, Any] | None = None
    best_dist = eff_tol + 1e-6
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
    from domain.joint_schemes import (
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

        joint = find_joint_for_record(pa, pb, jr, all_panels=panels)
        if joint is None:
            continue

        pp = getattr(joint, "partition_panel", None)
        placements = compute_joint_record_placements(joint, jr)
        holes_a_for_jr: list[tuple] = []
        holes_b_for_jr: list[tuple] = []
        holes_p_for_jr: list[tuple] = []
        for pl in placements:
            hp = pl.get("hinge_params")
            if isinstance(hp, dict) and hp and getattr(joint, "hinge_frame", None) is not None:
                h_list_a, h_list_b = make_hinge_holes(joint, pl["point"], hp, issues=all_issues)
                for h_raw in h_list_a:
                    h_t = tag_joint_hole(h_raw, jr.uid)
                    holes_a_for_jr.append(h_t)
                    if not _contains_hole(pa.holes, h_t):
                        pa.holes.append(h_t)
                for h_raw in h_list_b:
                    h_t = tag_joint_hole(h_raw, jr.uid)
                    holes_b_for_jr.append(h_t)
                    if not _contains_hole(pb.holes, h_t):
                        pb.holes.append(h_t)
                continue

            cbp = pl.get("corner_bracket_params")
            if isinstance(cbp, dict) and cbp:
                h_list_a, h_list_b = make_corner_bracket_holes(joint, pl["point"], cbp, issues=all_issues)
                for h_raw in h_list_a:
                    h_t = tag_joint_hole(h_raw, jr.uid)
                    holes_a_for_jr.append(h_t)
                    if not _contains_hole(pa.holes, h_t):
                        pa.holes.append(h_t)
                for h_raw in h_list_b:
                    h_t = tag_joint_hole(h_raw, jr.uid)
                    holes_b_for_jr.append(h_t)
                    if not _contains_hole(pb.holes, h_t):
                        pb.holes.append(h_t)
                continue

            dmp = pl.get("double_minifix_params")
            if isinstance(dmp, dict) and dmp:
                h_list_a, h_list_b, h_list_p = make_double_minifix_holes(joint, pl["point"], dmp, issues=all_issues)
                for h_raw in h_list_a:
                    h_t = tag_joint_hole(h_raw, jr.uid)
                    holes_a_for_jr.append(h_t)
                    if not _contains_hole(pa.holes, h_t):
                        pa.holes.append(h_t)
                for h_raw in h_list_b:
                    h_t = tag_joint_hole(h_raw, jr.uid)
                    holes_b_for_jr.append(h_t)
                    if not _contains_hole(pb.holes, h_t):
                        pb.holes.append(h_t)
                if pp is not None:
                    for h_raw in h_list_p:
                        h_t = tag_joint_hole(h_raw, jr.uid)
                        holes_p_for_jr.append(h_t)
                        if not _contains_hole(pp.holes, h_t):
                            pp.holes.append(h_t)
                continue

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
                shelf_pin_offset_y=pl.get("shelf_pin_offset_y"),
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
                    cam_side=pl.get("cam_side"),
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
        if pp is not None and holes_p_for_jr:
            pp.joint_hole_map.setdefault(jr.uid, []).extend(holes_p_for_jr)

    if rebuild_geometry:
        for p in panels:
            cur_holes = [hole_geometry(h) for h in (getattr(p, "holes", []) or []) if len(h) >= 6]
            old_holes = old_holes_by_id.get(id(p), [])
            if len(cur_holes) != len(old_holes) or any(
                not holes_equal(a, b) for a, b in zip(cur_holes, old_holes, strict=True)
            ):
                p._gl_arrays = None
                if hasattr(p, "rebuild_geometry"):
                    p.rebuild_geometry()

    # Ассоциативные отверстия пересчитываются после стыков (общая точка входа после rebuild).
    if has_assocs:
        try:
            reapply_assocs_in_blocks(scene_blocks, rebuild_geometry=rebuild_geometry)
        except Exception as exc:  # noqa: BLE001 — не ломаем стыки из-за assoc
            _log.exception("apply_assoc_refs_in_blocks after joints failed: %s", exc)

    return all_issues


def apply_joints(block, *, rebuild_geometry: bool = True, all_blocks=None) -> list:
    """Пересчитывает параметрические стыки блока (или всей сцены, если блок привязан к сцене)."""
    if block is None and not all_blocks:
        return []
    scene_blocks = _resolve_joint_scene_blocks(block, all_blocks=all_blocks)
    return apply_joints_in_blocks(scene_blocks, rebuild_geometry=rebuild_geometry)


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
        joint = find_joint_for_record(pa, pb, jr, all_panels=list(by_uid.values()))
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
            joint = find_joint_for_record(pa, pb, jr, all_panels=list(by_uid.values()))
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
    bracket_side: int | None = None,
    swap_wings: bool | None = None,
    cam_side: int | None = None,
) -> tuple[JointRecord | None, list[Any], list[tuple], list[tuple], list]:
    """Подготавливает запись стыка ``JointRecord`` и списки отверстий для применения схемы.

    Возвращает ``(joint_record, placements, new_holes_a, new_holes_b, joint_issues)``.
    Если схема не даёт ни одной позиции на данном стыке — ``joint_record`` равен ``None``.
    """
    from domain.joint_schemes import evaluate_scheme_fasteners

    placements = evaluate_scheme_fasteners(joint, scheme)
    if not placements:
        return None, [], list(joint.panel_a.holes), list(joint.panel_b.holes), []

    pa_uid = str(getattr(joint.panel_a, "uid", "") or "")
    pb_uid = str(getattr(joint.panel_b, "uid", "") or "")
    joint_record = JointRecord.from_scheme(scheme, pa_uid, pb_uid, uid=existing_uid)
    hf = getattr(joint, "hinge_frame", None)
    if hf is not None:
        joint_record.params["facade_side"] = str(hf.facade_side)
        joint_record.params["hinge_mode"] = str(hf.mode)
        joint_record.params["hinge_assoc"] = capture_hinge_assoc(joint)
    pp = getattr(joint, "partition_panel", None)
    if pp is not None:
        pp_uid = str(getattr(pp, "uid", "") or "").strip()
        if pp_uid:
            joint_record.params["partition_panel_uid"] = pp_uid
    if bracket_side is not None and int(bracket_side) != 0:
        joint_record.params["bracket_side"] = 1 if int(bracket_side) > 0 else -1
    if swap_wings is not None:
        joint_record.params["swap_wings"] = bool(swap_wings)
    if cam_side is not None and int(cam_side) != 0:
        joint_record.params["cam_side"] = 1 if int(cam_side) > 0 else -1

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
        hp = getattr(pl, "hinge_params", None)
        if isinstance(hp, dict) and hp and hf is not None:
            h_list_a, h_list_b = make_hinge_holes(joint, pl.point, hp, issues=joint_issues)
            for h_raw in h_list_a:
                holes_a.append(tag_joint_hole(h_raw, joint_record.uid))
            for h_raw in h_list_b:
                holes_b.append(tag_joint_hole(h_raw, joint_record.uid))
            continue

        cbp = getattr(pl, "corner_bracket_params", None)
        if isinstance(cbp, dict) and cbp:
            h_list_a, h_list_b = make_corner_bracket_holes(
                joint, pl.point, cbp, bracket_side=bracket_side, swap_wings=swap_wings, issues=joint_issues,
            )
            for h_raw in h_list_a:
                holes_a.append(tag_joint_hole(h_raw, joint_record.uid))
            for h_raw in h_list_b:
                holes_b.append(tag_joint_hole(h_raw, joint_record.uid))
            continue

        dmp = getattr(pl, "double_minifix_params", None)
        if isinstance(dmp, dict) and dmp:
            h_list_a, h_list_b, _ = make_double_minifix_holes(
                joint, pl.point, dmp, cam_side=cam_side, issues=joint_issues,
            )
            for h_raw in h_list_a:
                holes_a.append(tag_joint_hole(h_raw, joint_record.uid))
            for h_raw in h_list_b:
                holes_b.append(tag_joint_hole(h_raw, joint_record.uid))
            continue

        ha, hb = make_joint_holes(
            joint, pl.point,
            diameter=float(pl.diameter), depth=float(pl.depth),
            fastener_id=pl.fastener_id or None, issues=joint_issues,
            face_diameter=pl.face_diameter, face_depth=getattr(pl, "face_depth", None),
            edge_diameter=pl.edge_diameter, edge_depth=pl.edge_depth,
            butt_edge_depth=getattr(pl, "butt_edge_depth", None),
            shelf_pin_offset_y=getattr(pl, "shelf_pin_offset_y", None),
        )
        if ha is not None:
            holes_a.append(tag_joint_hole(ha, joint_record.uid))
        if hb is not None:
            holes_b.append(tag_joint_hole(hb, joint_record.uid))
        cam_d = getattr(pl, "cam_diameter", None)
        cam_h = getattr(pl, "cam_depth", None)
        cam_x = getattr(pl, "cam_offset_x", None)
        if cam_d and cam_h and cam_x:
            ecc_cam_side, cam_hole = make_joint_eccentric_cam_hole(
                joint,
                pl.point,
                cam_diameter=float(cam_d),
                cam_depth=float(cam_h),
                cam_offset_x=float(cam_x),
                cam_side=cam_side,
            )
            if cam_hole is not None:
                tagged_cam = tag_joint_hole(cam_hole, joint_record.uid)
                if ecc_cam_side == "a":
                    holes_a.append(tagged_cam)
                elif ecc_cam_side == "b":
                    holes_b.append(tagged_cam)

    return joint_record, placements, holes_a, holes_b, joint_issues


register_joint_hooks(coerce_record=lambda r: r if isinstance(r, JointRecord) else JointRecord.from_dict(r), apply_joints=apply_joints, extract_manual_holes=extract_manual_holes)
