# -*- coding: utf-8 -*-
"""Расчёт позиций и расстановки основной и дополнительной фурнитуры по схеме стыка."""

from __future__ import annotations

import math
from typing import Any

from domain.joint_schemes_models import (
    FastenerRef,
    JointScheme,
    SchemeFastenerPlacement,
    _CENTER_EPS_MM,
    _LENGTH_EPS_MM,
    _MIN_EDGE_CLEARANCE_MM,
    _MIN_HOLE_WALL_MM,
    _safe_float,
    _safe_opt_float,
    _safe_opt_nonneg_float,
    _safe_opt_pos_float,
)


def _apply_step_multiple(
    raw_ts: list[float],
    *,
    t_mid: float,
    anchor: str,
    step_multiple_mm: float,
    lo_bound: float,
    hi_bound: float,
) -> list[float]:
    """Округляет шаг между соседними точками вниз до кратного ``step_multiple_mm`` (мм).

    Округление вниз гарантирует сохранение минимального отступа от краёв. Для симметричной
    и равномерной схем линейка точек центрируется относительно середины стыка ``t_mid``.
    """
    mult = float(step_multiple_mm)
    n = len(raw_ts)
    if mult <= _LENGTH_EPS_MM or n < 2:
        return raw_ts
    start_t = float(raw_ts[0])
    end_t = float(raw_ts[-1])
    raw_step = (end_t - start_t) / float(n - 1)
    q_step = math.floor((raw_step + _LENGTH_EPS_MM) / mult) * mult
    if q_step < mult - _LENGTH_EPS_MM:
        return raw_ts

    new_span = q_step * float(n - 1)
    if anchor == "start":
        s = start_t
    elif anchor == "end":
        s = end_t - new_span
    else:
        s = t_mid - 0.5 * new_span

    if s < lo_bound:
        s = lo_bound
    if s + new_span > hi_bound:
        s = max(lo_bound, hi_bound - new_span)
    return [s + i * q_step for i in range(n)]


