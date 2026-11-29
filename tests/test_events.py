"""The game's Events, each run against a FakeContext."""

import asyncio

import pytest
from fake_context import FakeContext, click, press
from rolls import HIT, MISS, Clock, Rolls, press_rolls

from just_one_more.events import EVENTS, dice, pirate_token, plus_one, reset
from just_one_more.game import Game
from just_one_more.store import Store


def game(store=None, rolls=None, **kwargs):
    return Game(store or Store(), EVENTS, rng=rolls or press_rolls(), **kwargs)


def ranked_store(*scores):
    """Players 1, 2, 3... with these scores, in this leaderboard order."""
    store = Store()
    for user_id, score in enumerate(scores, start=1):
        store.set_score(1, user_id, score)
    return store


# --- the list ---


def test_events_roll_in_this_order():
    assert [e.name for e in EVENTS] == ["plus_one", "reset", "dice", "pirate_token"]


def test_default_chances():
    chances = [e.chance.default for e in EVENTS]
    assert chances == [1.0, 0.01, 0.02, 1 / 137]
    assert all(e.chance.setting for e in EVENTS)


# --- Plus One ---


def test_plus_one_adds_one():
    g = game()
    press(g)
    press(g)
    assert g.store.score(1, 10) == 2


def test_plus_one_can_be_made_rarer():
    g = game(chances={plus_one.EVENT.chance: 0.5}, rolls=Rolls(0.5, MISS, MISS, MISS))
    press(g)
    assert g.store.score(1, 10) == 0


def test_plain_press_sends_nothing():
    ctx = press(game())
    assert (ctx.replies, ctx.pings, ctx.offers) == ([], [], [])


# --- Reset ---


def test_reset_sets_the_score_to_zero_and_says_so_cryptically():
    store = Store()
    store.set_score(1, 10, 4)
    ctx = press(game(store, press_rolls(reset=True)))
    assert store.score(1, 10) == 0
    [(message, disappear)] = ctx.replies
    assert message in reset.RESET_MESSAGES
    assert disappear is True


def test_reset_chance_is_one_percent_on_its_own_roll():
    assert press(game(rolls=Rolls(HIT, 0.0099, MISS, MISS))).replies
    assert not press(game(rolls=Rolls(HIT, 0.01, MISS, MISS))).replies


def test_reset_messages_never_spell_it_out():
    for message in reset.RESET_MESSAGES:
        assert "reset" not in message.lower()
        assert "score" not in message.lower()


def test_reset_picks_its_message_with_the_games_rng():
    rolls = press_rolls(reset=True)
    rolls.choice = lambda options: options[3]
    assert press(game(rolls=rolls)).replies == [(reset.RESET_MESSAGES[3], True)]


def test_resets_are_logged(caplog):
    caplog.set_level("DEBUG", logger="just_one_more")
    store = Store()
    store.set_score(1, 10, 4)
    ctx = press(game(store, press_rolls(reset=True)))
    messages = [record.getMessage() for record in caplog.records]
    assert f"Guild 1: 10 reset from 5 to 0, told {ctx.replies[0][0]!r}" in messages


# --- Dice ---


def test_dice_offers_a_private_roll_button():
    ctx = press(game(rolls=press_rolls(dice=True)))
    [offer] = ctx.offers
    assert (offer.content, offer.label, offer.emoji, offer.expires) == (
        "🎲 the dice found you",
        "Roll the dice",
        "🎲",
        60,
    )
    assert offer.on_click is dice.steal
    assert ctx.game.store.score(1, 10) == 1


def test_dice_offers_are_logged(caplog):
    caplog.set_level("DEBUG", logger="just_one_more")
    press(game(rolls=press_rolls(dice=True)))
    messages = [record.getMessage() for record in caplog.records]
    assert "Guild 1: 10 offered the dice" in messages


def test_dice_chance_is_two_percent_on_its_own_roll():
    assert press(game(rolls=Rolls(HIT, MISS, 0.0199, MISS))).offers
    assert not press(game(rolls=Rolls(HIT, MISS, 0.02, MISS))).offers


