import json
import logging

import pytest

from offbeat.cli import main
from offbeat.log import configure_logging, resolve_log_path


@pytest.fixture(autouse=True)
def _reset_offbeat_logger():
    yield
    logger = logging.getLogger("offbeat")
    for h in list(logger.handlers):
        logger.removeHandler(h)
        try:
            h.close()
        except Exception:
            pass
    logger.setLevel(logging.NOTSET)


def test_configure_logging_writes_to_rotating_file(tmp_path, monkeypatch):
    monkeypatch.delenv("OFFBEAT_LOG", raising=False)
    monkeypatch.delenv("OFFBEAT_LOG_LEVEL", raising=False)
    log_path = tmp_path / "offbeat.log"
    active = configure_logging(verbosity=0, log_file=log_path)
    assert active == log_path

    logger = logging.getLogger("offbeat.test")
    logger.info("operational event ok")
    logger.debug("debug hidden at info")

    text = log_path.read_text(encoding="utf-8")
    assert "operational event ok" in text
    assert "debug hidden at info" not in text


def test_verbose_logging_never_pollutes_json_stdout(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("OFFBEAT_LOG", raising=False)
    monkeypatch.delenv("OFFBEAT_LOG_LEVEL", raising=False)
    db = tmp_path / "t.db"
    log_path = tmp_path / "cli.log"

    rc = main(["--db", str(db), "-vv", "--log-file", str(log_path), "status", "--offline", "--json"])
    assert rc == 0

    captured = capsys.readouterr()
    doc = json.loads(captured.out)
    assert doc["ok"] is True and doc["command"] == "status"
    assert "Running CLI command=status" in captured.err
    assert "Running CLI command=status" in log_path.read_text(encoding="utf-8")


def test_resolve_log_path_respects_disable_and_db_dir(tmp_path, monkeypatch):
    monkeypatch.delenv("OFFBEAT_LOG", raising=False)
    assert resolve_log_path(log_file="none") is None
    assert resolve_log_path(db_path=tmp_path / "custom.db") == tmp_path / "offbeat.log"

    monkeypatch.setenv("OFFBEAT_LOG", "off")
    assert resolve_log_path(db_path=tmp_path / "custom.db") is None


def test_unwritable_log_path_degrades_gracefully(tmp_path, monkeypatch):
    monkeypatch.delenv("OFFBEAT_LOG", raising=False)
    monkeypatch.delenv("OFFBEAT_LOG_LEVEL", raising=False)
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("file", encoding="utf-8")
    active = configure_logging(verbosity=0, log_file=blocker / "offbeat.log")
    assert active is None
    logging.getLogger("offbeat.test").info("still safe without file handler")
