"""`offbeat doctor`: check that this computer can run Offbeat, and say how to fix what can't.

It prints counts, never health values. Bluetooth is probed in a child process (`python -m offbeat.doctor`), because
macOS kills a process whose app has no Bluetooth permission, and a permission dialog can leave it waiting forever.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from . import strap
from .data import database_info
from .jsonout import document

OK, WARN, FAIL, SKIP = "ok", "warn", "fail", "skip"  # only FAIL makes the exit code non-zero
STATIC = Path(__file__).parent / "web" / "static"
MIN_PYTHON = (3, 10)
PROBE_SCAN_TIMEOUT = 10.0
PROBE_EXTRA_SECONDS = 45.0  # starting Python, connecting and subscribing, on top of the scan


@dataclass
class Check:
    id: str
    status: str
    message: str
    fix: str | None = None


def check_python() -> Check:
    version = ".".join(map(str, sys.version_info[:3]))
    if sys.version_info < MIN_PYTHON:
        return Check("python", FAIL, f"Python {version} is too old", "Install Python 3.10+ and reinstall Offbeat.")
    return Check("python", OK, f"Python {version}")


def check_platform(platform: str | None = None) -> Check:
    plat = sys.platform if platform is None else platform
    if plat == "darwin":
        return Check("platform", OK, "macOS")
    if plat.startswith("linux"):
        return Check("platform", WARN, "Linux (experimental BLE support via BlueZ)",
                     "See docs/linux-windows-ble.md for BlueZ / Raspberry Pi pairing setup.")
    if plat.startswith("win"):
        return Check("platform", WARN, "Windows (experimental BLE support via WinRT)",
                     "See docs/linux-windows-ble.md for Windows Bluetooth pairing setup.")
    return Check("platform", WARN, f"{plat}: untested platform",
                 "macOS is primary; Linux (BlueZ) and Windows (WinRT) are experimental (see docs/linux-windows-ble.md).")


def check_uv() -> Check:
    if not shutil.which("uv"):
        return Check("uv", WARN, "uv is not on PATH",
                     "Install it: https://docs.astral.sh/uv/getting-started/installation/")
    return Check("uv", OK, "uv found")


# --- Bluetooth ------------------------------------------------------------------------------------------------

async def probe(scan_timeout: float, connect: bool) -> dict:
    """Runs in the child process. Returns {"error": code|None, "message", "visible", "paired": bool|None}."""
    result = {"error": None, "message": None, "visible": False, "paired": None}
    try:
        from bleak import BleakClient, BleakScanner

        from .ble import FROM_STRAP, _is_pairing_error, is_strap

        device = await BleakScanner.find_device_by_filter(is_strap, timeout=scan_timeout)
    except Exception as e:  # whatever went wrong, it is this check's answer
        result["error"], result["message"] = strap.describe_error(e)
        return result
    if device is None:
        return result
    result["visible"] = True
    if not connect:
        return result
    try:
        async with BleakClient(device, timeout=20) as client:
            # the strap only lets a paired device subscribe
            await asyncio.wait_for(client.start_notify(FROM_STRAP[0], lambda *_: None), 15)
            result["paired"] = True
    except Exception as e:
        if _is_pairing_error(e):
            result["paired"] = False
        else:
            result["message"] = strap.describe_error(e)[1]
    return result


def run_probe(scan_timeout: float, connect: bool) -> dict:
    command = [sys.executable, "-m", "offbeat.doctor", "--scan-timeout", str(scan_timeout)]
    if not connect:
        command.append("--no-connect")
    failed = {"visible": False, "paired": None}
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=scan_timeout + PROBE_EXTRA_SECONDS)
    except subprocess.TimeoutExpired:
        hint = ("a macOS permission or pairing dialog may be waiting." if sys.platform == "darwin"
                else "the Bluetooth adapter or pairing agent may be busy.")
        return {**failed, "error": "bluetooth_timeout",
                "message": f"Bluetooth didn't answer in time; {hint}"}
    try:
        return json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        if done.returncode < 0 or done.returncode == 134:  # killed by a signal
            return {**failed, "error": "bluetooth_denied", "message": strap.CRASH_MESSAGE}
        last = (done.stderr.strip().splitlines() or [f"exit code {done.returncode}"])[-1]
        return {**failed, "error": "bluetooth_error", "message": f"Bluetooth check failed: {last}"}


def check_bluetooth(scan_timeout: float, connect: bool, enabled: bool) -> list[Check]:
    if not enabled:
        return [Check(i, SKIP, "not checked (--no-bluetooth)") for i in ("bluetooth", "strap_visible", "strap_paired")]
    found = run_probe(scan_timeout, connect)
    if found.get("error"):
        return [Check("bluetooth", FAIL, found["message"], "Fix Bluetooth access, then run `offbeat doctor`."),
                Check("strap_visible", SKIP, "needs Bluetooth"), Check("strap_paired", SKIP, "needs Bluetooth")]
    bluetooth = Check("bluetooth", OK, "Bluetooth is available")
    if not found.get("visible"):
        return [bluetooth,
                Check("strap_visible", WARN, "no strap found nearby (only needed to sync)",
                      "Turn off Bluetooth on your phone (or quit the WHOOP app and NOOP) and keep the strap close."),
                Check("strap_paired", SKIP, "needs a visible strap")]
    visible = Check("strap_visible", OK, "a strap is nearby")
    paired = found.get("paired")
    host_label = "this Mac" if sys.platform == "darwin" else "this computer"
    if paired:
        return [bluetooth, visible, Check("strap_paired", OK, f"{host_label} is paired with the strap")]
    if paired is False:
        pair_fix = (
            "Put the strap on its charger until it flashes blue, then run `offbeat status`."
            if sys.platform == "darwin" else
            "Pair the strap in your OS Bluetooth settings (or `bluetoothctl` on Linux), then run `offbeat status`."
        )
        return [bluetooth, visible,
                Check("strap_paired", WARN, f"{host_label} isn't paired with the strap", pair_fix)]
    if not connect:
        return [bluetooth, visible, Check("strap_paired", SKIP, "not checked (--no-connect)")]
    return [bluetooth, visible, Check("strap_paired", WARN, found.get("message") or "couldn't check pairing",
                                      "Retry with `offbeat status`.")]


# --- local files ----------------------------------------------------------------------------------------------

def check_database(db: str | Path) -> Check:
    db = Path(db).expanduser()
    existing = next(p for p in (db, *db.parents) if p.exists())
    if db.is_dir():
        return Check("database", FAIL, f"{db} is a folder, not a database file", "Pass a file path with --db.")
    if not os.access(existing, os.W_OK):
        return Check("database", FAIL, f"{existing} is not writable", "Fix its permissions, or choose --db elsewhere.")
    try:
        info = database_info(db)
    except sqlite3.Error as e:
        return Check("database", FAIL, f"{db} can't be read: {e}",
                     "Move that file aside (it may be your only copy of synced data) or pass another --db.")
    if not info["exists"]:
        return Check("database", WARN, f"{db}: not created yet",
                     "Run `offbeat sync`, or `offbeat import <WHOOP export .zip>`.")
    c = info["counts"]
    message = (f"{db}: {c['biometric_records']} strap records, {c['raw_frames']} raw frames, {c['syncs']} syncs, "
               f"{c['whoop_cycles']} imported days, {c['whoop_sleeps']} sleeps, {c['whoop_workouts']} workouts, "
               f"{c['whoop_journal']} journal answers")
    if not c["biometric_records"] and not c["whoop_cycles"]:
        return Check("database", WARN, message,
                     "Run `offbeat sync`, or `offbeat import <WHOOP export .zip>`.")
    return Check("database", OK, message)


def check_dashboard(static: Path = STATIC) -> Check:
    index = static / "index.html"
    fix = "Reinstall Offbeat (or, in a source checkout, run `npm ci && npm run build` in frontend/)."
    if not index.is_file():
        return Check("dashboard", FAIL, "the dashboard build is missing", fix)
    assets = re.findall(r'(?:src|href)="/static/([^"]+)"', index.read_text(encoding="utf-8"))
    missing = [a for a in assets if not (static / a).is_file()]
    if missing:
        return Check("dashboard", FAIL, f"the dashboard build is missing {', '.join(missing)}", fix)
    return Check("dashboard", OK, "dashboard build present")


def check_extra(name: str, modules: tuple[str, ...], used_by: str) -> Check:
    if all(importlib.util.find_spec(m) for m in modules):
        return Check(f"extra_{name}", OK, f"installed (used by {used_by})")
    return Check(f"extra_{name}", SKIP, f"not installed (only needed for {used_by})",
                 f"Install with `pip install 'offbeat[{name}]'` (or `uv tool install 'offbeat[{name}]'`).")


# --- the command ----------------------------------------------------------------------------------------------

def run_checks(db: str | Path, bluetooth: bool = True, connect: bool = True,
               scan_timeout: float = PROBE_SCAN_TIMEOUT) -> list[Check]:
    return [check_python(), check_platform(), check_uv(),
            *check_bluetooth(scan_timeout, connect, bluetooth),
            check_database(db), check_dashboard(),
            check_extra("mcp", ("mcp",), "`offbeat mcp`"),
            check_extra("ml", ("torch", "transformers"), "`offbeat summarize`")]


def report(checks: list[Check]) -> dict:
    """The --json document."""
    return document("doctor", ok=not any(c.status == FAIL for c in checks), checks=[asdict(c) for c in checks])


def _next_step(checks: list[Check]) -> str:
    by_id = {c.id: c for c in checks}
    first_fail = next((c for c in checks if c.status == FAIL and c.fix), None)
    if first_fail:
        return first_fail.fix
    if by_id.get("strap_paired") and by_id["strap_paired"].status == WARN:
        return "Put your strap on its charger until it flashes blue, then run `offbeat status`."
    if by_id.get("database") and by_id["database"].status == WARN:
        return "Run `offbeat web --demo` to preview the dashboard, or `offbeat sync` / `offbeat import <zip>`."
    return "Run `offbeat web` to open the dashboard, or `offbeat report` in the terminal."


def format_checks(checks: list[Check]) -> str:
    lines = []
    for c in checks:
        lines.append(f"{c.status:<4}  {c.id:<13}  {c.message}")
        if c.fix and c.status != OK:
            lines.append(f"{'':<4}  {'':<13}  fix: {c.fix}")
    failures = sum(c.status == FAIL for c in checks)
    lines.append(f"\n{failures} problem(s) block use." if failures else "\nNothing blocks use.")
    lines.append(f"Next step: {_next_step(checks)}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """The Bluetooth probe's child process."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan-timeout", type=float, default=PROBE_SCAN_TIMEOUT)
    ap.add_argument("--no-connect", action="store_true")
    args = ap.parse_args(argv)
    print(json.dumps(asyncio.run(probe(args.scan_timeout, not args.no_connect))), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
