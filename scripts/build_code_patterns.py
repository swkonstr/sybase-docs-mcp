"""Unified entry point for building code patterns for any product.

Dispatcher — delegates to product-specific builder based on parser_registry.
"""
from __future__ import annotations

from lib.parser_registry import parser_type
from scripts.build_ps_patterns import main as _build_ps
from scripts.build_sql_patterns import main as _build_sql


def main(product: str = "ase15.5") -> None:
    ptype = parser_type(product)

    if ptype == "sql":
        _build_sql(product=product)
    elif ptype == "ps":
        _build_ps(product=product)
    else:
        print(f"No pattern builder registered for product '{product}'.")


if __name__ == "__main__":
    import sys

    product = sys.argv[1] if len(sys.argv) > 1 else "ase15.5"
    main(product=product)
