import logging
import re
from logging.handlers import RotatingFileHandler

import pytest

from just_one_more.bot import setup_log_file
from just_one_more.logfile import open_log_file

MB = 1024 * 1024


@pytest.fixture
def root_handlers():
    """Removes and closes any handlers a test adds to the root logger."""
    root = logging.getLogger()
    before = list(root.handlers)
    yield root
    for handler in root.handlers[:]:
        if handler not in before:
            root.removeHandler(handler)
            handler.close()


def write(handler, name, message, level=logging.INFO):
    handler.handle(logging.LogRecord(name, level, __file__, 1, message, None, None))


def test_writes_formatted_lines_and_creates_the_folder(tmp_path):
    path = tmp_path / "logs" / "nested" / "bot.log"
    handler = open_log_file(str(path), MB, 5)
    write(handler, "just_one_more.bot", "pressed, 0 -> 1 ✓")
    handler.close()
    text = path.read_text(encoding="utf-8")
    assert "[INFO    ] just_one_more.bot: pressed, 0 -> 1 ✓" in text


def test_appends_across_restarts(tmp_path):
    path = tmp_path / "bot.log"
    for message in ("first run", "second run"):
        handler = open_log_file(str(path), MB, 5)
        write(handler, "x", message)
        handler.close()
    assert path.read_text().count("run") == 2


def test_rotates_by_size_and_keeps_backups(tmp_path):
    path = tmp_path / "bot.log"
    handler = open_log_file(str(path), 1024, 2)
    for i in range(100):
        write(handler, "x", f"line {i} " + "x" * 50)
    handler.close()
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "bot.log",
        "bot.log.1",
        "bot.log.2",
    ]
    assert path.stat().st_size <= 1100


def test_folder_as_path_fails_clearly(tmp_path):
    with pytest.raises(SystemExit, match="is a folder"):
        open_log_file(str(tmp_path), MB, 5)


def test_unwritable_path_fails_clearly(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    with pytest.raises(SystemExit, match="Can't open LOG_FILE"):
        open_log_file(str(blocker / "bot.log"), MB, 5)


def test_off_by_default(monkeypatch, root_handlers):
    monkeypatch.delenv("LOG_FILE", raising=False)
    before = list(root_handlers.handlers)
    setup_log_file()
    assert root_handlers.handlers == before


def test_gets_game_and_discord_logs(monkeypatch, tmp_path, root_handlers, caplog):
    path = tmp_path / "bot.log"
    monkeypatch.setenv("LOG_FILE", str(path))
    setup_log_file()
    # caplog puts the level back after the test.
    caplog.set_level("DEBUG", logger="just_one_more")
    logging.getLogger("just_one_more.bot").debug("game event")
    logging.getLogger("discord.client").warning("discord event")
    text = path.read_text()
    assert "game event" in text and "discord event" in text


@pytest.mark.parametrize(
    "settings, error",
    [
        ({"LOG_FILE_BACKUP_COUNT": "1.5"}, "whole number"),
        ({"LOG_FILE_BACKUP_COUNT": "0"}, "at least 1"),
        ({"LOG_FILE_BACKUP_COUNT": "1e12"}, "between 0 and 1000"),
        ({"LOG_FILE_MAX_MEGABYTES": "-1"}, "0 or more"),
    ],
)
def test_bad_rotation_settings_fail(
    monkeypatch, tmp_path, root_handlers, settings, error
):
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "bot.log"))
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(SystemExit, match=error):
        setup_log_file()


def test_no_rotation_allows_zero_backups(monkeypatch, tmp_path, root_handlers):
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "bot.log"))
    monkeypatch.setenv("LOG_FILE_MAX_MEGABYTES", "0")
    monkeypatch.setenv("LOG_FILE_BACKUP_COUNT", "0")
    setup_log_file()
    handler = root_handlers.handlers[-1]
    assert isinstance(handler, RotatingFileHandler)
    assert handler.maxBytes == 0
    logging.getLogger("discord.client").warning("written")
    assert "written" in (tmp_path / "bot.log").read_text()


def test_tiny_size_still_rotates(monkeypatch, tmp_path, root_handlers):
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "bot.log"))
    monkeypatch.setenv("LOG_FILE_MAX_MEGABYTES", "0.0000001")
    setup_log_file()
    handler = root_handlers.handlers[-1]
    assert handler.maxBytes == 1


def test_error_without_a_reason_code_still_explains(monkeypatch, tmp_path):
    def fail(*args, **kwargs):
        raise OSError("disk went away")

    monkeypatch.setattr("just_one_more.logfile.RotatingFileHandler", fail)
    with pytest.raises(SystemExit, match="disk went away"):
        open_log_file(str(tmp_path / "bot.log"), MB, 5)


def test_file_is_utf8_with_second_precision_timestamps(tmp_path):
    path = tmp_path / "bot.log"
    handler = open_log_file(str(path), MB, 5)
    assert handler.encoding == "utf-8"
    write(handler, "x", "hello")
    handler.close()
    line = path.read_text(encoding="utf-8")
    assert re.match(r"^\[\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\] \[INFO    \] x: hello$", line)


def test_rotation_settings_reach_the_handler(monkeypatch, tmp_path, root_handlers):
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "bot.log"))
    monkeypatch.setenv("LOG_FILE_MAX_MEGABYTES", "2")
    monkeypatch.setenv("LOG_FILE_BACKUP_COUNT", "3")
    setup_log_file()
    handler = root_handlers.handlers[-1]
    assert (handler.maxBytes, handler.backupCount) == (2 * 1024 * 1024, 3)
