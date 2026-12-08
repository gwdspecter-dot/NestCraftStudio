"""
Каталог материалов и крепежа NestCraft.

Использование:
    from infra.catalog import CatalogService

    catalog = CatalogService.instance()
    mat = catalog.get_material("mat_mist_vl_16")
    conf = catalog.default_fastener("confirmat")
"""

from infra.catalog.catalog_service import CatalogService
from infra.catalog.models import (
    Material,
    EdgeBand,
    Fastener,
    FastenerType,
    MaterialCategory,
    CatalogGroup,
    Supplier,
)

__all__ = [
    "CatalogService",
    "Material",
    "EdgeBand",
    "Fastener",
    "FastenerType",
    "MaterialCategory",
    "CatalogGroup",
    "Supplier",
]
