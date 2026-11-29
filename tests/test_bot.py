import asyncio
import time
from unittest.mock import AsyncMock, MagicMock

import discord

import just_one_more.bot as bot_module
from just_one_more.bot import Bot, build_embeds
from just_one_more.store import Store


def test_button_presses_are_dispatched():
    # main() builds the bot before the event loop starts, like here.
    bot = Bot(Store())

    async def dispatch():
        bot.register_view()
        button = bot.view.children[0]
        task = bot.view._dispatch_item(button, MagicMock(spec=discord.Interaction))
        assert task is not None
        task.cancel()

    asyncio.run(dispatch())


def test_rapid_presses_are_grouped_into_one_edit():
    bot = Bot(Store(), leaderboard_update_seconds=0.05)
    edits = []
    refresh = bot._refresh

    async def counting_refresh(guild_id):
        await refresh(guild_id)  # no game message yet, so nothing is sent
        edits.append(guild_id)

    bot._refresh = counting_refresh

    async def press_five_times():
        bot._last_edit[1] = time.monotonic()
        for _ in range(5):
            bot.schedule_refresh(1)
        await asyncio.sleep(0.1)

    asyncio.run(press_five_times())
    assert edits == [1]


def test_game_message_does_not_mention_resets():
    embeds = build_embeds(Store(), 1)
    text = " ".join(
        str(part).lower()
        for embed in embeds
        for part in (embed.title, embed.description)
    )
    assert all(embed.footer.text is None for embed in embeds)
    assert "reset" not in text and "%" not in text


def test_startup_redraws_every_game_message():
    store = Store()
    store.set_game_message(1, 100, 200)
    store.set_game_message(2, 101, 201)
    bot = Bot(store)
    scheduled = []
    bot.schedule_refresh = scheduled.append
    bot.refresh_all()
    assert sorted(scheduled) == [1, 2]


def _post(bot, channel_id=100, author_is_bot=False, guild=True):
    message = MagicMock(spec=discord.Message)
    message.id = 300
    message.guild = MagicMock(id=1) if guild else None
    message.channel.id = channel_id
    message.author = bot.user if author_is_bot else MagicMock(id=10)
    message.delete = AsyncMock()
    asyncio.run(bot.on_message(message))
    return message.delete


def _game_bot(**kwargs):
    store = Store()
    store.set_game_message(1, 100, 200)
    return Bot(store, user_message_lifetime_seconds=0, **kwargs)


def test_member_messages_in_the_game_channel_are_deleted_after_a_while(monkeypatch):
    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    monkeypatch.setattr(bot_module.asyncio, "sleep", fake_sleep)
    bot = _game_bot()
    bot.user_message_lifetime_seconds = 5
    delete = _post(bot)
    assert sleeps == [5]
    delete.assert_awaited_once_with()


def test_other_messages_are_left_alone():
    bot = _game_bot()
    _post(bot, channel_id=101).assert_not_called()
    _post(bot, guild=False).assert_not_called()
    _post(bot, author_is_bot=True).assert_not_called()
    _post(Bot(Store(), user_message_lifetime_seconds=0)).assert_not_called()


def test_failed_deletes_are_logged(caplog):
    caplog.set_level("DEBUG", logger="just_one_more")
    bot = _game_bot()
    response = MagicMock(status=404)
    message = MagicMock(spec=discord.Message)
    message.id = 300
    message.guild = MagicMock(id=1)
    message.channel.id = 100
    message.author = MagicMock(id=10)
    message.delete = AsyncMock(side_effect=discord.NotFound(response, "gone"))
    asyncio.run(bot.on_message(message))
    response.status = 403
    message.delete = AsyncMock(side_effect=discord.Forbidden(response, "no"))
    asyncio.run(bot.on_message(message))
    messages = [record.getMessage() for record in caplog.records]
    assert "Guild 1: message 300 was already deleted" in messages
    assert "Guild 1: could not delete message 300 in channel 100" in messages
