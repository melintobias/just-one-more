# Just One More

A Discord game where every **Press** adds 1 to a player's **Score**, and rare **Events** shake the **Leaderboard** up.

## Language

**Press**:
One click of the game message's button by a player.
_Avoid_: click, tap

**Score**:
A player's current points in one server. It is what the **Leaderboard** ranks, not a best-ever total.
_Avoid_: points total, high score

**Leaderboard**:
Every player in a server ranked by **Score**, shown on the game message.
_Avoid_: ranking board, scoreboard

**Event**:
A game rule with its own **Chance** of happening on each **Press**, such as a **Reset**, a **Dice Offer** or a **Pirate Token**. Several Events can happen on one Press. Not the same as a discord.py event such as `on_message`.
_Avoid_: outcome, power-up

**Chance**:
The probability that an **Event** happens on a **Press**, before **Active Events** multiply it.
_Avoid_: odds, rate

**Active Event**:
An **Event** that lasts for a while after it happens, held by a player or a whole server, and multiplies **Chances** while it lasts.
_Avoid_: effect, buff, modifier

**Reset**:
An **Event** that sets the presser's **Score** to 0. Other **Events** can still happen on the same **Press**.

**Dice Offer**:
An **Event** that privately offers the presser one **Steal**.

**Steal**:
A die roll from a **Dice Offer** that picks a place on the **Leaderboard** and takes that player's whole **Score**, unless they can't be stolen from.

**Pirate Token**:
An **Active Event** held by one player that stops their **Resets** and **Steals** from them. Getting another one starts its time over.
