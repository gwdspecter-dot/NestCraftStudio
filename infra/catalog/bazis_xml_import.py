"""Импорт материалов, кромок, групп и текстур из XML-экспорта БАЗИС-Мебельщика."""

from __future__ import annotations

import hashlib
import math
import re
import shutil
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Tuple

from infra.catalog.models import CatalogGroup, EdgeBand, Material
from infra.logging_setup import get_logger
from infra.workspace import ensure_workspace_structure, workspace_subdir

if TYPE_CHECKING:
    from infra.catalog.catalog_service import CatalogService

_log = get_logger("catalog.bazis_import")

_IMAGE_EXTENSIONS: frozenset[str] = frozenset({".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tga"})
_EDGE_UNITS: frozenset[str] = frozenset({"п.м.", "п.м", "м.п.", "м.п", "пог.м", "м"})
_DEFAULT_COLOR_RGB: Tuple[float, float, float] = (0.88, 0.85, 0.80)


@dataclass(frozen=True)
class BazisXmlImportOptions:
    """Параметры импорта материалов и кромок из XML БАЗИС-Мебельщика."""

    xml_path: Path
    textures_source_dir: Path | None = None
    textures_dest_dir: Path | None = None
    duplicate_mode: Literal["skip", "update"] = "skip"
    copy_textures: bool = True
    create_groups: bool = True
    target_root_group_id: str | None = "grp_import"


@dataclass(frozen=True)
class BazisXmlParsedItem:
    """Нормализованная запись элемента `<Material>` из XML БАЗИСа."""

    kind: Literal["material", "edge"]
    sku: str
    name: str
    group_path: tuple[str, ...]
    material_type: str
    category_id: str
    thickness_mm: float
    width_mm: float
    price: float
    color_rgb: Tuple[float, float, float]
    texture_rel_path: str
    notes: str


@dataclass(frozen=True)
class BazisXmlPreview:
    """Предпросмотр содержимого XML-файла перед запуском импорта."""

    xml_path: Path
    total_items: int
    material_count: int
    edge_count: int
    group_paths: int
    unique_textures: int
    found_textures: int
    missing_textures: int


@dataclass
class BazisXmlImportResult:
    """Сводка результатов импорта XML в SQLite-каталог и папку текстур."""

    materials_added: int = 0
    materials_updated: int = 0
    materials_skipped: int = 0
    edges_added: int = 0
    edges_updated: int = 0
    edges_skipped: int = 0
    groups_created: int = 0
    textures_copied: int = 0
    textures_missing: int = 0
    warnings: list[str] = field(default_factory=list)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_float(raw: str | None, default: float = 0.0) -> float:
    text = str(raw or "").strip().replace("\xa0", "").replace(" ", "").replace(",", ".")
    if not text:
        return default
    try:
        val = float(text)
    except ValueError:
        return default
    return val if math.isfinite(val) else default


def _parse_bazis_color(hex_raw: str | None, rgb_raw: str | None) -> Tuple[float, float, float]:
    h = str(hex_raw or "").strip().lstrip("#")
    if len(h) == 6:
        try:
            r = int(h[0:2], 16) / 255.0
            g = int(h[2:4], 16) / 255.0
            b = int(h[4:6], 16) / 255.0
            return (r, g, b)
        except ValueError as exc:
            _log.debug("Некорректный Color_HEX=%r: %s", hex_raw, exc)

    rgb_text = str(rgb_raw or "").strip().strip("()")
    if rgb_text:
        parts = [p.strip() for p in rgb_text.split(",")]
        if len(parts) == 3:
            try:
                fvals = [float(p) for p in parts]
                if not all(math.isfinite(v) for v in fvals):
                    raise ValueError("Non-finite RGB component")
                vals = [max(0, min(255, int(v))) / 255.0 for v in fvals]
                return (vals[0], vals[1], vals[2])
            except (ValueError, OverflowError) as exc:
                _log.debug("Некорректный Color_RGB=%r: %s", rgb_raw, exc)

    return _DEFAULT_COLOR_RGB


