import os
from pathlib import Path

ROOT = Path(os.environ.get("DOCS_ROOT", Path(__file__).resolve().parent.parent))
INDEX_DIR = ROOT / "index"
DB_PATH = INDEX_DIR / "docs.db"
EXPORT_DIR = ROOT / "docs" / "export"
CHUNKS_DIR = ROOT / "docs" / "chunks"
SOURCE_PDF = ROOT / "source" / "pdf"
MANIFEST = ROOT / "manifest.json"
RUNTIME_STATE = ROOT / "runtime_state.json"


def sql_patterns_path(product: str) -> Path:
    return ROOT / "docs" / f"sql_patterns_{product}.json"


def ps_patterns_path(product: str) -> Path:
    return ROOT / "docs" / f"ps_patterns_{product}.json"


def syntax_patterns_path(product: str) -> Path:
    return ROOT / "docs" / f"syntax_patterns_{product}.json"


def alien_dialect_path(product: str) -> Path:
    return ROOT / "docs" / f"alien_dialect_{product}.json"
