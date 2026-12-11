"""StrapLink.request: PENDING replies are skipped and the command is retried (synthetic frames, no Bluetooth)."""
import asyncio
import struct

from offbeat import ble
from offbeat.whoop5 import crc16_modbus, crc32


def response(command: int, result: int, data: bytes, seq: int = 1) -> bytes:
    """A format-1 COMMAND_RESPONSE (type 36) frame, built the same way as `build_command`."""
    body = bytearray([36, seq, command, seq, result]) + data
    while len(body) % 4:
        body.append(0)
    header = bytearray([0xAA, 0x01]) + struct.pack("<H", len(body) + 4) + bytes([0x00, 0x01])
    header += struct.pack("<H", crc16_modbus(bytes(header)))
    return bytes(header + body + struct.pack("<I", crc32(bytes(body))))


class FakeClient:
    """Answers each write with the next queued reply (None = stay silent)."""

    def __init__(self, link: ble.StrapLink, replies: list) -> None:
        self.link, self.replies, self.writes = link, list(replies), 0

    async def write_gatt_char(self, _uuid, _data, response=True):
        self.writes += 1
        reply = self.replies.pop(0) if self.replies else None
        if reply is not None:
            asyncio.get_running_loop().call_soon(self.link._on_notify, next(iter(ble.FROM_STRAP)), reply)


def run(replies: list, **kw):
    async def go():
        link = ble.StrapLink()
        link.client = FakeClient(link, replies)
        return await link.request(26, b"\x00", **kw), link.client.writes
    return asyncio.run(go())


def test_pending_reply_is_skipped_and_command_retried():
    pending = response(26, ble.RESULT_PENDING, b"")
    ok = response(26, 1, struct.pack("<I", 87))
    result, writes = run([pending, ok], timeout=0.5)
    assert result["result_name"] == "SUCCESS" and result["fields"]["percent"] == 87
    assert writes == 2


def test_only_pending_replies_give_none():
    pending = response(26, ble.RESULT_PENDING, b"")
    result, writes = run([pending] * 3, timeout=0.2)
    assert result is None and writes == 3


def test_first_success_needs_one_send():
    result, writes = run([response(26, 1, struct.pack("<I", 50))])
    assert result["fields"]["percent"] == 50 and writes == 1
