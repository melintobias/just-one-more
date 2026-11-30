import asyncio
import builtins
import functools
import logging
import os
import re
import shutil
import signal
import sys
import threading
import time
import types
from pathlib import Path

import pytest
from watchfiles import Change

import just_one_more
import just_one_more.bot as bot_module
from just_one_more import watch
from just_one_more.watch import SourceFilter


def test_the_filter_passes_python_files_and_folders(tmp_path):
    (tmp_path / "src/old").mkdir(parents=True)
    allowed = SourceFilter(tmp_path)
    (tmp_path / "src/pkg/__pycache__").mkdir(parents=True)
    assert allowed(Change.added, str(tmp_path / "src/pkg"))
    assert not allowed(Change.modified, str(tmp_path / "src/pkg"))
    assert not allowed(Change.added, str(tmp_path / "src/pkg/__pycache__"))
    # Folders it saw, from the start or when they were added.
    assert allowed(Change.deleted, str(tmp_path / "src/old"))
    shutil.rmtree(tmp_path / "src/pkg")
    assert allowed(Change.deleted, str(tmp_path / "src/pkg"))
    # Only once, until they are added again.
    assert not allowed(Change.deleted, str(tmp_path / "src/pkg"))
    # Files without a suffix, such as vim's write test.
    assert not allowed(Change.deleted, str(tmp_path / "src/4913"))
    assert not allowed(Change.deleted, str(tmp_path / "src/gone.md"))
    assert not allowed(Change.added, str(tmp_path / "src/notes"))
    assert allowed(Change.modified, str(tmp_path / "src/just_one_more/bot.py"))
    assert allowed(Change.added, str(tmp_path / "src/just_one_more/events/new.py"))
    assert not allowed(Change.modified, str(tmp_path / "src/README.md"))
    assert not allowed(Change.added, str(tmp_path / "src/just_one_more/4913"))
    assert not allowed(
        Change.modified, str(tmp_path / "src/just_one_more/__pycache__/bot.py")
    )


def test_the_filter_keeps_track_of_folders(tmp_path):
    (tmp_path / "src/pkg").mkdir(parents=True)
    allowed = SourceFilter(tmp_path)
    # A folder moved in whole, with a folder inside.
    (tmp_path / "src/pkg/moved/inner").mkdir(parents=True)
    assert allowed(Change.added, str(tmp_path / "src/pkg/moved"))
    assert allowed(Change.deleted, str(tmp_path / "src/pkg/moved/inner"))
    # Deleting a folder forgets the folders inside it too.
    (tmp_path / "src/pkg/moved/inner").rmdir()
    (tmp_path / "src/pkg/moved").rmdir()
    (tmp_path / "src/pkg/other").mkdir()
    assert allowed(Change.added, str(tmp_path / "src/pkg/other"))
    assert allowed(Change.deleted, str(tmp_path / "src/pkg/moved"))
    assert not allowed(Change.deleted, str(tmp_path / "src/pkg/moved/inner"))
    assert allowed(Change.deleted, str(tmp_path / "src/pkg/other")) is True
    # A folder deleted and back in the same batch is still known.
    assert allowed(Change.deleted, str(tmp_path / "src/pkg"))
    assert allowed(Change.deleted, str(tmp_path / "src/pkg"))


def test_a_checkout_under_an_ignored_folder_still_restarts(tmp_path):
    root = tmp_path / ".venv/projects/just-one-more"
    allowed = SourceFilter(root)
    assert allowed(Change.modified, str(root / "src/just_one_more/bot.py"))
    assert not allowed(Change.modified, str(root / "src/.venv/bot.py"))


class FakeProcess:
    def __init__(self, runs):
        self.stopped = False
        runs.append(self)

    def stop(self):
        self.stopped = True


@pytest.fixture
def project(tmp_path):
    (tmp_path / "src/pkg/events").mkdir(parents=True)
    (tmp_path / "src/pkg/bot.py").write_text("")
    (tmp_path / "src/pkg/events/dice.py").write_text("")
    return tmp_path


def runs_async(test):
    """Runs an async test with asyncio.run, as the other tests do."""

    @functools.wraps(test)
    def run(*args, **kwargs):
        asyncio.run(test(*args, **kwargs))

    return run