def compute_scheme_main_positions_t(
    t_min: float,
    t_max: float,
    scheme: JointScheme,
    *,
    joint_width_mm: float | None = None,
    main_diameter_mm: float = 7.0,
) -> list[float]:
    """Вычисляет продольные координаты ``t`` (мм) для основной фурнитуры схемы."""
    t0 = float(t_min)
    t1 = float(t_max)
    joint_len = t1 - t0
    if joint_len <= _LENGTH_EPS_MM:
        return []
    if joint_len + _LENGTH_EPS_MM < float(scheme.min_joint_length_mm):
        return []
    if (
        joint_width_mm is not None
        and float(scheme.min_joint_width_mm) > _LENGTH_EPS_MM
        and float(joint_width_mm) + _LENGTH_EPS_MM < float(scheme.min_joint_width_mm)
    ):
        return []

    count = scheme.resolve_main_count(joint_len)
    if count <= 0:
        return []

    safe_edge = max(_MIN_EDGE_CLEARANCE_MM, float(main_diameter_mm) * 0.5 + 1.0)
    t_mid = 0.5 * (t0 + t1)

    if scheme.edge_offset_percent:
        raw_off = joint_len * (max(0.0, float(scheme.edge_offset_mm)) / 100.0)
    else:
        raw_off = max(0.0, float(scheme.edge_offset_mm))

    lo_bound = min(t_mid, t0 + safe_edge)
    hi_bound = max(t_mid, t1 - safe_edge)
    mult = float(getattr(scheme, "step_multiple_mm", 0.0) or 0.0)

    def _clamp(val: float) -> float:
        return max(lo_bound, min(hi_bound, val))

    if scheme.scheme_type == "uniform":
        step = joint_len / float(count)
        raw = sorted(_clamp(t0 + (i + 0.5) * step) for i in range(count))
        return _apply_step_multiple(
            raw, t_mid=t_mid, anchor="center", step_multiple_mm=mult, lo_bound=lo_bound, hi_bound=hi_bound
        )

    if scheme.scheme_type == "from_start":
        start_t = _clamp(t0 + max(raw_off, safe_edge))
        if count == 1:
            return [start_t]
        end_t = _clamp(t1 - (max(raw_off, safe_edge) if scheme.fix_edge_offset else safe_edge))
        if end_t <= start_t + _LENGTH_EPS_MM:
            return [t_mid]
        span = end_t - start_t
        raw = [start_t + span * i / float(count - 1) for i in range(count)]
        return _apply_step_multiple(
            raw, t_mid=t_mid, anchor="start", step_multiple_mm=mult, lo_bound=lo_bound, hi_bound=hi_bound
        )

    if scheme.scheme_type == "from_end":
        end_t = _clamp(t1 - max(raw_off, safe_edge))
        if count == 1:
            return [end_t]
        start_t = _clamp(t0 + (max(raw_off, safe_edge) if scheme.fix_edge_offset else safe_edge))
        if end_t <= start_t + _LENGTH_EPS_MM:
            return [t_mid]
        span = end_t - start_t
        raw = [start_t + span * i / float(count - 1) for i in range(count)]
        return _apply_step_multiple(
            raw, t_mid=t_mid, anchor="end", step_multiple_mm=mult, lo_bound=lo_bound, hi_bound=hi_bound
        )

    # По умолчанию: "symmetric" («Симметричная» в БАЗИС-Мебельщике)
    if count == 1:
        return [t_mid]

    if not scheme.fix_edge_offset:
        step = joint_len / float(count)
        raw = sorted(_clamp(t0 + (i + 0.5) * step) for i in range(count))
        return _apply_step_multiple(
            raw, t_mid=t_mid, anchor="center", step_multiple_mm=mult, lo_bound=lo_bound, hi_bound=hi_bound
        )

    eff_off = max(raw_off, safe_edge)
    start_t = t0 + eff_off
    end_t = t1 - eff_off
    if end_t <= start_t + _LENGTH_EPS_MM:
        return [t_mid]
    span = end_t - start_t
    raw = [start_t + span * i / float(count - 1) for i in range(count)]
    return _apply_step_multiple(
        raw, t_mid=t_mid, anchor="center", step_multiple_mm=mult, lo_bound=lo_bound, hi_bound=hi_bound
    )


