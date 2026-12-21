# -*- coding: utf-8 -*-
"""Геометрия граней, якорей, модель AssocRef и маркировка ассоциативных отверстий."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
import math
from typing import Any
from uuid import uuid4
import numpy as np

from domain.hole_utils import hole_geometry

_log = logging.getLogger(__name__)

# Имена граней в локальных осях панели (нормаль наружу от объёма).
FACE_NAMES = ("X+", "X-", "Y+", "Y-", "Z+", "Z-")

# Режимы опорной точки (якоря) на грани source-панели.
ANCHOR_MODES = ("center", "min_min", "max_min", "min_max", "max_max")
ANCHOR_LABELS = {
    "center": "Центр грани",
    "min_min": "Угол (u⁻, v⁻)",
    "max_min": "Угол (u⁺, v⁻)",
    "min_max": "Угол (u⁻, v⁺)",
    "max_max": "Угол (u⁺, v⁺)",
}

# Допуски диагностики привязки к грани (мм / градусы)
FACE_BOUNDS_TOL_MM = 1.5
TARGET_BOUNDS_TOL_MM = 1.5
FACE_DRIFT_ANGLE_DEG = 15.0

_FACE_AXIS = {
    "X+": 0,
    "X-": 0,
    "Y+": 1,
    "Y-": 1,
    "Z+": 2,
    "Z-": 2,
}
_FACE_SIGN = {
    "X+": 1.0,
    "X-": -1.0,
    "Y+": 1.0,
    "Y-": -1.0,
    "Z+": 1.0,
    "Z-": -1.0,
}


def _norm_face(name: str) -> str:
    key = str(name or "").strip().upper().replace(" ", "")
    aliases = {
        "XP": "X+",
        "XM": "X-",
        "YP": "Y+",
        "YM": "Y-",
        "ZP": "Z+",
        "ZM": "Z-",
        "+X": "X+",
        "-X": "X-",
        "+Y": "Y+",
        "-Y": "Y-",
        "+Z": "Z+",
        "-Z": "Z-",
        "MAX_X": "X+",
        "MIN_X": "X-",
        "MAX_Y": "Y+",
        "MIN_Y": "Y-",
        "MAX_Z": "Z+",
        "MIN_Z": "Z-",
    }
    key = aliases.get(key, key)
    if key not in FACE_NAMES:
        raise ValueError(f"Unknown face name: {name!r}")
    return key


def _norm_anchor(name: str | None) -> str:
    key = str(name or "center").strip().lower()
    return key if key in ANCHOR_MODES else "center"


def _norm_vec3_tuple(raw: Any) -> tuple[float, float, float] | None:
    if raw is None or isinstance(raw, (str, bytes)):
        return None
    try:
        vals = (float(raw[0]), float(raw[1]), float(raw[2]))
    except (TypeError, ValueError, IndexError):
        return None
    if not all(math.isfinite(x) for x in vals):
        return None
    return vals


def panel_face_extents(panel, face: str) -> tuple[float, float]:
    """Габариты `(u_span, v_span)` выбранной грани панели в миллиметрах."""
    face = _norm_face(face)
    ax = _FACE_AXIS[face]
    dims = (
        abs(float(panel.width)),
        abs(float(panel.height)),
        abs(float(panel.depth)),
    )
    other = [i for i in (0, 1, 2) if i != ax]
    return float(dims[other[0]]), float(dims[other[1]])


def face_anchor_offset(u_span: float, v_span: float, anchor: str = "center") -> tuple[float, float]:
    """Смещение `(du, dv)` от центра грани до выбранного якоря."""
    mode = _norm_anchor(anchor)
    hu = 0.5 * abs(float(u_span))
    hv = 0.5 * abs(float(v_span))
    if mode == "min_min":
        return (-hu, -hv)
    if mode == "max_min":
        return (hu, -hv)
    if mode == "min_max":
        return (-hu, hv)
    if mode == "max_max":
        return (hu, hv)
    return (0.0, 0.0)


def panel_face_frame(panel, face: str) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Возвращает (origin_world, normal_world, u_axis_world, v_axis_world) для грани панели.

    origin — центр грани в мире.
    u, v — ортонормированный базис плоскости грани (из локальных осей панели).
    """
    face = _norm_face(face)
    ax = _FACE_AXIS[face]
    sign = _FACE_SIGN[face]

    dims = np.array(
        [float(panel.width), float(panel.height), float(panel.depth)],
        dtype=float,
    )
    local_center = dims * 0.5
    local_origin = local_center.copy()
    local_origin[ax] = dims[ax] if sign > 0 else 0.0

    # Локальные оси плоскости: две оставшиеся координатные оси
    other = [i for i in (0, 1, 2) if i != ax]
    local_u = np.zeros(3, dtype=float)
    local_v = np.zeros(3, dtype=float)
    local_u[other[0]] = 1.0
    local_v[other[1]] = 1.0
    local_n = np.zeros(3, dtype=float)
    local_n[ax] = sign

    def _to_world_vec(lx: float, ly: float, lz: float) -> np.ndarray:
        wx, wy, wz = panel.rotate_vector(lx, ly, lz)
        return np.array([wx, wy, wz], dtype=float)

    def _to_world_pt(lx: float, ly: float, lz: float) -> np.ndarray:
        wx, wy, wz = panel.local_to_world(lx, ly, lz)
        return np.array([wx, wy, wz], dtype=float)

    origin = _to_world_pt(float(local_origin[0]), float(local_origin[1]), float(local_origin[2]))
    normal = _to_world_vec(float(local_n[0]), float(local_n[1]), float(local_n[2]))
    u_axis = _to_world_vec(float(local_u[0]), float(local_u[1]), float(local_u[2]))
    v_axis = _to_world_vec(float(local_v[0]), float(local_v[1]), float(local_v[2]))

    n_len = float(np.linalg.norm(normal))
    u_len = float(np.linalg.norm(u_axis))
    v_len = float(np.linalg.norm(v_axis))
    if n_len < 1e-12 or u_len < 1e-12 or v_len < 1e-12:
        raise ValueError("Degenerate panel face frame")
    normal = normal / n_len
    u_axis = u_axis / u_len
    v_axis = v_axis / v_len
    return origin, normal, u_axis, v_axis


