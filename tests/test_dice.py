"""The dice stage: a rare offer to steal the score of a top-six place."""

import asyncio
import random
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

import just_one_more.bot as bot_module
from just_one_more import game
from just_one_more.bot import DICE_OFFER, Bot, DiceView
from just_one_more.game import DICE_SIDES, StealResult, press, steal
from just_one_more.store import Store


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


def ranked_store(*scores):
    """Players 1, 2, 3... with these scores, in this leaderboard order."""
    store = Store()
    for user_id, score in enumerate(scores, start=1):
        store.set_score(1, user_id, score)
    return store


# --- press offers the dice ---


def test_dice_chance_is_two_percent_after_the_reset_chance():
    assert not press(Store(), 1, 10, FixedRoll(0.0099)).dice  # a reset
    assert press(Store(), 1, 10, FixedRoll(0.01)).dice
    assert press(Store(), 1, 10, FixedRoll(0.0299)).dice
    assert not press(Store(), 1, 10, FixedRoll(0.03)).dice


def test_dice_press_still_adds_one():
    result = press(Store(), 1, 10, FixedRoll(0.02))
    assert (result.score, result.was_reset, result.dice) == (1, False, True)


def test_dice_chance_can_be_changed():
    assert press(Store(), 1, 10, FixedRoll(0.4), reset_chance=0, dice_chance=0.5).dice
    assert not press(Store(), 1, 10, FixedRoll(0.0), reset_chance=0, dice_chance=0).dice


def test_normal_press_offers_no_dice():
    assert not press(Store(), 1, 10, FixedRoll(0.5)).dice


# --- steal ---


@pytest.mark.parametrize("roll", range(1, DICE_SIDES + 1))
def test_die_face_picks_that_leaderboard_place(roll):
    store = ranked_store(60, 50, 40, 30, 20, 10, 5)
    result = steal(store, 1, 7, FixedRoll(die=roll))
    amount = 70 - 10 * roll
    assert result == StealResult(roll, roll, amount, 5 + amount, result.overtook)
    assert store.score(1, roll) == 0
    assert store.score(1, 7) == 5 + amount


def test_rolling_your_own_place_changes_nothing():
    store = ranked_store(9, 4)
    assert steal(store, 1, 2, FixedRoll(die=2)) == StealResult(2, None, 0, 4, None)
    assert store.score(1, 1) == 9


def test_rolling_an_empty_place_changes_nothing():
    store = ranked_store(9, 4)
    assert steal(store, 1, 2, FixedRoll(die=3)) == StealResult(3, None, 0, 4, None)
    assert store.score(1, 1) == 9


def test_stealing_from_the_leader_reports_them_overtaken():
    store = ranked_store(9, 4)
    assert steal(store, 1, 2, FixedRoll(die=1)).overtook == 1
    assert store.leader(1).user_id == 2


def test_steal_can_overtake_someone_else():
    store = ranked_store(9, 8, 4)
    result = steal(store, 1, 3, FixedRoll(die=2))
    assert (result.victim, result.overtook, result.score) == (2, 1, 12)


def test_steal_without_passing_the_leader_overtakes_nobody():
    store = ranked_store(20, 8, 4)
    assert steal(store, 1, 3, FixedRoll(die=2)).overtook is None


def test_steal_uses_a_real_die_by_default():
    store = ranked_store(*([1] * 7))
    rolls = {steal(store, 1, 7).roll for _ in range(200)}
    assert rolls == set(range(1, DICE_SIDES + 1))


# --- the bot ---


def interaction_for(user_id=10):
    interaction = MagicMock(spec=discord.Interaction)
    interaction.guild_id = 1
    interaction.user.id = user_id
    interaction.user.mention = f"<@{user_id}>"
    interaction.response.send_message = AsyncMock()
    interaction.response.defer = AsyncMock()
    interaction.response.edit_message = AsyncMock()
    interaction.channel.send = AsyncMock()
    return interaction


def test_dice_press_sends_a_private_offer(monkeypatch):
    bot = Bot(Store(), dice_chance_percent=50)
    bot.schedule_refresh = lambda guild_id: None
    monkeypatch.setattr(
        bot_module,
        "press",
        lambda *args, **kwargs: game.press(*args, rng=FixedRoll(0.4), **kwargs),
    )
    interaction = interaction_for()

    async def run():
        await bot.on_press(interaction)

    asyncio.run(run())
    sent = interaction.response.send_message.call_args
    assert sent.args == (DICE_OFFER,)
    assert sent.kwargs["ephemeral"] is True
    view = sent.kwargs["view"]
    assert isinstance(view, DiceView)
    assert view.offer is interaction
    assert view.timeout == bot_module.DICE_OFFER_SECONDS
    interaction.response.defer.assert_not_called()
    assert bot.store.score(1, 10) == 1


def test_press_uses_the_configured_dice_chance(monkeypatch):
    # 0.995 offers the dice at 100% but not at 99%, so the percent is
    # divided by exactly 100.
    for percent, offered in [(100, True), (99, False)]:
        bot = Bot(Store(), reset_chance_percent=0, dice_chance_percent=percent)
        bot.schedule_refresh = lambda guild_id: None
        monkeypatch.setattr(
            bot_module,
            "press",
            lambda *args, **kwargs: game.press(*args, rng=FixedRoll(0.995), **kwargs),
        )
        interaction = interaction_for()
        asyncio.run(bot.on_press(interaction))
        assert interaction.response.send_message.called is offered