class Watcher:
    """watch_and_restart() on a project, with a FakeProcess for the bot."""

    def __init__(self, root):
        self.root = root
        self.runs = []

    async def __aenter__(self):
        self.task = asyncio.create_task(
            watch.watch_and_restart(
                self.root, lambda: FakeProcess(self.runs), debounce=50
            )
        )
        await self.wait_for_runs(1)
        # Give the file watches time to start.
        await asyncio.sleep(0.5)
        return self

    async def __aexit__(self, *exc):
        self.task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await self.task

    async def wait_for_runs(self, count):
        async with asyncio.timeout(5):
            while len(self.runs) < count and not self.task.done():
                await asyncio.sleep(0.02)
        # Long enough for a change to cause a restart it shouldn't.
        await asyncio.sleep(0.4)
        assert len(self.runs) == count


@runs_async
async def test_a_python_change_restarts_the_bot(project, caplog):
    caplog.set_level(logging.INFO, "just_one_more.watch")
    async with Watcher(project) as watcher:
        (project / "src/pkg/bot.py").write_text("x = 1")
        await watcher.wait_for_runs(2)
        assert watcher.runs[0].stopped
        assert not watcher.runs[1].stopped
    assert watcher.runs[1].stopped
    assert "Restarting the bot: src/pkg/bot.py changed" in caplog.messages


@runs_async
async def test_other_files_dont_restart_the_bot(project):
    async with Watcher(project) as watcher:
        # The bot writes these itself.
        (project / "just-one-more.sqlite3").write_text("x")
        (project / "logs").mkdir()
        (project / "logs/just-one-more.log").write_text("x")
        (project / "src/README.md").write_text("x")
        (project / "tests").mkdir()
        (project / "tests/test_bot.py").write_text("x")
        await watcher.wait_for_runs(1)


@runs_async
async def test_a_change_while_the_bot_stops_doesnt_restart_it_again(project):
    root = project

    class SlowProcess(FakeProcess):
        def stop(self):
            # As a formatter writing more files while the bot logs out.
            (root / "src/pkg/events/dice.py").write_text("x = 2")
            time.sleep(0.4)
            super().stop()

    runs = []
    task = asyncio.create_task(
        watch.watch_and_restart(root, lambda: SlowProcess(runs), debounce=50)
    )
    try:
        await asyncio.sleep(0.5)
        (root / "src/pkg/bot.py").write_text("x = 1")
        async with asyncio.timeout(5):
            while len(runs) < 2:
                await asyncio.sleep(0.02)
        await asyncio.sleep(0.5)
        assert len(runs) == 2
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


@runs_async
async def test_each_save_of_env_restarts_the_bot(project):
    async with Watcher(project) as watcher:
        for count, value in enumerate(["a", "b", "c"], start=2):
            # Editors often save by replacing the file.
            (project / ".env.new").write_text(value)
            os.replace(project / ".env.new", project / ".env")
            await watcher.wait_for_runs(count)


@runs_async
async def test_a_recreated_folder_is_still_watched(project):
    events = project / "src/pkg/events"
    async with Watcher(project) as watcher:
        # As a branch switch does.
        shutil.rmtree(events)
        await watcher.wait_for_runs(2)
        events.mkdir()
        (events / "dice.py").write_text("")
        await watcher.wait_for_runs(3)
        (events / "dice.py").write_text("x = 1")
        await watcher.wait_for_runs(4)


def test_src_is_watched_recursively_and_the_project_only_for_env(monkeypatch, tmp_path):
    watches = []

    async def awatch(path, **kwargs):
        watches.append((path, kwargs))
        await asyncio.Event().wait()
        yield set()

    monkeypatch.setattr(watch, "awatch", awatch)

    async def run():
        task = asyncio.create_task(
            watch.watch_and_restart(tmp_path, lambda: FakeProcess([]))
        )
        async with asyncio.timeout(5):
            while len(watches) < 2 and not task.done():
                await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    [(src, src_options), (root, root_options)] = watches
    assert (src, src_options["recursive"]) == (tmp_path / "src", True)
    assert isinstance(src_options["watch_filter"], SourceFilter)
    assert (root, root_options["recursive"]) == (tmp_path, False)
    env_only = root_options["watch_filter"]
    assert env_only(Change.modified, str(tmp_path / ".env"))
    assert not env_only(Change.modified, str(tmp_path / "just-one-more.sqlite3"))
    # watchfiles' default: waits for a burst of changes to settle.
    assert src_options["debounce"] == root_options["debounce"] == 1600


