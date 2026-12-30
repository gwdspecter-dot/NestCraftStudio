"""Сравнение версий и цепочка миграций формата проекта .ncs / .b3d (0.0.1 → FORMAT_VERSION)."""

from __future__ import annotations

import copy
from typing import Callable

from infra.logging_setup import get_logger
from infra.version import FORMAT_VERSION
from models.bounding_frame import BoundingFrame
from models.guide import GuideLine
from models.cabinet import normalize_drawing_view_angles
from models.panel import ParametricCabinet, new_uid
from models.panel_modifiers import normalize_modifiers_list
from models.room_frame import RoomWorkspace

_log = get_logger("project_io")
_EDGE_SIDES = ("top", "bottom", "left", "right")


def _parse_version(v: str) -> tuple[int, ...]:
    parts = []
    for p in str(v or "0").strip().lstrip("vV").split("."):
        try:
            parts.append(int(p))
        except ValueError:
            parts.append(0)
    return tuple(parts) if parts else (0,)


def version_cmp(a: str, b: str) -> int:
    """-1 if a<b, 0 if equal, 1 if a>b."""
    aa, bb = _parse_version(a), _parse_version(b)
    n = max(len(aa), len(bb))
    aa += (0,) * (n - len(aa))
    bb += (0,) * (n - len(bb))
    if aa < bb:
        return -1
    if aa > bb:
        return 1
    return 0


# ── Цепочка миграций формата проекта .ncs / .b3d (план §2.8) ──


def _iter_panel_dicts(data: dict):
    """Итерирует по всем словарям панелей внутри блоков проекта."""
    for bd in data.get("blocks", []) or []:
        if not isinstance(bd, dict):
            continue
        for pd in bd.get("panels", []) or []:
            if isinstance(pd, dict):
                yield bd, pd


def _migrate_to_0_0_2(data: dict) -> dict:
    """v0.0.1 -> v0.0.2: нормализация корневых полей blocks, grooves, holes."""
    if not isinstance(data.get("blocks"), list):
        data["blocks"] = []
    for _bd, pd in _iter_panel_dicts(data):
        pd.setdefault("grooves", [])
        pd.setdefault("holes", [])
        pd.setdefault("pos_num", "")
        pd.setdefault("code", "")
    return data


def _migrate_to_0_0_3(data: dict) -> dict:
    """v0.0.2 -> v0.0.3: добавление канонического поля material_id на панелях."""
    for _bd, pd in _iter_panel_dicts(data):
        pd.setdefault("material_id", "")
        pd.setdefault("material", "")
    return data


def _migrate_to_0_0_4(data: dict) -> dict:
    """v0.0.3 -> v0.0.4: добавление углов поворота (rx, ry, rz) и словаря кромок edges."""
    for _bd, pd in _iter_panel_dicts(data):
        pd.setdefault("rx", 0.0)
        pd.setdefault("ry", 0.0)
        pd.setdefault("rz", 0.0)
        raw_edges = pd.get("edges")
        norm_edges = {s: "" for s in _EDGE_SIDES}
        if isinstance(raw_edges, dict):
            for s in _EDGE_SIDES:
                if s in raw_edges and raw_edges[s] is not None:
                    norm_edges[s] = str(raw_edges[s])
        pd["edges"] = norm_edges
    return data


def _migrate_to_0_0_5(data: dict) -> dict:
    """v0.0.4 -> v0.0.5: вычисление thickness_axis по минимальному габариту и role для деталей корпуса."""
    for bd, pd in _iter_panel_dicts(data):
        if "thickness_axis" not in pd or pd.get("thickness_axis") is None:
            try:
                w = float(pd.get("width", 100))
                h = float(pd.get("height", 100))
                d = float(pd.get("depth", 16))
                dims = (w, h, d)
                pd["thickness_axis"] = int(min(range(3), key=lambda i: dims[i]))
            except (TypeError, ValueError):
                pd["thickness_axis"] = 0
        else:
            try:
                pd["thickness_axis"] = int(pd["thickness_axis"]) % 3
            except (TypeError, ValueError):
                pd["thickness_axis"] = 0

        if not pd.get("role"):
            if bd.get("type") == "cabinet":
                inferred = ParametricCabinet._infer_role_from_name(str(pd.get("name") or ""))
                pd["role"] = inferred or ""
            else:
                pd["role"] = ""
    return data


