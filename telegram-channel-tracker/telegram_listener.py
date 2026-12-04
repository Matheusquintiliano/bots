"""Bridge entre Telegram (userbot Telethon) e Discord (bot).

Na V2:
- não existe mais mapa estático Telegram->Discord; o destino é único e
  vem de `settings.discord_destination_channel_id`;
- a lista de canais monitorados é lida do `ChannelStore` (arquivo
  JSON gerenciado em tempo real pelos comandos slash do Discord);
- o handler `NewMessage` é registrado sem `chats=` fixo e filtra os
  eventos consultando o store, permitindo adicionar/remover canais
  sem reiniciar o processo.
"""

from __future__ import annotations

import asyncio
import re
from collections import defaultdict
from datetime import timezone
from pathlib import Path

import discord
from telethon import TelegramClient, events
from telethon.tl.types import Message

from channel_store import ChannelStore
from config import Settings
from discord_sender import DiscordForwarder, OutgoingMessage
from formatter import telegram_entities_to_markdown


_USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,31}$")


class TelegramToDiscordBridge:
    ALBUM_DELAY_SECONDS = 1.0

    def __init__(
        self,
        settings: Settings,
        discord_forwarder: DiscordForwarder,
        channel_store: ChannelStore,
    ) -> None:
        self.settings = settings
        self.discord = discord_forwarder
        self.store = channel_store
        self.telegram = TelegramClient(
            "bets_forward_session",
            settings.telegram_api_id,
            settings.telegram_api_hash,
        )
        self._album_buffer: dict[int, list[Message]] = defaultdict(list)
        self._album_tasks: dict[int, asyncio.Task] = {}

    async def start(self) -> None:
        """Conecta ao Telegram e passa a escutar novos posts.

        Assume que o bot do Discord já foi iniciado externamente
        (para permitir registrar cogs antes do sync dos slash commands).
        """
        self.settings.temp_dir.mkdir(parents=True, exist_ok=True)
        await self.telegram.start(phone=self.settings.telegram_phone)

        # Garante que Telethon conheça as entities já persistidas.
        await self._warm_up_entities()

        @self.telegram.on(events.NewMessage())
        async def handler(event: events.NewMessage.Event) -> None:
            await self._handle_message(event.message)

        count = await self.store.count()
        print(
            f"Bridge pronta. Monitorando {count} canal(is) do Telegram "
            f"(limite {self.store.max_channels}). "
            f"Destino Discord: {self.settings.discord_destination_channel_id}."
        )

        await self.telegram.run_until_disconnected()

    async def _warm_up_entities(self) -> None:
        ids = await self.store.ids()
        for channel_id in ids:
            try:
                await self.telegram.get_input_entity(channel_id)
            except Exception as error:  # noqa: BLE001
                print(
                    f"Aviso: não consegui resolver entity para {channel_id}: {error}. "
                    "Talvez a conta não tenha acesso ao canal."
                )

    # ------------------------------------------------------------------
    # API usada pelos comandos slash do Discord
    # ------------------------------------------------------------------

    async def resolve_channel(self, raw: str) -> tuple[int, str, str | None]:
        """Resolve o input do usuário para (telegram_id, título, username).

        Aceita:
        - @username / username;
        - https://t.me/username, http://t.me/username, t.me/username;
        - ID numérico (positivo ou negativo, com ou sem prefixo -100).

        Levanta `ValueError` se o input não for reconhecido e propaga
        exceções do Telethon (por ex. `ChannelPrivateError`) caso a
        conta não tenha acesso ao canal.
        """
        candidate = self._parse_channel_input(raw)
        entity = await self.telegram.get_entity(candidate)
        entity_id = getattr(entity, "id", None)
        if entity_id is None:
            raise ValueError(f"Não consegui obter ID para {raw!r}.")

        # Normaliza IDs de canais/megagrupos para o formato -100...
        # que é o que o handler de eventos vê em `message.chat_id`.
        if getattr(entity, "megagroup", False) or getattr(entity, "broadcast", False):
            telegram_id = int(f"-100{entity_id}")
        elif hasattr(entity, "megagroup") or hasattr(entity, "broadcast"):
            telegram_id = int(f"-100{entity_id}")
        else:
            telegram_id = int(entity_id)

        title = (
            getattr(entity, "title", None)
            or getattr(entity, "first_name", None)
            or str(telegram_id)
        )
        username = getattr(entity, "username", None) or None
        return telegram_id, title, username

    @staticmethod
    def _parse_channel_input(raw: str) -> str | int:
        text = (raw or "").strip()
        if not text:
            raise ValueError("Informe um canal do Telegram.")

        # IDs numéricos (podem vir como -100..., -..., ou positivos).
        if text.lstrip("-").isdigit():
            return int(text)

        # Links t.me — normaliza para username.
        lowered = text.lower()
        for prefix in ("https://t.me/", "http://t.me/", "t.me/"):
            if lowered.startswith(prefix):
                text = text[len(prefix) :]
                break

        text = text.lstrip("@").strip("/")
        if "/" in text:
            # Ex.: username/123 (link para mensagem) — pega só o username.
            text = text.split("/", 1)[0]

        if text.lower().startswith("joinchat") or text.startswith("+"):
            raise ValueError(
                "Convites privados (t.me/+... ou joinchat) não são suportados. "
                "Entre no canal com a conta do Telegram antes e depois use o ID."
            )

        if not _USERNAME_RE.match(text):
            raise ValueError(
                f"Não reconheci {raw!r} como username ou ID de canal do Telegram."
            )
        return text

    # ------------------------------------------------------------------
    # Recebimento de mensagens do Telegram
    # ------------------------------------------------------------------

    async def _handle_message(self, message: Message) -> None:
        chat_id = self._resolve_chat_id(message)
        if chat_id is None:
            return
        if not await self.store.contains(chat_id):
            return

        if message.grouped_id:
            await self._buffer_album_message(message)
            return

        await self._forward_messages([message], chat_id)

    async def _buffer_album_message(self, message: Message) -> None:
        group_id = message.grouped_id
        self._album_buffer[group_id].append(message)

        existing = self._album_tasks.pop(group_id, None)
        if existing:
            existing.cancel()

        self._album_tasks[group_id] = asyncio.create_task(
            self._flush_album(group_id, message.chat_id)
        )

    async def _flush_album(self, group_id: int, chat_id: int) -> None:
        try:
            await asyncio.sleep(self.ALBUM_DELAY_SECONDS)
        except asyncio.CancelledError:
            return
        messages = sorted(
            self._album_buffer.pop(group_id, []),
            key=lambda item: item.id,
        )
        self._album_tasks.pop(group_id, None)
        if messages:
            await self._forward_messages(messages, chat_id)

    async def _forward_messages(self, messages: list[Message], chat_id: int) -> None:
        discord_channel_id = self.settings.discord_destination_channel_id
        primary = messages[0]

        chat = await primary.get_chat()
        channel_label = getattr(chat, "title", None) or str(chat_id)
        sender = await primary.get_sender()
        author = (
            getattr(sender, "title", None)
            or getattr(sender, "first_name", None)
            or "Canal"
        )

        text_parts: list[str] = []
        for message in messages:
            if message.message:
                text_parts.append(
                    telegram_entities_to_markdown(message.message, message.entities)
                )

        body = "\n".join(part for part in text_parts if part.strip())
        header = f"**{channel_label}**"
        content = f"{header}\n\n{body}".strip() if body else header

        embed = discord.Embed(color=discord.Color.blurple())
        embed.set_author(name=str(author))
        embed.timestamp = primary.date.replace(tzinfo=timezone.utc)
        if getattr(chat, "username", None):
            embed.add_field(
                name="Telegram",
                value=f"https://t.me/{chat.username}/{primary.id}",
                inline=False,
            )

        downloaded_files: list[Path] = []
        for message in messages:
            if not message.media:
                continue
            downloaded = await self.telegram.download_media(
                message,
                file=self.settings.temp_dir,
            )
            if downloaded:
                downloaded_files.append(Path(downloaded))

        outgoing = OutgoingMessage(
            content=content,
            files=downloaded_files,
            embed=embed,
        )

        try:
            await self.discord.send(discord_channel_id, outgoing)
            print(f"Encaminhada mensagem {primary.id} de {channel_label} -> Discord")
        finally:
            for path in downloaded_files:
                path.unlink(missing_ok=True)

    @staticmethod
    def _resolve_chat_id(message: Message) -> int | None:
        return message.chat_id
