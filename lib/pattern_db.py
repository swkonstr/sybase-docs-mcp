"""Shared base class for product-specific pattern databases.

Used by the runtime validators (SqlPatternDB, PsPatternDB) so that
common JSON loading, two-layer lookup, and result-shape logic live in
one place and cannot drift between products.
"""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any


class BasePatternDB(ABC):
    """Pattern database extracted from Sybase documentation.

    Two-layer function lookup:
      1. Code patterns (functions seen in documentation code examples).
      2. Syntax patterns (functions documented in Syntax reference sections).

    Subclasses must provide the default file paths for their product and
    implement ``validate_code``. They may also override ``_load_extra`` and
    ``_load_syntax_extra`` to store product-specific fields.
    """

    def __init__(
        self,
        patterns_path: Path | None = None,
        product: str = "",
        syntax_path: Path | None = None,
    ):
        self.functions: dict[str, int] = {}
        self.function_examples: dict[str, list[str]] = {}
        self.statement_types: dict[str, int] = {}
        self.anti_patterns: list[dict] = []
        self.product: str = product
        self.syntax_functions: set[str] = set()

        if patterns_path is not None:
            self.load(patterns_path)
        else:
            prod_path = self._default_patterns_path(product)
            if prod_path.exists():
                self.load(prod_path)

        if syntax_path is not None:
            self.load_syntax(syntax_path)
        else:
            sp = self._default_syntax_path(product)
            if sp.exists():
                self.load_syntax(sp)

    @abstractmethod
    def _default_patterns_path(self, product: str) -> Path:
        """Return the default code-patterns JSON path for *product*."""

    @abstractmethod
    def _default_syntax_path(self, product: str) -> Path:
        """Return the default syntax-patterns JSON path for *product*."""

    def load(self, patterns_path: Path) -> None:
        """Load code patterns from *patterns_path*."""
        data = json.loads(patterns_path.read_text(encoding="utf-8"))
        self._apply_data(data)

    def _apply_data(self, data: dict[str, Any]) -> None:
        """Populate common fields and let subclasses load extra data."""
        self.functions = data.get("functions", {})
        self.function_examples = data.get("function_examples", {})
        self.statement_types = data.get("statement_types", {})
        self.anti_patterns = data.get("anti_patterns", [])
        self.product = data.get("product", self.product)
        self._load_extra(data)

    def _load_extra(self, data: dict[str, Any]) -> None:
        """Hook for product-specific fields from the code-patterns JSON."""

    def load_syntax(self, syntax_path: Path) -> None:
        """Load syntax reference functions from *syntax_path*."""
        if not syntax_path.exists():
            return
        data = json.loads(syntax_path.read_text(encoding="utf-8"))
        # Normalize to lowercase (validators use lowercase lookup)
        self.syntax_functions = {f.lower() for f in data.get("functions", [])}
        self._load_syntax_extra(data)

    def _load_syntax_extra(self, data: dict[str, Any]) -> None:
        """Hook for product-specific fields from the syntax-patterns JSON."""

    def validate_code(self, code: str, product: str | None = None) -> dict[str, Any]:
        """Validate *code* and return a result dict."""
        raise NotImplementedError
