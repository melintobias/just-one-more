"""Plus One: a press adds 1 to the presser's score.

It comes first and happens on every press by default.
"""

from just_one_more.game import Chance, Event, PressContext


async def run(ctx: PressContext) -> None:
    ctx.set_score(ctx.score() + 1)


EVENT = Event(Chance("plus_one", 1.0), run)
