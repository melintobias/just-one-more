"""The Discord bot: /setup posts the game message, the button plays."""

import asyncio
import logging
import math
import os
import time
from collections.abc import Awaitable, Callable

import discord
from discord import app_commands
from dotenv import load_dotenv

from just_one_more import leaderboard
from just_one_more.game import (
    DICE,
    DICE_CHANCE,
    PIRATE,
    PIRATE_CHANCE,
    PIRATE_TOKEN_SECONDS,
    RESET,
    RESET_CHANCE,
    Event,
    Game,
    default_events,
)
from just_one_more.logfile import open_log_file
from just_one_more.messages import reset_message
from just_one_more.store import GameMessage, Store

log = logging.getLogger(__name__)

PRESS_ID = "just-one-more:press"
# Default minimum seconds between edits of a server's game message.
# Discord allows about 5 message edits per 5 seconds per channel; going
# faster makes discord.py queue the edits instead.
LEADERBOARD_UPDATE_SECONDS = 1.0
RESET_CHANCE_PERCENT = RESET_CHANCE * 100
DICE_CHANCE_PERCENT = DICE_CHANCE * 100
# Seconds a dice offer stays open. The button only works while the bot
# runs, so offers made before a restart stop working.
DICE_OFFER_SECONDS = 60.0
DICE_OFFER = "🎲 the dice found you"
PIRATE_CHANCE_PERCENT = PIRATE_CHANCE * 100
# Defaults for the optional LOG_FILE.
LOG_FILE_MAX_MEGABYTES = 10.0
LOG_FILE_BACKUP_COUNT = 5.0
# Each rotation renames every backup, so keep the count sensible.
MAX_LOG_FILE_BACKUP_COUNT = 1000
# Default seconds before a private reset message disappears.
RESET_MESSAGE_LIFETIME_SECONDS = 5.0
# Default seconds before an overtake ping is deleted. The ping
# notification is still delivered; only the message goes away.
OVERTAKE_MESSAGE_LIFETIME_SECONDS = 5.0
# Default seconds before a member's message in the game channel is
# deleted, so the channel only holds the game.
USER_MESSAGE_LIFETIME_SECONDS = 5.0
COLOR = discord.Color.gold()
# Discord error code for "Maximum number of edits to messages older than
# 1 hour reached". The game message is then reposted instead of edited.
OLD_MESSAGE_EDIT_LIMIT = 30046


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


