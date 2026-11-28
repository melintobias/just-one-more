"""The game rules: one press is +1, except some presses (1% by default) reset you to 0.

Another 2% of presses also offer a dice roll. The die (1 to 6) picks a
place on the leaderboard, and you take that player's score; theirs goes
to 0.
"""

import random
from dataclasses import dataclass

from just_one_more.store import Player, Store

# Default chance that a press resets the player to 0.
RESET_CHANCE = 0.01
# Default chance that a press offers a dice roll.
DICE_CHANCE = 0.02
DICE_SIDES = 6


@dataclass(frozen=True)
class PressResult:
    previous: int
    score: int
    was_reset: bool
    # The previous leader, when this press took first place from them.
    overtook: int | None
    # Whether this press offers a dice roll.
    dice: bool = False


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
) -> PressResult:
    roll = (rng or random).random()
    before = store.leader(guild_id)

    was_reset = roll < reset_chance
    # One roll decides both, so the dice comes up on dice_chance of all
    # presses, never on a reset.
    dice = not was_reset and roll < reset_chance + dice_chance
    previous = store.score(guild_id, user_id)
    score = 0 if was_reset else previous + 1
    store.set_score(guild_id, user_id, score)

    overtook = _overtook(store, guild_id, user_id, before)
    return PressResult(previous, score, was_reset, overtook, dice)


def steal(
    store: Store,
    guild_id: int,
    user_id: int,
    rng: random.Random | None = None,
) -> StealResult:
    """Rolls the die and takes the score of the player in that place."""
    roll = (rng or random).randint(1, DICE_SIDES)
    ranking = store.ranking(guild_id)
    score = store.score(guild_id, user_id)
    if roll > len(ranking) or ranking[roll - 1].user_id == user_id:
        return StealResult(roll, None, 0, score, None)
    victim = ranking[roll - 1]
    store.set_score(guild_id, victim.user_id, 0)
    score += victim.score
    store.set_score(guild_id, user_id, score)
    overtook = _overtook(store, guild_id, user_id, ranking[0])
    return StealResult(roll, victim.user_id, victim.score, score, overtook)
