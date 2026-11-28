"""Optional log file, rotated by size so it can't fill the disk."""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

FORMAT = "[{asctime}] [{levelname:<8}] {name}: {message}"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def open_log_file(
    path: str, max_megabytes: float, backup_count: int
) -> logging.Handler:
    """Opens the log file, creating its folder, and returns its handler.

    When the file reaches max_megabytes it is renamed to <file>.1 (older
    copies shift to .2, .3 and so on, up to backup_count) and a new file
    starts. A max_megabytes of 0 turns rotation off.

    Fails at startup with a clear message rather than when the first
    line is written.
    """
    file = Path(path).expanduser()
    if file.is_dir():
        raise SystemExit(f"LOG_FILE is a folder, not a file: {file}")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            file,
            maxBytes=int(max_megabytes * 1024 * 1024),
            backupCount=backup_count,
            encoding="utf-8",
        )
    except OSError as error:
        raise SystemExit(f"Can't open LOG_FILE {file}: {error.strerror}") from None
    handler.setFormatter(logging.Formatter(FORMAT, DATE_FORMAT, style="{"))
    return handler
