# -*- coding: utf-8 -*-
"""Диагностика, восстановление, расчёт и применение ассоциативных ссылок AssocRef."""

from __future__ import annotations

import logging
import math
from typing import Any
import numpy as np

from domain.assoc_geom import (
    ANCHOR_LABELS,
    ANCHOR_MODES,
    AssocAttachmentStatus,
    AssocRef,
    FACE_BOUNDS_TOL_MM,
    FACE_DRIFT_ANGLE_DEG,
    FACE_NAMES,
    TARGET_BOUNDS_TOL_MM,
    _FACE_AXIS,
    _FACE_SIGN,
    _axis_from_normal,
    _norm_anchor,
    _norm_face,
    _norm_vec3_tuple,
    capture_face_hint,
    extract_assoc_holes,
    face_anchor_offset,
    face_point_world,
    hole_assoc_uid,
    panel_face_extents,
    panel_face_frame,
    tag_assoc_hole,
)
from domain.hole_utils import (
    extract_manual_holes,
    hole_geometry,
    hole_joint_uid,
    holes_equal,
)
from domain.ports import register_assoc_reapply_hook
from models.hooks import register_assoc_hooks

_log = logging.getLogger("nestcraft.assoc")

__all__ = [
    "ANCHOR_LABELS", "ANCHOR_MODES", "AssocAttachmentStatus", "AssocRef",
    "FACE_BOUNDS_TOL_MM", "FACE_DRIFT_ANGLE_DEG", "FACE_NAMES", "TARGET_BOUNDS_TOL_MM",
    "_FACE_AXIS", "_FACE_SIGN", "_axis_from_normal", "_norm_anchor", "_norm_face",
    "_norm_vec3_tuple", "apply_assoc_refs", "apply_assoc_refs_in_blocks",
    "capture_face_hint", "compute_face_hole", "evaluate_assoc_ref",
    "evaluate_assoc_ref_panels", "extract_assoc_holes", "face_anchor_offset",
    "face_point_world", "freeze_assoc_ref_state", "hole_assoc_uid",
    "panel_face_extents", "panel_face_frame", "rebind_assoc_ref_state",
    "resolve_assoc_world_point", "suggest_rebind_face", "tag_assoc_hole",
    "unfreeze_assoc_ref_state",
]


