"""Turns a ranking into embed descriptions that fit Discord's limits."""

from just_one_more.store import Player

# Discord limits: 4096 characters per embed description, 10 embeds per
# message and 6000 characters across all embeds in a message.
DESCRIPTION_LIMIT = 4096
EMBED_LIMIT = 10
TOTAL_LIMIT = 6000
# Room kept for the title and the "more players" note.
RESERVED = 200

EMPTY = "Nobody has pressed yet. Be the first!"


def line(rank: int, player: Player) -> str:
    crown = " 👑" if rank == 1 else ""
    return f"**{rank}.** <@{player.user_id}> — **{player.score}**{crown}"


def render(ranking: list[Player]) -> list[str]:
    """Embed descriptions listing every player, in ranking order.

    If the server has more players than one message can hold, the last
    description ends with a note on how many were left out.
    """
    if not ranking:
        return [EMPTY]

    pages: list[list[str]] = [[]]
    page_len = 0
    total = 0
    shown = 0
    for rank, player in enumerate(ranking, start=1):
        text = line(rank, player)
        cost = len(text) + 1  # newline
        if total + cost > TOTAL_LIMIT - RESERVED:
            break
        if page_len + cost > DESCRIPTION_LIMIT:
            if len(pages) == EMBED_LIMIT:
                break
            pages.append([])
            page_len = 0
        pages[-1].append(text)
        page_len += cost
        total += cost
        shown += 1

    hidden = len(ranking) - shown
    if hidden:
        pages[-1].append(f"…and {hidden} more players")
    return ["\n".join(page) for page in pages]
