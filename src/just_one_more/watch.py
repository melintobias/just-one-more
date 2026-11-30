"""Runs the bot and restarts it when its code or .env changes, like nodemon.

For development: `uv run just-one-more --watch`. Needs the dev dependencies.
"""

import logging
from collections.abc import Iterable
from pathlib import Path

from watchfiles import Change, DefaultFilter, run_process

log = logging.getLogger(__name__)

# The project folder, found from this file, so the watcher watches this
# project wherever it starts. load_dotenv() finds .env the same way, from
# bot.py upwards. DATABASE_FILE still defaults to the current folder.
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class FoldersChanged(Exception):
    """A folder under src/ was added or removed, so the list of watched
    folders is out of date."""


class SourceFilter(DefaultFilter):
    """Passes changes to Python files and folders under src/, and to .env.

    Everything else, such as the SQLite file the bot writes on every
    press and log files, is ignored, or the bot would restart itself.
    """

    def __init__(self, root: Path) -> None:
        super().__init__()
        self.root = root
        self.src = root / "src"
        self.env = root / ".env"

    def __call__(self, change: Change, path: str) -> bool:
        file = Path(path)
        if file == self.env:
            return True
        if not file.is_relative_to(self.src):
            return False
        # Only the part inside the project, so a checkout under a folder
        # such as ~/.venv/ still restarts.
        inside = str(file.relative_to(self.root))
        # Folders have no suffix. A deleted one can't be checked with
        # is_dir(), so anything without a suffix counts as a folder.
        if file.suffix not in (".py", ""):
            return False
        # DefaultFilter ignores the change, so mutating it does nothing.
        return super().__call__(change, inside)  # pragma: no mutate


def watched_folders(root: Path) -> list[Path]:
    """The project folder itself, for .env, and every folder under src/.

    Each is watched on its own, not recursively, so the large folders
    in the project, such as .venv/, .git/ and mutmut's mutants/, get no
    file watches at all.
    """
    folders = [root, root / "src"]
    folders += sorted(
        path
        for path in (root / "src").rglob("*")
        if path.is_dir() and "__pycache__" not in path.parts
    )
    return folders


def stop_if_folders_changed(root: Path, changes: Iterable[tuple[Change, str]]) -> None:
    """Raises FoldersChanged when a change isn't to a Python file or .env,
    which, after SourceFilter, means a folder under src/."""
    for _, path in changes:
        file = Path(path)
        if file.suffix != ".py" and file != root / ".env":
            raise FoldersChanged(path)


def main(root: Path = PROJECT_ROOT) -> None:
    if not (root / "src").is_dir():
        raise SystemExit(
            f"--watch needs the project's source: {root / 'src'} doesn't exist."
            " Run it from a checkout of the project, with uv run."
        )
    # The bot runs in a fresh process each time, so it reloads both the
    # code and .env. The watcher itself must not load .env: the child
    # would inherit those values, and load_dotenv doesn't override them.
    while True:
        try:
            run_process(
                *watched_folders(root),
                target="just_one_more.bot.main",
                target_type="function",
                watch_filter=SourceFilter(root),
                recursive=False,
                # Raising here stops the bot, so it starts again below,
                # watching the folders as they are now. That covers
                # folders that a branch switch deletes and recreates.
                callback=lambda changes: stop_if_folders_changed(root, changes),
            )
            return
        except FoldersChanged as change:
            log.info("%s changed; restarting the watcher", change)
