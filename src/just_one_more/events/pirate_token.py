"""Pirate Token: 1 press in 137 keeps the presser's score safe for a while.

While the Effect lasts, the holder's presses never reset and the dice
can't steal from them. Both start and end are announced in the channel.
"""

from just_one_more.events import dice, reset
from just_one_more.game import Chance, Context, Effect, Event, PressContext


async def found(ctx: PressContext, seconds: float) -> None:
    await ctx.ping(
        f"🏴‍☠️ {ctx.mention} found a Pirate Token! Their points are safe"
        f" for {seconds:g} seconds.",
        delete_after=seconds,
    )


async def ran_out(ctx: Context) -> None:
    await ctx.ping(f"🏴‍☠️ {ctx.mention}'s Pirate Token has run out.")


EFFECT = Effect(
    "pirate_token",
    14.0,
    factors={reset.EVENT: 0.0, dice.STEALABLE: 0.0},
    on_start=found,
    on_end=ran_out,
)
EVENT = Event(Chance("pirate_token", 1 / 137), effect=EFFECT)
