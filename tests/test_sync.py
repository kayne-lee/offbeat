import asyncio
import struct

import pytest
import synth

from offbeat.ble import ALLOWED_COMMANDS, parse_standard_hr
from offbeat.store import Store
from offbeat.sync import HistorySync
from offbeat.whoop5 import decode_frame, schema


def history_end(token: bytes, unix: int = 1_790_000_100) -> bytes:
    return synth.wrap(bytes([49, 0x0C, 2]) + struct.pack("<IH", unix, 0) + bytes(4) + token)


def r18_at(unix: int, index: int, hr: int = 60) -> bytes:
    raw = bytearray(synth.r18(hr=hr))
    body = bytearray(raw[8:-4])
    struct.pack_into("<II", body, 3, index, unix)
    return synth.wrap(bytes(body))


def test_history_end_token_is_decoded():
    token = bytes(range(1, 9))
    d = decode_frame(history_end(token))
    assert d["meta_name"] == "HISTORY_END"
    assert d["end_token_hex"] == token.hex()


def test_chunk_is_saved_before_it_is_acknowledged(tmp_path):
    store = Store(tmp_path / "t.db")
    sent = []

    async def send(cmd, args):
        # at the moment of the acknowledgement, the chunk must already be in the database
        sent.append((cmd, args, store.db.execute("SELECT COUNT(*) FROM biometrics").fetchone()[0]))

    async def scenario():
        sync = HistorySync(store, send)
        for i in range(3):
            sync.feed(r18_at(1_790_000_000 + i, i))
        sync.feed(history_end(b"TOKEN123"))
        sync.feed(r18_at(1_790_000_010, 10))
        sync.feed(history_end(b"TOKEN456"))
        sync.feed(synth.short_metadata(3))  # HISTORY_COMPLETE
        return await sync.run(idle_seconds=1)

    result = asyncio.run(scenario())
    assert result.complete and result.chunks == 2 and result.records == 4
    assert sent[0][:2] == (22, b"\x00")  # SEND_HISTORICAL_DATA
    assert sent[1] == (23, b"\x01TOKEN123", 3)
    assert sent[2] == (23, b"\x01TOKEN456", 4)
    assert len(sent) == 3  # no abort after a complete sync


def test_idle_sync_aborts_and_keeps_unacknowledged_frames(tmp_path):
    store = Store(tmp_path / "t.db")
    sent = []

    async def send(cmd, args):
        sent.append(cmd)

    async def scenario():
        sync = HistorySync(store, send)
        sync.feed(r18_at(1_790_000_000, 1))
        return await sync.run(idle_seconds=0.2)

    result = asyncio.run(scenario())
    assert not result.complete and result.chunks == 0 and result.records == 1
    assert sent == [22, 20]  # requested history, then aborted


def test_duplicates_are_ignored(tmp_path):
    store = Store(tmp_path / "t.db")
    frame = r18_at(1_790_000_000, 1)
    d = decode_frame(frame)
    assert store.commit_chunk([(frame, d)]) == 1
    assert store.commit_chunk([(frame, d)]) == 0


def test_allow_list_excludes_every_destructive_command():
    assert not ALLOWED_COMMANDS & set(schema()["commands"]["destructive"])


def test_standard_hr_parser():
    # flags: RR present, 8-bit HR 72, RR 1024/1024 s = 1000 ms
    assert parse_standard_hr(bytes([0x10, 72]) + struct.pack("<H", 1024)) == (72, [1000])
    assert parse_standard_hr(bytes([0x01]) + struct.pack("<H", 300)) == (300, [])


def test_non_history_frames_do_not_reset_idle_timeout(tmp_path):
    """Periodic non-history frames (e.g. console/event/invalid) must not keep HistorySync.run() alive forever."""
    store = Store(tmp_path / "t.db")
    sent = []

    async def send(cmd, args):
        sent.append(cmd)

    async def scenario():
        sync = HistorySync(store, send)

        async def spam_non_history():
            # Feed non-history frames every 50 ms (faster than idle_seconds=0.25)
            for _ in range(12):
                sync.feed(b"\x00\x01\x02")
                await asyncio.sleep(0.05)

        spammer = asyncio.create_task(spam_non_history())
        try:
            return await sync.run(idle_seconds=0.25, max_seconds=5.0)
        finally:
            spammer.cancel()

    result = asyncio.run(scenario())
    assert not result.complete
    assert result.seconds < 1.0
    assert sent == [22, 20]
    store.close()


def test_wal_mode_allows_concurrent_reads_during_commit_chunk(tmp_path):
    import threading

    db = tmp_path / "wal.db"
    writer = Store(db)
    assert writer.db.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"

    errors: list[Exception] = []

    def reader_loop():
        try:
            for _ in range(30):
                with Store(db) as r:
                    r.time_range()
                    r.samples(1_790_000_000, 1_790_000_100)
        except Exception as e:
            errors.append(e)

    t = threading.Thread(target=reader_loop)
    t.start()
    for i in range(30):
        frame = r18_at(1_790_000_000 + i, i + 1)
        writer.commit_chunk([(frame, decode_frame(frame))])
    t.join()
    writer.close()
    assert errors == []