def _normalize_texture_rel_path(raw: str | None) -> str:
    text = str(raw or "").strip().replace("\\", "/")
    # Убираем ведущую букву диска Windows (C:/..., C:oak.jpg), чтобы путь оставался относительным
    text = re.sub(r"^[A-Za-z]:", "", text)
    if ":" in text:
        # Запрещаем двоеточия в пути (альтернативные потоки NTFS вида a.png:stream и т.п.)
        return ""
    while text.startswith("./"):
        text = text[2:]
    text = text.lstrip("/")
    if not text:
        return ""
    parts = [p for p in text.split("/") if p and p not in (".", "..")]
    return "/".join(parts)


def _is_edge_record(type_group: str, unit_measure: str, group_name: str) -> bool:
    first_seg = group_name.split("/")[0].strip().lower() if group_name else ""
    if type_group == "3" or first_seg.startswith("кромк"):
        return True
    if type_group == "2" or first_seg.startswith(
        ("древо", "столешниц", "мдф", "лдсп", "хдф", "фанер", "массив", "пластик")
    ):
        return False
    return unit_measure.strip().lower() in _EDGE_UNITS


def _infer_sheet_type_and_category(group_name: str, name: str) -> tuple[str, str]:
    blob = f"{group_name} {name}".lower()
    if "мдф" in blob or "mdf" in blob:
        return "mdf", "cat_mdf"
    if "хдф" in blob or "hdf" in blob or "двп" in blob:
        return "hdf", "cat_hdf"
    if "фанер" in blob or "plywood" in blob:
        return "plywood", "cat_plywood"
    if "массив" in blob or "мебельный щит" in blob:
        return "solid", "cat_other"
    if (
        "лдсп" in blob
        or "дсп" in blob
        or "древовидн" in blob
        or "древоплитн" in blob
        or "столешниц" in blob
        or "perfectsense" in blob
    ):
        return "ldsp", "cat_ldsp"
    return "other", "cat_other"


def _infer_edge_type(group_name: str, name: str) -> str:
    blob = f"{group_name} {name}".lower()
    if "абс" in blob or "abs" in blob:
        return "abs"
    if "меламин" in blob:
        return "melamine"
    if "акрил" in blob:
        return "acrylic"
    if "пвх" in blob or "pvc" in blob:
        return "pvc"
    return "abs"