def face_point_world(
    panel,
    face: str,
    u: float,
    v: float,
    *,
    anchor: str = "center",
) -> np.ndarray:
    """Мировая точка: якорь грани (по умолчанию центр) + u * u_axis + v * v_axis."""
    origin, _n, u_axis, v_axis = panel_face_frame(panel, face)
    u_span, v_span = panel_face_extents(panel, face)
    au, av = face_anchor_offset(u_span, v_span, anchor)
    return origin + (au + float(u)) * u_axis + (av + float(v)) * v_axis


def capture_face_hint(source, face: str) -> dict[str, Any] | None:
    """Снимает компактный геометрический отпечаток грани source (нормаль, центр, габариты).

    Используется для обнаружения дрейфа грани после поворота детали и для авто-перепривязки.
    """
    if source is None:
        return None
    try:
        origin, normal, _ua, _va = panel_face_frame(source, face)
        u_span, v_span = panel_face_extents(source, face)
    except (ValueError, AttributeError) as exc:
        _log.debug("capture_face_hint failed: %s", exc)
        return None
    return {
        "normal": [round(float(normal[0]), 5), round(float(normal[1]), 5), round(float(normal[2]), 5)],
        "origin": [round(float(origin[0]), 3), round(float(origin[1]), 3), round(float(origin[2]), 3)],
        "extents": [round(float(u_span), 3), round(float(v_span), 3)],
    }


def _axis_from_normal(normal: np.ndarray) -> str:
    """Ближайшая координатная ось к нормали ('X'|'Y'|'Z')."""
    ax = int(np.argmax(np.abs(normal)))
    return ("X", "Y", "Z")[ax]


