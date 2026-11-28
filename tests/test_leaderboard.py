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