def compute_face_hole(target, source, ref: AssocRef) -> tuple | None:
    """Считает локальное отверстие на target по грани source (или из fixed_local при fixed=True)."""
    if target is None or ref is None:
        return None
    if ref.kind != "face_hole":
        return None

    diameter = float(ref.params.get("diameter") or 5.0)
    depth = float(ref.params.get("depth") or 12.0)
    if diameter <= 0.0 or depth <= 0.0:
        return None
    radius = float(diameter) * 0.5

    if ref.fixed:
        if ref.fixed_local is None:
            return None
        lx, ly, lz = ref.fixed_local
        fixed_axis = str(ref.params.get("axis") or ref.fixed_axis or "Z").strip().upper()
        if fixed_axis not in ("X", "Y", "Z", "+X", "-X", "+Y", "-Y", "+Z", "-Z"):
            fixed_axis = "Z"
        return (float(lx), float(ly), float(lz), float(radius), float(depth), fixed_axis)

    if source is None:
        return None
    if str(getattr(target, "uid", "")) == str(getattr(source, "uid", "")):
        return None

    u = float(ref.params.get("u") or 0.0)
    v = float(ref.params.get("v") or 0.0)
    inset = float(ref.params.get("inset") or 0.0)

    try:
        _origin, normal, _ua, _va = panel_face_frame(source, ref.source_face)
        world_pt = face_point_world(source, ref.source_face, u, v, anchor=ref.anchor)
    except (ValueError, AttributeError) as exc:
        _log.debug("face frame failed for assoc %s: %s", ref.uid, exc)
        return None

    # Смещаем точку вдоль внешней нормали грани-источника (внутрь примыкающей target)
    if abs(inset) > 1e-9:
        world_pt = world_pt + float(inset) * normal

    try:
        lx, ly, lz = target.world_to_local(float(world_pt[0]), float(world_pt[1]), float(world_pt[2]))
    except Exception as exc:  # noqa: BLE001
        _log.debug("world_to_local failed for assoc %s: %s", ref.uid, exc)
        return None

    raw_axis = ref.params.get("axis")
    axis = str(raw_axis).strip().upper() if raw_axis else ""
    if axis not in ("X", "Y", "Z", "+X", "-X", "+Y", "-Y", "+Z", "-Z"):
        # Ось и знак сверления — вдоль внешней нормали грани источника в локали target
        try:
            n_end = world_pt + normal
            nx, ny, nz = target.world_to_local(float(n_end[0]), float(n_end[1]), float(n_end[2]))
            local_n = np.array([nx - lx, ny - ly, nz - lz], dtype=float)
            dom_idx = int(np.argmax(np.abs(local_n)))
            base_ax = ("X", "Y", "Z")[dom_idx]
            axis = f"-{base_ax}" if float(local_n[dom_idx]) < 0.0 else base_ax
        except Exception as exc:  # noqa: BLE001
            _log.debug("local normal projection failed for assoc %s: %s", ref.uid, exc)
            dom_idx = int(np.argmax(np.abs(normal)))
            base_ax = ("X", "Y", "Z")[dom_idx]
            axis = f"-{base_ax}" if float(normal[dom_idx]) < 0.0 else base_ax

    # Радиус в формате holes NestCraft (поле [3] — radius, не diameter)
    return (float(lx), float(ly), float(lz), float(radius), float(depth), str(axis))


def _panel_world_center(panel) -> np.ndarray:
    if hasattr(panel, "local_to_world"):
        cx, cy, cz = panel.local_to_world(
            float(panel.width) * 0.5,
            float(panel.height) * 0.5,
            float(panel.depth) * 0.5,
        )
        return np.array([float(cx), float(cy), float(cz)], dtype=float)
    return np.array(
        [
            float(panel.x) + float(panel.width) * 0.5,
            float(panel.y) + float(panel.height) * 0.5,
            float(panel.z) + float(panel.depth) * 0.5,
        ],
        dtype=float,
    )


def _target_outside_distance_mm(target, lx: float, ly: float, lz: float) -> float:
    """Расстояние (мм) от локальной точки `(lx, ly, lz)` до объёма target (0.0, если внутри)."""
    tw = abs(float(getattr(target, "width", 0.0)))
    th = abs(float(getattr(target, "height", 0.0)))
    td = abs(float(getattr(target, "depth", 0.0)))
    ox = max(0.0, -float(lx), float(lx) - tw)
    oy = max(0.0, -float(ly), float(ly) - th)
    oz = max(0.0, -float(lz), float(lz) - td)
    return math.sqrt(ox * ox + oy * oy + oz * oz)


