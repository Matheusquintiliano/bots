"""Bot Discord com slash commands pra gerenciar a watchlist.

Comandos:
    /watch    url:<url> [interval:<segundos>]
    /unwatch  url:<url>
    /list
    /check    url:<url>          -> força checagem imediata
    /interval url:<url> seconds:<n>
    /pause    url:<url>
    /resume   url:<url>
"""
from __future__ import annotations

import logging
import re
from urllib.parse import urlparse

import discord
from discord import app_commands
from typing import Literal

from . import blacklist
from .config import Settings, load_settings
from .db import Database
from .watcher import Watcher


log = logging.getLogger(__name__)


def _is_valid_url(url: str) -> bool:
    try:
        p = urlparse(url)
        return p.scheme in ("http", "https") and bool(p.netloc)
    except Exception:
        return False


def _normalize_url(url: str) -> str:
    return url.strip().rstrip("/")


class WatchdogBot(discord.Client):
    def __init__(self, settings: Settings) -> None:
        intents = discord.Intents.default()
        super().__init__(intents=intents)
        self.settings = settings
        self.tree = app_commands.CommandTree(self)
        self.db = Database(settings.db_path)
        self.watcher = Watcher(
            db=self.db,
            webhook_url=settings.webhook_url,
            user_agent=settings.user_agent,
            http_timeout=settings.http_timeout,
            min_interval=settings.min_interval_seconds,
            notify_on_failure=settings.notify_on_failure,
        )
        self._register_commands()

    async def setup_hook(self) -> None:
        await self.watcher.start()
        if self.settings.guild_id:
            guild = discord.Object(id=int(self.settings.guild_id))
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            log.info("Sync %d comandos na guild %s", len(synced), self.settings.guild_id)
        else:
            synced = await self.tree.sync()
            log.info("Sync %d comandos globalmente (pode demorar até 1h)", len(synced))

    async def close(self) -> None:
        await self.watcher.stop()
        await super().close()

    async def on_ready(self) -> None:
        log.info("Bot conectado como %s (id=%s)", self.user, self.user.id if self.user else "?")

    # ---------- commands ----------

    def _register_commands(self) -> None:
        tree = self.tree
        settings = self.settings

        @tree.command(name="watch", description="Adiciona uma URL na watchlist")
        @app_commands.describe(
            url="URL completa começando com http:// ou https://",
            interval="Intervalo em segundos entre checagens (opcional)",
            mode="'text' (padrão, extrai texto visível) ou 'raw' (HTML bruto)",
            selector="CSS selector opcional pra monitorar só um pedaço (ex: 'main article')",
        )
        async def watch_cmd(
            interaction: discord.Interaction,
            url: str,
            interval: int | None = None,
            mode: Literal["text", "raw"] = "text",
            selector: str | None = None,
        ) -> None:
            url = _normalize_url(url)
            if not _is_valid_url(url):
                await interaction.response.send_message(
                    "❌ URL inválida. Use http:// ou https://", ephemeral=True
                )
                return
            # ------- BLACKLIST -------
            hit = blacklist.check(url)
            if hit is not None:
                await interaction.response.send_message(
                    blacklist.format_rejection(hit),
                    ephemeral=True,
                )
                return
            if self.db.get_by_url(url):
                await interaction.response.send_message(
                    "⚠️ URL já está na watchlist.", ephemeral=True
                )
                return
            iv = max(interval or settings.default_interval_seconds, settings.min_interval_seconds)
            w = self.db.add_watch(
                url, iv,
                added_by=str(interaction.user.id),
                mode=mode,
                selector=selector,
            )
            self.watcher.add(w)
            extra = ""
            if selector:
                extra += f" — seletor: `{selector}`"
            if mode != "text":
                extra += f" — modo: `{mode}`"
            await interaction.response.send_message(
                f"✅ Adicionado `{url}` — checando a cada **{iv}s**{extra}.",
                ephemeral=False,
            )

        @tree.command(name="unwatch", description="Remove uma URL da watchlist")
        @app_commands.describe(url="URL exata que está na watchlist")
        async def unwatch_cmd(interaction: discord.Interaction, url: str) -> None:
            url = _normalize_url(url)
            w = self.db.get_by_url(url)
            if not w:
                await interaction.response.send_message(
                    "❌ URL não encontrada.", ephemeral=True
                )
                return
            self.watcher.remove(w.id)
            self.db.remove_watch(url)
            await interaction.response.send_message(f"🗑️ Removido `{url}`.")

        @tree.command(name="list", description="Lista todas as URLs monitoradas")
        async def list_cmd(interaction: discord.Interaction) -> None:
            watches = self.db.list_all()
            if not watches:
                await interaction.response.send_message(
                    "📭 Watchlist vazia. Use `/watch` pra adicionar.",
                    ephemeral=True,
                )
                return
            lines = []
            for w in watches:
                status = "🟢" if w.enabled else "⏸️"
                last = "nunca" if not w.last_changed else f"<t:{w.last_changed}:R>"
                mode_tag = f" [{w.mode}]" if w.mode != "text" else ""
                sel_tag = f" @`{w.selector}`" if w.selector else ""
                lines.append(
                    f"{status} `{w.url}`{mode_tag}{sel_tag} — {w.interval_sec}s — última mudança: {last}"
                )
            content = "\n".join(lines)
            if len(content) > 1900:
                content = content[:1900] + "\n… (truncado)"
            await interaction.response.send_message(content, ephemeral=True)

        @tree.command(name="check", description="Força uma checagem imediata")
        @app_commands.describe(url="URL exata na watchlist")
        async def check_cmd(interaction: discord.Interaction, url: str) -> None:
            url = _normalize_url(url)
            if not self.db.get_by_url(url):
                await interaction.response.send_message(
                    "❌ URL não encontrada.", ephemeral=True
                )
                return
            await interaction.response.defer(ephemeral=True)
            changed, msg = await self.watcher.check_now(url)
            if changed:
                await interaction.followup.send(
                    "🔔 Mudança detectada! (postado no webhook)", ephemeral=True
                )
            else:
                await interaction.followup.send(
                    "✅ Checado — nada mudou.", ephemeral=True
                )

        @tree.command(name="interval", description="Muda o intervalo de checagem")
        @app_commands.describe(url="URL", seconds="Novo intervalo em segundos")
        async def interval_cmd(
            interaction: discord.Interaction, url: str, seconds: int
        ) -> None:
            url = _normalize_url(url)
            if seconds < settings.min_interval_seconds:
                await interaction.response.send_message(
                    f"❌ Intervalo mínimo é {settings.min_interval_seconds}s.",
                    ephemeral=True,
                )
                return
            if not self.db.set_interval(url, seconds):
                await interaction.response.send_message(
                    "❌ URL não encontrada.", ephemeral=True
                )
                return
            w = self.db.get_by_url(url)
            if w:
                self.watcher.reschedule(w)
            await interaction.response.send_message(
                f"⏱️ `{url}` agora é checada a cada **{seconds}s**."
            )

        @tree.command(name="pause", description="Pausa a checagem de uma URL")
        @app_commands.describe(url="URL")
        async def pause_cmd(interaction: discord.Interaction, url: str) -> None:
            url = _normalize_url(url)
            w = self.db.get_by_url(url)
            if not w:
                await interaction.response.send_message(
                    "❌ URL não encontrada.", ephemeral=True
                )
                return
            self.db.set_enabled(url, False)
            self.watcher.remove(w.id)
            await interaction.response.send_message(f"⏸️ Pausado `{url}`.")

        @tree.command(name="resume", description="Retoma a checagem de uma URL")
        @app_commands.describe(url="URL")
        async def resume_cmd(interaction: discord.Interaction, url: str) -> None:
            url = _normalize_url(url)
            self.db.set_enabled(url, True)
            w = self.db.get_by_url(url)
            if not w:
                await interaction.response.send_message(
                    "❌ URL não encontrada.", ephemeral=True
                )
                return
            self.watcher.add(w)
            await interaction.response.send_message(f"▶️ Retomado `{url}`.")

        @tree.command(
            name="blacklist",
            description="Lista sites que não podem ser monitorados e por quê",
        )
        async def blacklist_cmd(interaction: discord.Interaction) -> None:
            rules = blacklist.list_all()
            # Discord limita mensagem em 2000 chars → mando um resumo primeiro,
            # detalhes em followup se couber
            lines = [
                "🚫 **Sites conhecidos que não funcionam** "
                f"(*{len(rules)} categorias*)",
                "",
                "Use `/watch` mesmo assim e o bot te mostra o motivo e a alternativa.",
                "",
            ]
            for r in rules:
                # mostra até 3 domínios de exemplo por regra
                sample = ", ".join(f"`{d}`" for d in r.domains[:3])
                more = f" *(+{len(r.domains) - 3})*" if len(r.domains) > 3 else ""
                lines.append(f"• **{r.name}** — {sample}{more}")
            content = "\n".join(lines)
            if len(content) > 1900:
                content = content[:1900] + "\n… (truncado)"
            await interaction.response.send_message(content, ephemeral=True)


def main() -> None:
    settings = load_settings()
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    # silencia log-spam de bibliotecas: só mostra warnings/erros delas
    for noisy in ("apscheduler", "apscheduler.executors.default",
                  "apscheduler.scheduler", "discord", "discord.http",
                  "discord.gateway", "discord.client"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    bot = WatchdogBot(settings)
    bot.run(settings.bot_token, log_handler=None)


if __name__ == "__main__":
    main()
