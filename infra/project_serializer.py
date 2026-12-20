"""Сериализация, десериализация, атомарная запись и загрузка проектов .ncs / .b3d."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Callable

from infra.logging_setup import get_logger
from infra.project_migrations import migrate_project_dict, version_cmp
from infra.version import FORMAT_VERSION, MIN_SUPPORTED_VERSION
from models.bounding_frame import BoundingFrame
from models.guide import GuideLine
from models.panel import Block, Panel, ParametricCabinet
from models.room_frame import RoomWorkspace

_log = get_logger("project_io")

PROJECT_EXTENSION = ".ncs"
LEGACY_PROJECT_EXTENSIONS: tuple[str, ...] = (".b3d",)
SUPPORTED_PROJECT_EXTENSIONS: tuple[str, ...] = (".ncs", ".b3d", ".json")
DEFAULT_PROJECT_NAME = f"Новый проект{PROJECT_EXTENSION}"

OPEN_FILE_FILTER = (
    "Проекты NestCraft (*.ncs *.b3d);;"
    "NestCraft проект (*.ncs);;"
    "Устаревший формат (*.b3d);;"
    "JSON (*.json);;"
    "Все файлы (*.*)"
)
SAVE_FILE_FILTER = "NestCraft проект (*.ncs);;JSON (*.json);;Все файлы (*.*)"
FILE_FILTER = OPEN_FILE_FILTER


def is_supported_project_path(path: str | Path) -> bool:
    """True, если файл имеет поддерживаемое расширение проекта (.ncs, .b3d, .json)."""
    return Path(path).suffix.lower() in SUPPORTED_PROJECT_EXTENSIONS


def suggested_save_filename(
    project_name: str | None,
    project_path: str | Path | None = None,
    *,
    default_dir: str | Path | None = None,
) -> str:
    """Формирует имя/путь по умолчанию для диалога «Сохранить как…» в формате `.ncs`."""
    raw_name = str(project_name or "").strip()
    if raw_name in ("", DEFAULT_PROJECT_NAME, "Новый проект.b3d"):
        base_name = f"project{PROJECT_EXTENSION}"
    else:
        p_name = Path(raw_name)
        suffix = p_name.suffix.lower()
        if suffix in LEGACY_PROJECT_EXTENSIONS:
            base_name = f"{p_name.stem}{PROJECT_EXTENSION}"
        elif suffix in (PROJECT_EXTENSION, ".json"):
            base_name = raw_name
        else:
            base_name = f"{raw_name}{PROJECT_EXTENSION}"

    if project_path:
        parent = Path(project_path).parent
        if str(parent) and str(parent) != ".":
            return str(parent / Path(base_name).name)
    if default_dir:
        return str(Path(default_dir) / Path(base_name).name)
    return base_name


# ── Сериализация панелей и блоков ─────────────────────────────


def _panel_to_dict(p: Panel) -> dict:
    out = {
        "uid": getattr(p, "uid", "") or "",
        "name": p.name,
        "pos_num": p.pos_num,
        "code": p.code,
        "role": getattr(p, "role", "") or "",
        "x": p.x,
        "y": p.y,
        "z": p.z,
        "rx": getattr(p, "rx", 0.0),
        "ry": getattr(p, "ry", 0.0),
        "rz": getattr(p, "rz", 0.0),
        "width": p.width,
        "height": p.height,
        "depth": p.depth,
        "thickness_axis": int(getattr(p, "thickness_axis", 0)) % 3,
        "texture_direction": getattr(p, "texture_direction", "auto") or "auto",
        "material_id": getattr(p, "material_id", "") or "",
        # Исходный id из файла, если материал не найден в каталоге (не теряем ссылку)
        "missing_material_id": getattr(p, "missing_material_id", "") or "",
        "material": p.material,  # display name (для читаемости и старых инструментов)
        "color": list(p.color),
        "edges": dict(getattr(p, "edges", {}) or {}),
        "missing_edges": dict(getattr(p, "missing_edges", {}) or {}),
        "grooves": [list(g) for g in p.grooves],
        "holes": [list(h) for h in p.holes],  # 6 полей + опционально joint_uid
        "modifiers": [
            m.to_dict() if hasattr(m, "to_dict") else dict(m)
            for m in (getattr(p, "modifiers", None) or ())
        ],
    }
    jmap = getattr(p, "joint_hole_map", None) or {}
    if isinstance(jmap, dict) and jmap:
        out["joint_hole_map"] = {
            str(k): [list(h) for h in (v or [])]
            for k, v in jmap.items()
            if k and v
        }
    amap = getattr(p, "assoc_hole_map", None) or {}
    if isinstance(amap, dict) and amap:
        out["assoc_hole_map"] = {
            str(k): [list(h) for h in (v or [])]
            for k, v in amap.items()
            if k and v
        }
    drivers = getattr(p, "drivers", None) or {}
    if isinstance(drivers, dict) and drivers:
        out["drivers"] = {
            str(k): str(v)
            for k, v in drivers.items()
            if k and v is not None and str(v).strip()
        }
    return out


def _panel_from_dict(d: dict) -> Panel:
    Panel.ensure_controller_bound()
    return Panel.from_dict(d, rebuild=True)


def _block_to_dict(b: Block) -> dict:
    data = {
        "type": "cabinet" if isinstance(b, ParametricCabinet) else "block",
        "uid": getattr(b, "uid", "") or "",
        "name": b.name,
        "pos_num": b.pos_num,
        "code": b.code,
        "is_assembly": bool(getattr(b, "is_assembly", True)),
        "is_root": bool(getattr(b, "is_root", False)),
        "panels": [_panel_to_dict(p) for p in b.panels],
        "joints": [
            jr.to_dict() if hasattr(jr, "to_dict") else dict(jr)
            for jr in (getattr(b, "joints", None) or [])
        ],
        "assoc_refs": [
            ar.to_dict() if hasattr(ar, "to_dict") else dict(ar)
            for ar in (getattr(b, "assoc_refs", None) or [])
        ],
    }
    if isinstance(b, ParametricCabinet):
        data["params"] = {
            "x": b.x,
            "y": b.y,
            "z": b.z,
            "width": b.width,
            "height": b.height,
            "depth": b.depth,
            "thickness": b.thickness,
            "shelves_count": b.shelves_count,
            "has_facade": b.has_facade,
            "is_upper": b.is_upper,
            "has_groove": b.has_groove,
        }
    return data


def _block_from_dict(d: dict, *, apply_relations: bool = True) -> Block:
    from domain.assoc import AssocRef, apply_assoc_refs
    from domain.joint import JointRecord, apply_joints

    btype = d.get("type", "block")
    panels_data = d.get("panels", [])
    is_assembly = bool(d.get("is_assembly", True))
    is_root = bool(d.get("is_root", False))
    raw_joints = d.get("joints") or []
    joints = [
        jr if isinstance(jr, JointRecord) else JointRecord.from_dict(jr)
        for jr in raw_joints
        if isinstance(jr, (dict, JointRecord))
    ]
    raw_assoc = d.get("assoc_refs") or []
    assoc_refs = [
        ar if isinstance(ar, AssocRef) else AssocRef.from_dict(ar)
        for ar in raw_assoc
        if isinstance(ar, (dict, AssocRef))
    ]

    if btype == "cabinet" and "params" in d:
        pr = d["params"]
        cab = ParametricCabinet(
            name=d.get("name", "Корпус"),
            x=pr.get("x", 0),
            y=pr.get("y", 0),
            z=pr.get("z", 0),
            width=pr.get("width", 600),
            height=pr.get("height", 720),
            depth=pr.get("depth", 560),
            thickness=pr.get("thickness", 16),
            shelves_count=pr.get("shelves_count", 1),
            has_facade=pr.get("has_facade", True),
            is_upper=pr.get("is_upper", False),
            has_groove=pr.get("has_groove", True),
            pos_num=d.get("pos_num", "1"),
            code=d.get("code", "01.00"),
            uid=str(d.get("uid") or ""),
            joints=joints,
            rebuild_on_init=not bool(panels_data),
            is_assembly=is_assembly,
        )
        cab.assoc_refs = assoc_refs
        # Восстанавливаем сохраненные панели из файла (с пазами/присадкой), если они есть
        if panels_data:
            cab.panels = [_panel_from_dict(pd) for pd in panels_data]
            for p in cab.panels:
                p._block = cab
            if apply_relations:
                if cab.joints:
                    apply_joints(cab)
                if cab.assoc_refs:
                    apply_assoc_refs(cab)
        return cab

    block = Block(
        name=d.get("name", "Блок"),
        pos_num=d.get("pos_num", ""),
        code=d.get("code", ""),
        uid=str(d.get("uid") or ""),
        joints=joints,
        assoc_refs=assoc_refs,
        is_assembly=is_assembly,
        is_root=is_root,
    )
    block.panels = [_panel_from_dict(pd) for pd in panels_data]
    for p in block.panels:
        p._block = block
    if apply_relations:
        if block.joints:
            apply_joints(block)
        if block.assoc_refs:
            apply_assoc_refs(block)
    return block


def _serialize_bounding_frame(bounding_frame: BoundingFrame | dict | None) -> dict | None:
    if bounding_frame is None:
        return None
    if isinstance(bounding_frame, BoundingFrame):
        return bounding_frame.to_dict()
    if isinstance(bounding_frame, dict):
        bf = BoundingFrame.from_dict(bounding_frame)
        return bf.to_dict() if bf is not None else None
    return None


def _serialize_room_workspace(room_workspace: RoomWorkspace | dict | None) -> dict | None:
    if room_workspace is None:
        return None
    if isinstance(room_workspace, RoomWorkspace):
        return room_workspace.to_dict()
    if isinstance(room_workspace, dict):
        rw = RoomWorkspace.from_dict(room_workspace)
        return rw.to_dict() if rw is not None else None
    return None


def _serialize_guides(guides: list[GuideLine] | list[dict] | None) -> list[dict]:
    if not guides:
        return []
    out: list[dict] = []
    for item in guides:
        if isinstance(item, GuideLine):
            out.append(item.to_dict())
        elif isinstance(item, dict):
            out.append(GuideLine.from_dict(item).to_dict())
    return out


def _serialize_guide_visibility(vis: dict[str, bool] | None) -> dict[str, bool]:
    if not isinstance(vis, dict):
        return {}
    return {str(k): bool(v) for k, v in vis.items() if str(k or "").strip()}


def scene_to_dict(
    blocks: list,
    project_name: str = "project",
    *,
    order_number: str = "",
    bounding_frame: BoundingFrame | dict | None = None,
    workspace_mode: str = "product",
    room_workspace: RoomWorkspace | dict | None = None,
    guides: list[GuideLine] | list[dict] | None = None,
    guide_plane_visibility: dict[str, bool] | None = None,
) -> dict:
    mode = "room" if str(workspace_mode or "product").strip().lower() == "room" else "product"
    return {
        "format": "NestCraft",
        "version": FORMAT_VERSION,
        "name": project_name,
        "order_number": str(order_number or "").strip(),
        "workspace_mode": mode,
        "bounding_frame": _serialize_bounding_frame(bounding_frame),
        "room_workspace": _serialize_room_workspace(room_workspace),
        "guides": _serialize_guides(guides),
        "guide_plane_visibility": _serialize_guide_visibility(guide_plane_visibility),
        "blocks": [_block_to_dict(b) for b in blocks],
    }


def scene_from_dict(data: dict) -> tuple[str, list]:
    from domain.assoc import apply_assoc_refs_in_blocks
    from domain.joint import apply_joints_in_blocks
    from models.panel import bind_scene_blocks

    if not isinstance(data, dict):
        raise ValueError("Некорректный файл проекта")
    migrated, _steps = migrate_project_dict(data, in_place=False)
    name = migrated.get("name", "project")
    blocks = [_block_from_dict(bd, apply_relations=False) for bd in migrated.get("blocks", [])]
    bind_scene_blocks(blocks)
    if any(getattr(b, "joints", None) for b in blocks):
        apply_joints_in_blocks(blocks)
    elif any(getattr(b, "assoc_refs", None) for b in blocks):
        apply_assoc_refs_in_blocks(blocks)
    return name, blocks


def collect_missing_materials(blocks: list) -> list[str]:
    """Id материалов из файла, которых нет в каталоге.

    Смотрит panel.missing_material_id (выставляется при загрузке), а не
    текущий material_id — тот уже может быть подменён на default в Panel.__init__.
    """
    missing: list[str] = []
    seen: set[str] = set()
    for b in blocks:
        for p in getattr(b, "panels", []) or []:
            mid = str(getattr(p, "missing_material_id", "") or "").strip()
            if not mid or mid in seen:
                continue
            seen.add(mid)
            missing.append(mid)
    return missing


def collect_missing_edges(blocks: list) -> list[str]:
    """Id кромок из файла, которых нет в каталоге (план §2.8, аналог §1.1)."""
    missing: list[str] = []
    seen: set[str] = set()
    cat = None
    try:
        from infra.catalog import CatalogService
        cat = CatalogService.instance()
    except Exception:  # noqa: BLE001 — граница доступа к SQLite-каталогу кромок
        _log.exception("Failed to acquire CatalogService in collect_missing_edges")
        cat = None

    for b in blocks:
        for p in getattr(b, "panels", []) or []:
            medges = getattr(p, "missing_edges", None) or {}
            if isinstance(medges, dict):
                for _side, eid in medges.items():
                    eid_str = str(eid or "").strip()
                    if eid_str and eid_str not in seen:
                        seen.add(eid_str)
                        missing.append(eid_str)
            if cat is not None:
                edges = getattr(p, "edges", None) or {}
                if isinstance(edges, dict):
                    for _side, eid in edges.items():
                        eid_str = str(eid or "").strip()
                        if eid_str and eid_str not in seen and cat.get_edge(eid_str) is None:
                            seen.add(eid_str)
                            missing.append(eid_str)
    return missing


def _atomic_write_text(path: Path, payload: str) -> None:
    """Атомарная запись текста через временный файл в той же директории с сохранением прав."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        try:
            if path.exists():
                shutil.copymode(path, tmp_name)
            else:
                um = os.umask(0)
                os.umask(um)
                os.chmod(tmp_name, 0o666 & ~um)
        except OSError:
            _log.debug("Could not apply file permissions on %s", tmp_name, exc_info=True)
        os.replace(tmp_name, path)
    except Exception:  # noqa: BLE001 — убираем временный файл при любой ошибке записи и пробрасываем исключение
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            _log.debug("Could not remove temporary file %s after failure", tmp_name, exc_info=True)
        raise


