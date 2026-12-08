"""Environment diagnostics for `offbeat doctor`.

Checks Python, uv, Bluetooth availability/permission, strap visibility and pairing,
local database status (counts only — never health values), dashboard build, and
optional extras. Designed to run cleanly without a strap present and to produce
actionable fix instructions for both humans and coding agents.
"""
from __future__ import annotations

import asyncio
import importlib.util
import platform
import shutil
import sqlite3
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal

from . import jsonout

Status = Literal["ok", "warn", "fail", "skip"]

DEFAULT_STATIC_DIR = Path(__file__).parent / "web" / "static"


@dataclass
class Check:
    name: str
    status: Status
    summary: str
    details: dict[str, Any] = field(default_factory=dict)
    fix: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "summary": self.summary,
            "details": self.details,
            "fix": self.fix,
        }


@dataclass
class DoctorReport:
    checks: list[Check]

    @property
    def ok(self) -> bool:
        return all(c.status != "fail" for c in self.checks)

    def to_dict(self) -> dict[str, Any]:
        return jsonout.doctor_payload(self.ok, [c.to_dict() for c in self.checks])

    def format_human(self) -> str:
        lines: list[str] = []
        width = max((len(c.name) for c in self.checks), default=0)
        for c in self.checks:
            tag = f"[{c.status}]".ljust(6)
            lines.append(f"{tag} {c.name.ljust(width)}  {c.summary}")
            if c.fix:
                lines.append(f"       {' ' * width}  fix: {c.fix}")
        fails = sum(1 for c in self.checks if c.status == "fail")
        warns = sum(1 for c in self.checks if c.status == "warn")
        if fails:
            lines.append(f"\nDoctor: {fails} blocking issue(s) found.")
        elif warns:
            lines.append(f"\nDoctor: ready ({warns} warning(s)).")
        else:
            lines.append("\nDoctor: ready.")
        return "\n".join(lines)


def check_python(version_info: tuple[int, int, int] | None = None) -> Check:
    vi = version_info or (sys.version_info.major, sys.version_info.minor, sys.version_info.micro)
    ver = f"{vi[0]}.{vi[1]}.{vi[2]}"
    if (vi[0], vi[1]) >= (3, 10):
        return Check("python", "ok", f"Python {ver}", {"version": ver, "required": ">=3.10"})
    return Check(
        "python",
        "fail",
        f"Python {ver} is too old (requires >=3.10)",
        {"version": ver, "required": ">=3.10"},
        fix="Install Python 3.10+ (or let uv manage it: uv python install 3.13).",
    )


def check_uv(
    which: Callable[[str], str | None] = shutil.which,
    run_cmd: Callable[..., Any] = subprocess.run,
) -> Check:
    path = which("uv")
    if not path:
        return Check(
            "uv",
            "warn",
            "uv not found on PATH",
            {"installed": False, "path": None, "version": None},
            fix="Install uv: curl -LsSf https://astral.sh/uv/install.sh | sh",
        )
    version = None
    try:
        res = run_cmd([path, "--version"], capture_output=True, text=True, timeout=5, check=False)
        if res.returncode == 0 and res.stdout.strip():
            version = res.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    summary = f"{version} ({path})" if version else f"uv found ({path})"
    return Check("uv", "ok", summary, {"installed": True, "path": path, "version": version})


def _macos_bt_authorization() -> str | None:
    """Return CoreBluetooth authorization status string on macOS, or None if unavailable."""
    if platform.system() != "Darwin":
        return None
    try:
        import CoreBluetooth  # type: ignore[import-not-found]
        code = int(CoreBluetooth.CBManager.authorization())
    except Exception:
        return None
    return {
        0: "not_determined",
        1: "restricted",
        2: "denied",
        3: "allowed",
    }.get(code, f"unknown({code})")


@dataclass
class BluetoothProbe:
    """Structured result from probing Bluetooth, strap visibility, and pairing."""
    bleak_installed: bool = True
    platform_name: str = ""
    authorization: str | None = None
    bt_available: bool = False
    bt_error: str | None = None
    strap_visible: bool = False
    strap_paired: bool | None = None
    pair_error: str | None = None


