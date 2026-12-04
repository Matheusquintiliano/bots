from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path

import discord
from discord.ext import commands

from formatter import split_discord_content


@dataclass
class OutgoingMessage:
    content: str
    files: list[Path] = field(default_factory=list)
    embed: discord.Embed | None = None


class DiscordForwarder:
    """Wrapper em torno de um bot do Discord.

    Diferente da V1, agora expomos o `bot` (para carregar cogs com
    comandos slash) e permitimos configurar uma guild alvo para
    sincronizar os comandos imediatamente naquele servidor.
    """

    def __init__(self, token: str, guild_id: int | None = None) -> None:
        intents = discord.Intents.default()
        # `guilds` já vem por padrão em Intents.default(); nenhum intent
        # privilegiado é necessário para slash commands + envio de msgs.
        self._bot = commands.Bot(command_prefix="!", intents=intents)
        self._token = token
        self._guild_id = guild_id
        self._ready = asyncio.Event()

        @self._bot.event
        async def on_ready() -> None:
            try:
                if self._guild_id is not None:
                    guild = discord.Object(id=self._guild_id)
                    self._bot.tree.copy_global_to(guild=guild)
                    synced = await self._bot.tree.sync(guild=guild)
                    print(
                        f"Discord pronto como {self._bot.user}. "
                        f"{len(synced)} slash commands sincronizados na guild {self._guild_id}."
                    )
                else:
                    synced = await self._bot.tree.sync()
                    print(
                        f"Discord pronto como {self._bot.user}. "
                        f"{len(synced)} slash commands sincronizados globalmente "
                        "(propagação pode levar até 1h)."
                    )
            except Exception as error:  # noqa: BLE001
                print(f"Aviso: falha ao sincronizar slash commands: {error}")
            finally:
                self._ready.set()

    @property
    def bot(self) -> commands.Bot:
        return self._bot

    async def start(self) -> None:
        asyncio.create_task(self._bot.start(self._token))
        await self._ready.wait()

    async def close(self) -> None:
        await self._bot.close()

    async def send(self, channel_id: int, message: OutgoingMessage) -> None:
        channel = self._bot.get_channel(channel_id)
        if channel is None:
            channel = await self._bot.fetch_channel(channel_id)

        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            raise RuntimeError(f"Canal Discord {channel_id} não é um canal de texto")

        discord_files = [
            discord.File(str(path), filename=path.name)
            for path in message.files
            if path.exists()
        ]

        chunks = split_discord_content(message.content)
        if not chunks and not discord_files and message.embed is None:
            return

        first_content = chunks[0] if chunks else ""
        await channel.send(
            content=first_content or None,
            embed=message.embed,
            files=discord_files[:10] or None,
        )

        for chunk in chunks[1:]:
            await channel.send(content=chunk)

        for index in range(10, len(discord_files), 10):
            await channel.send(files=discord_files[index : index + 10])
