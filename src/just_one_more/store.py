"""SQLite storage for player scores and each server's game message."""

import sqlite3
from dataclasses import dataclass
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS players (
    guild_id   INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    score      INTEGER NOT NULL DEFAULT 0,
    -- Increases on every score change; breaks ties in favor of
    -- whoever reached the score first.
    reached_at INTEGER NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS games (
    guild_id   INTEGER PRIMARY KEY,
    channel_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL
);
"""


@dataclass(frozen=True)
class Player:
    user_id: int
    score: int


@dataclass(frozen=True)
class GameMessage:
    channel_id: int
    message_id: int


class Store:
    def __init__(self, path: str | Path = ":memory:") -> None:
        self._db = sqlite3.connect(path)
        self._db.executescript(SCHEMA)

    def close(self) -> None:
        self._db.close()

    def ranking(self, guild_id: int) -> list[Player]:
        """Every player in the server, highest current score first."""
        rows = self._db.execute(
            "SELECT user_id, score FROM players WHERE guild_id = ?"
            " ORDER BY score DESC, reached_at ASC",
            (guild_id,),
        )
        return [Player(user_id, score) for user_id, score in rows]

    def leader(self, guild_id: int) -> Player | None:
        row = self._db.execute(
            "SELECT user_id, score FROM players WHERE guild_id = ?"
            " ORDER BY score DESC, reached_at ASC LIMIT 1",
            (guild_id,),
        ).fetchone()
        return Player(*row) if row else None

    def score(self, guild_id: int, user_id: int) -> int:
        row = self._db.execute(
            "SELECT score FROM players WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        ).fetchone()
        return row[0] if row else 0

    def set_score(self, guild_id: int, user_id: int, score: int) -> None:
        with self._db:
            self._db.execute(
                "INSERT INTO players (guild_id, user_id, score, reached_at)"
                " VALUES (?, ?, ?, (SELECT COALESCE(MAX(reached_at), 0) + 1 FROM players))"
                " ON CONFLICT (guild_id, user_id) DO UPDATE SET"
                " score = excluded.score, reached_at = excluded.reached_at",
                (guild_id, user_id, score),
            )

    def game_message(self, guild_id: int) -> GameMessage | None:
        row = self._db.execute(
            "SELECT channel_id, message_id FROM games WHERE guild_id = ?",
            (guild_id,),
        ).fetchone()
        return GameMessage(*row) if row else None

    def game_guilds(self) -> list[int]:
        """Every server that has a game message."""
        return [row[0] for row in self._db.execute("SELECT guild_id FROM games")]

    def set_game_message(self, guild_id: int, channel_id: int, message_id: int) -> None:
        with self._db:
            self._db.execute(
                "INSERT INTO games (guild_id, channel_id, message_id) VALUES (?, ?, ?)"
                " ON CONFLICT (guild_id) DO UPDATE SET"
                " channel_id = excluded.channel_id, message_id = excluded.message_id",
                (guild_id, channel_id, message_id),
            )
