"""The game rules: one press is +1, except some presses (1% by default) reset you to 0.

Another 2% of presses also offer a dice roll. The die (1 to 6) picks a
place on the leaderboard, and you take that player's score; theirs goes
to 0.

1 press in 137 gives a Pirate Token instead: for a short while the
holder's presses never reset and the dice can't steal from them.
"""

import random
from collections.abc import Container
from dataclasses import dataclass

from just_one_more.store import Player, Store

# Default chance that a press resets the player to 0.
RESET_CHANCE = 0.01
# Default chance that a press offers a dice roll.
DICE_CHANCE = 0.02
DICE_SIDES = 6
# Default chance that a press gives a Pirate Token.
PIRATE_CHANCE = 1 / 137


@dataclass(frozen=True)
class PressResult:
    previous: int
    score: int
    was_reset: bool
    # The previous leader, when this press took first place from them.
    overtook: int | None
    # Whether this press offers a dice roll.
    dice: bool = False
    # Whether this press gives a Pirate Token.
    pirate: bool = False


@dataclass(frozen=True)
class StealResult:
    # The die face, which is also the leaderboard place it picked.
    roll: int
    # The player in that place, or None if the place is empty or the
    # roller's own, in which case nothing changes.
    victim: int | None
    amount: int
    score: int
    overtook: int | None
    # The player in that place, when a Pirate Token kept their score.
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


def press(
    store: Store,
    guild_id: int,
    user_id: int,
    rng: random.Random | None = None,
    reset_chance: float = RESET_CHANCE,
    dice_chance: float = DICE_CHANCE,
    pirate_chance: float = PIRATE_CHANCE,
    protected: bool = False,
) -> PressResult:
    """Presses once. A protected player (holding a Pirate Token) never
    resets and can't get another token until theirs runs out."""
    roll = (rng or random).random()
    before = store.leader(guild_id)

    # One roll decides all three, so each comes up on its own chance of
    # all presses and never together.
    was_reset = not protected and roll < reset_chance
    dice = reset_chance <= roll < reset_chance + dice_chance
    pirate = (
        not protected
        and reset_chance + dice_chance
        <= roll
        < reset_chance + dice_chance + pirate_chance
    )
    previous = store.score(guild_id, user_id)
    score = 0 if was_reset else previous + 1
    store.set_score(guild_id, user_id, score)

    overtook = _overtook(store, guild_id, user_id, before)
    return PressResult(previous, score, was_reset, overtook, dice, pirate)


def steal(
    store: Store,
    guild_id: int,
    user_id: int,
    rng: random.Random | None = None,
    shielded: Container[int] = (),
) -> StealResult:
    """Rolls the die and takes the score of the player in that place,
    unless they are in shielded (holding a Pirate Token)."""
    roll = (rng or random).randint(1, DICE_SIDES)
    ranking = store.ranking(guild_id)
    score = store.score(guild_id, user_id)
    if roll > len(ranking) or ranking[roll - 1].user_id == user_id:
        return StealResult(roll, None, 0, score, None)
    victim = ranking[roll - 1]
    if victim.user_id in shielded:
        return StealResult(roll, None, 0, score, None, victim.user_id)
    store.set_score(guild_id, victim.user_id, 0)
    score += victim.score
    store.set_score(guild_id, user_id, score)
    overtook = _overtook(store, guild_id, user_id, ranking[0])
    return StealResult(roll, victim.user_id, victim.score, score, overtook)
