import random

from just_one_more.messages import RESET_MESSAGES, reset_message


def test_reset_message_comes_from_the_list():
    assert reset_message(random.Random(1)) in RESET_MESSAGES


def test_messages_never_spell_out_the_reset():
    for message in RESET_MESSAGES:
        assert "reset" not in message.lower()
        assert "score" not in message.lower()
