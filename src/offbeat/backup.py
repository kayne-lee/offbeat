"""Safe online SQLite backups and snapshot rotation (stdlib only).

Uses SQLite's online backup API (`sqlite3.Connection.backup`) so snapshots are consistent even while
`offbeat web` or another reader is open against a WAL-mode database. Snapshots are written to a
temporary sibling file, integrity-checked with `PRAGMA quick_check`, restricted to mode 0600, and
atomically moved into place.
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
_SNAPSHOT_TS_RE = re.compile(r"-\d{8}-\d{6}(?:-\d+)?\.db$")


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


def _is_snapshot_file(path: Path, prefix: str) -> bool:
    name = path.name
    if not name.startswith(prefix + "-") or name.startswith("."):
        return False
    return bool(_SNAPSHOT_TS_RE.search(name)) and path.is_file()


def list_snapshots(out_dir: Path | str, *, prefix: str = DEFAULT_PREFIX) -> list[Path]:
    """Return existing snapshot files in `out_dir`, sorted newest-first."""
    directory = Path(out_dir).expanduser()
    if not directory.is_dir():
        return []
    snaps = [p for p in directory.iterdir() if _is_snapshot_file(p, prefix)]
    snaps.sort(key=lambda p: (p.name, p.stat().st_mtime), reverse=True)
    return snaps


def rotate_snapshots(out_dir: Path | str, *, keep: int, prefix: str = DEFAULT_PREFIX) -> list[Path]:
    """Keep the newest `keep` snapshots in `out_dir` and delete older ones."""
    if keep < 1:
        raise ValueError("keep must be >= 1")
    snaps = list_snapshots(out_dir, prefix=prefix)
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

    dest_dir = Path(out_dir).expanduser()
    dest_dir.mkdir(parents=True, exist_ok=True)

    # Guard against backing up directly on top of the source file's exact path
    ts = (now or dt.datetime.now().astimezone())
    stamp = ts.strftime("%Y%m%d-%H%M%S")
    dest = _unique_snapshot_path(dest_dir, prefix, stamp)
    tmp = dest_dir / f".{dest.name}.tmp.{os.getpid()}"

    src_conn: sqlite3.Connection | None = None
    dst_conn: sqlite3.Connection | None = None
    integrity_ok = False
    try:
        src_conn = sqlite3.connect(str(src), timeout=15.0)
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
            pass  # non-POSIX or filesystem without chmod support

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
        pruned = rotate_snapshots(dest_dir, keep=keep, prefix=prefix)

    kept_count = len(list_snapshots(dest_dir, prefix=prefix))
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
