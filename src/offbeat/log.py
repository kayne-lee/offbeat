"""Structured, privacy-safe operational logging for Offbeat (stdlib only).

Privacy rule: never log health data (heart rate, R-R intervals, sleep times, HRV, recovery, journal entries,
or raw frame payloads). Log only operational events: BLE scan/connect/notify/disconnect, sync chunk/record
counts and timing, web job lifecycle, HTTP status codes, and errors.
"""
from __future__ import annotations

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .store import DEFAULT_DB

LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
LOG_DATEFMT = "%Y-%m-%d %H:%M:%S"
MAX_BYTES = 2 * 1024 * 1024
BACKUP_COUNT = 3

_LEVEL_NAMES = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "WARN": logging.WARNING,
    "ERROR": logging.ERROR,
    "CRITICAL": logging.CRITICAL,
}


def _parse_level(value: str | None) -> int | None:
    if not value:
        return None
    return _LEVEL_NAMES.get(value.strip().upper())


def resolve_log_path(log_file: str | Path | None = None, db_path: str | Path | None = None) -> Path | None:
    """Determine where to write rotating operational logs, or None if file logging is disabled."""
    raw = str(log_file) if log_file is not None else os.environ.get("OFFBEAT_LOG")
    if raw is not None:
        cleaned = raw.strip()
        if cleaned.lower() in ("", "none", "off", "0", "false"):
            return None
        return Path(cleaned).expanduser()
    if db_path is not None and str(db_path) != ":memory:":
        return Path(db_path).expanduser().parent / "offbeat.log"
    return DEFAULT_DB.parent / "offbeat.log"


def configure_logging(
    verbosity: int = 0,
    log_file: str | Path | None = None,
    db_path: str | Path | None = None,
) -> Path | None:
    """Configure the 'offbeat' logger with a rotating file handler and optional stderr output.

    - Never writes to stdout (preserves `--json` and `mcp` stdio streams).
    - Safe if the log directory is read-only or unavailable: degrades without failing the command.
    """
    logger = logging.getLogger("offbeat")
    for h in list(logger.handlers):
        logger.removeHandler(h)
        try:
            h.close()
        except Exception:
            pass

    env_level = _parse_level(os.environ.get("OFFBEAT_LOG_LEVEL"))
    if verbosity >= 2:
        cli_level: int | None = logging.DEBUG
    elif verbosity == 1:
        cli_level = logging.INFO
    else:
        cli_level = None

    if cli_level is not None and env_level is not None:
        stderr_level: int | None = min(cli_level, env_level)
    else:
        stderr_level = cli_level if cli_level is not None else env_level

    file_level = min(logging.INFO, stderr_level) if stderr_level is not None else logging.INFO
    if env_level is not None and cli_level is None:
        file_level = env_level

    formatter = logging.Formatter(LOG_FORMAT, datefmt=LOG_DATEFMT)
    active_file: Path | None = None

    target = resolve_log_path(log_file=log_file, db_path=db_path)
    if target is not None:
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            fh = RotatingFileHandler(target, maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT, encoding="utf-8")
            fh.setLevel(file_level)
            fh.setFormatter(formatter)
            logger.addHandler(fh)
            active_file = target
        except OSError:
            active_file = None

    if stderr_level is not None:
        sh = logging.StreamHandler(sys.stderr)
        sh.setLevel(stderr_level)
        sh.setFormatter(formatter)
        logger.addHandler(sh)

    if not logger.handlers:
        logger.addHandler(logging.NullHandler())

    min_level = min(
        [h.level for h in logger.handlers if h.level != logging.NOTSET] or [logging.INFO]
    )
    logger.setLevel(min_level)
    logger.propagate = False
    return active_file
