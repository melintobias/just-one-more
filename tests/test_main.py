import logging
import re
from typing import ClassVar

import pytest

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


def test_bad_setting_stops_before_the_database_is_opened(
    monkeypatch, tmp_path, request
):
    game_logger = logging.getLogger("just_one_more")
    request.addfinalizer(lambda level=game_logger.level: game_logger.setLevel(level))
    database = tmp_path / "db.sqlite3"
    monkeypatch.setattr(bot_module, "load_dotenv", lambda: None)
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "token")
    monkeypatch.setenv("DATABASE_FILE", str(database))
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "bot.log"))
    monkeypatch.setenv("LOG_FILE_BACKUP_COUNT", "1.5")
    with pytest.raises(SystemExit, match="whole number"):
        bot_module.main()
    assert not database.exists()


SETTINGS = [
    "LEADERBOARD_UPDATE_SECONDS",
    "RESET_CHANCE_PERCENT",
    "RESET_MESSAGE_LIFETIME_SECONDS",
    "OVERTAKE_MESSAGE_LIFETIME_SECONDS",
    "DICE_CHANCE_PERCENT",
    "PLUS_ONE_CHANCE_PERCENT",
    "PIRATE_TOKEN_CHANCE_PERCENT",
    "PIRATE_TOKEN_SECONDS",
    "USER_MESSAGE_LIFETIME_SECONDS",
    "DATABASE_FILE",
    "LOG_LEVEL",
    "LOG_FILE",
]


class FakeBot:
    """Stands in for Bot and records what main() built it with."""

    created: ClassVar[list["FakeBot"]] = []

    def __init__(self, store, **kwargs):
        self.store = store
        self.kwargs = kwargs
        FakeBot.created.append(self)

    def run(self, token, **kwargs):
        self.token = token


@pytest.fixture
def run_main(monkeypatch, tmp_path, request):
    """Runs main() with a clean environment inside tmp_path."""
    game_logger = logging.getLogger("just_one_more")
    request.addfinalizer(lambda level=game_logger.level: game_logger.setLevel(level))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(bot_module, "load_dotenv", lambda: None)
    monkeypatch.setattr(bot_module, "Bot", FakeBot)
    for name in SETTINGS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "token")
    FakeBot.created.clear()

    def run(**settings):
        for name, value in settings.items():
            monkeypatch.setenv(name, value)
        bot_module.main()
        return FakeBot.created[-1]

    return run


def test_main_uses_the_defaults(run_main, tmp_path):
    bot = run_main()
    chances = bot.kwargs.pop("chances")
    durations = bot.kwargs.pop("durations")
    assert bot.kwargs == {
        "leaderboard_update_seconds": 1.0,
        "reset_message_lifetime_seconds": 5.0,
        "overtake_message_lifetime_seconds": 5.0,
        "user_message_lifetime_seconds": 5.0,
    }
    assert {c.name: v for c, v in chances.items()} == pytest.approx(
        {"plus_one": 1.0, "reset": 0.01, "dice": 0.02, "pirate_token": 1 / 137}
    )
    assert {e.name: v for e, v in durations.items()} == {"pirate_token": 14.0}
    assert bot.token == "token"
    bot.store.set_score(1, 10, 1)
    assert (tmp_path / "just-one-more.sqlite3").exists()


def test_main_reads_every_setting(run_main, tmp_path):
    bot = run_main(
        LEADERBOARD_UPDATE_SECONDS="2",
        RESET_CHANCE_PERCENT="100",
        RESET_MESSAGE_LIFETIME_SECONDS="4",
        OVERTAKE_MESSAGE_LIFETIME_SECONDS="6",
        USER_MESSAGE_LIFETIME_SECONDS="8",
        DICE_CHANCE_PERCENT="3",
        PLUS_ONE_CHANCE_PERCENT="50",
        PIRATE_TOKEN_CHANCE_PERCENT="25",
        PIRATE_TOKEN_SECONDS="20",
        DATABASE_FILE="custom.sqlite3",
        LOG_LEVEL="warning",
    )
    chances = {c.name: v for c, v in bot.kwargs.pop("chances").items()}
    durations = {e.name: v for e, v in bot.kwargs.pop("durations").items()}
    assert chances == {
        "plus_one": 0.5,
        "reset": 1.0,
        "dice": 0.03,
        "pirate_token": 0.25,
    }
    assert durations == {"pirate_token": 20.0}
    assert bot.kwargs == {
        "leaderboard_update_seconds": 2.0,
        "reset_message_lifetime_seconds": 4.0,
        "overtake_message_lifetime_seconds": 6.0,
        "user_message_lifetime_seconds": 8.0,
    }
    assert (tmp_path / "custom.sqlite3").exists()
    assert logging.getLogger("just_one_more").level == logging.WARNING