def suggest_rebind_face(target, source, ref: AssocRef | None = None) -> str | None:
    """Подбирает наиболее подходящую грань ``source`` для перепривязки к ``target``.

    1. Если в ``ref.face_hint`` сохранена исходная мировая нормаль (например, после
       поворота панели source), сначала ищется грань с той же мировой ориентацией (dot > 0.92).
    2. Иначе выбирается грань ``source``, обращённая к ``target`` с минимальным расстоянием
       до центра/объёма ``target``.
    """
    if target is None or source is None:
        return None
    if str(getattr(target, "uid", "")) == str(getattr(source, "uid", "")):
        return None

    # 1. Приоритет: сохранение мировой ориентации грани по face_hint
    if ref is not None and isinstance(ref.face_hint, dict):
        hint_n = _norm_vec3_tuple(ref.face_hint.get("normal"))
        if hint_n is not None:
            hn = np.array(hint_n, dtype=float)
            hn_len = float(np.linalg.norm(hn))
            if hn_len > 1e-9:
                hn = hn / hn_len
                best_hint_face: str | None = None
                best_hint_dot = -2.0
                for fname in FACE_NAMES:
                    try:
                        _o, n, _ua, _va = panel_face_frame(source, fname)
                    except (ValueError, AttributeError):
                        continue
                    dot = float(np.dot(n, hn))
                    if dot > best_hint_dot:
                        best_hint_dot = dot
                        best_hint_face = fname
                if best_hint_face is not None and best_hint_dot > 0.92:
                    return best_hint_face

    # 2. Геометрический подбор ближайшей грани source, обращённой к target
    tgt_c = _panel_world_center(target)
    best_face: str | None = None
    best_score = float("inf")
    for fname in FACE_NAMES:
        try:
            origin, normal, _ua, _va = panel_face_frame(source, fname)
        except (ValueError, AttributeError):
            continue
        delta = tgt_c - origin
        dist = float(np.linalg.norm(delta))
        signed = float(np.dot(delta, normal))
        # Предпочитаем грани, нормаль которых смотрит в сторону target (signed >= -1 мм)
        facing_penalty = 0.0 if signed >= -1.0 else (abs(signed) * 4.0 + 1000.0)
        score = dist + facing_penalty
        if score < best_score:
            best_score = score
            best_face = fname
    return best_face