def compute_scheme_aux_positions_t(
    t_min: float,
    t_max: float,
    main_ts: list[float],
    scheme: JointScheme,
    *,
    main_diameter_mm: float = 7.0,
    aux_diameter_mm: float = 8.0,
) -> list[tuple[float, int]]:
    """Вычисляет продольные координаты ``(t_aux, main_index_1based)`` дополнительной фурнитуры.

    По правилу БАЗИС-Мебельщика к каждой основной точке крепежа привязывается дополнительный
    крепёж (например, шкант) со смещением ``aux_offset_mm`` **к центру стыка**.
    Если основная точка лежит строго в центре стыка:
    - при ``aux_symmetric_pair=True`` ставятся 2 симметричных доп. крепежа (``t - off`` и ``t + off``);
    - при ``aux_symmetric_pair=False`` ставится 1 доп. крепёж (``t + off``, либо ``t - off``).
    Столкновения с краями стыка и другими отверстиями автоматически отфильтровываются;
    слишком близкие симметричные доп. крепежи в центре схлопываются в один по центру.
    """
    if not scheme.has_aux_fastener() or not main_ts:
        return []
    aux_off = float(scheme.aux_offset_mm)
    if aux_off <= _LENGTH_EPS_MM:
        return []

    t0 = float(t_min)
    t1 = float(t_max)
    t_mid = 0.5 * (t0 + t1)

    aux_clear = max(_MIN_EDGE_CLEARANCE_MM, float(aux_diameter_mm) * 0.5 + 1.0)
    lo_bound = t0 + aux_clear
    hi_bound = t1 - aux_clear
    if hi_bound < lo_bound - _LENGTH_EPS_MM:
        return []

    min_main_sep = 0.5 * (float(main_diameter_mm) + float(aux_diameter_mm)) + _MIN_HOLE_WALL_MM
    min_aux_sep = float(aux_diameter_mm) + _MIN_HOLE_WALL_MM

    def _fits(tc: float) -> bool:
        if tc < lo_bound - _LENGTH_EPS_MM or tc > hi_bound + _LENGTH_EPS_MM:
            return False
        return all(abs(tc - tm) >= min_main_sep - _LENGTH_EPS_MM for tm in main_ts)

    raw_candidates: list[tuple[float, int]] = []
    for idx, t_m in enumerate(main_ts, start=1):
        if abs(t_m - t_mid) <= _CENTER_EPS_MM:
            if scheme.aux_symmetric_pair:
                c_left = t_m - aux_off
                c_right = t_m + aux_off
                if _fits(c_left):
                    raw_candidates.append((c_left, idx))
                if _fits(c_right):
                    raw_candidates.append((c_right, idx))
            else:
                if _fits(t_m + aux_off):
                    raw_candidates.append((t_m + aux_off, idx))
                elif _fits(t_m - aux_off):
                    raw_candidates.append((t_m - aux_off, idx))
        elif t_m < t_mid:
            tc = t_m + aux_off
            if _fits(tc):
                raw_candidates.append((tc, idx))
        else:
            tc = t_m - aux_off
            if _fits(tc):
                raw_candidates.append((tc, idx))

    raw_candidates.sort(key=lambda pair: (pair[0], pair[1]))

    # Дедупликация / слияние пересекающихся дополнительных крепежей (например, на коротком стыке)
    merged: list[tuple[float, int]] = []
    for tc, m_idx in raw_candidates:
        if merged and abs(tc - merged[-1][0]) < min_aux_sep - _LENGTH_EPS_MM:
            prev_t, prev_idx = merged[-1]
            avg_t = 0.5 * (prev_t + tc)
            if _fits(avg_t):
                merged[-1] = (avg_t, prev_idx)
            continue
        merged.append((tc, m_idx))

    return merged


