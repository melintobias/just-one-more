"""The game's engine: Events, Effects and how a press runs them.

An Event is a Chance and a function. On each press every Event rolls its
own Chance, in order, and the function of each one that comes up runs
with a context it can use to change scores and send messages. An Event
can also start an Effect, which lasts a while and multiplies Chances.

The Events themselves live in just_one_more.events. This module only
knows how to roll and run them, so it has no game rules of its own.
"""

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Protocol

from just_one_more.store import Player, Store

log = logging.getLogger(__name__)

# Who holds an Effect: the player whose press started it, or their
# whole server.
PLAYER = "player"
SERVER = "server"


@dataclass(frozen=True, eq=False)
class Chance:
    """A probability that Effects can multiply.

    Every Event has one. A setting named <NAME>_CHANCE_PERCENT changes
    it, unless setting is False.
    """

    name: str
    default: float
    setting: bool = True

    @property
    def setting_name(self) -> str:
        return f"{self.name.upper()}_CHANCE_PERCENT"


class Context(Protocol):
    """What an Effect's end hook can do: it runs after the press is long
    gone, so it can only change scores and ping in the channel."""

    guild_id: int
    # The presser, or the holder of the Effect that ended.
    user_id: int
    mention: str
    # Players pinged so far, so the overtake ping can skip them.
    pinged: set[int]

    @property
    def rng(self) -> random.Random: ...

    def score(self, user_id: int | None = None) -> int: ...

    def set_score(self, score: int, user_id: int | None = None) -> None: ...

    def ranking(self) -> list[Player]: ...

    def chance(self, chance: Chance, user_id: int | None = None) -> float:
        """chance as it is right now for that player (the presser by
        default), with their Effects applied."""
        ...

    async def ping(
        self,
        content: str,
        target: int | None = None,
        delete_after: float | None = None,
    ) -> None:
        """Pings target (the presser by default) in the channel. The
        message is deleted after delete_after seconds, by default the
        ping lifetime setting."""
        ...


Action = Callable[["PressContext"], Awaitable[None]]


class PressContext(Context, Protocol):
    """What an Event can do while a press or a button click is handled."""

    async def reply_privately(self, content: str, disappear: bool = False) -> None:
        """Sends content only to the presser. If disappear, it is deleted
        after the private message lifetime setting.

        The first reply answers the click and later ones are follow-ups;
        on a button click the first reply replaces the button's message.
        """
        ...

    async def offer_button(
        self,
        content: str,
        label: str,
        emoji: str,
        on_click: Action,
        expires: float,
    ) -> None:
        """Privately offers the presser a button that works once, until
        it expires. Clicking it runs on_click with a context for the
        click."""
        ...

    def later(self) -> Context:
        """A context for the same server, channel and presser that keeps
        working after the press is over."""
        ...


def _no_factors() -> Mapping["Chance | Event", float]:
    return MappingProxyType({})


@dataclass(frozen=True, eq=False)
class Effect:
    """Something an Event starts that lasts for a while.

    While it lasts it multiplies its holder's Chances by factors, keyed
    by Chance or by Event (meaning that Event's Chance). Getting it again
    starts its time over and runs on_start again. A setting named
    <NAME>_SECONDS changes how long it lasts.
    """

    name: str
    seconds: float
    factors: Mapping["Chance | Event", float] = field(default_factory=_no_factors)
    held_by: str = PLAYER
    on_start: Callable[[PressContext, float], Awaitable[None]] | None = None
    on_end: Callable[[Context], Awaitable[None]] | None = None

    @property
    def setting_name(self) -> str:
        return f"{self.name.upper()}_SECONDS"

    def factor(self, chance: Chance) -> float:
        for key, factor in self.factors.items():
            if key is chance or (isinstance(key, Event) and key.chance is chance):
                return factor
        return 1.0


@dataclass(frozen=True, eq=False)
class Event:
    """Something that can happen on a press: a Chance, and run, which
    runs when the Chance comes up. It can also start an Effect."""

    chance: Chance
    run: Action | None = None
    effect: Effect | None = None

    @property
    def name(self) -> str:
        return self.chance.name


def _event_names(events: Iterable[Event]) -> str:
    return ", ".join(event.name for event in events) or "nothing"


