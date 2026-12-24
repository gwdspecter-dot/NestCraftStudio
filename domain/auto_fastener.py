# -*- coding: utf-8 -*-
"""Авторасстановка крепежа по стыкам выделенных панелей (модель сессии и поиск контактов)."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
from typing import Any
from uuid import uuid4

import numpy as np

from domain.joint import (
    Joint,
    JointRecord,
    apply_joints_in_blocks,
    build_scheme_joint_commit,
    find_double_minifix_joint,
    find_hinge_joint,
    find_joint,
)
from domain.joint_schemes import (
    JointScheme,
    SchemeFastenerPlacement,
    evaluate_scheme_fasteners,
    load_joint_scheme_library,
    scheme_has_cam_fastener,
)
from models.panel import bind_scene_blocks, ensure_root_block

_log = logging.getLogger("nestcraft.auto_fastener")


def _scheme_is_hinge(scheme: JointScheme | None) -> bool:
    if scheme is None:
        return False
    if getattr(scheme.main_fastener, "is_hinge", False):
        return True
    aux = getattr(scheme, "aux_fastener", None)
    return bool(aux is not None and getattr(aux, "is_hinge", False))


def _scheme_is_double_minifix(scheme: JointScheme | None) -> bool:
    if scheme is None:
        return False
    if getattr(scheme.main_fastener, "is_double_minifix", False):
        return True
    aux = getattr(scheme, "aux_fastener", None)
    return bool(aux is not None and getattr(aux, "is_double_minifix", False))


def _find_joint_for_scheme(
    panel_a: Any,
    panel_b: Any,
    scheme: JointScheme | None,
    all_panels: list[Any],
) -> Joint | None:
    """Подбирает геометрический стык пары панелей с учётом типа схемы (обычный / петля / 2-стор. стяжка)."""
    if _scheme_is_hinge(scheme):
        return find_hinge_joint(panel_a, panel_b)
    if _scheme_is_double_minifix(scheme):
        j_dm = find_double_minifix_joint(panel_a, panel_b, all_panels=all_panels)
        if j_dm is not None:
            return j_dm
    return find_joint(panel_a, panel_b)


def build_effective_scheme(
    base_scheme: JointScheme,
    *,
    edge_offset_mm: float | None = None,
    step_multiple_mm: float | None = None,
) -> JointScheme:
    """Возвращает копию схемы с переопределённым отступом от краёв и кратностью шага (мм)."""
    eff = base_scheme.clone()
    if edge_offset_mm is not None:
        val = max(0.0, float(edge_offset_mm))
        eff.edge_offset_mm = val
        eff.edge_offset_percent = False
        if val > 1e-6:
            eff.fix_edge_offset = True
    if step_multiple_mm is not None:
        eff.step_multiple_mm = max(0.0, float(step_multiple_mm))
    return eff


def existing_joint_panel_pairs(blocks: list[Any]) -> set[frozenset[str]]:
    """Возвращает множество неупорядоченных пар ``{uid_a, uid_b}``, где уже стоит крепёж."""
    pairs: set[frozenset[str]] = set()
    for blk in blocks or []:
        for raw in getattr(blk, "joints", None) or []:
            if isinstance(raw, JointRecord):
                ua = str(raw.panel_a_uid or "").strip()
                ub = str(raw.panel_b_uid or "").strip()
            elif isinstance(raw, dict):
                ua = str(raw.get("panel_a_uid") or "").strip()
                ub = str(raw.get("panel_b_uid") or "").strip()
            else:
                continue
            if ua and ub and ua != ub:
                pairs.add(frozenset((ua, ub)))
    return pairs


def _collect_scene_panels(blocks: list[Any]) -> list[Any]:
    out: list[Any] = []
    seen: set[int] = set()
    for blk in blocks or []:
        for p in getattr(blk, "panels", None) or []:
            if p is None or id(p) in seen:
                continue
            if not getattr(p, "visible", True):
                continue
            seen.add(id(p))
            out.append(p)
    return out


def _resolve_target_block(panel_a: Any, panel_b: Any, blocks: list[Any]) -> Any:
    """Выбирает блок для записи JointRecord (общий не-root блок либо корневой блок сцены)."""
    bind_scene_blocks(blocks)
    blk_a = getattr(panel_a, "_block", None)
    blk_b = getattr(panel_b, "_block", None)
    if blk_a is None or blk_b is None:
        for b in blocks:
            panels = getattr(b, "panels", None) or []
            if blk_a is None and panel_a in panels:
                blk_a = b
            if blk_b is None and panel_b in panels:
                blk_b = b
    if blk_a is not None and blk_a is blk_b and not getattr(blk_a, "is_root", False):
        return blk_a
    root = ensure_root_block(blocks)
    bind_scene_blocks(blocks)
    return root


@dataclass
class AutoJointCandidate:
    """Один найденный стык в сессии авторасстановки крепежа."""

    panel_a: Any
    panel_b: Any
    joint: Joint
    uid: str = field(default_factory=lambda: uuid4().hex[:10])
    enabled: bool = True
    compatible: bool = True
    installed: bool = False
    installed_scheme_name: str = ""
    placements: list[SchemeFastenerPlacement] = field(default_factory=list)

    @property
    def pair_key(self) -> frozenset[str]:
        ua = str(getattr(self.panel_a, "uid", "") or id(self.panel_a))
        ub = str(getattr(self.panel_b, "uid", "") or id(self.panel_b))
        return frozenset((ua, ub))

    @property
    def length_mm(self) -> float:
        return max(0.0, float(self.joint.t_max) - float(self.joint.t_min))

    def segment_world(self) -> tuple[np.ndarray, np.ndarray]:
        """Возвращает конечные точки отрезка стыка ``(p0, p1)`` в мировых координатах (мм)."""
        j = self.joint
        s_mid = 0.5 * (float(j.s_min) + float(j.s_max))
        origin = np.asarray(j.origin, dtype=float)
        sdir = np.asarray(j.slide_dir, dtype=float)
        sdir2 = np.asarray(j.slide_dir2, dtype=float)
        p0 = origin + float(j.t_min) * sdir + s_mid * sdir2
        p1 = origin + float(j.t_max) * sdir + s_mid * sdir2
        return p0, p1

    def midpoint_world(self) -> np.ndarray:
        p0, p1 = self.segment_world()
        return 0.5 * (p0 + p1)

    def contact_quad_world(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Возвращает 4 угла прямоугольника соприкосновения панелей в мировых координатах (мм)."""
        j = self.joint
        origin = np.asarray(j.origin, dtype=float)
        sdir = np.asarray(j.slide_dir, dtype=float)
        sdir2 = np.asarray(j.slide_dir2, dtype=float)
        t0 = float(j.t_min)
        t1 = float(j.t_max)
        s0 = float(j.s_min)
        s1 = float(j.s_max)

        n2 = float(np.linalg.norm(sdir2))
        if n2 > 0.5 and abs(s1 - s0) >= 1.0:
            u2 = sdir2 / n2
            lo_s, hi_s = s0, s1
        else:
            ddir = np.asarray(j.drill_dir, dtype=float)
            perp = np.cross(sdir, ddir)
            np_len = float(np.linalg.norm(perp))
            if np_len > 1e-6:
                u2 = perp / np_len
            else:
                u2 = np.array([0.0, 0.0, 1.0], dtype=float)
            mid_s = 0.5 * (s0 + s1)
            lo_s, hi_s = mid_s - 4.0, mid_s + 4.0

        c0 = origin + t0 * sdir + lo_s * u2
        c1 = origin + t1 * sdir + lo_s * u2
        c2 = origin + t1 * sdir + hi_s * u2
        c3 = origin + t0 * sdir + hi_s * u2
        return c0, c1, c2, c3

    def label(self) -> str:
        na = str(getattr(self.panel_a, "name", "") or "Панель A")
        nb = str(getattr(self.panel_b, "name", "") or "Панель B")
        return f"{na} ↔ {nb} ({self.length_mm:.0f} мм)"


