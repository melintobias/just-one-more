import pytest

from just_one_more.bot import env_number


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