def _migrate_to_0_0_6(data: dict) -> dict:
    """v0.0.5 -> v0.0.6: назначение стабильных uid блокам/панелям и поля missing_material_id / missing_edges."""
    for bd in data.get("blocks", []) or []:
        if not isinstance(bd, dict):
            continue
        if not str(bd.get("uid") or "").strip():
            bd["uid"] = new_uid()
        for pd in bd.get("panels", []) or []:
            if not isinstance(pd, dict):
                continue
            if not str(pd.get("uid") or "").strip():
                pd["uid"] = new_uid()
            pd.setdefault("missing_material_id", "")
            if not isinstance(pd.get("missing_edges"), dict):
                pd["missing_edges"] = {}
    return data


def _migrate_to_0_0_7(data: dict) -> dict:
    """v0.0.6 -> v0.0.7: добавление списка параметрических стыков `joints` в блоки (ревизия 2, п. 3.1)."""
    from domain.joint import JointRecord

    for bd in data.get("blocks", []) or []:
        if not isinstance(bd, dict):
            continue
        raw_joints = bd.get("joints")
        if not isinstance(raw_joints, list):
            bd["joints"] = []
        else:
            norm_joints = []
            for jd in raw_joints:
                if isinstance(jd, dict):
                    norm_joints.append(JointRecord.from_dict(jd).to_dict())
            bd["joints"] = norm_joints
    return data


def _migrate_to_0_0_8(data: dict) -> dict:
    """v0.0.7 -> v0.0.8: метка joint_uid (7-й элемент) на отверстиях стыка (ревизия 3 §1.2).

    Если у панели есть joint_hole_map, отверстия, совпадающие по геометрии с
    записями карты, получают uid стыка. Несовпавшие остаются ручными (6 полей).
    """
    from domain.joint import holes_equal

    for bd in data.get("blocks", []) or []:
        if not isinstance(bd, dict):
            continue
        for pd in bd.get("panels", []) or []:
            if not isinstance(pd, dict):
                continue
            jmap = pd.get("joint_hole_map") or {}
            if not isinstance(jmap, dict) or not jmap:
                continue
            holes = list(pd.get("holes") or [])
            # копии списков карты для однократного сопоставления
            remaining = {
                str(k): [tuple(h[:6]) for h in (v or []) if len(h) >= 6]
                for k, v in jmap.items()
                if k and v
            }
            new_holes = []
            new_map: dict[str, list] = {k: [] for k in remaining}
            for h in holes:
                if not h or len(h) < 6:
                    new_holes.append(h)
                    continue
                # уже с меткой
                if len(h) >= 7 and str(h[6] or "").strip():
                    uid = str(h[6]).strip()
                    new_holes.append(list(h[:6]) + [uid])
                    new_map.setdefault(uid, []).append(list(h[:6]) + [uid])
                    continue
                h6 = tuple(h[:6])
                matched_uid = None
                for uid, lst in remaining.items():
                    for idx, jh in enumerate(lst):
                        if holes_equal(h6, jh):
                            matched_uid = uid
                            lst.pop(idx)
                            break
                    if matched_uid:
                        break
                if matched_uid:
                    tagged = list(h6) + [matched_uid]
                    new_holes.append(tagged)
                    new_map.setdefault(matched_uid, []).append(tagged)
                else:
                    new_holes.append(list(h6))
            pd["holes"] = new_holes
            # обновить карту с метками
            pd["joint_hole_map"] = {
                uid: holes for uid, holes in new_map.items() if holes
            }
    return data


def _migrate_to_0_0_10(data: dict) -> dict:
    """v0.0.9 -> v0.0.10: персистентные формулы `drivers` на панелях."""
    for bd in data.get("blocks") or []:
        if not isinstance(bd, dict):
            continue
        for pd in bd.get("panels") or []:
            if isinstance(pd, dict) and not isinstance(pd.get("drivers"), dict):
                pd["drivers"] = {}
    return data