def test_main_runs_the_watcher_on_the_project(monkeypatch, capsys):
    monkeypatch.setattr(watch.log, "handlers", [])
    calls = []

    async def watch_and_restart(root, start):
        calls.append((root, start))
        watch.log.info("Restarting the bot: x changed")

    monkeypatch.setattr(watch, "watch_and_restart", watch_and_restart)
    monkeypatch.setattr(watch, "BotProcess", lambda ctrl_c: ("bot", ctrl_c.is_set()))
    watch.main()
    [(root, start)] = calls
    assert root == Path(bot_module.__file__).resolve().parents[2]
    assert start() == ("bot", False)
    assert capsys.readouterr().err == "[watch] Restarting the bot: x changed\n"


def test_ctrl_c_stops_the_watcher_quietly(monkeypatch, tmp_path):
    monkeypatch.setattr(watch.log, "handlers", [])
    (tmp_path / "src").mkdir()

    async def watch_and_restart(root, start):
        raise KeyboardInterrupt

    monkeypatch.setattr(watch, "watch_and_restart", watch_and_restart)
    watch.main(tmp_path)


class FakeLibc:
    def __init__(self, calls):
        self.calls = calls

    def prctl(self, option, value):
        self.calls.append(("prctl", option, value))


def run_bot(monkeypatch, platform, parent):
    calls = []
    monkeypatch.setattr(watch.sys, "platform", platform)
    monkeypatch.setattr(
        watch.ctypes,
        "CDLL",
        lambda name: calls.append(("CDLL", name)) or FakeLibc(calls),
    )
    monkeypatch.setattr(watch.os, "getppid", lambda: parent)
    monkeypatch.setattr(bot_module, "main", lambda: calls.append("main"))
    watch.run_bot(1234)
    return calls


def test_the_bot_stops_when_the_watcher_dies(monkeypatch):
    assert run_bot(monkeypatch, "linux", parent=1234) == [
        ("CDLL", None),
        ("prctl", 1, signal.SIGINT),
        "main",
    ]


def test_the_bot_doesnt_start_if_the_watcher_already_died(monkeypatch):
    assert run_bot(monkeypatch, "linux", parent=1) == [
        ("CDLL", None),
        ("prctl", 1, signal.SIGINT),
    ]


def test_ctrl_c_while_the_bot_starts_is_quiet(monkeypatch):
    monkeypatch.setattr(watch.sys, "platform", "darwin")

    def main():
        raise KeyboardInterrupt

    monkeypatch.setattr(bot_module, "main", main)
    watch.run_bot(1234)


def test_the_bot_just_runs_on_other_systems(monkeypatch):
    assert run_bot(monkeypatch, "darwin", parent=1) == ["main"]


def test_watch_explains_it_doesnt_work_on_windows(monkeypatch, tmp_path):
    (tmp_path / "src").mkdir()
    monkeypatch.setattr(watch.sys, "platform", "win32")
    with pytest.raises(SystemExit, match=r"^--watch doesn't work on Windows\.$"):
        watch.main(tmp_path)


def test_ctrl_c_reaches_the_bot_once(monkeypatch, tmp_path):
    monkeypatch.setattr(watch.log, "handlers", [])
    (tmp_path / "src").mkdir()
    monkeypatch.setattr(watch, "BotProcess", lambda ctrl_c: ctrl_c)
    states = []

    async def watch_and_restart(root, start):
        ctrl_c = start()
        states.append(ctrl_c.is_set())
        try:
            os.kill(os.getpid(), signal.SIGINT)
            await asyncio.sleep(3)
            states.append("not stopped by Ctrl+C")
        finally:
            # The terminal sent it to the bot already.
            states.append(ctrl_c.is_set())

    monkeypatch.setattr(watch, "watch_and_restart", watch_and_restart)
    watch.main(tmp_path)
    assert states == [False, True]