def parse_bazis_xml_items(xml_path: Path | str) -> list[BazisXmlParsedItem]:
    """Читает XML-файл БАЗИС-Мебельщика и возвращает список нормализованных записей."""
    path = Path(xml_path)
    if not path.is_file():
        raise FileNotFoundError(f"XML-файл не найден: {path}")

    raw_bytes = path.read_bytes()
    # Декодируем для полной проверки DTD/ENTITY (в т.ч. UTF-16 с нулевыми байтами и комментарии > 4 КБ)
    if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        decoded_for_check = raw_bytes.decode("utf-16", errors="ignore")
    else:
        decoded_for_check = raw_bytes.decode("latin1", errors="ignore")
    lowered = decoded_for_check.lower()
    if "<!doctype" in lowered or "<!entity" in lowered:
        raise ValueError("XML-файл содержит запрещённые конструкции DTD/ENTITY")
    try:
        root = ET.fromstring(raw_bytes)
    except ET.ParseError:
        # Экспорт БАЗИСа в windows-1251 без явного encoding в XML-заголовке
        text = raw_bytes.decode("cp1251")
        root = ET.fromstring(text)
    nodes = root.findall(".//Material")
    items: list[BazisXmlParsedItem] = []

    for node in nodes:
        name = str(node.findtext("Name") or "").strip()
        if not name:
            continue
        sku = str(node.findtext("Article") or "").strip() or name[:24]
        group_raw = str(node.findtext("Group_Name") or "").strip().replace("\\", "/")
        group_path = tuple(seg.strip() for seg in group_raw.split("/") if seg.strip())
        unit_measure = str(node.findtext("Unit_Measure") or "").strip()
        type_group = str(node.findtext("Type_Group_Material") or "").strip()
        thickness = _parse_float(node.findtext("Thickness"), 0.0)
        width = _parse_float(node.findtext("Width"), 0.0)
        price = _parse_float(node.findtext("Price"), 0.0)
        color_rgb = _parse_bazis_color(node.findtext("Color_HEX"), node.findtext("Color_RGB"))
        tex_rel = _normalize_texture_rel_path(node.findtext("Texture"))
        comment = str(node.findtext("Comment") or "").strip()

        if _is_edge_record(type_group, unit_measure, group_raw):
            kind: Literal["material", "edge"] = "edge"
            mtype = _infer_edge_type(group_raw, name)
            cat_id = ""
            eff_thick = thickness if thickness > 0 else 0.4
            eff_width = width if width > 0 else 19.0
        else:
            kind = "material"
            mtype, cat_id = _infer_sheet_type_and_category(group_raw, name)
            eff_thick = thickness if thickness > 0 else 16.0
            eff_width = width

        items.append(
            BazisXmlParsedItem(
                kind=kind,
                sku=sku,
                name=name,
                group_path=group_path,
                material_type=mtype,
                category_id=cat_id,
                thickness_mm=eff_thick,
                width_mm=eff_width,
                price=price,
                color_rgb=color_rgb,
                texture_rel_path=tex_rel,
                notes=comment,
            )
        )

    return items


def build_texture_file_index(source_dir: Path | str | None) -> dict[str, Path]:
    """Индексирует изображения в `source_dir` по нижнему регистру относительного пути."""
    if source_dir is None:
        return {}
    root = Path(source_dir)
    if not root.is_dir():
        return {}

    index: dict[str, Path] = {}
    for fpath in root.rglob("*"):
        if not fpath.is_file():
            continue
        if fpath.suffix.lower() not in _IMAGE_EXTENSIONS:
            continue
        rel = fpath.relative_to(root).as_posix().lower()
        index[rel] = fpath
        # На случай, если в XML указан путь без учёта лишнего подкаталога или только имя файла
        index.setdefault(fpath.name.lower(), fpath)
    return index


def _find_source_texture(rel_path: str, index: dict[str, Path]) -> Path | None:
    if not rel_path or not index:
        return None
    norm = rel_path.lower()
    if norm in index:
        return index[norm]
    basename = Path(norm).name
    return index.get(basename)


def preview_bazis_xml(
    xml_path: Path | str,
    *,
    textures_source_dir: Path | str | None = None,
) -> BazisXmlPreview:
    """Формирует сводку по XML-файлу и наличию текстур без записи в БД."""
    path = Path(xml_path)
    src_dir = Path(textures_source_dir) if textures_source_dir is not None else path.parent
    items = parse_bazis_xml_items(path)
    tex_index = build_texture_file_index(src_dir)

    mat_cnt = sum(1 for it in items if it.kind == "material")
    edge_cnt = sum(1 for it in items if it.kind == "edge")
    groups = {it.group_path for it in items if it.group_path}
    unique_tex = {it.texture_rel_path for it in items if it.texture_rel_path}
    found_cnt = sum(1 for rel in unique_tex if _find_source_texture(rel, tex_index) is not None)

    return BazisXmlPreview(
        xml_path=path,
        total_items=len(items),
        material_count=mat_cnt,
        edge_count=edge_cnt,
        group_paths=len(groups),
        unique_textures=len(unique_tex),
        found_textures=found_cnt,
        missing_textures=len(unique_tex) - found_cnt,
    )