def _migrate_to_0_0_9(data: dict) -> dict:
    """v0.0.8 -> v0.0.9: ассоциативные ссылки `assoc_refs` на блоках."""
    for bd in data.get("blocks", []) or []:
        if not isinstance(bd, dict):
            continue
        raw = bd.get("assoc_refs")
        if not isinstance(raw, list):
            bd["assoc_refs"] = []
        else:
            from domain.assoc import AssocRef

            norm = []
            for item in raw:
                if isinstance(item, dict):
                    norm.append(AssocRef.from_dict(item).to_dict())
            bd["assoc_refs"] = norm
        for pd in bd.get("panels", []) or []:
            if isinstance(pd, dict) and not isinstance(pd.get("assoc_hole_map"), dict):
                pd["assoc_hole_map"] = {}
    return data


def _migrate_to_0_0_11(data: dict) -> dict:
    """v0.0.10 -> v0.0.11: номер заказа `order_number` и габаритная рамка изделия `bounding_frame`.

    Старые проекты без габаритной рамки открываются безопасно (`bounding_frame=None`)
    без изменения существующих панелей.
    """
    raw_order = data.get("order_number")
    data["order_number"] = str(raw_order).strip() if raw_order is not None else ""
    raw_bf = data.get("bounding_frame")
    if isinstance(raw_bf, dict):
        try:
            bf = BoundingFrame.from_dict(raw_bf)
            data["bounding_frame"] = bf.to_dict() if bf is not None else None
        except ValueError:
            _log.warning("Некорректные данные bounding_frame при миграции — рамка сброшена")
            data["bounding_frame"] = None
    else:
        data["bounding_frame"] = None
    return data


def _migrate_to_0_0_12(data: dict) -> dict:
    """v0.0.11 -> v0.0.12: флаги блока `is_assembly` (сборочная единица) и `is_root` (корневой контейнер).

    Для старых проектов существующие блоки сохраняют прежнее поведение:
    `is_assembly=True`, `is_root=False`.
    """
    for bd in data.get("blocks") or []:
        if not isinstance(bd, dict):
            continue
        if "is_assembly" not in bd:
            bd["is_assembly"] = True
        else:
            bd["is_assembly"] = bool(bd["is_assembly"])
        if "is_root" not in bd:
            bd["is_root"] = False
        else:
            bd["is_root"] = bool(bd["is_root"])
    return data


def _migrate_to_0_0_13(data: dict) -> dict:
    """v0.0.12 -> v0.0.13: режим рабочего пространства `workspace_mode` и данные помещения `room_workspace`.

    Старые проекты без данных помещения открываются в обычном режиме изделия
    (`workspace_mode="product"`, `room_workspace=None`) без изменения деталей.
    """
    raw_mode = str(data.get("workspace_mode") or "product").strip().lower()
    data["workspace_mode"] = "room" if raw_mode == "room" else "product"
    raw_rw = data.get("room_workspace")
    if isinstance(raw_rw, dict):
        try:
            rw = RoomWorkspace.from_dict(raw_rw)
            data["room_workspace"] = rw.to_dict() if rw is not None else None
        except ValueError:
            _log.warning("Некорректные данные room_workspace при миграции — сброшены")
            data["room_workspace"] = None
            data["workspace_mode"] = "product"
    else:
        data["room_workspace"] = None
    return data


def _migrate_to_0_0_14(data: dict) -> dict:
    """v0.0.13 -> v0.0.14: список параметрических обработок `modifiers` на панелях.

    Старые проекты без `modifiers` получают пустой список без изменения существующих
    пазов (`grooves`), присадки и кромок.
    """
    for _bd, pd in _iter_panel_dicts(data):
        raw_mods = pd.get("modifiers")
        if isinstance(raw_mods, list) and raw_mods:
            pd["modifiers"] = [m.to_dict() for m in normalize_modifiers_list(raw_mods)]
        else:
            pd["modifiers"] = []
    return data


def _migrate_to_0_0_15(data: dict) -> dict:
    """v0.0.14 -> v0.0.15: список вспомогательных направляющих `guides` и видимость плоскостей.

    Старые проекты без `guides` получают пустой список без изменения деталей сцены.
    """
    raw_guides = data.get("guides")
    norm_guides: list[dict] = []
    if isinstance(raw_guides, list):
        for item in raw_guides:
            if isinstance(item, dict):
                try:
                    norm_guides.append(GuideLine.from_dict(item).to_dict())
                except ValueError:
                    _log.warning("Некорректная запись направляющей при миграции — пропущена")
    data["guides"] = norm_guides

    raw_vis = data.get("guide_plane_visibility")
    if isinstance(raw_vis, dict):
        data["guide_plane_visibility"] = {
            str(k): bool(v) for k, v in raw_vis.items() if str(k or "").strip()
        }
    else:
        data["guide_plane_visibility"] = {}
    return data


