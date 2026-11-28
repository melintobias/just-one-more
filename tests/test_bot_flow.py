"""Bot behavior end to end, with Discord replaced by mocks."""

import asyncio
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
from rolls import MISS, Rolls, press_rolls

import just_one_more.bot as bot_module
from just_one_more import leaderboard
from just_one_more.bot import COLOR, Bot, build_embeds
from just_one_more.store import Store


def test_embeds_show_this_servers_leaderboard():
    store = Store()
    store.set_score(1, 10, 3)
    store.set_score(2, 20, 9)
    embeds = build_embeds(store, 1)
    assert [embed.description for embed in embeds] == leaderboard.render(
        store.ranking(1)
    )
    assert embeds[0].title == "🎲 Just one more"
    assert all(embed.color == COLOR for embed in embeds)


def test_bot_embeds_use_its_store():
    bot = Bot(Store())
    bot.store.set_score(1, 10, 3)
    assert [e.to_dict() for e in bot.embeds(1)] == [
        e.to_dict() for e in build_embeds(bot.store, 1)
    ]


def test_bot_uses_default_intents():
    assert Bot(Store()).intents.value == discord.Intents.default().value


def test_startup_registers_the_button_redraws_and_syncs_commands():
    store = Store()
    store.set_game_message(1, 100, 200)
    bot = Bot(store)
    bot.tree.sync = AsyncMock(return_value=[SimpleNamespace(name="setup")])
    redrawn = []
    bot.schedule_refresh = redrawn.append

    async def start():
        await bot.setup_hook()
        await bot._sync_task

    asyncio.run(start())
    bot.tree.sync.assert_awaited_once()
    assert redrawn == [1]
    assert bot.view.children[0].custom_id == bot_module.PRESS_ID


def press_once(bot, rolls, user_id=10):
    bot.game.rng = rolls
    interaction = MagicMock(spec=discord.Interaction)
    interaction.guild_id = 1
    interaction.user.id = user_id
    interaction.response.send_message = AsyncMock()
    interaction.response.defer = AsyncMock()
    asyncio.run(bot.on_press(interaction))
    return interaction


def test_press_uses_the_configured_reset_chance():
    # 0.995 resets at 100% but not at 99%, so the percent is divided by 100.
    for percent, score in [(100, 0), (99, 1)]:
        bot = Bot(Store(), reset_chance_percent=percent)
        bot.schedule_refresh = lambda guild_id: None
        press_once(bot, Rolls(0.995, MISS, MISS))
        assert bot.store.score(1, 10) == score


def test_overtake_pings_the_old_leader_and_redraws():
    bot = Bot(Store())
    bot.store.set_score(1, 20, 1)
    bot.store.set_score(1, 10, 1)
    bot.ping_overtaken = AsyncMock()
    redrawn = []
    bot.schedule_refresh = redrawn.append
    interaction = press_once(bot, press_rolls())
    bot.ping_overtaken.assert_awaited_once_with(interaction, 20)
    assert redrawn == [1]


def fake_game_message(bot):
    message = MagicMock()
    message.edit = AsyncMock()
    channel = MagicMock()
    channel.get_partial_message.return_value = message
    bot.get_partial_messageable = MagicMock(return_value=channel)
    return channel, message


def test_refresh_edits_the_stored_game_message():
    bot = Bot(Store())
    bot.store.set_score(1, 10, 4)
    bot.store.set_game_message(1, 100, 200)
    channel, message = fake_game_message(bot)

    async def refresh():
        bot.register_view()
        bot.schedule_refresh(1)
        await bot._pending[1]

    asyncio.run(refresh())
    bot.get_partial_messageable.assert_called_once_with(100)
    channel.get_partial_message.assert_called_once_with(200)
    sent = message.edit.call_args.kwargs
    assert [e.to_dict() for e in sent["embeds"]] == [e.to_dict() for e in bot.embeds(1)]
    assert sent["view"] is bot.view


def test_refresh_waits_for_the_update_interval_each_time():
    bot = Bot(Store(), leaderboard_update_seconds=0.1)
    bot.store.set_game_message(1, 100, 200)
    _channel, message = fake_game_message(bot)
    edit_times = []
    message.edit.side_effect = lambda **kwargs: edit_times.append(time.monotonic())

    async def refresh_twice():
        bot.register_view()
        bot._last_edit[1] = start = time.monotonic()
        for _ in range(2):
            bot.schedule_refresh(1)
            await bot._pending[1]
        return start

    start = asyncio.run(refresh_twice())
    assert 0.1 <= edit_times[0] - start < 0.5
    assert 0.1 <= edit_times[1] - edit_times[0] < 0.5


def test_first_refresh_does_not_wait():
    bot = Bot(Store(), leaderboard_update_seconds=0.5)
    bot.store.set_game_message(1, 100, 200)
    fake_game_message(bot)

    async def refresh():
        bot.register_view()
        start = time.monotonic()
        bot.schedule_refresh(1)
        await bot._pending[1]
        return time.monotonic() - start

    assert asyncio.run(refresh()) < 0.25


def edit_limit_error():
    response = MagicMock(status=429, reason="Too Many Requests")
    return discord.HTTPException(
        response,
        {
            "code": bot_module.OLD_MESSAGE_EDIT_LIMIT,
            "message": "Maximum number of edits to messages older than 1 hour reached.",
        },
    )


def test_refresh_reposts_the_game_message_when_the_edit_limit_is_reached():
    bot = Bot(Store())
    bot.store.set_score(1, 10, 4)
    bot.store.set_game_message(1, 100, 200)
    channel, old = fake_game_message(bot)
    old.edit.side_effect = edit_limit_error()
    old.delete = AsyncMock()
    channel.send = AsyncMock(return_value=SimpleNamespace(id=300))

    async def refresh():
        bot.register_view()
        bot.schedule_refresh(1)
        await bot._pending[1]

    asyncio.run(refresh())
    sent = channel.send.call_args.kwargs
    assert [e.to_dict() for e in sent["embeds"]] == [e.to_dict() for e in bot.embeds(1)]
    assert sent["view"] is bot.view
    old.delete.assert_awaited_once()
    game = bot.store.game_message(1)
    assert (game.channel_id, game.message_id) == (100, 300)
