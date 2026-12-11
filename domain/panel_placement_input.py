"""Прямой ввод размеров, отступов и деления проёма с клавиатуры при постановке панелей (Этап 3).

Слой ``domain/``: только стандартная библиотека и ``domain.formula`` / ``domain.panel_placement``.
Поддерживаемые форматы ввода (единицы — мм):
- В режимах «По 2 точкам» (шаг 2) и «Штамп»:
  - ``720x560``, ``720х560``, ``720;560``, ``720 560`` — точные ``(dim1, dim2)``;
  - ``600``, ``720-32``, ``600/2`` — точный ``dim1`` (второй размер берётся от курсора/конфига).
- В режиме «В проём (1 клик)» для горизонтальной/вертикальной панели:
  - ``/3``, ``3x``, ``*3`` — разделить проём на ``3`` равные панели (4 равных просвета);
  - ``300`` — точный отступ снизу (для полки) или слева (для перегородки), мм;
  - ``-250`` — точный отступ сверху (для полки) или справа (для перегородки), мм.
- В режиме «В проём (1 клик)» для фронтальной панели:
  - ``2`` — точный зазор по периметру проёма, мм.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from domain.formula import eval_math_expression
from domain.panel_placement import (
    MAX_NICHE_COUNT,
    MAX_PANEL_DIM_MM,
    MIN_PANEL_SPAN_MM,
    SPAN_DIM_LABELS,
    PanelBox,
    PanelPlacementConfig,
    compute_stamp_panel_box,
    compute_two_point_panel_box,
    normalize_panel_type,
    normalize_placement_mode,
    span_axes_for_type,
)

# Разделитель пары размеров: x / X / рус. х / Х / ; / пробелы (не трогает арифметику '+'/'-'/'/'/'*')
_PAIR_SPLIT_RE = re.compile(r"\s*(?:[xXхХ;×]|\s+)\s*")
# Шаблон команды деления проёма: '/3', '*3', '3x', '3х'
_NICHE_DIV_PREFIX_RE = re.compile(r"^\s*[/\\*]\s*(\d+)\s*$")
_NICHE_DIV_SUFFIX_RE = re.compile(r"^\s*(\d+)\s*[xXхХ×]\s*$")


@dataclass(frozen=True)
class PlacementInputSpec:
    """Распознанная команда прямого клавиатурного ввода при постановке панели."""

    kind: str = "empty"  # "empty" | "dims" | "offset" | "clearance" | "niche_count" | "invalid"
    dim1_mm: float | None = None
    dim2_mm: float | None = None
    offset_mm: float | None = None
    offset_from_high: bool = False
    niche_count: int | None = None
    hint: str = ""
    error: str = ""

    @property
    def is_valid(self) -> bool:
        return self.kind not in ("empty", "invalid")


def _eval_number(expr: str) -> float | None:
    """Безопасно вычисляет число или простую формулу (мм). Возвращает None при ошибке."""
    s = str(expr or "").strip()
    if not s:
        return None
    try:
        val = float(eval_math_expression(s))
    except ValueError:
        return None
    if not math.isfinite(val):
        return None
    return val


def _split_dim_pair(text: str) -> list[str]:
    """Делит ввод размеров на 1 или 2 токена, сохраняя формулы вида '720-32;560' или '600-32'."""
    s = text.strip()
    # Сначала проверяем явные разделители пары: x, х, ×, ;
    for sep_re in (re.compile(r"\s*[xXхХ;×]\s*"),):
        if sep_re.search(s):
            parts = [p.strip() for p in sep_re.split(s) if p.strip()]
            return parts
    # Если есть '*' только между двумя числами без других операторов — тоже трактуем как пару размеров
    if "*" in s and not any(ch in s for ch in ("+", "-", "/", "(", ")")):
        parts = [p.strip() for p in s.split("*") if p.strip()]
        if len(parts) == 2:
            return parts
    # Разделение пробелом, если вокруг пробела нет бинарного оператора
    if " " in s and not any(op in s for op in (" + ", " - ", " * ", " / ")):
        parts = [p.strip() for p in _PAIR_SPLIT_RE.split(s) if p.strip()]
        if len(parts) == 2:
            return parts
    return [s]


def parse_placement_input(
    raw_text: str,
    mode: str,
    panel_type: str,
    *,
    current_niche_count: int = 1,
) -> PlacementInputSpec:
    """Разбирает строку прямого ввода с клавиатуры в контексте активного режима и типа панели."""
    s = str(raw_text or "").strip()
    if not s:
        return PlacementInputSpec(kind="empty")

    norm_mode = normalize_placement_mode(mode)
    ptype = normalize_panel_type(panel_type)

    if norm_mode == "niche":
        return _parse_niche_input(s, ptype, current_niche_count=current_niche_count)

    # Режимы «По 2 точкам» и «Штамп»: 1 или 2 габарита (мм)
    parts = _split_dim_pair(s)
    if len(parts) > 2:
        return PlacementInputSpec(kind="invalid", error="Введите 1 или 2 размера (например: 720x560)")

    d1 = _eval_number(parts[0])
    if d1 is None:
        return PlacementInputSpec(kind="invalid", error="Ожидается число или формула (мм)")
    if d1 < MIN_PANEL_SPAN_MM or d1 > MAX_PANEL_DIM_MM:
        return PlacementInputSpec(
            kind="invalid",
            error=f"Размер вне диапазона {MIN_PANEL_SPAN_MM:g}..{MAX_PANEL_DIM_MM:g} мм",
        )

    lbl1, lbl2 = SPAN_DIM_LABELS.get(ptype, ("Размер 1", "Размер 2"))
    short1 = lbl1.split(",")[0]
    short2 = lbl2.split(",")[0]

    if len(parts) == 2:
        d2 = _eval_number(parts[1])
        if d2 is None:
            return PlacementInputSpec(kind="invalid", error="Неверный второй размер (мм)")
        if d2 < MIN_PANEL_SPAN_MM or d2 > MAX_PANEL_DIM_MM:
            return PlacementInputSpec(
                kind="invalid",
                error=f"Второй размер вне диапазона {MIN_PANEL_SPAN_MM:g}..{MAX_PANEL_DIM_MM:g} мм",
            )
        return PlacementInputSpec(
            kind="dims",
            dim1_mm=round(d1, 3),
            dim2_mm=round(d2, 3),
            hint=f"{short1}: {d1:g} мм × {short2}: {d2:g} мм",
        )

    return PlacementInputSpec(
        kind="dims",
        dim1_mm=round(d1, 3),
        dim2_mm=None,
        hint=f"{short1}: {d1:g} мм",
    )


def _parse_niche_input(
    s: str,
    ptype: str,
    *,
    current_niche_count: int = 1,
) -> PlacementInputSpec:
    """Разбирает клавиатурный ввод в режиме «В проём (1 клик)»."""
    # Фронтальная панель: число задаёт равномерный зазор по краям проёма
    if ptype == "frontal":
        val = _eval_number(s)
        if val is None:
            return PlacementInputSpec(kind="invalid", error="Введите зазор по краям (мм), например: 2")
        if val < 0.0 or val > 500.0:
            return PlacementInputSpec(kind="invalid", error="Зазор должен быть от 0 до 500 мм")
        return PlacementInputSpec(
            kind="clearance",
            offset_mm=round(val, 3),
            hint=f"Зазор по краям: {val:g} мм",
        )

    # Команда деления проёма на N равных полок/перегородок: /3, *3, 3x, 3х
    m_div = _NICHE_DIV_PREFIX_RE.match(s) or _NICHE_DIV_SUFFIX_RE.match(s)
    if m_div is not None:
        n = int(m_div.group(1))
        if n < 1 or n > MAX_NICHE_COUNT:
            return PlacementInputSpec(
                kind="invalid",
                error=f"Число панелей должно быть от 1 до {MAX_NICHE_COUNT}",
            )
        item_word = "полок" if ptype == "horizontal" else "перегородок"
        if n == 1:
            return PlacementInputSpec(kind="niche_count", niche_count=1, hint="Одиночная панель (1 шт.)")
        return PlacementInputSpec(
            kind="niche_count",
            niche_count=n,
            hint=f"Деление проёма: {n} {item_word} ({n + 1} равных просветов)",
        )

    # Если уже включено деление на N >= 2 и пользователь ввёл целое 1..20 без знака — меняем N
    if current_niche_count >= 2 and s.isdigit():
        n = int(s)
        if 1 <= n <= MAX_NICHE_COUNT:
            item_word = "полок" if ptype == "horizontal" else "перегородок"
            hint = (
                "Одиночная панель (1 шт.)"
                if n == 1
                else f"Деление проёма: {n} {item_word} ({n + 1} равных просветов)"
            )
            return PlacementInputSpec(kind="niche_count", niche_count=n, hint=hint)

    # Отступ от верхней/правой грани (ведущий минус) или от нижней/левой грани (без минуса)
    from_high = s.startswith("-")
    expr = s[1:].strip() if from_high else s
    if not expr:
        side_word = "сверху" if ptype == "horizontal" else "справа"
        return PlacementInputSpec(kind="invalid", error=f"Введите отступ {side_word} (мм)")

    val = _eval_number(expr)
    if val is None or val < 0.0:
        return PlacementInputSpec(
            kind="invalid",
            error="Введите отступ (например: 300, -250) или деление (/3)",
        )
    if val > MAX_PANEL_DIM_MM:
        return PlacementInputSpec(kind="invalid", error="Слишком большой отступ")

    if ptype == "horizontal":
        side_word = "сверху" if from_high else "снизу"
    else:
        side_word = "справа" if from_high else "слева"

    return PlacementInputSpec(
        kind="offset",
        offset_mm=round(val, 3),
        offset_from_high=from_high,
        hint=f"Отступ {side_word}: {val:g} мм",
    )


def parse_single_dim_input(
    raw_text: str,
    panel_type: str,
    *,
    dim_index: int = 2,
) -> PlacementInputSpec:
    """Разбирает один размер/формулу (мм) для пошагового ввода 1-го или 2-го габарита."""
    s = str(raw_text or "").strip()
    if not s:
        return PlacementInputSpec(kind="empty")
    val = _eval_number(s)
    if val is None:
        return PlacementInputSpec(kind="invalid", error="Ожидается число или формула (мм)")
    if val < MIN_PANEL_SPAN_MM or val > MAX_PANEL_DIM_MM:
        return PlacementInputSpec(
            kind="invalid",
            error=f"Размер вне диапазона {MIN_PANEL_SPAN_MM:g}..{MAX_PANEL_DIM_MM:g} мм",
        )
    ptype = normalize_panel_type(panel_type)
    lbl1, lbl2 = SPAN_DIM_LABELS.get(ptype, ("Размер 1", "Размер 2"))
    short = (lbl1 if dim_index == 1 else lbl2).split(",")[0]
    rounded = round(val, 3)
    if dim_index == 1:
        return PlacementInputSpec(kind="dims", dim1_mm=rounded, dim2_mm=None, hint=f"{short}: {val:g} мм")
    return PlacementInputSpec(kind="dims", dim1_mm=None, dim2_mm=rounded, hint=f"{short}: {val:g} мм")


def compose_two_step_dims_spec(
    locked_dim1: float | None,
    current_spec: PlacementInputSpec | None,
) -> PlacementInputSpec | None:
    """Объединяет зафиксированный 1-й размер и текущий ввод 2-го размера в единый PlacementInputSpec."""
    if locked_dim1 is None:
        return current_spec
    d1 = float(locked_dim1)
    if current_spec is not None and current_spec.is_valid and current_spec.kind == "dims":
        d2 = current_spec.dim2_mm if current_spec.dim2_mm is not None else current_spec.dim1_mm
        if d2 is not None:
            return PlacementInputSpec(
                kind="dims",
                dim1_mm=d1,
                dim2_mm=float(d2),
                hint=current_spec.hint,
            )
    return PlacementInputSpec(kind="dims", dim1_mm=d1, dim2_mm=None)


def apply_typed_dims_two_point(
    p1: tuple[float, float, float],
    cursor: tuple[float, float, float] | None,
    config: PanelPlacementConfig,
    spec: PlacementInputSpec,
    *,
    ortho_normal_axis: int | None = None,
) -> PanelBox:
    """Строит 3D-бокс в режиме «По 2 точкам» с точными габаритами из ``spec``."""
    a1, a2 = span_axes_for_type(config.panel_type)
    cur = cursor if cursor is not None else p1
    p2 = [float(cur[0]), float(cur[1]), float(cur[2])]

    if spec.kind == "dims":
        if spec.dim1_mm is not None:
            sign1 = -1.0 if (float(cur[a1]) - float(p1[a1])) < -1e-6 else 1.0
            p2[a1] = float(p1[a1]) + sign1 * float(spec.dim1_mm)
        if spec.dim2_mm is not None:
            sign2 = -1.0 if (float(cur[a2]) - float(p1[a2])) < -1e-6 else 1.0
            p2[a2] = float(p1[a2]) + sign2 * float(spec.dim2_mm)

    return compute_two_point_panel_box(
        p1,
        (p2[0], p2[1], p2[2]),
        config,
        ortho_normal_axis=ortho_normal_axis,
    )


def apply_typed_dims_stamp(
    anchor_pt: tuple[float, float, float],
    config: PanelPlacementConfig,
    spec: PlacementInputSpec,
) -> PanelBox:
    """Строит 3D-бокс в режиме «Штамп» с временной подстановкой размеров из ``spec``."""
    cfg = config.clone()
    if spec.kind == "dims":
        if spec.dim1_mm is not None:
            cfg.stamp_dim1_mm = float(spec.dim1_mm)
        if spec.dim2_mm is not None:
            cfg.stamp_dim2_mm = float(spec.dim2_mm)
    return compute_stamp_panel_box(anchor_pt, cfg)