def test_concurrent_store_init_on_legacy_db_does_not_deadlock(tmp_path):
    """16 threads opening Store(db) simultaneously on a user_version=0 DB must not deadlock on WAL upgrade."""
    import sqlite3
    import threading

    db = tmp_path / "legacy.db"
    # Create a legacy rollback-mode DB with user_version=0
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE IF NOT EXISTS dummy (id INTEGER)")
    con.commit()
    con.close()

    barrier = threading.Barrier(16)
    errors: list[Exception] = []

    def opener():
        try:
            barrier.wait()
            with Store(db) as s:
                s.time_range()
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=opener) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []


def test_mid_sync_send_disconnect_commits_pending_and_logs_sync(tmp_path):
    """If send() raises BleakError mid-sync (e.g. strap disconnected), pending frames and sync log are still written."""
    from bleak.exc import BleakError

    store = Store(tmp_path / "t.db")
    ack_calls = 0

    async def flaky_send(cmd, args):
        nonlocal ack_calls
        if cmd == 23:  # HISTORICAL_DATA_RESULT
            ack_calls += 1
            if ack_calls == 2:
                raise BleakError("Device disconnected")

    async def scenario():
        sync = HistorySync(store, flaky_send)
        sync.feed(r18_at(1_790_000_000, 1))
        sync.feed(history_end(b"TOKEN111"))
        sync.feed(r18_at(1_790_000_010, 2))
        sync.feed(history_end(b"TOKEN222"))
        return await sync.run(idle_seconds=1)

    with pytest.raises(BleakError, match="disconnected"):
        asyncio.run(scenario())

    assert store.db.execute("SELECT COUNT(*) FROM biometrics").fetchone()[0] == 2
    row = store.db.execute("SELECT chunks, records, complete FROM syncs").fetchone()
    assert row == (2, 2, 0)
    store.close()


def test_cancelled_sync_flushes_pending_and_logs(tmp_path):
    """If run() is cancelled while self.pending is non-empty, pending frames are still committed and logged."""
    store = Store(tmp_path / "t.db")

    async def send(cmd, args):
        pass

    async def scenario():
        sync = HistorySync(store, send)
        sync.feed(r18_at(1_790_000_000, 1))
        sync.feed(r18_at(1_790_000_001, 2))
        task = asyncio.create_task(sync.run(idle_seconds=5.0))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert store.db.execute("SELECT COUNT(*) FROM biometrics").fetchone()[0] == 2
    row = store.db.execute("SELECT chunks, records, complete FROM syncs").fetchone()
    assert row == (0, 2, 0)
    store.close()


def test_mid_sync_abort_failure_still_flushes_pending_and_logs(tmp_path):
    """If ABORT_HISTORICAL_TRANSMITS raises because the link already closed, pending frames and sync log are still saved."""
    from bleak.exc import BleakError

    store = Store(tmp_path / "t.db")

    async def send(cmd, args):
        if cmd == 20:  # ABORT_HISTORICAL_TRANSMITS
            raise BleakError("link closed")

    async def scenario():
        sync = HistorySync(store, send)
        sync.feed(r18_at(1_790_000_000, 1))
        sync.feed(r18_at(1_790_000_001, 2))
        return await sync.run(idle_seconds=0.15)

    result = asyncio.run(scenario())
    assert not result.complete and result.chunks == 0 and result.records == 2
    assert store.db.execute("SELECT COUNT(*) FROM biometrics").fetchone()[0] == 2
    row = store.db.execute("SELECT chunks, records, complete FROM syncs").fetchone()
    assert row == (0, 2, 0)
    store.close()


@pytest.mark.parametrize("exc_cls", [lambda: __import__("bleak.exc", fromlist=["BleakError"]).BleakError("gatt failure"),
                                     asyncio.CancelledError])
def test_strap_link_aenter_cleans_up_on_notify_failure(monkeypatch, exc_cls):
    """Non-pairing BleakError or CancelledError during _start_notify must disconnect the BleakClient."""
    import offbeat.ble as ble

    disconnected = []

    class FakeDev:
        name = "WHOOP TEST"

    class FakeClient:
        def __init__(self, dev, timeout=30):
            self.is_connected = False

        async def connect(self):
            self.is_connected = True

        async def start_notify(self, uuid, cb):
            raise exc_cls()

        async def disconnect(self):
            self.is_connected = False
            disconnected.append(True)

    async def fake_find(*args, **kwargs):
        return FakeDev()

    monkeypatch.setattr(ble.BleakScanner, "find_device_by_filter", fake_find)
    monkeypatch.setattr(ble, "BleakClient", FakeClient)

    async def scenario():
        link = ble.StrapLink(scan_timeout=1, pairing_wait=1)
        async with link:
            pass

    with pytest.raises(BaseException):
        asyncio.run(scenario())

    assert disconnected == [True]
