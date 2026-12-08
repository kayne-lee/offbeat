"""Made-up data for the --json, doctor and MCP tests. Nothing here comes from a strap or a person."""
import datetime as dt

from offbeat.store import Store

from test_metrics import fill
from test_whoop_export import cycle, make_zip


def synced_db(tmp_path):
    """A database with one synthetic night ending this morning, plus a little of today awake."""
    db = tmp_path / "synthetic.db"
    store = Store(db)
    midnight = dt.datetime.combine(dt.date.today(), dt.time()).astimezone()
    fill(store, midnight - dt.timedelta(hours=1), 2 * 3600, "SLEEP", 52)
    fill(store, midnight + dt.timedelta(hours=1), 600, "WAKE", 90, steps=100)
    store.log_sync(midnight.timestamp(), 1, 7800, True)
    store.close()
    return db


def export_zip(tmp_path):
    """A synthetic WHOOP export with one cycle waking yesterday, a journal answer for it, and a workout."""
    yesterday = dt.date.today() - dt.timedelta(days=1)
    onset = f"{yesterday - dt.timedelta(days=1)} 23:00:00"
    journal = f"Cycle start time,Question text,Answered yes\n{onset},Synthetic question?,true\n"
    path = make_zip(tmp_path, [cycle(onset, onset, f"{yesterday} 07:00:00", "70", "40", "52", "10.0", "480")],
                    extra={"journal_entries.csv": journal})
    return path, yesterday.isoformat()