async def probe_bluetooth(scan_timeout: float = 5.0) -> BluetoothProbe:
    """Non-interactive Bluetooth probe: checks bleak, macOS permission, strap visibility, and pairing."""
    plat = platform.system()
    if importlib.util.find_spec("bleak") is None:
        return BluetoothProbe(bleak_installed=False, platform_name=plat)

    auth = _macos_bt_authorization()
    if auth in ("denied", "restricted"):
        return BluetoothProbe(
            bleak_installed=True,
            platform_name=plat,
            authorization=auth,
            bt_available=False,
            bt_error=f"macOS Bluetooth permission is {auth}",
        )

    from bleak import BleakClient, BleakScanner
    from bleak.exc import BleakError

    from .ble import FROM_STRAP, SERVICE, _is_pairing_error

    try:
        discovered = await BleakScanner.discover(timeout=scan_timeout, return_adv=True)
    except (BleakError, OSError) as e:
        return BluetoothProbe(
            bleak_installed=True,
            platform_name=plat,
            authorization=auth,
            bt_available=False,
            bt_error=jsonout.single_line_error(e),
        )

    strap_dev = None
    for dev, adv in discovered.values():
        uuids = adv.service_uuids or []
        if SERVICE in uuids or "whoop" in (dev.name or "").lower():
            strap_dev = dev
            break

    if strap_dev is None:
        return BluetoothProbe(
            bleak_installed=True,
            platform_name=plat,
            authorization=auth,
            bt_available=True,
            strap_visible=False,
            strap_paired=None,
        )

    # Strap is advertising: run a fast, non-blocking connect + notify probe to verify pairing.
    client = BleakClient(strap_dev, timeout=min(10.0, max(5.0, scan_timeout)))
    try:
        await client.connect()
        await client.start_notify(FROM_STRAP[0], lambda _c, _d: None)
        return BluetoothProbe(
            bleak_installed=True,
            platform_name=plat,
            authorization=auth,
            bt_available=True,
            strap_visible=True,
            strap_paired=True,
        )
    except BleakError as e:
        if _is_pairing_error(e):
            return BluetoothProbe(
                bleak_installed=True,
                platform_name=plat,
                authorization=auth,
                bt_available=True,
                strap_visible=True,
                strap_paired=False,
                pair_error=jsonout.single_line_error(e),
            )
        return BluetoothProbe(
            bleak_installed=True,
            platform_name=plat,
            authorization=auth,
            bt_available=True,
            strap_visible=True,
            strap_paired=None,
            pair_error=jsonout.single_line_error(e),
        )
    except asyncio.TimeoutError:
        return BluetoothProbe(
            bleak_installed=True,
            platform_name=plat,
            authorization=auth,
            bt_available=True,
            strap_visible=True,
            strap_paired=None,
            pair_error="timed out connecting to strap",
        )
    finally:
        try:
            if client.is_connected:
                await client.disconnect()
        except Exception:
            pass


def checks_from_bluetooth_probe(probe: BluetoothProbe, scan_timeout: float) -> list[Check]:
    if not probe.bleak_installed:
        return [
            Check("bluetooth", "fail", "bleak is not installed", {"bleak_installed": False}, fix="Run: uv sync"),
            Check("strap_visible", "skip", "Skipped (Bluetooth check failed)", {"visible": None}),
            Check("strap_paired", "skip", "Skipped (Bluetooth check failed)", {"paired": None}),
        ]

    if not probe.bt_available:
        fix = (
            "Grant Bluetooth permission to your terminal in System Settings > Privacy & Security > Bluetooth "
            "and make sure Bluetooth is turned on."
            if probe.platform_name == "Darwin"
            else "Enable Bluetooth (or use --no-bluetooth if only working with local data/imports)."
        )
        return [
            Check(
                "bluetooth",
                "fail",
                f"Bluetooth unavailable: {probe.bt_error or 'adapter error'}",
                {"platform": probe.platform_name, "authorization": probe.authorization, "available": False},
                fix=fix,
            ),
            Check("strap_visible", "skip", "Skipped (Bluetooth unavailable)", {"visible": None}),
            Check("strap_paired", "skip", "Skipped (Bluetooth unavailable)", {"paired": None}),
        ]

    auth_note = f" (permission: {probe.authorization})" if probe.authorization else ""
    bt_check = Check(
        "bluetooth",
        "ok",
        f"Bluetooth available{auth_note}",
        {"platform": probe.platform_name, "authorization": probe.authorization, "available": True},
    )

    if not probe.strap_visible:
        return [
            bt_check,
            Check(
                "strap_visible",
                "warn",
                f"No WHOOP strap visible (scanned {scan_timeout:g}s)",
                {"visible": False, "scan_timeout_s": scan_timeout},
                fix="Free the strap from your phone (turn off phone Bluetooth or quit the WHOOP app) and keep it close.",
            ),
            Check(
                "strap_paired",
                "skip",
                "Skipped (no strap visible)",
                {"paired": None},
                fix="Put the strap on its charger until it flashes blue, then run: uv run offbeat status",
            ),
        ]

    vis_check = Check(
        "strap_visible",
        "ok",
        "WHOOP strap visible nearby",
        {"visible": True, "scan_timeout_s": scan_timeout},
    )

    if probe.strap_paired is True:
        pair_check = Check("strap_paired", "ok", "Strap is paired and reachable", {"paired": True})
    elif probe.strap_paired is False:
        pair_check = Check(
            "strap_paired",
            "fail",
            "Strap is visible but not paired with this Mac",
            {"paired": False},
            fix="Put the strap on its charger until it flashes blue, then run: uv run offbeat status (accept any macOS pairing prompt).",
        )
    else:
        pair_check = Check(
            "strap_paired",
            "warn",
            f"Strap was visible but pairing probe did not complete ({probe.pair_error or 'unknown error'})",
            {"paired": None, "error": probe.pair_error},
            fix="Keep the strap close, make sure your phone is not connected to it, and run: uv run offbeat status",
        )

    return [bt_check, vis_check, pair_check]


