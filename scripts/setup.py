"""Quiet setup: venv + runtime dependencies. No prompts, no menu."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENV_PYTHON = ROOT / "venv" / "Scripts" / "python.exe"


def _run(*args: str, cwd: Path | None = None) -> None:
    subprocess.check_call([*args], cwd=cwd or ROOT)


def _check_index() -> None:
    """Verify index/docs.db is a real SQLite file, not a Git LFS pointer."""
    db = ROOT / "index" / "docs.db"
    if not db.exists():
        print("WARNING: index/docs.db not found — search will not work until rebuilt.")
        return
    with db.open("rb") as f:
        head = f.read(64)
    if head.startswith(b"version https://git-lfs"):
        print("ERROR: index/docs.db is a Git LFS pointer, not the actual database.")
        print("  Git LFS files were not pulled. Run:")
        print("    git lfs install")
        print("    git lfs pull")
        raise SystemExit(1)
    if not head.startswith(b"SQLite format 3"):
        print(f"WARNING: index/docs.db is not a SQLite database (got: {head[:16]!r})")


def main() -> None:
    _check_index()

    if not VENV_PYTHON.exists():
        print("Creating venv...")
        _run(sys.executable, "-m", "venv", str(ROOT / "venv"))

    print("Installing runtime dependencies...")
    _run(
        str(VENV_PYTHON), "-m", "pip", "install", "--quiet", "-e", ".",
    )

    print("Setup complete. Run: python -m sybase_mcp.server")


if __name__ == "__main__":
    main()