def _deterministic_id(prefix: str, key_text: str) -> str:
    digest = hashlib.sha1(key_text.encode("utf-8")).hexdigest()[:14]
    return f"{prefix}_{digest}"


def _copy_texture_file(src: Path, dst: Path) -> bool:
    """Копирует текстуру в папку рабочей директории, если она отсутствует или отличается по размеру."""
    if dst.is_file() and dst.stat().st_size == src.stat().st_size:
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return True


def import_bazis_xml(
    catalog: "CatalogService",
    options: BazisXmlImportOptions,
) -> BazisXmlImportResult:
    """Импортирует материалы, кромки, дерево групп и текстуры из XML БАЗИСа в каталог."""
    try:
        return _import_bazis_xml_tx(catalog, options)
    except Exception:
        catalog.rollback()
        raise


def _import_bazis_xml_tx(
    catalog: "CatalogService",
    options: BazisXmlImportOptions,
) -> BazisXmlImportResult:
    items = parse_bazis_xml_items(options.xml_path)
    src_tex_dir = (
        Path(options.textures_source_dir)
        if options.textures_source_dir is not None
        else Path(options.xml_path).parent
    )
    if options.textures_dest_dir is not None:
        dst_tex_dir = Path(options.textures_dest_dir)
        dst_tex_dir.mkdir(parents=True, exist_ok=True)
    else:
        ensure_workspace_structure()
        dst_tex_dir = workspace_subdir("textures")

    tex_index = build_texture_file_index(src_tex_dir) if options.copy_textures else {}
    result = BazisXmlImportResult()

    catalog.ensure_default_groups()
    existing_groups = catalog.list_groups()
    group_by_id = {g.id: g for g in existing_groups}
    group_lookup: dict[tuple[str | None, str, str], CatalogGroup] = {
        (g.parent_id, g.name.strip().lower(), g.scope): g for g in existing_groups
    }
    valid_categories = {c.id for c in catalog.list_categories()}
    fallback_cat = "cat_other" if "cat_other" in valid_categories else next(iter(valid_categories), "cat_ldsp")

    def _ensure_group_path(path_parts: tuple[str, ...], scope: str) -> str | None:
        if not options.create_groups or not path_parts:
            return None
        preferred_root = options.target_root_group_id
        if preferred_root and preferred_root in group_by_id:
            root_parent: str | None = preferred_root
        else:
            root_parent = "grp_edge" if scope == "edge" else "grp_sheet"
            if root_parent not in group_by_id:
                root_parent = None

        parent_id = root_parent
        for idx, part in enumerate(path_parts):
            part_key = part.strip().lower()
            key = (parent_id, part_key, scope)
            grp = group_lookup.get(key) or group_lookup.get((parent_id, part_key, "all"))
            if grp is None:
                base_gid = _deterministic_id(f"grp_{scope}", f"{parent_id or 'root'}|{scope}|{part_key}")
                gid = base_gid
                suffix = 1
                while gid in group_by_id:
                    gid = f"{base_gid}_{suffix}"
                    suffix += 1
                grp = CatalogGroup(
                    id=gid,
                    name=part,
                    parent_id=parent_id,
                    sort_order=100 + idx,
                    scope=scope,
                    is_builtin=False,
                )
                catalog.insert_group(grp, commit=False)
                group_by_id[grp.id] = grp
                group_lookup[key] = grp
                result.groups_created += 1
            parent_id = grp.id
        return parent_id

    existing_mats = catalog.list_materials(active_only=False)
    mat_by_key: dict[tuple[str, str, float], Material] = {
        (m.sku.strip().lower(), m.name.strip().lower(), round(float(m.thickness_mm), 2)): m
        for m in existing_mats
    }
    used_mat_ids = {m.id for m in existing_mats}

    existing_edges = catalog.list_edges(active_only=False)
    edge_by_key: dict[tuple[str, str, float, float], EdgeBand] = {
        (
            e.sku.strip().lower(),
            e.name.strip().lower(),
            round(float(e.thickness_mm), 2),
            round(float(e.width_mm), 2),
        ): e
        for e in existing_edges
    }
    used_edge_ids = {e.id for e in existing_edges}

    root_tex_dir = dst_tex_dir.resolve()
    handled_textures: dict[str, bool] = {}
    unsafe_textures: set[str] = set()
    ts = _utc_now()

    for it in items:
        if options.copy_textures and it.texture_rel_path:
            if it.texture_rel_path not in handled_textures:
                src_file = _find_source_texture(it.texture_rel_path, tex_index)
                if src_file is not None:
                    try:
                        dst_file = (dst_tex_dir / it.texture_rel_path).resolve()
                        if not dst_file.is_relative_to(root_tex_dir) or dst_file == root_tex_dir:
                            result.warnings.append(
                                f"Текстура {it.texture_rel_path}: путь вне рабочей папки"
                            )
                            handled_textures[it.texture_rel_path] = False
                            unsafe_textures.add(it.texture_rel_path)
                        else:
                            if _copy_texture_file(src_file, dst_file):
                                result.textures_copied += 1
                            handled_textures[it.texture_rel_path] = True
                    except OSError as exc:
                        handled_textures[it.texture_rel_path] = False
                        result.warnings.append(f"Текстура {it.texture_rel_path}: {exc}")
                else:
                    handled_textures[it.texture_rel_path] = False
                    result.textures_missing += 1

        tex_rel_for_db = "" if it.texture_rel_path in unsafe_textures else it.texture_rel_path

        if it.kind == "material":
            mat_key = (it.sku.strip().lower(), it.name.strip().lower(), round(it.thickness_mm, 2))
            existing_mat = mat_by_key.get(mat_key)
            group_id = _ensure_group_path(it.group_path, "material")
            cat_id = it.category_id if it.category_id in valid_categories else fallback_cat

            if existing_mat is not None:
                if options.duplicate_mode == "skip":
                    result.materials_skipped += 1
                    continue
                updated_mat = Material(
                    id=existing_mat.id,
                    sku=it.sku,
                    name=it.name,
                    category_id=cat_id,
                    group_id=group_id or existing_mat.group_id,
                    supplier_id=existing_mat.supplier_id,
                    material_type=it.material_type,
                    thickness_mm=it.thickness_mm,
                    density=existing_mat.density or (680.0 if it.material_type == "ldsp" else 0.0),
                    color_name=existing_mat.color_name or it.name,
                    color_rgb=it.color_rgb if not existing_mat.texture_path else existing_mat.color_rgb,
                    texture_path=tex_rel_for_db or existing_mat.texture_path,
                    grain_direction=existing_mat.grain_direction if existing_mat.grain_direction != "none" else "length",
                    price_per_m2=it.price if it.price > 0 else existing_mat.price_per_m2,
                    currency=existing_mat.currency or "RUB",
                    max_drill_depth_face=existing_mat.max_drill_depth_face,
                    max_drill_depth_edge=existing_mat.max_drill_depth_edge,
                    is_builtin=existing_mat.is_builtin,
                    is_active=True,
                    notes=it.notes or existing_mat.notes,
                    created_at=existing_mat.created_at or ts,
                    updated_at=ts,
                )
                catalog.update_material(updated_mat, commit=False)
                mat_by_key[mat_key] = updated_mat
                result.materials_updated += 1
            else:
                base_id = _deterministic_id(
                    "mat_imp",
                    f"{it.sku}|{it.name}|{it.thickness_mm:.2f}",
                )
                mid = base_id
                suffix = 1
                while mid in used_mat_ids:
                    suffix += 1
                    mid = f"{base_id}_{suffix}"
                used_mat_ids.add(mid)

                new_mat = Material(
                    id=mid,
                    sku=it.sku,
                    name=it.name,
                    category_id=cat_id,
                    group_id=group_id,
                    material_type=it.material_type,
                    thickness_mm=it.thickness_mm,
                    density=680.0 if it.material_type == "ldsp" else 0.0,
                    color_name=it.name,
                    color_rgb=it.color_rgb,
                    texture_path=tex_rel_for_db,
                    grain_direction="length" if tex_rel_for_db else "none",
                    price_per_m2=it.price,
                    currency="RUB",
                    is_builtin=False,
                    is_active=True,
                    notes=it.notes,
                    created_at=ts,
                    updated_at=ts,
                )
                catalog.insert_material(new_mat, commit=False)
                mat_by_key[mat_key] = new_mat
                result.materials_added += 1
        else:
            edge_key = (
                it.sku.strip().lower(),
                it.name.strip().lower(),
                round(it.thickness_mm, 2),
                round(it.width_mm, 2),
            )
            existing_edge = edge_by_key.get(edge_key)
            group_id = _ensure_group_path(it.group_path, "edge")

            if existing_edge is not None:
                if options.duplicate_mode == "skip":
                    result.edges_skipped += 1
                    continue
                updated_edge = EdgeBand(
                    id=existing_edge.id,
                    sku=it.sku,
                    name=it.name,
                    group_id=group_id or existing_edge.group_id,
                    supplier_id=existing_edge.supplier_id,
                    material_type=it.material_type,
                    thickness_mm=it.thickness_mm,
                    width_mm=it.width_mm,
                    color_name=existing_edge.color_name or it.name,
                    color_rgb=it.color_rgb if not existing_edge.texture_path else existing_edge.color_rgb,
                    texture_path=tex_rel_for_db or existing_edge.texture_path,
                    price_per_m=it.price if it.price > 0 else existing_edge.price_per_m,
                    currency=existing_edge.currency or "RUB",
                    is_builtin=existing_edge.is_builtin,
                    is_active=True,
                    notes=it.notes or existing_edge.notes,
                    created_at=existing_edge.created_at or ts,
                    updated_at=ts,
                )
                catalog.update_edge(updated_edge, commit=False)
                edge_by_key[edge_key] = updated_edge
                result.edges_updated += 1
            else:
                base_id = _deterministic_id(
                    "edge_imp",
                    f"{it.sku}|{it.name}|{it.thickness_mm:.2f}|{it.width_mm:.2f}",
                )
                eid = base_id
                suffix = 1
                while eid in used_edge_ids:
                    suffix += 1
                    eid = f"{base_id}_{suffix}"
                used_edge_ids.add(eid)

                new_edge = EdgeBand(
                    id=eid,
                    sku=it.sku,
                    name=it.name,
                    group_id=group_id,
                    material_type=it.material_type,
                    thickness_mm=it.thickness_mm,
                    width_mm=it.width_mm,
                    color_name=it.name,
                    color_rgb=it.color_rgb,
                    texture_path=tex_rel_for_db,
                    price_per_m=it.price,
                    currency="RUB",
                    is_builtin=False,
                    is_active=True,
                    notes=it.notes,
                    created_at=ts,
                    updated_at=ts,
                )
                catalog.insert_edge(new_edge, commit=False)
                edge_by_key[edge_key] = new_edge
                result.edges_added += 1

    catalog.commit()
    _log.info(
        "Импорт XML БАЗИСа завершён: +%d/%d/%d материалов, +%d/%d/%d кромок, групп +%d, текстур +%d",
        result.materials_added,
        result.materials_updated,
        result.materials_skipped,
        result.edges_added,
        result.edges_updated,
        result.edges_skipped,
        result.groups_created,
        result.textures_copied,
    )
    return result


__all__ = [
    "BazisXmlImportOptions",
    "BazisXmlImportResult",
    "BazisXmlParsedItem",
    "BazisXmlPreview",
    "build_texture_file_index",
    "import_bazis_xml",
    "parse_bazis_xml_items",
    "preview_bazis_xml",
]
