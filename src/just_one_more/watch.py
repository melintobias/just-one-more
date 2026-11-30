"""Runs the bot and restarts it when its code or .env changes, like nodemon.

For development: `uv run just-one-more --watch`. Needs the dev dependencies.
"""

import asyncio
import ctypes
import logging
import multiprocessing
import os
import signal
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from watchfiles import Change, DefaultFilter, awatch

from just_one_more import bot

log = logging.getLogger(__name__)

# The project folder, found from this file, so the watcher watches this
# project wherever it starts. load_dotenv() finds .env the same way, from
# bot.py upwards. DATABASE_FILE still defaults to the current folder.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
# Seconds the bot gets to log out after Ctrl+C before it is killed.
STOP_SECONDS = 5
# From <linux/prctl.h>: a signal for this process when its parent dies.
PR_SET_PDEATHSIG = 1


class SourceFilter(DefaultFilter):
    """Passes changes to Python files and folders, for the watch on src/.

    Files written into a new folder before its watch starts would be
    missed, and a moved-away folder reports only itself, so folders
    restart the bot too.

    Everything else, such as the SQLite file the bot writes on every
    press and log files, is ignored, or the bot would restart itself.
    """

    def __init__(self, root: Path) -> None:
        super().__init__()
        self.root = root
        # A deleted folder can't be checked with is_dir(), so this
        # remembers which paths are folders.
        self.folders = set((root / "src").glob("**/"))

    def __call__(self, change: Change, path: str) -> bool:
        file = Path(path)
        if file.suffix != ".py" and not self.is_folder_change(change, file):
            return False
        # Only the part inside the project, so a checkout under a folder
        # that DefaultFilter ignores, such as ~/.venv/, still restarts.
        inside = str(file.relative_to(self.root))
        # DefaultFilter ignores the change, so mutating it does nothing.
        return super().__call__(change, inside)  # pragma: no mutate

    def is_folder_change(self, change: Change, file: Path) -> bool:
        if change == Change.added and file.is_dir():
            # With the folders inside, for a folder moved in whole.
            self.folders.update(file.glob("**/"))
            return True
        if change == Change.deleted and file in self.folders:
            # Unless it is back already, as in a batch that also has it
            # added again.
            if not file.is_dir():
                self.folders = {
                    folder for folder in self.folders if not folder.is_relative_to(file)
                }
            return True
        return False


class Process(Protocol):
    def stop(self) -> None: ...


def run_bot(watcher_pid: int) -> None:
    """Runs the bot, which stops like on Ctrl+C if the watcher dies, even
    from SIGKILL, so it isn't left running on its own. Linux only."""
    if sys.platform == "linux":
        libc = ctypes.CDLL(None)
        libc.prctl(PR_SET_PDEATHSIG, signal.SIGINT)
        # The watcher may have died before prctl().
        if os.getppid() != watcher_pid:
            return
    try:
        bot.main()
    except KeyboardInterrupt:
        # Stopped before discord.py, which handles Ctrl+C itself, started.
        pass


class BotProcess:
    """The bot in a fresh process, so it loads the code and .env again.

    The watcher itself must not load .env: the bot would inherit those
    values, and load_dotenv doesn't override them.

    The bot shares the terminal, so Ctrl+C and closing the terminal reach
    it directly. ctrl_c is set after Ctrl+C, so stop() first gives the bot
    the whole STOP_SECONDS to stop by itself: a second SIGINT would cut
    its logout from Discord short.
    """

    def __init__(self, ctrl_c: threading.Event) -> None:
        self.ctrl_c = ctrl_c
        self.process = multiprocessing.get_context("spawn").Process(
            target=run_bot, args=(os.getpid(),)
        )
        self.process.start()

    def stop(self) -> None:
        if self.ctrl_c.is_set():
            # A SIGINT sent to the watcher alone still reaches the bot,
            # after this.
            self.process.join(STOP_SECONDS)
        if self.process.is_alive():
            # Like Ctrl+C, so the bot logs out of Discord cleanly.
            os.kill(self.process.pid, signal.SIGINT)
            self.process.join(STOP_SECONDS)
        if self.process.is_alive():
            self.process.kill()
        self.process.join()


async def watch_and_restart(
    root: Path, start: Callable[[], Process], debounce: int = 1600
) -> None:
    """Starts the bot, and restarts it after each change, until cancelled.

    src/ is watched recursively, which also picks up folders that a
    branch switch deletes and recreates. The project folder is watched
    on its own, only for .env, so .venv/, .git/ and mutmut's mutants/
    get no file watches. A watch on the .env file itself would be lost
    the first time an editor saves it by replacing the file.
    """
    env = root / ".env"
    changed = asyncio.Event()

    async def forward(path: Path, watch_filter, recursive: bool) -> None:
        async for changes in awatch(
            path, watch_filter=watch_filter, recursive=recursive, debounce=debounce
        ):
            names = sorted(str(Path(p).relative_to(root)) for _, p in changes)
            log.info("Restarting the bot: %s changed", ", ".join(names))
            changed.set()

    async def restart() -> None:
        while True:
            # Cleared just before the start, so changes made while the
            # last bot was stopping don't stop the new one at once. The
            # new one loads them anyway.
            changed.clear()
            process = start()
            try:
                await changed.wait()
            finally:
                await asyncio.to_thread(process.stop)

    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(forward(root / "src", SourceFilter(root), recursive=True))
        tasks.create_task(
            forward(root, lambda change, path: Path(path) == env, recursive=False)
        )
        tasks.create_task(restart())


def main(root: Path = PROJECT_ROOT) -> None:
    if sys.platform == "win32":
        # It stops the bot with signals, which Windows doesn't have.
        raise SystemExit("--watch doesn't work on Windows.")
    if not (root / "src").is_dir():
        raise SystemExit(
            f"--watch needs the project's source: {root / 'src'} doesn't exist."
            " Run it from a checkout of the project, with uv run."
        )
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("[watch] %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    try:
        asyncio.run(run_until_stopped(root))
    except (KeyboardInterrupt, asyncio.CancelledError):
        # Stopping the loop stopped the bot.
        pass


async def run_until_stopped(root: Path) -> None:
    """watch_and_restart(), until Ctrl+C or SIGTERM, as from kill or an
    IDE, so the bot is stopped too, not left running on its own."""
    task = asyncio.current_task()
    assert task is not None
    loop = asyncio.get_running_loop()
    ctrl_c = threading.Event()

    def on_ctrl_c() -> None:
        ctrl_c.set()
        task.cancel()

    loop.add_signal_handler(signal.SIGINT, on_ctrl_c)
    loop.add_signal_handler(signal.SIGTERM, task.cancel)
    await watch_and_restart(root, lambda: BotProcess(ctrl_c))