_SAFE_VER_RE = re.compile(r"[^0-9A-Za-z._-]+")


def _sanitize_version_for_filename(version: str) -> str:
    cleaned = _SAFE_VER_RE.sub("_", str(version or "").strip()).strip("._-")
    return cleaned or "newer"


def extract_loaded_newer_version(result: object) -> str | None:
    """Возвращает версию загруженного файла, если она новее FORMAT_VERSION, иначе None."""
    raw_ver = getattr(result, "version", "")
    if not isinstance(raw_ver, str):
        return None
    ver = raw_ver.strip()
    if ver and version_cmp(ver, FORMAT_VERSION) > 0:
        return ver
    return None


def should_warn_newer_version_overwrite(
    loaded_from_newer_version: str | None,
    target_path: str | Path | None,
) -> bool:
    """True, если перед сохранением поверх ``target_path`` нужно предупредить пользователя."""
    if not loaded_from_newer_version or not target_path:
        return False
    if version_cmp(str(loaded_from_newer_version), FORMAT_VERSION) <= 0:
        return False
    try:
        return Path(target_path).is_file()
    except OSError:
        _log.debug("Не удалось проверить существование %s перед сохранением", target_path, exc_info=True)
        return False


def _backup_if_newer_version(path: Path) -> Path | None:
    """Создаёт резервную копию файла проекта, если его версия новее FORMAT_VERSION.

    Возвращает путь к созданной копии или None, если копия не требовалась.
    При ошибке чтения/разбора существующего файла резервная копия не создаётся
    и сохранение продолжается. При ошибке самого копирования (OSError)
    исключение пробрасывается, чтобы не перезаписать более новый файл без бэкапа.
    """
    path = Path(path)
    if not path.is_file():
        return None
    try:
        raw_text = path.read_text(encoding="utf-8")
        data = json.loads(raw_text)
    except (OSError, json.JSONDecodeError, ValueError):
        _log.debug("Не удалось прочитать версию существующего файла %s перед сохранением", path, exc_info=True)
        return None
    if not isinstance(data, dict):
        return None
    raw_ver = data.get("version")
    if not isinstance(raw_ver, str):
        return None
    file_ver = raw_ver.strip()
    if not file_ver or version_cmp(file_ver, FORMAT_VERSION) <= 0:
        return None

    safe_ver = _sanitize_version_for_filename(file_ver)
    base_name = f"{path.name}.v{safe_ver}.bak"
    backup_path = path.parent / base_name
    counter = 1
    while backup_path.exists():
        backup_path = path.parent / f"{base_name}.{counter}"
        counter += 1

    try:
        shutil.copy2(path, backup_path)
    except OSError as exc:
        _log.error("Не удалось создать резервную копию %s -> %s: %s", path, backup_path, exc)
        raise OSError(
            f"Не удалось создать резервную копию файла версии {file_ver} перед сохранением: {exc}"
        ) from exc

    _log.info(
        "Создана резервная копия файла более новой версии (%s > %s): %s",
        file_ver,
        FORMAT_VERSION,
        backup_path,
    )
    return backup_path