def roll_with(bot, monkeypatch, die, user_id=10):
    monkeypatch.setattr(
        bot_module,
        "steal",
        lambda *args, **kwargs: game.steal(*args, rng=FixedRoll(die=die), **kwargs),
    )
    interaction = interaction_for(user_id)
    asyncio.run(bot.on_roll(interaction))
    return interaction


def test_roll_steals_and_pings_the_victim(monkeypatch):
    bot = Bot(Store(), overtake_message_lifetime_seconds=7)
    bot.store.set_score(1, 20, 9)
    bot.store.set_score(1, 30, 6)
    bot.store.set_score(1, 10, 2)
    redrawn = []
    bot.schedule_refresh = redrawn.append
    bot.ping_overtaken = AsyncMock()
    interaction = roll_with(bot, monkeypatch, die=2)

    interaction.response.edit_message.assert_awaited_once_with(
        content="🎲 You rolled a 2 and stole 6 from <@30>.", view=None
    )
    sent = interaction.channel.send.call_args
    assert sent.args == ("🎲 <@10> rolled a 2 and stole 6 from <@30>",)
    assert sent.kwargs["delete_after"] == 7
    assert [user.id for user in sent.kwargs["allowed_mentions"].users] == [30]
    bot.ping_overtaken.assert_not_awaited()
    assert redrawn == [1]
    assert (bot.store.score(1, 10), bot.store.score(1, 30)) == (8, 0)


def test_roll_that_overtakes_someone_else_pings_them_too(monkeypatch):
    bot = Bot(Store())
    bot.store.set_score(1, 20, 9)
    bot.store.set_score(1, 30, 8)
    bot.store.set_score(1, 10, 2)
    bot.schedule_refresh = lambda guild_id: None
    bot.ping_overtaken = AsyncMock()
    interaction = roll_with(bot, monkeypatch, die=2)
    bot.ping_overtaken.assert_awaited_once_with(interaction, 20)


def test_stealing_from_the_leader_pings_them_once(monkeypatch):
    bot = Bot(Store())
    bot.store.set_score(1, 20, 9)
    bot.store.set_score(1, 10, 2)
    bot.schedule_refresh = lambda guild_id: None
    bot.ping_overtaken = AsyncMock()
    interaction = roll_with(bot, monkeypatch, die=1)
    bot.ping_overtaken.assert_not_awaited()
    assert interaction.channel.send.await_count == 1


def test_missed_roll_says_so_and_pings_nobody(monkeypatch):
    bot = Bot(Store())
    bot.store.set_score(1, 10, 2)
    redrawn = []
    bot.schedule_refresh = redrawn.append
    interaction = roll_with(bot, monkeypatch, die=4)
    interaction.response.edit_message.assert_awaited_once_with(
        content="🎲 You rolled a 4. Nothing to steal there.", view=None
    )
    interaction.channel.send.assert_not_called()
    assert redrawn == []


def test_rolls_are_logged(monkeypatch, caplog):
    caplog.set_level("DEBUG", logger="just_one_more")
    bot = Bot(Store())
    bot.store.set_score(1, 20, 9)
    bot.schedule_refresh = lambda guild_id: None
    roll_with(bot, monkeypatch, die=1)
    roll_with(bot, monkeypatch, die=6)
    messages = [record.getMessage() for record in caplog.records]
    assert any("rolled 1, stole 9 from 20, now 9" in m for m in messages)
    assert any("rolled 6, nobody to steal from" in m for m in messages)


def test_roll_button_rolls_once():
    async def run():
        view = DiceView()
        interaction = MagicMock(spec=discord.Interaction)
        interaction.client = MagicMock(spec=Bot)
        interaction.client.on_roll = AsyncMock()
        button = view.children[0]
        await button.callback(interaction)
        await button.callback(interaction)
        interaction.client.on_roll.assert_awaited_once_with(interaction)
        assert view.is_finished()

    asyncio.run(run())


def test_roll_button_looks_like_a_dice():
    async def run():
        button = DiceView().children[0]
        assert (button.label, str(button.emoji)) == ("Roll the dice", "🎲")
        assert button.style == discord.ButtonStyle.red

    asyncio.run(run())


def test_expired_offer_is_removed():
    async def run():
        view = DiceView()
        await view.on_timeout()  # no offer yet: nothing to remove
        view.offer = MagicMock(spec=discord.Interaction)
        view.offer.delete_original_response = AsyncMock(
            side_effect=discord.HTTPException(MagicMock(status=404), "gone")
        )
        await view.on_timeout()  # an error is not raised
        view.offer.delete_original_response.assert_awaited_once()

    asyncio.run(run())


def test_offer_expires_after_a_minute():
    assert bot_module.DICE_OFFER_SECONDS == 60
    assert bot_module.DICE_CHANCE_PERCENT == 2


def test_offer_explains_the_dice():
    assert DICE_OFFER == (
        "🎲 The dice found you. Roll it to steal the score of whoever holds"
        " that place on the leaderboard."
    )