def find_auto_joint_candidates(
    selected_panels: list[Any],
    blocks: list[Any],
    *,
    scheme: JointScheme | None = None,
) -> list[AutoJointCandidate]:
    """Находит все незанятые стыки с участием выделенных панелей (с любыми соседями сцены)."""
    sel_list = [p for p in (selected_panels or []) if p is not None and getattr(p, "visible", True)]
    if not sel_list:
        return []
    all_panels = _collect_scene_panels(blocks)
    occupied = existing_joint_panel_pairs(blocks)

    seen_pairs: set[frozenset[int]] = set()
    candidates: list[AutoJointCandidate] = []
    for p_sel in sel_list:
        uid_a = str(getattr(p_sel, "uid", "") or "").strip()
        for p_other in all_panels:
            if p_other is p_sel:
                continue
            id_pair = frozenset((id(p_sel), id(p_other)))
            if id_pair in seen_pairs:
                continue
            seen_pairs.add(id_pair)

            uid_b = str(getattr(p_other, "uid", "") or "").strip()
            if uid_a and uid_b and frozenset((uid_a, uid_b)) in occupied:
                continue

            joint = _find_joint_for_scheme(p_sel, p_other, scheme, all_panels)
            if joint is None:
                continue
            candidates.append(
                AutoJointCandidate(
                    panel_a=joint.panel_a,
                    panel_b=joint.panel_b,
                    joint=joint,
                    enabled=True,
                    installed=False,
                )
            )
    return candidates