def evaluate_assoc_ref_panels(target, source, ref: AssocRef) -> AssocAttachmentStatus:
    """Оценивает здоровье привязки ``ref`` по конкретным панелям ``target`` и ``source``."""
    if ref is None:
        return AssocAttachmentStatus(
            state="broken_invalid_params",
            severity="error",
            code="assoc_invalid",
            message="Пустая ассоциативная ссылка",
            remedy="Удалите некорректную запись",
        )

    tgt_name = str(getattr(target, "name", "") or (ref.target_uid or "?")[:8]) if target is not None else (ref.target_uid or "?")[:8]
    src_name = str(getattr(source, "name", "") or (ref.source_uid or "?")[:8]) if source is not None else (ref.source_uid or "?")[:8]

    if ref.kind != "face_hole":
        return AssocAttachmentStatus(
            state="broken_invalid_params",
            severity="error",
            code="assoc_invalid",
            message=f"Ассоциация «{tgt_name}»: неподдерживаемый тип {ref.kind!r}",
            remedy="Удалите или пересоздайте ассоциацию",
        )

    diameter = float(ref.params.get("diameter") or 0.0)
    depth = float(ref.params.get("depth") or 0.0)
    if diameter <= 0.0 or depth <= 0.0:
        return AssocAttachmentStatus(
            state="broken_invalid_params",
            severity="error",
            code="assoc_invalid",
            message=f"Ассоциация «{tgt_name}»: диаметр ({diameter:g}) и глубина ({depth:g}) должны быть > 0",
            remedy="Укажите корректные Ø и глубину отверстия",
        )

    # --- Режим заморозки (fixed: true) ---
    if ref.fixed:
        if target is None:
            return AssocAttachmentStatus(
                state="broken_missing_panel",
                severity="error",
                code="assoc_panel_missing",
                message=f"Зафиксированная ассоциация ссылается на удалённую деталь target ({tgt_name})",
                remedy="Удалите ссылку или перепривяжите её к существующей детали",
            )
        hole = compute_face_hole(target, source, ref)
        if hole is None:
            return AssocAttachmentStatus(
                state="broken_invalid_params",
                severity="error",
                code="assoc_invalid",
                message=f"Ассоциация «{tgt_name}» (фикс.): отсутствуют зафиксированные локальные координаты",
                remedy="Нажмите «Привязать» и пересоздайте фиксацию",
            )
        lx, ly, lz = float(hole[0]), float(hole[1]), float(hole[2])
        wx, wy, wz = target.local_to_world(lx, ly, lz)
        wpt = (float(wx), float(wy), float(wz))
        out_mm = _target_outside_distance_mm(target, lx, ly, lz)
        if out_mm > TARGET_BOUNDS_TOL_MM:
            return AssocAttachmentStatus(
                state="out_of_target",
                severity="warning",
                code="assoc_out_of_target",
                message=(
                    f"Зафиксированное отверстие на «{tgt_name}» вышло за пределы детали "
                    f"на {out_mm:.1f} мм"
                ),
                remedy="Откройте «Правка…» или перепривяжите отверстие к грани",
                hole=hole,
                world_point=wpt,
                outside_mm=out_mm,
            )
        return AssocAttachmentStatus(
            state="fixed",
            severity="ok",
            code="",
            message=f"Зафиксировано на «{tgt_name}» ({lx:.1f}, {ly:.1f}, {lz:.1f} мм) — не зависит от source",
            remedy="Нажмите «Привязать», чтобы вернуть слежение за гранью",
            hole=hole,
            world_point=wpt,
        )

    # --- Живая привязка к грани source ---
    if target is None or source is None:
        missing = []
        if target is None:
            missing.append(f"target ({tgt_name})")
        if source is None:
            missing.append(f"source ({src_name})")
        return AssocAttachmentStatus(
            state="broken_missing_panel",
            severity="error",
            code="assoc_panel_missing",
            message=f"Ассоциация ссылается на удалённую деталь: {', '.join(missing)}",
            remedy="Зафиксируйте отверстие (Fixed), перепривяжите в «Правка…» или удалите ссылку",
        )

    if str(getattr(target, "uid", "")) == str(getattr(source, "uid", "")):
        return AssocAttachmentStatus(
            state="broken_same_panel",
            severity="error",
            code="assoc_invalid",
            message=f"Ассоциация «{tgt_name}»: target и source совпадают",
            remedy="Выберите разные детали в «Правка…»",
        )

    hole = compute_face_hole(target, source, ref)
    if hole is None:
        return AssocAttachmentStatus(
            state="broken_invalid_params",
            severity="error",
            code="assoc_invalid",
            message=f"Ассоциация «{tgt_name} ← {src_name}.{ref.source_face}»: не удалось вычислить отверстие",
            remedy="Проверьте параметры грани и размеры детали",
        )

    lx, ly, lz = float(hole[0]), float(hole[1]), float(hole[2])
    wx, wy, wz = target.local_to_world(lx, ly, lz)
    wpt = (float(wx), float(wy), float(wz))

    origin, normal, _ua, _va = panel_face_frame(source, ref.source_face)
    u_span, v_span = panel_face_extents(source, ref.source_face)

    # 1. Проверка дрейфа ориентации грани относительно сохранённого face_hint
    if isinstance(ref.face_hint, dict):
        hint_n = _norm_vec3_tuple(ref.face_hint.get("normal"))
        if hint_n is not None:
            hn = np.array(hint_n, dtype=float)
            hn_len = float(np.linalg.norm(hn))
            if hn_len > 1e-9:
                dot = max(-1.0, min(1.0, float(np.dot(normal, hn / hn_len))))
                angle_deg = math.degrees(math.acos(dot))
                if angle_deg > FACE_DRIFT_ANGLE_DEG:
                    sug = suggest_rebind_face(target, source, ref)
                    remedy = (
                        f"Нажмите «Подобрать грань» (рекомендуется {sug}) или «Зафиксировать»"
                        if sug and sug != ref.source_face
                        else "Перепривяжите грань в «Правка…» или зафиксируйте позицию (Fixed)"
                    )
                    return AssocAttachmentStatus(
                        state="face_drifted",
                        severity="warning",
                        code="assoc_face_drifted",
                        message=(
                            f"Ассоциация «{tgt_name} ← {src_name}.{ref.source_face}»: "
                            f"грань повернулась на {angle_deg:.0f}° от исходной ориентации"
                        ),
                        remedy=remedy,
                        hole=hole,
                        world_point=wpt,
                        suggested_face=sug,
                        drift_angle_deg=angle_deg,
                    )

    # 2. Проверка выхода (u, v) за габариты грани source
    u = float(ref.params.get("u") or 0.0)
    v = float(ref.params.get("v") or 0.0)
    au, av = face_anchor_offset(u_span, v_span, ref.anchor)
    cu = au + u
    cv = av + v
    src_over = max(
        0.0,
        abs(cu) - 0.5 * u_span,
        abs(cv) - 0.5 * v_span,
    )
    if src_over > FACE_BOUNDS_TOL_MM:
        return AssocAttachmentStatus(
            state="out_of_source_face",
            severity="warning",
            code="assoc_out_of_source_face",
            message=(
                f"Ассоциация «{tgt_name} ← {src_name}.{ref.source_face}»: "
                f"точка (u={u:g}, v={v:g}) вышла за пределы грани на {src_over:.1f} мм"
            ),
            remedy="Уменьшите u/v, смените якорь или зафиксируйте позицию (Fixed)",
            hole=hole,
            world_point=wpt,
            outside_mm=src_over,
        )

    # 3. Проверка выхода вычисленного отверстия за пределы объёма target
    tgt_over = _target_outside_distance_mm(target, lx, ly, lz)
    if tgt_over > TARGET_BOUNDS_TOL_MM:
        sug = suggest_rebind_face(target, source, ref)
        remedy = (
            f"Нажмите «Подобрать грань» ({sug}), поправьте u/v/inset или зафиксируйте (Fixed)"
            if sug and sug != ref.source_face
            else "Поправьте u/v/inset, смените грань или зафиксируйте позицию (Fixed)"
        )
        return AssocAttachmentStatus(
            state="out_of_target",
            severity="warning",
            code="assoc_out_of_target",
            message=(
                f"Ассоциация «{tgt_name} ← {src_name}.{ref.source_face}»: "
                f"отверстие вышло за пределы «{tgt_name}» на {tgt_over:.1f} мм"
            ),
            remedy=remedy,
            hole=hole,
            world_point=wpt,
            suggested_face=sug,
            outside_mm=tgt_over,
        )

    anchor_lbl = ANCHOR_LABELS.get(ref.anchor, ref.anchor)
    return AssocAttachmentStatus(
        state="ok",
        severity="ok",
        code="",
        message=f"Привязка активна: «{tgt_name}» ← «{src_name}.{ref.source_face}» ({anchor_lbl})",
        remedy="",
        hole=hole,
        world_point=wpt,
    )


