"""The Discord bot: /setup posts the game message, the button plays."""

import asyncio
import logging
import math
import os
import time

import discord
from discord import app_commands
from dotenv import load_dotenv

from just_one_more import leaderboard
from just_one_more.game import RESET_CHANCE, press
from just_one_more.messages import reset_message
from just_one_more.store import Store

log = logging.getLogger(__name__)

PRESS_ID = "just-one-more:press"
# Default minimum seconds between edits of a server's game message.
# Discord allows about 5 message edits per 5 seconds per channel; going
# faster makes discord.py queue the edits instead.
EDIT_INTERVAL = 1.0
RESET_PERCENT = RESET_CHANCE * 100
COLOR = discord.Color.gold()


def build_embeds(store: Store, guild_id: int) -> list[discord.Embed]:
    pages = leaderboard.render(store.ranking(guild_id))
    embeds = [discord.Embed(description=page, color=COLOR) for page in pages]
    embeds[0].title = "🎲 Just one more"
    return embeds


class PressView(discord.ui.View):
    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Just one more",
        emoji="🎲",
        style=discord.ButtonStyle.green,
        custom_id=PRESS_ID,
    )
    async def press_button(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        client = interaction.client
        assert isinstance(client, Bot)
        await client.on_press(interaction)


class Bot(discord.Client):
    def __init__(
        self,
        store: Store,
        edit_interval: float = EDIT_INTERVAL,
        reset_percent: float = RESET_PERCENT,
    ) -> None:
        super().__init__(intents=discord.Intents.default())
        self.store = store
        self.edit_interval = edit_interval
        self.reset_percent = reset_percent
        self.tree = app_commands.CommandTree(self)
        self._pending: dict[int, asyncio.Task] = {}
        self._last_edit: dict[int, float] = {}
        self.tree.add_command(setup_command)

    async def setup_hook(self) -> None:
        self.register_view()
        # Redraw posted game messages so they match the current version,
        # such as removing footers from older releases.
        self.refresh_all()
        # Discord rate-limits command syncing after frequent restarts, so
        # sync in the background instead of holding up the connection.
        self._sync_task = asyncio.create_task(self.sync_commands())

    async def sync_commands(self) -> None:
        try:
            await self.tree.sync()
        except discord.HTTPException:
            log.exception("Could not sync slash commands")

    def refresh_all(self) -> None:
        for guild_id in self.store.game_guilds():
            self.schedule_refresh(guild_id)

    def register_view(self) -> None:
        # The view must be created inside the running event loop, or
        # discord.py silently ignores its button presses. Registering it
        # also keeps game messages posted before a restart working.
        self.view = PressView()
        self.add_view(self.view)

    async def on_press(self, interaction: discord.Interaction) -> None:
        guild_id = interaction.guild_id
        if guild_id is None:
            return
        user = interaction.user
        result = press(
            self.store, guild_id, user.id, reset_chance=self.reset_percent / 100
        )

        if result.was_reset:
            await interaction.response.send_message(reset_message(), ephemeral=True)
        else:
            # Acknowledge the press without a reply; the leaderboard shows it.
            await interaction.response.defer()

        if result.overtook is not None and interaction.channel is not None:
            await interaction.channel.send(
                f"<@{result.overtook}>, {user.mention} just overtook you"
                f" with **{result.score}**! 👑",
                allowed_mentions=discord.AllowedMentions(
                    users=[discord.Object(result.overtook)]
                ),
            )

        self.schedule_refresh(guild_id)

    def embeds(self, guild_id: int) -> list[discord.Embed]:
        return build_embeds(self.store, guild_id)

    def schedule_refresh(self, guild_id: int) -> None:
        """Updates the game message soon, folding rapid presses into one edit."""
        if guild_id not in self._pending:
            self._pending[guild_id] = asyncio.create_task(self._refresh(guild_id))

    async def _refresh(self, guild_id: int) -> None:
        wait = (
            self._last_edit.get(guild_id, 0.0) + self.edit_interval - time.monotonic()
        )
        if wait > 0:
            await asyncio.sleep(wait)
        # Presses from here on schedule a new edit.
        del self._pending[guild_id]
        self._last_edit[guild_id] = time.monotonic()

        game = self.store.game_message(guild_id)
        if game is None:
            return
        message = self.get_partial_messageable(game.channel_id).get_partial_message(
            game.message_id
        )
        try:
            await message.edit(embeds=self.embeds(guild_id), view=self.view)
        except discord.HTTPException:
            log.exception("Could not update the game message in guild %s", guild_id)


@app_commands.command(
    name="setup", description="Post the game message in this channel."
)
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def setup_command(interaction: discord.Interaction) -> None:
    client = interaction.client
    assert isinstance(client, Bot)
    guild_id = interaction.guild_id
    channel = interaction.channel
    assert guild_id is not None and isinstance(channel, discord.abc.Messageable)

    try:
        message = await channel.send(embeds=client.embeds(guild_id), view=client.view)
    except discord.Forbidden:
        await interaction.response.send_message(
            "I can't send messages here. Give me permission to send messages"
            " and embed links in this channel.",
            ephemeral=True,
        )
        return

    client.store.set_game_message(guild_id, message.channel.id, message.id)
    await interaction.response.send_message(
        "Game posted. Scores carry over from any earlier game message.",
        ephemeral=True,
    )


def main() -> None:
    load_dotenv()
    token = os.environ.get("DISCORD_TOKEN")
    if not token:
        raise SystemExit("Set DISCORD_TOKEN in the environment or a .env file.")
    store = Store(os.environ.get("DATABASE_PATH", "just-one-more.sqlite3"))
    edit_interval = env_number(
        "EDIT_INTERVAL", EDIT_INTERVAL, maximum=None, unit="seconds"
    )
    reset_percent = env_number(
        "RESET_PERCENT", RESET_PERCENT, maximum=100, unit="percent"
    )
    Bot(store, edit_interval, reset_percent).run(token)


def env_number(name: str, default: float, maximum: float | None, unit: str) -> float:
    """Reads a finite number from the environment, from 0 up to maximum.

    A missing or empty setting gives the default.
    """
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise SystemExit(f"{name} must be a number of {unit}.") from None
    if (
        not math.isfinite(value)
        or value < 0
        or (maximum is not None and value > maximum)
    ):
        limit = f"between 0 and {maximum:g}" if maximum is not None else "0 or more"
        raise SystemExit(f"{name} must be {limit}.")
    return value
