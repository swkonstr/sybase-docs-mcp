"""Map product codes to parser types."""

PARSER_MAP: dict[str, str] = {
    "ase15.5": "sql",
    "pb12.5": "ps",
}


def parser_type(product: str) -> str:
    return PARSER_MAP.get(product, "sql")
