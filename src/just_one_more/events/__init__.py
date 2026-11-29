"""The game's Events, in the order they roll and run on every press.

Adding an Event means adding a module here and listing its EVENT below.
"""

from just_one_more.events import dice, pirate_token, plus_one, reset

EVENTS = (plus_one.EVENT, reset.EVENT, dice.EVENT, pirate_token.EVENT)
