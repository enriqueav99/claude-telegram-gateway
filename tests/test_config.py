import pytest

from config import BotConfig


def test_load_requires_token(monkeypatch) -> None:
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    with pytest.raises(RuntimeError):
        BotConfig.load()


def test_load_parses_allowed_users_and_defaults(monkeypatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("ALLOWED_USERS", "111, 222,333")
    monkeypatch.delenv("WEBHOOK_PORT", raising=False)
    monkeypatch.delenv("COST_LIMIT_DAILY_USD", raising=False)
    monkeypatch.delenv("DIGEST_TIME", raising=False)
    monkeypatch.delenv("LOG_LEVEL", raising=False)

    config = BotConfig.load()

    assert config.token == "123:abc"
    assert config.allowed_users == frozenset({111, 222, 333})
    assert config.webhook_port is None
    assert config.cost_limit_daily_usd == 0.0
    assert config.digest_time == "09:00"
    assert config.log_level == "INFO"


def test_load_parses_webhook_port_and_cost_limit(monkeypatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("ALLOWED_USERS", "111")
    monkeypatch.setenv("WEBHOOK_PORT", "9999")
    monkeypatch.setenv("COST_LIMIT_DAILY_USD", "2.5")

    config = BotConfig.load()

    assert config.webhook_port == 9999
    assert config.cost_limit_daily_usd == 2.5


def test_load_empty_allowed_users_is_empty_frozenset(monkeypatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("ALLOWED_USERS", "")

    config = BotConfig.load()

    assert config.allowed_users == frozenset()