class DiceView(discord.ui.View):
    """The private Roll button. It can be pressed once."""

    def __init__(self, timeout: float = DICE_OFFER_SECONDS) -> None:
        super().__init__(timeout=timeout)
        # Removes the private message that shows the offer.
        self.remove_offer: Callable[[], Awaitable[object]] | None = None

    @discord.ui.button(label="Roll the dice", emoji="🎲", style=discord.ButtonStyle.red)
    async def roll_button(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        if self.is_finished():
            return
        # Stop before any await, so a double click rolls once.
        self.stop()
        client = interaction.client
        assert isinstance(client, Bot)
        await client.on_roll(interaction)

    async def on_timeout(self) -> None:
        if self.remove_offer is None:
            return
        try:
            await self.remove_offer()
        except discord.HTTPException:
            log.debug("Could not remove an expired dice offer")


class Bot(discord.Client):
    def __init__(
        self,
        store: Store,
        leaderboard_update_seconds: float = LEADERBOARD_UPDATE_SECONDS,
        reset_chance_percent: float = RESET_CHANCE_PERCENT,
        reset_message_lifetime_seconds: float = RESET_MESSAGE_LIFETIME_SECONDS,
        overtake_message_lifetime_seconds: float = OVERTAKE_MESSAGE_LIFETIME_SECONDS,
        user_message_lifetime_seconds: float = USER_MESSAGE_LIFETIME_SECONDS,
        dice_chance_percent: float = DICE_CHANCE_PERCENT,
        pirate_chance_percent: float = PIRATE_CHANCE_PERCENT,
        pirate_token_seconds: float = PIRATE_TOKEN_SECONDS,
    ) -> None:
        # discord.py treats intents=None as the defaults too, so mutmut's
        # None mutant here can't change behavior.
        super().__init__(intents=discord.Intents.default())  # pragma: no mutate
        self.store = store
        self.game = Game(
            store,
            default_events(
                reset_chance=reset_chance_percent / 100,
                dice_chance=dice_chance_percent / 100,
                pirate_chance=pirate_chance_percent / 100,
                pirate_token_seconds=pirate_token_seconds,
            ),
        )
        self.leaderboard_update_seconds = leaderboard_update_seconds
        self.reset_message_lifetime_seconds = reset_message_lifetime_seconds
        self.overtake_message_lifetime_seconds = overtake_message_lifetime_seconds
        self.user_message_lifetime_seconds = user_message_lifetime_seconds
        # (guild, user, event name) -> the task that announces the end of
        # that player's Active Event.
        self._endings: dict[tuple[int, int, str], asyncio.Task] = {}
        self.tree = app_commands.CommandTree(self)
        self._pending: dict[int, asyncio.Task] = {}
        self._last_edit: dict[int, float] = {}
        self.tree.add_command(setup_command)

    async def setup_hook(self) -> None:
        log.info(
            "Starting: edit interval %ss, %s",
            self.leaderboard_update_seconds,
            ", ".join(
                f"{event.name} chance {event.chance * 100:g}%"
                for event in self.game.events
            ),
        )
        self.register_view()
        # Redraw posted game messages so they match the current version,
        # such as removing footers from older releases.
        self.refresh_all()
        # Discord rate-limits command syncing after frequent restarts, so
        # sync in the background instead of holding up the connection.
        self._sync_task = asyncio.create_task(self.sync_commands())

    async def sync_commands(self) -> None:
        log.debug("Syncing slash commands")
        try:
            commands = await self.tree.sync()
        except discord.HTTPException:
            log.exception("Could not sync slash commands")
            return
        log.info("Synced slash commands: %s", ", ".join(c.name for c in commands))

    async def on_ready(self) -> None:
        log.info("Connected as %s to %d servers", self.user, len(self.guilds))

    async def on_message(self, message: discord.Message) -> None:
        """Deletes members' messages in the game channel after a while."""
        guild = message.guild
        # The bot's own messages are the game, overtake and dice pings, which
        # manage their own lifetimes.
        if guild is None or message.author == self.user:
            return
        game = self.store.game_message(guild.id)
        if game is None or message.channel.id != game.channel_id:
            return
        log.debug(
            "Guild %s: deleting message %s by %s (%s) in %ss",
            guild.id,
            message.id,
            message.author,
            message.author.id,
            self.user_message_lifetime_seconds,
        )
        await asyncio.sleep(self.user_message_lifetime_seconds)
        try:
            await message.delete()
        except discord.NotFound:
            log.debug("Guild %s: message %s was already deleted", guild.id, message.id)
        except discord.HTTPException:
            log.exception(
                "Guild %s: could not delete message %s in channel %s",
                guild.id,
                message.id,
                message.channel.id,
            )

    def refresh_all(self) -> None:
        guilds = self.store.game_guilds()
        log.debug("Redrawing %d game messages", len(guilds))
        for guild_id in guilds:
            self.schedule_refresh(guild_id)

    def register_view(self) -> None:
        # The view must be created inside the running event loop, or
        # discord.py silently ignores its button presses. Registering it
        # also keeps game messages posted before a restart working.
        self.view = PressView()
        self.add_view(self.view)
        log.debug("Registered the press button")

    async def on_press(self, interaction: discord.Interaction) -> None:
        guild_id = interaction.guild_id
        user = interaction.user
        if guild_id is None:
            log.debug("Ignored a press outside a server by %s (%s)", user, user.id)
            return
        result = self.game.press(guild_id, user.id)
        log.debug(
            "Guild %s: %s (%s) pressed, %d -> %d",
            guild_id,
            user,
            user.id,
            result.previous,
            result.score,
        )

        # The first private message answers the press; any later ones
        # are follow-ups.
        # None would do too, since it is only checked for truth.
        replied = False  # pragma: no mutate
        for event in result.events:
            if event.name == RESET:
                await self.send_reset_message(interaction, result.previous, replied)
                replied = True
            elif event.name == DICE:
                await self.offer_dice(interaction, replied)
                replied = True
        if not replied:
            # Acknowledge the press without a reply; the leaderboard shows it.
            await interaction.response.defer()
        for event in result.events:
            if event.name == PIRATE:
                await self.give_pirate_token(interaction, event)

        if result.overtook is not None:
            log.debug(
                "Guild %s: %s (%s) overtook %s with %d",
                guild_id,
                user,
                user.id,
                result.overtook,
                result.score,
            )
            await self.ping_overtaken(interaction, result.overtook)

        self.schedule_refresh(guild_id)

    async def send_reset_message(
        self, interaction: discord.Interaction, previous: int, replied: bool
    ) -> None:
        """Tells the presser, cryptically and privately, that they reset."""
        message = reset_message()
        log.debug(
            "Guild %s: %s (%s) reset from %d to 0, told %r",
            interaction.guild_id,
            interaction.user,
            interaction.user.id,
            previous,
            message,
        )
        if replied:
            # Follow-ups can't delete themselves, so delete it here.
            sent = await interaction.followup.send(message, ephemeral=True, wait=True)
            await sent.delete(delay=self.reset_message_lifetime_seconds)
            return
        await interaction.response.send_message(
            message,
            ephemeral=True,
            delete_after=self.reset_message_lifetime_seconds,
        )

    async def offer_dice(self, interaction: discord.Interaction, replied: bool) -> None:
        """Shows the presser a private Roll button."""
        log.debug(
            "Guild %s: %s (%s) offered the dice",
            interaction.guild_id,
            interaction.user,
            interaction.user.id,
        )
        view = DiceView()
        if replied:
            sent = await interaction.followup.send(
                DICE_OFFER, view=view, ephemeral=True, wait=True
            )
            view.remove_offer = sent.delete
            return
        view.remove_offer = interaction.delete_original_response
        await interaction.response.send_message(DICE_OFFER, view=view, ephemeral=True)

    async def on_roll(self, interaction: discord.Interaction) -> None:
        guild_id = interaction.guild_id
        user = interaction.user
        assert guild_id is not None
        result = self.game.steal(guild_id, user.id)
        if result.shielded is not None:
            log.debug(
                "Guild %s: %s (%s) rolled %d, %s holds a Pirate Token",
                guild_id,
                user,
                user.id,
                result.roll,
                result.shielded,
            )
            await interaction.response.edit_message(
                content=(
                    f"🎲 You rolled a {result.roll}, but <@{result.shielded}>"
                    " holds a Pirate Token. Nothing stolen."
                ),
                view=None,
            )
            return
        if result.victim is None:
            log.debug(
                "Guild %s: %s (%s) rolled %d, nobody to steal from",
                guild_id,
                user,
                user.id,
                result.roll,
            )
            await interaction.response.edit_message(
                content=f"🎲 You rolled a {result.roll}. Nothing to steal there.",
                view=None,
            )
            return
        log.debug(
            "Guild %s: %s (%s) rolled %d, stole %d from %s, now %d",
            guild_id,
            user,
            user.id,
            result.roll,
            result.amount,
            result.victim,
            result.score,
        )
        await interaction.response.edit_message(
            content=(
                f"🎲 You rolled a {result.roll} and stole {result.amount}"
                f" from <@{result.victim}>."
            ),
            view=None,
        )
        await self.ping(
            interaction,
            result.victim,
            f"🎲 {user.mention} rolled a {result.roll} and stole"
            f" {result.amount} from <@{result.victim}>",
        )
        if result.overtook is not None and result.overtook != result.victim:
            await self.ping_overtaken(interaction, result.overtook)
        self.schedule_refresh(guild_id)

    async def ping_overtaken(
        self, interaction: discord.Interaction, overtaken: int
    ) -> None:
        await self.ping(
            interaction, overtaken, f"{interaction.user.mention} beat <@{overtaken}>"
        )

    async def give_pirate_token(
        self, interaction: discord.Interaction, event: Event
    ) -> None:
        """Announces the token in the channel, and later its end.

        Getting another one starts its time over, so the earlier end
        announcement is cancelled.
        """
        guild_id = interaction.guild_id
        assert guild_id is not None
        user = interaction.user
        log.debug(
            "Guild %s: %s (%s) got a Pirate Token for %ss",
            guild_id,
            user,
            user.id,
            event.lasts,
        )
        key = (guild_id, user.id, event.name)
        earlier = self._endings.pop(key, None)
        if earlier is not None:
            earlier.cancel()
        self._endings[key] = asyncio.create_task(
            self._end_pirate_token(interaction, event)
        )
        await self.ping(
            interaction,
            user.id,
            f"🏴‍☠️ {user.mention} found a Pirate Token! Their points are safe"
            f" for {event.lasts:g} seconds.",
            delete_after=event.lasts,
        )

    async def _end_pirate_token(
        self, interaction: discord.Interaction, event: Event
    ) -> None:
        await asyncio.sleep(event.lasts)
        user = interaction.user
        del self._endings[(interaction.guild_id, user.id, event.name)]
        log.debug(
            "Guild %s: %s (%s) Pirate Token ran out",
            interaction.guild_id,
            user,
            user.id,
        )
        await self.ping(
            interaction,
            user.id,
            f"🏴‍☠️ {user.mention}'s Pirate Token has run out.",
        )

    async def ping(
        self,
        interaction: discord.Interaction,
        target: int,
        content: str,
        delete_after: float | None = None,
    ) -> None:
        """Pings target in the channel, then deletes the message.

        It is deleted after delete_after seconds, by default the overtake
        message lifetime.
        """
        if delete_after is None:
            delete_after = self.overtake_message_lifetime_seconds
        channel = interaction.channel
        if channel is None:
            log.debug(
                "Guild %s: no channel to ping %s in", interaction.guild_id, target
            )
            return
        try:
            await channel.send(
                content,
                allowed_mentions=discord.AllowedMentions(
                    users=[discord.Object(target)]
                ),
                # Public so the old leader is pinged (a private message
                # only reaches the presser), then deleted to keep the
                # channel clean.
                delete_after=delete_after,
            )
        except discord.HTTPException:
            log.exception(
                "Guild %s: could not ping %s in channel %s",
                interaction.guild_id,
                target,
                channel.id,
            )
            return
        log.debug(
            "Guild %s: pinged %s in channel %s, deleting in %ss",
            interaction.guild_id,
            target,
            channel.id,
            delete_after,
        )

    def embeds(self, guild_id: int) -> list[discord.Embed]:
        return build_embeds(self.store, guild_id)

    def schedule_refresh(self, guild_id: int) -> None:
        """Updates the game message soon, folding rapid presses into one edit."""
        if guild_id in self._pending:
            log.debug("Guild %s: leaderboard update already pending", guild_id)
            return
        log.debug("Guild %s: leaderboard update scheduled", guild_id)
        self._pending[guild_id] = asyncio.create_task(self._refresh(guild_id))

    async def _refresh(self, guild_id: int) -> None:
        last_edit = self._last_edit.get(guild_id)
        if last_edit is not None:
            next_edit = last_edit + self.leaderboard_update_seconds
            wait = max(0.0, next_edit - time.monotonic())
            if wait:
                log.debug("Guild %s: waiting %.2fs before updating", guild_id, wait)
                await asyncio.sleep(wait)
        # Presses from here on schedule a new edit.
        del self._pending[guild_id]
        self._last_edit[guild_id] = time.monotonic()

        game = self.store.game_message(guild_id)
        if game is None:
            log.debug("Guild %s: no game message to update", guild_id)
            return
        message = self.get_partial_messageable(game.channel_id).get_partial_message(
            game.message_id
        )
        try:
            await message.edit(embeds=self.embeds(guild_id), view=self.view)
        except discord.HTTPException as error:
            if error.code == OLD_MESSAGE_EDIT_LIMIT:
                await self._repost(guild_id, game)
                return
            log.exception("Could not update the game message in guild %s", guild_id)
            return
        log.debug(
            "Guild %s: updated game message %s in channel %s",
            guild_id,
            game.message_id,
            game.channel_id,
        )

    async def _repost(self, guild_id: int, game: GameMessage) -> None:
        """Replaces a game message that Discord no longer lets the bot edit."""
        channel = self.get_partial_messageable(game.channel_id)
        try:
            message = await channel.send(embeds=self.embeds(guild_id), view=self.view)
        except discord.HTTPException:
            log.exception("Could not repost the game message in guild %s", guild_id)
            return
        self.store.set_game_message(guild_id, game.channel_id, message.id)
        log.info(
            "Guild %s: edit limit reached, reposted game message %s as %s"
            " in channel %s",
            guild_id,
            game.message_id,
            message.id,
            game.channel_id,
        )
        try:
            await channel.get_partial_message(game.message_id).delete()
        except discord.NotFound:
            pass
        except discord.HTTPException:
            log.exception(
                "Guild %s: could not delete old game message %s",
                guild_id,
                game.message_id,
            )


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
        log.warning(
            "Guild %s: /setup by %s (%s) failed, no permission in channel %s",
            guild_id,
            interaction.user,
            interaction.user.id,
            channel.id,
        )
        await interaction.response.send_message(
            "I can't send messages here. Give me permission to send messages"
            " and embed links in this channel.",
            ephemeral=True,
        )
        return

    client.store.set_game_message(guild_id, message.channel.id, message.id)
    log.info(
        "Guild %s: %s (%s) posted game message %s in channel %s",
        guild_id,
        interaction.user,
        interaction.user.id,
        message.id,
        message.channel.id,
    )
    await interaction.response.send_message(
        "Game posted. Scores carry over from any earlier game message.",
        ephemeral=True,
    )


# Old setting names, so a stale .env fails loudly instead of being ignored.
RENAMED_SETTINGS = {
    "DISCORD_TOKEN": "DISCORD_BOT_TOKEN",
    "DATABASE_PATH": "DATABASE_FILE",
    "EDIT_INTERVAL": "LEADERBOARD_UPDATE_SECONDS",
    "RESET_PERCENT": "RESET_CHANCE_PERCENT",
    "RESET_MESSAGE_SECONDS": "RESET_MESSAGE_LIFETIME_SECONDS",
}


def check_renamed_settings() -> None:
    old = [name for name in RENAMED_SETTINGS if name in os.environ]
    if old:
        renames = ", ".join(f"{name} -> {RENAMED_SETTINGS[name]}" for name in old)
        raise SystemExit(f"Rename these settings: {renames}")


def main() -> None:
    load_dotenv()
    check_renamed_settings()
    token = os.environ.get("DISCORD_BOT_TOKEN")
    if not token:
        raise SystemExit("Set DISCORD_BOT_TOKEN in the environment or a .env file.")
    leaderboard_update_seconds = env_number(
        "LEADERBOARD_UPDATE_SECONDS",
        LEADERBOARD_UPDATE_SECONDS,
        maximum=None,
        unit="seconds",
    )
    reset_chance_percent = env_number(
        "RESET_CHANCE_PERCENT", RESET_CHANCE_PERCENT, maximum=100, unit="percent"
    )
    dice_chance_percent = env_number(
        "DICE_CHANCE_PERCENT", DICE_CHANCE_PERCENT, maximum=100, unit="percent"
    )
    reset_message_lifetime_seconds = env_number(
        "RESET_MESSAGE_LIFETIME_SECONDS",
        RESET_MESSAGE_LIFETIME_SECONDS,
        maximum=None,
        unit="seconds",
    )
    overtake_message_lifetime_seconds = env_number(
        "OVERTAKE_MESSAGE_LIFETIME_SECONDS",
        OVERTAKE_MESSAGE_LIFETIME_SECONDS,
        maximum=None,
        unit="seconds",
    )
    user_message_lifetime_seconds = env_number(
        "USER_MESSAGE_LIFETIME_SECONDS",
        USER_MESSAGE_LIFETIME_SECONDS,
        maximum=None,
        unit="seconds",
    )
    log_level = os.environ.get("LOG_LEVEL", "").strip().upper() or "DEBUG"
    if log_level not in logging.getLevelNamesMapping():
        raise SystemExit("LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR or CRITICAL.")
    # Only the game's own logs; discord.py stays at INFO.
    logging.getLogger("just_one_more").setLevel(log_level)
    setup_log_file()
    # Opened last, so a bad setting can't leave it half set up, and its
    # startup is logged to LOG_FILE.
    store = Store(os.environ.get("DATABASE_FILE", "just-one-more.sqlite3"))
    bot = Bot(
        store,
        leaderboard_update_seconds,
        reset_chance_percent,
        reset_message_lifetime_seconds,
        overtake_message_lifetime_seconds,
        user_message_lifetime_seconds,
        dice_chance_percent,
    )
    # root_logger=True prints the game's logs too, not only discord.py's.
    bot.run(token, root_logger=True)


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


def setup_log_file() -> None:
    """Also writes logs to LOG_FILE, if it is set. Off by default."""
    path = os.environ.get("LOG_FILE", "").strip()
    if not path:
        return
    max_megabytes = env_number(
        "LOG_FILE_MAX_MEGABYTES", LOG_FILE_MAX_MEGABYTES, maximum=None, unit="megabytes"
    )
    backup_count = env_number(
        "LOG_FILE_BACKUP_COUNT",
        LOG_FILE_BACKUP_COUNT,
        maximum=MAX_LOG_FILE_BACKUP_COUNT,
        unit="files",
    )
    if not backup_count.is_integer():
        raise SystemExit("LOG_FILE_BACKUP_COUNT must be a whole number.")
    # Round up, so a tiny non-zero size still rotates instead of
    # becoming 0, which turns rotation off.
    max_bytes = math.ceil(max_megabytes * 1024 * 1024)
    if max_bytes and not backup_count:
        # Python never rotates a file that has no backups, so it would
        # grow forever while looking size-limited.
        raise SystemExit(
            "LOG_FILE_BACKUP_COUNT must be at least 1, or set"
            " LOG_FILE_MAX_MEGABYTES to 0 to turn rotation off."
        )
    handler = open_log_file(path, max_bytes, int(backup_count))
    # On the root logger, so the file gets the game's and discord.py's logs.
    logging.getLogger().addHandler(handler)
