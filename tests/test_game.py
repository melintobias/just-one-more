"""The engine: rolling Events, running them, Effects and overtakes."""

import asyncio

import pytest
from fake_context import FakeContext, press
from rolls import HIT, MISS, Clock, Rolls

from just_one_more.game import SERVER, Chance, Effect, Event, Game
from just_one_more.store import Store


def recording(name, log, chance=1.0, **kwargs):
    """An Event whose function notes its name in log."""

    async def run(ctx):
        log.append(name)

    return Event(Chance(name, chance), run, **kwargs)


def adding(name, amount, chance=1.0):
    async def run(ctx):
        ctx.set_score(ctx.score() + amount)

    return Event(Chance(name, chance), run)


def names(events):
    return [event.name for event in events]


# --- Chances and Events ---


def test_chance_setting_name():
    assert Chance("pirate_token", 0.1).setting_name == "PIRATE_TOKEN_CHANCE_PERCENT"
    assert Chance("x", 0.1).setting is True
    assert Chance("x", 0.1, setting=False).setting is False


def test_event_is_named_after_its_chance():
    assert Event(Chance("dice", 0.02)).name == "dice"


def test_effect_setting_name_and_defaults():
    effect = Effect("pirate_token", 14)
    assert effect.setting_name == "PIRATE_TOKEN_SECONDS"
    assert dict(effect.factors) == {}
    assert effect.on_start is None and effect.on_end is None


def test_effect_factor_by_chance_or_by_event():
    a, b, c = Chance("a", 0.5), Chance("b", 0.5), Chance("c", 0.5)
    event = Event(b)
    effect = Effect("e", 1, factors={a: 2.0, event: 3.0})
    assert (effect.factor(a), effect.factor(b), effect.factor(c)) == (2.0, 3.0, 1.0)


def test_effect_factor_ignores_other_events():
    effect = Effect("e", 1, factors={Event(Chance("x", 0.5)): 0.0})
    assert effect.factor(Chance("y", 0.5)) == 1.0


# --- rolling ---


def test_every_event_rolls_on_its_own_in_order():
    events = [Event(Chance(name, 0.5)) for name in "abc"]
    game = Game(Store(), events, rng=Rolls(0.4, 0.6, 0.4999))
    assert names(game.roll(1, 10)) == ["a", "c"]


def test_chance_is_a_strict_upper_limit():
    game = Game(Store(), [Event(Chance("a", 0.5))], rng=Rolls(0.5))
    assert game.roll(1, 10) == ()


def test_each_event_takes_one_roll_even_at_no_chance():
    events = [Event(Chance("a", 0.0)), Event(Chance("b", 0.5))]
    game = Game(Store(), events, rng=Rolls(HIT, 0.4))
    assert names(game.roll(1, 10)) == ["b"]


def test_settings_override_the_default_chance():
    chance = Chance("a", 0.5)
    game = Game(Store(), [Event(chance)], {chance: 0.25}, rng=Rolls(0.3))
    assert game.setting(chance) == 0.25
    assert game.roll(1, 10) == ()


def test_default_rng_is_random():
    sure, never = Event(Chance("sure", 1.0)), Event(Chance("never", 0.0))
    assert Game(Store(), [sure, never]).roll(1, 10) == (sure,)


# --- pressing ---


def test_press_runs_the_events_that_came_up_in_order():
    log = []
    events = [recording("a", log), recording("b", log, 0.5), recording("c", log)]
    game = Game(Store(), events, rng=Rolls(HIT, MISS, HIT))
    ctx = FakeContext(game)
    assert names(asyncio.run(game.press(ctx))) == ["a", "c"]
    assert log == ["a", "c"]


def test_event_functions_change_scores_in_order():
    events = [adding("plus", 1), adding("double", 0)]

    async def double(ctx):
        ctx.set_score(ctx.score() * 2)

    events[1] = Event(Chance("double", 1.0), double)
    store = Store()
    store.set_score(1, 10, 4)
    press(Game(store, events, rng=Rolls(HIT)))
    assert store.score(1, 10) == 10


def test_an_event_without_a_function_only_starts_its_effect():
    effect = Effect("e", 10)
    game = Game(Store(), [Event(Chance("e", 1.0), effect=effect)], clock=Clock())
    press(game)
    assert game.holds(1, 10, effect)
    assert game.store.score(1, 10) == 0


def test_presses_are_logged(caplog):
    caplog.set_level("DEBUG", logger="just_one_more")
    game = Game(Store(), [adding("plus_one", 1), adding("never", 5, 0.0)])
    press(game)
    press(Game(Store(), []))
    press(Game(Store(), [adding("plus_one", 1), adding("bonus", 2)]), 20)
    messages = [record.getMessage() for record in caplog.records]
    assert "Guild 1: 20 pressed, 0 -> 3, plus_one, bonus" in messages
    assert "Guild 1: 10 pressed, 0 -> 1, plus_one" in messages
    assert "Guild 1: 10 pressed, 0 -> 0, nothing" in messages