@dataclass
class AssocRef:
    """Параметрическая ассоциативная ссылка внутри блока.

    Поля:
    - ``uid``: id записи;
    - ``kind``: тип (MVP: ``face_hole``);
    - ``target_uid``: панель, на которой создаётся отверстие;
    - ``source_uid``: панель-источник геометрии;
    - ``source_face``: грань источника (``X+`` … ``Z-``);
    - ``params``: ``u``, ``v``, ``diameter``, ``depth``, ``axis`` (опционально),
      ``inset`` (смещение вдоль нормали грани в сторону target, мм);
    - ``anchor``: опорная точка на грани (``center``, ``min_min``, ``max_min``, ``min_max``, ``max_max``);
    - ``fixed``: режим заморозки (``fixed:true`` из face-attachments.md) — позиция берётся
      из ``fixed_local`` на target и не ломается при сдвиге/удалении source;
    - ``fixed_local`` / ``fixed_axis``: замороженные локальные координаты и ось отверстия;
    - ``face_hint``: опциональный отпечаток мировой нормали/центра грани для диагностики дрейфа.
    """

    uid: str = ""
    kind: str = "face_hole"
    target_uid: str = ""
    source_uid: str = ""
    source_face: str = "Z+"
    params: dict[str, Any] = field(default_factory=dict)
    anchor: str = "center"
    fixed: bool = False
    fixed_local: tuple[float, float, float] | None = None
    fixed_axis: str | None = None
    face_hint: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        self.uid = str(self.uid or "").strip() or str(uuid4())
        self.kind = str(self.kind or "face_hole").strip() or "face_hole"
        self.target_uid = str(self.target_uid or "").strip()
        self.source_uid = str(self.source_uid or "").strip()
        try:
            self.source_face = _norm_face(self.source_face)
        except ValueError:
            self.source_face = "Z+"
        self.anchor = _norm_anchor(self.anchor)
        self.fixed = bool(self.fixed)
        self.fixed_local = _norm_vec3_tuple(self.fixed_local)
        if self.fixed_axis is not None:
            fax = str(self.fixed_axis).strip().upper()
            self.fixed_axis = fax if fax in ("X", "Y", "Z") else None
        if isinstance(self.face_hint, dict):
            n_hint = _norm_vec3_tuple(self.face_hint.get("normal"))
            if n_hint is not None:
                clean_hint: dict[str, Any] = {"normal": list(n_hint)}
                o_hint = _norm_vec3_tuple(self.face_hint.get("origin"))
                if o_hint is not None:
                    clean_hint["origin"] = list(o_hint)
                ext = self.face_hint.get("extents")
                if isinstance(ext, (list, tuple)) and len(ext) >= 2:
                    try:
                        eu, ev = float(ext[0]), float(ext[1])
                        if math.isfinite(eu) and math.isfinite(ev):
                            clean_hint["extents"] = [eu, ev]
                    except (TypeError, ValueError) as exc:
                        _log.debug("Invalid face_hint extents ignored: %s", exc)
                self.face_hint = clean_hint
            else:
                self.face_hint = None
        else:
            self.face_hint = None

        raw = dict(self.params) if isinstance(self.params, dict) else {}
        raw.setdefault("u", 0.0)
        raw.setdefault("v", 0.0)
        raw.setdefault("diameter", 5.0)
        raw.setdefault("depth", 12.0)
        raw.setdefault("inset", 0.0)
        for key in ("u", "v", "diameter", "depth", "inset"):
            try:
                raw[key] = float(raw[key])
            except (TypeError, ValueError):
                raw[key] = 0.0 if key in ("u", "v", "inset") else (5.0 if key == "diameter" else 12.0)
        if raw.get("axis") is not None:
            ax = str(raw["axis"]).strip().upper()
            raw["axis"] = ax if ax in ("X", "Y", "Z") else None
        self.params = raw

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "uid": str(self.uid),
            "kind": str(self.kind),
            "target_uid": str(self.target_uid),
            "source_uid": str(self.source_uid),
            "source_face": str(self.source_face),
            "params": dict(self.params),
        }
        if self.anchor != "center":
            out["anchor"] = str(self.anchor)
        if self.fixed:
            out["fixed"] = True
            if self.fixed_local is not None:
                out["fixed_local"] = [
                    float(self.fixed_local[0]),
                    float(self.fixed_local[1]),
                    float(self.fixed_local[2]),
                ]
            if self.fixed_axis in ("X", "Y", "Z"):
                out["fixed_axis"] = str(self.fixed_axis)
        if self.face_hint is not None:
            out["face_hint"] = dict(self.face_hint)
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any] | "AssocRef") -> "AssocRef":
        if isinstance(data, AssocRef):
            return cls(
                uid=data.uid,
                kind=data.kind,
                target_uid=data.target_uid,
                source_uid=data.source_uid,
                source_face=data.source_face,
                params=dict(data.params),
                anchor=data.anchor,
                fixed=data.fixed,
                fixed_local=data.fixed_local,
                fixed_axis=data.fixed_axis,
                face_hint=dict(data.face_hint) if isinstance(data.face_hint, dict) else None,
            )
        return cls(
            uid=str(data.get("uid") or ""),
            kind=str(data.get("kind") or "face_hole"),
            target_uid=str(data.get("target_uid") or ""),
            source_uid=str(data.get("source_uid") or ""),
            source_face=str(data.get("source_face") or "Z+"),
            params=dict(data.get("params") or {}) if isinstance(data.get("params"), dict) else {},
            anchor=str(data.get("anchor") or "center"),
            fixed=bool(data.get("fixed", False)),
            fixed_local=_norm_vec3_tuple(data.get("fixed_local")),
            fixed_axis=data.get("fixed_axis"),
            face_hint=dict(data["face_hint"]) if isinstance(data.get("face_hint"), dict) else None,
        )

    def clone(self, *, new_id: bool = True) -> "AssocRef":
        return AssocRef(
            uid="" if new_id else self.uid,
            kind=self.kind,
            target_uid=self.target_uid,
            source_uid=self.source_uid,
            source_face=self.source_face,
            params=dict(self.params),
            anchor=self.anchor,
            fixed=self.fixed,
            fixed_local=self.fixed_local,
            fixed_axis=self.fixed_axis,
            face_hint=dict(self.face_hint) if isinstance(self.face_hint, dict) else None,
        )