def resolve_scheme_fastener_ref(
    ref: FastenerRef | None,
    *,
    prefer_constructor: bool = False,
    constructor_fasteners: list[dict[str, Any]] | None = None,
    panel_thickness: float = 16.0,
) -> FastenerRef | None:
    """Разрешает параметры сверления ссылки ``ref`` через Конструктор фурнитуры (без Библиотеки материалов).

    Если ``prefer_constructor=True`` (например, ``save_model_in_scheme=False``) или в ``ref``
    не заданы геометрические параметры сверления, актуальные ``D1/D2/H1`` подтягиваются из
    Конструктора параметрической фурнитуры.
    """
    if ref is None or ref.is_empty:
        return None
    out = ref.clone()
    has_embedded = (
        out.diameter > _LENGTH_EPS_MM
        or out.depth > _LENGTH_EPS_MM
        or out.drill_face_diameter is not None
        or out.drill_edge_diameter is not None
        or out.drill_edge_depth is not None
        or bool(out.hinge_params)
        or bool(out.corner_bracket_params)
        or bool(out.double_minifix_params)
        or out.shelf_pin_offset_y is not None
    )
    if has_embedded and not prefer_constructor:
        return out

    from domain.fastener_constructor import find_constructor_fastener

    match = find_constructor_fastener(
        out.fastener_id,
        out.name,
        constructor_fasteners=constructor_fasteners,
        panel_thickness=panel_thickness,
    )
    if match is None:
        return out

    raw_hp = match.get("hinge_params")
    if isinstance(raw_hp, dict) and raw_hp:
        out.hinge_params = {
            str(k).lower().strip(): max(0.0, _safe_float(v, 0.0))
            for k, v in raw_hp.items()
            if str(k).strip()
        }
    else:
        out.hinge_params = None

    raw_cb = match.get("corner_bracket_params")
    if isinstance(raw_cb, dict) and raw_cb:
        out.corner_bracket_params = {
            str(k).lower().strip(): (bool(v) if str(k).lower().strip() == "swap_wings" else _safe_float(v, 0.0))
            for k, v in raw_cb.items()
            if str(k).strip()
        }
    else:
        out.corner_bracket_params = None

    raw_dm = match.get("double_minifix_params")
    if isinstance(raw_dm, dict) and raw_dm:
        out.double_minifix_params = {
            str(k).lower().strip(): max(0.0, _safe_float(v, 0.0))
            for k, v in raw_dm.items()
            if str(k).strip()
        }
    else:
        out.double_minifix_params = None

    d1_raw = match.get("drill_face_diameter", match.get("d1"))
    h1_face = _safe_opt_nonneg_float(match.get("drill_face_depth"))
    d2_raw = match.get("drill_edge_diameter", match.get("d2"))
    h_edge_raw = match.get("drill_edge_depth", match.get("depth"))
    d1 = _safe_opt_nonneg_float(d1_raw)
    d2 = _safe_opt_nonneg_float(d2_raw)
    h_edge = _safe_opt_nonneg_float(h_edge_raw)
    eff_dia = _safe_float(match.get("diameter"), 0.0)
    if eff_dia > _LENGTH_EPS_MM:
        out.diameter = eff_dia
    elif d1 is not None and d1 > _LENGTH_EPS_MM:
        out.diameter = d1
    if d1 is not None:
        out.drill_face_diameter = d1
    out.drill_face_depth = h1_face
    if d2 is not None:
        out.drill_edge_diameter = d2
    eff_dep = _safe_float(match.get("depth"), 0.0)
    if h_edge is not None:
        if h_edge > _LENGTH_EPS_MM:
            out.depth = h_edge
        elif eff_dep > _LENGTH_EPS_MM:
            out.depth = eff_dep
        elif h1_face is not None and h1_face > _LENGTH_EPS_MM:
            out.depth = h1_face
        out.drill_edge_depth = h_edge
    elif eff_dep > _LENGTH_EPS_MM:
        out.depth = eff_dep
    out.drill_butt_depth = _safe_opt_nonneg_float(match.get("drill_butt_depth"))
    out.cam_diameter = _safe_opt_pos_float(match.get("cam_diameter"))
    out.cam_depth = _safe_opt_pos_float(match.get("cam_depth"))
    out.cam_offset_x = _safe_opt_pos_float(match.get("cam_offset_x"))
    out.edge_offset_y = _safe_opt_pos_float(match.get("edge_offset_y"))
    raw_a = match.get("face_offset_a")
    if raw_a is not None:
        va = _safe_float(raw_a, 0.0)
        out.face_offset_a = va if abs(va) > 1e-9 else None
    else:
        out.face_offset_a = None
    out.shelf_pin_offset_y = _safe_opt_float(match.get("shelf_pin_offset_y"))
    if not out.name and match.get("name"):
        out.name = str(match["name"]).strip()
    if not out.fastener_id and match.get("fastener_id"):
        out.fastener_id = str(match["fastener_id"]).strip()
    return out