# --- overtakes ---


def plus_one_game(store=None):
    return Game(store or Store(), [adding("plus_one", 1)])


def test_overtaking_the_leader_pings_them():
    game = plus_one_game()
    press(game, 10)
    assert press(game, 20).pings == []  # tie: the leader keeps first
    assert press(game, 20).pings == [("<@20> beat <@10>", 10, None)]


def test_first_player_overtakes_nobody():
    assert press(plus_one_game()).pings == []


def test_leader_pressing_again_overtakes_nobody():
    game = plus_one_game()
    press(game)
    assert press(game).pings == []


def test_leader_dropping_is_not_an_overtake():
    async def drop(ctx):
        ctx.set_score(0)

    store = Store()
    store.set_score(1, 10, 5)
    store.set_score(1, 20, 3)
    game = Game(store, [Event(Chance("drop", 1.0), drop)])
    assert press(game, 10).pings == []
    assert store.leader(1).user_id == 20


def test_overtake_with_no_one_left_is_not_an_overtake():
    async def wipe(ctx):
        ctx.game.store._db.execute("DELETE FROM players")

    store = Store()
    store.set_score(1, 20, 5)
    game = Game(store, [Event(Chance("wipe", 1.0), wipe)])
    assert press(game, 10).pings == []


def test_already_pinged_leader_gets_no_overtake_ping():
    async def take(ctx):
        ctx.set_score(ctx.score(20) + 1)
        ctx.set_score(0, 20)
        await ctx.ping("took it", 20)

    store = Store()
    store.set_score(1, 20, 5)
    game = Game(store, [Event(Chance("take", 1.0), take)])
    assert press(game, 10).pings == [("took it", 20, None)]


def test_act_checks_the_overtake_after_any_action():
    async def jump(ctx):
        ctx.set_score(9)

    store = Store()
    store.set_score(1, 20, 5)
    game = Game(store, [])
    ctx = FakeContext(game)
    asyncio.run(game.act(ctx, jump))
    assert ctx.pings == [("<@10> beat <@20>", 20, None)]


def test_overtakes_are_logged(caplog):
    caplog.set_level("DEBUG", logger="just_one_more")
    game = plus_one_game()
    press(game, 10)
    press(game, 20)
    press(game, 20)
    messages = [record.getMessage() for record in caplog.records]
    assert "Guild 1: 20 overtook 10 with 2" in messages


# --- Effects ---


def effect_game(effect, chance=1.0, clock=None, store=None):
    event = Event(Chance("give", chance), effect=effect)
    return Game(store or Store(), [event], clock=clock or Clock(), rng=Rolls(HIT))


def test_effect_lasts_its_seconds():
    clock = Clock()
    effect = Effect("e", 10)
    game = effect_game(effect, clock=clock)
    press(game)
    clock.now = 9.999
    assert game.holds(1, 10, effect)
    clock.now = 10
    assert not game.holds(1, 10, effect)
    assert not game.holds(1, 20, effect)


def test_effect_multiplies_its_holders_chances():
    clock = Clock()
    target = Chance("target", 0.2)
    game = effect_game(Effect("e", 10, factors={target: 3.0}), clock=clock)
    press(game)
    assert game.chance(1, 10, target) == pytest.approx(0.6)
    assert game.chance(1, 20, target) == pytest.approx(0.2)
    assert game.chance(2, 10, target) == pytest.approx(0.2)
    clock.now = 10
    assert game.chance(1, 10, target) == pytest.approx(0.2)


def test_server_effect_multiplies_everyones_chances_in_that_server():
    target = Chance("target", 0.2)
    effect = Effect("e", 10, factors={target: 3.0}, held_by=SERVER)
    game = effect_game(effect)
    press(game)
    assert game.holds(1, None, effect)
    assert game.chance(1, 20, target) == pytest.approx(0.6)
    assert game.chance(2, 20, target) == pytest.approx(0.2)


def test_factors_of_several_effects_multiply():
    clock = Clock()
    target = Chance("target", 0.1)
    short = Effect("short", 5, factors={target: 2.0})
    long = Effect("long", 10, factors={target: 3.0}, held_by=SERVER)
    events = [
        Event(Chance("a", 1.0), effect=short),
        Event(Chance("b", 1.0), effect=long),
    ]
    game = Game(Store(), events, clock=clock)
    press(game)
    assert game.chance(1, 10, target) == pytest.approx(0.6)
    clock.now = 5
    # The ended Effect doesn't hide the one still running.
    assert game.chance(1, 10, target) == pytest.approx(0.3)


