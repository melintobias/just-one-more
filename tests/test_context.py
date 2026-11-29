"""The Discord-backed contexts, and Bot handing presses and clicks to the game."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from rolls import Rolls, press_rolls

from just_one_more.bot import Bot
from just_one_more.context import ButtonOffer, ChannelContext, InteractionContext
from just_one_more.events import dice, pirate_token, reset
from just_one_more.store import Store


def interaction_for(user_id=10, guild_id=1):
    interaction = MagicMock(spec=discord.Interaction)
    interaction.guild_id = guild_id
    interaction.user.id = user_id
    interaction.user.mention = f"<@{user_id}>"
    interaction.channel.id = 100
    interaction.channel.send = AsyncMock()
    interaction.response.send_message = AsyncMock()
    interaction.response.defer = AsyncMock()
    interaction.response.edit_message = AsyncMock()
    interaction.followup.send = AsyncMock(return_value=MagicMock(delete=AsyncMock()))
    interaction.delete_original_response = AsyncMock()
    return interaction


def make_bot(**kwargs):
    bot = Bot(Store(), **kwargs)
    bot.refreshed = []
    bot.schedule_refresh = bot.refreshed.append
    return bot


def press(bot, rolls, interaction=None):
    bot.game.rng = rolls
    interaction = interaction or interaction_for()
    asyncio.run(bot.on_press(interaction))
    return interaction


# --- Bot ---


def test_bot_passes_settings_to_the_game():
    chances = {reset.EVENT.chance: 0.5}
    durations = {pirate_token.EFFECT: 3.0}
    bot = Bot(Store(), chances=chances, durations=durations)
    assert bot.game.setting(reset.EVENT.chance) == 0.5
    assert bot.game.seconds(pirate_token.EFFECT) == 3.0
    assert bot.game.store is bot.store
    assert bot.game.events[0].name == "plus_one"


def test_startup_logs_each_events_chance(caplog):
    caplog.set_level("INFO", logger="just_one_more")
    bot = Bot(Store(), chances={reset.EVENT.chance: 0.5})
    bot.register_view = lambda: None
    bot.refresh_all = lambda: None
    bot.sync_commands = AsyncMock()

    async def start():
        await bot.setup_hook()
        await bot._sync_task

    asyncio.run(start())
    messages = [record.getMessage() for record in caplog.records]
    assert any(
        "plus_one 100%, reset 50%, dice 2%, pirate_token 0.729927%" in m
        for m in messages
    )


def test_plain_press_is_acknowledged_silently():
    bot = make_bot()
    interaction = press(bot, press_rolls())
    interaction.response.defer.assert_awaited_once_with()
    interaction.response.send_message.assert_not_called()
    interaction.followup.send.assert_not_called()
    assert bot.store.score(1, 10) == 1
    assert bot.refreshed == [1]


def test_press_outside_a_server_is_ignored(caplog):
    caplog.set_level("DEBUG", logger="just_one_more")
    bot = make_bot()
    interaction = press(bot, press_rolls(), interaction_for(guild_id=None))
    interaction.response.defer.assert_not_called()
    assert bot.refreshed == []
    assert any(
        "Ignored a press outside a server" in r.getMessage() for r in caplog.records
    )


def test_reset_answers_the_press_with_a_disappearing_message():
    bot = make_bot(reset_message_lifetime_seconds=4)
    interaction = press(bot, press_rolls(reset=True))
    sent = interaction.response.send_message.call_args
    assert sent.args[0] in reset.RESET_MESSAGES
    assert sent.kwargs == {"ephemeral": True, "delete_after": 4}
    interaction.response.defer.assert_not_called()


def test_dice_offer_answers_the_press():
    bot = make_bot()
    interaction = press(bot, press_rolls(dice=True))
    sent = interaction.response.send_message.call_args
    assert sent.args == (dice.OFFER,)
    assert sent.kwargs["ephemeral"] is True
    view = sent.kwargs["view"]
    assert isinstance(view, ButtonOffer)
    assert view.timeout == dice.OFFER_SECONDS
    assert view.remove_offer is interaction.delete_original_response
    assert view.on_click is dice.steal
    assert view.bot is bot
    [button] = view.children
    assert (button.label, str(button.emoji)) == ("Roll the dice", "🎲")
    assert button.style == discord.ButtonStyle.red


def test_reset_and_dice_send_the_offer_as_a_follow_up():
    bot = make_bot()
    interaction = press(bot, press_rolls(reset=True, dice=True))
    assert interaction.response.send_message.await_count == 1
    offer = interaction.followup.send.call_args
    assert offer.args == (dice.OFFER,)
    assert (offer.kwargs["ephemeral"], offer.kwargs["wait"]) == (True, True)
    view = offer.kwargs["view"]
    assert view.remove_offer == interaction.followup.send.return_value.delete
    interaction.response.defer.assert_not_called()
    assert bot.store.score(1, 10) == 0


def test_pirate_token_is_pinged_in_the_channel():
    bot = make_bot(overtake_message_lifetime_seconds=3)

    async def run():
        interaction = interaction_for()
        bot.game.rng = press_rolls(pirate=True)
        await bot.on_press(interaction)
        for task in list(bot.game._endings.values()):
            task.cancel()
        return interaction

    interaction = asyncio.run(run())
    sent = interaction.channel.send.call_args
    assert sent.args == (
        "🏴‍☠️ <@10> found a Pirate Token! Their points are safe for 14 seconds.",
    )
    assert sent.kwargs["delete_after"] == 14
    assert [u.id for u in sent.kwargs["allowed_mentions"].users] == [10]
    interaction.response.defer.assert_awaited_once()


def test_click_replaces_the_offer_with_the_result():
    bot = make_bot(overtake_message_lifetime_seconds=7)
    bot.store.set_score(1, 20, 9)
    bot.store.set_score(1, 30, 6)
    bot.store.set_score(1, 10, 2)
    bot.game.rng = Rolls(die=2)
    interaction = interaction_for()
    asyncio.run(bot.on_click(interaction, dice.steal))
    interaction.response.edit_message.assert_awaited_once_with(
        content="🎲 You rolled a 2 and stole 6 from <@30>.", view=None
    )
    sent = interaction.channel.send.call_args
    assert sent.args == ("🎲 <@10> rolled a 2 and stole 6 from <@30>",)
    assert sent.kwargs["delete_after"] == 7
    assert [u.id for u in sent.kwargs["allowed_mentions"].users] == [30]
    interaction.response.defer.assert_not_called()
    assert bot.refreshed == [1, 1]
    assert (bot.store.score(1, 10), bot.store.score(1, 30)) == (8, 0)


def test_click_that_overtakes_pings_the_old_leader():
    bot = make_bot()
    bot.store.set_score(1, 20, 9)
    bot.store.set_score(1, 30, 8)
    bot.store.set_score(1, 10, 2)
    bot.game.rng = Rolls(die=2)
    interaction = interaction_for()
    asyncio.run(bot.on_click(interaction, dice.steal))
    pinged = [c.args[0] for c in interaction.channel.send.call_args_list]
    assert pinged[-1] == "<@10> beat <@20>"


def test_click_nothing_replied_to_is_acknowledged():
    async def quiet(ctx):
        pass

    bot = make_bot()
    interaction = interaction_for()
    asyncio.run(bot.on_click(interaction, quiet))
    interaction.response.defer.assert_awaited_once_with()


# --- InteractionContext ---


def ctx_for(bot=None, replaces_message=False, interaction=None):
    bot = bot or make_bot()
    return InteractionContext(bot, interaction or interaction_for(), replaces_message)


def test_first_private_reply_answers_and_can_stay():
    ctx = ctx_for()
    asyncio.run(ctx.reply_privately("hi"))
    ctx.interaction.response.send_message.assert_awaited_once_with("hi", ephemeral=True)
    assert ctx.replied


def test_later_private_replies_are_follow_ups():
    ctx = ctx_for(make_bot(reset_message_lifetime_seconds=4))

    async def run():
        await ctx.reply_privately("one")
        await ctx.reply_privately("two")
        await ctx.reply_privately("three", disappear=True)

    asyncio.run(run())
    sends = ctx.interaction.followup.send.call_args_list
    assert [c.args for c in sends] == [("two",), ("three",)]
    assert all(c.kwargs == {"ephemeral": True, "wait": True} for c in sends)
    ctx.interaction.followup.send.return_value.delete.assert_awaited_once_with(delay=4)


def test_on_a_click_the_first_reply_replaces_the_message():
    ctx = ctx_for(replaces_message=True)
    asyncio.run(ctx.reply_privately("done", disappear=True))
    ctx.interaction.response.edit_message.assert_awaited_once_with(
        content="done", view=None
    )
    ctx.interaction.response.send_message.assert_not_called()


def test_on_a_click_an_offer_replaces_the_message():
    async def on_click(ctx):
        pass

    ctx = ctx_for(replaces_message=True)

    async def run():
        await ctx.offer_button("again?", "Again", "🔁", on_click, 5)

    asyncio.run(run())
    sent = ctx.interaction.response.edit_message.call_args
    assert sent.kwargs["content"] == "again?"
    view = sent.kwargs["view"]
    assert view.remove_offer is ctx.interaction.delete_original_response
    assert view.timeout == 5
    ctx.interaction.response.send_message.assert_not_called()
    assert ctx.replied


def test_disappearing_reply_on_a_click_is_deleted_later():
    ctx = ctx_for(make_bot(reset_message_lifetime_seconds=4), replaces_message=True)
    message = MagicMock(delete=AsyncMock())
    ctx.interaction.original_response = AsyncMock(return_value=message)
    asyncio.run(ctx.reply_privately("gone soon", disappear=True))
    message.delete.assert_awaited_once_with(delay=4)


def test_kept_reply_on_a_click_is_not_deleted():
    ctx = ctx_for(replaces_message=True)
    ctx.interaction.original_response = AsyncMock()
    asyncio.run(ctx.reply_privately("stays"))
    ctx.interaction.original_response.assert_not_called()


def test_ping_answers_the_click_first():
    ctx = ctx_for()
    calls = []
    ctx.interaction.response.defer.side_effect = lambda: calls.append("defer")
    ctx.interaction.channel.send.side_effect = lambda *a, **k: calls.append("send")

    async def run():
        await ctx.ping("hi", 30)
        await ctx.reply_privately("later")
        await ctx.finish()

    asyncio.run(run())
    assert calls == ["defer", "send"]
    ctx.interaction.response.send_message.assert_not_called()
    ctx.interaction.followup.send.assert_awaited_once_with(
        "later", ephemeral=True, wait=True
    )


def test_ping_after_a_reply_does_not_defer():
    ctx = ctx_for()

    async def run():
        await ctx.reply_privately("first")
        await ctx.ping("hi", 30)

    asyncio.run(run())
    ctx.interaction.response.defer.assert_not_called()


def test_finish_after_a_reply_does_nothing():
    ctx = ctx_for()

    async def run():
        await ctx.reply_privately("hi")
        await ctx.finish()

    asyncio.run(run())
    ctx.interaction.response.defer.assert_not_called()


def test_context_reads_and_changes_this_server():
    bot = make_bot()
    bot.store.set_score(1, 20, 4)
    bot.store.set_score(2, 10, 9)
    ctx = ctx_for(bot)
    assert (ctx.guild_id, ctx.user_id, ctx.mention) == (1, 10, "<@10>")
    assert (ctx.score(), ctx.score(20)) == (0, 4)
    ctx.set_score(7)
    ctx.set_score(1, 20)
    assert (bot.store.score(1, 10), bot.store.score(1, 20)) == (7, 1)
    assert [p.user_id for p in ctx.ranking()] == [10, 20]
    assert bot.refreshed == [1, 1]
    assert ctx.rng is bot.game.random
    bot.game.chances[reset.EVENT.chance] = 0.3
    assert ctx.chance(reset.EVENT.chance) == 0.3
    assert ctx.chance(reset.EVENT.chance, 20) == 0.3


def test_context_chance_is_for_the_given_player():
    bot = make_bot()
    bot.game.rng = press_rolls(pirate=True)
    asyncio.run(bot.game.press(ctx_for(bot, interaction=interaction_for(20))))
    for task in list(bot.game._endings.values()):
        task.cancel()
    ctx = ctx_for(bot)
    assert ctx.chance(dice.STEALABLE) == 1.0
    assert ctx.chance(dice.STEALABLE, 20) == 0.0


def test_later_context_only_pings():
    ctx = ctx_for()
    assert ctx.replied is False
    later = ctx.later()
    assert type(later) is ChannelContext
    assert later.bot is ctx.bot
    assert (later.guild_id, later.channel, later.user) == (1, ctx.channel, ctx.user)
    assert not hasattr(later, "reply_privately")


# --- pings ---


def test_ping_is_public_then_deleted_and_remembered():
    ctx = ctx_for(make_bot(overtake_message_lifetime_seconds=7))

    async def run():
        await ctx.ping("hello", 30)
        await ctx.ping("me", delete_after=2)

    asyncio.run(run())
    first, second = ctx.interaction.channel.send.call_args_list
    assert first.args == ("hello",)
    assert first.kwargs["delete_after"] == 7
    assert [u.id for u in first.kwargs["allowed_mentions"].users] == [30]
    assert "ephemeral" not in first.kwargs
    assert second.kwargs["delete_after"] == 2
    assert [u.id for u in second.kwargs["allowed_mentions"].users] == [10]
    assert ctx.pinged == {30, 10}


def test_ping_without_a_channel_is_logged(caplog):
    caplog.set_level("DEBUG", logger="just_one_more")
    bot = make_bot()
    user = MagicMock(id=10, mention="<@10>")
    ctx = ChannelContext(bot, 1, None, user)
    asyncio.run(ctx.ping("x", 30))
    assert ctx.pinged == set()
    assert "Guild 1: no channel to ping 30 in" in [
        r.getMessage() for r in caplog.records
    ]


def test_failed_ping_is_logged(caplog):
    caplog.set_level("DEBUG", logger="just_one_more")
    ctx = ctx_for()
    ctx.interaction.channel.send.side_effect = discord.HTTPException(
        MagicMock(status=403), "no"
    )
    asyncio.run(ctx.ping("x", 30))
    messages = [r.getMessage() for r in caplog.records]
    assert "Guild 1: could not ping 30 in channel 100" in messages
    # Not counted as pinged, so an overtake ping still goes out.
    assert ctx.pinged == set()


def test_pings_are_logged(caplog):
    caplog.set_level("DEBUG", logger="just_one_more")
    ctx = ctx_for(make_bot(overtake_message_lifetime_seconds=7))
    asyncio.run(ctx.ping("x", 30))
    messages = [r.getMessage() for r in caplog.records]
    assert "Guild 1: pinged 30 in channel 100, deleting in 7s" in messages


# --- ButtonOffer ---


def test_button_works_once():
    async def run():
        bot = MagicMock(spec=Bot)
        bot.on_click = AsyncMock()

        async def on_click(ctx):
            pass

        view = ButtonOffer(bot, "Go", "🎲", on_click, 60)
        interaction = MagicMock(spec=discord.Interaction)
        button = view.children[0]
        await button.callback(interaction)
        await button.callback(interaction)
        bot.on_click.assert_awaited_once_with(interaction, on_click)
        assert view.is_finished()

    asyncio.run(run())


@pytest.mark.parametrize("fails", [False, True])
def test_expired_offer_is_removed(fails, caplog):
    caplog.set_level("DEBUG", logger="just_one_more")

    async def run():
        view = ButtonOffer(MagicMock(), "Go", "🎲", AsyncMock(), 60)
        await view.on_timeout()  # nothing to remove yet
        view.remove_offer = AsyncMock(
            side_effect=discord.HTTPException(MagicMock(status=404), "gone")
            if fails
            else None
        )
        await view.on_timeout()
        view.remove_offer.assert_awaited_once_with()

    asyncio.run(run())
    logged = "Could not remove an expired offer" in [
        r.getMessage() for r in caplog.records
    ]
    assert logged is fails
