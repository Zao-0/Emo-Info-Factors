"""Independent, evidence-preserving securities reference data (stage A)."""

from .core import (
    build_reference_tables,
    coverage_report,
    resolve_alias,
    stock_order_metadata,
    validate_tables,
)
from .api import stock_reference, latest_reference

__all__ = [
    "build_reference_tables", "coverage_report", "resolve_alias",
    "stock_order_metadata", "stock_reference", "latest_reference", "validate_tables",
]