def test_reset_and_dice_can_come_together():
    ctx = press(game(rolls=press_rolls(reset=True, dice=True)))
    assert len(ctx.replies) == 1 and len(ctx.offers) == 1


def roll(store, user_id, die, *values, g=None):
    g = g or game(store)
    g.rng = Rolls(*values, die=die)
    return click(g, dice.steal, user_id), g


@pytest.mark.parametrize("face", range(1, dice.SIDES + 1))
def test_die_face_picks_that_leaderboard_place(face):
    store = ranked_store(60, 50, 40, 30, 20, 10, 5)
    ctx, _g = roll(store, 7, face)
    amount = 70 - 10 * face
    assert store.score(1, face) == 0
    assert store.score(1, 7) == 5 + amount
    assert ctx.replies[0] == (
        f"🎲 You rolled a {face} and stole {amount} from <@{face}>.",
        False,
    )
    assert ctx.pings[0] == (
        f"🎲 <@7> rolled a {face} and stole {amount} from <@{face}>",
        face,
        None,
    )


@pytest.mark.parametrize("face", [2, 3])
def test_rolling_your_own_or_an_empty_place_changes_nothing(face):
    store = ranked_store(9, 4)
    ctx, _g = roll(store, 2, face)
    assert ctx.replies == [(f"🎲 You rolled a {face}. Nothing to steal there.", False)]
    assert ctx.pings == []
    assert (store.score(1, 1), store.score(1, 2)) == (9, 4)


def test_rolling_a_place_with_no_points_changes_nothing():
    store = ranked_store(9, 0)
    ctx, _g = roll(store, 3, 2)
    assert ctx.replies == [("🎲 You rolled a 2. Nothing to steal there.", False)]
    assert ctx.pings == []
    assert [p.user_id for p in store.ranking(1)] == [1, 2]


def test_last_place_can_be_stolen_from_by_someone_off_the_board():
    store = ranked_store(9, 4)
    roll(store, 5, 2)
    assert (store.score(1, 2), store.score(1, 5)) == (0, 4)


def test_stealing_from_the_leader_pings_them_once():
    store = ranked_store(9, 4)
    ctx, _g = roll(store, 2, 1)
    assert [target for _c, target, _d in ctx.pings] == [1]
    assert store.leader(1).user_id == 2


def test_steal_that_passes_someone_else_pings_them_too():
    store = ranked_store(9, 8, 4)
    ctx, _g = roll(store, 3, 2)
    assert [target for _c, target, _d in ctx.pings] == [2, 1]
    assert ctx.pings[1][0] == "<@3> beat <@1>"


def test_steal_uses_a_real_die_by_default():
    store = ranked_store(*([1] * 7))
    g = Game(store, EVENTS)
    faces = set()
    for _ in range(200):
        ctx = click(g, dice.steal, 7)
        faces.add(int(ctx.replies[0][0].split()[4].rstrip(".")))
    assert faces == set(range(1, dice.SIDES + 1))


def test_stealable_chance_decides_whether_the_steal_works():
    store = ranked_store(9, 4)
    g = game(store, chances={dice.STEALABLE: 0.5})
    ctx, _g = roll(store, 2, 1, 0.5, g=g)
    assert ctx.replies == [
        (
            "🎲 You rolled a 1, but <@1>'s points are safe right now. Nothing stolen.",
            False,
        )
    ]
    assert ctx.pings == []
    assert store.score(1, 1) == 9
    _ctx, _g = roll(store, 2, 1, 0.4999, g=g)
    assert store.score(1, 1) == 0


def test_stealable_by_default_even_at_the_highest_roll():
    store = ranked_store(9, 4)
    roll(store, 2, 1, MISS)
    assert store.score(1, 2) == 13


def test_stealable_has_no_setting():
    assert dice.STEALABLE.setting is False
    assert dice.STEALABLE.default == 1.0


