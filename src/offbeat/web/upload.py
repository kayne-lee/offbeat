"""Receiving a WHOOP export uploaded from the dashboard.

The upload is streamed to a temporary file (never kept, never executed), checked to be a plain zip that holds a
WHOOP export, and only then handed to the same importer `offbeat import` uses."""
from __future__ import annotations

import os
import tempfile
import zipfile
from pathlib import Path
from typing import BinaryIO

from ..whoop_export import FILES, MAX_UNZIPPED, ExportError, ExportSizeError, import_export, read_export

MAX_UPLOAD = 50 * 1024 * 1024      # a year of WHOOP export is a few MB
ZIP_TYPES = {"", "application/zip", "application/x-zip-compressed", "application/x-zip", "application/octet-stream",
             "multipart/x-zip"}


class UploadError(ValueError):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


NOT_EXPORT = ("That doesn't look like a WHOOP data export. Choose the my_whoop_data_….zip file WHOOP emailed you "
              "(not a folder or a single CSV).")


def check_request(length: str | None, content_type: str | None, filename: str | None) -> int:
    """Validate the request before reading the body. Returns the body length."""
    if length is None:
        raise UploadError("The upload has no Content-Length.", 411)
    try:
        n = int(length)
    except ValueError:
        raise UploadError("Bad Content-Length.") from None
    if n <= 0:
        raise UploadError("The file is empty.")
    if n > MAX_UPLOAD:
        raise UploadError(f"The file is {n / 1e6:.0f} MB; a WHOOP export is much smaller (limit "
                          f"{MAX_UPLOAD // 1024 // 1024} MB).", 413)
    ctype = (content_type or "").split(";")[0].strip().lower()
    if ctype not in ZIP_TYPES:
        raise UploadError(NOT_EXPORT, 415)
    if filename and not filename.lower().endswith(".zip"):
        raise UploadError(NOT_EXPORT, 415)
    return n


def receive(body: BinaryIO, length: int, directory: str | None = None) -> Path:
    """Copy exactly `length` bytes of the request body to a private temporary file."""
    fd, name = tempfile.mkstemp(prefix="offbeat-upload-", suffix=".zip", dir=directory)
    path = Path(name)
    try:
        with os.fdopen(fd, "wb") as f:
            left = length
            while left:
                chunk = body.read(min(left, 1 << 20))
                if not chunk:
                    raise UploadError("The upload was cut off before the whole file arrived.")
                f.write(chunk)
                left -= len(chunk)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


def validate_zip(path: Path) -> None:
    """A real zip, unencrypted, with physiological_cycles.csv, and not absurdly large once unpacked."""
    with open(path, "rb") as f:
        if f.read(4) not in (b"PK\x03\x04", b"PK\x05\x06"):
            raise UploadError(NOT_EXPORT, 415)
    try:
        with zipfile.ZipFile(path) as z:
            infos = [i for i in z.infolist() if not i.is_dir()]
            wanted = [i for i in infos if Path(i.filename).name in FILES]
            if not any(Path(i.filename).name == "physiological_cycles.csv" for i in wanted):
                raise UploadError("The zip has no physiological_cycles.csv, so it isn't a WHOOP data export.")
            if any(i.flag_bits & 0x1 for i in wanted):
                raise UploadError("The zip is password-protected; upload the export exactly as WHOOP sent it.")
            if sum(i.file_size for i in wanted) > MAX_UNZIPPED:
                raise UploadError("The export unpacks to more than "
                                  f"{MAX_UNZIPPED // 1024 // 1024} MB, which is far more than a WHOOP export holds.", 413)
    except zipfile.BadZipFile:
        raise UploadError(NOT_EXPORT, 415) from None


def import_upload(path: Path, store=None) -> dict:
    """Import (or, with no store, just read: demo mode) a validated upload. Returns what was found."""
    validate_zip(path)
    try:
        if store is None:
            data = read_export(path, max_unzipped=MAX_UNZIPPED)
            counts = {FILES[name][0]: len(rows) for name, rows in data.items()}
            starts = sorted(r["Cycle start time"][:10] for r in data["physiological_cycles.csv"]
                            if r.get("Cycle start time"))
            first, last = (starts[0], starts[-1]) if starts else (None, None)
        else:
            result = import_export(store, path, max_unzipped=MAX_UNZIPPED)
            counts, first, last = result.counts, result.first, result.last
    except ExportSizeError as e:
        raise UploadError(str(e), 413) from None
    except ExportError as e:
        raise UploadError(str(e)) from None
    except (UnicodeDecodeError, zipfile.BadZipFile, KeyError) as e:
        raise UploadError(f"Couldn't read the export: {e}") from None
    return {"counts": counts, "first": first, "last": last, "saved": store is not None}
