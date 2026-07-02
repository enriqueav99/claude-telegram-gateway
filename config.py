from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


@dataclass(frozen=True)
class BotConfig:
    token: str
    allowed_users: frozenset[int]
    log_level: str
    webhook_port: Optional[int]
    digest_time: str
    cost_limit_daily_usd: float = 0.0

    @classmethod
    def load(cls) -> BotConfig:
        token = os.getenv("TELEGRAM_BOT_TOKEN")
        if not token:
            raise RuntimeError("TELEGRAM_BOT_TOKEN no está definido")

        raw = os.getenv("ALLOWED_USERS", "")
        allowed = frozenset(int(u.strip()) for u in raw.split(",") if u.strip())

        raw_port = os.getenv("WEBHOOK_PORT", "")
        webhook_port = int(raw_port) if raw_port.strip() else None

        raw_limit = os.getenv("COST_LIMIT_DAILY_USD", "0")
        cost_limit = float(raw_limit) if raw_limit.strip() else 0.0

        return cls(
            token=token,
            allowed_users=allowed,
            log_level=os.getenv("LOG_LEVEL", "INFO"),
            webhook_port=webhook_port,
            digest_time=os.getenv("DIGEST_TIME", "09:00"),
            cost_limit_daily_usd=cost_limit,
        )
