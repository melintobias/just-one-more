import pytest

from just_one_more.bot import check_renamed_settings, env_number


def test_missing_or_empty_setting_uses_default(monkeypatch):
    assert env_number("X_SETTING", 2.0, maximum=None, unit="seconds") == 2.0
    monkeypatch.setenv("X_SETTING", "  ")
    assert env_number("X_SETTING", 2.0, maximum=None, unit="seconds") == 2.0


def test_reads_number(monkeypatch):
    monkeypatch.setenv("X_SETTING", "0.5")
    assert env_number("X_SETTING", 2.0, maximum=100, unit="percent") == 0.5


@pytest.mark.parametrize("raw", ["abc", "-1", "101", "inf", "nan"])
def test_rejects_bad_values(monkeypatch, raw):
    monkeypatch.setenv("X_SETTING", raw)
    with pytest.raises(SystemExit):
        env_number("X_SETTING", 2.0, maximum=100, unit="percent")


def test_rejects_infinity_without_maximum(monkeypatch):
    monkeypatch.setenv("X_SETTING", "inf")
    with pytest.raises(SystemExit):
        env_number("X_SETTING", 2.0, maximum=None, unit="seconds")


def test_error_names_the_unit(monkeypatch):
    monkeypatch.setenv("X_SETTING", "1s")
    with pytest.raises(SystemExit, match="number of seconds"):
        env_number("X_SETTING", 2.0, maximum=None, unit="seconds")


def test_old_setting_names_fail_with_the_new_name(monkeypatch):
    monkeypatch.setenv("RESET_PERCENT", "1")
    with pytest.raises(SystemExit, match="RESET_PERCENT -> RESET_CHANCE_PERCENT"):
        check_renamed_settings()


def test_maximum_itself_is_allowed(monkeypatch):
    monkeypatch.setenv("X_SETTING", "100")
    assert env_number("X_SETTING", 2.0, maximum=100, unit="percent") == 100


def test_negative_without_maximum_explains_the_limit(monkeypatch):
    monkeypatch.setenv("X_SETTING", "-1")
    with pytest.raises(SystemExit, match="^X_SETTING must be 0 or more.$"):
        env_number("X_SETTING", 2.0, maximum=None, unit="seconds")


def test_every_old_setting_name_is_listed(monkeypatch):
    monkeypatch.setenv("DISCORD_TOKEN", "x")
    monkeypatch.setenv("RESET_PERCENT", "1")
    with pytest.raises(SystemExit) as exit_info:
        check_renamed_settings()
    assert str(exit_info.value) == (
        "Rename these settings: DISCORD_TOKEN -> DISCORD_BOT_TOKEN,"
        " RESET_PERCENT -> RESET_CHANCE_PERCENT"
    )
