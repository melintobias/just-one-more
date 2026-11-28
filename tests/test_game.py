import random

from just_one_more.game import press
from just_one_more.store import Store


class FixedRoll(random.Random):
    def __init__(self, value: float) -> None:
        super().__init__()
        self.value = value

    def random(self) -> float:
        return self.value


GAIN = FixedRoll(0.5)
RESET = FixedRoll(0.0)


def test_press_adds_one():
    store = Store()
    press(store, 1, 10, GAIN)
    result = press(store, 1, 10, GAIN)
    assert result.score == 2
    assert not result.was_reset


def test_press_can_reset_to_zero():
    store = Store()
    press(store, 1, 10, GAIN)
    result = press(store, 1, 10, RESET)
    assert result.score == 0
    assert result.was_reset
    assert store.score(1, 10) == 0


def test_reset_chance_is_one_percent():
    assert not press(Store(), 1, 10, FixedRoll(0.01)).was_reset
    assert press(Store(), 1, 10, FixedRoll(0.0099)).was_reset


def test_overtaking_the_leader_reports_them():
    store = Store()
    press(store, 1, 10, GAIN)
    assert press(store, 1, 20, GAIN).overtook is None  # tie: leader keeps first
    assert press(store, 1, 20, GAIN).overtook == 10


def test_first_player_overtakes_nobody():
    assert press(Store(), 1, 10, GAIN).overtook is None


def test_leader_pressing_again_overtakes_nobody():
    store = Store()
    press(store, 1, 10, GAIN)
    assert press(store, 1, 10, GAIN).overtook is None


def test_leader_resetting_themselves_is_not_an_overtake():
    store = Store()
    press(store, 1, 10, GAIN)
    press(store, 1, 10, GAIN)
    press(store, 1, 20, GAIN)
    assert press(store, 1, 10, RESET).overtook is None
    assert store.leader(1).user_id == 20


def test_new_player_tying_a_zero_leader_does_not_overtake():
    store = Store()
    press(store, 1, 10, RESET)
    assert press(store, 1, 20, RESET).overtook is None


def test_reset_chance_can_be_changed():
    assert press(Store(), 1, 10, FixedRoll(0.4), reset_chance=0.5).was_reset
    assert not press(Store(), 1, 10, FixedRoll(0.0), reset_chance=0).was_reset


def test_result_includes_the_previous_score():
    store = Store()
    press(store, 1, 10, GAIN)
    press(store, 1, 10, GAIN)
    result = press(store, 1, 10, RESET)
    assert (result.previous, result.score) == (2, 0)