def evaluate_scheme_fasteners(
    joint: Any,
    scheme: JointScheme,
    *,
    slot_overrides: dict[str, float] | None = None,
) -> list[SchemeFastenerPlacement]:
    """Рассчитывает все позиции основной и дополнительной фурнитуры схемы на стыке ``joint``.

    ``joint`` может быть объектом ``domain.joint.Joint`` или любым duck-typed объектом
    с полями ``origin``, ``slide_dir``, ``slide_dir2``, ``t_min``, ``t_max``, ``s_min``, ``s_max``.
    ``slot_overrides`` — необязательный словарь ручных позиций ``{slot_key: t_offset_from_t_min}``
    (мм): каждый основной и дополнительный крепёж смещается независимо вдоль стыка.
    """
    if joint is None or scheme is None or scheme.main_fastener.is_empty:
        return []

    t_min = float(getattr(joint, "t_min", 0.0))
    t_max = float(getattr(joint, "t_max", 0.0))
    s_min = float(getattr(joint, "s_min", 0.0))
    s_max = float(getattr(joint, "s_max", 0.0))
    joint_width = abs(s_max - s_min)
    s_mid = 0.5 * (s_min + s_max)
    t_mid = 0.5 * (t_min + t_max)
    eff_thickness = joint_width if joint_width >= 4.0 else 16.0

    origin = joint.origin
    slide_dir = joint.slide_dir
    slide_dir2 = joint.slide_dir2
    ox, oy, oz = float(origin[0]), float(origin[1]), float(origin[2])
    dx, dy, dz = float(slide_dir[0]), float(slide_dir[1]), float(slide_dir[2])
    sx, sy, sz = float(slide_dir2[0]), float(slide_dir2[1]), float(slide_dir2[2])

    def _world_pt(t_val: float) -> tuple[float, float, float]:
        return (
            ox + t_val * dx + s_mid * sx,
            oy + t_val * dy + s_mid * sy,
            oz + t_val * dz + s_mid * sz,
        )

    overrides: dict[str, float] = {}
    if isinstance(slot_overrides, dict):
        for k, v in slot_overrides.items():
            sk = str(k or "").strip()
            if not sk:
                continue
            try:
                fv = float(v)
            except (TypeError, ValueError):
                continue
            if math.isfinite(fv):
                overrides[sk] = fv

    def _apply_override(slot_key: str, default_t: float, dia: float) -> float:
        if slot_key not in overrides:
            return float(default_t)
        safe_edge = max(_MIN_EDGE_CLEARANCE_MM, float(dia) * 0.5 + 1.0)
        lo = t_min + safe_edge
        hi = t_max - safe_edge
        if hi < lo:
            return float(t_mid)
        return max(lo, min(hi, t_min + overrides[slot_key]))

    prefer_ctor = not bool(scheme.save_model_in_scheme)
    main_ref = (
        resolve_scheme_fastener_ref(
            scheme.main_fastener,
            prefer_constructor=prefer_ctor,
            panel_thickness=eff_thickness,
        )
        or scheme.main_fastener
    )
    main_dia = main_ref.effective_diameter(fallback=8.0)
    main_dep = main_ref.effective_depth(fallback=38.0)

    main_ts = compute_scheme_main_positions_t(
        t_min,
        t_max,
        scheme,
        joint_width_mm=joint_width,
        main_diameter_mm=main_dia,
    )
    if not main_ts:
        return []

    placements: list[SchemeFastenerPlacement] = []
    for idx, t_val in enumerate(main_ts, start=1):
        slot_key = f"main:{idx}"
        eff_t = _apply_override(slot_key, t_val, main_dia)
        placements.append(
            SchemeFastenerPlacement(
                role="main",
                point=_world_pt(eff_t),
                t=float(eff_t),
                main_index=idx,
                fastener_id=main_ref.fastener_id,
                name=main_ref.name or main_ref.fastener_id or "Крепёж",
                article=main_ref.article,
                diameter=main_dia,
                depth=main_dep,
                face_diameter=main_ref.drill_face_diameter,
                face_depth=main_ref.drill_face_depth,
                edge_diameter=main_ref.drill_edge_diameter,
                edge_depth=main_ref.drill_edge_depth,
                butt_edge_depth=main_ref.drill_butt_depth,
                cam_diameter=main_ref.cam_diameter,
                cam_depth=main_ref.cam_depth,
                cam_offset_x=main_ref.cam_offset_x,
                edge_offset_y=main_ref.edge_offset_y,
                face_offset_a=main_ref.face_offset_a,
                shelf_pin_offset_y=main_ref.shelf_pin_offset_y,
                slot_key=slot_key,
                hinge_params=dict(main_ref.hinge_params) if main_ref.hinge_params else None,
                corner_bracket_params=dict(main_ref.corner_bracket_params) if main_ref.corner_bracket_params else None,
                double_minifix_params=dict(main_ref.double_minifix_params) if main_ref.double_minifix_params else None,
            )
        )

    if scheme.has_aux_fastener() and scheme.aux_fastener is not None:
        aux_ref = (
            resolve_scheme_fastener_ref(
                scheme.aux_fastener,
                prefer_constructor=prefer_ctor,
                panel_thickness=eff_thickness,
            )
            or scheme.aux_fastener
        )
        aux_dia = aux_ref.effective_diameter(fallback=8.0)
        aux_dep = aux_ref.effective_depth(fallback=38.0)
        # Дополнительные позиции считаются от базовых параметрических main_ts,
        # поэтому ручное смещение основного крепежа не сдвигает дополнительный.
        aux_pairs = compute_scheme_aux_positions_t(
            t_min,
            t_max,
            main_ts,
            scheme,
            main_diameter_mm=main_dia,
            aux_diameter_mm=aux_dia,
        )
        aux_sub_counts: dict[int, int] = {}
        for t_aux, m_idx in aux_pairs:
            aux_sub_counts[m_idx] = aux_sub_counts.get(m_idx, 0) + 1
            slot_key = f"aux:{m_idx}:{aux_sub_counts[m_idx]}"
            eff_t = _apply_override(slot_key, t_aux, aux_dia)
            placements.append(
                SchemeFastenerPlacement(
                    role="aux",
                    point=_world_pt(eff_t),
                    t=float(eff_t),
                    main_index=m_idx,
                    fastener_id=aux_ref.fastener_id,
                    name=aux_ref.name or aux_ref.fastener_id or "Доп. крепёж",
                    article=aux_ref.article,
                    diameter=aux_dia,
                    depth=aux_dep,
                    face_diameter=aux_ref.drill_face_diameter,
                    face_depth=aux_ref.drill_face_depth,
                    edge_diameter=aux_ref.drill_edge_diameter,
                    edge_depth=aux_ref.drill_edge_depth,
                    butt_edge_depth=aux_ref.drill_butt_depth,
                    cam_diameter=aux_ref.cam_diameter,
                    cam_depth=aux_ref.cam_depth,
                    cam_offset_x=aux_ref.cam_offset_x,
                    edge_offset_y=aux_ref.edge_offset_y,
                    face_offset_a=aux_ref.face_offset_a,
                    shelf_pin_offset_y=aux_ref.shelf_pin_offset_y,
                    slot_key=slot_key,
                    hinge_params=dict(aux_ref.hinge_params) if aux_ref.hinge_params else None,
                    corner_bracket_params=dict(aux_ref.corner_bracket_params) if aux_ref.corner_bracket_params else None,
                    double_minifix_params=dict(aux_ref.double_minifix_params) if aux_ref.double_minifix_params else None,
                )
            )

    placements.sort(key=lambda p: (p.t, 0 if p.role == "main" else 1, p.slot_key))
    return placements


def scheme_has_cam_fastener(scheme: JointScheme | None) -> bool:
    """True, если схема использует эксцентриковую или двухстороннюю стяжку (с учётом резолва из конструктора)."""
    if scheme is None:
        return False
    for raw_ref in (scheme.main_fastener, getattr(scheme, "aux_fastener", None)):
        if raw_ref is None or getattr(raw_ref, "is_empty", False):
            continue
        if getattr(raw_ref, "is_double_minifix", False):
            return True
        if (
            getattr(raw_ref, "cam_diameter", None)
            and getattr(raw_ref, "cam_depth", None)
            and getattr(raw_ref, "cam_offset_x", None)
        ):
            return True
        fid = str(getattr(raw_ref, "fastener_id", "") or "").strip().lower()
        if fid.startswith(("ctor_ecc_", "ctor_eccentric_", "ctor_minifix_", "ctor_double_minifix_")):
            return True
        resolved = resolve_scheme_fastener_ref(raw_ref)
        if resolved is not None:
            if getattr(resolved, "is_double_minifix", False):
                return True
            if (
                getattr(resolved, "cam_diameter", None)
                and getattr(resolved, "cam_depth", None)
                and getattr(resolved, "cam_offset_x", None)
            ):
                return True
    return False

