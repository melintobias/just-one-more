"""A context for Events that records what they do instead of using Discord."""

import asyncio
from dataclasses import dataclass

from just_one_more.game import Action, Chance, Game


@dataclass
class Offer:
    content: str
    label: str
    emoji: str
    on_click: Action
    expires: float


class FakeContext:
    def __init__(self, game: Game, user_id: int = 10, guild_id: int = 1) -> None:
        self.game = game
        self.guild_id = guild_id
        self.user_id = user_id
        self.mention = f"<@{user_id}>"
        self.pinged: set[int] = set()
        # (content, disappear)
        self.replies: list[tuple[str, bool]] = []
        # (content, target, delete_after)
        self.pings: list[tuple[str, int, float | None]] = []
        self.offers: list[Offer] = []
        self.laters: list[FakeContext] = []

    @property
    def rng(self):
        return self.game.random

    def score(self, user_id=None):
        return self.game.store.score(self.guild_id, self._player(user_id))

    def set_score(self, score, user_id=None):
        self.game.store.set_score(self.guild_id, self._player(user_id), score)

    def ranking(self):
        return self.game.store.ranking(self.guild_id)

    def chance(self, chance: Chance, user_id=None):
        return self.game.chance(self.guild_id, self._player(user_id), chance)

    async def ping(self, content, target=None, delete_after=None):
        target = self._player(target)
        self.pinged.add(target)
        self.pings.append((content, target, delete_after))

    async def reply_privately(self, content, disappear=False):
        self.replies.append((content, disappear))

    async def offer_button(self, content, label, emoji, on_click, expires):
        self.offers.append(Offer(content, label, emoji, on_click, expires))

    def later(self):
        ctx = FakeContext(self.game, self.user_id, self.guild_id)
        self.laters.append(ctx)
        return ctx

    def _player(self, user_id):
        return self.user_id if user_id is None else user_id


def press(game: Game, user_id: int = 10, guild_id: int = 1) -> FakeContext:
    """Presses once with a fresh FakeContext and returns it."""
    ctx = FakeContext(game, user_id, guild_id)
    asyncio.run(game.press(ctx))
    return ctx


def click(game: Game, on_click: Action, user_id: int = 10) -> FakeContext:
    """Clicks an offered button with a fresh FakeContext and returns it."""
    ctx = FakeContext(game, user_id)
    asyncio.run(game.act(ctx, on_click))
    return ctx