def _resolve_assoc_scene_blocks(block, all_blocks=None) -> list:
    """Возвращает список блоков сцены для поиска панелей ассоциативных ссылок."""
    if isinstance(all_blocks, (list, tuple)) and all_blocks:
        seq = [b for b in all_blocks if b is not None]
        if block is not None and block not in seq:
            seq.append(block)
        return seq
    scene_blocks = getattr(block, "_scene_blocks", None) if block is not None else None
    if isinstance(scene_blocks, list) and scene_blocks and (block is None or block in scene_blocks):
        return [b for b in scene_blocks if b is not None]
    return [block] if block is not None else []


def _assoc_panels_by_uid(block, all_blocks=None) -> dict[str, Any]:
    by_uid: dict[str, Any] = {}
    for blk in _resolve_assoc_scene_blocks(block, all_blocks=all_blocks):
        for p in getattr(blk, "panels", None) or []:
            uid = str(getattr(p, "uid", "") or "")
            if uid:
                by_uid[uid] = p
    return by_uid


def evaluate_assoc_ref(block, ref: AssocRef, *, all_blocks=None) -> AssocAttachmentStatus:
    """Оценивает здоровье ``ref`` внутри блока или всей сцены (единый источник истины для UI и issues.py)."""
    if (block is None and not all_blocks) or ref is None:
        return evaluate_assoc_ref_panels(None, None, ref)
    by_uid = _assoc_panels_by_uid(block, all_blocks=all_blocks)
    target = by_uid.get(str(ref.target_uid or ""))
    source = by_uid.get(str(ref.source_uid or ""))
    return evaluate_assoc_ref_panels(target, source, ref)


