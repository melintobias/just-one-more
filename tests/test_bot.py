import asyncio
import time
from unittest.mock import MagicMock

import discord
import pytest

from just_one_more.bot import Bot, build_embeds, format_percent
from just_one_more.store import Store


def test_button_presses_are_dispatched():
    # main() builds the bot before the event loop starts, like here.
    bot = Bot(Store())

    async def dispatch():
        bot.register_view()
        button = bot.view.children[0]
        task = bot.view._dispatch_item(button, MagicMock(spec=discord.Interaction))
        assert task is not None
        task.cancel()

    asyncio.run(dispatch())


def test_rapid_presses_are_grouped_into_one_edit():
    bot = Bot(Store(), edit_interval=0.05)
    edits = []
    refresh = bot._refresh

    async def counting_refresh(guild_id):
        await refresh(guild_id)  # no game message yet, so nothing is sent
        edits.append(guild_id)

    bot._refresh = counting_refresh

    async def press_five_times():
        bot._last_edit[1] = time.monotonic()
        for _ in range(5):
            bot.schedule_refresh(1)
        await asyncio.sleep(0.1)

    asyncio.run(press_five_times())
    assert edits == [1]


def test_footer_shows_the_reset_chance():
    footer = build_embeds(Store(), 1, reset_percent=0.5)[-1].footer.text
    assert footer == "Press for +1. But 0.5% of presses reset you to 0."


@pytest.mark.parametrize(
    "percent, text",
    [(1.0, "1%"), (0.5, "0.5%"), (7, "7%"), (100, "100%"), (0.00001, "0.00001%")],
)
def test_percent_is_plain_decimal(percent, text):
    assert format_percent(percent) == text


def test_startup_redraws_every_game_message():
    store = Store()
    store.set_game_message(1, 100, 200)
    store.set_game_message(2, 101, 201)
    bot = Bot(store)
    scheduled = []
    bot.schedule_refresh = scheduled.append
    bot.refresh_all()
    assert sorted(scheduled) == [1, 2]
