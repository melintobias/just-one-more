"""Runs the bot and restarts it when its code or .env changes, like nodemon.

For development: `uv run just-one-more --watch`. Needs the dev dependencies.
"""

from pathlib import Path

from watchfiles import Change, DefaultFilter, run_process


class SourceFilter(DefaultFilter):
    """Passes changes to Python files under src/ and to .env.

    Everything else, such as the SQLite file the bot writes on every
    press, log files and mutmut's mutants/ copy, is ignored, or the bot
    would restart itself.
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


def main() -> None:
    root = Path.cwd()
    # The bot runs in a fresh process each time, so it reloads both the
    # code and .env. The watcher itself must not load .env: the child
    # would inherit those values, and load_dotenv doesn't override them.
    run_process(
        root,
        target="just_one_more.bot.main",
        target_type="function",
        watch_filter=SourceFilter(root),
    )
