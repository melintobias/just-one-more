import asyncio
from unittest.mock import MagicMock

import discord

from just_one_more.bot import Bot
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
