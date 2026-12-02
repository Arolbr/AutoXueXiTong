"""统一日志：控制台（rich 彩色）+ 按天滚动文件。"""
from __future__ import annotations

import logging
import sys
from datetime import datetime
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

from rich.console import Console
from rich.logging import RichHandler

_console = Console(stderr=False, soft_wrap=True)
_initialized = False

LEVEL_COLORS = {
    "DEBUG": "dim",
    "INFO": "cyan",
    "SUCCESS": "green",
    "WARN": "yellow",
    "ERROR": "red",
}


def console() -> Console:
    return _console


def setup(log_dir: Path, level: str = "INFO", color: bool = True, keep_days: int = 14) -> logging.Logger:
    global _initialized
    root = logging.getLogger("superstar")
    if _initialized:
        return root

    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    root.handlers.clear()
    root.propagate = False

    if color:
        ch: logging.Handler = RichHandler(
            console=_console,
            rich_tracebacks=True,
            show_path=False,
            markup=False,
            log_time_format="%H:%M:%S",
        )
    else:
        ch = logging.StreamHandler(sys.stdout)
        ch.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))

    log_dir.mkdir(parents=True, exist_ok=True)
    fh = TimedRotatingFileHandler(
        log_dir / f"superstar-{datetime.now():%Y%m%d}.log",
        when="midnight",
        backupCount=max(1, keep_days),
        encoding="utf-8",
    )
    fh.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
    )

    root.addHandler(ch)
    root.addHandler(fh)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    _initialized = True
    return root


class _UiHandler(logging.Handler):
    """把日志推进仪表盘的日志区，而不是直接打到 stdout（否则会把分栏冲乱）。"""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            from . import ui

            ui.push_log(self.format(record))
        except Exception:  # noqa: BLE001
            pass


_saved_handlers: list[logging.Handler] = []


def use_dashboard() -> None:
    """并行仪表盘接管控制台输出。"""
    root = logging.getLogger("superstar")
    for h in list(root.handlers):
        if isinstance(h, TimedRotatingFileHandler):
            continue
        root.removeHandler(h)
        _saved_handlers.append(h)
    h = _UiHandler()
    h.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))
    root.addHandler(h)


def restore_console() -> None:
    root = logging.getLogger("superstar")
    for h in list(root.handlers):
        if isinstance(h, _UiHandler):
            root.removeHandler(h)
    for h in _saved_handlers:
        root.addHandler(h)
    _saved_handlers.clear()


def get(name: str) -> logging.Logger:
    return logging.getLogger(f"superstar.{name}")