def test_sigterm_stops_the_watcher_and_the_bot(monkeypatch, tmp_path):
    monkeypatch.setattr(watch.log, "handlers", [])
    (tmp_path / "src").mkdir()
    runs = []

    monkeypatch.setattr(watch, "BotProcess", lambda ctrl_c: ctrl_c)

    async def watch_and_restart(root, start):
        runs.append(FakeProcess([]))
        ctrl_c = start()
        try:
            os.kill(os.getpid(), signal.SIGTERM)
            await asyncio.sleep(3)
            runs.append("not stopped by SIGTERM")
        finally:
            # Not Ctrl+C, so the watcher must send it to the bot.
            assert not ctrl_c.is_set()
            runs[0].stop()

    monkeypatch.setattr(watch, "watch_and_restart", watch_and_restart)
    watch.main(tmp_path)
    assert len(runs) == 1
    assert runs[0].stopped


def test_main_without_a_src_folder_explains_what_to_do(tmp_path):
    with pytest.raises(
        SystemExit,
        match=(
            rf"^--watch needs the project's source: {re.escape(str(tmp_path / 'src'))}"
            r" doesn't exist\. Run it from a checkout of the project, with uv run\.$"
        ),
    ):
        watch.main(tmp_path)


class FakeChild:
    """Stands in for a multiprocessing.Process."""

    pid = 1234

    def __init__(self, exits_on_sigint):
        self.alive = True
        self.exits_on_sigint = exits_on_sigint
        self.calls = []

    def is_alive(self):
        return self.alive

    def join(self, timeout=None):
        self.calls.append(("join", timeout))

    def kill(self):
        self.calls.append("kill")
        self.alive = False


def bot_process(monkeypatch, child, ctrl_c=False):
    def kill(pid, sig):
        child.calls.append(("signal", pid, sig))
        if child.exits_on_sigint:
            child.alive = False

    monkeypatch.setattr(watch.os, "kill", kill)
    process = watch.BotProcess.__new__(watch.BotProcess)
    process.process = child
    process.ctrl_c = threading.Event()
    if ctrl_c:
        process.ctrl_c.set()
    return process


def test_stopping_the_bot_sends_ctrl_c(monkeypatch):
    child = FakeChild(exits_on_sigint=True)
    bot_process(monkeypatch, child).stop()
    assert child.calls == [
        ("signal", 1234, signal.SIGINT),
        ("join", watch.STOP_SECONDS),
        ("join", None),
    ]


def test_a_bot_that_ignores_ctrl_c_is_killed(monkeypatch):
    child = FakeChild(exits_on_sigint=False)
    bot_process(monkeypatch, child).stop()
    assert child.calls == [
        ("signal", 1234, signal.SIGINT),
        ("join", watch.STOP_SECONDS),
        "kill",
        ("join", None),
    ]


def test_after_ctrl_c_the_bot_gets_time_to_stop_by_itself(monkeypatch):
    child = FakeChild(exits_on_sigint=False)
    child.join = lambda timeout=None: (
        child.calls.append(("join", timeout)) or setattr(child, "alive", False)
    )
    bot_process(monkeypatch, child, ctrl_c=True).stop()
    assert child.calls == [("join", watch.STOP_SECONDS), ("join", None)]


def test_ctrl_c_that_only_reached_the_watcher_is_passed_on(monkeypatch):
    child = FakeChild(exits_on_sigint=True)
    bot_process(monkeypatch, child, ctrl_c=True).stop()
    assert child.calls == [
        ("join", watch.STOP_SECONDS),
        ("signal", 1234, signal.SIGINT),
        ("join", watch.STOP_SECONDS),
        ("join", None),
    ]


def test_a_bot_that_already_exited_is_only_joined(monkeypatch):
    child = FakeChild(exits_on_sigint=True)
    child.alive = False
    bot_process(monkeypatch, child).stop()
    assert child.calls == [("join", None)]


def test_the_bot_runs_main_in_a_fresh_process(monkeypatch):
    created = []

    class Context:
        def Process(self, target, args):
            child = FakeChild(exits_on_sigint=True)
            child.target = target
            child.args = args
            child.start = lambda: child.calls.append("start")
            created.append(child)
            return child

    contexts = []
    monkeypatch.setattr(
        watch.multiprocessing,
        "get_context",
        lambda method: contexts.append(method) or Context(),
    )
    ctrl_c = threading.Event()
    process = watch.BotProcess(ctrl_c)
    assert process.ctrl_c is ctrl_c
    assert contexts == ["spawn"]
    [child] = created
    assert child.target is watch.run_bot
    assert child.args == (os.getpid(),)
    assert child.calls == ["start"]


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
        "--watch restart the bot when a Python file or folder under src/, or .env,"
        " changes" in help_text
    )
