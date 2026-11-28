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
    asyncio.run(bot.ping_overtaken(interaction, 10, 12))
    sent = interaction.channel.send.call_args
    assert sent.args[0].startswith("<@10>, <@20> just overtook you")
    assert sent.kwargs["delete_after"] == 7
    assert [user.id for user in sent.kwargs["allowed_mentions"].users] == [10]
    assert "ephemeral" not in sent.kwargs
