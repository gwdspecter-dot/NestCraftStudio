# -*- coding: utf-8 -*-
"""Модели данных, правила длины и валидация схем крепежа по стыку."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any
from uuid import uuid4


SCHEME_TYPE_LABELS: dict[str, str] = {
    "symmetric": "Симметричная",
    "uniform": "Равномерная",
    "from_start": "От начала стыка",
    "from_end": "От конца стыка",
}
SCHEME_TYPE_ORDER: tuple[str, ...] = ("symmetric", "uniform", "from_start", "from_end")
DEFAULT_LENGTH_TABLE_ROWS: int = 8

_MIN_EDGE_CLEARANCE_MM: float = 3.0
_MIN_HOLE_WALL_MM: float = 2.0
_CENTER_EPS_MM: float = 1e-3
_LENGTH_EPS_MM: float = 1e-6


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        v = float(value)
        return v if math.isfinite(v) else float(default)
    except (TypeError, ValueError):
        return float(default)


def _safe_opt_pos_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    v = _safe_float(value, 0.0)
    return v if v > 1e-6 else None


def _safe_opt_nonneg_float(value: Any) -> float | None:
    """Преобразует числовое значение с сохранением явного ``0.0`` (отключение отверстия)."""
    if value is None or value == "":
        return None
    v = _safe_float(value, -1.0)
    return max(0.0, v) if v >= 0.0 else None


def _safe_opt_float(value: Any) -> float | None:
    """Преобразует знаковое конечное число с сохранением ``0.0`` и отрицательных значений."""
    if value is None or value == "":
        return None
    try:
        v = float(value)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(default)


@dataclass
class LengthCountRule:
    """Строка таблицы «Количество основной фурнитуры на длину стыка» (единицы: мм, шт)."""

    max_length_mm: float = 0.0
    count: int = 0

    def __post_init__(self) -> None:
        self.max_length_mm = max(0.0, _safe_float(self.max_length_mm, 0.0))
        self.count = max(0, _safe_int(self.count, 0))

    @property
    def is_active(self) -> bool:
        return self.max_length_mm > _LENGTH_EPS_MM and self.count > 0

    def clone(self) -> "LengthCountRule":
        return LengthCountRule(self.max_length_mm, self.count)

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_length_mm": float(self.max_length_mm),
            "count": int(self.count),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | "LengthCountRule") -> "LengthCountRule":
        if isinstance(data, cls):
            return data.clone()
        if not isinstance(data, dict):
            return cls()
        return cls(
            max_length_mm=_safe_float(data.get("max_length_mm", data.get("length", 0.0)), 0.0),
            count=_safe_int(data.get("count", 0), 0),
        )


@dataclass
class FastenerRef:
    """Ссылка на фурнитуру (основную или дополнительную) с опциональными параметрами сверления (мм)."""

    fastener_id: str = ""
    name: str = ""
    article: str = ""
    diameter: float = 0.0
    depth: float = 0.0
    drill_face_diameter: float | None = None
    drill_face_depth: float | None = None
    drill_edge_diameter: float | None = None
    drill_edge_depth: float | None = None
    drill_butt_depth: float | None = None
    cam_diameter: float | None = None
    cam_depth: float | None = None
    cam_offset_x: float | None = None
    edge_offset_y: float | None = None
    face_offset_a: float | None = None
    shelf_pin_offset_y: float | None = None
    hinge_params: dict[str, float] | None = None
    corner_bracket_params: dict[str, Any] | None = None
    double_minifix_params: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        self.fastener_id = str(self.fastener_id or "").strip()
        self.name = str(self.name or "").strip()
        self.article = str(self.article or "").strip()
        self.diameter = max(0.0, _safe_float(self.diameter, 0.0))
        self.depth = max(0.0, _safe_float(self.depth, 0.0))
        self.drill_face_diameter = _safe_opt_nonneg_float(self.drill_face_diameter)
        self.drill_face_depth = _safe_opt_nonneg_float(self.drill_face_depth)
        self.drill_edge_diameter = _safe_opt_nonneg_float(self.drill_edge_diameter)
        self.drill_edge_depth = _safe_opt_nonneg_float(self.drill_edge_depth)
        self.drill_butt_depth = _safe_opt_nonneg_float(self.drill_butt_depth)
        self.cam_diameter = _safe_opt_pos_float(self.cam_diameter)
        self.cam_depth = _safe_opt_pos_float(self.cam_depth)
        self.cam_offset_x = _safe_opt_pos_float(self.cam_offset_x)
        self.edge_offset_y = _safe_opt_pos_float(self.edge_offset_y)
        if self.face_offset_a is not None:
            v = _safe_float(self.face_offset_a, 0.0)
            self.face_offset_a = v if abs(v) > 1e-9 else None
        self.shelf_pin_offset_y = _safe_opt_float(self.shelf_pin_offset_y)
        if isinstance(self.hinge_params, dict) and self.hinge_params:
            self.hinge_params = {
                str(k).lower().strip(): max(0.0, _safe_float(v, 0.0))
                for k, v in self.hinge_params.items()
                if str(k).strip()
            }
        else:
            self.hinge_params = None
        if isinstance(self.corner_bracket_params, dict) and self.corner_bracket_params:
            clean_cb: dict[str, Any] = {}
            for k, v in self.corner_bracket_params.items():
                key = str(k).lower().strip()
                if not key:
                    continue
                if key == "swap_wings":
                    clean_cb[key] = bool(v)
                elif key == "bracket_side":
                    iv = int(_safe_float(v, 0.0))
                    clean_cb[key] = 1 if iv > 0 else (-1 if iv < 0 else 0)
                else:
                    clean_cb[key] = max(0.0, _safe_float(v, 0.0))
            self.corner_bracket_params = clean_cb or None
        else:
            self.corner_bracket_params = None
        if isinstance(self.double_minifix_params, dict) and self.double_minifix_params:
            clean_dm: dict[str, Any] = {}
            for k, v in self.double_minifix_params.items():
                key = str(k).lower().strip()
                if not key:
                    continue
                if key == "cam_side":
                    iv = int(_safe_float(v, 0.0))
                    clean_dm[key] = 1 if iv > 0 else (-1 if iv < 0 else 0)
                else:
                    clean_dm[key] = max(0.0, _safe_float(v, 0.0))
            self.double_minifix_params = clean_dm or None
        else:
            self.double_minifix_params = None

    @property
    def is_empty(self) -> bool:
        return not (self.fastener_id or self.name)

    @property
    def is_hinge(self) -> bool:
        """True, если ссылка указывает на мебельную петлю."""
        return bool(self.hinge_params) or self.fastener_id.startswith("ctor_hinge_")

    @property
    def is_shelf_pin(self) -> bool:
        """True, если ссылка указывает на полкодержатель."""
        return self.shelf_pin_offset_y is not None or self.fastener_id.startswith("ctor_shelf_pin_")

    @property
    def is_corner_bracket(self) -> bool:
        """True, если ссылка указывает на мебельный уголок."""
        return bool(self.corner_bracket_params) or self.fastener_id.startswith("ctor_corner_bracket_")

    @property
    def is_double_minifix(self) -> bool:
        """True, если ссылка указывает на двухстороннюю стяжку."""
        return bool(self.double_minifix_params) or self.fastener_id.startswith("ctor_double_minifix_")

    def effective_diameter(self, fallback: float = 7.0) -> float:
        if self.hinge_params:
            d = _safe_float(self.hinge_params.get("d"), 0.0)
            if d > 0:
                return d
        if self.corner_bracket_params:
            d = max(
                _safe_float(self.corner_bracket_params.get("d1"), 0.0),
                _safe_float(self.corner_bracket_params.get("d2"), 0.0),
            )
            if d > 0:
                return d
        if self.double_minifix_params:
            d = _safe_float(self.double_minifix_params.get("d"), 0.0)
            if d > 0:
                return d
        if self.drill_face_diameter is not None and self.drill_face_diameter > 0:
            return float(self.drill_face_diameter)
        if self.diameter > 0:
            return float(self.diameter)
        if self.drill_edge_diameter is not None and self.drill_edge_diameter > 0:
            return float(self.drill_edge_diameter)
        return float(fallback)

    def effective_depth(self, fallback: float = 42.0) -> float:
        if self.hinge_params:
            h = _safe_float(self.hinge_params.get("h"), 0.0)
            if h > 0:
                return h
        if self.corner_bracket_params:
            h = max(
                _safe_float(self.corner_bracket_params.get("h1"), 0.0),
                _safe_float(self.corner_bracket_params.get("h2"), 0.0),
            )
            if h > 0:
                return h
        if self.double_minifix_params:
            h = _safe_float(self.double_minifix_params.get("h"), 0.0)
            if h > 0:
                return h
        if self.drill_edge_depth is not None and self.drill_edge_depth > 0:
            return float(self.drill_edge_depth)
        if self.depth > 0:
            return float(self.depth)
        if self.drill_face_depth is not None and self.drill_face_depth > 0:
            return float(self.drill_face_depth)
        return float(fallback)

    def display_label(self) -> str:
        """Форматированная подпись как в БАЗИС: «Имя (Артикул ...)» или «(отсутствует)»."""
        if self.is_empty:
            return "(отсутствует)"
        base = self.name or self.fastener_id
        if self.article:
            return f"{base} (Артикул {self.article})"
        return base

    def clone(self) -> "FastenerRef":
        return FastenerRef(
            fastener_id=self.fastener_id,
            name=self.name,
            article=self.article,
            diameter=self.diameter,
            depth=self.depth,
            drill_face_diameter=self.drill_face_diameter,
            drill_face_depth=self.drill_face_depth,
            drill_edge_diameter=self.drill_edge_diameter,
            drill_edge_depth=self.drill_edge_depth,
            drill_butt_depth=self.drill_butt_depth,
            cam_diameter=self.cam_diameter,
            cam_depth=self.cam_depth,
            cam_offset_x=self.cam_offset_x,
            edge_offset_y=self.edge_offset_y,
            face_offset_a=self.face_offset_a,
            shelf_pin_offset_y=self.shelf_pin_offset_y,
            hinge_params=dict(self.hinge_params) if self.hinge_params else None,
            corner_bracket_params=dict(self.corner_bracket_params) if self.corner_bracket_params else None,
            double_minifix_params=dict(self.double_minifix_params) if self.double_minifix_params else None,
        )

    def to_dict(self, *, include_model_params: bool = True) -> dict[str, Any]:
        out: dict[str, Any] = {
            "fastener_id": self.fastener_id,
            "name": self.name,
            "article": self.article,
        }
        if include_model_params:
            if self.diameter > 0:
                out["diameter"] = float(self.diameter)
            if self.depth > 0:
                out["depth"] = float(self.depth)
            if self.drill_face_diameter is not None:
                out["drill_face_diameter"] = float(self.drill_face_diameter)
            if self.drill_face_depth is not None:
                out["drill_face_depth"] = float(self.drill_face_depth)
            if self.drill_edge_diameter is not None:
                out["drill_edge_diameter"] = float(self.drill_edge_diameter)
            if self.drill_edge_depth is not None:
                out["drill_edge_depth"] = float(self.drill_edge_depth)
            if self.drill_butt_depth is not None:
                out["drill_butt_depth"] = float(self.drill_butt_depth)
            if self.cam_diameter is not None:
                out["cam_diameter"] = float(self.cam_diameter)
            if self.cam_depth is not None:
                out["cam_depth"] = float(self.cam_depth)
            if self.cam_offset_x is not None:
                out["cam_offset_x"] = float(self.cam_offset_x)
            if self.edge_offset_y is not None:
                out["edge_offset_y"] = float(self.edge_offset_y)
            if self.face_offset_a is not None:
                out["face_offset_a"] = float(self.face_offset_a)
            if self.shelf_pin_offset_y is not None:
                out["shelf_pin_offset_y"] = float(self.shelf_pin_offset_y)
            if self.hinge_params:
                out["hinge_params"] = dict(self.hinge_params)
            if self.corner_bracket_params:
                out["corner_bracket_params"] = dict(self.corner_bracket_params)
            if self.double_minifix_params:
                out["double_minifix_params"] = dict(self.double_minifix_params)
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any] | "FastenerRef" | None) -> "FastenerRef | None":
        if data is None:
            return None
        if isinstance(data, cls):
            return None if data.is_empty else data.clone()
        if not isinstance(data, dict):
            return None
        raw_hp = data.get("hinge_params")
        raw_cb = data.get("corner_bracket_params")
        raw_dm = data.get("double_minifix_params")
        ref = cls(
            fastener_id=str(data.get("fastener_id") or ""),
            name=str(data.get("name") or ""),
            article=str(data.get("article") or data.get("sku") or ""),
            diameter=_safe_float(data.get("diameter"), 0.0),
            depth=_safe_float(data.get("depth"), 0.0),
            drill_face_diameter=data.get("drill_face_diameter", data.get("d1")),
            drill_face_depth=data.get("drill_face_depth"),
            drill_edge_diameter=data.get("drill_edge_diameter", data.get("d2")),
            drill_edge_depth=data.get("drill_edge_depth"),
            drill_butt_depth=data.get("drill_butt_depth"),
            cam_diameter=data.get("cam_diameter"),
            cam_depth=data.get("cam_depth"),
            cam_offset_x=data.get("cam_offset_x"),
            edge_offset_y=data.get("edge_offset_y"),
            face_offset_a=data.get("face_offset_a"),
            shelf_pin_offset_y=data.get("shelf_pin_offset_y"),
            hinge_params=dict(raw_hp) if isinstance(raw_hp, dict) else None,
            corner_bracket_params=dict(raw_cb) if isinstance(raw_cb, dict) else None,
            double_minifix_params=dict(raw_dm) if isinstance(raw_dm, dict) else None,
        )
        return None if ref.is_empty else ref


@dataclass
class JointSchemeGroup:
    """Группа или подгруппа дерева схем стыков."""

    id: str = ""
    name: str = "Новая группа"
    parent_id: str | None = None
    is_builtin: bool = False
    sort_order: int = 0

    def __post_init__(self) -> None:
        self.id = str(self.id or "").strip() or f"jgrp_{uuid4().hex[:10]}"
        self.name = str(self.name or "").strip() or "Новая группа"
        pid = str(self.parent_id or "").strip() if self.parent_id is not None else ""
        self.parent_id = pid or None
        self.is_builtin = bool(self.is_builtin)
        self.sort_order = _safe_int(self.sort_order, 0)

    def clone(self) -> "JointSchemeGroup":
        return JointSchemeGroup(
            id=self.id,
            name=self.name,
            parent_id=self.parent_id,
            is_builtin=self.is_builtin,
            sort_order=self.sort_order,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "parent_id": self.parent_id,
            "is_builtin": self.is_builtin,
            "sort_order": self.sort_order,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | "JointSchemeGroup") -> "JointSchemeGroup":
        if isinstance(data, JointSchemeGroup):
            return data.clone()
        if not isinstance(data, dict):
            return cls()
        return cls(
            id=str(data.get("id") or ""),
            name=str(data.get("name") or "Группа"),
            parent_id=data.get("parent_id"),
            is_builtin=bool(data.get("is_builtin", False)),
            sort_order=_safe_int(data.get("sort_order", 0), 0),
        )


@dataclass
class JointScheme:
    """Параметрическая схема расстановки крепежа на стыке (в стиле БАЗИС-Мебельщика).

    Единицы измерения: длины, отступы и смещения — в мм (кроме случая
    ``edge_offset_percent=True``, когда ``edge_offset_mm`` задаётся в % от длины стыка).
    """

    id: str = ""
    group_id: str = ""
    name: str = "Новая схема стыка"
    main_fastener: FastenerRef = field(default_factory=FastenerRef)
    aux_fastener: FastenerRef | None = None
    save_model_in_scheme: bool = False
    scheme_type: str = "symmetric"
    edge_offset_mm: float = 50.0
    edge_offset_percent: bool = False
    fix_edge_offset: bool = True
    step_multiple_mm: float = 0.0
    aux_offset_mm: float = 32.0
    aux_symmetric_pair: bool = False
    min_joint_length_mm: float = 20.0
    min_joint_width_mm: float = 0.0
    length_rules: list[LengthCountRule] = field(default_factory=list)
    is_builtin: bool = False
    notes: str = ""

    def __post_init__(self) -> None:
        self.id = str(self.id or "").strip() or f"jsch_{uuid4().hex[:10]}"
        self.group_id = str(self.group_id or "").strip()
        self.name = str(self.name or "").strip() or "Новая схема стыка"

        if isinstance(self.main_fastener, dict):
            self.main_fastener = FastenerRef.from_dict(self.main_fastener) or FastenerRef()
        elif self.main_fastener is None:
            self.main_fastener = FastenerRef()

        if isinstance(self.aux_fastener, dict):
            self.aux_fastener = FastenerRef.from_dict(self.aux_fastener)
        elif isinstance(self.aux_fastener, FastenerRef) and self.aux_fastener.is_empty:
            self.aux_fastener = None

        self.save_model_in_scheme = bool(self.save_model_in_scheme)
        st = str(self.scheme_type or "symmetric").strip().lower()
        self.scheme_type = st if st in SCHEME_TYPE_LABELS else "symmetric"

        self.edge_offset_mm = max(0.0, _safe_float(self.edge_offset_mm, 50.0))
        self.edge_offset_percent = bool(self.edge_offset_percent)
        self.fix_edge_offset = bool(self.fix_edge_offset)
        self.step_multiple_mm = max(0.0, _safe_float(self.step_multiple_mm, 0.0))
        self.aux_offset_mm = max(0.0, _safe_float(self.aux_offset_mm, 32.0))
        self.aux_symmetric_pair = bool(self.aux_symmetric_pair)
        self.min_joint_length_mm = max(0.0, _safe_float(self.min_joint_length_mm, 20.0))
        self.min_joint_width_mm = max(0.0, _safe_float(self.min_joint_width_mm, 0.0))

        norm_rules: list[LengthCountRule] = []
        for raw in self.length_rules or []:
            norm_rules.append(LengthCountRule.from_dict(raw))
        self.length_rules = norm_rules
        self.is_builtin = bool(self.is_builtin)
        self.notes = str(self.notes or "")

    def has_aux_fastener(self) -> bool:
        return self.aux_fastener is not None and not self.aux_fastener.is_empty

    def active_length_rules(self) -> list[LengthCountRule]:
        """Возвращает активные правила (Длина > 0 и Кол-во > 0), отсортированные по возрастанию длины."""
        active = [r for r in self.length_rules if r.is_active]
        active.sort(key=lambda r: (r.max_length_mm, r.count))
        return active

    def padded_length_rules(self, min_rows: int = DEFAULT_LENGTH_TABLE_ROWS) -> list[LengthCountRule]:
        """Возвращает список правил длиной не менее ``min_rows`` (пустые строки 0 | 0 в конце)."""
        rows = [r.clone() for r in self.length_rules]
        while len(rows) < max(1, int(min_rows)):
            rows.append(LengthCountRule(0.0, 0))
        return rows

    def resolve_main_count(self, joint_length_mm: float) -> int:
        """Определяет количество основной фурнитуры для стыка длиной ``joint_length_mm`` (мм).

        Правило БАЗИС-Мебельщика: среди активных строк таблицы ``(Длина, Кол-во)`` выбирается
        первая строка с ``Длина >= joint_length_mm`` (в порядке возрастания длины).
        Если длина стыка превышает максимальную строку таблицы — берётся количество из
        максимальной строки. Если активных строк нет — возвращается 0.
        """
        length = float(joint_length_mm)
        if length + _LENGTH_EPS_MM < self.min_joint_length_mm or length <= _LENGTH_EPS_MM:
            return 0
        rules = self.active_length_rules()
        if not rules:
            return 0
        for rule in rules:
            if length <= rule.max_length_mm + _LENGTH_EPS_MM:
                return int(rule.count)
        return int(rules[-1].count)

    def clone(self, *, new_id: bool = False) -> "JointScheme":
        return JointScheme(
            id="" if new_id else self.id,
            group_id=self.group_id,
            name=self.name,
            main_fastener=self.main_fastener.clone(),
            aux_fastener=(
                self.aux_fastener.clone()
                if self.aux_fastener is not None and not self.aux_fastener.is_empty
                else None
            ),
            save_model_in_scheme=self.save_model_in_scheme,
            scheme_type=self.scheme_type,
            edge_offset_mm=self.edge_offset_mm,
            edge_offset_percent=self.edge_offset_percent,
            fix_edge_offset=self.fix_edge_offset,
            step_multiple_mm=self.step_multiple_mm,
            aux_offset_mm=self.aux_offset_mm,
            aux_symmetric_pair=self.aux_symmetric_pair,
            min_joint_length_mm=self.min_joint_length_mm,
            min_joint_width_mm=self.min_joint_width_mm,
            length_rules=[r.clone() for r in self.length_rules],
            is_builtin=False if new_id else self.is_builtin,
            notes=self.notes,
        )

    def to_dict(self, *, force_embed_model: bool = False) -> dict[str, Any]:
        embed = bool(self.save_model_in_scheme or force_embed_model)
        return {
            "id": self.id,
            "group_id": self.group_id,
            "name": self.name,
            "main_fastener": self.main_fastener.to_dict(include_model_params=embed),
            "aux_fastener": (
                self.aux_fastener.to_dict(include_model_params=embed)
                if self.aux_fastener is not None and not self.aux_fastener.is_empty
                else None
            ),
            "save_model_in_scheme": self.save_model_in_scheme,
            "scheme_type": self.scheme_type,
            "edge_offset_mm": float(self.edge_offset_mm),
            "edge_offset_percent": self.edge_offset_percent,
            "fix_edge_offset": self.fix_edge_offset,
            "step_multiple_mm": float(self.step_multiple_mm),
            "aux_offset_mm": float(self.aux_offset_mm),
            "aux_symmetric_pair": self.aux_symmetric_pair,
            "min_joint_length_mm": float(self.min_joint_length_mm),
            "min_joint_width_mm": float(self.min_joint_width_mm),
            "length_rules": [r.to_dict() for r in self.length_rules],
            "is_builtin": self.is_builtin,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | "JointScheme") -> "JointScheme":
        if isinstance(data, cls):
            return data.clone(new_id=False)
        if not isinstance(data, dict):
            return cls()
        raw_rules = data.get("length_rules")
        rules = (
            [LengthCountRule.from_dict(r) for r in raw_rules if isinstance(r, (dict, LengthCountRule))]
            if isinstance(raw_rules, list)
            else []
        )
        return cls(
            id=str(data.get("id") or ""),
            group_id=str(data.get("group_id") or ""),
            name=str(data.get("name") or "Схема стыка"),
            main_fastener=FastenerRef.from_dict(data.get("main_fastener")) or FastenerRef(),
            aux_fastener=FastenerRef.from_dict(data.get("aux_fastener")),
            save_model_in_scheme=bool(data.get("save_model_in_scheme", False)),
            scheme_type=str(data.get("scheme_type") or "symmetric"),
            edge_offset_mm=_safe_float(data.get("edge_offset_mm", 50.0), 50.0),
            edge_offset_percent=bool(data.get("edge_offset_percent", False)),
            fix_edge_offset=bool(data.get("fix_edge_offset", True)),
            step_multiple_mm=_safe_float(data.get("step_multiple_mm", 0.0), 0.0),
            aux_offset_mm=_safe_float(data.get("aux_offset_mm", 32.0), 32.0),
            aux_symmetric_pair=bool(data.get("aux_symmetric_pair", False)),
            min_joint_length_mm=_safe_float(data.get("min_joint_length_mm", 20.0), 20.0),
            min_joint_width_mm=_safe_float(data.get("min_joint_width_mm", 0.0), 0.0),
            length_rules=rules,
            is_builtin=bool(data.get("is_builtin", False)),
            notes=str(data.get("notes") or ""),
        )


def validate_joint_scheme(scheme: JointScheme) -> list[str]:
    """Проверяет корректность параметров схемы стыка. Возвращает список ошибок на русском."""
    errors: list[str] = []
    if not str(scheme.name or "").strip():
        errors.append("Не указано наименование схемы стыка.")
    if scheme.main_fastener is None or scheme.main_fastener.is_empty:
        errors.append("Не выбрана основная фурнитура.")
    if scheme.scheme_type not in SCHEME_TYPE_LABELS:
        errors.append(f"Неизвестный тип схемы: {scheme.scheme_type!r}.")
    if scheme.edge_offset_mm < 0.0:
        errors.append("Отступ от краёв не может быть отрицательным.")
    if scheme.edge_offset_percent and scheme.edge_offset_mm >= 50.0:
        errors.append("Отступ от краёв в процентах должен быть меньше 50 %.")
    if scheme.step_multiple_mm < 0.0:
        errors.append("Кратность шага основной фурнитуры не может быть отрицательной.")
    if scheme.min_joint_length_mm < 0.0:
        errors.append("Минимальная длина стыка не может быть отрицательной.")
    if scheme.min_joint_width_mm < 0.0:
        errors.append("Минимальная ширина стыка не может быть отрицательной.")
    if scheme.has_aux_fastener() and scheme.aux_offset_mm <= _LENGTH_EPS_MM:
        errors.append("Смещение дополнительной фурнитуры от основной должно быть больше 0 мм.")
    if not scheme.active_length_rules():
        errors.append("Таблица количества фурнитуры на длину стыка должна содержать хотя бы одну строку.")
    return errors


# ── Расчёт расстановки основной и дополнительной фурнитуры ──────────────────


@dataclass(frozen=True)
class SchemeFastenerPlacement:
    """Рассчитанная позиция одного крепежа (основного или дополнительного) на стыке."""

    role: str  # "main" | "aux"
    point: tuple[float, float, float]
    t: float
    main_index: int  # 1-based индекс основной фурнитуры (для aux — к какой основной привязан)
    fastener_id: str
    name: str
    article: str
    diameter: float
    depth: float
    face_diameter: float | None = None
    face_depth: float | None = None
    edge_diameter: float | None = None
    edge_depth: float | None = None
    butt_edge_depth: float | None = None
    cam_diameter: float | None = None
    cam_depth: float | None = None
    cam_offset_x: float | None = None
    edge_offset_y: float | None = None
    face_offset_a: float | None = None
    shelf_pin_offset_y: float | None = None
    slot_key: str = ""
    hinge_params: dict[str, float] | None = None
    corner_bracket_params: dict[str, Any] | None = None
    double_minifix_params: dict[str, Any] | None = None

