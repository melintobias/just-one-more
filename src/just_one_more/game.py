"""The game rules: one press is +1, and Events can happen on any press.

Each Event has its own Chance and rolls on its own, so several can
happen on one press. By default:

- 1% of presses reset you to 0.
- 2% of presses offer a dice roll. The die (1 to 6) picks a place on the
  leaderboard, and you take that player's score; theirs goes to 0.
- 1 press in 137 gives a Pirate Token: for a short while the holder's
  presses never reset and the dice can't steal from them.

An Event that lasts is an Active Event. While it lasts it multiplies its
holder's Chances, which is how a Pirate Token keeps a score safe.
"""

import random
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from just_one_more.store import Player, Store

# Event names, which are also the names of their Chances.
RESET = "reset"
DICE = "dice"
PIRATE = "pirate"
# Not an Event: the Chance that a Steal takes the score the die lands on.
STEALABLE = "stealable"

# Default chance that a press resets the player to 0.
RESET_CHANCE = 0.01
# Default chance that a press offers a dice roll.
DICE_CHANCE = 0.02
DICE_SIDES = 6
# Default chance that a press gives a Pirate Token.
PIRATE_CHANCE = 1 / 137
# Default seconds a Pirate Token keeps its holder's score safe.
PIRATE_TOKEN_SECONDS = 14.0

# Who holds an Active Event: the player who pressed, or their whole server.
PLAYER = "player"
SERVER = "server"


def _no_factors() -> Mapping[str, float]:
    return MappingProxyType({})


@dataclass(frozen=True, eq=False)
class Event:
    """A rule with its own Chance of happening on each press.

    effect, if set, turns the presser's new score into another one. An
    Event with lasts > 0 is an Active Event: for that many seconds its
    holder's Chances are multiplied by factors (a Chance's name to its
    factor). Happening again while active starts the time over.
    """

    name: str
    chance: float
    effect: Callable[[int], int] | None = None
    lasts: float = 0.0
    factors: Mapping[str, float] = field(default_factory=_no_factors)
    held_by: str = PLAYER


def default_events(
    reset_chance: float = RESET_CHANCE,
    dice_chance: float = DICE_CHANCE,
    pirate_chance: float = PIRATE_CHANCE,
    pirate_token_seconds: float = PIRATE_TOKEN_SECONDS,
) -> tuple[Event, ...]:
    """The game's Events, in the order they roll and apply."""
    return (
        Event(RESET, reset_chance, effect=lambda _score: 0),
        Event(DICE, dice_chance),
        Event(
            PIRATE,
            pirate_chance,
            lasts=pirate_token_seconds,
            factors=MappingProxyType({RESET: 0.0, STEALABLE: 0.0}),
        ),
    )


@dataclass(frozen=True)
class PressResult:
    previous: int
    score: int
    # The Events that happened, in the order they rolled.
    events: tuple[Event, ...]
    # The previous leader, when this press took first place from them.
    overtook: int | None

    def happened(self, name: str) -> bool:
        return any(event.name == name for event in self.events)


@dataclass(frozen=True)
class StealResult:
    # The die face, which is also the leaderboard place it picked.
    roll: int
    # The player in that place, or None if the place is empty, the
    # roller's own, or the player can't be stolen from right now.
    victim: int | None
    amount: int
    score: int
    overtook: int | None
    # The player in that place, when an Active Event kept their score.
    shielded: int | None = None


def _overtook(
    store: Store, guild_id: int, user_id: int, before: Player | None
) -> int | None:
    after = store.leader(guild_id)
    if (
        before is not None
        and before.user_id != user_id
        and after is not None
        and after.user_id == user_id
    ):
        return before.user_id
    return None


class Game:
    """Presses and Steals for every server, with the Active Events they start.

    Active Events are only kept in memory, so they end when the bot stops.
    clock gives the time in seconds; only differences between its
    readings matter.
    """

    def __init__(
        self,
        store: Store,
        events: Iterable[Event] | None = None,
        rng: random.Random | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.store = store
        self.events = tuple(default_events() if events is None else events)
        self.rng = rng
        self.clock = clock
        # (guild, holding player or None for the server, event name) ->
        # the Event and when it ends.
        self._active: dict[tuple[int, int | None, str], tuple[Event, float]] = {}

    def _random(self) -> random.Random:
        return self.rng or random  # type: ignore[return-value]

    def chance(self, guild_id: int, user_id: int, name: str, base: float) -> float:
        """base, multiplied by every factor for name of the Active Events
        held by this player or their server."""
        now = self.clock()
        chance = base
        for key, (event, ends) in list(self._active.items()):
            if ends <= now:
                del self._active[key]
                continue
            active_guild, holder, _name = key
            if active_guild == guild_id and holder in (user_id, None):
                chance *= event.factors.get(name, 1.0)
        return chance

    def press(self, guild_id: int, user_id: int) -> PressResult:
        """Presses once: +1, then every Event that happened, in order."""
        # Chances are fixed before anything happens, so an Event that
        # starts on this press only changes the presses after it.
        chances = [
            self.chance(guild_id, user_id, event.name, event.chance)
            for event in self.events
        ]
        rng = self._random()
        happened = tuple(
            event
            for event, chance in zip(self.events, chances)
            if rng.random() < chance
        )

        before = self.store.leader(guild_id)
        previous = self.store.score(guild_id, user_id)
        score = previous + 1
        for event in happened:
            if event.effect is not None:
                score = event.effect(score)
        self.store.set_score(guild_id, user_id, score)

        now = self.clock()
        for event in happened:
            # One with no duration would end at once anyway.
            if event.lasts > 0:  # pragma: no mutate
                holder = user_id if event.held_by == PLAYER else None
                self._active[(guild_id, holder, event.name)] = (
                    event,
                    now + event.lasts,
                )

        overtook = _overtook(self.store, guild_id, user_id, before)
        return PressResult(previous, score, happened, overtook)

    def steal(self, guild_id: int, user_id: int) -> StealResult:
        """Rolls the die and takes the score of the player in that place,
        if their stealable Chance comes up (always, unless an Active Event
        changes it)."""
        rng = self._random()
        roll = rng.randint(1, DICE_SIDES)
        ranking = self.store.ranking(guild_id)
        score = self.store.score(guild_id, user_id)
        if roll > len(ranking) or ranking[roll - 1].user_id == user_id:
            return StealResult(roll, None, 0, score, None)
        victim = ranking[roll - 1]
        if not rng.random() < self.chance(guild_id, victim.user_id, STEALABLE, 1.0):
            return StealResult(roll, None, 0, score, None, victim.user_id)
        self.store.set_score(guild_id, victim.user_id, 0)
        score += victim.score
        self.store.set_score(guild_id, user_id, score)
        overtook = _overtook(self.store, guild_id, user_id, ranking[0])
        return StealResult(roll, victim.user_id, victim.score, score, overtook)
