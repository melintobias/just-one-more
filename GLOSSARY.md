# Just One More

A Discord game where each **Press** rolls a set of **Events**: usually just a **Plus One**, sometimes something that shakes the **Leaderboard** up.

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
Something that can happen on a **Press**: a **Chance** and what happens when it comes up, such as a **Reset**, a **Dice Offer** or a **Pirate Token**. Several Events can happen on one Press, and an Event can start an **Effect**. Not the same as a discord.py event such as `on_message`.
_Avoid_: outcome, power-up

**Chance**:
The probability that an **Event** happens on a **Press**, before **Effects** multiply it.
_Avoid_: odds, rate

**Effect**:
Something an **Event** starts that lasts for a while, held by a player or a whole server, and multiplies **Chances** while it lasts. Getting it again starts its time over.
_Avoid_: Active Event, buff, modifier

**Plus One**:
An **Event** that adds 1 to the presser's **Score**. By default it happens on every **Press**, before any other Event.
_Avoid_: gain, point

**Reset**:
An **Event** that sets the presser's **Score** to 0. Other **Events** can still happen on the same **Press**.

**Dice Offer**:
An **Event** that privately offers the presser one **Steal**.

**Steal**:
A die roll from a **Dice Offer** that picks a place on the **Leaderboard** and takes that player's whole **Score**, unless they can't be stolen from.

**Pirate Token**:
An **Event** that gives the presser an **Effect** of the same name, which stops their **Resets** and **Steals** from them. Getting another one starts its time over.
