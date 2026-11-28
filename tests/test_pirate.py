"""The Pirate Token: a rare press that keeps the presser's score safe."""

import asyncio
import random
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

import just_one_more.bot as bot_module
from just_one_more import game
from just_one_more.bot import Bot
from just_one_more.game import DICE_SIDES, PIRATE_CHANCE, StealResult, press, steal
from just_one_more.store import Store

# The pirate band starts after the reset (1%) and dice (2%) bands.
PIRATE_START = 0.03


class FixedRoll(random.Random):
    def __init__(self, value: float = 0.5, die: int = 1) -> None:
        super().__init__()
        self.value = value
        self.die = die

    def random(self) -> float:
        return self.value

    def randint(self, a: int, b: int) -> int:
        assert (a, b) == (1, DICE_SIDES)
        return self.die


# --- press gives a token ---


def test_pirate_chance_is_one_in_137_after_the_dice_chance():
    assert PIRATE_CHANCE == 1 / 137
    assert not press(Store(), 1, 10, FixedRoll(0.0299)).pirate  # the dice
    assert press(Store(), 1, 10, FixedRoll(PIRATE_START)).pirate
    end = PIRATE_START + 1 / 137
    assert press(Store(), 1, 10, FixedRoll(end - 1e-9)).pirate
    assert not press(Store(), 1, 10, FixedRoll(end)).pirate


def test_pirate_press_still_adds_one_and_nothing_else():
    result = press(Store(), 1, 10, FixedRoll(PIRATE_START))
    assert (result.score, result.was_reset, result.dice, result.pirate) == (
        1,
        False,
        False,
        True,
    )


def test_pirate_chance_can_be_changed():
    roll = FixedRoll(0.4)
    assert press(
        Store(), 1, 10, roll, reset_chance=0, dice_chance=0, pirate_chance=0.5
    ).pirate
    assert not press(
        Store(), 1, 10, FixedRoll(0.0), reset_chance=0, dice_chance=0, pirate_chance=0
    ).pirate


def test_protected_press_never_resets():
    store = Store()
    store.set_score(1, 10, 7)
    result = press(store, 1, 10, FixedRoll(0.0), protected=True)
    assert (result.score, result.was_reset, result.dice) == (8, False, False)


def test_protected_press_can_still_offer_the_dice():
    assert press(Store(), 1, 10, FixedRoll(0.01), protected=True).dice


def test_protected_press_gives_no_second_token():
    assert not press(Store(), 1, 10, FixedRoll(PIRATE_START), protected=True).pirate


# --- the dice can't steal from a token holder ---


def test_steal_from_a_shielded_player_takes_nothing():
    store = Store()
    store.set_score(1, 1, 9)
    store.set_score(1, 2, 4)
    result = steal(store, 1, 2, FixedRoll(die=1), shielded={1})
    assert result == StealResult(1, None, 0, 4, None, shielded=1)
    assert (store.score(1, 1), store.score(1, 2)) == (9, 4)


def test_steal_from_an_unshielded_player_still_works():
    store = Store()
    store.set_score(1, 1, 9)
    store.set_score(1, 2, 4)
    assert steal(store, 1, 2, FixedRoll(die=1), shielded={3}).victim == 1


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


def rolling(monkeypatch, value):
    monkeypatch.setattr(
        bot_module,
        "press",
        lambda *args, **kwargs: game.press(*args, rng=FixedRoll(value), **kwargs),
    )


def pirate_bot(**kwargs):
    bot = Bot(Store(), overtake_message_lifetime_seconds=3, **kwargs)
    bot.schedule_refresh = lambda guild_id: None
    return bot


