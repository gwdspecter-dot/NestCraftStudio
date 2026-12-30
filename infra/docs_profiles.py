"""Профили настроек модуля спецификаций и чертежей (JSON-хранилище, импорт/экспорт).

Слой ``infra/`` — использует ``atomic_io`` и ``user_data_dir()``, без Qt.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
import json
from pathlib import Path
import re
from typing import Any

from domain.spec_models import SpecOptions
from infra.atomic_io import _atomic_write_text
from infra.logging_setup import get_logger, user_data_dir

_log = get_logger("docs_profiles")
_PROFILES_FILENAME = "docs_profiles.json"
_UNSAFE_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


@dataclass
class DocsProfile:
    """Настройки пакета документации NestCraft."""

    id: str
    name: str
    is_builtin: bool = False

    # Какие файлы формировать
    export_assembly_pdf: bool = True
    export_parts_pdf: bool = True
    export_parts_xlsx: bool = False
    export_parts_csv: bool = False
    export_materials_xlsx: bool = True
    export_materials_pdf: bool = False
    export_fasteners_xlsx: bool = False

    # Реквизиты штампа
    company: str = ""
    designer: str = ""
    logo_path: str = ""
    footer_note: str = "NestCraft Studio"

    # Оформление PDF-листов
    drawing_page_size: str = "A4"  # "A4" | "A3"
    spec_page_size: str = "A4"  # "A4" | "A3"
    hidden_edges_mode: str = "xray"  # "xray" | "dashed" | "hide"
    show_overall_dims: bool = True
    part_callout_color: str = "#111827"
    subassembly_callout_color: str = "#7C3AED"

    # Параметры расчётов
    group_identical_parts: bool = True
    small_part_threshold_mm: float = 70.0
    sheet_reserve_pct: float = 15.0
    edge_reserve_pct: float = 10.0
    round_sheets: bool = False
    default_sheet_width_mm: float = 2800.0
    default_sheet_height_mm: float = 2070.0
    round_fastener_packs: bool = False

    # Структура папок и имена файлов
    use_subfolders: bool = True
    date_subfolder: bool = True
    filename_template: str = "{order}_{project}_{doc}"

    def to_spec_options(
        self,
        *,
        only_visible_panels: bool = False,
        excluded_item_keys: frozenset[str] = frozenset(),
    ) -> SpecOptions:
        return SpecOptions(
            group_identical_parts=self.group_identical_parts,
            small_part_threshold_mm=self.small_part_threshold_mm,
            sheet_reserve_pct=self.sheet_reserve_pct,
            edge_reserve_pct=self.edge_reserve_pct,
            round_sheets=self.round_sheets,
            default_sheet_width_mm=self.default_sheet_width_mm,
            default_sheet_height_mm=self.default_sheet_height_mm,
            round_fastener_packs=self.round_fastener_packs,
            only_visible_panels=only_visible_panels,
            excluded_item_keys=excluded_item_keys,
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DocsProfile:
        defaults = asdict(cls(id="custom", name="Пользовательский"))
        merged: dict[str, Any] = {}
        for k, def_val in defaults.items():
            raw = data.get(k, def_val)
            if isinstance(def_val, bool):
                merged[k] = bool(raw)
            elif isinstance(def_val, float):
                try:
                    merged[k] = float(raw)
                except (TypeError, ValueError):
                    merged[k] = def_val
            else:
                merged[k] = str(raw if raw is not None else def_val)
        if not merged["id"].strip():
            merged["id"] = "custom"
        if not merged["name"].strip():
            merged["name"] = "Пользовательский"
        return cls(**merged)


def builtin_docs_profiles() -> list[DocsProfile]:
    """Три встроенных профиля документации по умолчанию."""
    return [
        DocsProfile(
            id="builtin_constructor",
            name="Конструктор",
            is_builtin=True,
            export_assembly_pdf=True,
            export_parts_pdf=True,
            export_parts_xlsx=False,
            export_parts_csv=False,
            export_materials_xlsx=True,
            export_materials_pdf=False,
            export_fasteners_xlsx=False,
            hidden_edges_mode="dashed",
        ),
        DocsProfile(
            id="builtin_shop_otk",
            name="Цех / ОТК",
            is_builtin=True,
            export_assembly_pdf=True,
            export_parts_pdf=True,
            export_parts_xlsx=True,
            export_parts_csv=True,
            export_materials_xlsx=False,
            export_materials_pdf=False,
            export_fasteners_xlsx=False,
            hidden_edges_mode="hide",
        ),
        DocsProfile(
            id="builtin_procurement",
            name="Закупка",
            is_builtin=True,
            export_assembly_pdf=False,
            export_parts_pdf=False,
            export_parts_xlsx=False,
            export_parts_csv=False,
            export_materials_xlsx=True,
            export_materials_pdf=True,
            export_fasteners_xlsx=True,
            round_sheets=True,
            round_fastener_packs=True,
        ),
    ]


def profiles_store_path() -> Path:
    return user_data_dir() / _PROFILES_FILENAME


def load_docs_profiles(path: Path | None = None) -> list[DocsProfile]:
    """Загружает встроенные + пользовательские профили из JSON."""
    builtins = builtin_docs_profiles()
    store = path or profiles_store_path()
    if not store.is_file():
        return builtins

    try:
        raw = json.loads(store.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _log.exception("Не удалось прочитать профили документации из %s", store)
        return builtins

    if not isinstance(raw, list):
        return builtins

    by_id: dict[str, DocsProfile] = {p.id: p for p in builtins}
    order: list[str] = [p.id for p in builtins]
    for item in raw:
        if not isinstance(item, dict):
            continue
        prof = DocsProfile.from_dict(item)
        if prof.id in by_id:
            # Пользователь может переопределить настройки встроенного профиля (реквизиты и т.п.)
            prof.is_builtin = by_id[prof.id].is_builtin
            by_id[prof.id] = prof
        else:
            prof.is_builtin = False
            by_id[prof.id] = prof
            order.append(prof.id)
    return [by_id[pid] for pid in order]


def save_docs_profiles(profiles: list[DocsProfile], path: Path | None = None) -> Path:
    """Атомарно сохраняет список профилей в JSON."""
    store = path or profiles_store_path()
    payload = [p.to_dict() for p in profiles]
    _atomic_write_text(store, json.dumps(payload, ensure_ascii=False, indent=2))
    return store


def export_profile_json(profile: DocsProfile, target_path: str | Path) -> Path:
    """Экспортирует один профиль в отдельный JSON-файл для переноса на другой ПК."""
    dst = Path(target_path)
    data = profile.to_dict()
    data["is_builtin"] = False
    _atomic_write_text(dst, json.dumps(data, ensure_ascii=False, indent=2))
    return dst


def import_profile_json(source_path: str | Path) -> DocsProfile:
    """Импортирует один профиль из JSON-файла."""
    src = Path(source_path)
    raw = json.loads(src.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Файл профиля должен содержать JSON-объект")
    prof = DocsProfile.from_dict(raw)
    prof.is_builtin = False
    return prof


def sanitize_filename_part(value: str, fallback: str = "Проект") -> str:
    """Очищает фрагмент имени файла от запрещённых символов Windows."""
    cleaned = _UNSAFE_FILENAME_RE.sub("_", str(value or "").strip()).strip(" ._")
    return cleaned or fallback


def format_doc_filename(
    template: str,
    *,
    order_number: str,
    project_name: str,
    doc_label: str,
    ext: str,
    today: date | None = None,
) -> str:
    """Форматирует безопасное имя выходного файла по шаблону профиля."""
    d_str = (today or date.today()).strftime("%Y-%m-%d")
    order_s = sanitize_filename_part(order_number, fallback="")
    proj_s = sanitize_filename_part(project_name, fallback="Проект")
    doc_s = sanitize_filename_part(doc_label, fallback="Документ")

    tpl = str(template or "{order}_{project}_{doc}").strip() or "{order}_{project}_{doc}"
    name = (
        tpl.replace("{order}", order_s)
        .replace("{project}", proj_s)
        .replace("{doc}", doc_s)
        .replace("{date}", d_str)
    )
    # Убираем ведущие/двойные подчёркивания, если номер заказа пуст
    name = re.sub(r"__+", "_", name).strip(" _-")
    name = sanitize_filename_part(name, fallback=f"{proj_s}_{doc_s}")
    clean_ext = ext.lstrip(".")
    return f"{name}.{clean_ext}"
