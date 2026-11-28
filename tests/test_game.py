"""Presses and the Events that can happen on them."""

from types import MappingProxyType

import pytest
from rolls import HIT, MISS, Clock, Rolls, press_rolls

from just_one_more.game import (
    DICE,
    PIRATE,
    RESET,
    SERVER,
    STEALABLE,
    Event,
    Game,
    default_events,
)
from just_one_more.store import Store

GAIN = press_rolls()
RESET_ROLLS = press_rolls(reset=True)


def game(store=None, rolls=GAIN, **kwargs):
    return Game(store or Store(), rng=rolls, **kwargs)


def names(result):
    return [event.name for event in result.events]


# --- +1 and resets ---


def test_press_adds_one():
    g = game()
    g.press(1, 10)
    result = g.press(1, 10)
    assert result.score == 2
    assert result.events == ()
    assert not result.happened(RESET)


def test_press_can_reset_to_zero():
    g = game()
    g.press(1, 10)
    g.rng = RESET_ROLLS
    result = g.press(1, 10)
    assert result.score == 0
    assert result.happened(RESET)
    assert g.store.score(1, 10) == 0


def test_reset_chance_is_one_percent():
    assert not game(rolls=Rolls(0.01, MISS, MISS)).press(1, 10).happened(RESET)
    assert game(rolls=Rolls(0.0099, MISS, MISS)).press(1, 10).happened(RESET)


def test_result_includes_the_previous_score():
    g = game()
    g.press(1, 10)
    g.press(1, 10)
    g.rng = RESET_ROLLS
    result = g.press(1, 10)
    assert (result.previous, result.score) == (2, 0)


def test_default_rng_is_random():
    store = Store()
    sure = Game(store, [Event("sure", 1.0), Event("never", 0.0)])
    assert names(sure.press(1, 10)) == ["sure"]


# --- overtakes ---


def test_overtaking_the_leader_reports_them():
    g = game()
    g.press(1, 10)
    assert g.press(1, 20).overtook is None  # tie: leader keeps first
    assert g.press(1, 20).overtook == 10


def test_first_player_overtakes_nobody():
    assert game().press(1, 10).overtook is None


def test_leader_pressing_again_overtakes_nobody():
    g = game()
    g.press(1, 10)
    assert g.press(1, 10).overtook is None


def test_leader_resetting_themselves_is_not_an_overtake():
    g = game()
    g.press(1, 10)
    g.press(1, 10)
    g.press(1, 20)
    g.rng = RESET_ROLLS
    assert g.press(1, 10).overtook is None
    assert g.store.leader(1).user_id == 20


def test_new_player_tying_a_zero_leader_does_not_overtake():
    g = game(rolls=RESET_ROLLS)
    g.press(1, 10)
    assert g.press(1, 20).overtook is None


# --- the default Events ---


def test_default_events_and_their_chances():
    reset, dice, pirate = default_events()
    assert [e.name for e in (reset, dice, pirate)] == [RESET, DICE, PIRATE]
    assert (reset.chance, dice.chance, pirate.chance) == (0.01, 0.02, 1 / 137)
    assert (reset.lasts, dice.lasts, pirate.lasts) == (0, 0, 14)
    assert reset.effect(41) == 0
    assert dice.effect is None and pirate.effect is None
    assert dict(pirate.factors) == {RESET: 0, STEALABLE: 0}
    assert dict(reset.factors) == {} and dict(dice.factors) == {}


def test_default_events_can_be_changed():
    reset, dice, pirate = default_events(0.1, 0.2, 0.3, 5)
    assert (reset.chance, dice.chance, pirate.chance, pirate.lasts) == (
        0.1,
        0.2,
        0.3,
        5,
    )


def test_game_uses_the_default_events():
    assert [e.name for e in Game(Store()).events] == [RESET, DICE, PIRATE]


def test_event_factors_cant_be_changed():
    event = Event("x", 0.5)
    assert isinstance(event.factors, MappingProxyType)
    with pytest.raises(TypeError):
        event.factors["y"] = 2  # type: ignore[index]


# --- Events roll on their own ---


def test_every_event_rolls_on_its_own():
    result = game(rolls=press_rolls(True, True, True)).press(1, 10)
    assert names(result) == [RESET, DICE, PIRATE]
    assert result.score == 0


def test_each_event_draws_one_roll_even_at_no_chance():
    events = [Event("a", 0.0), Event("b", 0.5), Event("c", 0.5)]
    result = game(rolls=Rolls(HIT, 0.4, 0.6), events=events).press(1, 10)
    assert names(result) == ["b"]


def test_event_chance_is_a_strict_upper_limit():
    events = [Event("a", 0.5)]
    assert names(game(rolls=Rolls(0.4999), events=events).press(1, 10)) == ["a"]
    assert names(game(rolls=Rolls(0.5), events=events).press(1, 10)) == []


