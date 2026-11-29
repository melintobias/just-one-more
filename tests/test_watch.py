from watchfiles import Change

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
