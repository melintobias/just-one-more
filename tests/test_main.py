import logging

import just_one_more.bot as bot_module


def test_main_prints_the_games_logs(monkeypatch, tmp_path):
    monkeypatch.setenv("DISCORD_TOKEN", "token")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "db.sqlite3"))
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    calls = []
    monkeypatch.setattr(
        bot_module.Bot, "run", lambda self, token, **kwargs: calls.append(kwargs)
    )
    bot_module.main()
    # Without root_logger=True, discord.py only prints its own logs.
    assert calls == [{"root_logger": True}]
    assert logging.getLogger("just_one_more").level == logging.DEBUG
