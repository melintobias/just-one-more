from just_one_more.store import GameMessage, Player, Store


def test_new_player_has_zero_score():
    assert Store().score(1, 42) == 0


def test_ranking_is_highest_score_first():
    store = Store()
    store.set_score(1, 10, 3)
    store.set_score(1, 20, 7)
    store.set_score(1, 30, 0)
    assert store.ranking(1) == [Player(20, 7), Player(10, 3), Player(30, 0)]


def test_tie_goes_to_whoever_reached_the_score_first():
    store = Store()
    store.set_score(1, 10, 5)
    store.set_score(1, 20, 5)
    assert store.leader(1) == Player(10, 5)


def test_servers_are_separate():
    store = Store()
    store.set_score(1, 10, 5)
    store.set_score(2, 10, 9)
    assert store.score(1, 10) == 5
    assert store.ranking(2) == [Player(10, 9)]
    assert store.leader(3) is None


def test_game_message_is_replaced_on_setup_again():
    store = Store()
    assert store.game_message(1) is None
    store.set_game_message(1, 100, 200)
    store.set_game_message(1, 101, 201)
    assert store.game_message(1) == GameMessage(101, 201)


def test_scores_survive_reopening(tmp_path):
    path = tmp_path / "scores.sqlite3"
    store = Store(path)
    store.set_score(1, 10, 4)
    store.close()
    assert Store(path).score(1, 10) == 4


def test_game_guilds_lists_servers_with_a_game_message():
    store = Store()
    store.set_game_message(1, 100, 200)
    store.set_game_message(2, 101, 201)
    store.set_score(3, 10, 1)
    assert sorted(store.game_guilds()) == [1, 2]
