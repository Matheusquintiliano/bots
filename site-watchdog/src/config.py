"""Configuração carregada de variáveis de ambiente (.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _get_int(key: str, default: int) -> int:
    raw = os.getenv(key)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _get_bool(key: str, default: bool) -> bool:
    raw = os.getenv(key)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on", "y")


@dataclass(frozen=True)
class Settings:
    bot_token: str
    app_id: str
    guild_id: str | None
    webhook_url: str
    min_interval_seconds: int
    default_interval_seconds: int
    http_timeout: int
    user_agent: str
    db_path: Path
    log_level: str
    notify_on_failure: bool


def load_settings() -> Settings:
    token = os.getenv("DISCORD_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError(
            "DISCORD_BOT_TOKEN não definido. Copie .env.example para .env e preencha."
        )
    webhook = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook:
        raise RuntimeError(
            "DISCORD_WEBHOOK_URL não definido. Crie um webhook no seu servidor Discord."
        )

    guild_id = os.getenv("DISCORD_GUILD_ID", "").strip() or None

    return Settings(
        bot_token=token,
        app_id=os.getenv("DISCORD_APP_ID", "").strip(),
        guild_id=guild_id,
        webhook_url=webhook,
        min_interval_seconds=_get_int("MIN_INTERVAL_SECONDS", 3),
        default_interval_seconds=_get_int("DEFAULT_INTERVAL_SECONDS", 5),
        http_timeout=_get_int("HTTP_TIMEOUT", 20),
        user_agent=os.getenv(
            "USER_AGENT",
            "DiscordWatchdog/1.0",
        ),
        db_path=Path(os.getenv("DB_PATH", "./watchdog.db")),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
        notify_on_failure=_get_bool("NOTIFY_ON_FAILURE", False),
    )
