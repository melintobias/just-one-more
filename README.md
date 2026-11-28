# Just one more

A Discord bot for a game that never ends. Press the button to add 1 to your score. But 1% of presses reset you to 0.

The leaderboard shows every player's **current** score, not their best. If someone overtakes the top player, the bot pings the player who lost first place.

## How it plays

- A member with **Manage Server** runs `/setup` in a channel. The bot posts the game message there, with the leaderboard and the **Just one more** button.
- Each press has a 99% chance of +1 and a 1% chance of a reset to 0. Set `RESET_CHANCE_PERCENT` to change the reset chance. The bot sends no reply to a +1; the leaderboard shows it. On a reset, the player privately gets a random cryptic message (see `src/just_one_more/messages.py`) instead of being told what happened.
- The game message updates at most once per second by default, so fast presses are grouped into one update. Set `LEADERBOARD_UPDATE_SECONDS` (seconds) to change this. Discord allows about 5 edits per 5 seconds per channel, so values below 1 make edits queue up rather than arrive faster.
- When a press puts a player strictly above the current leader, the bot posts in the channel and pings the old leader, then deletes the message after a few seconds (5 by default). The ping notification still arrives. If the leader resets themselves, nobody beat them, so the bot sends no ping.
- When two players have the same score, the one who reached it first ranks higher.
- Each server has its own scores. Running `/setup` again moves the game to a new message and keeps the scores.

## Create the Discord application

1. Open the [Discord Developer Portal](https://discord.com/developers/applications) and create an application.
2. Under **Bot**, reset and copy the token. The bot needs no privileged intents.
3. Under **OAuth2 → URL Generator**, select the `bot` and `applications.commands` scopes. Then select the **View Channels**, **Send Messages** and **Embed Links** permissions.
4. Open the generated URL to invite the bot to your server.

## Run it

With [uv](https://docs.astral.sh/uv/):

```sh
echo 'DISCORD_BOT_TOKEN=your-token' > .env
uv run just-one-more
```

With Docker:

```sh
docker build -t just-one-more .
docker run -d --name just-one-more -e DISCORD_BOT_TOKEN=your-token \
  -v just-one-more-data:/data just-one-more
```

Settings, read from the environment or `.env`:

- `DISCORD_BOT_TOKEN`: the bot token. Required.
- `DATABASE_FILE`: the SQLite file. Defaults to `just-one-more.sqlite3`, or `/data/just-one-more.sqlite3` in Docker.
- `LEADERBOARD_UPDATE_SECONDS`: minimum seconds between leaderboard updates. Defaults to `1`.
- `LOG_FILE`: also write logs to this file, such as `logs/just-one-more.log`. Off by default. The folder is created if needed, and the file gets the game's logs and discord.py's. In Docker, put it under `/data` so it survives restarts.
- `LOG_FILE_MAX_MEGABYTES`: size at which the log file is rotated: it is renamed to `.1`, older copies shift up, and a new file starts. Defaults to `10`. `0` turns rotation off.
- `LOG_FILE_BACKUP_COUNT`: how many rotated copies to keep, up to 1000. Defaults to `5`.
- `LOG_LEVEL`: how much the game logs. Defaults to `DEBUG`, which logs every press, reset, overtake, ping, leaderboard update and `/setup`. Use `INFO` for startup and `/setup` only. discord.py's own logs stay at `INFO`.
- `RESET_MESSAGE_LIFETIME_SECONDS`: seconds before the private reset message disappears. Defaults to `5`.
- `OVERTAKE_MESSAGE_LIFETIME_SECONDS`: seconds before the overtake ping is deleted. Defaults to `5`. The old leader still gets the notification.
- `RESET_CHANCE_PERCENT`: chance, in percent from 0 to 100, that a press resets the player to 0. Defaults to `1`. Decimals such as `0.5` work. Players are never told about this chance.

Slash commands sync globally on startup, so `/setup` can take a few minutes to appear the first time.

## Limits

A Discord message can hold 6,000 characters of embeds, which is room for about 140 players. On larger servers, the leaderboard shows the top players and a count of the rest.

## Develop

```sh
uv run pytest
uv run ruff check
```

### Mutation testing

[mutmut](https://github.com/boxed/mutmut) makes small changes ("mutants") to the code, such as flipping `>` to `>=`, and checks that a test fails for each one. A mutant that survives points to behavior no test checks.

```sh
uv run mutmut run      # about 10 seconds; results go in mutants/
uv run mutmut results  # lists surviving mutants
uv run mutmut show <mutant-name>
```

Every mutant is currently killed. Log calls and SQL strings aren't mutated, because changing them can't change behavior; see `[tool.mutmut]` in `pyproject.toml`. If a new mutant survives, add a test that catches it. If it really can't change behavior, mark the line with `# pragma: no mutate` and a comment saying why.
