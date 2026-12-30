"""Чистые структуры данных спецификаций деталей, материалов, кромок и крепежа.

Слой ``domain/`` — без Qt, OpenGL, SQLite и build123d.
Единицы измерения: размеры — мм, площади — м², длины кромок — пог. м, цены — валюта каталога.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, Protocol


class CatalogLookup(Protocol):
    """Минимальный протокол чтения каталога материалов, кромок и крепежа."""

    def get_material(self, material_id: str) -> Any: ...

    def get_edge(self, edge_id: str) -> Any: ...

    def get_fastener(self, fastener_id: str) -> Any: ...


@dataclass(frozen=True)
class EdgeSideInfo:
    """Информация о кромке на одной из четырёх сторон детали."""

    edge_id: str = ""
    name: str = ""
    sku: str = ""
    thickness_mm: float = 0.0
    width_mm: float = 0.0
    missing: bool = False


@dataclass(frozen=True)
class OperationFlags:
    """Технологические операции обработки детали (для пиктограмм цеха и ОТК)."""

    drill_face_a: bool = False
    drill_face_b: bool = False
    drill_edge: bool = False
    has_groove: bool = False
    has_contour: bool = False
    is_small_part: bool = False


@dataclass
class PartSpecRow:
    """Одна строка деталировки (одна панель или группа идентичных деталей)."""

    pos_num: str
    name: str
    block_uid: str
    block_name: str
    product_name: str
    material_id: str
    material_name: str
    material_sku: str
    thickness_mm: float
    qty: int
    length_mm: float
    width_mm: float
    saw_length_mm: float
    saw_width_mm: float
    edges: dict[str, EdgeSideInfo] = field(default_factory=dict)
    texture_direction: str = "auto"
    operations: OperationFlags = field(default_factory=OperationFlags)
    panel_uids: tuple[str, ...] = ()
    missing_material: bool = False


@dataclass
class MaterialSpecGroup:
    """Группа строк деталировки одного листового материала (для разбивки по листам)."""

    material_id: str
    material_name: str
    material_sku: str
    thickness_mm: float
    rows: list[PartSpecRow] = field(default_factory=list)
    missing_material: bool = False

    @property
    def total_qty(self) -> int:
        return sum(r.qty for r in self.rows)


@dataclass
class MaterialSummaryRow:
    """Сводная строка по листовому материалу."""

    item_key: str
    material_id: str
    sku: str
    name: str
    thickness_mm: float
    net_area_m2: float
    reserve_factor: float
    gross_area_m2: float
    sheet_area_m2: float
    sheets_qty: int
    use_sheets: bool
    unit: str
    qty: float
    price: float
    total: float
    currency: str = "RUB"
    missing_in_catalog: bool = False
    zero_price: bool = False
    included: bool = True


@dataclass
class EdgeSummaryRow:
    """Сводная строка по кромочному материалу."""

    item_key: str
    edge_id: str
    sku: str
    name: str
    thickness_mm: float
    width_mm: float
    net_length_m: float
    reserve_factor: float
    gross_length_m: float
    unit: str
    qty: float
    price: float
    total: float
    currency: str = "RUB"
    missing_in_catalog: bool = False
    zero_price: bool = False
    included: bool = True


@dataclass
class FastenerSummaryRow:
    """Сводная строка по крепежу и фурнитуре."""

    item_key: str
    fastener_id: str
    sku: str
    name: str
    net_qty: int
    pack_qty: int
    packs_qty: int
    use_packs: bool
    unit: str
    qty: float
    price: float
    total: float
    currency: str = "RUB"
    missing_in_catalog: bool = False
    zero_price: bool = False
    included: bool = True


@dataclass
class SpecOptions:
    """Параметры расчёта деталировки и сводной спецификации."""

    group_identical_parts: bool = True
    small_part_threshold_mm: float = 70.0
    sheet_reserve_pct: float = 15.0
    edge_reserve_pct: float = 10.0
    round_sheets: bool = False
    default_sheet_width_mm: float = 2800.0
    default_sheet_height_mm: float = 2070.0
    round_fastener_packs: bool = False
    only_visible_panels: bool = False
    excluded_item_keys: frozenset[str] = field(default_factory=frozenset)


@dataclass
class ProductSpecInput:
    """Входные данные одного изделия (вкладки документа) для расчёта спецификации."""

    project_name: str
    order_number: str
    blocks: list[Any]
    selected_block_uids: Optional[frozenset[str]] = None
    product_prefix: str = ""


@dataclass
class ProductSpecResult:
    """Результаты расчёта спецификаций для одного изделия."""

    project_name: str
    order_number: str
    product_prefix: str
    part_rows: list[PartSpecRow] = field(default_factory=list)
    part_groups: list[MaterialSpecGroup] = field(default_factory=list)
    materials: list[MaterialSummaryRow] = field(default_factory=list)
    edges: list[EdgeSummaryRow] = field(default_factory=list)
    fasteners: list[FastenerSummaryRow] = field(default_factory=list)


@dataclass
class ProjectSpecBundle:
    """Полный пакет спецификаций по одному или нескольким изделиям."""

    project_name: str
    order_number: str
    options: SpecOptions
    products: list[ProductSpecResult] = field(default_factory=list)
    all_part_rows: list[PartSpecRow] = field(default_factory=list)
    all_part_groups: list[MaterialSpecGroup] = field(default_factory=list)
    all_materials: list[MaterialSummaryRow] = field(default_factory=list)
    all_edges: list[EdgeSummaryRow] = field(default_factory=list)
    all_fasteners: list[FastenerSummaryRow] = field(default_factory=list)

    @property
    def total_cost(self) -> float:
        m_sum = sum(r.total for r in self.all_materials if r.included)
        e_sum = sum(r.total for r in self.all_edges if r.included)
        f_sum = sum(r.total for r in self.all_fasteners if r.included)
        return round(m_sum + e_sum + f_sum, 2)
