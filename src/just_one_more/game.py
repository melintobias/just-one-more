"""The game rules: one press is +1, except some presses (1% by default) reset you to 0."""

import random
from dataclasses import dataclass

from just_one_more.store import Store

# Default chance that a press resets the player to 0.
RESET_CHANCE = 0.01


@dataclass(frozen=True)
class PressResult:
    previous: int
    score: int
    was_reset: bool
    # The previous leader, when this press took first place from them.
    overtook: int | None


def press(
    store: Store,
    guild_id: int,
    user_id: int,
    rng: random.Random | None = None,
    reset_chance: float = RESET_CHANCE,
) -> PressResult:
    roll = (rng or random).random()
    before = store.leader(guild_id)

    was_reset = roll < reset_chance
    previous = store.score(guild_id, user_id)
    score = 0 if was_reset else previous + 1
    store.set_score(guild_id, user_id, score)

    after = store.leader(guild_id)
    overtook = None
    if (
        before is not None
        and before.user_id != user_id
        and after is not None
        and after.user_id == user_id
    ):
        overtook = before.user_id
    return PressResult(previous, score, was_reset, overtook)
