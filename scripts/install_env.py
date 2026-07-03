"""Bootstrap project environment and install missing dependencies."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_VENV_DIR = ROOT / "venv"
MIN_PYTHON = (3, 11)

REQ_FILE_BY_MODE = {
    "runtime": ROOT / "requirements-runtime.txt",
    "build": ROOT / "requirements-build.txt",
    "dev": ROOT / "requirements-dev.txt",
}


def _run(cmd: list[str], cwd: Path | None = None) -> None:
    print(f"> {' '.join(cmd)}")
    subprocess.run(cmd, cwd=str(cwd or ROOT), check=True)


def _get_venv_python(venv_dir: Path) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def _create_venv_if_missing(venv_dir: Path) -> None:
    py = _get_venv_python(venv_dir)
    if py.exists():
        print(f"Venv exists: {venv_dir}")
        return
    print(f"Create venv: {venv_dir}")
    venv.EnvBuilder(with_pip=True).create(str(venv_dir))


def _normalize_package_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _load_installed_versions(venv_python: Path) -> dict[str, str]:
    code = (
        "import json, importlib.metadata as m;"
        "print(json.dumps({dist.metadata['Name']: dist.version for dist in m.distributions()}))"
    )
    out = subprocess.check_output(
        [str(venv_python), "-c", code],
        cwd=str(ROOT),
        text=True,
    )
    raw = json.loads(out)
    return {_normalize_package_name(name): version for name, version in raw.items()}


def _parse_requirements(req_file: Path, seen: set[Path] | None = None) -> list[str]:
    if seen is None:
        seen = set()
    req_file = req_file.resolve()
    if req_file in seen:
        return []
    seen.add(req_file)

    requirements: list[str] = []
    for line in req_file.read_text(encoding="utf-8").splitlines():
        item = line.strip()
        if not item or item.startswith("#"):
            continue
        if item.startswith("-r "):
            nested = (req_file.parent / item[3:].strip()).resolve()
            requirements.extend(_parse_requirements(nested, seen))
            continue
        requirements.append(item)
    return requirements


def _parse_requirement(requirement: str) -> tuple[str, str | None, str | None]:
    if requirement.startswith("-e "):
        return requirement[3:].strip(), "editable", None
    match = re.match(r"^([A-Za-z0-9_.-]+)\s*([<>=!~]{1,2})?\s*(.*)$", requirement)
    if not match:
        return requirement, None, None
    name = match.group(1)
    op = match.group(2)
    version = match.group(3).strip() or None
    return name, op, version


def _version_tuple(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", version))


def _satisfies(installed: str, op: str | None, expected: str | None) -> bool:
    if not op or not expected:
        return True
    a = _version_tuple(installed)
    b = _version_tuple(expected)
    if op == "==":
        return a == b
    if op == ">=":
        return a >= b
    if op == "<=":
        return a <= b
    if op == ">":
        return a > b
    if op == "<":
        return a < b
    return True


def _missing_requirements(req_file: Path, installed: dict[str, str]) -> list[str]:
    missing: list[str] = []
    for req in _parse_requirements(req_file):
        name, op, expected = _parse_requirement(req)
        if op == "editable":
            package_name = "sybase-docs-mcp"
            if package_name not in installed:
                missing.append(req)
            continue
        pkg = _normalize_package_name(name)
        current = installed.get(pkg)
        if current is None:
            missing.append(req)
            continue
        if not _satisfies(current, op, expected):
            missing.append(req)
    return missing


def _install_requirements(
    venv_python: Path,
    req_file: Path,
    missing: list[str],
    upgrade: bool,
) -> None:
    if not missing and not upgrade:
        print(f"Dependencies already satisfied: {req_file.name}")
        return
    print(f"Install dependencies from {req_file.name}")
    cmd = [str(venv_python), "-m", "pip", "install", "-r", str(req_file)]
    if upgrade:
        cmd.append("--upgrade")
    _run(cmd)


def _check_python_version() -> None:
    if sys.version_info < MIN_PYTHON:
        required = ".".join(str(p) for p in MIN_PYTHON)
        current = ".".join(str(p) for p in sys.version_info[:3])
        print(f"Python {required}+ required, current: {current}")
        raise SystemExit(1)


def _run_pipeline(venv_python: Path, force: bool) -> None:
    cmd = [str(venv_python), "-m", "scripts.build_all"]
    if force:
        cmd.append("--force")
    _run(cmd)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["runtime", "build", "dev"], default="runtime")
    parser.add_argument("--venv-dir", type=Path, default=DEFAULT_VENV_DIR)
    parser.add_argument("--upgrade", action="store_true")
    parser.add_argument("--run-pipeline", action="store_true")
    parser.add_argument("--force-export", action="store_true")
    args = parser.parse_args()

    _check_python_version()
    _create_venv_if_missing(args.venv_dir)
    venv_python = _get_venv_python(args.venv_dir)

    _run([str(venv_python), "-m", "pip", "install", "--upgrade", "pip", "setuptools", "wheel"])

    req_file = REQ_FILE_BY_MODE[args.mode]
    installed = _load_installed_versions(venv_python)
    missing = _missing_requirements(req_file, installed)
    if missing:
        print("Missing or outdated packages:")
        for item in missing:
            print(f"  - {item}")
    _install_requirements(venv_python, req_file, missing, upgrade=args.upgrade)

    if args.run_pipeline:
        _run_pipeline(venv_python, force=args.force_export)

    print("Environment is ready.")
    print(f"Use interpreter: {venv_python}")


if __name__ == "__main__":
    main()
