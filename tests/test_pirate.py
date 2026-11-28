"""The Pirate Token: a rare press that keeps the presser's score safe."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from rolls import MISS, Clock, Rolls, press_rolls

from just_one_more.bot import Bot
from just_one_more.game import DICE, PIRATE, RESET, Game, StealResult
from just_one_more.store import Store

# --- in the game ---


def test_pirate_chance_is_one_in_137_on_its_own_roll():
    end = 1 / 137
    assert (
        Game(Store(), rng=Rolls(MISS, MISS, end - 1e-9)).press(1, 10).happened(PIRATE)
    )
    assert not Game(Store(), rng=Rolls(MISS, MISS, end)).press(1, 10).happened(PIRATE)


def test_pirate_press_still_adds_one():
    result = Game(Store(), rng=press_rolls(pirate=True)).press(1, 10)
    assert result.score == 1
    assert [e.name for e in result.events] == [PIRATE]


def test_token_holder_can_still_get_the_dice():
    game = Game(Store(), rng=press_rolls(pirate=True), clock=Clock())
    game.press(1, 10)
    game.rng = press_rolls(reset=True, dice=True)
    result = game.press(1, 10)
    assert [e.name for e in result.events] == [DICE]
    assert result.score == 2


def test_steal_from_a_token_holder_takes_nothing():
    store = Store()
    store.set_score(1, 1, 8)
    store.set_score(1, 2, 4)
    game = Game(store, rng=press_rolls(pirate=True), clock=Clock())
    game.press(1, 1)
    game.rng = Rolls(die=1)
    assert game.steal(1, 2) == StealResult(1, None, 0, 4, None, shielded=1)
    assert (store.score(1, 1), store.score(1, 2)) == (9, 4)


def test_token_holder_can_still_steal():
    store = Store()
    store.set_score(1, 1, 8)
    store.set_score(1, 2, 4)
    game = Game(store, rng=press_rolls(pirate=True), clock=Clock())
    game.press(1, 2)
    game.rng = Rolls(die=1)
    assert game.steal(1, 2).victim == 1


def test_token_ends_its_shield_when_it_runs_out():
    clock = Clock()
    store = Store()
    store.set_score(1, 1, 8)
    game = Game(store, rng=press_rolls(pirate=True), clock=clock)
    game.press(1, 1)
    clock.now = 14
    game.rng = Rolls(die=1)
    assert game.steal(1, 2).victim == 1


# --- the bot ---


def interaction_for(user_id=10, guild_id=1):
    interaction = MagicMock(spec=discord.Interaction)
    interaction.guild_id = guild_id
    interaction.user.id = user_id
    interaction.user.mention = f"<@{user_id}>"
    interaction.response.send_message = AsyncMock()
    interaction.response.defer = AsyncMock()
    interaction.response.edit_message = AsyncMock()
    interaction.channel.send = AsyncMock()
    return interaction


def pirate_bot(**kwargs):
    bot = Bot(Store(), overtake_message_lifetime_seconds=3, **kwargs)
    bot.schedule_refresh = lambda guild_id: None
    return bot


def test_token_is_announced_protects_and_its_end_is_announced():
    bot = pirate_bot(pirate_token_seconds=0.05)
    clock = bot.game.clock = Clock()
    interaction = interaction_for()

    async def run():
        bot.game.rng = press_rolls(pirate=True)
        await bot.on_press(interaction)
        interaction.response.defer.assert_awaited_once()
        interaction.response.send_message.assert_not_called()
        start = interaction.channel.send.call_args
        assert start.args == (
            "🏴‍☠️ <@10> found a Pirate Token! Their points are safe for 0.05 seconds.",
        )
        assert start.kwargs["delete_after"] == 0.05
        assert [u.id for u in start.kwargs["allowed_mentions"].users] == [10]

        # A reset roll is now a plain +1.
        bot.game.rng = press_rolls(reset=True)
        await bot.on_press(interaction)
        assert bot.store.score(1, 10) == 2

        await bot._endings[(1, 10, PIRATE)]
        end = interaction.channel.send.call_args
        assert end.args == ("🏴‍☠️ <@10>'s Pirate Token has run out.",)
        assert end.kwargs["delete_after"] == 3
        assert interaction.channel.send.await_count == 2

        # Once it ran out, a reset roll resets again.
        clock.now = 0.05
        await bot.on_press(interaction)
        assert bot.store.score(1, 10) == 0

    asyncio.run(run())
    assert bot._endings == {}


def test_another_token_is_announced_again_and_ends_once():
    bot = pirate_bot(pirate_token_seconds=0.05)
    interaction = interaction_for()

    async def run():
        bot.game.rng = press_rolls(pirate=True)
        await bot.on_press(interaction)
        first = bot._endings[(1, 10, PIRATE)]
        await bot.on_press(interaction)
        second = bot._endings[(1, 10, PIRATE)]
        assert first is not second
        await second
        assert first.cancelled()

    asyncio.run(run())
    sent = [call.args[0] for call in interaction.channel.send.call_args_list]
    assert [("found" in text, "run out" in text) for text in sent] == [
        (True, False),
        (True, False),
        (False, True),
    ]


def test_press_uses_the_configured_pirate_chance():
    # 0.995 gives a token at 100% but not at 99%, so the percent is
    # divided by exactly 100.
    for percent, given in [(100, True), (99, False)]:
        bot = pirate_bot(pirate_chance_percent=percent, pirate_token_seconds=0)
        interaction = interaction_for()
        bot.game.rng = Rolls(MISS, MISS, 0.995)

        async def run(bot=bot, interaction=interaction):
            await bot.on_press(interaction)
            for task in list(bot._endings.values()):
                await task

        asyncio.run(run())
        assert interaction.channel.send.called is given


def test_token_lasts_fourteen_seconds_by_default():
    pirate = Bot(Store()).game.events[2]
    assert (pirate.name, pirate.lasts, pirate.chance) == (PIRATE, 14, 1 / 137)


def test_bot_passes_its_chances_to_the_game():
    bot = Bot(
        Store(),
        reset_chance_percent=50,
        dice_chance_percent=25,
        pirate_token_seconds=3,
    )
    reset, dice, pirate = bot.game.events
    assert pirate.lasts == 3
    assert (reset.name, reset.chance, dice.name, dice.chance) == (
        RESET,
        0.5,
        DICE,
        0.25,
    )


@pytest.mark.parametrize("held", [True, False])
def test_roll_on_a_token_holder_steals_nothing(held):
    bot = pirate_bot()
    bot.game.clock = Clock()
    bot.store.set_score(1, 20, 8)
    bot.store.set_score(1, 10, 2)
    bot.game.rng = press_rolls(pirate=True)
    if held:
        bot.game.press(1, 20)
    # Another server's token doesn't count.
    bot.game.press(2, 20)
    bot.game.rng = Rolls(die=1)
    interaction = interaction_for()
    asyncio.run(bot.on_roll(interaction))
    if held:
        interaction.response.edit_message.assert_awaited_once_with(
            content="🎲 You rolled a 1, but <@20> holds a Pirate Token. Nothing stolen.",
            view=None,
        )
        interaction.channel.send.assert_not_called()
        assert bot.store.score(1, 20) == 9
    else:
        assert bot.store.score(1, 20) == 0


def test_tokens_are_logged(caplog):
    caplog.set_level("DEBUG", logger="just_one_more")
    bot = pirate_bot(pirate_token_seconds=0)

    async def run():
        bot.game.rng = press_rolls(pirate=True)
        await bot.on_press(interaction_for())
        await bot._endings[(1, 10, PIRATE)]

    asyncio.run(run())
    messages = [record.getMessage() for record in caplog.records]
    assert any("(10) got a Pirate Token for 0s" in m for m in messages)
    assert any("Pirate Token ran out" in m for m in messages)
