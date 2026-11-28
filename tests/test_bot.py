import asyncio
import random
import time
from unittest.mock import AsyncMock, MagicMock

import discord

import just_one_more.bot as bot_module
from just_one_more import game
from just_one_more.bot import Bot, build_embeds
from just_one_more.messages import RESET_MESSAGES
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


def _press_with(monkeypatch, roll):
    bot = Bot(Store())
    bot.schedule_refresh = lambda guild_id: None
    interaction = MagicMock(spec=discord.Interaction)
    interaction.guild_id = 1
    interaction.user.id = 10
    interaction.response.send_message = AsyncMock()
    interaction.response.defer = AsyncMock()

    rng = random.Random()
    rng.random = lambda: roll
    real_press = game.press
    monkeypatch.setattr(
        bot_module,
        "press",
        lambda *args, **kwargs: real_press(*args, rng=rng, **kwargs),
    )
    asyncio.run(bot.on_press(interaction))
    return interaction.response


def test_reset_sends_a_private_cryptic_message(monkeypatch):
    response = _press_with(monkeypatch, 0.0)
    message = response.send_message.call_args
    assert message.args[0] in RESET_MESSAGES
    assert message.kwargs == {"ephemeral": True, "delete_after": 5.0}
    response.defer.assert_not_called()


def test_normal_press_sends_no_message(monkeypatch):
    response = _press_with(monkeypatch, 0.5)
    response.send_message.assert_not_called()
    response.defer.assert_called_once()


def test_presses_and_resets_are_logged(monkeypatch, caplog):
    caplog.set_level("DEBUG", logger="just_one_more")
    _press_with(monkeypatch, 0.5)
    _press_with(monkeypatch, 0.0)
    messages = [record.getMessage() for record in caplog.records]
    assert any("pressed, 0 -> 1" in m for m in messages)
    assert any("reset from 0 to 0" in m for m in messages)


def test_overtake_ping_is_public_then_deleted():
    bot = Bot(Store(), overtake_message_lifetime_seconds=7)
    interaction = MagicMock(spec=discord.Interaction)
    interaction.guild_id = 1
    interaction.user.mention = "<@20>"
    interaction.channel.send = AsyncMock()
    asyncio.run(bot.ping_overtaken(interaction, 10))
    sent = interaction.channel.send.call_args
    assert sent.args[0] == "<@20> beat <@10>"
    assert sent.kwargs["delete_after"] == 7
    assert [user.id for user in sent.kwargs["allowed_mentions"].users] == [10]
    assert "ephemeral" not in sent.kwargs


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