def save_project(
    path: str | Path,
    blocks: list,
    project_name: str = "project",
    *,
    order_number: str = "",
    bounding_frame: BoundingFrame | dict | None = None,
    workspace_mode: str = "product",
    room_workspace: RoomWorkspace | dict | None = None,
    guides: list[GuideLine] | list[dict] | None = None,
    guide_plane_visibility: dict[str, bool] | None = None,
) -> None:
    """Атомарная запись: temp-файл в той же папке + os.replace."""
    path = Path(path)
    data = scene_to_dict(
        blocks,
        project_name,
        order_number=order_number,
        bounding_frame=bounding_frame,
        workspace_mode=workspace_mode,
        room_workspace=room_workspace,
        guides=guides,
        guide_plane_visibility=guide_plane_visibility,
    )
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    try:
        _backup_if_newer_version(path)
        _atomic_write_text(path, payload)
    except Exception:  # noqa: BLE001 — логируем любую ошибку сохранения проекта и пробрасываем исключение
        _log.exception("save_project failed path=%s", path)
        raise


class ProjectDataSnapshot:
    """Неизменяемый снимок прочитанного и мигрированного JSON проекта (без обращения к UI/Catalog)."""

    def __init__(
        self,
        path: Path,
        name: str,
        raw_version: str,
        migrated_dict: dict,
        warnings: list[str] | None = None,
        migrations: list[str] | None = None,
    ):
        self.path = Path(path)
        self.name = str(name or "project")
        self.raw_version = str(raw_version or "")
        self.migrated_dict = migrated_dict
        self.warnings = list(warnings or [])
        self.migrations = list(migrations or [])


