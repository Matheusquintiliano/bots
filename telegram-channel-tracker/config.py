"""Configuração da V2.

Diferente da V1, a lista de canais monitorados NÃO fica mais em
`config.yaml` — ela é gerenciada em tempo real pelo bot do Discord e
persistida em `channels.json` (ver `channel_store.py`).

Aqui ficam só as constantes de infra que vêm do ambiente:
- credenciais Telegram e Discord;
- canal Discord fixo para onde tudo é encaminhado;
- role autorizado a usar os comandos de gerenciamento;
- guild opcional para sincronizar os slash commands imediatamente.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    telegram_api_id: int
    telegram_api_hash: str
    telegram_phone: str
    discord_bot_token: str
    discord_destination_channel_id: int
    discord_manager_role_id: int
    discord_guild_id: int | None
    channels_file: Path
    temp_dir: Path


def _require_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ValueError(f"Variável de ambiente obrigatória ausente: {name}")
    return value


def _require_int_env(name: str) -> int:
    value = _require_env(name)
    try:
        return int(value)
    except ValueError as error:
        raise ValueError(
            f"Variável de ambiente {name} precisa ser um número inteiro, recebi: {value!r}"
        ) from error


def _optional_int_env(name: str) -> int | None:
    raw = os.getenv(name, "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError as error:
        raise ValueError(
            f"Variável de ambiente {name} precisa ser um número inteiro, recebi: {raw!r}"
        ) from error


def load_settings(env_path: Path = Path(".env")) -> Settings:
    load_dotenv(env_path)

    return Settings(
        telegram_api_id=_require_int_env("TELEGRAM_API_ID"),
        telegram_api_hash=_require_env("TELEGRAM_API_HASH"),
        telegram_phone=_require_env("TELEGRAM_PHONE"),
        discord_bot_token=_require_env("DISCORD_BOT_TOKEN"),
        discord_destination_channel_id=_require_int_env("DISCORD_DESTINATION_CHANNEL_ID"),
        discord_manager_role_id=_require_int_env("DISCORD_MANAGER_ROLE_ID"),
        discord_guild_id=_optional_int_env("DISCORD_GUILD_ID"),
        channels_file=Path(os.getenv("CHANNELS_FILE", "channels.json")),
        temp_dir=Path(os.getenv("TEMP_DIR", "temp")),
    )
