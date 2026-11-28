import logging

import just_one_more.bot as bot_module


def test_main_prints_the_games_logs(monkeypatch, tmp_path, request):
    game_logger = logging.getLogger("just_one_more")
    request.addfinalizer(lambda level=game_logger.level: game_logger.setLevel(level))
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "token")
    monkeypatch.setenv("DATABASE_FILE", str(tmp_path / "db.sqlite3"))
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    # Keep the developer's own .env out of the test.
    monkeypatch.setattr(bot_module, "load_dotenv", lambda: None)
    calls = []
    monkeypatch.setattr(
        bot_module.Bot, "run", lambda self, token, **kwargs: calls.append(kwargs)
    )
    bot_module.main()
    # Without root_logger=True, discord.py only prints its own logs.
    assert calls == [{"root_logger": True}]
    assert logging.getLogger("just_one_more").level == logging.DEBUG