def test_rolls_are_logged(caplog):
    caplog.set_level("DEBUG", logger="just_one_more")
    store = ranked_store(9, 4)
    roll(store, 2, 3)
    g = game(store, chances={dice.STEALABLE: 0})
    roll(store, 2, 1, g=g)
    roll(store, 2, 1)
    messages = [record.getMessage() for record in caplog.records]
    assert "Guild 1: 2 rolled 3, nobody to steal from" in messages
    assert "Guild 1: 2 rolled 1, 1 can't be stolen from" in messages
    assert "Guild 1: 2 rolled 1, stole 9 from 1, now 13" in messages


# --- Pirate Token ---


def pirate_game(store=None, clock=None):
    return game(store, press_rolls(pirate=True), clock=clock or Clock())


def test_pirate_token_is_announced_with_its_seconds():
    g = pirate_game()
    g.durations[pirate_token.EFFECT] = 3
    ctx = press(g)
    assert ctx.pings == [
        ("🏴‍☠️ <@10> found a Pirate Token! Their points are safe for 3 seconds.", 10, 3)
    ]
    assert g.store.score(1, 10) == 1


def test_pirate_token_lasts_fourteen_seconds_by_default():
    effect = pirate_token.EFFECT
    assert (effect.name, effect.seconds, effect.held_by) == (
        "pirate_token",
        14,
        "player",
    )
    assert pirate_token.EVENT.effect is effect


def test_pirate_token_chance_is_one_in_137_on_its_own_roll():
    end = 1 / 137
    assert press(game(rolls=Rolls(HIT, MISS, MISS, end - 1e-9))).pings
    assert not press(game(rolls=Rolls(HIT, MISS, MISS, end))).pings


def test_token_stops_resets_until_it_runs_out():
    clock = Clock()
    g = pirate_game(clock=clock)
    press(g)
    g.rng = press_rolls(reset=True)
    clock.now = 13.999
    assert press(g).replies == []
    assert g.store.score(1, 10) == 2
    clock.now = 14
    press(g)
    assert g.store.score(1, 10) == 0


def test_reset_on_the_same_press_as_a_token_still_resets():
    g = game(rolls=press_rolls(reset=True, pirate=True), clock=Clock())
    ctx = press(g)
    assert g.store.score(1, 10) == 0
    assert len(ctx.replies) == 1 and len(ctx.pings) == 1
    g.rng = press_rolls(reset=True)
    press(g)
    assert g.store.score(1, 10) == 1


def test_token_holder_can_still_get_the_dice():
    g = pirate_game()
    press(g)
    g.rng = press_rolls(dice=True)
    assert press(g).offers


def test_steal_from_a_token_holder_takes_nothing():
    store = ranked_store(8, 4)
    g = pirate_game(store)
    press(g, 1)
    ctx, _g = roll(store, 2, 1, g=g)
    assert "safe right now" in ctx.replies[0][0]
    assert (store.score(1, 1), store.score(1, 2)) == (9, 4)


def test_token_protects_only_its_holder_in_its_server():
    store = Store()
    g = pirate_game(store)
    press(g, 10)
    g.rng = press_rolls(reset=True)
    store.set_score(1, 20, 5)
    store.set_score(2, 10, 5)
    press(g, 20)
    press(g, 10, guild_id=2)
    assert (store.score(1, 20), store.score(2, 10)) == (0, 0)


def test_token_end_is_announced():
    g = pirate_game()
    g.durations[pirate_token.EFFECT] = 0.01

    async def run():
        ctx = FakeContext(g)
        await g.press(ctx)
        await g._endings[(1, 10, pirate_token.EFFECT)]
        return ctx

    ctx = asyncio.run(run())
    assert ctx.laters[0].pings == [("🏴‍☠️ <@10>'s Pirate Token has run out.", 10, None)]


def test_reset_messages_use_a_real_rng_by_default():
    messages = {
        press(Game(Store(), [reset.EVENT], chances={reset.EVENT.chance: 1})).replies[0][
            0
        ]
        for _ in range(200)
    }
    assert len(messages) > 1
