"""Dice: 2% of presses privately offer the presser a dice roll.

The die (1 to 6) picks a place on the leaderboard, and the roller takes
that player's whole score; theirs goes to 0. Nothing happens on the
roller's own place, an empty one or one with 0 points, or if the player
there can't be stolen from right now (their stealable Chance, normally
certain).
"""

import logging

from just_one_more.game import Chance, Event, PressContext

log = logging.getLogger(__name__)

SIDES = 6
# Seconds an offer stays open. The button only works while the bot
# runs, so offers made before a restart stop working.
OFFER_SECONDS = 60.0
OFFER = "🎲 the dice found you"
# The Chance that a roll takes the score it lands on. Effects can
# lower it.
STEALABLE = Chance("stealable", 1.0, setting=False)


async def steal(ctx: PressContext) -> None:
    roll = ctx.rng.randint(1, SIDES)
    ranking = ctx.ranking()
    if (
        roll > len(ranking)
        or ranking[roll - 1].user_id == ctx.user_id
        or ranking[roll - 1].score == 0
    ):
        log.debug(
            "Guild %s: %s rolled %d, nobody to steal from",
            ctx.guild_id,
            ctx.user_id,
            roll,
        )
        await ctx.reply_privately(f"🎲 You rolled a {roll}. Nothing to steal there.")
        return
    victim = ranking[roll - 1]
    if not ctx.rng.random() < ctx.chance(STEALABLE, victim.user_id):
        log.debug(
            "Guild %s: %s rolled %d, %s can't be stolen from",
            ctx.guild_id,
            ctx.user_id,
            roll,
            victim.user_id,
        )
        await ctx.reply_privately(
            f"🎲 You rolled a {roll}, but <@{victim.user_id}>'s points are safe"
            " right now. Nothing stolen."
        )
        return
    score = ctx.score() + victim.score
    ctx.set_score(0, victim.user_id)
    ctx.set_score(score)
    log.debug(
        "Guild %s: %s rolled %d, stole %d from %s, now %d",
        ctx.guild_id,
        ctx.user_id,
        roll,
        victim.score,
        victim.user_id,
        score,
    )
    await ctx.reply_privately(
        f"🎲 You rolled a {roll} and stole {victim.score} from <@{victim.user_id}>."
    )
    await ctx.ping(
        f"🎲 {ctx.mention} rolled a {roll} and stole {victim.score}"
        f" from <@{victim.user_id}>",
        victim.user_id,
    )


async def run(ctx: PressContext) -> None:
    log.debug("Guild %s: %s offered the dice", ctx.guild_id, ctx.user_id)
    await ctx.offer_button(OFFER, "Roll the dice", "🎲", steal, OFFER_SECONDS)


EVENT = Event(Chance("dice", 0.02), run)
