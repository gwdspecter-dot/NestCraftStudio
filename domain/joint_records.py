"""Модель JointRecord, маркировка отверстий и расчёт позиций/размещений крепежа стыка."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
import math
from typing import Any
from uuid import uuid4
import numpy as np

from domain.joint_geom import (
    FASTENER_PRESETS,
    JOINT_SCHEME_PRESET_ID,
    Joint,
    SINGLE_FASTENER_PRESET_ID,
    find_joint,
    get_fastener_preset,
    joint_array_points,
    single_joint_edge_margin,
)
from domain.joint_double_minifix import find_double_minifix_joint
from domain.joint_hinge import find_hinge_joint

_log = logging.getLogger("nestcraft.joint")


@dataclass
class JointRecord:
    """Параметрическая запись стыка двух панелей внутри блока (ревизия 2, п. 3.1).

    Поля:
    - `uid`: уникальный идентификатор записи стыка;
    - `panel_a_uid`: uid первой панели стыка;
    - `panel_b_uid`: uid второй панели стыка;
    - `preset_id`: идентификатор пресета раскладки (например, `"confirmat_3"`, `"confirmat_128"`, `"dowel_96"`, `"confirmat_2"`);
    - `fastener_id`: канонический id крепежа из каталога (`"fst_conf_7x50"`, `"fst_dowel_8x30"`, …);
    - `params`: словарь параметров раскладки (`count`, `margin`, `pitch`, `diameter`, `depth`, `center_ratio`).
    """

    uid: str = ""
    panel_a_uid: str = ""
    panel_b_uid: str = ""
    preset_id: str = "confirmat_3"
    fastener_id: str = ""
    params: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.uid = str(self.uid or "").strip() or str(uuid4())
        self.panel_a_uid = str(self.panel_a_uid or "").strip()
        self.panel_b_uid = str(self.panel_b_uid or "").strip()
        self.preset_id = str(self.preset_id or "confirmat_3").strip() or "confirmat_3"

        raw_params = dict(self.params) if isinstance(self.params, dict) else {}
        preset = get_fastener_preset(self.preset_id) or FASTENER_PRESETS.get(self.preset_id, {})

        if not self.fastener_id:
            self.fastener_id = str(
                raw_params.get("fastener_id")
                or preset.get("fastener_id")
                or "fst_conf_7x50"
            )
        else:
            self.fastener_id = str(self.fastener_id).strip()

        if "margin" not in raw_params or raw_params["margin"] is None:
            m_val = preset.get("margin")
            raw_params["margin"] = float(m_val) if m_val is not None else 50.0
        else:
            raw_params["margin"] = float(raw_params["margin"])

        if "pitch" not in raw_params:
            p_val = preset.get("pitch")
            raw_params["pitch"] = float(p_val) if p_val is not None else None
        elif raw_params["pitch"] is not None:
            p_f = float(raw_params["pitch"])
            raw_params["pitch"] = p_f if p_f > 1e-6 else None

        if "count" not in raw_params:
            c_val = preset.get("count")
            raw_params["count"] = int(c_val) if c_val is not None else None
        elif raw_params["count"] is not None:
            c_i = int(raw_params["count"])
            raw_params["count"] = c_i if c_i > 0 else None

        if "d1" in raw_params and raw_params["d1"] is not None:
            raw_params["d1"] = float(raw_params["d1"])
            raw_params.setdefault("drill_face_diameter", raw_params["d1"])
        if "d2" in raw_params and raw_params["d2"] is not None:
            raw_params["d2"] = float(raw_params["d2"])
            raw_params.setdefault("drill_edge_diameter", raw_params["d2"])
        if "drill_face_diameter" in raw_params and raw_params["drill_face_diameter"] is not None:
            raw_params["drill_face_diameter"] = float(raw_params["drill_face_diameter"])
        if "drill_face_depth" in raw_params and raw_params["drill_face_depth"] is not None:
            raw_params["drill_face_depth"] = float(raw_params["drill_face_depth"])
        if "drill_edge_diameter" in raw_params and raw_params["drill_edge_diameter"] is not None:
            raw_params["drill_edge_diameter"] = float(raw_params["drill_edge_diameter"])
        if "drill_edge_depth" in raw_params and raw_params["drill_edge_depth"] is not None:
            raw_params["drill_edge_depth"] = float(raw_params["drill_edge_depth"])
        if "shelf_pin_offset_y" in raw_params and raw_params["shelf_pin_offset_y"] is not None:
            raw_params["shelf_pin_offset_y"] = float(raw_params["shelf_pin_offset_y"])
        if "h" in raw_params and raw_params["h"] is not None:
            raw_params["h"] = float(raw_params["h"])
        if "h1" in raw_params and raw_params["h1"] is not None:
            raw_params["h1"] = float(raw_params["h1"])

        if "diameter" not in raw_params or raw_params["diameter"] is None:
            raw_params["diameter"] = float(
                raw_params.get("drill_face_diameter")
                or raw_params.get("d1")
                or preset.get("diameter")
                or 7.0
            )
        else:
            raw_params["diameter"] = float(raw_params["diameter"])

        if "depth" not in raw_params or raw_params["depth"] is None:
            raw_params["depth"] = float(
                raw_params.get("drill_edge_depth")
                or preset.get("depth")
                or 42.0
            )
        else:
            raw_params["depth"] = float(raw_params["depth"])

        if "center_ratio" in raw_params and raw_params["center_ratio"] is not None:
            raw_params["center_ratio"] = float(raw_params["center_ratio"])

        if "center_offset" in raw_params and raw_params["center_offset"] is not None:
            raw_params["center_offset"] = float(raw_params["center_offset"])

        if "position_t" in raw_params and raw_params["position_t"] is not None:
            raw_params["position_t"] = float(raw_params["position_t"])

        is_scheme = (
            self.preset_id == JOINT_SCHEME_PRESET_ID
            or isinstance(raw_params.get("scheme"), dict)
            or bool(raw_params.get("scheme_id"))
        )
        if not is_scheme and (self.preset_id == SINGLE_FASTENER_PRESET_ID or bool(raw_params.get("single"))):
            raw_params["single"] = True
            raw_params["count"] = 1
            raw_params["pitch"] = None

        self.params = raw_params

    @property
    def margin(self) -> float:
        m_val = self.params.get("margin")
        return float(m_val) if m_val is not None else 50.0

    @margin.setter
    def margin(self, value: float) -> None:
        self.params["margin"] = float(value)

    @property
    def pitch(self) -> float | None:
        val = self.params.get("pitch")
        return float(val) if (val is not None and float(val) > 1e-6) else None

    @pitch.setter
    def pitch(self, value: float | None) -> None:
        self.params["pitch"] = float(value) if (value is not None and float(value) > 1e-6) else None

    @property
    def count(self) -> int | None:
        val = self.params.get("count")
        return int(val) if (val is not None and int(val) > 0) else None

    @count.setter
    def count(self, value: int | None) -> None:
        self.params["count"] = int(value) if (value is not None and int(value) > 0) else None

    @property
    def diameter(self) -> float:
        return float(self.params.get("diameter") or 7.0)

    @diameter.setter
    def diameter(self, value: float) -> None:
        self.params["diameter"] = float(value)

    @property
    def depth(self) -> float:
        return float(self.params.get("depth") or 42.0)

    @depth.setter
    def depth(self, value: float) -> None:
        self.params["depth"] = float(value)

    def apply_preset(self, preset_id: str) -> bool:
        """Обновляет пресет, `fastener_id` и параметры раскладки из справочника `FASTENER_PRESETS`."""
        preset = get_fastener_preset(preset_id) or FASTENER_PRESETS.get(preset_id, {})
        if not preset:
            return False
        self.preset_id = str(preset_id)
        if preset.get("fastener_id"):
            self.fastener_id = str(preset["fastener_id"])
        m_val = preset.get("margin")
        self.params["margin"] = float(m_val) if m_val is not None else 50.0
        p_val = preset.get("pitch")
        self.params["pitch"] = float(p_val) if p_val is not None else None
        c_val = preset.get("count")
        self.params["count"] = int(c_val) if c_val is not None else None
        self.params["diameter"] = float(preset.get("diameter") or self.diameter)
        self.params["depth"] = float(preset.get("depth") or self.depth)
        self.params.pop("scheme", None)
        self.params.pop("scheme_id", None)
        self.params.pop("scheme_name", None)
        if self.preset_id == SINGLE_FASTENER_PRESET_ID or bool(preset.get("single")):
            self.params["single"] = True
            self.params["count"] = 1
            self.params["pitch"] = None
        else:
            self.params.pop("single", None)
            self.params.pop("position_t", None)
        return True

    def snapshot_state(self) -> dict[str, Any]:
        """Возвращает полный словарь состояния записи для команд Undo/Redo."""
        return {
            "preset_id": str(self.preset_id),
            "fastener_id": str(self.fastener_id),
            "params": dict(self.params),
        }

    def restore_state(self, state: dict[str, Any]) -> None:
        """Восстанавливает состояние записи из снимка."""
        if "preset_id" in state:
            self.preset_id = str(state["preset_id"])
        if "fastener_id" in state:
            self.fastener_id = str(state["fastener_id"])
        if isinstance(state.get("params"), dict):
            self.params = dict(state["params"])

    def clone(self, *, new_id: bool = True) -> "JointRecord":
        return JointRecord(
            uid="" if new_id else self.uid,
            panel_a_uid=self.panel_a_uid,
            panel_b_uid=self.panel_b_uid,
            preset_id=self.preset_id,
            fastener_id=self.fastener_id,
            params=dict(self.params),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "uid": str(self.uid),
            "panel_a_uid": str(self.panel_a_uid),
            "panel_b_uid": str(self.panel_b_uid),
            "preset_id": str(self.preset_id),
            "fastener_id": str(self.fastener_id),
            "params": dict(self.params),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "JointRecord":
        if isinstance(data, cls):
            return data.clone(new_id=False)
        return cls(
            uid=str(data.get("uid") or ""),
            panel_a_uid=str(data.get("panel_a_uid") or ""),
            panel_b_uid=str(data.get("panel_b_uid") or ""),
            preset_id=str(data.get("preset_id") or "confirmat_3"),
            fastener_id=str(data.get("fastener_id") or ""),
            params=dict(data.get("params") or {}) if isinstance(data.get("params"), dict) else {},
        )

    @classmethod
    def from_scheme(
        cls,
        scheme: Any,
        panel_a_uid: str,
        panel_b_uid: str,
        *,
        uid: str = "",
    ) -> "JointRecord":
        """Создаёт ``JointRecord`` из параметрической схемы стыка ``JointScheme``."""
        from domain.joint_schemes import JointScheme

        sch = scheme if isinstance(scheme, JointScheme) else JointScheme.from_dict(scheme)
        main_ref = sch.main_fastener
        params: dict[str, Any] = {
            "scheme_id": sch.id,
            "scheme_name": sch.name,
            "scheme": sch.to_dict(force_embed_model=True),
            "margin": float(sch.edge_offset_mm),
            "pitch": None,
            "count": None,
            "diameter": main_ref.effective_diameter(fallback=7.0),
            "depth": main_ref.effective_depth(fallback=42.0),
        }
        if main_ref.drill_face_diameter is not None:
            params["drill_face_diameter"] = float(main_ref.drill_face_diameter)
        if main_ref.drill_face_depth is not None:
            params["drill_face_depth"] = float(main_ref.drill_face_depth)
        if main_ref.drill_edge_diameter is not None:
            params["drill_edge_diameter"] = float(main_ref.drill_edge_diameter)
        if main_ref.drill_edge_depth is not None:
            params["drill_edge_depth"] = float(main_ref.drill_edge_depth)
        if main_ref.shelf_pin_offset_y is not None:
            params["fastener_type"] = "shelf_pin"
            params["shelf_pin_offset_y"] = float(main_ref.shelf_pin_offset_y)
        elif getattr(main_ref, "is_shelf_pin", False):
            params["fastener_type"] = "shelf_pin"
        if main_ref.hinge_params:
            params["fastener_type"] = "hinge"
            params["hinge_params"] = dict(main_ref.hinge_params)
        elif main_ref.is_hinge:
            params["fastener_type"] = "hinge"
        if main_ref.corner_bracket_params:
            params["fastener_type"] = "corner_bracket"
            params["corner_bracket_params"] = dict(main_ref.corner_bracket_params)
        elif main_ref.is_corner_bracket:
            params["fastener_type"] = "corner_bracket"
        if main_ref.double_minifix_params:
            params["fastener_type"] = "double_minifix"
            params["double_minifix_params"] = dict(main_ref.double_minifix_params)
        elif main_ref.is_double_minifix:
            params["fastener_type"] = "double_minifix"
        return cls(
            uid=uid,
            panel_a_uid=panel_a_uid,
            panel_b_uid=panel_b_uid,
            preset_id=JOINT_SCHEME_PRESET_ID,
            fastener_id=main_ref.fastener_id,
            params=params,
        )


def holes_equal(a: tuple, b: tuple, tol: float = 1e-4) -> bool:
    """Сравнивает два кортежа отверстий `(lx, ly, lz, radius, depth, axis)` с допуском `tol`."""
    if len(a) < 6 or len(b) < 6:
        return False
    if str(a[5]).upper() != str(b[5]).upper():
        return False
    return all(abs(float(a[i]) - float(b[i])) <= tol for i in range(5))


def _contains_hole(holes_list: list[tuple], target: tuple, tol: float = 1e-4) -> bool:
    return any(holes_equal(h, target, tol=tol) for h in holes_list)


def hole_geometry(hole) -> tuple:
    """Первые 6 полей отверстия (lx, ly, lz, radius, depth, axis)."""
    h = tuple(hole)
    if len(h) < 6:
        raise ValueError("hole must have at least 6 fields")
    return (float(h[0]), float(h[1]), float(h[2]), float(h[3]), float(h[4]), str(h[5]))


def hole_joint_uid(hole) -> str:
    """Метка стыка (7-й элемент), если есть; иначе пустая строка.

    Метки ассоциативных ссылок (`a:<uid>`) не считаются joint-метками.
    """
    if hole is None or len(hole) < 7:
        return ""
    raw = str(hole[6] or "").strip()
    if not raw or raw.startswith("a:"):
        return ""
    return raw


def tag_joint_hole(hole, joint_uid: str) -> tuple:
    """Возвращает отверстие с меткой joint_uid (геометрия без изменений)."""
    g = hole_geometry(hole)
    uid = str(joint_uid or "").strip()
    if not uid:
        return g
    # Не допускаем путаницу с assoc-префиксом
    if uid.startswith("a:"):
        uid = uid[2:]
    return g + (uid,)


def extract_manual_holes(panel) -> list[tuple]:
    """Возвращает отверстия, поставленные вручную (не JointRecord и не AssocRef).

    Приоритет: 7-й элемент owner-метки (формат ≥0.0.8).
    Fallback: совпадение координат с ``panel.joint_hole_map`` (legacy ≤0.0.7).
    """
    raw_holes = list(getattr(panel, "holes", []) or [])
    jmap = getattr(panel, "joint_hole_map", None) or {}

    remaining_joint_holes: list[tuple] = []
    for hlist in jmap.values():
        for jh in hlist or []:
            if len(jh) >= 6:
                remaining_joint_holes.append(hole_geometry(jh))

    manual: list[tuple] = []
    for h in raw_holes:
        if len(h) < 6:
            continue
        # Явная метка стыка — не ручное
        if hole_joint_uid(h):
            continue
        # Метка ассоциативной ссылки (a:<uid>) — не ручное
        raw_tag = str(h[6] or "").strip() if len(h) >= 7 else ""
        if raw_tag.startswith("a:"):
            continue
        h6 = hole_geometry(h)
        matched_idx = None
        for idx, jh in enumerate(remaining_joint_holes):
            if holes_equal(h6, jh):
                matched_idx = idx
                break
        if matched_idx is not None:
            remaining_joint_holes.pop(matched_idx)
        else:
            # Сохраняем полный кортеж (без метки) как ручное
            manual.append(h6)
    return manual


def is_scheme_joint_record(record: JointRecord | None) -> bool:
    """True, если запись стыка построена по схеме стыка (``JointScheme``)."""
    if record is None:
        return False
    params = record.params if isinstance(record.params, dict) else {}
    return (
        str(getattr(record, "preset_id", "")) == JOINT_SCHEME_PRESET_ID
        or isinstance(params.get("scheme"), dict)
        or bool(params.get("scheme_id"))
    )


def resolve_joint_scheme(record: JointRecord | None):
    """Возвращает ``JointScheme`` для записи стыка (из встроенного снимка или библиотеки)."""
    if record is None or not is_scheme_joint_record(record):
        return None
    from domain.joint_schemes import JointScheme, get_joint_scheme_by_id

    params = record.params if isinstance(record.params, dict) else {}
    raw_scheme = params.get("scheme")
    if isinstance(raw_scheme, dict):
        return JointScheme.from_dict(raw_scheme)
    sid = str(params.get("scheme_id") or "").strip()
    if sid:
        return get_joint_scheme_by_id(sid)
    return None


def is_hinge_joint_record(record: JointRecord | None) -> bool:
    """True, если запись стыка относится к мебельной петле (одиночной или по схеме)."""
    if record is None:
        return False
    params = record.params if isinstance(record.params, dict) else {}
    if str(params.get("fastener_type") or "").lower().strip() == "hinge":
        return True
    if isinstance(params.get("hinge_params"), dict) and params.get("hinge_params"):
        return True
    if str(getattr(record, "fastener_id", "") or "").startswith("ctor_hinge_"):
        return True
    if is_scheme_joint_record(record):
        sch = resolve_joint_scheme(record)
        if sch is not None:
            if getattr(sch.main_fastener, "is_hinge", False):
                return True
            if sch.aux_fastener is not None and getattr(sch.aux_fastener, "is_hinge", False):
                return True
    return False


def is_corner_bracket_joint_record(record: JointRecord | None) -> bool:
    """True, если запись стыка относится к мебельному уголку (одиночному или по схеме)."""
    if record is None:
        return False
    params = record.params if isinstance(record.params, dict) else {}
    if str(params.get("fastener_type") or "").lower().strip() == "corner_bracket":
        return True
    if isinstance(params.get("corner_bracket_params"), dict) and params.get("corner_bracket_params"):
        return True
    if str(getattr(record, "fastener_id", "") or "").startswith("ctor_corner_bracket_"):
        return True
    if is_scheme_joint_record(record):
        sch = resolve_joint_scheme(record)
        if sch is not None:
            if getattr(sch.main_fastener, "is_corner_bracket", False):
                return True
            if sch.aux_fastener is not None and getattr(sch.aux_fastener, "is_corner_bracket", False):
                return True
    return False


def is_double_minifix_joint_record(record: JointRecord | None) -> bool:
    """True, если запись стыка относится к двухсторонней стяжке (одиночной или по схеме)."""
    if record is None:
        return False
    params = record.params if isinstance(record.params, dict) else {}
    if str(params.get("fastener_type") or "").lower().strip() == "double_minifix":
        return True
    if isinstance(params.get("double_minifix_params"), dict) and params.get("double_minifix_params"):
        return True
    if str(getattr(record, "fastener_id", "") or "").startswith("ctor_double_minifix_"):
        return True
    if is_scheme_joint_record(record):
        sch = resolve_joint_scheme(record)
        if sch is not None and (
            getattr(sch.main_fastener, "is_double_minifix", False)
            or (sch.aux_fastener is not None and getattr(sch.aux_fastener, "is_double_minifix", False))
        ):
            return True
    return False


def find_joint_for_record(
    panel_a,
    panel_b,
    record: JointRecord | None = None,
    *,
    all_panels: list[Any] | None = None,
) -> Joint | None:
    """Ищет контакт двух панелей с учётом типа записи (обычный стык, петля или двойная стяжка)."""
    if is_hinge_joint_record(record):
        params = record.params if (record is not None and isinstance(record.params, dict)) else {}
        facade_side = str(params.get("facade_side") or "auto")
        return find_hinge_joint(panel_a, panel_b, tol=6.0, facade_side=facade_side)
    if is_double_minifix_joint_record(record):
        params = record.params if (record is not None and isinstance(record.params, dict)) else {}
        part_uid = str(params.get("partition_panel_uid") or "").strip()
        return find_double_minifix_joint(
            panel_a, panel_b, all_panels=all_panels, partition_uid=part_uid, tol=3.0,
        )
    joint = find_joint(panel_a, panel_b)
    if joint is None:
        joint = find_joint(panel_a, panel_b, tol=3.0)
    return joint


def is_single_joint_record(record: JointRecord | None) -> bool:
    """True, если запись стыка описывает одиночный перемещаемый крепёж (1 шт вдоль стыка)."""
    if record is None or is_scheme_joint_record(record):
        return False
    params = record.params if isinstance(record.params, dict) else {}
    if bool(params.get("single")) or str(getattr(record, "preset_id", "")) == SINGLE_FASTENER_PRESET_ID:
        return True
    return record.pitch is None and record.count == 1


def update_single_joint_position_state(
    record: JointRecord,
    joint: Joint,
    t_pos: float,
) -> dict[str, Any]:
    """Строит новое состояние ``JointRecord`` после перемещения одиночного крепежа вдоль стыка.

    ``t_pos`` — координата вдоль ``joint.slide_dir`` (в координатах ``[t_min, t_max]``, мм).
    Поперечная координата всегда остаётся в середине стыка.
    """
    params = record.params if isinstance(record.params, dict) else {}
    diameter = float(params.get("diameter") or 7.0)
    raw_margin = params.get("margin")
    eff_margin = single_joint_edge_margin(
        diameter=diameter,
        margin=float(raw_margin) if raw_margin is not None else None,
    )
    t0 = float(joint.t_min) + eff_margin
    t1 = float(joint.t_max) - eff_margin
    if t1 < t0:
        t_clamped = 0.5 * (float(joint.t_min) + float(joint.t_max))
    else:
        t_clamped = min(max(float(t_pos), t0), t1)

    mid_t = 0.5 * (float(joint.t_min) + float(joint.t_max))
    new_state = record.to_dict()
    new_params = dict(new_state.get("params") or {})
    new_params["single"] = True
    new_params["count"] = 1
    new_params["pitch"] = None
    new_params["margin"] = float(eff_margin)
    new_params["position_t"] = round(float(t_clamped - float(joint.t_min)), 2)
    new_params["center_offset"] = round(float(t_clamped - mid_t), 2)
    new_params.pop("center_ratio", None)
    new_params.pop("center_t", None)
    new_state["params"] = new_params
    return new_state


def get_joint_slot_overrides(record: JointRecord | None) -> dict[str, float]:
    """Возвращает словарь ручных смещений отдельных крепежей стыка ``{slot_key: t_offset_mm}``."""
    if record is None or not isinstance(record.params, dict):
        return {}
    raw = record.params.get("fastener_offsets")
    if not isinstance(raw, dict):
        return {}
    out: dict[str, float] = {}
    for k, v in raw.items():
        sk = str(k or "").strip()
        if not sk:
            continue
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if math.isfinite(fv):
            out[sk] = fv
    return out


def compute_joint_record_points(joint: Joint, record: JointRecord) -> list[np.ndarray]:
    """Вычисляет мировые точки сверления на стыке `joint` по параметрам `record`."""
    if is_scheme_joint_record(record):
        scheme = resolve_joint_scheme(record)
        if scheme is None:
            return []
        from domain.joint_schemes import evaluate_scheme_fasteners

        return [
            np.asarray(pl.point, dtype=float)
            for pl in evaluate_scheme_fasteners(
                joint, scheme, slot_overrides=get_joint_slot_overrides(record)
            )
        ]

    preset = get_fastener_preset(record.preset_id) if record.preset_id else {}
    params = record.params if isinstance(record.params, dict) else {}

    diameter = float(params.get("diameter") or preset.get("diameter") or 7.0)

    # Одиночный крепёж: 1 точка строго по центру стыка (mid_s), свободно позиционируемая вдоль slide_dir
    if is_single_joint_record(record):
        raw_margin = params.get("margin")
        eff_margin = single_joint_edge_margin(
            diameter=diameter,
            margin=float(raw_margin) if raw_margin is not None else None,
        )
        mid_t = 0.5 * (float(joint.t_min) + float(joint.t_max))
        mid_s = 0.5 * (float(joint.s_min) + float(joint.s_max))
        if params.get("position_t") is not None:
            raw_t = float(joint.t_min) + float(params["position_t"])
        elif params.get("center_t") is not None:
            raw_t = float(params["center_t"])
        elif params.get("center_offset") is not None:
            raw_t = mid_t + float(params["center_offset"])
        elif params.get("center_ratio") is not None:
            ratio = min(max(float(params["center_ratio"]), 0.0), 1.0)
            raw_t = float(joint.t_min) + ratio * float(joint.t_max - joint.t_min)
        else:
            raw_t = mid_t

        t0 = float(joint.t_min) + eff_margin
        t1 = float(joint.t_max) - eff_margin
        t = mid_t if t1 < t0 else min(max(raw_t, t0), t1)
        return [
            np.asarray(joint.origin, dtype=float)
            + float(t) * np.asarray(joint.slide_dir, dtype=float)
            + mid_s * np.asarray(joint.slide_dir2, dtype=float)
        ]

    p_margin = params.get("margin")
    pr_margin = preset.get("margin")
    margin = (
        float(p_margin)
        if p_margin is not None
        else (float(pr_margin) if pr_margin is not None else 50.0)
    )
    pitch_val = params.get("pitch") if "pitch" in params else preset.get("pitch")
    pitch = float(pitch_val) if (pitch_val is not None and float(pitch_val) > 1e-6) else None

    count_val = params.get("count") if "count" in params else preset.get("count")
    count = int(count_val) if (count_val is not None and int(count_val) > 0) else None

    center_t: float | None = None
    if params.get("center_ratio") is not None:
        ratio = min(max(float(params["center_ratio"]), 0.0), 1.0)
        center_t = float(joint.t_min) + ratio * float(joint.t_max - joint.t_min)
    elif params.get("center_t") is not None:
        center_t = float(params["center_t"])
    elif params.get("center_offset") is not None:
        mid_t = 0.5 * (float(joint.t_min) + float(joint.t_max))
        center_t = mid_t + float(params["center_offset"])

    pts = joint_array_points(
        joint,
        count=count,
        margin=margin,
        diameter=diameter,
        center_t=center_t,
        pitch=pitch,
    )
    overrides = get_joint_slot_overrides(record)
    if not overrides:
        return pts

    origin = np.asarray(joint.origin, dtype=float)
    sdir = np.asarray(joint.slide_dir, dtype=float)
    sdir2 = np.asarray(joint.slide_dir2, dtype=float)
    mid_s = 0.5 * (float(joint.s_min) + float(joint.s_max))
    mid_t = 0.5 * (float(joint.t_min) + float(joint.t_max))
    safe_edge = single_joint_edge_margin(diameter=diameter)
    t0 = float(joint.t_min) + safe_edge
    t1 = float(joint.t_max) - safe_edge
    shifted: list[np.ndarray] = []
    for idx, pt in enumerate(pts, start=1):
        sk = f"main:{idx}"
        if sk in overrides:
            t_val = mid_t if t1 < t0 else min(max(float(joint.t_min) + overrides[sk], t0), t1)
            shifted.append(origin + float(t_val) * sdir + mid_s * sdir2)
        else:
            shifted.append(pt)
    return shifted


def compute_joint_record_placements(joint: Joint, record: JointRecord) -> list[dict[str, Any]]:
    """Возвращает полный список позиций крепежа (с параметрами сверления) для записи ``record``.

    Для схем стыков (``JointScheme``) возвращает как основную, так и дополнительную фурнитуру
    со своими ``slot_key``, ``fastener_id``, диаметрами, глубинами, именами и артикулами.
    """
    if is_scheme_joint_record(record):
        scheme = resolve_joint_scheme(record)
        if scheme is None:
            return []
        from domain.joint_schemes import evaluate_scheme_fasteners

        return [
            {
                "role": pl.role,
                "slot_key": str(pl.slot_key),
                "point": np.asarray(pl.point, dtype=float),
                "t": float(pl.t),
                "main_index": int(pl.main_index),
                "fastener_id": str(pl.fastener_id),
                "name": str(pl.name),
                "article": str(pl.article),
                "diameter": float(pl.diameter),
                "depth": float(pl.depth),
                "face_diameter": pl.face_diameter,
                "face_depth": getattr(pl, "face_depth", None),
                "edge_diameter": pl.edge_diameter,
                "edge_depth": pl.edge_depth,
                "butt_edge_depth": getattr(pl, "butt_edge_depth", None),
                "cam_diameter": getattr(pl, "cam_diameter", None),
                "cam_depth": getattr(pl, "cam_depth", None),
                "cam_offset_x": getattr(pl, "cam_offset_x", None),
                "edge_offset_y": getattr(pl, "edge_offset_y", None),
                "face_offset_a": getattr(pl, "face_offset_a", None),
                "shelf_pin_offset_y": getattr(pl, "shelf_pin_offset_y", None),
                "hinge_params": getattr(pl, "hinge_params", None),
                "corner_bracket_params": (
                    {
                        **dict(getattr(pl, "corner_bracket_params")),
                        **(
                            {"bracket_side": int(record.params["bracket_side"])}
                            if isinstance(record.params, dict) and record.params.get("bracket_side") is not None
                            else {}
                        ),
                        **(
                            {"swap_wings": bool(record.params["swap_wings"])}
                            if isinstance(record.params, dict) and "swap_wings" in record.params
                            else {}
                        ),
                    }
                    if isinstance(getattr(pl, "corner_bracket_params", None), dict)
                    and getattr(pl, "corner_bracket_params", None)
                    else None
                ),
                "double_minifix_params": (
                    {
                        **dict(getattr(pl, "double_minifix_params")),
                        **(
                            {"cam_side": int(record.params["cam_side"])}
                            if isinstance(record.params, dict) and record.params.get("cam_side") is not None
                            else {}
                        ),
                    }
                    if isinstance(getattr(pl, "double_minifix_params", None), dict)
                    and getattr(pl, "double_minifix_params", None)
                    else None
                ),
            }
            for pl in evaluate_scheme_fasteners(
                joint, scheme, slot_overrides=get_joint_slot_overrides(record)
            )
        ]

    preset = get_fastener_preset(record.preset_id) if record.preset_id else {}
    params = record.params if isinstance(record.params, dict) else {}
    fastener_id = str(record.fastener_id or preset.get("fastener_id") or "")
    diameter = float(params.get("diameter") or preset.get("diameter") or 7.0)
    depth = float(params.get("depth") or preset.get("depth") or 42.0)
    raw_face_dia = (
        params.get("drill_face_diameter")
        if params.get("drill_face_diameter") is not None
        else params.get("d1")
    )
    raw_face_dep = params.get("drill_face_depth")
    raw_edge_dia = (
        params.get("drill_edge_diameter")
        if params.get("drill_edge_diameter") is not None
        else params.get("d2")
    )
    raw_edge_dep = params.get("drill_edge_depth")
    raw_butt_dep = params.get("drill_butt_depth")
    face_dia = max(0.0, float(raw_face_dia)) if raw_face_dia is not None else None
    face_dep = max(0.0, float(raw_face_dep)) if raw_face_dep is not None else None
    edge_dia = max(0.0, float(raw_edge_dia)) if raw_edge_dia is not None else None
    edge_dep = max(0.0, float(raw_edge_dep)) if raw_edge_dep is not None else None
    butt_dep = max(0.0, float(raw_butt_dep)) if raw_butt_dep is not None else None
    raw_cam_d = params.get("cam_diameter")
    raw_cam_h = params.get("cam_depth")
    raw_cam_x = params.get("cam_offset_x")
    cam_dia = float(raw_cam_d) if (raw_cam_d is not None and float(raw_cam_d) > 0) else None
    cam_dep = float(raw_cam_h) if (raw_cam_h is not None and float(raw_cam_h) > 0) else None
    cam_off_x = float(raw_cam_x) if (raw_cam_x is not None and float(raw_cam_x) > 0) else None
    raw_sp_y = params.get("shelf_pin_offset_y")
    shelf_pin_y = float(raw_sp_y) if raw_sp_y is not None else None
    raw_hp = params.get("hinge_params")
    hinge_params = dict(raw_hp) if isinstance(raw_hp, dict) and raw_hp else None
    raw_cb = params.get("corner_bracket_params")
    cb_params: dict[str, Any] | None = dict(raw_cb) if isinstance(raw_cb, dict) and raw_cb else None
    if cb_params is not None:
        if params.get("bracket_side") is not None and "bracket_side" not in cb_params:
            cb_params["bracket_side"] = int(params["bracket_side"])
        if "swap_wings" in params and "swap_wings" not in cb_params:
            cb_params["swap_wings"] = bool(params["swap_wings"])
    raw_dm = params.get("double_minifix_params")
    dm_params: dict[str, Any] | None = dict(raw_dm) if isinstance(raw_dm, dict) and raw_dm else None
    if dm_params is not None and params.get("cam_side") is not None and "cam_side" not in dm_params:
        dm_params["cam_side"] = int(params["cam_side"])
    base_name = _fastener_display_name(record)
    article = str(params.get("article") or params.get("sku") or "").strip()

    origin = np.asarray(joint.origin, dtype=float)
    sdir = np.asarray(joint.slide_dir, dtype=float)
    pts = compute_joint_record_points(joint, record)
    out: list[dict[str, Any]] = []
    for idx, pt in enumerate(pts, start=1):
        pt_arr = np.asarray(pt, dtype=float)
        t_val = float(np.dot(pt_arr - origin, sdir))
        out.append(
            {
                "role": "main",
                "slot_key": f"main:{idx}",
                "point": pt_arr,
                "t": t_val,
                "main_index": idx,
                "fastener_id": fastener_id,
                "name": base_name,
                "article": article,
                "diameter": diameter,
                "depth": depth,
                "face_diameter": face_dia,
                "face_depth": face_dep,
                "edge_diameter": edge_dia,
                "edge_depth": edge_dep,
                "butt_edge_depth": butt_dep,
                "cam_diameter": cam_dia,
                "cam_depth": cam_dep,
                "cam_offset_x": cam_off_x,
                "shelf_pin_offset_y": shelf_pin_y,
                "hinge_params": hinge_params,
                "corner_bracket_params": cb_params,
                "double_minifix_params": dm_params,
            }
        )
    return out


def _fastener_display_name(jr: JointRecord) -> str:
    """Человекочитаемое название одиночной фурнитуры для элемента стыка в структуре модели."""
    params = jr.params if isinstance(jr.params, dict) else {}
    custom_name = str(params.get("custom_name") or "").strip()
    if custom_name:
        return custom_name
    ftype = str(params.get("fastener_type") or "").lower().strip()
    if ftype == "hinge" or isinstance(params.get("hinge_params"), dict):
        return "Петля"
    if ftype == "corner_bracket" or isinstance(params.get("corner_bracket_params"), dict):
        return "Уголок"
    if ftype == "double_minifix" or isinstance(params.get("double_minifix_params"), dict):
        return "Двухсторонняя стяжка"
    if ftype == "shelf_pin" or params.get("shelf_pin_offset_y") is not None:
        return "Полкодержатель"
    preset = get_fastener_preset(jr.preset_id) if jr.preset_id else {}
    fid = str(jr.fastener_id or preset.get("fastener_id") or "").lower()
    if "hinge" in fid:
        return "Петля"
    if "corner_bracket" in fid or "bracket" in fid:
        return "Уголок"
    if "double_minifix" in fid:
        return "Двухсторонняя стяжка"
    if "shelf_pin" in fid:
        return "Полкодержатель"
    if "minifix" in fid or "eccentric" in fid:
        return "Эксцентрик (Minifix)"
    if "dowel" in fid or str(jr.preset_id or "").startswith("dowel"):
        return "Шкант"
    if "confirmat" in fid or str(jr.preset_id or "").startswith("confirmat"):
        return "Конфирмат"
    if "screw" in fid:
        return "Саморез"
    label = str(preset.get("label") or "").strip()
    if label:
        return label.split("·")[0].split("(")[0].strip() or "Фурнитура"
    return "Фурнитура"
