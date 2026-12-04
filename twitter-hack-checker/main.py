"""
Checker Bot — analisa uma conta do X/Twitter contra sinais de invasão.

Comando: /check <@usuario | URL do perfil>

Suporta dois modos:
  1) fxtwitter (padrão, sem config)  → heurística por conteúdo
  2) twscrape  (opcional)            → análise real por sourceLabel

Configuração via .env:
  DISCORD_TOKEN=...
  TWEETS_TO_ANALYZE=20
  USE_TWSCRAPE=false
  TWSCRAPE_ACCOUNTS_DB=accounts.db
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
import traceback
from pathlib import Path

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

from analyzer import analyze_content_only, analyze_with_sources
from formatting import build_verdict_embed
from providers import FxTwitterProvider, TweetProvider


ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
TWEETS_TO_ANALYZE = max(int(os.getenv("TWEETS_TO_ANALYZE", "20") or "20"), 5)
USE_TWSCRAPE = os.getenv("USE_TWSCRAPE", "false").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
TWSCRAPE_ACCOUNTS_DB = os.getenv(
    "TWSCRAPE_ACCOUNTS_DB", str(ROOT / "accounts.db")
).strip()


def _fatal(msg: str) -> None:
    print(f"[checker] ERRO: {msg}", file=sys.stderr)
    sys.exit(1)


if not DISCORD_TOKEN:
    _fatal("DISCORD_TOKEN ausente em .env")


# ---------------------------------------------------------------------------
# Extração de handle a partir do input do usuário
# ---------------------------------------------------------------------------

_HANDLE_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:x\.com|twitter\.com)/@?([A-Za-z0-9_]{1,15})",
    re.IGNORECASE,
)
_HANDLE_PLAIN_RE = re.compile(r"^@?([A-Za-z0-9_]{1,15})$")


def extract_handle(raw: str) -> str | None:
    text = (raw or "").strip()
    if not text:
        return None
    m = _HANDLE_URL_RE.search(text)
    if m:
        return m.group(1)
    m = _HANDLE_PLAIN_RE.match(text)
    if m:
        return m.group(1)
    return None


# ---------------------------------------------------------------------------
# Bot
# ---------------------------------------------------------------------------


class CheckerBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        super().__init__(command_prefix="!", intents=intents)
        self.http_session: aiohttp.ClientSession | None = None
        self.provider: TweetProvider | None = None
        self.provider_error: str | None = None

    async def setup_hook(self) -> None:
        self.http_session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=30)
        )

        if USE_TWSCRAPE:
            try:
                from providers import TwscrapeProvider

                if not Path(TWSCRAPE_ACCOUNTS_DB).exists():
                    self.provider_error = (
                        f"USE_TWSCRAPE=true, mas o arquivo de contas "
                        f"'{TWSCRAPE_ACCOUNTS_DB}' não existe. "
                        f"Rode `twscrape add_accounts` antes."
                    )
                    print(f"[checker] {self.provider_error}")
                    print("[checker] caindo para provider fxtwitter (heurístico).")
                    self.provider = FxTwitterProvider(self.http_session)
                else:
                    self.provider = TwscrapeProvider(TWSCRAPE_ACCOUNTS_DB)
                    print(
                        "[checker] provider ativo: twscrape "
                        f"(source real, contas em {TWSCRAPE_ACCOUNTS_DB})"
                    )
            except ImportError:
                self.provider_error = (
                    "USE_TWSCRAPE=true, mas twscrape não está instalado. "
                    "Rode `pip install twscrape` ou remova a flag."
                )
                print(f"[checker] {self.provider_error}")
                print("[checker] caindo para provider fxtwitter (heurístico).")
                self.provider = FxTwitterProvider(self.http_session)
        else:
            self.provider = FxTwitterProvider(self.http_session)
            print("[checker] provider ativo: fxtwitter (heurístico, sem source)")

    async def close(self) -> None:
        if self.http_session is not None and not self.http_session.closed:
            await self.http_session.close()
        await super().close()


bot = CheckerBot()


# ---------------------------------------------------------------------------
# Slash command /check
# ---------------------------------------------------------------------------


@bot.tree.command(
    name="check",
    description="Analisa uma conta do X/Twitter contra sinais de invasão.",
)
@app_commands.describe(
    account="Handle da conta (@usuario) ou URL do perfil (x.com/usuario)"
)
async def check_cmd(interaction: discord.Interaction, account: str) -> None:
    handle = extract_handle(account)
    if handle is None:
        await interaction.response.send_message(
            "Handle inválido. Use `@usuario` ou uma URL tipo `https://x.com/usuario`.",
            ephemeral=True,
        )
        return

    # Defer não-ephemeral: a resposta final aparece pra todo mundo no canal,
    # igual o bot do Telegram.
    await interaction.response.defer()

    if bot.provider is None:
        await interaction.followup.send(
            "Bot ainda inicializando. Tenta de novo em alguns segundos.",
            ephemeral=True,
        )
        return

    try:
        # Timeout duro de 45s pra nunca deixar o Discord "pensando" pra sempre.
        tweets = await asyncio.wait_for(
            bot.provider.fetch_recent(handle, count=TWEETS_TO_ANALYZE),
            timeout=45.0,
        )
    except asyncio.TimeoutError:
        await interaction.followup.send(
            f"⏱️ Consulta a **@{handle}** demorou mais que 45s. "
            f"Provavelmente rate-limit ou cookies expirados. "
            f"Use `/checker_status` pra ver o estado do provider.",
            ephemeral=True,
        )
        return
    except LookupError as e:
        await interaction.followup.send(f"❌ {e}", ephemeral=True)
        return
    except Exception as e:
        traceback.print_exc()
        await interaction.followup.send(
            f"⚠️ Falha ao consultar tweets de **@{handle}**: `{e}`",
            ephemeral=True,
        )
        return

    if not tweets:
        await interaction.followup.send(
            f"Nenhum tweet público recente encontrado em **@{handle}**.",
            ephemeral=True,
        )
        return

    if bot.provider.supports_source:
        verdict = analyze_with_sources(handle, tweets)
    else:
        verdict = analyze_content_only(handle, tweets)

    embed = build_verdict_embed(verdict, bot.provider.name)
    await interaction.followup.send(embed=embed)


# ---------------------------------------------------------------------------
# Slash command /status
# ---------------------------------------------------------------------------


@bot.tree.command(
    name="checker_status",
    description="Mostra qual provider de tweets o bot está usando.",
)
async def status_cmd(interaction: discord.Interaction) -> None:
    if bot.provider is None:
        await interaction.response.send_message(
            "Bot ainda inicializando.", ephemeral=True
        )
        return

    lines = [
        f"**Provider ativo:** `{bot.provider.name}`",
        f"**Análise de source real:** {'sim ✅' if bot.provider.supports_source else 'não ❌ (heurístico)'}",
        f"**Tweets por consulta:** {TWEETS_TO_ANALYZE}",
    ]

    # Stats do pool twscrape (quando aplicável)
    if bot.provider.supports_source:
        try:
            pool_api = getattr(bot.provider, "_api", None)
            if pool_api is not None and hasattr(pool_api, "pool"):
                stats = await pool_api.pool.stats()
                lines.append("")
                lines.append("**Pool de contas do X:**")
                lines.append(
                    f"  • total: `{stats.get('total', 0)}` "
                    f"• ativas: `{stats.get('active', 0)}` "
                    f"• inativas: `{stats.get('inactive', 0)}`"
                )
                if stats.get("active", 0) == 0:
                    lines.append(
                        "  ⚠️ **Nenhuma conta ativa** — cookies provavelmente "
                        "expiraram. Refaça o setup_twscrape.py."
                    )
        except Exception as exc:
            lines.append(f"\n_(não consegui ler stats do pool: `{exc}`)_")

    if bot.provider_error:
        lines.append(f"\n⚠️ Aviso de inicialização: {bot.provider_error}")

    await interaction.response.send_message("\n".join(lines), ephemeral=True)


# ---------------------------------------------------------------------------
# Startup
# ---------------------------------------------------------------------------


@bot.event
async def on_ready() -> None:
    try:
        synced = await bot.tree.sync()
        print(f"[checker] {len(synced)} slash command(s) sincronizado(s).")
    except Exception as exc:
        print(f"[checker] Falha ao sincronizar comandos: {exc}")

    print(f"[checker] Online como {bot.user} (id={bot.user.id if bot.user else '?'}).")


def main() -> None:
    try:
        bot.run(DISCORD_TOKEN)
    except discord.LoginFailure:
        _fatal("token do Discord inválido. Confira DISCORD_TOKEN no .env.")
    except KeyboardInterrupt:
        print("\n[checker] Encerrado.")


if __name__ == "__main__":
    main()