@dataclass(frozen=True)
class AssocAttachmentStatus:
    """Типизированная диагностика состояния привязки ``AssocRef`` (паттерн face-attachments.md)."""

    state: str
    severity: str  # "ok" | "warning" | "error"
    code: str
    message: str
    remedy: str = ""
    hole: tuple | None = None
    world_point: tuple[float, float, float] | None = None
    suggested_face: str | None = None
    drift_angle_deg: float = 0.0
    outside_mm: float = 0.0

    @property
    def is_healthy(self) -> bool:
        return self.severity == "ok"


def hole_assoc_uid(hole) -> str:
    """Uid ассоциативной записи из 7-го поля, если отверстие принадлежит AssocRef."""
    if hole is None or len(hole) < 7:
        return ""
    raw = str(hole[6] or "").strip()
    if raw.startswith("a:"):
        return raw[2:].strip()
    return ""


def tag_assoc_hole(hole, assoc_uid: str) -> tuple:
    """Помечает отверстие как порождённое AssocRef (префикс a: в 7-м поле)."""
    g = hole_geometry(hole)
    uid = str(assoc_uid or "").strip()
    if not uid:
        return g
    return g + (f"a:{uid}",)


def extract_assoc_holes(panel) -> list[tuple]:
    """Отверстия с меткой AssocRef (полный кортеж с 7-м полем)."""
    out: list[tuple] = []
    for h in list(getattr(panel, "holes", []) or []):
        if len(h) >= 7 and hole_assoc_uid(h):
            out.append(tuple(h))
    return out