def _migrate_to_0_0_16(data: dict) -> dict:
    """v0.0.15 -> v0.0.16: направление текстуры `texture_direction` на панелях.

    Старые проекты без `texture_direction` получают `'auto'` без изменения геометрии,
    размеров и присадки панелей.
    """
    for _bd, pd in _iter_panel_dicts(data):
        raw_dir = str(pd.get("texture_direction") or "auto").strip().lower()
        pd["texture_direction"] = raw_dir if raw_dir in ("auto", "along", "across") else "auto"
    return data


def _migrate_to_0_0_17(data: dict) -> dict:
    """v0.0.16 -> v0.0.17: сохранение флага видимости `visible` на панелях.

    Старые проекты без поля `visible` получают `True` (все детали видимы).
    """
    for _bd, pd in _iter_panel_dicts(data):
        pd["visible"] = bool(pd.get("visible", True))
    return data


def _migrate_to_0_0_18(data: dict) -> dict:
    """v0.0.17 -> v0.0.18: сохранение ракурсов сборочных чертежей и вложенности блоков.

    На каждом блоке добавляются поля `drawing_view_angles` (`None` или `[rot_x, rot_y]`)
    и `parent_uid` (`""` для блоков верхнего уровня).
    """
    for bd in data.get("blocks", []) or []:
        if not isinstance(bd, dict):
            continue
        angles = normalize_drawing_view_angles(bd.get("drawing_view_angles"))
        bd["drawing_view_angles"] = list(angles) if angles is not None else None
        bd["parent_uid"] = str(bd.get("parent_uid") or "").strip()
    return data


MIGRATION_STEPS: list[tuple[str, str, Callable[[dict], dict]]] = [
    ("0.0.1", "0.0.2", _migrate_to_0_0_2),
    ("0.0.2", "0.0.3", _migrate_to_0_0_3),
    ("0.0.3", "0.0.4", _migrate_to_0_0_4),
    ("0.0.4", "0.0.5", _migrate_to_0_0_5),
    ("0.0.5", "0.0.6", _migrate_to_0_0_6),
    ("0.0.6", "0.0.7", _migrate_to_0_0_7),
    ("0.0.7", "0.0.8", _migrate_to_0_0_8),
    ("0.0.8", "0.0.9", _migrate_to_0_0_9),
    ("0.0.9", "0.0.10", _migrate_to_0_0_10),
    ("0.0.10", "0.0.11", _migrate_to_0_0_11),
    ("0.0.11", "0.0.12", _migrate_to_0_0_12),
    ("0.0.12", "0.0.13", _migrate_to_0_0_13),
    ("0.0.13", "0.0.14", _migrate_to_0_0_14),
    ("0.0.14", "0.0.15", _migrate_to_0_0_15),
    ("0.0.15", "0.0.16", _migrate_to_0_0_16),
    ("0.0.16", "0.0.17", _migrate_to_0_0_17),
    ("0.0.17", "0.0.18", _migrate_to_0_0_18),
]


def migrate_project_dict(data: dict, *, in_place: bool = False) -> tuple[dict, list[str]]:
    """Прогоняет словарь проекта по цепочке миграций до текущей FORMAT_VERSION.

    Возвращает (migrated_dict, applied_steps), где applied_steps — список строк вида
    '0.0.4 -> 0.0.5'. Если версия файла уже равна или новее FORMAT_VERSION,
    шаги не применяются.
    """
    if not isinstance(data, dict):
        raise ValueError("Некорректный файл проекта")
    out = data if in_place else copy.deepcopy(data)
    raw_ver = str(out.get("version") or "0.0.1").strip() or "0.0.1"
    if version_cmp(raw_ver, FORMAT_VERSION) >= 0:
        return out, []

    cur_ver = raw_ver
    applied: list[str] = []
    for _src_ver, dst_ver, step_fn in MIGRATION_STEPS:
        if version_cmp(cur_ver, dst_ver) < 0:
            out = step_fn(out)
            applied.append(f"{cur_ver} -> {dst_ver}")
            cur_ver = dst_ver
            out["version"] = dst_ver

    return out, applied