def test_dice_chance_is_two_percent_on_its_own_roll():
    assert game(rolls=Rolls(MISS, 0.0199, MISS)).press(1, 10).happened(DICE)
    assert not game(rolls=Rolls(MISS, 0.02, MISS)).press(1, 10).happened(DICE)


def test_effects_apply_in_event_order():
    double = Event("double", 1.0, effect=lambda score: score * 2)
    reset = Event(RESET, 1.0, effect=lambda _score: 0)
    store = Store()
    store.set_score(1, 10, 4)
    assert Game(store, [double, reset], rng=Rolls(HIT)).press(1, 10).score == 0
    store.set_score(1, 10, 4)
    assert Game(store, [reset, double], rng=Rolls(HIT)).press(1, 10).score == 0
    store.set_score(1, 10, 4)
    # +1 comes first, then the effect.
    assert Game(store, [double], rng=Rolls(HIT)).press(1, 10).score == 10
    plus_ten = Event("plus ten", 1.0, effect=lambda score: score + 10)
    assert Game(store, [reset, plus_ten], rng=Rolls(HIT)).press(1, 10).score == 10
    assert Game(store, [plus_ten, reset], rng=Rolls(HIT)).press(1, 10).score == 0


# --- Active Events ---


def pirate_game(store=None):
    clock = Clock()
    return game(store, rolls=press_rolls(pirate=True), clock=clock), clock


def test_pirate_token_stops_resets_until_it_runs_out():
    g, clock = pirate_game()
    assert g.press(1, 10).happened(PIRATE)
    g.rng = RESET_ROLLS
    clock.now = 13.999
    assert g.press(1, 10).score == 2
    clock.now = 14
    assert g.press(1, 10).score == 0


def test_reset_on_the_same_press_as_a_token_still_resets():
    g, _clock = pirate_game()
    g.rng = press_rolls(reset=True, pirate=True)
    result = g.press(1, 10)
    assert names(result) == [RESET, PIRATE]
    assert result.score == 0
    g.rng = RESET_ROLLS
    assert g.press(1, 10).score == 1


def test_another_token_starts_its_time_over():
    g, clock = pirate_game()
    g.press(1, 10)
    clock.now = 10
    assert g.press(1, 10).happened(PIRATE)
    g.rng = RESET_ROLLS
    clock.now = 23.9
    assert g.press(1, 10).score == 3
    clock.now = 24
    assert g.press(1, 10).score == 0


def test_token_protects_only_its_holder_in_its_server():
    g, _clock = pirate_game()
    g.press(1, 10)
    g.rng = RESET_ROLLS
    g.store.set_score(1, 20, 5)
    g.store.set_score(2, 10, 5)
    assert g.press(1, 20).score == 0
    assert g.press(2, 10).score == 0


def test_an_event_with_no_duration_is_not_active():
    g = game(
        rolls=press_rolls(pirate=True), events=default_events(pirate_token_seconds=0)
    )
    g.press(1, 10)
    g.rng = RESET_ROLLS
    assert g.press(1, 10).score == 0


def test_server_events_change_every_players_chances_in_that_server():
    clock = Clock()
    lucky = Event("lucky", 0.5, lasts=10, factors={DICE: 3}, held_by=SERVER)
    g = Game(Store(), [lucky], rng=Rolls(HIT), clock=clock)
    g.press(1, 10)
    assert g.chance(1, 20, DICE, 0.1) == pytest.approx(0.3)
    assert g.chance(1, 20, RESET, 0.1) == 0.1
    assert g.chance(2, 20, DICE, 0.1) == 0.1
    clock.now = 10
    assert g.chance(1, 20, DICE, 0.1) == 0.1


def test_factors_of_several_active_events_multiply():
    clock = Clock()
    events = [
        Event("a", 1.0, lasts=10, factors={DICE: 2}),
        Event("b", 1.0, lasts=5, factors={DICE: 3}, held_by=SERVER),
    ]
    g = Game(Store(), events, rng=Rolls(HIT), clock=clock)
    g.press(1, 10)
    assert g.chance(1, 10, DICE, 0.1) == pytest.approx(0.6)
    assert g.chance(1, 20, DICE, 0.1) == pytest.approx(0.3)
    clock.now = 5
    assert g.chance(1, 10, DICE, 0.1) == pytest.approx(0.2)


def test_an_ended_event_does_not_hide_later_active_ones():
    clock = Clock()
    events = [
        Event("short", 1.0, lasts=1, factors={DICE: 2}),
        Event("long", 1.0, lasts=10, factors={DICE: 3}),
    ]
    g = Game(Store(), events, rng=Rolls(HIT), clock=clock)
    g.press(1, 10)
    clock.now = 1
    assert g.chance(1, 10, DICE, 0.1) == pytest.approx(0.3)


def test_active_event_changes_the_chance_its_event_rolls_with():
    clock = Clock()
    hot = Event("hot", 0.5, lasts=10, factors={"hot": 0})
    g = Game(Store(), [hot], rng=Rolls(0.4), clock=clock)
    assert g.press(1, 10).happened("hot")
    assert not g.press(1, 10).happened("hot")