def resolve_assoc_world_point(block, ref: AssocRef, *, all_blocks=None) -> tuple[float, float, float] | None:
    """Мировая 3D-точка превью для живой или замороженной (fixed=True) ассоциации."""
    st = evaluate_assoc_ref(block, ref, all_blocks=all_blocks)
    if st.world_point is not None:
        return st.world_point
    if (block is None and not all_blocks) or ref is None or ref.fixed:
        return None
    by_uid = _assoc_panels_by_uid(block, all_blocks=all_blocks)
    source = by_uid.get(str(ref.source_uid or ""))
    if source is None:
        return None
    try:
        u = float(ref.params.get("u") or 0.0)
        v = float(ref.params.get("v") or 0.0)
        inset = float(ref.params.get("inset") or 0.0)
        _o, normal, _ua, _va = panel_face_frame(source, ref.source_face)
        pt = face_point_world(source, ref.source_face, u, v, anchor=ref.anchor)
        if abs(inset) > 1e-9:
            pt = pt + (-inset) * normal
        return (float(pt[0]), float(pt[1]), float(pt[2]))
    except (ValueError, AttributeError) as exc:
        _log.debug("resolve_assoc_world_point failed for %s: %s", ref.uid, exc)
        return None


def freeze_assoc_ref_state(block, ref: AssocRef, *, all_blocks=None) -> dict[str, Any] | None:
    """Готовит новое состояние ``AssocRef`` в режиме ``fixed=True`` на текущей позиции отверстия.

    Даже если панель ``source`` уже удалена, пытается спасти последние координаты отверстия
    из ``target.holes`` / ``target.assoc_hole_map`` (паттерн ``fixed:true``).
    """
    if (block is None and not all_blocks) or ref is None:
        return None
    by_uid = _assoc_panels_by_uid(block, all_blocks=all_blocks)
    target = by_uid.get(str(ref.target_uid or ""))
    source = by_uid.get(str(ref.source_uid or ""))
    if target is None:
        return None

    hole = compute_face_hole(target, source, ref)
    if hole is None:
        # Фолбэк: пробуем восстановить координаты из уже существующего assoc-отверстия на target
        for h in list(getattr(target, "holes", []) or []):
            if hole_assoc_uid(h) == ref.uid and len(h) >= 6:
                hole = tuple(h[:6])
                break
    if hole is None:
        return None

    frozen = AssocRef.from_dict(ref.to_dict())
    frozen.fixed = True
    frozen.fixed_local = (float(hole[0]), float(hole[1]), float(hole[2]))
    frozen.fixed_axis = str(hole[5]) if str(hole[5]) in ("X", "Y", "Z") else "Z"
    return frozen.to_dict()


def unfreeze_assoc_ref_state(block, ref: AssocRef, *, all_blocks=None) -> dict[str, Any] | None:
    """Снимает заморозку ``fixed=False``, проецируя зафиксированную точку на ``source_face`` без скачка."""
    if (block is None and not all_blocks) or ref is None:
        return None
    by_uid = _assoc_panels_by_uid(block, all_blocks=all_blocks)
    target = by_uid.get(str(ref.target_uid or ""))
    source = by_uid.get(str(ref.source_uid or ""))
    if target is None or source is None:
        return None

    live = AssocRef.from_dict(ref.to_dict())
    live.fixed = False

    # Если есть замороженная точка — пересчитываем u/v/inset на грани source, чтобы отверстие не прыгало
    if ref.fixed_local is not None:
        try:
            wx, wy, wz = target.local_to_world(*ref.fixed_local)
            wpt = np.array([float(wx), float(wy), float(wz)], dtype=float)
            origin, normal, u_axis, v_axis = panel_face_frame(source, live.source_face)
            u_span, v_span = panel_face_extents(source, live.source_face)
            au, av = face_anchor_offset(u_span, v_span, live.anchor)
            rel = wpt - origin
            live.params["u"] = round(float(np.dot(rel, u_axis)) - au, 3)
            live.params["v"] = round(float(np.dot(rel, v_axis)) - av, 3)
            live.params["inset"] = round(-float(np.dot(rel, normal)), 3)
        except Exception as exc:  # noqa: BLE001
            _log.debug("unfreeze projection failed for assoc %s: %s", ref.uid, exc)

    live.fixed_local = None
    live.fixed_axis = None
    live.face_hint = capture_face_hint(source, live.source_face)
    return live.to_dict()


