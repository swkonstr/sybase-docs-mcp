"""Log tee: duplicate stdout to a log file."""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from typing import Self

LOGS_DIR = Path(__file__).resolve().parent.parent / "validation" / "logs"


class _Tee:
    """Duplicate writes to both stdout and a log file."""

    def __init__(self, label: str = "") -> None:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        suffix = f"_{label}" if label else ""
        self._log_path = LOGS_DIR / f"build{suffix}_{ts}.log"
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        self._file = self._log_path.open("w", encoding="utf-8")
        self._stdout = sys.stdout

    def write(self, text: str) -> None:
        self._stdout.write(text)
        self._file.write(text)
        self._file.flush()

    def flush(self) -> None:
        self._stdout.flush()
        self._file.flush()

    @property
    def log_path(self) -> Path:
        return self._log_path

    def close(self) -> None:
        self._file.close()

    def __enter__(self) -> Self:
        sys.stdout = self
        return self

    def __exit__(self, *args: object) -> None:
        self.close()
        sys.stdout = self._stdout
