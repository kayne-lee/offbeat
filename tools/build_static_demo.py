"""Generate static JSON fixtures from Offbeat's synthetic demo mode for the hosted /demo SPA.

Usage:
    uv run python tools/build_static_demo.py [--out site/demo/demo-data.json]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from offbeat.web.server import App


def build_fixtures() -> dict:
    app = App(db=":memory:", demo_mode=True)
    summary_90 = app.summary(90)
    normals_90 = app.normals(90)
    life_30 = app.life(30)
    info = app.info()
    recovery_model = app.recovery_model()
    sync_state = app.sync.snapshot()
    strap = {
        "busy": None,
        "demo": True,
        "status": {
            "running": False,
            "name": "WHOOP 5.0 (demo)",
            "battery_pct": 84,
            "firmware": "50.14.2.0",
            "unsynced_hours": 0.4,
            "memory_days": 14,
            "error": None,
            "kind": None,
            "checked_at": None,
        },
        "live": app.live.snapshot(),
    }
    summarize = {
        "running": False,
        "available": False,
        "text": None,
        "error": None,
        "days": 14,
        "message": None,
    }

    # Include per-minute HR and 30s sleep stages for the most recent 7 days so clicking nights is fast & snappy.
    recent_dates = [d["date"] for d in summary_90["days"][-7:] if d.get("source")]
    days_detail: dict[str, dict] = {}
    stages_by_date: dict[str, dict] = {}
    for date in recent_dates:
        days_detail[date] = app.day(date)
        stages_by_date[date] = app.stages(date)

    return {
        "summary": summary_90,
        "normals": normals_90,
        "life": life_30,
        "info": info,
        "recovery_model": recovery_model,
        "sync": sync_state,
        "strap": strap,
        "summarize": summarize,
        "days_detail": days_detail,
        "stages": stages_by_date,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Export synthetic Offbeat demo data as static JSON.")
    ap.add_argument("--out", default="site/demo/demo-data.json", help="Output JSON path")
    args = ap.parse_args()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    data = build_fixtures()
    out.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    print(f"Wrote {out} ({out.stat().st_size / 1024:.1f} KB, {len(data['days_detail'])} detail days)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