def rebind_assoc_ref_state(
    block,
    ref: AssocRef,
    new_face: str | None = None,
    *,
    all_blocks=None,
) -> dict[str, Any] | None:
    """Перепривязывает ``AssocRef`` к актуальной грани ``source`` и обновляет ``face_hint``.

    Если прежнее отверстие уже вышло за пределы ``target``, дополнительно подбирает
    ``(u, v, inset)`` проекцией центра ``target`` (с обрезкой по грани ``source``),
    чтобы отверстие сразу легло в рабочую зону детали.
    """
    if (block is None and not all_blocks) or ref is None:
        return None
    by_uid = _assoc_panels_by_uid(block, all_blocks=all_blocks)
    target = by_uid.get(str(ref.target_uid or ""))
    source = by_uid.get(str(ref.source_uid or ""))
    if target is None or source is None:
        return None

    chosen = _norm_face(new_face) if new_face else suggest_rebind_face(target, source, ref)
    if not chosen:
        return None

    old_status = evaluate_assoc_ref_panels(target, source, ref)
    rebound = AssocRef.from_dict(ref.to_dict())
    rebound.source_face = chosen
    rebound.fixed = False
    rebound.fixed_local = None
    rebound.fixed_axis = None
    rebound.face_hint = capture_face_hint(source, chosen)

    # Проверяем, валидна ли перепривязанная точка при прежних u/v/inset; если нет — проецируем центр target
    new_status = evaluate_assoc_ref_panels(target, source, rebound)
    if new_status.state in ("out_of_target", "out_of_source_face") or (
        old_status.state == "face_drifted" and new_status.state != "ok"
    ):
        try:
            origin, normal, u_axis, v_axis = panel_face_frame(source, chosen)
            u_span, v_span = panel_face_extents(source, chosen)
            au, av = face_anchor_offset(u_span, v_span, rebound.anchor)
            # Если раньше точка была валидна на target — сохраняем её, иначе проецируем центр target
            if old_status.world_point is not None and old_status.state not in ("out_of_target",):
                anchor_pt = np.array(old_status.world_point, dtype=float)
            else:
                anchor_pt = _panel_world_center(target)
            rel = anchor_pt - origin
            cu = max(-0.5 * u_span, min(0.5 * u_span, float(np.dot(rel, u_axis))))
            cv = max(-0.5 * v_span, min(0.5 * v_span, float(np.dot(rel, v_axis))))
            rebound.params["u"] = round(cu - au, 3)
            rebound.params["v"] = round(cv - av, 3)
            rebound.params["inset"] = round(-float(np.dot(rel, normal)), 3)
        except Exception as exc:  # noqa: BLE001
            _log.debug("rebind auto-projection failed for assoc %s: %s", ref.uid, exc)

    return rebound.to_dict()


