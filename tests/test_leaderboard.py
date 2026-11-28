from just_one_more import leaderboard
from just_one_more.leaderboard import (
    DESCRIPTION_LIMIT,
    EMBED_LIMIT,
    EMPTY,
    TOTAL_LIMIT,
    render,
)
from just_one_more.store import Player


def test_empty_leaderboard():
    assert render([]) == [EMPTY]


def test_lists_every_player_in_order_with_crown_on_leader():
    pages = render([Player(10, 5), Player(20, 0)])
    assert pages == ["**1.** <@10> — **5** 👑\n**2.** <@20> — **0**"]


def test_huge_server_fits_discord_limits_and_counts_hidden_players():
    ranking = [Player(10**17 + i, 1000 - i) for i in range(1000)]
    pages = render(ranking)
    assert len(pages) <= EMBED_LIMIT
    assert all(len(page) <= DESCRIPTION_LIMIT for page in pages)
    assert sum(len(page) for page in pages) <= TOTAL_LIMIT - 100
    shown = sum(page.count("<@") for page in pages)
    assert pages[-1].endswith(f"…and {1000 - shown} more players")


# Exact-boundary tests: shrink the limits so a page or the whole message
# is filled to the last character.


def cost(rank, player):
    return len(leaderboard.line(rank, player)) + 1  # plus newline


PLAYERS = [Player(1, 30), Player(2, 20), Player(3, 10)]


def test_lines_that_exactly_fill_a_page_share_it(monkeypatch):
    monkeypatch.setattr(
        leaderboard, "DESCRIPTION_LIMIT", cost(1, PLAYERS[0]) + cost(2, PLAYERS[1])
    )
    pages = render(PLAYERS)
    assert len(pages) == 2
    assert pages[0].count("<@") == 2


def test_lines_that_exactly_fill_the_message_are_all_shown(monkeypatch):
    monkeypatch.setattr(leaderboard, "RESERVED", 0)
    monkeypatch.setattr(
        leaderboard, "TOTAL_LIMIT", cost(1, PLAYERS[0]) + cost(2, PLAYERS[1])
    )
    pages = render(PLAYERS)
    shown = [leaderboard.line(1, PLAYERS[0]), leaderboard.line(2, PLAYERS[1])]
    assert pages == ["\n".join([*shown, "…and 1 more players"])]


def test_embed_limit_still_counts_hidden_players(monkeypatch):
    monkeypatch.setattr(leaderboard, "EMBED_LIMIT", 1)
    monkeypatch.setattr(leaderboard, "DESCRIPTION_LIMIT", cost(1, PLAYERS[0]))
    assert render(PLAYERS) == [
        f"{leaderboard.line(1, PLAYERS[0])}\n…and 2 more players"
    ]


def test_hidden_count_goes_on_the_last_page(monkeypatch):
    players = PLAYERS + [Player(4, 5)]
    monkeypatch.setattr(leaderboard, "EMBED_LIMIT", 3)
    monkeypatch.setattr(leaderboard, "DESCRIPTION_LIMIT", cost(1, players[0]))
    pages = render(players)
    assert len(pages) == 3
    assert pages[2].endswith("…and 1 more players")
    assert "more players" not in pages[1]


def test_lines_that_exactly_fill_a_later_page_share_it(monkeypatch):
    # The crowned first line is the longest, so it can't share a page
    # with the next line, but lines 2 and 3 exactly fill page 2.
    assert cost(1, PLAYERS[0]) > cost(3, PLAYERS[2])
    monkeypatch.setattr(
        leaderboard, "DESCRIPTION_LIMIT", cost(2, PLAYERS[1]) + cost(3, PLAYERS[2])
    )
    pages = render(PLAYERS)
    assert [page.count("<@") for page in pages] == [1, 2]
