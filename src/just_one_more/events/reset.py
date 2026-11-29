"""Reset: 1% of presses set the presser's score to 0.

The presser gets a cryptic private message that never says outright
that the score went to 0.
"""

import logging

from just_one_more.game import Chance, Event, PressContext

log = logging.getLogger(__name__)

RESET_MESSAGES = [
    "hmm.. that's weird",
    "no one said this was going to be easy",
    "database corrupted",
    "did you hear that?",
    "something slipped",
    "oops",
    "shit, my bad",
    "that wasn't supposed to happen",
    "the dice had other plans",
    "just one more, they said",
    "where did it all go?",
    "have you tried turning it off and on again?",
    "a cosmic ray flipped a bit",
    "it's not a bug. it's a feature",
    "the numbers got tired",
    "you blinked",
    "gravity happens",
    "back to where it all began",
    "we don't talk about what just happened",
    "i forgot",
    "i forgor",
]


async def run(ctx: PressContext) -> None:
    message = ctx.rng.choice(RESET_MESSAGES)
    log.debug(
        "Guild %s: %s reset from %d to 0, told %r",
        ctx.guild_id,
        ctx.user_id,
        ctx.score(),
        message,
    )
    ctx.set_score(0)
    await ctx.reply_privately(message, disappear=True)


EVENT = Event(Chance("reset", 0.01), run)
