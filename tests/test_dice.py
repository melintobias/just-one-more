"""The dice stage: a rare offer to steal the score of a top-six place."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from rolls import HIT, MISS, Clock, Rolls, press_rolls

import just_one_more.bot as bot_module
from just_one_more.bot import DICE_OFFER, Bot, DiceView
from just_one_more.game import DICE, DICE_SIDES, STEALABLE, Event, Game, StealResult
from just_one_more.messages import RESET_MESSAGES
from just_one_more.store import Store


def ranked_store(*scores):
    """Players 1, 2, 3... with these scores, in this leaderboard order."""
    store = Store()
    for user_id, score in enumerate(scores, start=1):
        store.set_score(1, user_id, score)
    return store


def steal(store, user_id, die, *values, game=None):
    game = game or Game(store)
    game.rng = Rolls(*values, die=die)
    return game.steal(1, user_id)


# --- press offers the dice ---


def test_dice_press_still_adds_one():
    result = Game(Store(), rng=press_rolls(dice=True)).press(1, 10)
    assert (result.score, [e.name for e in result.events]) == (1, [DICE])


def test_normal_press_offers_no_dice():
    assert not Game(Store(), rng=press_rolls()).press(1, 10).happened(DICE)


# --- steal ---


@pytest.mark.parametrize("roll", range(1, DICE_SIDES + 1))
def test_die_face_picks_that_leaderboard_place(roll):
    store = ranked_store(60, 50, 40, 30, 20, 10, 5)
    result = steal(store, 7, roll)
    amount = 70 - 10 * roll
    assert result == StealResult(roll, roll, amount, 5 + amount, result.overtook)
    assert store.score(1, roll) == 0
    assert store.score(1, 7) == 5 + amount


def test_rolling_your_own_place_changes_nothing():
    store = ranked_store(9, 4)
    assert steal(store, 2, 2) == StealResult(2, None, 0, 4, None)
    assert store.score(1, 1) == 9


def test_rolling_an_empty_place_changes_nothing():
    store = ranked_store(9, 4)
    assert steal(store, 2, 3) == StealResult(3, None, 0, 4, None)
    assert store.score(1, 1) == 9


def test_stealing_from_the_leader_reports_them_overtaken():
    store = ranked_store(9, 4)
    assert steal(store, 2, 1).overtook == 1
    assert store.leader(1).user_id == 2


def test_steal_can_overtake_someone_else():
    store = ranked_store(9, 8, 4)
    result = steal(store, 3, 2)
    assert (result.victim, result.overtook, result.score) == (2, 1, 12)


def test_steal_without_passing_the_leader_overtakes_nobody():
    store = ranked_store(20, 8, 4)
    assert steal(store, 3, 2).overtook is None


def test_steal_uses_a_real_die_by_default():
    game = Game(ranked_store(*([1] * 7)))
    rolls = {game.steal(1, 7).roll for _ in range(200)}
    assert rolls == set(range(1, DICE_SIDES + 1))


def test_stealable_chance_decides_whether_the_steal_works():
    clock = Clock()
    half = Event("half", 1.0, lasts=10, factors={STEALABLE: 0.5})
    store = ranked_store(9, 4)
    game = Game(store, [half], rng=Rolls(HIT), clock=clock)
    game.press(1, 1)
    assert steal(store, 2, 1, 0.5, game=game) == StealResult(
        1, None, 0, 4, None, shielded=1
    )
    assert steal(store, 2, 1, 0.4999, game=game).victim == 1


def test_stealable_by_default_even_at_the_highest_roll():
    store = ranked_store(9, 4)
    assert steal(store, 2, 1, MISS).victim == 1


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
    interaction.followup.send = AsyncMock(return_value=MagicMock(delete=AsyncMock()))
    return interaction


def press_with(bot, rolls, interaction=None):
    bot.game.rng = rolls
    interaction = interaction or interaction_for()
    asyncio.run(bot.on_press(interaction))
    return interaction


def test_dice_press_sends_a_private_offer():
    bot = Bot(Store())
    bot.schedule_refresh = lambda guild_id: None
    interaction = press_with(bot, press_rolls(dice=True))
    sent = interaction.response.send_message.call_args
    assert sent.args == (DICE_OFFER,)
    assert sent.kwargs["ephemeral"] is True
    view = sent.kwargs["view"]
    assert isinstance(view, DiceView)
    assert view.remove_offer == interaction.delete_original_response
    assert view.timeout == bot_module.DICE_OFFER_SECONDS
    interaction.response.defer.assert_not_called()
    interaction.followup.send.assert_not_called()
    assert bot.store.score(1, 10) == 1


def test_reset_and_dice_on_one_press_send_both_privately():
    bot = Bot(Store())
    bot.schedule_refresh = lambda guild_id: None
    interaction = press_with(bot, press_rolls(reset=True, dice=True))
    reset = interaction.response.send_message.call_args
    assert reset.kwargs == {"ephemeral": True, "delete_after": 5.0}
    offer = interaction.followup.send.call_args
    assert offer.args == (DICE_OFFER,)
    assert (offer.kwargs["ephemeral"], offer.kwargs["wait"]) == (True, True)
    view = offer.kwargs["view"]
    assert view.remove_offer == interaction.followup.send.return_value.delete
    interaction.response.defer.assert_not_called()
    assert bot.store.score(1, 10) == 0


def test_a_later_reset_message_is_a_follow_up_that_deletes_itself():
    bot = Bot(Store(), reset_message_lifetime_seconds=4)
    bot.schedule_refresh = lambda guild_id: None
    reset, dice, pirate = bot.game.events
    bot.game.events = (dice, reset, pirate)
    interaction = press_with(bot, press_rolls(reset=True, dice=True))
    assert interaction.response.send_message.call_args.args == (DICE_OFFER,)
    sent = interaction.followup.send.call_args
    assert sent.args[0] in RESET_MESSAGES
    assert sent.kwargs == {"ephemeral": True, "wait": True}
    message = interaction.followup.send.return_value
    message.delete.assert_awaited_once_with(delay=4)


def test_press_uses_the_configured_dice_chance():
    # 0.995 offers the dice at 100% but not at 99%, so the percent is
    # divided by exactly 100.
    for percent, offered in [(100, True), (99, False)]:
        bot = Bot(Store(), dice_chance_percent=percent)
        bot.schedule_refresh = lambda guild_id: None
        interaction = press_with(bot, Rolls(MISS, 0.995, MISS))
        assert interaction.response.send_message.called is offered


def test_dice_offers_are_logged(caplog):
    caplog.set_level("DEBUG", logger="just_one_more")
    bot = Bot(Store())
    bot.schedule_refresh = lambda guild_id: None
    press_with(bot, press_rolls(dice=True))
    messages = [record.getMessage() for record in caplog.records]
    assert any("(10) offered the dice" in m for m in messages)


def roll_with(bot, die, user_id=10):
    bot.game.rng = Rolls(die=die)
    interaction = interaction_for(user_id)
    asyncio.run(bot.on_roll(interaction))
    return interaction


def test_roll_steals_and_pings_the_victim():
    bot = Bot(Store(), overtake_message_lifetime_seconds=7)
    bot.store.set_score(1, 20, 9)
    bot.store.set_score(1, 30, 6)
    bot.store.set_score(1, 10, 2)
    redrawn = []
    bot.schedule_refresh = redrawn.append
    bot.ping_overtaken = AsyncMock()
    interaction = roll_with(bot, die=2)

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


def test_roll_that_overtakes_someone_else_pings_them_too():
    bot = Bot(Store())
    bot.store.set_score(1, 20, 9)
    bot.store.set_score(1, 30, 8)
    bot.store.set_score(1, 10, 2)
    bot.schedule_refresh = lambda guild_id: None
    bot.ping_overtaken = AsyncMock()
    interaction = roll_with(bot, die=2)
    bot.ping_overtaken.assert_awaited_once_with(interaction, 20)


def test_stealing_from_the_leader_pings_them_once():
    bot = Bot(Store())
    bot.store.set_score(1, 20, 9)
    bot.store.set_score(1, 10, 2)
    bot.schedule_refresh = lambda guild_id: None
    bot.ping_overtaken = AsyncMock()
    interaction = roll_with(bot, die=1)
    bot.ping_overtaken.assert_not_awaited()
    assert interaction.channel.send.await_count == 1


def test_missed_roll_says_so_and_pings_nobody():
    bot = Bot(Store())
    bot.store.set_score(1, 10, 2)
    redrawn = []
    bot.schedule_refresh = redrawn.append
    interaction = roll_with(bot, die=4)
    interaction.response.edit_message.assert_awaited_once_with(
        content="🎲 You rolled a 4. Nothing to steal there.", view=None
    )
    interaction.channel.send.assert_not_called()
    assert redrawn == []


def test_rolls_are_logged(caplog):
    caplog.set_level("DEBUG", logger="just_one_more")
    bot = Bot(Store())
    bot.store.set_score(1, 20, 9)
    bot.schedule_refresh = lambda guild_id: None
    roll_with(bot, die=1)
    roll_with(bot, die=6)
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
        view.remove_offer = AsyncMock(
            side_effect=discord.HTTPException(MagicMock(status=404), "gone")
        )
        await view.on_timeout()  # an error is not raised
        view.remove_offer.assert_awaited_once_with()

    asyncio.run(run())


def test_offer_expires_after_a_minute():
    assert bot_module.DICE_OFFER_SECONDS == 60
    assert bot_module.DICE_CHANCE_PERCENT == 2


def test_offer_explains_the_dice():
    assert DICE_OFFER == "🎲 the dice found you"
