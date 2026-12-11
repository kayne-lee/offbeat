"""Safe online SQLite backups and snapshot rotation (stdlib only).

Uses SQLite's online backup API (`sqlite3.Connection.backup`) so snapshots are consistent even while
`offbeat web` or another reader is open against a WAL-mode database. Snapshots are written to a
mode-0600 temporary sibling file, integrity-checked with `PRAGMA quick_check`, and atomically moved
into place.
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

DEFAULT_KEEP = 7
DEFAULT_PREFIX = "offbeat"


class BackupError(RuntimeError):
    """Raised when a backup cannot be created or verified."""


@dataclass(frozen=True)
class BackupResult:
    path: Path
    size_bytes: int
    kept: int
    pruned: tuple[Path, ...]
    created_at: str
    integrity_ok: bool

    def to_dict(self) -> dict:
        return {
            "path": str(self.path),
            "size_bytes": self.size_bytes,
            "kept": self.kept,
            "pruned": [str(p) for p in self.pruned],
            "created_at": self.created_at,
            "integrity_ok": self.integrity_ok,
        }


def _snapshot_regex(prefix: str) -> re.Pattern[str]:
    return re.compile(rf"^{re.escape(prefix)}-(\d{{8}}-\d{{6}})(?:-(\d+))?\.db$")


def _parse_snapshot_key(path: Path, pattern: re.Pattern[str]) -> tuple[str, int] | None:
    if path.name.startswith(".") or not path.is_file():
        return None
    m = pattern.match(path.name)
    if not m:
        return None
    return (m.group(1), int(m.group(2)) if m.group(2) is not None else 0)


def list_snapshots(out_dir: Path | str, *, prefix: str = DEFAULT_PREFIX) -> list[Path]:
    """Return existing snapshot files in `out_dir`, sorted newest-first."""
    directory = Path(out_dir).expanduser()
    if not directory.is_dir():
        return []
    pattern = _snapshot_regex(prefix)
    matched: list[tuple[tuple[str, int], Path]] = []
    for p in directory.iterdir():
        key = _parse_snapshot_key(p, pattern)
        if key is not None:
            matched.append((key, p))
    matched.sort(key=lambda item: item[0], reverse=True)
    return [p for _, p in matched]


def rotate_snapshots(
    out_dir: Path | str,
    *,
    keep: int,
    prefix: str = DEFAULT_PREFIX,
    exclude: set[Path] | None = None,
) -> list[Path]:
    """Keep the newest `keep` snapshots in `out_dir` and delete older ones."""
    if keep < 1:
        raise ValueError("keep must be >= 1")
    excluded = {p.resolve() for p in exclude} if exclude else set()
    snaps = [p for p in list_snapshots(out_dir, prefix=prefix) if p.resolve() not in excluded]
    to_remove = snaps[keep:]
    pruned: list[Path] = []
    for old in to_remove:
        try:
            old.unlink()
            pruned.append(old)
        except OSError as e:
            log.warning("Failed to prune old backup %s: %s", old.name, e)
    return pruned


def should_auto_backup(out_dir: Path | str, *, new_records: int, prefix: str = DEFAULT_PREFIX) -> bool:
    """True when a post-sync backup should run (new data arrived, or no snapshot exists yet)."""
    if new_records > 0:
        return True
    return len(list_snapshots(out_dir, prefix=prefix)) == 0


def _unique_snapshot_path(out_dir: Path, prefix: str, stamp: str) -> Path:
    candidate = out_dir / f"{prefix}-{stamp}.db"
    if not candidate.exists():
        return candidate
    idx = 1
    while True:
        candidate = out_dir / f"{prefix}-{stamp}-{idx}.db"
        if not candidate.exists():
            return candidate
        idx += 1


def _cleanup_temp(tmp_path: Path) -> None:
    for suffix in ("", "-wal", "-shm", "-journal"):
        p = Path(f"{tmp_path}{suffix}")
        try:
            if p.exists():
                p.unlink()
        except OSError:
            pass


def _create_private_file(path: Path) -> None:
    """Pre-create `path` with mode 0600 before SQLite writes health data into it."""
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    fd = os.open(str(path), flags, 0o600)
    os.close(fd)


def backup_database(
    db_path: Path | str,
    out_dir: Path | str,
    *,
    keep: int | None = DEFAULT_KEEP,
    prefix: str = DEFAULT_PREFIX,
    now: dt.datetime | None = None,
) -> BackupResult:
    """Create a consistent, integrity-verified SQLite snapshot in `out_dir`.

    Args:
        db_path: Path to the source Offbeat SQLite database.
        out_dir: Destination directory (created if missing).
        keep: Maximum number of snapshots to retain (None or 0 disables rotation).
        prefix: Filename prefix for snapshots (`<prefix>-YYYYMMDD-HHMMSS.db`).
        now: Optional timestamp override (primarily for tests).
    """
    if str(db_path) == ":memory:":
        raise BackupError("cannot back up an in-memory database")
    src = Path(db_path).expanduser()
    if not src.exists():
        raise BackupError(f"database does not exist: {src}")
    if not src.is_file():
        raise BackupError(f"database path is not a file: {src}")
    if keep is not None and keep < 0:
        raise ValueError("keep must be >= 0 (use 0 to keep all snapshots)")

    src_resolved = src.resolve()
    dest_dir = Path(out_dir).expanduser()
    dest_dir.mkdir(parents=True, exist_ok=True)

    ts = now or dt.datetime.now().astimezone()
    stamp = ts.strftime("%Y%m%d-%H%M%S")
    dest = _unique_snapshot_path(dest_dir, prefix, stamp)
    tmp = dest_dir / f".{dest.name}.tmp.{os.getpid()}"

    src_conn: sqlite3.Connection | None = None
    dst_conn: sqlite3.Connection | None = None
    integrity_ok = False
    try:
        _create_private_file(tmp)

        src_conn = sqlite3.connect(str(src_resolved), timeout=15.0)
        src_conn.execute("PRAGMA busy_timeout=15000")
        src_conn.execute("PRAGMA query_only=ON")

        dst_conn = sqlite3.connect(str(tmp), timeout=15.0)
        dst_conn.execute("PRAGMA busy_timeout=15000")

        src_conn.backup(dst_conn, pages=100, sleep=0.05)

        check = dst_conn.execute("PRAGMA quick_check").fetchone()
        integrity_ok = bool(check and check[0] == "ok")
        if not integrity_ok:
            detail = check[0] if check else "empty result"
            raise BackupError(f"backup integrity check failed: {detail}")

        dst_conn.close()
        dst_conn = None
        src_conn.close()
        src_conn = None

        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass

        os.replace(tmp, dest)
    except Exception as e:
        if dst_conn is not None:
            try:
                dst_conn.close()
            except Exception:
                pass
        if src_conn is not None:
            try:
                src_conn.close()
            except Exception:
                pass
        _cleanup_temp(tmp)
        if isinstance(e, BackupError):
            raise
        raise BackupError(f"backup failed: {e}") from e

    pruned: list[Path] = []
    if keep is not None and keep > 0:
        pruned = rotate_snapshots(dest_dir, keep=keep, prefix=prefix, exclude={src_resolved})

    kept_count = len([p for p in list_snapshots(dest_dir, prefix=prefix) if p.resolve() != src_resolved])
    size_bytes = dest.stat().st_size
    log.info("Created SQLite backup %s (%d bytes, kept=%d, pruned=%d)", dest.name, size_bytes, kept_count, len(pruned))
    return BackupResult(
        path=dest,
        size_bytes=size_bytes,
        kept=kept_count,
        pruned=tuple(pruned),
        created_at=ts.isoformat(timespec="seconds"),
        integrity_ok=integrity_ok,
    )
