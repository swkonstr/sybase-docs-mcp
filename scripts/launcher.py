"""CLI Launcher for sybase-docs-mcp.

Usage:
    python -m scripts.launcher

Main menu: auto-setup runtime deps, then 2-option menu.
Advanced menu: index stats, pipeline, deps, dev tools.
"""

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENV_PYTHON = ROOT / "venv" / "Scripts" / "python.exe"
MANIFEST_PATH = ROOT / "manifest.json"
RUNTIME_STATE_PATH = ROOT / "runtime_state.json"
DB_PATH = ROOT / "index" / "docs.db"


# -- helpers ----------------------------------------------------------

def _load_manifest() -> dict:
    if not MANIFEST_PATH.exists():
        return {}
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def _save_manifest(m: dict) -> None:
    MANIFEST_PATH.write_text(json.dumps(m, indent=2, ensure_ascii=False), encoding="utf-8")


def _load_runtime_state() -> dict:
    if not RUNTIME_STATE_PATH.exists():
        return {}
    return json.loads(RUNTIME_STATE_PATH.read_text(encoding="utf-8"))


def _save_runtime_state(state: dict) -> None:
    RUNTIME_STATE_PATH.write_text(
        json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def _print_header() -> None:
    print()
    print("=" * 50)
    print("   sybase-docs-mcp  --  Local MCP server for Sybase docs")
    print("=" * 50)


def _run_cmd(cmd: list[str], desc: str) -> int:
    import threading

    print(f"\n  [{desc}]")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def _read_stream(stream, echo_to) -> None:
        if stream is None:
            return
        for line in stream:
            echo_to.write(line)
            echo_to.flush()

    t_out = threading.Thread(target=_read_stream, args=(proc.stdout, sys.stdout))
    t_err = threading.Thread(target=_read_stream, args=(proc.stderr, sys.stderr))
    t_out.start()
    t_err.start()
    t_out.join()
    t_err.join()
    proc.wait()
    return proc.returncode


# -- OS checks --------------------------------------------------------

def _check_python() -> bool:
    v = sys.version_info
    ok = v.major >= 3 and v.minor >= 11
    print(f"  Python {v.major}.{v.minor}.{v.micro}  {'[OK]' if ok else '[--]'}")
    if not ok:
        print("  ERROR: Python >= 3.11 required. Install from https://python.org")
    return ok


def _check_pip() -> bool:
    try:
        r = subprocess.run(
            [sys.executable, "-m", "pip", "--version"],
            capture_output=True, text=True, timeout=15,
        )
        ok = r.returncode == 0
        print(f"  pip       {'[OK]' if ok else '[--]'}")
        if not ok:
            print("  pip not found. Installing...")
            r2 = subprocess.run(
                [sys.executable, "-m", "ensurepip", "--upgrade"],
                capture_output=True, text=True, timeout=30,
            )
            if r2.returncode != 0:
                print("  ERROR: cannot install pip. Install Python from python.org or run:")
                print("         winget install Python.Python.3.11")
            else:
                print("  pip installed")
                return True
        return ok
    except Exception as e:
        print(f"  pip       [--] ({e})")
        return False


def _check_venv() -> bool:
    exists = VENV_PYTHON.exists()
    print(f"  venv      {'[OK]' if exists else '[--]'}")
    if not exists:
        print("  Creating venv...")
        r = subprocess.run(
            [sys.executable, "-m", "venv", str(ROOT / "venv")],
            capture_output=True, text=True, timeout=60,
        )
        if r.returncode != 0:
            print(f"  ERROR: venv creation failed:\n  {r.stderr.strip()}")
            return False
        print("  venv created")
    return True


def _check_mode_deps(mode: str) -> tuple[int, int]:
    """Return (installed, required) for a dep mode."""
    checks = {"runtime": ("fastmcp", "sqlparse"), "build": ("docling",), "dev": ("pytest", "ruff")}
    required = len(checks.get(mode, ()))
    if not VENV_PYTHON.exists():
        return (0, required)
    installed = 0
    for mod in checks.get(mode, ()):
        r = subprocess.run(
            [str(VENV_PYTHON), "-c", f"import {mod}"],
            capture_output=True, text=True, timeout=15,
        )
        if r.returncode == 0:
            installed += 1
    return (installed, required)


# -- index info -------------------------------------------------------

def _index_info() -> dict:
    m = _load_manifest()
    info = {
        "exists": DB_PATH.exists(),
        "chunks": m.get("chunk_count", 0),
        "documents": m.get("documents", []),
        "build_date": m.get("build_date", ""),
        "products": m.get("products", []),
        "schema_v": m.get("chunk_schema_version", "?"),
    }
    if DB_PATH.exists():
        info["size_mb"] = round(DB_PATH.stat().st_size / (1024 * 1024), 1)
    else:
        info["size_mb"] = 0
    return info


def _print_index_stats(info: dict) -> None:
    print(f"  Documents   {len(info['documents'])}")
    for d in info["documents"]:
        pages = d.get('pages', '?')
        print(f"    - {d.get('doc_id', '?')} ({pages} pages, {d.get('file', '?')})")
    print(f"  Chunks      {info['chunks']}")
    print(f"  Size        {info['size_mb']} MB" if info['exists'] else "  (no index)")
    print(f"  Build date  {info['build_date'] or 'never'}")
    print(f"  Schema v    {info['schema_v']}")
    print(f"  Products    {', '.join(info['products']) if info['products'] else '(none)'}")


# -- dependency install -----------------------------------------------

def _install_deps(mode: str) -> None:
    req = ROOT / f"requirements-{mode}.txt"
    if not req.exists():
        print(f"  Requirements file not found: {req}")
        return
    pip = [str(VENV_PYTHON), "-m", "pip", "install"]
    _run_cmd(pip + ["-r", str(req)], f"pip install {mode}")
    print(f"\n  {mode.capitalize()} dependencies: done")


# -- auto-setup (first launch) ----------------------------------------

def _auto_setup() -> bool:
    """Returns True on success, False on failure."""
    _print_header()
    print("\n  Checking environment...\n")

    ok = True
    ok &= _check_python()
    if not _check_pip():
        ok = False
    if not _check_venv():
        ok = False

    if not ok:
        print("\n  Environment check FAILED. Fix errors above and rerun.")
        return False

    print()
    ri, rr = _check_mode_deps("runtime")
    print(f"  runtime   {ri}/{rr}  {'[OK]' if ri >= rr else '[--]'}")
    if ri < rr:
        print("  Installing runtime dependencies...")
        _install_deps("runtime")

    info = _index_info()
    if not info["exists"]:
        chunks_file = ROOT / "docs" / "chunks" / "chunks.jsonl"
        if chunks_file.exists():
            print("\n  No index found. Building from chunks...")
            r = _run_cmd([str(VENV_PYTHON), "-m", "scripts.build_index"], "build_index")
            if r != 0:
                print("  ERROR: index build failed. Try Advanced -> Run full pipeline")
                return False
        else:
            print("\n  No index or chunks found. Run full pipeline from Advanced menu.")
            print("  Skipping index build.")

    _save_runtime_state({"runtime_ok": True})

    print(f"\n  {'=' * 48}")
    print("   All good! sybase-docs-mcp is ready to use.")
    print("   Connect in Cursor: see SETUP.md for mcp.json config.")
    print(f"  {'=' * 48}")
    return True


# -- menu helpers -----------------------------------------------------

# Map Cyrillic to Latin by physical key position (Russian ЙЦУКЕН → US)
_CYR2LAT = str.maketrans(
    "\u0451\u0439\u0446\u0443\u043a\u0435\u043d\u0433\u0448\u0449\u0437\u0445\u044a"
    "\u0444\u044b\u0432\u0430\u043f\u0440\u043e\u043b\u0434\u0436\u044d"
    "\u044f\u0447\u0441\u043c\u0438\u0442\u044c\u0431\u044e\u002e",
    "`qwertyuiop[]asdfghjkl;'zxcvbnm,./",
)


def _norm_key(ch: str) -> str:
    return ch.lower().strip().translate(_CYR2LAT)


def _wait_key() -> str:
    """Read a single keypress on Windows (any key)."""
    import msvcrt
    return msvcrt.getwch().lower().strip()


def _getch_key(prompt: str, valid_keys: tuple[str, ...]) -> str:
    """Read a single keypress from a set of valid keys (no Enter, no timeout)."""
    import msvcrt
    print(prompt, end="", flush=True)
    while True:
        ch = _norm_key(msvcrt.getwch())
        print(f"\r{prompt} -> {ch}  ", flush=True)
        if ch in valid_keys:
            return ch


def _input_with_timeout(prompt: str, timeout: int = 10, default: str = "0") -> str:
    """Countdown input with Cyrillic-tolerant key matching."""
    import msvcrt
    print(prompt, end="", flush=True)
    for remaining in range(timeout, -1, -1):
        print(f"\r{prompt} ({remaining}s) -> ", end="", flush=True)
        if msvcrt.kbhit():
            ch = _norm_key(msvcrt.getwch())
            print(f"\r{prompt} ({remaining}s) -> {ch}  ", flush=True)
            if ch in ("0", "a"):
                return ch
            # invalid key, keep waiting
        time.sleep(1)
    print(f"\r{prompt} (0s) -> {default}  ", flush=True)
    return default


# -- main menu --------------------------------------------------------

def main_menu() -> None:
    _print_header()
    print()
    print("  [0] Exit (default, 10s)")
    print("  [A] Advanced settings")
    print()

    choice = _input_with_timeout("  Select", timeout=10, default="0")

    if choice == "a":
        advanced_menu()
    else:
        print("\n  Bye!\n")
        sys.exit(0)


# -- advanced menu ----------------------------------------------------

def advanced_menu() -> None:
    while True:
        _print_header()
        print()

        info = _index_info()
        print("  -- Index --")
        _print_index_stats(info)
        print()

        ri, rr = _check_mode_deps("runtime")
        bi, br = _check_mode_deps("build")
        di, dr = _check_mode_deps("dev")
        print("  -- Dependencies --")
        print(f"    Runtime   {ri}/{rr}  {'[OK]' if ri >= rr else '[--]'}")
        print(f"    Build     {bi}/{br}  {'[OK]' if bi >= br else '[--]'}")
        print(f"    Dev       {di}/{dr}  {'[OK]' if di >= dr else '[--]'}")
        print()

        print("  -- Actions --")
        print("  [1] Index statistics          (detailed report)")
        print("  [2] Run full pipeline         (convert PDFs, build index)")
        print("  [3] Install build deps        (docling + pymupdf)")
        print("  [4] Install dev deps          (pytest + ruff)")
        print("  [5] Quick test: sqlug.pdf     (convert + index + eval)")
        print("  [6] Eval only                (quality on current index)")
        print("  [7] Test MCP server           (ping server tools)")
        print("  [8] Lint + tests             (ruff check + pytest)")
        print("  [9] Clear storage           (delete export/chunks/index)")
        print("  [H] Health check            (index, patterns, server, manifest)")
        print("  [P] Prune build deps        (remove docling/torch, keep runtime)")
        print("  [C] Build code patterns     (extract from documentation code blocks)")
        print()
        print("  [0] Back to main menu")
        print()

        choice = _getch_key(
            "  Select",
            ("0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "h", "p", "c"),
        )

        if choice == "0":
            return
        if choice == "1":
            _index_statistics()
        elif choice == "2":
            _run_pipeline()
        elif choice == "3":
            _install_deps("build")
        elif choice == "4":
            _install_deps("dev")
        elif choice == "5":
            _quick_test()
        elif choice == "6":
            _eval_only()
        elif choice == "7":
            _test_mcp_server()
        elif choice == "8":
            _lint_and_test()
        elif choice == "9":
            _clear_storage()
        elif choice == "h":
            _health_check()
        elif choice == "p":
            _prune_venv()
        elif choice == "c":
            _build_code_patterns()
        else:
            print("  Invalid choice")

        print("\n  Press any key to continue...")
        _wait_key()


# -- action implementations -------------------------------------------

def _index_statistics() -> None:
    info = _index_info()
    _print_header()
    print("\n  -- Index Statistics --\n")
    _print_index_stats(info)
    print()

    if not info["exists"]:
        print("  (no index)")
        return

    # chunk type breakdown
    chunks_file = ROOT / "docs" / "chunks" / "chunks.jsonl"
    if chunks_file.exists():
        types: dict[str, int] = {}
        with open(chunks_file, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    c = json.loads(line)
                    bt = c.get("block_type", "?")
                    types[bt] = types.get(bt, 0) + 1
                except json.JSONDecodeError:
                    pass
        if types:
            print("  Chunks by type:")
            for t, cnt in sorted(types.items()):
                print(f"    {t:15s}  {cnt}")


def _run_pipeline() -> None:
    _print_header()
    print("\n  -- Full Pipeline --\n")
    python = str(VENV_PYTHON)
    _run_cmd([python, "-m", "scripts.build_all"], "build_all")
    print("\n  Pipeline finished.")


def _quick_test() -> None:
    _print_header()
    print("\n  -- Quick Test: sqlug.pdf --\n")

    pdf = ROOT / "source" / "pdf" / "ase15.5" / "sqlug.pdf"
    if not pdf.exists():
        print(f"  Test PDF not found: {pdf}")
        return

    python = str(VENV_PYTHON)
    baseline = ROOT / "validation" / "eval_report_baseline_ase15.5.json"
    cmd = [python, "-m", "scripts.build_all",
           "--pdf", str(pdf),
           "--run-eval",
           "--tolerance-percent", "5",
           ]
    _run_cmd(cmd, "build_all --pdf sqlug.pdf --run-eval")
    msg = " (baseline present)" if baseline.exists() else " (no baseline yet)"
    print(f"\n  Quick test finished{msg}.")


def _eval_only() -> None:
    _print_header()
    print("\n  -- Eval Only --\n")
    python = str(VENV_PYTHON)
    for product in ("ase15.5", "pb12.5"):
        cases = ROOT / "validation" / f"eval_cases_{product}.json"
        if not cases.exists():
            print(f"  Skip {product}: {cases.name} not found")
            continue
        baseline = ROOT / "validation" / f"eval_report_baseline_{product}.json"
        cmd = [python, "-m", "scripts.eval_retrieval", "--product", product]
        if baseline.exists():
            cmd += ["--baseline-report", str(baseline), "--tolerance-percent", "5"]
        _run_cmd(cmd, f"eval_retrieval ({product})")
    print("\n  Eval finished.")


def _test_mcp_server() -> None:
    _print_header()
    print("\n  -- Test MCP Server --\n")
    python = str(VENV_PYTHON)

    r = subprocess.run(
        [python, "-c", """
import sys; sys.path.insert(0, '.')
from sybase_mcp.server import mcp
# call each tool to verify it's registered
errors = []
# Try calling list_products (doesn't need an index)
try:
    mcp.call_tool("list_products_tool", {})
except Exception as exc:
    errors.append(f"list_products_tool: {exc}")
print("tools_ok" if not errors else "\\n".join(errors))
"""],
        capture_output=True, text=True, timeout=30, cwd=str(ROOT),
    )
    out = r.stdout.strip()
    err = r.stderr.strip()
    if err:
        print(f"  stderr: {err[:400]}")
    if "tools_ok" in out:
        print("  Server tools OK")
    else:
        print(f"  Server tools FAILED: {out[:400]}")


def _lint_and_test() -> None:
    _print_header()
    print("\n  -- Lint + Tests --\n")
    python = str(VENV_PYTHON)

    r1 = _run_cmd([python, "-m", "ruff", "check", "."], "ruff check")
    if r1 != 0:
        print("\n  Lint FAILED (see above)")
    else:
        print("\n  Lint passed")

    r2 = _run_cmd([python, "-m", "pytest", "tests/", "-v", "--no-header"], "pytest")
    if r2 != 0:
        print("\n  Tests FAILED (see above)")
    else:
        print("\n  Tests passed")


def _health_check() -> None:
    _print_header()
    print("\n  -- Health Check --\n")
    python = str(VENV_PYTHON)
    _run_cmd([python, "-m", "scripts.health_check"], "health_check")
    print("\n  Health check finished.")


def _clear_storage() -> None:
    _print_header()
    print("\n  -- Clear Storage --\n")
    print("  This will delete:")
    print("    - docs/export/")
    print("    - docs/chunks/")
    print("    - index/docs.db")
    print("    - manifest.json")
    print("    - docs/sql_patterns_*.json")
    print("    - docs/ps_patterns_*.json")
    print()

    import msvcrt
    print("  Delete all? [y/N] ", end="", flush=True)
    ch = msvcrt.getwch()
    print(ch)
    if ch.lower() != "y":
        print("  Canceled.")
        return

    items = [
        (ROOT / "docs" / "export", "dir"),
        (ROOT / "docs" / "chunks", "dir"),
        (ROOT / "index" / "docs.db", "file"),
        (ROOT / "manifest.json", "file"),
    ]
    # Delete all product-specific pattern files
    for f in (ROOT / "docs").glob("sql_patterns_*.json"):
        items.append((f, "file"))
    for f in (ROOT / "docs").glob("ps_patterns_*.json"):
        items.append((f, "file"))
    for path, kind in items:
        if not path.exists():
            continue
        try:
            if kind == "dir":
                import shutil
                shutil.rmtree(path)
            else:
                path.unlink()
            print(f"  Deleted: {path.relative_to(ROOT)}")
        except Exception as e:
            print(f"  ERROR deleting {path.relative_to(ROOT)}: {e}")
    print("\n  Storage cleared.")


def _prune_venv() -> None:
    _print_header()
    print("\n  -- Prune Build Dependencies --\n")

    if not VENV_PYTHON.exists():
        print("  No venv found. Nothing to prune.")
        return

    python = str(VENV_PYTHON)
    r = _run_cmd([python, "-m", "scripts.prune_venv"], "prune_venv")
    if r != 0:
        print("\n  Prune FAILED (see above)")
    else:
        print("\n  Build-only deps removed. Runtime should still work.")
        print("  To reinstall build deps: [3] Install build deps")


def _build_code_patterns() -> None:
    _print_header()
    print("\n  -- Build Code Patterns --\n")
    python = str(VENV_PYTHON)

    # Determine available products from source/pdf/ subdirs
    pdf_dir = ROOT / "source" / "pdf"
    products = sorted(d.name for d in pdf_dir.iterdir() if d.is_dir()) if pdf_dir.exists() else []
    if not products:
        products = ["ase15.5"]

    for product in products:
        _run_cmd(
            [python, "-m", "scripts.build_code_patterns", product],
            f"build_code_patterns (product={product})",
        )

    print(f"\n  Code patterns built for: {', '.join(products)}")


# -- entry ------------------------------------------------------------

def main() -> None:
    state = _load_runtime_state()
    if not state.get("runtime_ok"):
        # Migrate from the legacy manifest flag if present (one-time).
        if _load_manifest().get("runtime_ok"):
            _save_runtime_state({"runtime_ok": True})
        else:
            ok = _auto_setup()
            if not ok:
                print("\n  Press any key to exit...")
                _wait_key()
                sys.exit(1)
    main_menu()


if __name__ == "__main__":
    main()
