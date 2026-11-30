"""The Discord bot: /setup posts the game message, the button plays."""

import argparse
import asyncio
import logging
import math
import os
import time
from collections.abc import Iterable, Mapping

import discord
from discord import app_commands
from dotenv import load_dotenv

from just_one_more import leaderboard
from just_one_more.context import InteractionContext
from just_one_more.events import EVENTS
from just_one_more.game import Action, Chance, Effect, Event, Game
from just_one_more.logfile import open_log_file
from just_one_more.store import GameMessage, Store

log = logging.getLogger(__name__)

PRESS_ID = "just-one-more:press"
# Default minimum seconds between edits of a server's game message.
# Discord allows about 5 message edits per 5 seconds per channel; going
# faster makes discord.py queue the edits instead.
LEADERBOARD_UPDATE_SECONDS = 1.0
# Defaults for the optional LOG_FILE.
LOG_FILE_MAX_MEGABYTES = 10.0
LOG_FILE_BACKUP_COUNT = 5.0
# Each rotation renames every backup, so keep the count sensible.
MAX_LOG_FILE_BACKUP_COUNT = 1000
# Default seconds before a disappearing private message (such as the
# reset message) is deleted.
RESET_MESSAGE_LIFETIME_SECONDS = 5.0
# Default seconds before a ping in the channel is deleted. The ping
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


class Bot(discord.Client):
    def __init__(
        self,
        store: Store,
        events: Iterable[Event] = EVENTS,
        chances: Mapping[Chance, float] | None = None,
        durations: Mapping[Effect, float] | None = None,
        leaderboard_update_seconds: float = LEADERBOARD_UPDATE_SECONDS,
        reset_message_lifetime_seconds: float = RESET_MESSAGE_LIFETIME_SECONDS,
        overtake_message_lifetime_seconds: float = OVERTAKE_MESSAGE_LIFETIME_SECONDS,
        user_message_lifetime_seconds: float = USER_MESSAGE_LIFETIME_SECONDS,
    ) -> None:
        # discord.py treats intents=None as the defaults too, so mutmut's
        # None mutant here can't change behavior.
        super().__init__(intents=discord.Intents.default())  # pragma: no mutate
        self.store = store
        self.game = Game(store, events, chances, durations)
        self.leaderboard_update_seconds = leaderboard_update_seconds
        self.reset_message_lifetime_seconds = reset_message_lifetime_seconds
        self.overtake_message_lifetime_seconds = overtake_message_lifetime_seconds
        self.user_message_lifetime_seconds = user_message_lifetime_seconds
        self.tree = app_commands.CommandTree(self)
        self._pending: dict[int, asyncio.Task] = {}
        self._last_edit: dict[int, float] = {}
        # One edit or repost of a server's game message at a time, so a
        # slow repost can't be repeated by the next refresh.
        self._edit_locks: dict[int, asyncio.Lock] = {}
        self.tree.add_command(setup_command)

    async def setup_hook(self) -> None:
        log.info(
            "Starting: edit interval %ss, %s",
            self.leaderboard_update_seconds,
            ", ".join(
                f"{event.name} {self.game.setting(event.chance) * 100:g}%"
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
        user = interaction.user
        if interaction.guild_id is None:
            log.debug("Ignored a press outside a server by %s (%s)", user, user.id)
            return
        ctx = InteractionContext(self, interaction)
        await self.game.press(ctx)
        await ctx.finish()

    async def on_click(self, interaction: discord.Interaction, action: Action) -> None:
        """Runs action for a click on a button an Event offered."""
        ctx = InteractionContext(self, interaction, replaces_message=True)
        await self.game.act(ctx, action)
        await ctx.finish()

    async def ping(
        self,
        channel: discord.abc.Messageable | None,
        guild_id: int,
        target: int,
        content: str,
        delete_after: float | None = None,
    ) -> bool:
        """Pings target in the channel, then deletes the message, and
        says whether the ping was sent.

        It is deleted after delete_after seconds, by default the overtake
        message lifetime.
        """
        if delete_after is None:
            delete_after = self.overtake_message_lifetime_seconds
        if channel is None:
            log.debug("Guild %s: no channel to ping %s in", guild_id, target)
            return False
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
                guild_id,
                target,
                channel.id,
            )
            return False
        log.debug(
            "Guild %s: pinged %s in channel %s, deleting in %ss",
            guild_id,
            target,
            channel.id,
            delete_after,
        )
        return True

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
        lock = self._edit_locks.setdefault(guild_id, asyncio.Lock())
        async with lock:
            # Stamped once the edit can start, so waiting behind a slow
            # repost doesn't let the next edit come too soon after.
            self._last_edit[guild_id] = time.monotonic()
            await self._update(guild_id)

    async def _update(self, guild_id: int) -> None:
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
        if self.store.game_message(guild_id) != game:
            # /setup moved the game while this was being sent.
            log.info(
                "Guild %s: game message moved during a repost, deleting %s",
                guild_id,
                message.id,
            )
            try:
                await message.delete()
            except discord.HTTPException:
                log.exception(
                    "Guild %s: could not delete reposted message %s",
                    guild_id,
                    message.id,
                )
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


def cli(argv: list[str] | None = None) -> None:
    """The just-one-more command: runs the bot, or with --watch, runs it
    and restarts it when its code or .env changes."""
    parser = argparse.ArgumentParser(prog="just-one-more")
    parser.add_argument(
        "--watch",
        action="store_true",
        help="restart the bot when a Python file or folder under src/, or .env, changes",
    )
    if parser.parse_args(argv).watch:
        # Imported here: watchfiles is a dev dependency, so the plain
        # bot still runs without it.
        try:
            from just_one_more import watch
        except ModuleNotFoundError as error:
            # Missing watchfiles, or part of it. Anything else, even a
            # missing dependency of watchfiles, shows its own traceback.
            name = str(error.name)
            if name != "watchfiles" and not name.startswith("watchfiles."):
                raise
            raise SystemExit(
                "--watch needs the dev dependencies: install them with"
                " uv sync, without --no-dev."
            ) from None
        # The watcher runs main() in a child process, not cli(), so the
        # child can't start a watcher of its own.
        watch.main()
    else:
        main()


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
    chances, durations = event_settings(EVENTS)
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
        chances=chances,
        durations=durations,
        leaderboard_update_seconds=leaderboard_update_seconds,
        reset_message_lifetime_seconds=reset_message_lifetime_seconds,
        overtake_message_lifetime_seconds=overtake_message_lifetime_seconds,
        user_message_lifetime_seconds=user_message_lifetime_seconds,
    )
    # root_logger=True prints the game's logs too, not only discord.py's.
    bot.run(token, root_logger=True)


def event_settings(
    events: Iterable[Event],
) -> tuple[dict[Chance, float], dict[Effect, float]]:
    """Reads each Event's <NAME>_CHANCE_PERCENT and each of their
    Effects' <NAME>_SECONDS, falling back to their defaults."""
    chances: dict[Chance, float] = {}
    durations: dict[Effect, float] = {}
    for event in events:
        chance = event.chance
        if chance.setting:
            percent = env_number(
                chance.setting_name, chance.default * 100, maximum=100, unit="percent"
            )
            chances[chance] = percent / 100
        effect = event.effect
        if effect is not None:
            durations[effect] = env_number(
                effect.setting_name, effect.seconds, maximum=None, unit="seconds"
            )
    return chances, durations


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
