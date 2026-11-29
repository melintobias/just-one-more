"""The contexts Events run with, backed by Discord.

They follow Discord's reply rules for the Events: a click can be
answered once, so the first private reply answers it and later ones are
follow-ups, and a click nothing replied to is acknowledged silently.
"""

from __future__ import annotations

import logging
import random
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

import discord

from just_one_more.game import Action, Chance
from just_one_more.store import Player

if TYPE_CHECKING:
    from just_one_more.bot import Bot

log = logging.getLogger(__name__)


class ChannelContext:
    """Changes scores and pings in one channel, for one player."""

    def __init__(
        self,
        bot: Bot,
        guild_id: int,
        channel: discord.abc.Messageable | None,
        user: discord.abc.User,
    ) -> None:
        self.bot = bot
        self.guild_id = guild_id
        self.channel = channel
        self.user = user
        self.user_id = user.id
        self.mention = user.mention
        self.pinged: set[int] = set()

    @property
    def rng(self) -> random.Random:
        return self.bot.game.random

    def score(self, user_id: int | None = None) -> int:
        return self.bot.store.score(self.guild_id, self._player(user_id))

    def set_score(self, score: int, user_id: int | None = None) -> None:
        self.bot.store.set_score(self.guild_id, self._player(user_id), score)
        self.bot.schedule_refresh(self.guild_id)

    def ranking(self) -> list[Player]:
        return self.bot.store.ranking(self.guild_id)

    def chance(self, chance: Chance, user_id: int | None = None) -> float:
        return self.bot.game.chance(self.guild_id, self._player(user_id), chance)

    async def ping(
        self,
        content: str,
        target: int | None = None,
        delete_after: float | None = None,
    ) -> None:
        target = self._player(target)
        if await self.bot.ping(
            self.channel, self.guild_id, target, content, delete_after
        ):
            self.pinged.add(target)

    def _player(self, user_id: int | None) -> int:
        return self.user_id if user_id is None else user_id


class InteractionContext(ChannelContext):
    """Handles one press or button click.

    replaces_message: the click came from a button, so the first reply
    replaces the message the button is on.
    """

    def __init__(
        self,
        bot: Bot,
        interaction: discord.Interaction,
        replaces_message: bool = False,
    ) -> None:
        assert interaction.guild_id is not None
        super().__init__(
            bot, interaction.guild_id, interaction.channel, interaction.user
        )
        self.interaction = interaction
        self.replaces_message = replaces_message
        self.replied = False

    async def reply_privately(self, content: str, disappear: bool = False) -> None:
        lifetime = self.bot.reset_message_lifetime_seconds
        if not self.replied:
            self.replied = True
            if self.replaces_message:
                await self.interaction.response.edit_message(content=content, view=None)
                if disappear:
                    message = await self.interaction.original_response()
                    await message.delete(delay=lifetime)
            elif disappear:
                await self.interaction.response.send_message(
                    content, ephemeral=True, delete_after=lifetime
                )
            else:
                await self.interaction.response.send_message(content, ephemeral=True)
            return
        sent = await self.interaction.followup.send(content, ephemeral=True, wait=True)
        if disappear:
            # Follow-ups can't delete themselves.
            await sent.delete(delay=lifetime)

    async def offer_button(
        self,
        content: str,
        label: str,
        emoji: str,
        on_click: Action,
        expires: float,
    ) -> None:
        view = ButtonOffer(self.bot, label, emoji, on_click, expires)
        if not self.replied:
            self.replied = True
            view.remove_offer = self.interaction.delete_original_response
            if self.replaces_message:
                await self.interaction.response.edit_message(content=content, view=view)
            else:
                await self.interaction.response.send_message(
                    content, view=view, ephemeral=True
                )
            return
        sent = await self.interaction.followup.send(
            content, view=view, ephemeral=True, wait=True
        )
        view.remove_offer = sent.delete

    async def ping(
        self,
        content: str,
        target: int | None = None,
        delete_after: float | None = None,
    ) -> None:
        # A ping can be slow when the channel is rate-limited, and the
        # click must be answered within 3 seconds, so answer it first.
        # Private replies after this become follow-ups.
        if not self.replied:
            self.replied = True
            await self.interaction.response.defer()
        await super().ping(content, target, delete_after)

    def later(self) -> ChannelContext:
        return ChannelContext(self.bot, self.guild_id, self.channel, self.user)

    async def finish(self) -> None:
        """Acknowledges the click if nothing replied to it."""
        if not self.replied:
            await self.interaction.response.defer()


class ButtonOffer(discord.ui.View):
    """A private button that works once, until it expires."""

    def __init__(
        self,
        bot: Bot,
        label: str,
        emoji: str,
        on_click: Action,
        timeout: float,
    ) -> None:
        super().__init__(timeout=timeout)
        self.bot = bot
        self.on_click = on_click
        # Removes the private message that shows the offer.
        self.remove_offer: Callable[[], Awaitable[object]] | None = None
        button: discord.ui.Button = discord.ui.Button(
            label=label, emoji=emoji, style=discord.ButtonStyle.red
        )
        button.callback = self.clicked
        self.add_item(button)

    async def clicked(self, interaction: discord.Interaction) -> None:
        if self.is_finished():
            return
        # Stop before any await, so a double click only counts once.
        self.stop()
        await self.bot.on_click(interaction, self.on_click)

    async def on_timeout(self) -> None:
        if self.remove_offer is None:
            return
        try:
            await self.remove_offer()
        except discord.HTTPException:
            log.debug("Could not remove an expired offer")