def test_token_is_announced_protects_and_its_end_is_announced(monkeypatch):
    bot = pirate_bot(pirate_token_seconds=0.05)
    interaction = interaction_for()

    async def run():
        rolling(monkeypatch, PIRATE_START)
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
        rolling(monkeypatch, 0.0)
        await bot.on_press(interaction)
        assert bot.store.score(1, 10) == 2

        await bot._pirates[(1, 10)]
        end = interaction.channel.send.call_args
        assert end.args == ("🏴‍☠️ <@10>'s Pirate Token has run out.",)
        assert end.kwargs["delete_after"] == 3
        assert interaction.channel.send.await_count == 2

        # Once it ran out, a reset roll resets again.
        await bot.on_press(interaction)
        assert bot.store.score(1, 10) == 0

    asyncio.run(run())
    assert bot._pirates == {}


def test_press_uses_the_configured_pirate_chance(monkeypatch):
    # 0.995 gives a token at 100% but not at 99%, so the percent is
    # divided by exactly 100.
    for percent, given in [(100, True), (99, False)]:
        bot = pirate_bot(
            reset_chance_percent=0,
            dice_chance_percent=0,
            pirate_chance_percent=percent,
            pirate_token_seconds=0,
        )
        rolling(monkeypatch, 0.995)
        interaction = interaction_for()

        async def run(bot=bot, interaction=interaction):
            await bot.on_press(interaction)
            for task in list(bot._pirates.values()):
                await task

        asyncio.run(run())
        assert interaction.channel.send.called is given


def test_token_lasts_fourteen_seconds_by_default():
    assert bot_module.PIRATE_TOKEN_SECONDS == 14
    assert Bot(Store()).pirate_token_seconds == 14
    assert Bot(Store()).pirate_chance_percent == 100 / 137


def test_token_protects_only_its_holder_in_its_server(monkeypatch):
    bot = pirate_bot(pirate_token_seconds=60)

    async def run():
        rolling(monkeypatch, PIRATE_START)
        await bot.on_press(interaction_for(10, guild_id=1))
        rolling(monkeypatch, 0.0)
        bot.store.set_score(1, 20, 5)
        bot.store.set_score(2, 10, 5)
        await bot.on_press(interaction_for(20, guild_id=1))
        await bot.on_press(interaction_for(10, guild_id=2))
        for task in bot._pirates.values():
            task.cancel()

    asyncio.run(run())
    assert (bot.store.score(1, 20), bot.store.score(2, 10)) == (0, 0)


@pytest.mark.parametrize("held", [True, False])
def test_roll_on_a_token_holder_steals_nothing(monkeypatch, held):
    bot = pirate_bot()
    bot.store.set_score(1, 20, 9)
    bot.store.set_score(1, 10, 2)
    monkeypatch.setattr(
        bot_module,
        "steal",
        lambda *args, **kwargs: game.steal(*args, rng=FixedRoll(die=1), **kwargs),
    )
    interaction = interaction_for()

    async def run():
        if held:
            bot._pirates[(1, 20)] = asyncio.create_task(asyncio.sleep(0))
        # Another server's token doesn't count.
        bot._pirates[(2, 20)] = asyncio.create_task(asyncio.sleep(0))
        await bot.on_roll(interaction)

    asyncio.run(run())
    if held:
        interaction.response.edit_message.assert_awaited_once_with(
            content="🎲 You rolled a 1, but <@20> holds a Pirate Token. Nothing stolen.",
            view=None,
        )
        interaction.channel.send.assert_not_called()
        assert bot.store.score(1, 20) == 9
    else:
        assert bot.store.score(1, 20) == 0


def test_tokens_are_logged(monkeypatch, caplog):
    caplog.set_level("DEBUG", logger="just_one_more")
    bot = pirate_bot(pirate_token_seconds=0)

    async def run():
        rolling(monkeypatch, PIRATE_START)
        await bot.on_press(interaction_for())
        await bot._pirates[(1, 10)]

    asyncio.run(run())
    messages = [record.getMessage() for record in caplog.records]
    assert any("0 -> 1, got a Pirate Token" in m for m in messages)
    assert any("Pirate Token ran out" in m for m in messages)