class Game:
    """Rolls and runs Events for every server, and keeps their Effects.

    chances and durations override the Chances' and Effects' defaults.
    Effects are only kept in memory, so they end when the bot stops.
    clock gives the time in seconds; only differences matter.
    """

    def __init__(
        self,
        store: Store,
        events: Iterable[Event],
        chances: Mapping[Chance, float] | None = None,
        durations: Mapping[Effect, float] | None = None,
        rng: random.Random | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.store = store
        self.events = tuple(events)
        self.chances = dict(chances or {})
        self.durations = dict(durations or {})
        self.rng = rng
        self.clock = clock
        # (guild, holding player or None for the server, effect) -> when
        # it ends.
        self._active: dict[tuple[int, int | None, Effect], float] = {}
        # The same keys -> the task that runs the Effect's on_end.
        self._endings: dict[tuple[int, int | None, Effect], asyncio.Task] = {}

    @property
    def random(self) -> random.Random:
        return self.rng or random  # type: ignore[return-value]

    def seconds(self, effect: Effect) -> float:
        return self.durations.get(effect, effect.seconds)

    def setting(self, chance: Chance) -> float:
        """chance as set, before any Effect."""
        return self.chances.get(chance, chance.default)

    def chance(self, guild_id: int, user_id: int, chance: Chance) -> float:
        """chance for this player now: its setting, multiplied by every
        factor for it of the Effects held by the player or their server."""
        now = self.clock()
        value = self.setting(chance)
        for key, ends in list(self._active.items()):
            if ends <= now:
                del self._active[key]
                continue
            active_guild, holder, effect = key
            if active_guild == guild_id and holder in (user_id, None):
                value *= effect.factor(chance)
        return value

    def holds(self, guild_id: int, user_id: int | None, effect: Effect) -> bool:
        """Whether that player (or the server, for None) holds effect now."""
        ends = self._active.get((guild_id, user_id, effect))
        return ends is not None and ends > self.clock()

    def roll(self, guild_id: int, user_id: int) -> tuple[Event, ...]:
        """The Events that come up on a press, in order.

        Every Chance is fixed before any roll, and each Event takes one
        roll, even one that can't come up.
        """
        chances = [
            self.chance(guild_id, user_id, event.chance) for event in self.events
        ]
        rng = self.random
        return tuple(
            event
            for event, chance in zip(self.events, chances)
            if rng.random() < chance
        )

    async def press(self, ctx: PressContext) -> tuple[Event, ...]:
        """Rolls the Events for a press and runs the ones that came up."""
        previous = ctx.score()
        happened = self.roll(ctx.guild_id, ctx.user_id)

        async def run(ctx: PressContext) -> None:
            for event in happened:
                if event.run is not None:
                    await event.run(ctx)
                if event.effect is not None:
                    await self.start(ctx, event.effect)

        await self.act(ctx, run)
        log.debug(
            "Guild %s: %s pressed, %d -> %d, %s",
            ctx.guild_id,
            ctx.user_id,
            previous,
            ctx.score(),
            _event_names(happened),
        )
        return happened

    async def act(self, ctx: PressContext, action: Action) -> None:
        """Runs action, then pings the leader it took first place from,
        unless action already pinged them."""
        before = self.store.leader(ctx.guild_id)
        await action(ctx)
        after = self.store.leader(ctx.guild_id)
        if (
            before is None
            or after is None
            or before.user_id == ctx.user_id
            or after.user_id != ctx.user_id
            or before.user_id in ctx.pinged
        ):
            return
        log.debug(
            "Guild %s: %s overtook %s with %d",
            ctx.guild_id,
            ctx.user_id,
            before.user_id,
            after.score,
        )
        await ctx.ping(f"{ctx.mention} beat <@{before.user_id}>", before.user_id)

    async def start(self, ctx: PressContext, effect: Effect) -> None:
        """Starts effect for the presser (or their server), or starts its
        time over if it is already running. An Effect set to last 0
        seconds doesn't start at all."""
        holder = ctx.user_id if effect.held_by == PLAYER else None
        key = (ctx.guild_id, holder, effect)
        seconds = self.seconds(effect)
        if seconds <= 0:
            return
        self._active[key] = self.clock() + seconds
        log.debug(
            "Guild %s: %s started %s for %ss",
            ctx.guild_id,
            ctx.user_id,
            effect.name,
            seconds,
        )
        earlier = self._endings.pop(key, None)
        if earlier is not None:
            earlier.cancel()
        ending = None
        if effect.on_end is not None:
            ending = self._endings[key] = asyncio.create_task(
                self._end(key, effect, seconds, ctx.later())
            )
        if effect.on_start is None:
            return
        try:
            await effect.on_start(ctx, seconds)
        except BaseException:
            # Don't announce the end of an Effect whose start failed.
            if ending is not None:
                ending.cancel()
                del self._endings[key]
            raise

    async def _end(
        self,
        key: tuple[int, int | None, Effect],
        effect: Effect,
        seconds: float,
        ctx: Context,
    ) -> None:
        await asyncio.sleep(seconds)
        del self._endings[key]
        log.debug("Guild %s: %s's %s ran out", ctx.guild_id, ctx.user_id, effect.name)
        assert effect.on_end is not None
        await effect.on_end(ctx)
