"""A random source that gives chosen rolls, for tests."""

import random
from itertools import cycle

from just_one_more.game import DICE_SIDES

# Rolls that make an Event happen, or not, whatever its Chance below 1.
HIT = 0.0
MISS = 0.999999


class Rolls(random.Random):
    """random() gives values in turn, starting over at the end; randint()
    gives die. Each press draws one value per Event, in Event order."""

    def __init__(self, *values: float, die: int = 1) -> None:
        super().__init__()
        self._values = cycle(values or (0.5,))
        self.die = die

    def random(self) -> float:
        return next(self._values)

    def randint(self, a: int, b: int) -> int:
        assert (a, b) == (1, DICE_SIDES)
        return self.die


def press_rolls(reset: bool = False, dice: bool = False, pirate: bool = False) -> Rolls:
    """Rolls for presses with the default Events: reset, dice, pirate."""
    return Rolls(*(HIT if hit else MISS for hit in (reset, dice, pirate)))


class Clock:
    """A clock that only moves when told to."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now
