"""Чистые структуры данных параметрических обработок панели (скругления, фаски, пазы, вырезы).

Слой ``models/`` — только стандартная библиотека Python, без Qt, OpenCASCADE и I/O.
Все координаты задаются в локальной системе пласти/грани панели (мм), что гарантирует
стабильность при поворотах ``(rx, ry, rz)``, изменении габаритов и пересборке корпуса.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any
from uuid import uuid4

MODIFIER_KINDS: tuple[str, ...] = (
    "corner_fillet",
    "corner_chamfer",
    "groove",
    "rect_cutout",
    "circle_cutout",
    "corner_notch",
)

CORNER_KEYS: tuple[str, ...] = ("u0_v0", "u1_v0", "u0_v1", "u1_v1")
FACE_KEYS: tuple[str, ...] = ("X+", "X-", "Y+", "Y-", "Z+", "Z-")
ANCHOR_KEYS: tuple[str, ...] = ("u0_v0", "u1_v0", "u0_v1", "u1_v1", "center")
GROOVE_MODES: tuple[str, ...] = ("edge", "segment")
EDGE_SIDES: tuple[str, ...] = ("u0", "u1", "v0", "v1")
GROOVE_ALIGNS: tuple[str, ...] = ("center", "left", "right")

CORNER_MODIFIER_KINDS: frozenset[str] = frozenset(
    {"corner_fillet", "corner_chamfer", "corner_notch"}
)
FACE_MODIFIER_KINDS: frozenset[str] = frozenset(
    {"groove", "rect_cutout", "circle_cutout"}
)

MODIFIER_KIND_LABELS: dict[str, str] = {
    "corner_fillet": "Скругление",
    "corner_chamfer": "Скос / фаска",
    "groove": "Паз",
    "rect_cutout": "Прям. вырез",
    "circle_cutout": "Кругл. вырез",
    "corner_notch": "Угловой L-вырез",
}


def new_modifier_uid() -> str:
    """Стабильный идентификатор записи обработки на панели."""
    return str(uuid4())


def panel_plane_axes(thickness_axis: int) -> tuple[int, int, int]:
    """Возвращает индексы осей ``(u_axis, v_axis, t_axis)`` для пласти панели.

    Соглашение совпадает с ``domain.assoc_geom.panel_face_extents``:
    - ``thickness_axis == 0`` (X — вертикальная): ``U=Y (1), V=Z (2), T=X (0)``
    - ``thickness_axis == 1`` (Y — горизонтальная): ``U=X (0), V=Z (2), T=Y (1)``
    - ``thickness_axis == 2`` (Z — фронтальная): ``U=X (0), V=Y (1), T=Z (2)``
    """
    t_ax = int(thickness_axis) % 3
    others = [i for i in (0, 1, 2) if i != t_ax]
    return others[0], others[1], t_ax


def face_axes(face: str) -> tuple[int, int, int, int]:
    """Возвращает ``(u_axis, v_axis, normal_axis, sign)`` для грани ``X+``..``Z-``."""
    key = normalize_face_key(face)
    n_ax = {"X": 0, "Y": 1, "Z": 2}[key[0]]
    sign = 1 if key[1] == "+" else -1
    others = [i for i in (0, 1, 2) if i != n_ax]
    return others[0], others[1], n_ax, sign


def default_plate_face(thickness_axis: int, side: str = "+") -> str:
    """Возвращает имя лицевой пласти (``X+``, ``Y+`` или ``Z+``) по оси толщины."""
    ax_name = ("X", "Y", "Z")[int(thickness_axis) % 3]
    sgn = "-" if str(side or "+").strip() == "-" else "+"
    return f"{ax_name}{sgn}"


def normalize_corner_key(raw: Any) -> str:
    val = str(raw or "u0_v0").strip().lower()
    return val if val in CORNER_KEYS else "u0_v0"


def normalize_face_key(raw: Any, fallback: str = "Z+") -> str:
    val = str(raw or "").strip().upper().replace(" ", "")
    aliases = {
        "+X": "X+",
        "-X": "X-",
        "+Y": "Y+",
        "-Y": "Y-",
        "+Z": "Z+",
        "-Z": "Z-",
    }
    val = aliases.get(val, val)
    return val if val in FACE_KEYS else fallback


def normalize_anchor_key(raw: Any) -> str:
    val = str(raw or "center").strip().lower()
    aliases = {
        "min_min": "u0_v0",
        "max_min": "u1_v0",
        "min_max": "u0_v1",
        "max_max": "u1_v1",
    }
    val = aliases.get(val, val)
    return val if val in ANCHOR_KEYS else "center"


def _safe_float(raw: Any, default: float = 0.0) -> float:
    try:
        v = float(raw)
        return v if math.isfinite(v) else float(default)
    except (TypeError, ValueError):
        return float(default)


def _normalize_params(kind: str, raw: dict[str, Any] | None) -> dict[str, Any]:
    src = raw if isinstance(raw, dict) else {}
    if kind == "corner_fillet":
        return {"radius_mm": max(0.0, _safe_float(src.get("radius_mm", 20.0), 20.0))}
    if kind == "corner_chamfer":
        du = max(0.0, _safe_float(src.get("d_u_mm", 20.0), 20.0))
        dv = max(0.0, _safe_float(src.get("d_v_mm", du), du))
        return {"d_u_mm": du, "d_v_mm": dv}
    if kind == "groove":
        return {
            "width_mm": max(0.5, _safe_float(src.get("width_mm", 4.0), 4.0)),
            "depth_mm": max(0.5, _safe_float(src.get("depth_mm", 6.0), 6.0)),
            "offset_mm": max(0.0, _safe_float(src.get("offset_mm", 16.0), 16.0)),
            "start_u_mm": _safe_float(src.get("start_u_mm", 0.0), 0.0),
            "start_v_mm": _safe_float(src.get("start_v_mm", 0.0), 0.0),
            "end_u_mm": _safe_float(src.get("end_u_mm", 0.0), 0.0),
            "end_v_mm": _safe_float(src.get("end_v_mm", 0.0), 0.0),
            "through_ends": bool(src.get("through_ends", True)),
        }
    if kind == "rect_cutout":
        return {
            "offset_u_mm": _safe_float(src.get("offset_u_mm", 0.0), 0.0),
            "offset_v_mm": _safe_float(src.get("offset_v_mm", 0.0), 0.0),
            "size_u_mm": max(1.0, _safe_float(src.get("size_u_mm", 100.0), 100.0)),
            "size_v_mm": max(1.0, _safe_float(src.get("size_v_mm", 100.0), 100.0)),
            "corner_radius_mm": max(0.0, _safe_float(src.get("corner_radius_mm", 0.0), 0.0)),
            "through": bool(src.get("through", True)),
            "depth_mm": max(0.0, _safe_float(src.get("depth_mm", 0.0), 0.0)),
        }
    if kind == "circle_cutout":
        return {
            "offset_u_mm": _safe_float(src.get("offset_u_mm", 0.0), 0.0),
            "offset_v_mm": _safe_float(src.get("offset_v_mm", 0.0), 0.0),
            "diameter_mm": max(1.0, _safe_float(src.get("diameter_mm", 60.0), 60.0)),
            "through": bool(src.get("through", True)),
            "depth_mm": max(0.0, _safe_float(src.get("depth_mm", 0.0), 0.0)),
        }
    if kind == "corner_notch":
        return {
            "size_u_mm": max(1.0, _safe_float(src.get("size_u_mm", 80.0), 80.0)),
            "size_v_mm": max(1.0, _safe_float(src.get("size_v_mm", 80.0), 80.0)),
            "inner_radius_mm": max(0.0, _safe_float(src.get("inner_radius_mm", 0.0), 0.0)),
            "through": bool(src.get("through", True)),
            "depth_mm": max(0.0, _safe_float(src.get("depth_mm", 0.0), 0.0)),
        }
    return dict(src)


@dataclass
class PanelModifier:
    """Параметрическая B-Rep обработка панели (скругление, скос, паз, вырез)."""

    kind: str
    uid: str = ""
    enabled: bool = True
    label: str = ""
    face: str = ""
    corner: str = "u0_v0"
    anchor: str = "center"
    mode: str = "edge"
    edge_side: str = "v0"
    align: str = "center"
    face_side: str = "+"
    params: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.kind = str(self.kind or "").strip().lower()
        if self.kind not in MODIFIER_KINDS:
            raise ValueError(f"Неизвестный тип обработки панели: {self.kind!r}")
        self.uid = str(self.uid or "").strip() or new_modifier_uid()
        self.enabled = bool(self.enabled)
        self.label = str(self.label or "").strip()
        self.corner = normalize_corner_key(self.corner)
        self.anchor = normalize_anchor_key(self.anchor)
        if self.kind in CORNER_MODIFIER_KINDS:
            self.face = ""
        else:
            self.face = normalize_face_key(self.face, fallback="") if self.face else ""
        mode_val = str(self.mode or "edge").strip().lower()
        self.mode = mode_val if mode_val in GROOVE_MODES else "edge"
        es_val = str(self.edge_side or "v0").strip().lower()
        self.edge_side = es_val if es_val in EDGE_SIDES else "v0"
        al_val = str(self.align or "center").strip().lower()
        self.align = al_val if al_val in GROOVE_ALIGNS else "center"
        self.face_side = "-" if str(self.face_side or "+").strip() == "-" else "+"
        self.params = _normalize_params(self.kind, self.params)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "uid": self.uid,
            "kind": self.kind,
            "enabled": bool(self.enabled),
            "label": self.label,
            "params": dict(self.params),
        }
        if self.kind in CORNER_MODIFIER_KINDS:
            out["corner"] = self.corner
            if self.kind == "corner_notch":
                out["face_side"] = self.face_side
        else:
            out["face"] = self.face
            if self.kind == "groove":
                out["mode"] = self.mode
                out["edge_side"] = self.edge_side
                out["align"] = self.align
            else:
                out["anchor"] = self.anchor
        return out

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "PanelModifier":
        if not isinstance(raw, dict):
            raise ValueError("Запись обработки панели должна быть словарём")
        raw_params = raw.get("params")
        params_dict: dict[str, Any] = dict(raw_params) if isinstance(raw_params, dict) else {}
        return cls(
            kind=str(raw.get("kind") or ""),
            uid=str(raw.get("uid") or ""),
            enabled=bool(raw.get("enabled", True)),
            label=str(raw.get("label") or ""),
            face=str(raw.get("face") or ""),
            corner=str(raw.get("corner") or "u0_v0"),
            anchor=str(raw.get("anchor") or "center"),
            mode=str(raw.get("mode") or "edge"),
            edge_side=str(raw.get("edge_side") or "v0"),
            align=str(raw.get("align") or "center"),
            face_side=str(raw.get("face_side") or "+"),
            params=params_dict,
        )

    def clone(self, *, new_uid: bool = False) -> "PanelModifier":
        d = self.to_dict()
        if new_uid:
            d["uid"] = new_modifier_uid()
        return PanelModifier.from_dict(d)

    def signature(self) -> tuple[Any, ...]:
        """Хешируемый ключ геометрии модификатора (для кэшей снимков и коллизий)."""
        p_items = tuple(sorted((str(k), round(v, 4) if isinstance(v, float) else v) for k, v in self.params.items()))
        return (
            self.kind,
            bool(self.enabled),
            self.face,
            self.corner,
            self.anchor,
            self.mode,
            self.edge_side,
            self.align,
            self.face_side,
            p_items,
        )

    def display_title(self) -> str:
        """Короткое человекочитаемое описание для дерева и панели «Свойства»."""
        prefix = self.label or MODIFIER_KIND_LABELS.get(self.kind, self.kind)
        p = self.params
        if self.kind == "corner_fillet":
            return f"{prefix} R{p.get('radius_mm', 0):g} ({self.corner})"
        if self.kind == "corner_chamfer":
            return f"{prefix} {p.get('d_u_mm', 0):g}×{p.get('d_v_mm', 0):g} ({self.corner})"
        if self.kind == "groove":
            f_txt = f" [{self.face}]" if self.face else ""
            return f"{prefix} {p.get('width_mm', 0):g}×{p.get('depth_mm', 0):g}{f_txt}"
        if self.kind == "rect_cutout":
            r = float(p.get("corner_radius_mm", 0.0) or 0.0)
            r_txt = f" R{r:g}" if r > 1e-6 else ""
            return f"{prefix} {p.get('size_u_mm', 0):g}×{p.get('size_v_mm', 0):g}{r_txt}"
        if self.kind == "circle_cutout":
            return f"{prefix} Ø{p.get('diameter_mm', 0):g}"
        if self.kind == "corner_notch":
            return f"{prefix} {p.get('size_u_mm', 0):g}×{p.get('size_v_mm', 0):g} ({self.corner})"
        return prefix


def normalize_modifier(raw: Any) -> PanelModifier | None:
    """Преобразует словарь или ``PanelModifier`` в валидный ``PanelModifier`` (или None)."""
    if isinstance(raw, PanelModifier):
        return raw
    if isinstance(raw, dict):
        try:
            return PanelModifier.from_dict(raw)
        except (ValueError, TypeError):
            return None
    return None


def normalize_modifiers_list(raw_list: Any) -> list[PanelModifier]:
    """Нормализует список модификаторов панели, отбрасывая некорректные записи."""
    if not raw_list or not isinstance(raw_list, (list, tuple)):
        return []
    out: list[PanelModifier] = []
    for item in raw_list:
        mod = normalize_modifier(item)
        if mod is not None:
            out.append(mod)
    return out


def groove_modifier_local_box(
    mod: PanelModifier,
    width: float,
    height: float,
    depth: float,
    thickness_axis: int = 0,
) -> tuple[float, float, float, float, float, float] | None:
    """Возвращает локальный AABB паза ``(gx, gy, gz, gw, gh, gd)`` для осевого паза.

    Используется в проверке пересечения отверстий с пазами (``Panel.check_hole_groove_collision``)
    и для быстрого AABB-превью без обращения к OpenCASCADE.
    """
    if not mod.enabled or mod.kind != "groove":
        return None
    face = mod.face or default_plate_face(thickness_axis)
    u_ax, v_ax, n_ax, sign = face_axes(face)
    dims = (float(width), float(height), float(depth))
    u_span, v_span, n_span = dims[u_ax], dims[v_ax], dims[n_ax]

    gw = max(0.5, float(mod.params.get("width_mm", 4.0)))
    gd = max(0.5, min(float(mod.params.get("depth_mm", 6.0)), max(0.5, n_span)))

    if mod.mode == "edge":
        off = float(mod.params.get("offset_mm", 16.0))
        if mod.edge_side in ("v0", "v1"):
            u0, u1 = 0.0, u_span
            v_ref = off if mod.edge_side == "v0" else (v_span - off)
            if mod.align == "left":
                v0, v1 = v_ref, v_ref + gw
            elif mod.align == "right":
                v0, v1 = v_ref - gw, v_ref
            else:
                v0, v1 = v_ref - gw * 0.5, v_ref + gw * 0.5
        else:
            v0, v1 = 0.0, v_span
            u_ref = off if mod.edge_side == "u0" else (u_span - off)
            if mod.align == "left":
                u0, u1 = u_ref, u_ref + gw
            elif mod.align == "right":
                u0, u1 = u_ref - gw, u_ref
            else:
                u0, u1 = u_ref - gw * 0.5, u_ref + gw * 0.5
    else:
        su = float(mod.params.get("start_u_mm", 0.0))
        sv = float(mod.params.get("start_v_mm", 0.0))
        eu = float(mod.params.get("end_u_mm", 0.0))
        ev = float(mod.params.get("end_v_mm", 0.0))
        du, dv = eu - su, ev - sv
        seg_len = math.hypot(du, dv)
        if seg_len < 1e-6:
            return None
        # Охватывающий AABB полосы ширины gw вдоль отрезка (su, sv) -> (eu, ev)
        nx, ny = -dv / seg_len, du / seg_len
        if mod.align == "left":
            lo_s, hi_s = 0.0, gw
        elif mod.align == "right":
            lo_s, hi_s = -gw, 0.0
        else:
            lo_s, hi_s = -gw * 0.5, gw * 0.5
        us = (su + nx * lo_s, su + nx * hi_s, eu + nx * lo_s, eu + nx * hi_s)
        vs = (sv + ny * lo_s, sv + ny * hi_s, ev + ny * lo_s, ev + ny * hi_s)
        u0, u1 = min(us), max(us)
        v0, v1 = min(vs), max(vs)

    if sign > 0:
        n0, n1 = n_span - gd, n_span
    else:
        n0, n1 = 0.0, gd

    mins = [0.0, 0.0, 0.0]
    spans = [0.0, 0.0, 0.0]
    mins[u_ax], spans[u_ax] = u0, max(0.0, u1 - u0)
    mins[v_ax], spans[v_ax] = v0, max(0.0, v1 - v0)
    mins[n_ax], spans[n_ax] = n0, max(0.0, n1 - n0)
    if spans[u_ax] <= 1e-6 or spans[v_ax] <= 1e-6 or spans[n_ax] <= 1e-6:
        return None
    return (mins[0], mins[1], mins[2], spans[0], spans[1], spans[2])
