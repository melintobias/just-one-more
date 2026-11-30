"""Runs the bot and restarts it when its code or .env changes, like nodemon.

For development: `uv run just-one-more --watch`. Needs the dev dependencies.
"""

from pathlib import Path

from watchfiles import Change, DefaultFilter, run_process

# The project folder, found from this file so the watcher works from any
# folder. load_dotenv() finds .env the same way, from bot.py upwards.
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class SourceFilter(DefaultFilter):
    """Passes changes to Python files under src/ and to .env.

    Everything else, such as the SQLite file the bot writes on every
    press and log files, is ignored, or the bot would restart itself.
    """

    def __init__(self, root: Path) -> None:
        super().__init__()
        self.src = root / "src"
        self.env = root / ".env"

    def __call__(self, change: Change, path: str) -> bool:
        file = Path(path)
        if file == self.env:
            return True
        return (
            file.suffix == ".py"
            and file.is_relative_to(self.src)
            # DefaultFilter ignores the change, so mutating it does nothing.
            and super().__call__(change, path)  # pragma: no mutate
        )


def watched_folders(root: Path) -> list[Path]:
    """The project folder itself, for .env, and every folder under src/.

    Each is watched on its own, not recursively, so the large folders
    in the project, such as .venv/, .git/ and mutmut's mutants/, get no
    file watches at all. A folder added under src/ is only watched after
    the watcher restarts.
    """
    folders = [root, root / "src"]
    folders += sorted(
        path
        for path in (root / "src").rglob("*")
        if path.is_dir() and "__pycache__" not in path.parts
    )
    return folders


def main(root: Path = PROJECT_ROOT) -> None:
    if not (root / "src").is_dir():
        raise SystemExit(
            f"--watch needs the project's source: {root / 'src'} doesn't exist."
            " Run it from a checkout of the project, with uv run."
        )
    # The bot runs in a fresh process each time, so it reloads both the
    # code and .env. The watcher itself must not load .env: the child
    # would inherit those values, and load_dotenv doesn't override them.
    run_process(
        *watched_folders(root),
        target="just_one_more.bot.main",
        target_type="function",
        watch_filter=SourceFilter(root),
        recursive=False,
    )
