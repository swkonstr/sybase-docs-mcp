"""Remove build-only dependencies from the current venv.

Leaves runtime deps (fastmcp, psutil, sqlparse) + their transitive deps intact.
Run after full pipeline (export, index, patterns) to free ~1 GB.
"""

import contextlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON = ROOT / "venv" / "Scripts" / "python.exe"

# Packages needed ONLY for docling export (build-only).
# Only packages that are UNIQUE to build deps and their heavy transitive deps.
# Packages shared with runtime deps (fastmcp/mcp) MUST NOT be listed here.
_BUILD_ONLY = [
    "docling", "docling-core", "docling-ibm-models", "docling-parse", "docling-slim",
    "PyMuPDF", "pypdfium2",
    "torch", "torchvision", "torchaudio",
    "transformers",
    "accelerate",
    "scipy",
    "sympy", "mpmath",
    "networkx",
    "openpyxl",
    "rapidocr",
    "pandas",
    "numpy",
    "opencv-python",
    "shapely",
    "pyclipper",
    "rtree",
    "Pillow",
    "mpire", "multiprocess",
    "omegaconf",
    "lxml", "et_xmlfile",
    "python-docx", "python-pptx",
    "tabulate",
    "latex2mathml", "pylatexenc",
    "hf-xet",
    "semchunk",
    "dill",
    "annotated-doc",
    "filetype",
    "jsonlines",
    "tree-sitter", "tree-sitter-c", "tree-sitter-javascript",
    "tree-sitter-python", "tree-sitter-typescript",
    "tokenizers", "safetensors",
    "huggingface_hub",
    "tqdm",
    "mail-parser",
    "soupsieve", "beautifulsoup4",
    "python-dateutil",
    "xlsxwriter",
]


def _run(cmd: list[str], **kwargs):
    return subprocess.run(cmd, capture_output=True, text=True, **kwargs)


def _get_venv_size() -> int:
    total = 0
    for root, _dirs, files in os_walk(ROOT / "venv"):
        for f in files:
            with contextlib.suppress(OSError):
                total += (Path(root) / f).stat().st_size
    return total


def os_walk(path):
    for root, dirs, files in Path(path).walk():
        yield str(root), dirs, files


def main():
    if not PYTHON.exists():
        print("venv not found. Run python -m venv venv first.")
        sys.exit(1)

    old_size = _get_venv_size()
    print(f"Current venv size: {old_size / 1_000_000:.1f} MB")
    print(f"Removing {len(_BUILD_ONLY)} build-only packages...")

    # Uninstall in batches to avoid command-line length limits
    for i in range(0, len(_BUILD_ONLY), 20):
        batch = _BUILD_ONLY[i:i + 20]
        r = _run([str(PYTHON), "-m", "pip", "uninstall", "-y"] + batch)
        if r.returncode != 0:
            for line in r.stderr.strip().splitlines():
                print(f"  {line}")

    # Verify runtime deps still importable
    print("\nVerifying runtime deps...")
    for mod in ["fastmcp", "psutil", "sqlparse"]:
        r = _run([str(PYTHON), "-c", f"import {mod}"])
        ok = r.returncode == 0
        print(f"  {mod:20s} {'[OK]' if ok else '[FAIL]'}")
        if not ok:
            print(f"    {r.stderr.strip()[:200]}")

    new_size = _get_venv_size()
    print(f"\nNew venv size: {new_size / 1_000_000:.1f} MB")
    saved = (new_size - old_size) / 1_000_000
    if saved < 0:
        print(f"Saved: ~{-saved:.1f} MB")
    else:
        print("No change (possibly already pruned)")


if __name__ == "__main__":
    main()