def test_chances_are_fixed_before_an_effect_starts():
    clock = Clock()
    target = Chance("target", 0.5)
    effect = Effect("e", 10, factors={target: 0.0})
    events = [Event(Chance("give", 1.0), effect=effect), Event(target)]
    game = Game(Store(), events, clock=clock, rng=Rolls(HIT))
    assert names(asyncio.run(game.press(FakeContext(game)))) == ["give", "target"]
    assert names(asyncio.run(game.press(FakeContext(game)))) == ["give"]


def test_durations_override_the_effects_seconds():
    clock = Clock()
    effect = Effect("e", 10)
    game = Game(
        Store(),
        [Event(Chance("give", 1.0), effect=effect)],
        durations={effect: 3},
        clock=clock,
    )
    assert game.seconds(effect) == 3
    press(game)
    clock.now = 3
    assert not game.holds(1, 10, effect)


def test_on_start_gets_the_press_and_the_seconds():
    started = []

    async def on_start(ctx, seconds):
        started.append((ctx.user_id, seconds))

    effect = Effect("e", 10, on_start=on_start)
    game = Game(
        Store(),
        [Event(Chance("give", 1.0), effect=effect)],
        durations={effect: 7},
        clock=Clock(),
    )
    press(game)
    assert started == [(10, 7)]


def test_on_end_runs_later_with_a_later_context():
    async def on_end(ctx):
        await ctx.ping("ended")

    effect = Effect("e", 0.01, on_end=on_end)
    game = effect_game(effect)

    async def run():
        ctx = FakeContext(game)
        await game.press(ctx)
        await game._endings[(1, 10, effect)]
        return ctx

    ctx = asyncio.run(run())
    assert ctx.pings == []
    assert ctx.laters[0].pings == [("ended", 10, None)]
    assert game._endings == {}


def test_getting_an_effect_again_starts_it_over():
    clock = Clock()
    started = []

    async def on_start(ctx, seconds):
        started.append(clock.now)

    async def on_end(ctx):
        await ctx.ping("ended")

    effect = Effect("e", 10, on_start=on_start, on_end=on_end)
    game = effect_game(effect, clock=clock)

    async def run():
        await game.press(FakeContext(game))
        first = game._endings[(1, 10, effect)]
        clock.now = 6
        ctx = FakeContext(game)
        await game.press(ctx)
        second = game._endings[(1, 10, effect)]
        await asyncio.sleep(0)
        assert first.cancelled()
        assert first is not second
        second.cancel()

    asyncio.run(run())
    assert started == [0, 6]
    clock.now = 15.9
    assert game.holds(1, 10, effect)
    clock.now = 16
    assert not game.holds(1, 10, effect)


def test_effect_set_to_no_time_does_not_start():
    calls = []

    async def on_start(ctx, seconds):
        calls.append("start")

    async def on_end(ctx):
        calls.append("end")

    effect = Effect("e", 10, on_start=on_start, on_end=on_end)
    event = Event(Chance("give", 1.0), effect=effect)
    game = Game(Store(), [event], durations={effect: 0}, clock=Clock())
    press(game)
    assert not game.holds(1, 10, effect)
    assert game._endings == {}
    assert calls == []


def test_failed_start_cancels_the_end():
    async def on_start(ctx, seconds):
        raise RuntimeError("no channel")

    async def on_end(ctx):
        pass

    effect = Effect("e", 10, on_start=on_start, on_end=on_end)
    game = effect_game(effect)

    async def run():
        with pytest.raises(RuntimeError):
            await game.press(FakeContext(game))
        return game._endings

    assert asyncio.run(run()) == {}


def test_failed_start_without_an_end_still_raises():
    async def on_start(ctx, seconds):
        raise RuntimeError("no channel")

    game = effect_game(Effect("e", 10, on_start=on_start))
    with pytest.raises(RuntimeError):
        press(game)


def test_effect_without_on_end_schedules_nothing():
    game = effect_game(Effect("e", 10))
    press(game)
    assert game._endings == {}


def test_effects_are_logged(caplog):
    caplog.set_level("DEBUG", logger="just_one_more")

    async def on_end(ctx):
        pass

    effect = Effect("shield", 0.01, on_end=on_end)
    game = effect_game(effect)

    async def run():
        await game.press(FakeContext(game))
        await game._endings[(1, 10, effect)]

    asyncio.run(run())
    messages = [record.getMessage() for record in caplog.records]
    assert "Guild 1: 10 started shield for 0.01s" in messages
    assert "Guild 1: 10's shield ran out" in messages
