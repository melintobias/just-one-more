import sys

import pytest
from watchfiles import Change

import just_one_more
import just_one_more.bot as bot_module
from just_one_more import watch
from just_one_more.watch import SourceFilter


def test_restarts_for_code_and_env_only(tmp_path):
    allowed = SourceFilter(tmp_path)
    assert allowed(Change.modified, str(tmp_path / "src/just_one_more/bot.py"))
    assert allowed(Change.added, str(tmp_path / "src/just_one_more/events/new.py"))
    assert allowed(Change.modified, str(tmp_path / ".env"))
    # The bot writes these itself, so they must not restart it.
    assert not allowed(Change.modified, str(tmp_path / "just-one-more.sqlite3"))
    assert not allowed(Change.modified, str(tmp_path / "logs/just-one-more.log"))
    assert not allowed(
        Change.modified, str(tmp_path / "mutants/src/just_one_more/bot.py")
    )
    assert not allowed(Change.modified, str(tmp_path / "tests/test_bot.py"))
    assert not allowed(Change.modified, str(tmp_path / "src/README.md"))
    assert not allowed(
        Change.modified, str(tmp_path / "src/just_one_more/__pycache__/bot.py")
    )


def test_main_runs_the_bot_and_watches_the_project(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    calls = []
    monkeypatch.setattr(
        watch, "run_process", lambda *paths, **kwargs: calls.append((paths, kwargs))
    )
    watch.main()
    [(paths, kwargs)] = calls
    assert paths == (tmp_path,)
    assert kwargs["target"] == "just_one_more.bot.main"
    assert kwargs["target_type"] == "function"
    watch_filter = kwargs["watch_filter"]
    assert isinstance(watch_filter, SourceFilter)
    assert watch_filter(Change.modified, str(tmp_path / ".env"))


def test_watch_flag_starts_the_watcher(monkeypatch):
    calls = []
    monkeypatch.setattr(watch, "main", lambda: calls.append("watch"))
    monkeypatch.setattr(bot_module, "main", lambda: calls.append("bot"))
    bot_module.cli(["--watch"])
    assert calls == ["watch"]


def test_without_the_flag_the_bot_runs_once(monkeypatch):
    calls = []
    monkeypatch.setattr(watch, "main", lambda: calls.append("watch"))
    monkeypatch.setattr(bot_module, "main", lambda: calls.append("bot"))
    bot_module.cli([])
    assert calls == ["bot"]


def test_unknown_arguments_are_rejected():
    with pytest.raises(SystemExit):
        bot_module.cli(["--wach"])


def test_watch_without_watchfiles_explains_what_to_do(monkeypatch):
    # None in sys.modules makes the import fail, as if not installed.
    monkeypatch.setitem(sys.modules, "just_one_more.watch", None)
    # The import also finds an already imported submodule on its package.
    monkeypatch.delattr(just_one_more, "watch")
    with pytest.raises(
        SystemExit, match=r"^--watch needs the dev dependencies: run it with uv run\.$"
    ):
        bot_module.cli(["--watch"])


def test_help_names_the_command_and_explains_watch(capsys):
    with pytest.raises(SystemExit):
        bot_module.cli(["--help"])
    help_text = " ".join(capsys.readouterr().out.split())
    assert help_text.startswith("usage: just-one-more [-h] [--watch]")
    assert (
        "--watch restart the bot when a Python file under src/ or .env changes"
        in help_text
    )