def default_auto_fastener_scheme() -> JointScheme | None:
    """Возвращает текущую выбранную или первую схему из библиотеки схем стыков."""
    lib = load_joint_scheme_library()
    if lib.selected_scheme_id:
        sch = lib.get_scheme(lib.selected_scheme_id)
        if sch is not None:
            return sch.clone()
    if lib.schemes:
        return lib.schemes[0].clone()
    return None


class AutoFastenerSession:
    """Транзакционная сессия авторасстановки крепежа на найденных стыках.

    Поддерживает:
    - временное отключение/включение отдельных стыков кликом;
    - смену схемы, отступа от края и кратности шага с живым превью;
    - «Установить»: ставит текущую схему на активные стыки, после чего ранее
      отключённые неустановленные стыки автоматически становятся активными;
    - «Закончить»: ставит текущую схему на оставшиеся активные стыки (отключённые
      пропускаются) и возвращает полный список записей сессии для единого Undo;
    - «Отменить»: полностью откатывает все записи, поставленные в текущей сессии.
    """

    def __init__(
        self,
        selected_panels: list[Any],
        blocks: list[Any],
        *,
        scheme: JointScheme | None = None,
    ) -> None:
        self.selected_panels: list[Any] = list(selected_panels or [])
        self.blocks: list[Any] = blocks if isinstance(blocks, list) else list(blocks or [])
        base_scheme = scheme.clone() if scheme is not None else default_auto_fastener_scheme()
        self.base_scheme: JointScheme | None = base_scheme
        self.edge_offset_mm: float = float(base_scheme.edge_offset_mm) if base_scheme is not None else 50.0
        self._edge_offset_overridden: bool = False
        self.step_multiple_mm: float = float(base_scheme.step_multiple_mm) if base_scheme is not None else 0.0
        self.cam_side: int = -1
        self.candidates: list[AutoJointCandidate] = find_auto_joint_candidates(
            self.selected_panels,
            self.blocks,
            scheme=base_scheme,
        )
        self.committed_records: list[tuple[Any, JointRecord]] = []
        self.recompute_previews()

    def effective_scheme(self) -> JointScheme | None:
        if self.base_scheme is None:
            return None
        return build_effective_scheme(
            self.base_scheme,
            edge_offset_mm=self.edge_offset_mm if self._edge_offset_overridden else None,
            step_multiple_mm=self.step_multiple_mm,
        )

    def set_scheme(
        self,
        scheme: JointScheme | None,
        *,
        sync_params_from_scheme: bool = True,
    ) -> None:
        self.base_scheme = scheme.clone() if scheme is not None else None
        if sync_params_from_scheme and self.base_scheme is not None:
            self.edge_offset_mm = float(self.base_scheme.edge_offset_mm)
            self._edge_offset_overridden = False
            self.step_multiple_mm = float(self.base_scheme.step_multiple_mm)
        self._refresh_pending_joints_for_scheme()
        self.recompute_previews()

    def set_overrides(
        self,
        *,
        edge_offset_mm: float | None = None,
        step_multiple_mm: float | None = None,
    ) -> None:
        if edge_offset_mm is not None:
            self.edge_offset_mm = max(0.0, float(edge_offset_mm))
            self._edge_offset_overridden = True
        if step_multiple_mm is not None:
            self.step_multiple_mm = max(0.0, float(step_multiple_mm))
        self.recompute_previews()

    def set_cam_side(self, side: int) -> None:
        """Задаёт пласть установки чашки стяжки (``-1`` — базовая, ``+1`` — противоположная)."""
        self.cam_side = 1 if int(side) > 0 else -1

    def flip_cam_side(self) -> int:
        """Переворачивает пласть установки чашки стяжки на противоположную."""
        self.cam_side = -1 if int(self.cam_side) > 0 else 1
        return self.cam_side

    def has_cam_fastener(self) -> bool:
        """True, если в текущей схеме используется эксцентриковая или двухсторонняя стяжка."""
        if scheme_has_cam_fastener(self.base_scheme):
            return True
        for cand in self.candidates:
            for pl in cand.placements:
                if getattr(pl, "double_minifix_params", None):
                    return True
                if (
                    getattr(pl, "cam_diameter", None)
                    and getattr(pl, "cam_depth", None)
                    and getattr(pl, "cam_offset_x", None)
                ):
                    return True
        return False

    def _refresh_pending_joints_for_scheme(self) -> None:
        """Обновляет геометрию неустановленных стыков и доискивает новые пары при смене типа схемы."""
        all_panels = _collect_scene_panels(self.blocks)
        existing_pairs: set[frozenset[str]] = set()
        for cand in self.candidates:
            existing_pairs.add(cand.pair_key)
            if cand.installed:
                continue
            new_j = _find_joint_for_scheme(cand.panel_a, cand.panel_b, self.base_scheme, all_panels)
            if new_j is not None:
                cand.joint = new_j
                cand.panel_a = new_j.panel_a
                cand.panel_b = new_j.panel_b
                cand.compatible = True
            else:
                cand.compatible = False
                cand.placements = []

        # Если новая схема (например, петли с зазором 2 мм или 2-стор. стяжка) находит ранее
        # не найденные стыки среди выделенных панелей — добавляем их в список кандидатов.
        if self.base_scheme is not None:
            fresh = find_auto_joint_candidates(self.selected_panels, self.blocks, scheme=self.base_scheme)
            for cand in fresh:
                if cand.pair_key not in existing_pairs:
                    self.candidates.append(cand)
                    existing_pairs.add(cand.pair_key)

    def recompute_previews(self) -> None:
        eff = self.effective_scheme()
        for cand in self.candidates:
            if cand.installed or not cand.compatible or eff is None:
                cand.placements = []
                continue
            cand.placements = evaluate_scheme_fasteners(cand.joint, eff)

    def pending_candidates(self) -> list[AutoJointCandidate]:
        return [c for c in self.candidates if not c.installed and c.compatible]

    def active_candidates(self) -> list[AutoJointCandidate]:
        return [c for c in self.candidates if not c.installed and c.compatible and c.enabled]

    def disabled_candidates(self) -> list[AutoJointCandidate]:
        return [c for c in self.candidates if not c.installed and c.compatible and not c.enabled]

    def installed_candidates(self) -> list[AutoJointCandidate]:
        return [c for c in self.candidates if c.installed]

    def get_candidate(self, uid: str) -> AutoJointCandidate | None:
        target = str(uid or "").strip()
        for cand in self.candidates:
            if cand.uid == target:
                return cand
        return None

    def toggle_candidate(self, uid: str) -> AutoJointCandidate | None:
        """Переключает активность неустановленного стыка (отключить ↔ включить)."""
        cand = self.get_candidate(uid)
        if cand is None or cand.installed or not cand.compatible:
            return None
        cand.enabled = not cand.enabled
        return cand

    def apply_active_batch(self, *, reactivate_disabled: bool = True) -> tuple[int, list[str]]:
        """Устанавливает текущую схему на все активные неустановленные стыки.

        Если ``reactivate_disabled=True`` (кнопка «Установить»), все ранее отключённые
        неустановленные стыки после установки становятся активными, чтобы на них можно
        было сразу назначить другую схему.
        """
        eff = self.effective_scheme()
        if eff is None:
            return 0, ["Схема стыка не выбрана"]

        active = self.active_candidates()
        if not active:
            return 0, []

        installed_now = 0
        warnings: list[str] = []
        eff_cam_side = self.cam_side if self.has_cam_fastener() else None
        for cand in active:
            rec, _placements, _ha, _hb, j_issues = build_scheme_joint_commit(
                cand.joint,
                eff,
                cam_side=eff_cam_side,
            )
            if rec is None:
                warnings.append(f"{cand.label()}: схема «{eff.name}» не дала точек крепежа")
                continue
            target_block = _resolve_target_block(cand.panel_a, cand.panel_b, self.blocks)
            if not hasattr(target_block, "joints") or target_block.joints is None:
                target_block.joints = []
            target_block.joints.append(rec)
            self.committed_records.append((target_block, rec))
            cand.installed = True
            cand.installed_scheme_name = str(eff.name or "")
            cand.placements = []
            installed_now += 1
            for iss in j_issues:
                if hasattr(iss, "format_line"):
                    warnings.append(iss.format_line())

        if installed_now > 0:
            apply_joints_in_blocks(self.blocks)

        if reactivate_disabled:
            for cand in self.candidates:
                if not cand.installed and not cand.enabled:
                    cand.enabled = True

        self.recompute_previews()
        return installed_now, warnings

    def finish(self) -> tuple[list[tuple[Any, JointRecord]], int, list[str]]:
        """Устанавливает оставшиеся активные стыки (отключённые пропускаются) и завершает сессию."""
        added_now, warnings = self.apply_active_batch(reactivate_disabled=False)
        return list(self.committed_records), added_now, warnings

    def cancel(self) -> int:
        """Полностью откатывает все стыки, установленные в рамках этой сессии."""
        reverted = len(self.committed_records)
        if not self.committed_records:
            return 0
        uids_by_block: dict[int, set[str]] = {}
        blocks_by_id: dict[int, Any] = {}
        for blk, rec in self.committed_records:
            if blk is None:
                continue
            bid = id(blk)
            blocks_by_id[bid] = blk
            uids_by_block.setdefault(bid, set()).add(str(rec.uid))
        for bid, uids in uids_by_block.items():
            blk = blocks_by_id[bid]
            if hasattr(blk, "joints") and blk.joints is not None:
                blk.joints = [
                    jr for jr in blk.joints if str(getattr(jr, "uid", "")) not in uids
                ]
        self.committed_records.clear()
        for cand in self.candidates:
            cand.installed = False
            cand.installed_scheme_name = ""
        apply_joints_in_blocks(self.blocks)
        return reverted
