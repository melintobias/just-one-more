"""Cryptic private messages a player sees when their score resets.

None of them say outright that the score went to 0.
"""

import random

RESET_MESSAGES = [
    "hmm.. that's weird",
    "no one said this was going to be easy",
    "the database corrupted",
    "did you hear that?",
    "something slipped",
    "oops",
    "that wasn't supposed to happen",
    "the dice had other plans",
    "error 0: everything is fine",
    "just one more, they said",
    "where did it all go?",
    "have you tried turning it off and on again?",
    "a cosmic ray flipped a bit",
    "it's not a bug, it's a feature",
    "the numbers got tired",
    "you blinked",
    "gravity happens",
    "back to where it all began",
    "we don't talk about what just happened",
    "the intern pressed the wrong button",
]


def reset_message(rng: random.Random | None = None) -> str:
    return (rng or random).choice(RESET_MESSAGES)
