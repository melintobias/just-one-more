# Just one more

A Discord bot for a game that never ends. Each press of the button adds 1 to your score, but 1% of presses (`RESET_CHANCE_PERCENT`) reset you to 0. The leaderboard shows **current** scores, not best ones.

## How it plays

- A member with **Manage Server** runs `/setup` in a channel to post the game message: the leaderboard and the **Just one more** button. Each server has its own scores. Running `/setup` again moves the game to a new message and keeps them.
- A +1 gets no reply; the leaderboard shows it. A reset gets a private, random cryptic message (from `src/just_one_more/events/reset.py`) instead of an explanation.
- Each press rolls the game's **Events** in order: +1, reset, dice offer and Pirate Token. Each rolls on its own, so one press can bring several. Odds are fixed when the press starts.
- 2% of presses (`DICE_CHANCE_PERCENT`) also show a private **Roll the dice** button. The die rolls 1 to 6 and picks that place on the leaderboard: you take that player's whole score and theirs goes to 0. The bot pings them in the channel and deletes the message after `OVERTAKE_MESSAGE_LIFETIME_SECONDS`. If the die lands on your own place, an empty one or a player with 0 points, nothing happens. The offer disappears after 60 seconds, and offers made before a restart stop working.
- 1 press in 137 (`PIRATE_TOKEN_CHANCE_PERCENT`) also gives a **Pirate Token**, which the bot announces in the channel. For 14 seconds (`PIRATE_TOKEN_SECONDS`) the holder's presses never reset, and a dice roll that lands on them steals nothing. The bot announces when the token runs out. Getting another token while holding one starts the 14 seconds over. A restart ends tokens early.
- Ties go to whoever reached the score first.
- When a press puts a player strictly above the leader, the bot pings the old leader in the channel and deletes the message after a few seconds (`OVERTAKE_MESSAGE_LIFETIME_SECONDS`, 5 by default). The notification still arrives. A leader who resets themselves gets no ping, since nobody beat them.
- The game channel is kept for the game: messages members post there are deleted after a few seconds (`USER_MESSAGE_LIFETIME_SECONDS`, 5 by default). Threads and other channels are left alone.
- The game message updates at most once per second by default (`LEADERBOARD_UPDATE_SECONDS`), grouping fast presses. Discord allows about 5 edits per 5 seconds per channel, so values below 1 make edits queue up rather than arrive faster.
- A message holds 6,000 characters of embeds, about 140 players. Larger servers show the top players and a count of the rest.

## Set up

1. In the [Discord Developer Portal](https://discord.com/developers/applications), create an application. Under **Bot**, reset and copy the token. No privileged intents are needed.
2. Under **OAuth2 → URL Generator**, select the `bot` and `applications.commands` scopes and the **View Channels**, **Send Messages**, **Embed Links** and **Manage Messages** permissions. Manage Messages lets the bot delete members' messages in the game channel. Open the generated URL to invite the bot.
3. Run it with [uv](https://docs.astral.sh/uv/):

   ```sh
   echo 'DISCORD_BOT_TOKEN=your-token' > .env
   uv run just-one-more
   ```

   Or with Docker:

   ```sh
   docker build -t just-one-more .
   docker run -d --name just-one-more -e DISCORD_BOT_TOKEN=your-token \
     -v just-one-more-data:/data just-one-more
   ```

Slash commands sync globally on startup, so `/setup` can take a few minutes to appear the first time.

## Settings

Set these in the environment or `.env`. Only `DISCORD_BOT_TOKEN` is required.

| Setting | Default | Meaning |
| --- | --- | --- |
| `DISCORD_BOT_TOKEN` | | The bot token. |
| `DATABASE_FILE` | `just-one-more.sqlite3`, or `/data/just-one-more.sqlite3` in Docker | The SQLite file. |
| `PLUS_ONE_CHANCE_PERCENT` | `100` | Chance, in percent from 0 to 100, that a press adds 1. |
| `RESET_CHANCE_PERCENT` | `1` | Chance, in percent from 0 to 100, that a press resets to 0. Decimals such as `0.5` work. Players are never told it. |
| `DICE_CHANCE_PERCENT` | `2` | Chance, in percent from 0 to 100, that a press offers the dice. It can come with a reset on the same press. |
| `PIRATE_TOKEN_CHANCE_PERCENT` | `0.73` (1 in 137) | Chance, in percent from 0 to 100, that a press gives a Pirate Token. |
| `PIRATE_TOKEN_SECONDS` | `14` | Seconds a Pirate Token keeps its holder's score safe. |
| `LEADERBOARD_UPDATE_SECONDS` | `1` | Minimum seconds between leaderboard updates. |
| `RESET_MESSAGE_LIFETIME_SECONDS` | `5` | Seconds before the private reset message (and any other disappearing private message) is deleted. |
| `OVERTAKE_MESSAGE_LIFETIME_SECONDS` | `5` | Seconds before an overtake, steal or token-ended ping is deleted. |
| `USER_MESSAGE_LIFETIME_SECONDS` | `5` | Seconds before a member's message in the game channel is deleted. |
| `LOG_LEVEL` | `DEBUG` | `DEBUG` logs every press, reset, overtake, ping, deleted message, leaderboard update and `/setup`. `INFO` logs startup and `/setup` only. discord.py's own logs stay at `INFO`. |
| `LOG_FILE` | Off | Also write the game's and discord.py's logs to this file, such as `logs/just-one-more.log`. The folder is created if needed. In Docker, put it under `/data` so it survives restarts. |
| `LOG_FILE_MAX_MEGABYTES` | `10` | Size at which the log file rotates: it becomes `.1`, older copies shift up, and a new file starts. `0` turns rotation off. |
| `LOG_FILE_BACKUP_COUNT` | `5` | Rotated copies to keep, up to 1000. |

## Develop

Each Event is a module in `src/just_one_more/events/`: a `Chance` and an async function that gets a context to change scores and send messages, plus an optional `Effect` that lasts a while and multiplies other Chances. `events/__init__.py` lists them in the order they roll. A new Event also gets a `<NAME>_CHANCE_PERCENT` setting, and its Effect a `<NAME>_SECONDS` setting. See `GLOSSARY.md` for the terms.

```sh
uv run pytest
uv run ruff check
```

`uv run just-one-more --watch` runs the bot and restarts it whenever a Python file or folder under `src/`, or `.env`, changes, like nodemon. Other files, such as the database and logs, are left alone. Run it from the project folder, since `DATABASE_FILE` defaults to a file in the current folder. It doesn't work on Windows.

### Mutation testing

[mutmut](https://github.com/boxed/mutmut) makes small changes ("mutants") to the code, such as flipping `>` to `>=`, and checks that a test fails for each one. A mutant that survives points to behavior no test checks.

```sh
uv run mutmut run      # about 10 seconds; results go in mutants/
uv run mutmut results  # lists surviving mutants
uv run mutmut show <mutant-name>
```

Every mutant is currently killed. Log calls and SQL strings aren't mutated, because changing them can't change behavior; see `[tool.mutmut]` in `pyproject.toml`. If a new mutant survives, add a test that catches it. If it really can't change behavior, mark the line with `# pragma: no mutate` and a comment saying why.
