"""Модель параметров, валидация, пресеты и JSON-персистентность мебельных уголков конструктора."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import logging
from pathlib import Path
from typing import Any

from domain.fastener_formulas import (
    CORNER_BRACKET_FIELD_BOUNDS,
    CORNER_BRACKET_FIELD_LABELS,
    CORNER_BRACKET_FORMULA_FIELDS,
    apply_typed_cell_input,
    normalize_fastener_formula,
    recalculate_typed_row,
)
from domain.ports import get_workspace_subdir

_log = logging.getLogger("nestcraft.fastener_corner_bracket")


def corner_bracket_row_offsets(count: float, pitch: float) -> list[float]:
    """Симметричные смещения отверстий вдоль линии стыка (мм) для ряда из ``count`` отверстий с шагом ``pitch``."""
    n = max(0, int(round(float(count or 0.0))))
    if n <= 0:
        return []
    if n == 1:
        return [0.0]
    step = max(0.0, float(pitch or 0.0))
    if step <= 1e-6:
        return [0.0]
    half = 0.5 * (n - 1) * step
    return [round(-half + i * step, 4) for i in range(n)]


@dataclass
class CornerBracketParams:
    """Параметры мебельного уголка с двумя независимыми крыльями в одной строке (мм / шт.).

    Крыло 1 (боковина по умолчанию) и Крыло 2 (полка по умолчанию):
    - ``d1/h1``, ``d2/h2`` — диаметр и глубина глухого отверстия (``0`` отключает присадку крыла);
    - ``x1``, ``x2`` — отступ 1-го ряда отверстий от внутреннего угла стыка;
    - ``a1``, ``a2`` — шаг (межосевое) между отверстиями в ряду вдоль линии стыка;
    - ``n1``, ``n2`` — количество отверстий в ряду (``0`` выкл, ``1`` центр, ``2`` ±A/2, ``3+`` ряд);
    - ``b1``, ``b2`` — отступ 2-го ряда от угла стыка (``0`` = только 1 ряд, ``> 0`` = 2 ряда).
    """

    name: str = "Уголок мебельный 20×20 (1+1)"
    d1: float = 3.0
    h1: float = 1.0
    x1: float = 11.0
    a1: float = 0.0
    n1: float = 1.0
    b1: float = 0.0
    d2: float = 3.0
    h2: float = 1.0
    x2: float = 11.0
    a2: float = 0.0
    n2: float = 1.0
    b2: float = 0.0
    formulas: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        clean: dict[str, str] = {}
        if isinstance(self.formulas, dict):
            for k, v in self.formulas.items():
                key = str(k).lower().strip()
                norm = normalize_fastener_formula(str(v or ""))
                if key in CORNER_BRACKET_FORMULA_FIELDS and norm:
                    clean[key] = norm
        self.formulas = clean

    def clone(self) -> "CornerBracketParams":
        return CornerBracketParams(
            name=str(self.name),
            d1=float(self.d1),
            h1=float(self.h1),
            x1=float(self.x1),
            a1=float(self.a1),
            n1=float(self.n1),
            b1=float(self.b1),
            d2=float(self.d2),
            h2=float(self.h2),
            x2=float(self.x2),
            a2=float(self.a2),
            n2=float(self.n2),
            b2=float(self.b2),
            formulas=dict(self.formulas),
        )

    def has_formula(self, field_name: str) -> bool:
        return str(field_name).lower() in self.formulas

    def formula_for(self, field_name: str) -> str:
        return self.formulas.get(str(field_name).lower(), "")

    def corner_bracket_params_dict(self) -> dict[str, float]:
        """Плоский словарь числовых параметров двух крыльев уголка для присадки и 3D-превью."""
        return {
            "d1": float(self.d1),
            "h1": float(self.h1),
            "x1": float(self.x1),
            "a1": float(self.a1),
            "n1": float(max(0, int(round(float(self.n1))))),
            "b1": float(self.b1),
            "d2": float(self.d2),
            "h2": float(self.h2),
            "x2": float(self.x2),
            "a2": float(self.a2),
            "n2": float(max(0, int(round(float(self.n2))))),
            "b2": float(self.b2),
        }

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": str(self.name),
            **self.corner_bracket_params_dict(),
            "type": "corner_bracket",
        }
        if self.formulas:
            out["formulas"] = {
                k: self.formulas[k] for k in CORNER_BRACKET_FORMULA_FIELDS if k in self.formulas
            }
        return out

    def to_selected_fastener_dict(self, panel_thickness: float = 16.0) -> dict[str, Any]:
        """Словарь параметров уголка для Viewport3D, JointRecord и схем стыков."""
        resolved = self.clone()
        if resolved.formulas:
            recalculate_corner_bracket_row(resolved, panel_thickness=panel_thickness)
        bp = resolved.corner_bracket_params_dict()
        out = resolved.to_dict()
        eff_d = max(bp["d1"], bp["d2"])
        eff_h = max(bp["h1"], bp["h2"])
        out["diameter"] = eff_d if eff_d > 0.0 else 3.0
        out["depth"] = eff_h if eff_h > 0.0 else 1.0
        out["drill_face_diameter"] = bp["d1"]
        out["drill_face_depth"] = bp["h1"]
        out["drill_edge_diameter"] = bp["d2"]
        out["drill_edge_depth"] = bp["h2"]
        out["drill_through"] = False
        out["corner_bracket_params"] = bp
        out["fastener_type"] = "corner_bracket"
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CornerBracketParams":
        if isinstance(data, cls):
            return data.clone()
        raw_formulas = data.get("formulas")
        formulas = raw_formulas if isinstance(raw_formulas, dict) else {}

        def _f(key: str, default: float) -> float:
            lo, hi = CORNER_BRACKET_FIELD_BOUNDS[key]
            try:
                val = float(data.get(key, default))
            except (TypeError, ValueError):
                val = default
            return max(lo, min(hi, val))

        obj = cls(
            name=str(data.get("name") or "Уголок мебельный 20×20 (1+1)"),
            d1=_f("d1", 3.0),
            h1=_f("h1", 1.0),
            x1=_f("x1", 11.0),
            a1=_f("a1", 0.0),
            n1=_f("n1", 1.0),
            b1=_f("b1", 0.0),
            d2=_f("d2", 3.0),
            h2=_f("h2", 1.0),
            x2=_f("x2", 11.0),
            a2=_f("a2", 0.0),
            n2=_f("n2", 1.0),
            b2=_f("b2", 0.0),
            formulas=formulas,
        )
        if obj.formulas:
            recalculate_corner_bracket_row(obj, panel_thickness=16.0)
        return obj


def corner_bracket_formula_vars(
    row: CornerBracketParams,
    *,
    panel_thickness: float = 16.0,
) -> dict[str, float]:
    """Словарь переменных для вычисления формул в строке уголка."""
    env = row.corner_bracket_params_dict()
    env["t"] = max(1.0, float(panel_thickness))
    return env


def recalculate_corner_bracket_row(
    row: CornerBracketParams,
    *,
    panel_thickness: float = 16.0,
) -> dict[str, str]:
    """Пересчитывает формульные поля строки ``CornerBracketParams`` в топологическом порядке."""
    errs = recalculate_typed_row(
        row,
        fields=CORNER_BRACKET_FORMULA_FIELDS,
        labels=CORNER_BRACKET_FIELD_LABELS,
        bounds=CORNER_BRACKET_FIELD_BOUNDS,
        vars_fn=corner_bracket_formula_vars,
        panel_thickness=panel_thickness,
    )
    row.n1 = float(max(0, min(10, int(round(float(row.n1))))))
    row.n2 = float(max(0, min(10, int(round(float(row.n2))))))
    return errs


def apply_corner_bracket_cell_input(
    row: CornerBracketParams,
    field_name: str,
    raw: str,
    *,
    panel_thickness: float = 16.0,
) -> tuple[bool, str]:
    """Применяет ввод пользователя (число, формулу или +=/-=) к полю строки ``CornerBracketParams``."""
    ok, err = apply_typed_cell_input(
        row,
        field_name,
        raw,
        fields=CORNER_BRACKET_FORMULA_FIELDS,
        labels=CORNER_BRACKET_FIELD_LABELS,
        bounds=CORNER_BRACKET_FIELD_BOUNDS,
        vars_fn=corner_bracket_formula_vars,
        recalc_fn=recalculate_corner_bracket_row,
        panel_thickness=panel_thickness,
    )
    if ok:
        row.n1 = float(max(0, min(10, int(round(float(row.n1))))))
        row.n2 = float(max(0, min(10, int(round(float(row.n2))))))
    return ok, err


def validate_corner_bracket_row(
    row: CornerBracketParams,
    *,
    panel_thickness: float = 16.0,
) -> list[str]:
    """Инженерные предупреждения для строки уголка (не блокирующие сохранение)."""
    warnings: list[str] = []
    t = max(1.0, float(panel_thickness))
    n1 = int(round(float(row.n1)))
    n2 = int(round(float(row.n2)))
    w1_active = row.d1 > 0.0 and row.h1 > 0.0 and n1 > 0 and (row.x1 > 0.0 or row.b1 > 0.0)
    w2_active = row.d2 > 0.0 and row.h2 > 0.0 and n2 > 0 and (row.x2 > 0.0 or row.b2 > 0.0)

    if not (w1_active or w2_active):
        warnings.append("Все отверстия уголка отключены (D/H/N или отступы X/B равны 0)")
        return warnings

    for idx, (active, d, h, x, a, n, b) in enumerate(
        (
            (w1_active, row.d1, row.h1, row.x1, row.a1, n1, row.b1),
            (w2_active, row.d2, row.h2, row.x2, row.a2, n2, row.b2),
        ),
        start=1,
    ):
        if not active:
            continue
        if h >= t:
            warnings.append(
                f"Крыло {idx}: глубина H{idx} ({h:g} мм) ≥ толщины плиты t ({t:g} мм) — сквозной выход"
            )
        elif h > t - 3.0:
            warnings.append(
                f"Крыло {idx}: остаток стенки за глухим отверстием H{idx} ({t - h:g} мм) меньше 3 мм"
            )
        if n >= 2 and a <= 0.0:
            warnings.append(
                f"Крыло {idx}: задано N{idx}={n}, но шаг A{idx}=0 — отверстия совпадут в одной точке"
            )
        elif n >= 2 and a < d + 1.0:
            warnings.append(
                f"Крыло {idx}: шаг A{idx} ({a:g} мм) слишком мал для диаметра D{idx} ({d:g} мм)"
            )
        if x > 0.0 and b > 0.0 and abs(b - x) < d + 1.0:
            warnings.append(
                f"Крыло {idx}: 1-й (X{idx}={x:g}) и 2-й (B{idx}={b:g}) ряды перекрываются при D{idx}={d:g} мм"
            )
    return warnings


def default_corner_bracket_rows() -> list[CornerBracketParams]:
    """Предустановленные мебельные уголки (1+1, евровинт 2+2, усиленный 2×2)."""
    return [
        CornerBracketParams(
            name="Уголок мебельный 20×20 (1+1)",
            d1=3.0,
            h1=1.0,
            x1=11.0,
            a1=0.0,
            n1=1.0,
            b1=0.0,
            d2=3.0,
            h2=1.0,
            x2=11.0,
            a2=0.0,
            n2=1.0,
            b2=0.0,
        ),
        CornerBracketParams(
            name="Уголок мебельный под евровинт 5×12 (2+2)",
            d1=5.0,
            h1=12.0,
            x1=12.0,
            a1=32.0,
            n1=2.0,
            b1=0.0,
            d2=5.0,
            h2=12.0,
            x2=12.0,
            a2=32.0,
            n2=2.0,
            b2=0.0,
        ),
        CornerBracketParams(
            name="Уголок усиленный 40×40 (2×2 + 2×2)",
            d1=4.0,
            h1=10.0,
            x1=14.0,
            a1=20.0,
            n1=2.0,
            b1=30.0,
            d2=4.0,
            h2=10.0,
            x2=14.0,
            a2=20.0,
            n2=2.0,
            b2=30.0,
        ),
    ]


_SESSION_CORNER_BRACKET_ROWS: list[CornerBracketParams] | None = None
_SESSION_CORNER_BRACKET_SELECTED_INDEX: int = 0


def _corner_bracket_storage_file(custom_path: Path | None = None) -> Path:
    if custom_path is not None:
        return Path(custom_path)
    return get_workspace_subdir("fasteners") / "fastener_constructor_corner_bracket_rows.json"


def load_corner_bracket_rows(
    custom_path: Path | None = None,
) -> tuple[list[CornerBracketParams], int]:
    """Загружает сохранённые строки конструктора уголков и индекс выбранной строки."""
    global _SESSION_CORNER_BRACKET_ROWS, _SESSION_CORNER_BRACKET_SELECTED_INDEX
    target = _corner_bracket_storage_file(custom_path)
    if target.is_file():
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            raw_rows = raw.get("rows") if isinstance(raw, dict) else None
            if isinstance(raw_rows, list) and raw_rows:
                rows = [
                    CornerBracketParams.from_dict(item)
                    for item in raw_rows
                    if isinstance(item, dict)
                ]
                if rows:
                    sel = int(raw.get("selected_index", 0) or 0)
                    sel = max(0, min(sel, len(rows) - 1))
                    if custom_path is None:
                        _SESSION_CORNER_BRACKET_ROWS = [r.clone() for r in rows]
                        _SESSION_CORNER_BRACKET_SELECTED_INDEX = sel
                    return rows, sel
        except Exception:  # noqa: BLE001 — граница JSON I/O
            _log.debug("Could not load fastener_constructor_corner_bracket_rows.json", exc_info=True)

    if custom_path is None and _SESSION_CORNER_BRACKET_ROWS:
        sel = max(0, min(_SESSION_CORNER_BRACKET_SELECTED_INDEX, len(_SESSION_CORNER_BRACKET_ROWS) - 1))
        return [r.clone() for r in _SESSION_CORNER_BRACKET_ROWS], sel

    return default_corner_bracket_rows(), 0


def save_corner_bracket_rows(
    rows: list[CornerBracketParams],
    selected_index: int = 0,
    custom_path: Path | None = None,
) -> None:
    """Сохраняет строки конструктора уголков в память и на диск."""
    global _SESSION_CORNER_BRACKET_ROWS, _SESSION_CORNER_BRACKET_SELECTED_INDEX
    clean = [r.clone() for r in (rows or [])] or default_corner_bracket_rows()
    sel = max(0, min(int(selected_index or 0), len(clean) - 1))
    if custom_path is None:
        _SESSION_CORNER_BRACKET_ROWS = [r.clone() for r in clean]
        _SESSION_CORNER_BRACKET_SELECTED_INDEX = sel

    target = _corner_bracket_storage_file(custom_path)
    payload = {
        "selected_index": sel,
        "rows": [r.to_dict() for r in clean],
    }
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:  # noqa: BLE001 — граница JSON I/O
        _log.debug("Could not save fastener_constructor_corner_bracket_rows.json", exc_info=True)


def reset_corner_bracket_rows(custom_path: Path | None = None) -> None:
    """Сбрасывает пользовательские строки уголков к значениям по умолчанию."""
    global _SESSION_CORNER_BRACKET_ROWS, _SESSION_CORNER_BRACKET_SELECTED_INDEX
    if custom_path is None:
        _SESSION_CORNER_BRACKET_ROWS = None
        _SESSION_CORNER_BRACKET_SELECTED_INDEX = 0
    target = _corner_bracket_storage_file(custom_path)
    if target.is_file():
        try:
            target.unlink()
        except OSError:
            _log.debug("Could not remove fastener_constructor_corner_bracket_rows.json", exc_info=True)


def clear_corner_bracket_session_cache() -> None:
    """Сбрасывает in-memory кэш строк конструктора уголков."""
    global _SESSION_CORNER_BRACKET_ROWS, _SESSION_CORNER_BRACKET_SELECTED_INDEX
    _SESSION_CORNER_BRACKET_ROWS = None
    _SESSION_CORNER_BRACKET_SELECTED_INDEX = 0
