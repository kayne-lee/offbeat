"""macOS launchd background auto-sync, lock-file safety, and log rotation (stdlib only).

Manages:
- `~/Library/LaunchAgents/com.offbeat.sync.plist` (periodic + post-wake `offbeat sync`)
- Optional `~/Library/LaunchAgents/com.offbeat.web.plist` (persistent local `offbeat web --no-open`)
- Advisory `fcntl.flock` sync lock so overlapping runs never collide on Bluetooth or SQLite
- Copy-and-truncate log rotation safe for open `launchd` stdout/stderr file descriptors
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import plistlib
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX
    fcntl = None  # type: ignore[assignment]

from .backup import DEFAULT_KEEP
from .store import DEFAULT_DB

log = logging.getLogger(__name__)

SYNC_LABEL = "com.offbeat.sync"
WEB_LABEL = "com.offbeat.web"
DEFAULT_LAUNCH_AGENTS_DIR = Path.home() / "Library" / "LaunchAgents"
DEFAULT_LOG_DIR = Path.home() / "Library" / "Logs" / "offbeat"
DEFAULT_INTERVAL_MINUTES = 60
DEFAULT_MAX_MINUTES = 10
DEFAULT_WEB_PORT = 8765
DEFAULT_WEB_HOST = "127.0.0.1"
DEFAULT_LOG_MAX_BYTES = 2 * 1024 * 1024
DEFAULT_LOG_BACKUPS = 3


class ScheduleError(RuntimeError):
    """Raised when schedule installation, status, or removal fails."""


class SyncLockedError(RuntimeError):
    """Raised when another `offbeat sync` process already holds the sync lock."""

    def __init__(self, lock_path: Path, holder_pid: int | None = None) -> None:
        self.lock_path = lock_path
        self.holder_pid = holder_pid
        who = f" (pid {holder_pid})" if holder_pid is not None else ""
        super().__init__(f"another sync is already running{who} (lock: {lock_path})")


def lock_path_for_db(db_path: Path | str) -> Path:
    """Return the advisory lock file path scoped to `db_path`."""
    if str(db_path) == ":memory:":
        return Path.cwd() / ".offbeat-memory.sync.lock"
    resolved = Path(db_path).expanduser()
    return resolved.parent / f".{resolved.name}.sync.lock"


def _parse_lock_pid(path: Path) -> int | None:
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not raw:
        return None
    try:
        data = json.loads(raw)
        if isinstance(data, dict) and isinstance(data.get("pid"), int):
            return data["pid"]
    except ValueError:
        pass
    try:
        return int(raw.splitlines()[0].strip())
    except ValueError:
        return None


class SyncLock:
    """Non-blocking advisory file lock preventing concurrent sync runs against the same DB."""

    def __init__(self, db_path: Path | str) -> None:
        self.path = lock_path_for_db(db_path)
        self._fd: int | None = None

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(self.path), os.O_CREAT | os.O_RDWR, 0o600)
        if fcntl is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                os.close(fd)
                raise SyncLockedError(self.path, _parse_lock_pid(self.path))
            except BaseException:
                os.close(fd)
                raise
        self._fd = fd
        payload = json.dumps({
            "pid": os.getpid(),
            "started_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        }).encode("utf-8")
        try:
            os.ftruncate(fd, 0)
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, payload)
        except OSError:
            pass

    def release(self) -> None:
        if self._fd is None:
            return
        fd = self._fd
        self._fd = None
        try:
            os.ftruncate(fd, 0)
        except OSError:
            pass
        if fcntl is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        try:
            os.close(fd)
        except OSError:
            pass

    def __enter__(self) -> "SyncLock":
        self.acquire()
        return self

    def __exit__(self, *exc) -> None:
        self.release()


def read_lock_status(db_path: Path | str) -> dict:
    """Check whether a sync lock is currently held for `db_path`."""
    path = lock_path_for_db(db_path)
    if not path.exists():
        return {"locked": False, "pid": None, "path": str(path)}
    if fcntl is None:
        return {"locked": False, "pid": _parse_lock_pid(path), "path": str(path)}
    try:
        fd = os.open(str(path), os.O_RDONLY)
    except OSError:
        return {"locked": False, "pid": None, "path": str(path)}
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"locked": True, "pid": _parse_lock_pid(path), "path": str(path)}
        else:
            fcntl.flock(fd, fcntl.LOCK_UN)
            return {"locked": False, "pid": None, "path": str(path)}
    finally:
        os.close(fd)


def rotate_log_file(
    path: Path | str,
    *,
    max_bytes: int = DEFAULT_LOG_MAX_BYTES,
    backup_count: int = DEFAULT_LOG_BACKUPS,
) -> bool:
    """Copy-and-truncate `path` into `.1`..`.<backup_count>` when it exceeds `max_bytes`.

    Uses copy+truncate (rather than renaming `path`) so any open `O_APPEND` file descriptor held by
    `launchd` for StandardOutPath/StandardErrorPath keeps writing to `path` instead of `.1`.
    Returns True if rotation occurred. Safe if the file does not exist or cannot be rotated.
    """
    target = Path(path).expanduser()
    if max_bytes <= 0 or backup_count < 1:
        return False
    try:
        if not target.is_file() or target.stat().st_size < max_bytes:
            return False
        for idx in range(backup_count, 1, -1):
            src = Path(f"{target}.{idx - 1}")
            dst = Path(f"{target}.{idx}")
            if src.exists():
                if idx == backup_count and dst.exists():
                    dst.unlink()
                os.replace(src, dst)
        first_backup = Path(f"{target}.1")
        shutil.copy2(target, first_backup)
        try:
            os.chmod(first_backup, 0o600)
        except OSError:
            pass
        os.truncate(target, 0)
        return True
    except OSError as e:
        log.warning("Log rotation failed for %s: %s", target, e)
        return False


def _build_env_path(executable: str) -> str:
    exe_path = Path(executable)
    parts = [
        str(exe_path.parent),
        str(exe_path.resolve().parent),
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
    ]
    seen: set[str] = set()
    ordered: list[str] = []
    for p in parts:
        if p and p not in seen:
            seen.add(p)
            ordered.append(p)
    return ":".join(ordered)


def _fmt_number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


def _resolve_abs_path(value: Path | str, *, name: str) -> str:
    if str(value) == ":memory:":
        raise ValueError(f"{name} cannot be ':memory:' for a scheduled agent")
    return str(Path(value).expanduser().resolve())


def build_sync_plist(
    *,
    db_path: Path | str = DEFAULT_DB,
    interval_minutes: int = DEFAULT_INTERVAL_MINUTES,
    max_minutes: float = DEFAULT_MAX_MINUTES,
    log_dir: Path | str = DEFAULT_LOG_DIR,
    backup_dir: Path | str | None = None,
    backup_keep: int = DEFAULT_KEEP,
    executable: str | None = None,
) -> dict:
    """Construct the macOS launchd plist dictionary for `com.offbeat.sync`."""
    if interval_minutes < 1:
        raise ValueError("interval_minutes must be >= 1")
    if max_minutes <= 0:
        raise ValueError("max_minutes must be > 0")
    if backup_keep < 0:
        raise ValueError("backup_keep must be >= 0")

    exe = executable or sys.executable
    resolved_db = _resolve_abs_path(db_path, name="db_path")
    resolved_log_dir = Path(_resolve_abs_path(log_dir, name="log_dir"))
    log_path = str(resolved_log_dir / "sync.log")

    args = [
        exe, "-m", "offbeat.cli",
        "--db", resolved_db,
        "sync",
        "--max-minutes", _fmt_number(max_minutes),
        "--skip-if-locked",
        "--rotate-log", log_path,
    ]
    if backup_dir is not None:
        resolved_backup = _resolve_abs_path(backup_dir, name="backup_dir")
        args.extend(["--backup-dir", resolved_backup, "--backup-keep", str(backup_keep)])

    return {
        "Label": SYNC_LABEL,
        "ProgramArguments": args,
        "StartInterval": int(interval_minutes) * 60,
        "RunAtLoad": True,
        "ProcessType": "Background",
        "LowPriorityIO": True,
        "StandardOutPath": log_path,
        "StandardErrorPath": log_path,
        "EnvironmentVariables": {
            "PATH": _build_env_path(exe),
            "PYTHONUNBUFFERED": "1",
        },
    }


def build_web_plist(
    *,
    db_path: Path | str = DEFAULT_DB,
    host: str = DEFAULT_WEB_HOST,
    port: int = DEFAULT_WEB_PORT,
    log_dir: Path | str = DEFAULT_LOG_DIR,
    executable: str | None = None,
) -> dict:
    """Construct the macOS launchd plist dictionary for optional `com.offbeat.web`."""
    if not (1 <= port <= 65535):
        raise ValueError("port must be between 1 and 65535")

    exe = executable or sys.executable
    resolved_db = _resolve_abs_path(db_path, name="db_path")
    resolved_log_dir = Path(_resolve_abs_path(log_dir, name="log_dir"))
    log_path = str(resolved_log_dir / "web.log")

    return {
        "Label": WEB_LABEL,
        "ProgramArguments": [
            exe, "-m", "offbeat.cli",
            "--db", resolved_db,
            "web",
            "--no-open",
            "--host", host,
            "--port", str(port),
            "--rotate-log", log_path,
        ],
        "RunAtLoad": True,
        "KeepAlive": True,
        "ProcessType": "Background",
        "StandardOutPath": log_path,
        "StandardErrorPath": log_path,
        "EnvironmentVariables": {
            "PATH": _build_env_path(exe),
            "PYTHONUNBUFFERED": "1",
        },
    }


def render_plist(plist: dict) -> bytes:
    """Serialize a plist dict to standard XML plist bytes."""
    return plistlib.dumps(plist, fmt=plistlib.FMT_XML, sort_keys=True)


def _write_plist_atomic(path: Path, plist: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.tmp.{os.getpid()}"
    try:
        tmp.write_bytes(render_plist(plist))
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def _domain_target(uid: int | None = None) -> str:
    resolved_uid = os.getuid() if uid is None else uid
    return f"gui/{resolved_uid}"


def _run_launchctl(
    args: list[str],
    *,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> subprocess.CompletedProcess:
    return runner(["launchctl", *args], capture_output=True, text=True, timeout=15)


def _parse_launchctl_print(output: str) -> dict:
    pid_match = re.search(r"^\s*pid\s*=\s*(\d+)", output, re.MULTILINE)
    exit_match = re.search(r"^\s*last exit code\s*=\s*(-?\d+)", output, re.MULTILINE)
    state_match = re.search(r"^\s*state\s*=\s*(\S+)", output, re.MULTILINE)
    return {
        "loaded": True,
        "state": state_match.group(1) if state_match else None,
        "pid": int(pid_match.group(1)) if pid_match else None,
        "last_exit_code": int(exit_match.group(1)) if exit_match else None,
    }


def _extract_arg_value(argv: list[str], flag: str) -> str | None:
    try:
        idx = argv.index(flag)
    except ValueError:
        return None
    return argv[idx + 1] if idx + 1 < len(argv) else None


def _summarize_plist(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = plistlib.loads(path.read_bytes())
        argv = list(data.get("ProgramArguments") or [])
        interval_s = data.get("StartInterval")
        info: dict = {
            "label": data.get("Label"),
            "plist_path": str(path),
            "db_path": _extract_arg_value(argv, "--db"),
            "log_path": data.get("StandardOutPath"),
            "run_at_load": bool(data.get("RunAtLoad")),
        }
        if interval_s is not None:
            info["interval_minutes"] = round(interval_s / 60, 2) if interval_s % 60 else interval_s // 60
        max_min = _extract_arg_value(argv, "--max-minutes")
        if max_min is not None:
            info["max_minutes"] = float(max_min) if "." in max_min else int(max_min)
        backup_dir = _extract_arg_value(argv, "--backup-dir")
        if backup_dir is not None:
            info["backup_dir"] = backup_dir
            keep = _extract_arg_value(argv, "--backup-keep")
            info["backup_keep"] = int(keep) if keep is not None else DEFAULT_KEEP
        port = _extract_arg_value(argv, "--port")
        if port is not None:
            info["port"] = int(port)
        return info
    except Exception as e:
        return {"plist_path": str(path), "parse_error": str(e)}


def install_schedule(
    *,
    db_path: Path | str = DEFAULT_DB,
    interval_minutes: int = DEFAULT_INTERVAL_MINUTES,
    max_minutes: float = DEFAULT_MAX_MINUTES,
    with_web: bool = False,
    web_host: str = DEFAULT_WEB_HOST,
    web_port: int = DEFAULT_WEB_PORT,
    backup_dir: Path | str | None = None,
    backup_keep: int = DEFAULT_KEEP,
    launch_agents_dir: Path | str = DEFAULT_LAUNCH_AGENTS_DIR,
    log_dir: Path | str = DEFAULT_LOG_DIR,
    executable: str | None = None,
    load: bool = True,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    platform: str = sys.platform,
    uid: int | None = None,
) -> dict:
    """Write and optionally load the Offbeat launchd agent plist(s)."""
    if load and platform != "darwin":
        raise ScheduleError(
            "background auto-sync uses macOS launchd and requires macOS (pass --no-load to only write plist files)"
        )

    agents_dir = Path(launch_agents_dir).expanduser()
    logs_dir = Path(log_dir).expanduser()

    # Validate and build all plists before creating directories or writing files
    sync_plist = build_sync_plist(
        db_path=db_path,
        interval_minutes=interval_minutes,
        max_minutes=max_minutes,
        log_dir=logs_dir,
        backup_dir=backup_dir,
        backup_keep=backup_keep,
        executable=executable,
    )
    web_plist = (
        build_web_plist(
            db_path=db_path,
            host=web_host,
            port=web_port,
            log_dir=logs_dir,
            executable=executable,
        )
        if with_web
        else None
    )

    logs_dir.mkdir(parents=True, exist_ok=True)
    sync_path = agents_dir / f"{SYNC_LABEL}.plist"
    web_path = agents_dir / f"{WEB_LABEL}.plist"
    domain = _domain_target(uid) if load else None

    # Bootout existing agents using service-target syntax before overwriting plists
    if domain is not None:
        try:
            _run_launchctl(["bootout", f"{domain}/{SYNC_LABEL}"], runner=runner)
            if with_web or web_path.exists():
                _run_launchctl(["bootout", f"{domain}/{WEB_LABEL}"], runner=runner)
        except (OSError, subprocess.SubprocessError) as e:
            raise ScheduleError(f"launchctl failed while unloading existing agent: {e}") from e

    _write_plist_atomic(sync_path, sync_plist)
    installed: list[tuple[str, Path]] = [(SYNC_LABEL, sync_path)]

    if web_plist is not None:
        _write_plist_atomic(web_path, web_plist)
        installed.append((WEB_LABEL, web_path))
    elif web_path.exists():
        # Declarative install: remove stale web agent when reinstalling without --with-web
        web_path.unlink()

    loaded = False
    if domain is not None:
        for label, plist_path in installed:
            try:
                res = _run_launchctl(["bootstrap", domain, str(plist_path)], runner=runner)
            except (OSError, subprocess.SubprocessError) as e:
                raise ScheduleError(f"launchctl could not load {label}: {e}") from e
            if res.returncode != 0:
                detail = (res.stderr or res.stdout or f"exit {res.returncode}").strip()
                raise ScheduleError(f"launchctl failed to load {label}: {detail}")
        loaded = True

    log.info("Installed launchd schedule (sync=%s, web=%s, loaded=%s)", sync_path, web_path if with_web else None, loaded)
    return {
        "installed": True,
        "loaded": loaded,
        "sync": _summarize_plist(sync_path),
        "web": _summarize_plist(web_path) if with_web else None,
    }


def schedule_status(
    *,
    db_path: Path | str = DEFAULT_DB,
    launch_agents_dir: Path | str = DEFAULT_LAUNCH_AGENTS_DIR,
    check_launchctl: bool = True,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    platform: str = sys.platform,
    uid: int | None = None,
) -> dict:
    """Return installation, launchctl runtime, and sync lock status."""
    agents_dir = Path(launch_agents_dir).expanduser()
    sync_path = agents_dir / f"{SYNC_LABEL}.plist"
    web_path = agents_dir / f"{WEB_LABEL}.plist"

    sync_info = _summarize_plist(sync_path)
    web_info = _summarize_plist(web_path)

    def _runtime(label: str) -> dict:
        if not check_launchctl or platform != "darwin":
            return {"loaded": None, "state": None, "pid": None, "last_exit_code": None}
        domain = _domain_target(uid)
        try:
            res = _run_launchctl(["print", f"{domain}/{label}"], runner=runner)
        except (OSError, subprocess.SubprocessError) as e:
            return {"loaded": None, "state": None, "pid": None, "last_exit_code": None, "error": str(e)}
        if res.returncode != 0:
            return {"loaded": False, "state": None, "pid": None, "last_exit_code": None}
        return _parse_launchctl_print(res.stdout or "")

    if sync_info is not None:
        sync_info["runtime"] = _runtime(SYNC_LABEL)
    if web_info is not None:
        web_info["runtime"] = _runtime(WEB_LABEL)

    return {
        "installed": sync_info is not None,
        "sync": sync_info,
        "web": web_info,
        "lock": read_lock_status(db_path),
    }


def uninstall_schedule(
    *,
    launch_agents_dir: Path | str = DEFAULT_LAUNCH_AGENTS_DIR,
    unload: bool = True,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    platform: str = sys.platform,
    uid: int | None = None,
) -> dict:
    """Unload and remove Offbeat launchd agent plist(s)."""
    agents_dir = Path(launch_agents_dir).expanduser()
    removed: list[str] = []
    domain = _domain_target(uid) if (unload and platform == "darwin") else None

    for label in (SYNC_LABEL, WEB_LABEL):
        plist_path = agents_dir / f"{label}.plist"
        existed = plist_path.exists()
        if domain is not None:
            try:
                _run_launchctl(["bootout", f"{domain}/{label}"], runner=runner)
            except (OSError, subprocess.SubprocessError) as e:
                raise ScheduleError(f"launchctl could not unload {label}: {e}") from e
        if existed:
            plist_path.unlink()
            removed.append(label)

    log.info("Uninstalled launchd schedule (removed=%s)", removed)
    return {
        "uninstalled": True,
        "removed": removed,
    }