class ProjectLoadResult:
    """Результат загрузки с предупреждениями (версия, миграции, материалы, кромки)."""

    def __init__(
        self,
        name: str,
        blocks: list,
        version: str = "",
        warnings: list[str] | None = None,
        migrations: list[str] | None = None,
        path: str | Path | None = None,
        order_number: str = "",
        bounding_frame: BoundingFrame | None = None,
        workspace_mode: str = "product",
        room_workspace: RoomWorkspace | None = None,
        guides: list[GuideLine] | None = None,
        guide_plane_visibility: dict[str, bool] | None = None,
    ):
        self.name = name
        self.blocks = blocks
        self.version = version or ""
        self.warnings = list(warnings or [])
        self.migrations = list(migrations or [])
        self.path = str(path) if path is not None else ""
        self.order_number = str(order_number or "").strip()
        self.bounding_frame = (
            bounding_frame.clone()
            if isinstance(bounding_frame, BoundingFrame)
            else BoundingFrame.from_dict(bounding_frame)
        )
        self.workspace_mode = (
            "room" if str(workspace_mode or "product").strip().lower() == "room" else "product"
        )
        self.room_workspace = (
            room_workspace.clone()
            if isinstance(room_workspace, RoomWorkspace)
            else RoomWorkspace.from_dict(room_workspace)
        )
        self.guides: list[GuideLine] = [
            g.clone() if isinstance(g, GuideLine) else GuideLine.from_dict(g)
            for g in (guides or ())
        ]
        self.guide_plane_visibility: dict[str, bool] = (
            {str(k): bool(v) for k, v in guide_plane_visibility.items()}
            if isinstance(guide_plane_visibility, dict)
            else {}
        )


