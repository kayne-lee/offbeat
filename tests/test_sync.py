import asyncio
import struct

import pytest
import synth

from freestrap.ble import ALLOWED_COMMANDS, parse_standard_hr
from freestrap.store import Store
from freestrap.sync import HistorySync
from freestrap.whoop5 import decode_frame, schema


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
