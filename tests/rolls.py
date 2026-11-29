"""A random source that gives chosen rolls, for tests."""

import random
from itertools import cycle

from just_one_more.events.dice import SIDES as DICE_SIDES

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

    def getrandbits(self, k: int) -> int:
        # Defined here so choice() uses real random bits instead of
        # drawing from the scripted rolls.
        return super().getrandbits(k)

    def randint(self, a: int, b: int) -> int:
        assert (a, b) == (1, DICE_SIDES)
        return self.die


def press_rolls(
    reset: bool = False,
    dice: bool = False,
    pirate: bool = False,
    plus_one: bool = True,
) -> Rolls:
    """Rolls for presses with the game's Events: +1, reset, dice, pirate."""
    return Rolls(*(HIT if hit else MISS for hit in (plus_one, reset, dice, pirate)))


class Clock:
    """A clock that only moves when told to."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now