def read_project_snapshot(
    path: str | Path,
    *,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> ProjectDataSnapshot:
    """Читает, парсит и мигрирует файл проекта (`.ncs` / `.b3d`) в потоке пула (безопасно вне UI-потока, п. 2.4)."""
    path = Path(path)
    if progress_cb is not None:
        progress_cb(1, 3, f"Чтение файла «{path.name}»…")
    raw_text = path.read_text(encoding="utf-8")

    if progress_cb is not None:
        progress_cb(2, 3, f"Разбор JSON «{path.name}»…")
    data = json.loads(raw_text)
    if not isinstance(data, dict):
        raise ValueError("Некорректный файл проекта")

    warnings: list[str] = []
    file_ver = str(data.get("version") or "0.0.1")
    if version_cmp(file_ver, FORMAT_VERSION) > 0:
        warnings.append(
            f"Файл версии {file_ver}, программа поддерживает {FORMAT_VERSION}. "
            "Часть данных может быть прочитана неверно."
        )
    elif version_cmp(file_ver, MIN_SUPPORTED_VERSION) < 0:
        warnings.append(
            f"Очень старая версия файла ({file_ver}). Рекомендуется проверить модель после открытия."
        )

    if progress_cb is not None:
        progress_cb(3, 3, f"Миграция схемы «{path.name}»…")
    migrated, applied_migrations = migrate_project_dict(data, in_place=True)
    if applied_migrations:
        _log.info("Migrated project %s (%s): %s", path.name, file_ver, ", ".join(applied_migrations))

    return ProjectDataSnapshot(
        path=path,
        name=str(migrated.get("name") or "project"),
        raw_version=file_ver,
        migrated_dict=migrated,
        warnings=warnings,
        migrations=applied_migrations,
    )


def materialize_project_snapshot(
    snapshot: ProjectDataSnapshot,
    *,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> ProjectLoadResult:
    """Создаёт объекты `Block` и `Panel` из `ProjectDataSnapshot` и собирает предупреждения каталога."""
    from models.panel import bind_scene_blocks

    raw_blocks = snapshot.migrated_dict.get("blocks", []) or []
    total_blocks = len(raw_blocks)
    blocks: list = []
    for idx, bd in enumerate(raw_blocks, start=1):
        blocks.append(_block_from_dict(bd, apply_relations=False))
        if progress_cb is not None:
            progress_cb(idx, max(1, total_blocks), f"Построение блоков: {idx}/{total_blocks}…")

    bind_scene_blocks(blocks)
    if any(getattr(b, "joints", None) for b in blocks):
        from domain.joint import apply_joints_in_blocks

        apply_joints_in_blocks(blocks)
    elif any(getattr(b, "assoc_refs", None) for b in blocks):
        from domain.assoc import apply_assoc_refs_in_blocks

        apply_assoc_refs_in_blocks(blocks)

    warnings = list(snapshot.warnings)
    missing_mats = collect_missing_materials(blocks)
    if missing_mats:
        preview = ", ".join(missing_mats[:8])
        more = f" и ещё {len(missing_mats) - 8}" if len(missing_mats) > 8 else ""
        warnings.append(
            f"В каталоге нет материалов, на которые ссылается проект: {preview}{more}. "
            "Деталям назначен материал по умолчанию, ссылка сохранена в проекте."
        )

    missing_edges = collect_missing_edges(blocks)
    if missing_edges:
        preview = ", ".join(missing_edges[:8])
        more = f" и ещё {len(missing_edges) - 8}" if len(missing_edges) > 8 else ""
        warnings.append(
            f"В каталоге нет кромок, на которые ссылается проект: {preview}{more}. "
            "Проверьте кромкооблицовку деталей или добавьте кромки в каталог."
        )

    raw_bf = snapshot.migrated_dict.get("bounding_frame")
    bounding_frame: BoundingFrame | None = None
    if raw_bf is not None:
        try:
            bounding_frame = BoundingFrame.from_dict(raw_bf)
        except ValueError as exc:
            warnings.append(f"Некорректные параметры габаритной рамки в файле: {exc}")
            bounding_frame = None

    order_number = str(snapshot.migrated_dict.get("order_number") or "").strip()
    workspace_mode = str(snapshot.migrated_dict.get("workspace_mode") or "product").strip().lower()
    raw_rw = snapshot.migrated_dict.get("room_workspace")
    room_workspace: RoomWorkspace | None = None
    if raw_rw is not None:
        try:
            room_workspace = RoomWorkspace.from_dict(raw_rw)
        except ValueError as exc:
            warnings.append(f"Некорректные параметры помещения в файле: {exc}")
            room_workspace = None
            workspace_mode = "product"

    raw_vis = snapshot.migrated_dict.get("guide_plane_visibility")
    guide_plane_visibility = (
        {str(k): bool(v) for k, v in raw_vis.items() if str(k or "").strip()}
        if isinstance(raw_vis, dict)
        else {}
    )
    guides: list[GuideLine] = []
    for item in snapshot.migrated_dict.get("guides") or ():
        if isinstance(item, dict):
            try:
                guides.append(GuideLine.from_dict(item))
            except ValueError as exc:
                warnings.append(f"Некорректная запись направляющей в файле: {exc}")

    return ProjectLoadResult(
        name=snapshot.name,
        blocks=blocks,
        version=snapshot.raw_version,
        warnings=warnings,
        migrations=list(snapshot.migrations),
        path=snapshot.path,
        order_number=order_number,
        bounding_frame=bounding_frame,
        workspace_mode=workspace_mode,
        room_workspace=room_workspace,
        guides=guides,
        guide_plane_visibility=guide_plane_visibility,
    )


def load_project(
    path: str | Path,
    *,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> ProjectLoadResult:
    snapshot = read_project_snapshot(path, progress_cb=progress_cb)
    return materialize_project_snapshot(snapshot, progress_cb=progress_cb)