def check_database(db_path: str | Path) -> Check:
    """Inspect database path and row counts ONLY. Never reads or prints health values."""
    try:
        info = jsonout.database_counts(db_path)
    except (sqlite3.Error, OSError) as e:
        return Check(
            "database",
            "fail",
            f"Database unreadable: {jsonout.single_line_error(e)}",
            {"path": str(Path(db_path).expanduser()), "exists": True},
            fix="Verify the database file permissions/integrity or point to another path with --db or OFFBEAT_DB.",
        )

    counts = info["counts"]
    if not info["exists"]:
        return Check(
            "database",
            "ok",
            f"{info['path']} (not created yet; 0 rows)",
            info,
        )

    summary = (
        f"{info['path']} "
        f"(biometrics={counts['biometrics']}, frames={counts['frames']}, syncs={counts['syncs']}, "
        f"whoop_cycles={counts['whoop_cycles']}, whoop_sleeps={counts['whoop_sleeps']}, "
        f"whoop_workouts={counts['whoop_workouts']}, whoop_journal={counts['whoop_journal']})"
    )
    return Check("database", "ok", summary, info)


def check_dashboard(static_dir: Path = DEFAULT_STATIC_DIR) -> Check:
    index = static_dir / "index.html"
    assets_dir = static_dir / "assets"
    js_count = len(list(assets_dir.glob("*.js"))) if assets_dir.is_dir() else 0
    css_count = len(list(assets_dir.glob("*.css"))) if assets_dir.is_dir() else 0
    details = {"path": str(static_dir), "index_html": index.is_file(), "js_assets": js_count, "css_assets": css_count}
    if index.is_file() and js_count > 0 and css_count > 0:
        return Check("dashboard", "ok", f"Dashboard build present ({js_count} JS, {css_count} CSS)", details)
    return Check(
        "dashboard",
        "fail",
        "Dashboard build is missing or incomplete",
        details,
        fix="Run: cd frontend && npm install && npm run build",
    )


def check_extras(find_spec: Callable[[str], Any] = importlib.util.find_spec) -> Check:
    has_mcp = find_spec("mcp") is not None
    has_ml = find_spec("torch") is not None and find_spec("transformers") is not None
    details = {"mcp": has_mcp, "ml": has_ml}
    parts = [
        f"mcp: {'installed' if has_mcp else 'not installed'}",
        f"ml: {'installed' if has_ml else 'not installed'}",
    ]
    missing_cmds: list[str] = []
    if not has_mcp:
        missing_cmds.append("'uv sync --extra mcp' (MCP server)")
    if not has_ml:
        missing_cmds.append("'uv sync --extra ml' (local summaries)")
    fix = f"Optional: run {' or '.join(missing_cmds)}." if missing_cmds else None
    return Check("extras", "ok", ", ".join(parts), details, fix=fix)


async def run_doctor(
    db_path: str | Path,
    *,
    scan_timeout: float = 5.0,
    skip_bluetooth: bool = False,
    probe_fn: Callable[[float], Awaitable[BluetoothProbe]] = probe_bluetooth,
    static_dir: Path = DEFAULT_STATIC_DIR,
    version_info: tuple[int, int, int] | None = None,
    which: Callable[[str], str | None] = shutil.which,
    find_spec: Callable[[str], Any] = importlib.util.find_spec,
) -> DoctorReport:
    checks: list[Check] = [
        check_python(version_info),
        check_uv(which=which),
    ]
    if skip_bluetooth:
        checks.extend([
            Check("bluetooth", "skip", "Skipped (--no-bluetooth)", {"skipped": True}),
            Check("strap_visible", "skip", "Skipped (--no-bluetooth)", {"skipped": True}),
            Check("strap_paired", "skip", "Skipped (--no-bluetooth)", {"skipped": True}),
        ])
    else:
        probe = await probe_fn(scan_timeout)
        checks.extend(checks_from_bluetooth_probe(probe, scan_timeout))

    checks.extend([
        check_database(db_path),
        check_dashboard(static_dir),
        check_extras(find_spec=find_spec),
    ])
    return DoctorReport(checks)
