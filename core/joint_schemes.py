# -*- coding: utf-8 -*-
"""Схемы крепежа по стыку (в стиле БАЗИС-Мебельщика): группы, подгруппы, правила длины и расчёт точек.

Модуль не зависит от PyQt6/OpenGL/numpy и полностью тестируется в headless-окружении:
- ``LengthCountRule`` — строка таблицы «Количество основной фурнитуры на длину стыка» (Длина → Кол-во);
- ``FastenerRef`` — ссылка на основную или дополнительную фурнитуру (каталог / конструктор);
- ``JointSchemeGroup`` — группа / подгруппа дерева схем стыков;
- ``JointScheme`` — полный набор параметров схемы стыка (основная + дополнительная фурнитура,
  тип схемы, фиксированный отступ в мм или %, смещение доп. фурнитуры, симметричная пара,
  минимальная длина и ширина стыка, таблица количества от длины);
- ``JointSchemeLibrary`` — дерево групп и схем с CRUD, поиском, валидацией и атомарным JSON I/O;
- ``evaluate_scheme_fasteners`` — расчёт мировых точек основной и дополнительной фурнитуры на стыке.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

from core.logging_setup import get_logger, user_data_dir

_log = get_logger("joint_schemes")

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

    @property
    def is_empty(self) -> bool:
        return not (self.fastener_id or self.name)

    def effective_diameter(self, fallback: float = 7.0) -> float:
        if self.drill_face_diameter is not None and self.drill_face_diameter > 0:
            return float(self.drill_face_diameter)
        if self.diameter > 0:
            return float(self.diameter)
        if self.drill_edge_diameter is not None and self.drill_edge_diameter > 0:
            return float(self.drill_edge_diameter)
        return float(fallback)

    def effective_depth(self, fallback: float = 42.0) -> float:
        if self.drill_edge_depth is not None and self.drill_edge_depth > 0:
            return float(self.drill_edge_depth)
        if self.depth > 0:
            return float(self.depth)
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
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any] | "FastenerRef" | None) -> "FastenerRef | None":
        if data is None:
            return None
        if isinstance(data, cls):
            return None if data.is_empty else data.clone()
        if not isinstance(data, dict):
            return None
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
    slot_key: str = ""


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
    )
    if has_embedded and not prefer_constructor:
        return out

    from core.fastener_constructor import find_constructor_fastener

    match = find_constructor_fastener(
        out.fastener_id,
        out.name,
        constructor_fasteners=constructor_fasteners,
        panel_thickness=panel_thickness,
    )
    if match is None:
        return out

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
    if h_edge is not None:
        if h_edge > _LENGTH_EPS_MM:
            out.depth = h_edge
        out.drill_edge_depth = h_edge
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

    ``joint`` может быть объектом ``core.joint.Joint`` или любым duck-typed объектом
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

    origin = getattr(joint, "origin")
    slide_dir = getattr(joint, "slide_dir")
    slide_dir2 = getattr(joint, "slide_dir2")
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
                slot_key=slot_key,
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
                    slot_key=slot_key,
                )
            )

    placements.sort(key=lambda p: (p.t, 0 if p.role == "main" else 1, p.slot_key))
    return placements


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
    from core.fastener_constructor import default_confirmat_rows, list_constructor_fasteners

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
    return user_data_dir() / "joint_schemes.json"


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


def get_joint_scheme_by_id(
    scheme_id: str,
    custom_path: Path | None = None,
) -> JointScheme | None:
    """Находит схему стыка по её ``id`` в текущей библиотеке."""
    sid = str(scheme_id or "").strip()
    if not sid:
        return None
    lib = load_joint_scheme_library(custom_path=custom_path)
    sch = lib.get_scheme(sid)
    return sch.clone() if sch is not None else None
