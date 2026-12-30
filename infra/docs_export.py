"""Координатор пакетной выгрузки документации NestCraft (PDF, Excel, CSV).

Слой ``infra/`` — организует структуру папок ``<Проект>_Документация/<Дата>/Чертежи|Спецификации``
и формирует все включённые в профиле документы за один проход.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Optional

from domain.drawing_callouts import AssemblySheetPlan
from domain.spec_models import ProjectSpecBundle
from infra.docs_excel import export_materials_xlsx, export_parts_csv, export_parts_xlsx
from infra.docs_pdf import export_assembly_pdf, export_materials_pdf, export_parts_pdf
from infra.docs_profiles import DocsProfile, format_doc_filename, sanitize_filename_part


@dataclass
class DocsExportResult:
    """Итоги пакетной генерации документации."""

    output_root: Path
    created_files: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def resolve_export_root(
    base_dir: str | Path,
    project_name: str,
    profile: DocsProfile,
    *,
    today: Optional[date] = None,
) -> Path:
    """Вычисляет корневую папку экспорта пакета документации."""
    root = Path(base_dir)
    if profile.use_subfolders:
        proj_folder = f"{sanitize_filename_part(project_name, fallback='Проект')}_Документация"
        root = root / proj_folder
        if profile.date_subfolder:
            root = root / (today or date.today()).strftime("%Y-%m-%d")
    return root


def export_docs_package(
    bundle: ProjectSpecBundle,
    sheets: list[AssemblySheetPlan],
    profile: DocsProfile,
    base_dir: str | Path,
    *,
    today: Optional[date] = None,
) -> DocsExportResult:
    """Выгружает все включённые в профиле документы и возвращает список созданных файлов."""
    out_root = resolve_export_root(base_dir, bundle.project_name, profile, today=today)
    out_root.mkdir(parents=True, exist_ok=True)

    drawings_dir = (out_root / "Чертежи") if profile.use_subfolders else out_root
    specs_dir = (out_root / "Спецификации") if profile.use_subfolders else out_root

    res = DocsExportResult(output_root=out_root)

    def _fname(doc_label: str, ext: str) -> str:
        return format_doc_filename(
            profile.filename_template,
            order_number=bundle.order_number,
            project_name=bundle.project_name,
            doc_label=doc_label,
            ext=ext,
            today=today,
        )

    if profile.export_assembly_pdf:
        if sheets:
            path = export_assembly_pdf(
                sheets,
                profile,
                drawings_dir / _fname("Сборочные_чертежи", "pdf"),
                order_number=bundle.order_number,
            )
            res.created_files.append(path)
        else:
            res.warnings.append("Сборочные чертежи не созданы: нет выбранных блоков/деталей.")

    if profile.export_parts_pdf:
        if bundle.all_part_rows:
            path = export_parts_pdf(
                bundle,
                profile,
                specs_dir / _fname("Спецификация_деталей_ОТК", "pdf"),
            )
            res.created_files.append(path)
        else:
            res.warnings.append("Спецификация деталей (PDF) не создана: нет деталей.")

    if profile.export_parts_xlsx and bundle.all_part_rows:
        res.created_files.append(
            export_parts_xlsx(bundle, specs_dir / _fname("Деталировка", "xlsx"))
        )

    if profile.export_parts_csv and bundle.all_part_rows:
        res.created_files.append(
            export_parts_csv(bundle, specs_dir / _fname("Раскрой", "csv"))
        )

    if profile.export_materials_xlsx:
        res.created_files.append(
            export_materials_xlsx(
                bundle,
                specs_dir / _fname("Спецификация_материалов", "xlsx"),
                fasteners_only=False,
            )
        )

    if profile.export_materials_pdf:
        res.created_files.append(
            export_materials_pdf(
                bundle,
                profile,
                specs_dir / _fname("Спецификация_материалов", "pdf"),
            )
        )

    if profile.export_fasteners_xlsx:
        res.created_files.append(
            export_materials_xlsx(
                bundle,
                specs_dir / _fname("Спецификация_фурнитуры", "xlsx"),
                fasteners_only=True,
            )
        )

    return res
