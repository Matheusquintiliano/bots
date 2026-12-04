"""Slash commands do Discord para gerenciar os canais monitorados.

Comandos expostos (sub-comandos do grupo `/canais`):
- `/canais adicionar canal:<@user | t.me/... | ID>`
- `/canais remover canal:<@user | t.me/... | ID>`
- `/canais listar`

Todos exigem que o membro tenha o role configurado em
`DISCORD_MANAGER_ROLE_ID`. O limite de 20 canais é imposto pelo
`ChannelStore`.
"""

from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from channel_store import (
    ChannelAlreadyExists,
    ChannelLimitReached,
    ChannelNotFound,
    ChannelStore,
)
from telegram_listener import TelegramToDiscordBridge


class ChannelManagementCog(commands.Cog):
    def __init__(
        self,
        bot: commands.Bot,
        store: ChannelStore,
        bridge: TelegramToDiscordBridge,
        manager_role_id: int,
    ) -> None:
        self.bot = bot
        self.store = store
        self.bridge = bridge
        self.manager_role_id = manager_role_id

    # ------------------------------------------------------------------
    # Autorização
    # ------------------------------------------------------------------

    def _member_authorized(self, interaction: discord.Interaction) -> bool:
        member = interaction.user
        if not isinstance(member, discord.Member):
            return False
        return any(role.id == self.manager_role_id for role in member.roles)

    async def _reject_unauthorized(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            f"❌ Você precisa do role <@&{self.manager_role_id}> para usar este comando.",
            ephemeral=True,
        )

    # ------------------------------------------------------------------
    # Grupo /canais
    # ------------------------------------------------------------------

    canais = app_commands.Group(
        name="canais",
        description="Gerencia os canais do Telegram monitorados pelo bot.",
    )

    @canais.command(
        name="adicionar",
        description="Adiciona um canal do Telegram à lista de monitorados.",
    )
    @app_commands.describe(
        canal="Username (@canal), link (t.me/canal) ou ID numérico do canal do Telegram.",
    )
    async def adicionar(
        self, interaction: discord.Interaction, canal: str
    ) -> None:
        if not self._member_authorized(interaction):
            await self._reject_unauthorized(interaction)
            return

        await interaction.response.defer(ephemeral=True, thinking=True)

        try:
            telegram_id, title, username = await self.bridge.resolve_channel(canal)
        except ValueError as error:
            await interaction.followup.send(f"❌ {error}", ephemeral=True)
            return
        except Exception as error:  # noqa: BLE001
            await interaction.followup.send(
                f"❌ Não consegui resolver `{canal}` no Telegram: {error}",
                ephemeral=True,
            )
            return

        try:
            channel = await self.store.add(
                telegram_id,
                name=title,
                username=username,
                added_by=interaction.user.id,
            )
        except ChannelAlreadyExists:
            await interaction.followup.send(
                f"⚠️ O canal **{title}** (`{telegram_id}`) já está sendo monitorado.",
                ephemeral=True,
            )
            return
        except ChannelLimitReached as error:
            await interaction.followup.send(f"⚠️ {error}", ephemeral=True)
            return

        total = await self.store.count()
        await interaction.followup.send(
            f"✅ Canal adicionado: {channel.display()}\n"
            f"Agora monitorando **{total}/{self.store.max_channels}** canal(is).",
            ephemeral=True,
        )

    @canais.command(
        name="remover",
        description="Remove um canal da lista de monitorados.",
    )
    @app_commands.describe(
        canal="Username (@canal), link (t.me/canal) ou ID numérico do canal do Telegram.",
    )
    async def remover(
        self, interaction: discord.Interaction, canal: str
    ) -> None:
        if not self._member_authorized(interaction):
            await self._reject_unauthorized(interaction)
            return

        await interaction.response.defer(ephemeral=True, thinking=True)

        # Primeiro tenta parser puro (evita chamar Telegram se for ID).
        try:
            parsed = self.bridge._parse_channel_input(canal)  # noqa: SLF001
        except ValueError as error:
            await interaction.followup.send(f"❌ {error}", ephemeral=True)
            return

        telegram_id: int | None = None
        title: str = canal
        if isinstance(parsed, int):
            telegram_id = parsed
        else:
            # Precisa resolver username -> ID.
            try:
                telegram_id, title, _ = await self.bridge.resolve_channel(canal)
            except Exception as error:  # noqa: BLE001
                await interaction.followup.send(
                    f"❌ Não consegui resolver `{canal}` no Telegram: {error}",
                    ephemeral=True,
                )
                return

        try:
            removed = await self.store.remove(telegram_id)
        except ChannelNotFound:
            await interaction.followup.send(
                f"⚠️ O canal `{telegram_id}` não estava na lista.",
                ephemeral=True,
            )
            return

        total = await self.store.count()
        await interaction.followup.send(
            f"✅ Canal removido: {removed.display()}\n"
            f"Agora monitorando **{total}/{self.store.max_channels}** canal(is).",
            ephemeral=True,
        )

    @canais.command(
        name="listar",
        description="Lista os canais do Telegram atualmente monitorados.",
    )
    async def listar(self, interaction: discord.Interaction) -> None:
        if not self._member_authorized(interaction):
            await self._reject_unauthorized(interaction)
            return

        channels = await self.store.list_channels()
        total = len(channels)

        embed = discord.Embed(
            title="Canais monitorados",
            description=f"**{total}/{self.store.max_channels}** canal(is) na lista.",
            color=discord.Color.blurple(),
        )

        if not channels:
            embed.add_field(
                name="—",
                value="Nenhum canal ainda. Use `/canais adicionar` para começar.",
                inline=False,
            )
        else:
            for index, channel in enumerate(channels, start=1):
                embed.add_field(
                    name=f"{index}. {channel.name or '(sem nome)'}",
                    value=(
                        (f"[@{channel.username}](https://t.me/{channel.username})\n"
                         if channel.username else "")
                        + f"ID: `{channel.telegram_id}`\n"
                        + f"Adicionado em: {channel.added_at}"
                    ),
                    inline=False,
                )

        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup_channel_commands(
    bot: commands.Bot,
    store: ChannelStore,
    bridge: TelegramToDiscordBridge,
    manager_role_id: int,
) -> None:
    """Registra o cog de gerenciamento no bot."""
    await bot.add_cog(
        ChannelManagementCog(
            bot=bot,
            store=store,
            bridge=bridge,
            manager_role_id=manager_role_id,
        )
    )