def apply_assoc_refs_in_blocks(blocks, *, rebuild_geometry: bool = True) -> list:
    """Пересчитывает ассоциативные отверстия по всем блокам сцены (включая межблочные)."""
    scene_blocks = [b for b in (blocks or []) if b is not None]
    if not scene_blocks:
        return []

    panels: list = []
    seen_panel_ids: set[int] = set()
    all_refs: list[AssocRef] = []

    for blk in scene_blocks:
        raw_refs = list(getattr(blk, "assoc_refs", []) or [])
        norm_refs: list[AssocRef] = []
        for item in raw_refs:
            if isinstance(item, AssocRef):
                norm_refs.append(item)
            elif isinstance(item, dict):
                norm_refs.append(AssocRef.from_dict(item))
        blk.assoc_refs = norm_refs
        all_refs.extend(norm_refs)

        for p in list(getattr(blk, "panels", []) or []):
            if id(p) in seen_panel_ids:
                continue
            seen_panel_ids.add(id(p))
            try:
                p._block = blk
            except Exception as exc:  # noqa: BLE001
                _log.debug("Could not bind _block on panel: %s", exc)
            panels.append(p)

    old_holes_by_id: dict[int, list[tuple]] = {}
    for p in panels:
        old_holes_by_id[id(p)] = [
            hole_geometry(h) for h in (getattr(p, "holes", []) or []) if len(h) >= 6
        ]

        # Надёжный путь: взять manual через joint-helper, затем добавить joint-отверстия из map/tag
        manual = extract_manual_holes(p)
        jmap = getattr(p, "joint_hole_map", None) or {}
        joint_from_map: list[tuple] = []
        for hlist in jmap.values():
            for jh in hlist or []:
                if len(jh) >= 6:
                    joint_from_map.append(tuple(jh) if len(jh) >= 7 else hole_geometry(jh))
        for h in list(getattr(p, "holes", []) or []):
            if len(h) >= 7 and hole_joint_uid(h) and not str(h[6]).startswith("a:"):
                if not any(holes_equal(h, x) for x in joint_from_map):
                    joint_from_map.append(tuple(h))

        p.holes = list(manual) + list(joint_from_map)
        if hasattr(p, "assoc_hole_map"):
            p.assoc_hole_map = {}

    by_uid = {str(getattr(p, "uid", "") or ""): p for p in panels if str(getattr(p, "uid", "") or "")}

    notes: list = []
    for ref in all_refs:
        target = by_uid.get(ref.target_uid)
        source = by_uid.get(ref.source_uid)
        st = evaluate_assoc_ref_panels(target, source, ref)
        if st.severity != "ok":
            notes.append(st.message)
        if st.hole is None or target is None:
            continue
        tagged = tag_assoc_hole(st.hole, ref.uid)
        target.holes.append(tagged)
        amap = getattr(target, "assoc_hole_map", None)
        if amap is None:
            target.assoc_hole_map = {}
            amap = target.assoc_hole_map
        amap.setdefault(ref.uid, []).append(tagged)

    if rebuild_geometry:
        for p in panels:
            cur = [hole_geometry(h) for h in (getattr(p, "holes", []) or []) if len(h) >= 6]
            old = old_holes_by_id.get(id(p), [])
            if len(cur) != len(old) or any(not holes_equal(a, b) for a, b in zip(cur, old, strict=True)):
                p._gl_arrays = None
                if hasattr(p, "rebuild_geometry"):
                    p.rebuild_geometry()

    return notes


def apply_assoc_refs(block, *, rebuild_geometry: bool = True, all_blocks=None) -> list:
    """Пересчитывает отверстия из ``block.assoc_refs`` (с поддержкой межблочных ссылок)."""
    if block is None and not all_blocks:
        return []
    scene_blocks = _resolve_assoc_scene_blocks(block, all_blocks=all_blocks)
    return apply_assoc_refs_in_blocks(scene_blocks, rebuild_geometry=rebuild_geometry)


register_assoc_hooks(coerce_record=lambda r: r if isinstance(r, AssocRef) else AssocRef.from_dict(r), apply_assoc_refs=apply_assoc_refs)
register_assoc_reapply_hook(apply_assoc_refs_in_blocks)
