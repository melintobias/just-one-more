import builtins
import re
import sys
import types
from pathlib import Path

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
    # Folders under src/, so the watcher can watch new ones.
    assert allowed(Change.added, str(tmp_path / "src/just_one_more/newpkg"))
    assert allowed(Change.deleted, str(tmp_path / "src/just_one_more/events"))
    assert not allowed(Change.added, str(tmp_path / "logs"))
    assert not allowed(Change.added, str(tmp_path / "src/just_one_more/__pycache__"))
    assert not allowed(
        Change.modified, str(tmp_path / "src/just_one_more/__pycache__/bot.py")
    )


def test_a_checkout_under_an_ignored_folder_still_restarts(tmp_path):
    root = tmp_path / ".venv/projects/just-one-more"
    allowed = SourceFilter(root)
    assert allowed(Change.modified, str(root / "src/just_one_more/bot.py"))
    assert not allowed(Change.modified, str(root / "src/.venv/bot.py"))


def test_only_folder_changes_stop_the_watcher(tmp_path):
    watch.stop_if_folders_changed(
        tmp_path,
        {
            (Change.modified, str(tmp_path / "src/pkg/bot.py")),
            (Change.modified, str(tmp_path / ".env")),
        },
    )
    with pytest.raises(watch.FoldersChanged, match="events"):
        watch.stop_if_folders_changed(
            tmp_path,
            {
                (Change.modified, str(tmp_path / "src/pkg/bot.py")),
                (Change.added, str(tmp_path / "src/pkg/events")),
            },
        )


def test_a_new_folder_restarts_the_watcher_with_it(monkeypatch, tmp_path):
    make_project(tmp_path)
    calls = []

    def run_process(*paths, callback, **kwargs):
        calls.append(paths)
        if len(calls) == 1:
            (tmp_path / "src/pkg/new").mkdir()
            callback({(Change.added, str(tmp_path / "src/pkg/new"))})
        else:
            # Ctrl+C makes run_process return.
            callback({(Change.modified, str(tmp_path / "src/pkg/bot.py"))})

    monkeypatch.setattr(watch, "run_process", run_process)
    watch.main(tmp_path)
    assert len(calls) == 2
    assert tmp_path / "src/pkg/new" not in calls[0]
    assert tmp_path / "src/pkg/new" in calls[1]


def make_project(root):
    for folder in ["src/pkg/events", "src/pkg/__pycache__", ".venv/lib", "mutants/src"]:
        (root / folder).mkdir(parents=True)


def test_main_runs_the_bot_and_watches_the_project(monkeypatch, tmp_path):
    make_project(tmp_path)
    calls = []
    monkeypatch.setattr(
        watch, "run_process", lambda *paths, **kwargs: calls.append((paths, kwargs))
    )
    watch.main(tmp_path)
    [(paths, kwargs)] = calls
    assert paths == (
        tmp_path,
        tmp_path / "src",
        tmp_path / "src/pkg",
        tmp_path / "src/pkg/events",
    )
    # Not recursive, so .venv/ and mutants/ get no file watches.
    assert kwargs["recursive"] is False
    assert kwargs["target"] == "just_one_more.bot.main"
    assert kwargs["target_type"] == "function"
    watch_filter = kwargs["watch_filter"]
    assert isinstance(watch_filter, SourceFilter)
    assert watch_filter(Change.modified, str(tmp_path / ".env"))
    with pytest.raises(watch.FoldersChanged):
        kwargs["callback"]({(Change.added, str(tmp_path / "src/pkg/new"))})


def test_main_watches_this_project_from_any_folder(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    calls = []
    monkeypatch.setattr(
        watch, "run_process", lambda *paths, **kwargs: calls.append(paths)
    )
    watch.main()
    [paths] = calls
    root = Path(bot_module.__file__).resolve().parents[2]
    assert paths[0] == root
    assert root / "src/just_one_more/events" in paths


def test_main_without_a_src_folder_explains_what_to_do(monkeypatch, tmp_path):
    monkeypatch.setattr(watch, "run_process", lambda *paths, **kwargs: None)
    with pytest.raises(
        SystemExit,
        match=(
            rf"^--watch needs the project's source: {re.escape(str(tmp_path / 'src'))}"
            r" doesn't exist\. Run it from a checkout of the project, with uv run\.$"
        ),
    ):
        watch.main(tmp_path)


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


@pytest.fixture
def fresh_watch_import(monkeypatch):
    """Makes cli() import just_one_more.watch again, as on a first run."""
    monkeypatch.delitem(sys.modules, "just_one_more.watch")
    # The import also finds an already imported submodule on its package.
    monkeypatch.delattr(just_one_more, "watch")


def test_watch_without_watchfiles_explains_what_to_do(monkeypatch, fresh_watch_import):
    # None in sys.modules makes the import fail, as if not installed.
    monkeypatch.setitem(sys.modules, "watchfiles", None)
    with pytest.raises(
        SystemExit,
        match=(
            r"^--watch needs the dev dependencies: install them with"
            r" uv sync, without --no-dev\.$"
        ),
    ):
        bot_module.cli(["--watch"])


def test_a_broken_watchfiles_install_explains_what_to_do(
    monkeypatch, fresh_watch_import
):
    def broken_import(name, *args, **kwargs):
        if name == "watchfiles":
            raise ModuleNotFoundError(
                "No module named 'watchfiles._rust_notify'",
                name="watchfiles._rust_notify",
            )
        return real_import(name, *args, **kwargs)

    real_import = builtins.__import__
    monkeypatch.setattr(builtins, "__import__", broken_import)
    with pytest.raises(SystemExit, match="dev dependencies"):
        bot_module.cli(["--watch"])


def test_a_module_named_like_watchfiles_isnt_mistaken_for_it(
    monkeypatch, fresh_watch_import
):
    monkeypatch.setitem(sys.modules, "watchfilesx", None)
    monkeypatch.setitem(sys.modules, "just_one_more.watch", None)

    def import_watchfilesx(name, *args, **kwargs):
        if name == "just_one_more" and args[2] == ("watch",):
            import watchfilesx  # noqa: F401
        return real_import(name, *args, **kwargs)

    real_import = builtins.__import__
    monkeypatch.setattr(builtins, "__import__", import_watchfilesx)
    with pytest.raises(ModuleNotFoundError, match="watchfilesx"):
        bot_module.cli(["--watch"])


def test_other_import_errors_in_the_watcher_show(monkeypatch, fresh_watch_import):
    # Installed, but missing something watch.py imports from it.
    monkeypatch.setitem(sys.modules, "watchfiles", types.ModuleType("watchfiles"))
    with pytest.raises(ImportError, match="cannot import name"):
        bot_module.cli(["--watch"])


def test_a_missing_module_other_than_watchfiles_shows(monkeypatch, fresh_watch_import):
    monkeypatch.setitem(sys.modules, "just_one_more.watch", None)
    with pytest.raises(ModuleNotFoundError):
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
