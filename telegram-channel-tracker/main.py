from __future__ import annotations

import asyncio
import sys

from channel_store import ChannelStore
from config import load_settings
from discord_commands import setup_channel_commands
from discord_sender import DiscordForwarder
from telegram_listener import TelegramToDiscordBridge


async def main() -> None:
    try:
        settings = load_settings()
    except (FileNotFoundError, ValueError) as error:
        print(f"Erro de configuração: {error}", file=sys.stderr)
        raise SystemExit(1) from error

    store = ChannelStore(settings.channels_file)
    await store.load()

    discord_forwarder = DiscordForwarder(
        settings.discord_bot_token,
        guild_id=settings.discord_guild_id,
    )
    bridge = TelegramToDiscordBridge(settings, discord_forwarder, store)

    # Registrar o cog ANTES de iniciar o Discord garante que o
    # `tree.sync()` (executado em on_ready) já publique os comandos.
    await setup_channel_commands(
        bot=discord_forwarder.bot,
        store=store,
        bridge=bridge,
        manager_role_id=settings.discord_manager_role_id,
    )

    try:
        await discord_forwarder.start()
        await bridge.start()
    except KeyboardInterrupt:
        print("\nEncerrando...")
    finally:
        await discord_forwarder.close()
        if bridge.telegram.is_connected():
            await bridge.telegram.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