@pytest.mark.parametrize(
    "settings, error",
    [
        (
            {"DISCORD_BOT_TOKEN": ""},
            "Set DISCORD_BOT_TOKEN in the environment or a .env file.",
        ),
        (
            {"LEADERBOARD_UPDATE_SECONDS": "x"},
            "LEADERBOARD_UPDATE_SECONDS must be a number of seconds.",
        ),
        (
            {"RESET_CHANCE_PERCENT": "x"},
            "RESET_CHANCE_PERCENT must be a number of percent.",
        ),
        (
            {"RESET_CHANCE_PERCENT": "100.5"},
            "RESET_CHANCE_PERCENT must be between 0 and 100.",
        ),
        (
            {"DICE_CHANCE_PERCENT": "x"},
            "DICE_CHANCE_PERCENT must be a number of percent.",
        ),
        (
            {"DICE_CHANCE_PERCENT": "100.5"},
            "DICE_CHANCE_PERCENT must be between 0 and 100.",
        ),
        (
            {"PIRATE_TOKEN_CHANCE_PERCENT": "101"},
            "PIRATE_TOKEN_CHANCE_PERCENT must be between 0 and 100.",
        ),
        (
            {"PLUS_ONE_CHANCE_PERCENT": "x"},
            "PLUS_ONE_CHANCE_PERCENT must be a number of percent.",
        ),
        (
            {"PIRATE_TOKEN_SECONDS": "x"},
            "PIRATE_TOKEN_SECONDS must be a number of seconds.",
        ),
        (
            {"PIRATE_TOKEN_SECONDS": "-1"},
            "PIRATE_TOKEN_SECONDS must be 0 or more.",
        ),
        (
            {"RESET_MESSAGE_LIFETIME_SECONDS": "x"},
            "RESET_MESSAGE_LIFETIME_SECONDS must be a number of seconds.",
        ),
        (
            {"OVERTAKE_MESSAGE_LIFETIME_SECONDS": "x"},
            "OVERTAKE_MESSAGE_LIFETIME_SECONDS must be a number of seconds.",
        ),
        (
            {"USER_MESSAGE_LIFETIME_SECONDS": "x"},
            "USER_MESSAGE_LIFETIME_SECONDS must be a number of seconds.",
        ),
        (
            {"LOG_LEVEL": "loud"},
            "LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR or CRITICAL.",
        ),
        (
            {"LOG_FILE": "bot.log", "LOG_FILE_MAX_MEGABYTES": "x"},
            "LOG_FILE_MAX_MEGABYTES must be a number of megabytes.",
        ),
        (
            {"LOG_FILE": "bot.log", "LOG_FILE_BACKUP_COUNT": "x"},
            "LOG_FILE_BACKUP_COUNT must be a number of files.",
        ),
        (
            {"LOG_FILE": "bot.log", "LOG_FILE_BACKUP_COUNT": "1.5"},
            "LOG_FILE_BACKUP_COUNT must be a whole number.",
        ),
        (
            {"LOG_FILE": "bot.log", "LOG_FILE_BACKUP_COUNT": "0"},
            (
                "LOG_FILE_BACKUP_COUNT must be at least 1, or set"
                " LOG_FILE_MAX_MEGABYTES to 0 to turn rotation off."
            ),
        ),
    ],
)
def test_bad_settings_give_exact_errors(run_main, settings, error):
    with pytest.raises(SystemExit, match=f"^{re.escape(error)}$"):
        run_main(**settings)
