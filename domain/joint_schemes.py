# -*- coding: utf-8 -*-
"""Библиотека, встроенные пресеты, персистентность и фасад схем крепежа по стыку."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from domain.joint_schemes_eval import (
    _apply_step_multiple,
    compute_scheme_aux_positions_t,
    compute_scheme_main_positions_t,
    evaluate_scheme_fasteners,
    resolve_scheme_fastener_ref,
    scheme_has_cam_fastener,
)
from domain.joint_schemes_models import (
    DEFAULT_LENGTH_TABLE_ROWS,
    FastenerRef,
    JointScheme,
    JointSchemeGroup,
    LengthCountRule,
    SCHEME_TYPE_LABELS,
    SCHEME_TYPE_ORDER,
    SchemeFastenerPlacement,
    _CENTER_EPS_MM,
    _LENGTH_EPS_MM,
    _MIN_EDGE_CLEARANCE_MM,
    _MIN_HOLE_WALL_MM,
    _safe_float,
    _safe_int,
    _safe_opt_nonneg_float,
    _safe_opt_pos_float,
    validate_joint_scheme,
)
from domain.ports import get_workspace_subdir

_log = logging.getLogger("nestcraft.joint_schemes")

__all__ = [
    "DEFAULT_LENGTH_TABLE_ROWS", "FastenerRef", "JointScheme", "JointSchemeGroup",
    "JointSchemeLibrary", "LengthCountRule", "SCHEME_TYPE_LABELS", "SCHEME_TYPE_ORDER",
    "SchemeFastenerPlacement", "_CENTER_EPS_MM", "_LENGTH_EPS_MM",
    "_MIN_EDGE_CLEARANCE_MM", "_MIN_HOLE_WALL_MM", "_apply_step_multiple",
    "_safe_float", "_safe_int", "_safe_opt_nonneg_float", "_safe_opt_pos_float",
    "compute_scheme_aux_positions_t", "compute_scheme_main_positions_t",
    "default_constructor_fastener_ref", "default_joint_scheme_library",
    "evaluate_scheme_fasteners", "get_joint_scheme_by_id", "load_joint_scheme_library",
    "reset_joint_scheme_library", "resolve_scheme_fastener_ref",
    "save_joint_scheme_library", "scheme_has_cam_fastener", "validate_joint_scheme",
]


# ── Дерево групп и библиотека схем стыков ───────────────────────────────────


class JointSchemeLibrary:
    """Хранилище дерева групп/подгрупп и пресетов схем стыков."""

    def __init__(
        self,
        groups: list[JointSchemeGroup] | None = None,
        schemes: list[JointScheme] | None = None,
        selected_scheme_id: str = "",
    ) -> None:
        self.groups: list[JointSchemeGroup] = [g.clone() for g in (groups or [])]
        self.schemes: list[JointScheme] = [s.clone() for s in (schemes or [])]
        self.selected_scheme_id: str = str(selected_scheme_id or "")
        self._normalize()

    def _normalize(self) -> None:
        if not self.groups:
            self.groups.append(JointSchemeGroup(id="grp_default", name="Схемы стыков", is_builtin=True))
        group_ids = {g.id for g in self.groups}
        for g in self.groups:
            if g.parent_id is not None and (g.parent_id not in group_ids or g.parent_id == g.id):
                g.parent_id = None
        fallback_gid = self.groups[0].id
        for s in self.schemes:
            if not s.group_id or s.group_id not in group_ids:
                s.group_id = fallback_gid
        if self.selected_scheme_id and self.get_scheme(self.selected_scheme_id) is None:
            self.selected_scheme_id = self.schemes[0].id if self.schemes else ""
        elif not self.selected_scheme_id and self.schemes:
            self.selected_scheme_id = self.schemes[0].id

    def get_group(self, group_id: str) -> JointSchemeGroup | None:
        gid = str(group_id or "").strip()
        for g in self.groups:
            if g.id == gid:
                return g
        return None

    def list_child_groups(self, parent_id: str | None = None) -> list[JointSchemeGroup]:
        pid = str(parent_id or "").strip() if parent_id is not None else None
        if pid == "":
            pid = None
        children = [g for g in self.groups if g.parent_id == pid]
        children.sort(key=lambda g: (g.sort_order, g.name.lower()))
        return children

    def list_schemes_in_group(self, group_id: str) -> list[JointScheme]:
        gid = str(group_id or "").strip()
        return [s for s in self.schemes if s.group_id == gid]

    def get_scheme(self, scheme_id: str) -> JointScheme | None:
        sid = str(scheme_id or "").strip()
        for s in self.schemes:
            if s.id == sid:
                return s
        return None

    def find_schemes(self, query: str) -> list[JointScheme]:
        q = str(query or "").strip().lower()
        if not q:
            return list(self.schemes)
        out: list[JointScheme] = []
        for s in self.schemes:
            haystack = " ".join(
                [
                    s.name,
                    s.main_fastener.name,
                    s.main_fastener.article,
                    s.aux_fastener.name if s.has_aux_fastener() and s.aux_fastener else "",
                    s.aux_fastener.article if s.has_aux_fastener() and s.aux_fastener else "",
                ]
            ).lower()
            if q in haystack:
                out.append(s)
        return out

    def add_group(self, name: str, parent_id: str | None = None) -> JointSchemeGroup:
        clean_name = str(name or "").strip() or "Новая группа"
        pid = str(parent_id or "").strip() if parent_id is not None else None
        if pid and self.get_group(pid) is None:
            pid = None
        siblings = self.list_child_groups(pid)
        order = max((g.sort_order for g in siblings), default=-1) + 1
        grp = JointSchemeGroup(name=clean_name, parent_id=pid, sort_order=order)
        self.groups.append(grp)
        return grp

    def rename_group(self, group_id: str, new_name: str) -> bool:
        grp = self.get_group(group_id)
        clean = str(new_name or "").strip()
        if grp is None or not clean:
            return False
        grp.name = clean
        return True

    def _collect_subtree_group_ids(self, root_gid: str) -> set[str]:
        collected: set[str] = set()
        stack = [root_gid]
        while stack:
            cur = stack.pop()
            if cur in collected:
                continue
            collected.add(cur)
            for child in self.list_child_groups(cur):
                stack.append(child.id)
        return collected

    def delete_group(self, group_id: str) -> bool:
        """Удаляет группу вместе с её подгруппами и схемами (кроме последней оставшейся группы)."""
        grp = self.get_group(group_id)
        if grp is None:
            return False
        subtree = self._collect_subtree_group_ids(grp.id)
        remaining_groups = [g for g in self.groups if g.id not in subtree]
        if not remaining_groups:
            return False
        self.groups = remaining_groups
        self.schemes = [s for s in self.schemes if s.group_id not in subtree]
        self._normalize()
        return True

    def add_scheme(self, scheme: JointScheme) -> JointScheme:
        item = scheme.clone(new_id=False)
        if not item.group_id or self.get_group(item.group_id) is None:
            item.group_id = self.groups[0].id
        if self.get_scheme(item.id) is not None:
            item = item.clone(new_id=True)
        self.schemes.append(item)
        self.selected_scheme_id = item.id
        return item

    def duplicate_scheme(self, scheme_id: str) -> JointScheme | None:
        src = self.get_scheme(scheme_id)
        if src is None:
            return None
        dup = src.clone(new_id=True)
        dup.name = f"{src.name} (копия)"
        self.schemes.append(dup)
        self.selected_scheme_id = dup.id
        return dup

    def update_scheme(self, scheme: JointScheme) -> bool:
        for idx, existing in enumerate(self.schemes):
            if existing.id == scheme.id:
                updated = scheme.clone(new_id=False)
                if not updated.group_id or self.get_group(updated.group_id) is None:
                    updated.group_id = existing.group_id
                self.schemes[idx] = updated
                return True
        return False

    def move_scheme(self, scheme_id: str, target_group_id: str) -> bool:
        sch = self.get_scheme(scheme_id)
        grp = self.get_group(target_group_id)
        if sch is None or grp is None:
            return False
        sch.group_id = grp.id
        return True

    def delete_scheme(self, scheme_id: str) -> bool:
        sid = str(scheme_id or "").strip()
        before = len(self.schemes)
        self.schemes = [s for s in self.schemes if s.id != sid]
        if len(self.schemes) == before:
            return False
        self._normalize()
        return True

    def clone(self) -> "JointSchemeLibrary":
        return JointSchemeLibrary(
            groups=self.groups,
            schemes=self.schemes,
            selected_scheme_id=self.selected_scheme_id,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "selected_scheme_id": self.selected_scheme_id,
            "groups": [g.to_dict() for g in self.groups],
            "schemes": [s.to_dict() for s in self.schemes],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "JointSchemeLibrary":
        if not isinstance(data, dict):
            return default_joint_scheme_library()
        raw_groups = data.get("groups")
        raw_schemes = data.get("schemes")
        if not isinstance(raw_groups, list) or not raw_groups:
            return default_joint_scheme_library()
        groups = [JointSchemeGroup.from_dict(g) for g in raw_groups if isinstance(g, dict)]
        schemes = (
            [JointScheme.from_dict(s) for s in raw_schemes if isinstance(s, dict)]
            if isinstance(raw_schemes, list)
            else []
        )
        return cls(
            groups=groups,
            schemes=schemes,
            selected_scheme_id=str(data.get("selected_scheme_id") or ""),
        )


def _std_rules(pairs: list[tuple[float, int]]) -> list[LengthCountRule]:
    rules = [LengthCountRule(float(length), int(cnt)) for length, cnt in pairs]
    while len(rules) < DEFAULT_LENGTH_TABLE_ROWS:
        rules.append(LengthCountRule(0.0, 0))
    return rules


def default_constructor_fastener_ref(panel_thickness: float = 16.0) -> FastenerRef:
    """Возвращает ссылку на первую параметрическую фурнитуру из Конструктора (без Библиотеки материалов)."""
    from domain.fastener_constructor import default_confirmat_rows, list_constructor_fasteners

    ctor_items = list_constructor_fasteners(
        confirmat_rows=default_confirmat_rows(),
        panel_thickness=panel_thickness,
    )
    raw = ctor_items[0]
    d1 = _safe_float(raw.get("drill_face_diameter", raw.get("d1", 8.0)), 8.0)
    d2 = _safe_float(raw.get("drill_edge_diameter", raw.get("d2", 5.0)), 5.0)
    h_edge = _safe_float(raw.get("drill_edge_depth", raw.get("depth", 38.0)), 38.0)
    return FastenerRef(
        fastener_id=str(raw.get("fastener_id") or "ctor_conf_1"),
        name=str(raw.get("name") or "Конфирмат 7×50 мм, Zn"),
        article="",
        diameter=d1,
        depth=h_edge,
        drill_face_diameter=d1,
        drill_edge_diameter=d2,
        drill_edge_depth=h_edge,
    )


def default_joint_scheme_library() -> JointSchemeLibrary:
    """Создаёт встроенную библиотеку групп, подгрупп и типовых схем стыков на базе Конструктора фурнитуры."""
    groups = [
        JointSchemeGroup(id="grp_confirmat", name="Конфирматы", parent_id=None, is_builtin=True, sort_order=0),
        JointSchemeGroup(id="grp_confirmat_16", name="Плита 16 мм", parent_id="grp_confirmat", is_builtin=True, sort_order=0),
        JointSchemeGroup(id="grp_confirmat_18", name="Плита 18–22 мм", parent_id="grp_confirmat", is_builtin=True, sort_order=1),
    ]

    conf_16 = default_constructor_fastener_ref(panel_thickness=16.0)
    conf_18 = default_constructor_fastener_ref(panel_thickness=18.0)

    schemes = [
        JointScheme(
            id="sch_conf_16_sym50",
            group_id="grp_confirmat_16",
            name="Конфирмат 16 мм., (симетр.-50 мм.)",
            main_fastener=conf_16.clone(),
            aux_fastener=None,
            save_model_in_scheme=False,
            scheme_type="symmetric",
            edge_offset_mm=50.0,
            edge_offset_percent=False,
            fix_edge_offset=True,
            aux_offset_mm=32.0,
            aux_symmetric_pair=False,
            min_joint_length_mm=20.0,
            min_joint_width_mm=0.0,
            length_rules=_std_rules([(700, 2), (1400, 3), (2100, 4), (2800, 5), (80, 1)]),
            is_builtin=True,
        ),
        JointScheme(
            id="sch_conf_16_uniform",
            group_id="grp_confirmat_16",
            name="Конфирмат 16 мм., (равномерная)",
            main_fastener=conf_16.clone(),
            aux_fastener=None,
            save_model_in_scheme=False,
            scheme_type="uniform",
            edge_offset_mm=50.0,
            edge_offset_percent=False,
            fix_edge_offset=False,
            aux_offset_mm=32.0,
            aux_symmetric_pair=False,
            min_joint_length_mm=20.0,
            min_joint_width_mm=0.0,
            length_rules=_std_rules([(700, 2), (1400, 3), (2100, 4), (2800, 5), (80, 1)]),
            is_builtin=True,
        ),
        JointScheme(
            id="sch_conf_18_sym64",
            group_id="grp_confirmat_18",
            name="Конфирмат 18 мм., (симетр.-64 мм.)",
            main_fastener=conf_18.clone(),
            aux_fastener=None,
            save_model_in_scheme=False,
            scheme_type="symmetric",
            edge_offset_mm=64.0,
            edge_offset_percent=False,
            fix_edge_offset=True,
            aux_offset_mm=32.0,
            aux_symmetric_pair=False,
            min_joint_length_mm=30.0,
            min_joint_width_mm=16.0,
            length_rules=_std_rules([(700, 2), (1400, 3), (2100, 4), (2800, 5), (100, 1)]),
            is_builtin=True,
        ),
    ]

    return JointSchemeLibrary(
        groups=groups,
        schemes=schemes,
        selected_scheme_id="sch_conf_16_sym50",
    )


# ── Персистентность библиотеки схем стыков ──────────────────────────────────

_SESSION_LIBRARY: JointSchemeLibrary | None = None


def _schemes_storage_file(custom_path: Path | None = None) -> Path:
    if custom_path is not None:
        return Path(custom_path)
    return get_workspace_subdir("fasteners") / "joint_schemes.json"


def load_joint_scheme_library(custom_path: Path | None = None) -> JointSchemeLibrary:
    """Загружает библиотеку схем стыков из JSON или возвращает встроенную по умолчанию."""
    global _SESSION_LIBRARY
    target = _schemes_storage_file(custom_path)
    if target.is_file():
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            lib = JointSchemeLibrary.from_dict(raw)
            if custom_path is None:
                _SESSION_LIBRARY = lib.clone()
            return lib
        except Exception:  # noqa: BLE001 — граница JSON I/O пользовательского файла
            _log.warning("Не удалось загрузить библиотеку схем стыков %s", target, exc_info=True)

    if custom_path is None and _SESSION_LIBRARY is not None:
        return _SESSION_LIBRARY.clone()

    lib = default_joint_scheme_library()
    if custom_path is None:
        _SESSION_LIBRARY = lib.clone()
    return lib


def save_joint_scheme_library(
    library: JointSchemeLibrary,
    custom_path: Path | None = None,
) -> None:
    """Атомарно сохраняет библиотеку схем стыков на диск (через временный файл)."""
    global _SESSION_LIBRARY
    clean = library.clone()
    if custom_path is None:
        _SESSION_LIBRARY = clean.clone()

    target = _schemes_storage_file(custom_path)
    payload = json.dumps(clean.to_dict(), ensure_ascii=False, indent=2)
    tmp_path = target.with_suffix(".json.tmp")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp_path.write_text(payload, encoding="utf-8")
        tmp_path.replace(target)
    except Exception:  # noqa: BLE001 — граница JSON I/O пользовательского файла
        _log.warning("Не удалось сохранить библиотеку схем стыков %s", target, exc_info=True)


def reset_joint_scheme_library(custom_path: Path | None = None) -> JointSchemeLibrary:
    """Сбрасывает библиотеку схем стыков к встроенным пресетам и удаляет пользовательский файл."""
    global _SESSION_LIBRARY
    target = _schemes_storage_file(custom_path)
    if target.is_file():
        try:
            target.unlink()
        except OSError:
            _log.warning("Не удалось удалить файл библиотеки схем стыков %s", target, exc_info=True)
    lib = default_joint_scheme_library()
    if custom_path is None:
        _SESSION_LIBRARY = lib.clone()
    return lib


def get_joint_scheme_by_id(scheme_id: str, custom_path: Path | None = None) -> JointScheme | None:
    """Находит схему стыка по её ``id`` в текущей библиотеке."""
    sid = str(scheme_id or "").strip()
    if not sid:
        return None
    lib = load_joint_scheme_library(custom_path=custom_path)
    sch = lib.get_scheme(sid)
    return sch.clone() if sch is not None else None


def clear_joint_schemes_session_cache() -> None:
    """Сбрасывает in-memory кэш библиотеки схем стыков (например, при смене рабочей папки)."""
    global _SESSION_LIBRARY
    _SESSION_LIBRARY = None
