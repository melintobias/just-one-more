"""Bot behavior end to end, with Discord replaced by mocks."""

import asyncio
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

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
    # When each edit started, as the bot sees it.
    stamps = []
    message.edit.side_effect = lambda **kwargs: stamps.append(bot._last_edit[1])

    async def refresh_twice():
        bot.register_view()
        bot._last_edit[1] = start = time.monotonic()
        for _ in range(2):
            bot.schedule_refresh(1)
            await bot._pending[1]
        return start

    start = asyncio.run(refresh_twice())
    # asyncio may wake a sleep a hair early, hence the small margin.
    assert 0.099 <= stamps[0] - start < 1
    assert 0.099 <= stamps[1] - stamps[0] < 1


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

    assert asyncio.run(refresh()) < 0.4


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
    channel.send.assert_awaited_once()
    old.delete.assert_awaited_once()
    # The repost goes to the game's channel and deletes the old message.
    assert {c.args for c in bot.get_partial_messageable.call_args_list} == {(100,)}
    assert channel.get_partial_message.call_args_list[-1].args == (200,)
    game = bot.store.game_message(1)
    assert (game.channel_id, game.message_id) == (100, 300)


async def until(condition, tries=1000):
    """Lets other tasks run until condition() holds, failing rather than
    hanging if it never does."""
    for _ in range(tries):
        if condition():
            return
        await asyncio.sleep(0)
    raise AssertionError("condition never held")


def messages_by_id(bot, **messages):
    """Game channel 100 whose partial messages are looked up by id."""
    channel = MagicMock()
    channel.get_partial_message.side_effect = lambda message_id: messages[
        f"m{message_id}"
    ]
    bot.get_partial_messageable = MagicMock(return_value=channel)
    return channel


def test_refresh_during_a_slow_repost_edits_the_new_message():
    bot = Bot(Store(), leaderboard_update_seconds=0)
    bot.store.set_game_message(1, 100, 200)
    old = MagicMock(edit=AsyncMock(side_effect=edit_limit_error()), delete=AsyncMock())
    new = MagicMock(edit=AsyncMock())
    channel = messages_by_id(bot, m200=old, m300=new)

    async def refresh_twice():
        sending = asyncio.Event()
        release = asyncio.Event()

        async def slow_send(**kwargs):
            sending.set()
            await release.wait()
            return SimpleNamespace(id=300)

        channel.send = AsyncMock(side_effect=slow_send)
        bot.register_view()
        bot.schedule_refresh(1)
        first = bot._pending[1]
        await until(sending.is_set)
        bot.schedule_refresh(1)
        second = bot._pending[1]
        # Until the second refresh is past its wait and at the lock.
        await until(lambda: 1 not in bot._pending)
        assert not second.done()
        release.set()
        await first
        await second

    asyncio.run(refresh_twice())
    channel.send.assert_awaited_once()
    old.edit.assert_awaited_once()
    new.edit.assert_awaited_once()
    assert bot.store.game_message(1).message_id == 300


@pytest.mark.parametrize("delete_fails", [False, True])
def test_repost_after_setup_moved_the_game_is_deleted(delete_fails, caplog):
    caplog.set_level("INFO", logger="just_one_more")
    bot = Bot(Store())
    bot.store.set_game_message(1, 100, 200)
    old = MagicMock(edit=AsyncMock(side_effect=edit_limit_error()), delete=AsyncMock())
    channel = messages_by_id(bot, m200=old)
    reposted = SimpleNamespace(id=300, delete=AsyncMock())
    if delete_fails:
        reposted.delete.side_effect = discord.HTTPException(MagicMock(status=403), "no")

    async def send_while_setup_runs(**kwargs):
        bot.store.set_game_message(1, 101, 500)
        return reposted

    channel.send = AsyncMock(side_effect=send_while_setup_runs)

    async def refresh():
        bot.register_view()
        bot.schedule_refresh(1)
        await bot._pending[1]

    asyncio.run(refresh())
    reposted.delete.assert_awaited_once_with()
    old.delete.assert_not_called()
    game = bot.store.game_message(1)
    assert (game.channel_id, game.message_id) == (101, 500)
    messages = [r.getMessage() for r in caplog.records]
    assert "Guild 1: game message moved during a repost, deleting 300" in messages
    failed = "Guild 1: could not delete reposted message 300" in messages
    assert failed is delete_fails


def test_slow_repost_in_one_server_doesnt_hold_up_another():
    bot = Bot(Store())
    bot.store.set_game_message(1, 100, 200)
    bot.store.set_game_message(2, 100, 201)
    old = MagicMock(edit=AsyncMock(side_effect=edit_limit_error()), delete=AsyncMock())
    other = MagicMock(edit=AsyncMock())
    channel = messages_by_id(bot, m200=old, m201=other)

    async def refresh_both():
        sending = asyncio.Event()
        release = asyncio.Event()

        async def slow_send(**kwargs):
            sending.set()
            await release.wait()
            return SimpleNamespace(id=300)

        channel.send = AsyncMock(side_effect=slow_send)
        bot.register_view()
        bot.schedule_refresh(1)
        first = bot._pending[1]
        await until(sending.is_set)
        bot.schedule_refresh(2)
        other_refresh = bot._pending[2]
        await until(other_refresh.done)
        other.edit.assert_awaited_once()
        release.set()
        await first

    asyncio.run(refresh_both())


def test_edit_behind_a_slow_repost_is_stamped_when_it_starts():
    bot = Bot(Store(), leaderboard_update_seconds=0)
    bot.store.set_game_message(1, 100, 200)
    old = MagicMock(edit=AsyncMock(side_effect=edit_limit_error()), delete=AsyncMock())
    new = MagicMock(edit=AsyncMock())
    channel = messages_by_id(bot, m200=old, m300=new)

    async def run():
        release = asyncio.Event()

        async def slow_send(**kwargs):
            await release.wait()
            return SimpleNamespace(id=300)

        channel.send = AsyncMock(side_effect=slow_send)
        bot.register_view()
        bot.schedule_refresh(1)
        first = bot._pending[1]
        await until(lambda: channel.send.called)
        bot.schedule_refresh(1)
        second = bot._pending[1]
        await until(lambda: 1 not in bot._pending)
        released = time.monotonic()
        release.set()
        await first
        await second
        return released

    released = asyncio.run(run())
    # The next refresh waits from when this edit started, after the repost.
    assert bot._last_edit[1] >= released
    new.edit.assert_awaited_once()
