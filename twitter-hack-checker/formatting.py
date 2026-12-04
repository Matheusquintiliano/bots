"""
Formatação da resposta como embed do Discord — replica o visual do bot do Telegram.
"""

from __future__ import annotations

import discord

from analyzer import Verdict


CLEAN_COLOR = discord.Color.from_rgb(64, 200, 120)   # verde
SUSPECT_COLOR = discord.Color.from_rgb(230, 165, 40)  # laranja
INFO_COLOR = discord.Color.from_rgb(90, 130, 200)     # azul (modo heurística)

# Limites reais de embed do Discord:
#   field.value  -> 1024 chars
#   description  -> 4096 chars
#   embed total  -> 6000 chars
# Deixamos folga de 50 chars por segurança / margem de emojis unicode.
FIELD_VALUE_MAX = 1024
FIELD_VALUE_SAFE = FIELD_VALUE_MAX - 50


def build_verdict_embed(verdict: Verdict, provider_name: str) -> discord.Embed:
    if verdict.total == 0:
        return _empty_embed(verdict.handle)

    if verdict.used_source_analysis:
        return _build_source_embed(verdict, provider_name)
    return _build_heuristic_embed(verdict, provider_name)


# ---------------------------------------------------------------------------
# Helper: monta um field value respeitando o limite de 1024 chars
# ---------------------------------------------------------------------------


def _fit_lines(
    lines: list[str],
    overflow_template: str = "…e mais {n} item(ns) omitido(s).",
    limit: int = FIELD_VALUE_SAFE,
) -> str:
    """
    Concatena `lines` com '\\n', mas para quando estiver perto do `limit`.
    Se sobrar linhas, adiciona um sufixo tipo "…e mais N item(ns)".
    Nunca devolve string maior que `limit`.
    """
    if not lines:
        return "—"

    included: list[str] = []
    used = 0
    for i, line in enumerate(lines):
        # +1 pelo '\n' que separa do próximo (exceto na primeira)
        addition = len(line) + (1 if included else 0)
        remaining = len(lines) - i

        # Reserva espaço pra frase de overflow caso ainda sobrem linhas depois desta
        if remaining > 1:
            reserve = len(overflow_template.format(n=remaining - 1)) + 1
        else:
            reserve = 0

        if used + addition + reserve > limit:
            # Não cabe. Adiciona overflow com contagem do restante.
            omitted = len(lines) - len(included)
            if omitted > 0:
                overflow = overflow_template.format(n=omitted)
                if included:
                    return "\n".join(included) + "\n" + overflow
                # linha atual já é maior que o limite sozinha: trunca ela mesma
                truncated = line[: limit - len(overflow) - 4] + "…"
                return truncated + "\n" + overflow
            break

        included.append(line)
        used += addition

    return "\n".join(included) if included else "—"


# ---------------------------------------------------------------------------
# Embed com análise real de sources
# ---------------------------------------------------------------------------


def _build_source_embed(verdict: Verdict, provider_name: str) -> discord.Embed:
    color = CLEAN_COLOR if verdict.is_clean else SUSPECT_COLOR

    embed = discord.Embed(
        title=f"🔎  @{verdict.handle} — Últimos {verdict.total} tweets",
        color=color,
        url=f"https://x.com/{verdict.handle}",
    )

    # Bloco de sources
    source_lines = [
        f"{'✅' if s.is_standard else '⚠️'} **{s.label}** ({s.count}x)"
        for s in verdict.sources
    ]
    embed.add_field(
        name="Sources",
        value=_fit_lines(
            source_lines,
            overflow_template="…e mais {n} source(s) omitido(s).",
        ),
        inline=False,
    )

    # Bloco de tweets suspeitos (se houver)
    if verdict.suspicious:
        susp_lines = [
            f"⚠️ **{item.reason}:** [\"{item.snippet.replace('`', chr(39))}\"]({item.url})"
            for item in verdict.suspicious
        ]
        embed.add_field(
            name=f"🚨 SUSPICIOUS ({verdict.unusual_count})",
            value=_fit_lines(
                susp_lines,
                overflow_template="…e mais {n} tweet(s) fora do padrão.",
            ),
            inline=False,
        )
    else:
        embed.add_field(
            name="\u200b",
            value="✅ **Todas as fontes parecem normais.**",
            inline=False,
        )

    embed.add_field(
        name="⚡ Verdict",
        value=verdict.verdict_line[:FIELD_VALUE_MAX],
        inline=False,
    )
    embed.set_footer(text=f"provider: {provider_name} • análise por sourceLabel")
    return embed


# ---------------------------------------------------------------------------
# Embed heurístico (sem source)
# ---------------------------------------------------------------------------


def _build_heuristic_embed(verdict: Verdict, provider_name: str) -> discord.Embed:
    color = CLEAN_COLOR if verdict.is_clean else SUSPECT_COLOR

    embed = discord.Embed(
        title=f"🔎  @{verdict.handle} — Últimos {verdict.total} tweets",
        color=color,
        url=f"https://x.com/{verdict.handle}",
        description=(
            "⚠️ Modo **content-only** — o campo `source` do tweet não está disponível "
            "neste provider. Análise baseada em padrões de conteúdo, não no cliente "
            "que postou. Menos preciso que o bot original."
        ),
    )

    if verdict.heuristic_flags:
        flag_lines = [f"• {flag}" for flag in verdict.heuristic_flags]
        embed.add_field(
            name="Sinais detectados",
            value=_fit_lines(
                flag_lines,
                overflow_template="…e mais {n} sinal(is) omitido(s).",
            ),
            inline=False,
        )
    else:
        embed.add_field(
            name="Sinais detectados",
            value="Nenhum sinal heurístico disparou.",
            inline=False,
        )

    if verdict.suspicious:
        susp_lines = [
            f"⚠️ **{item.reason}:** [\"{item.snippet.replace('`', chr(39))}\"]({item.url})"
            for item in verdict.suspicious
        ]
        embed.add_field(
            name=f"🚨 Tweets suspeitos ({verdict.unusual_count})",
            value=_fit_lines(
                susp_lines,
                overflow_template="…e mais {n} tweet(s) suspeito(s).",
            ),
            inline=False,
        )

    embed.add_field(
        name="⚡ Verdict",
        value=verdict.verdict_line[:FIELD_VALUE_MAX],
        inline=False,
    )
    embed.set_footer(
        text=f"provider: {provider_name} • heurística por conteúdo (source indisponível)"
    )
    return embed


# ---------------------------------------------------------------------------


def _empty_embed(handle: str) -> discord.Embed:
    embed = discord.Embed(
        title=f"🔎  @{handle}",
        color=INFO_COLOR,
        description="Nenhum tweet público encontrado para analisar.",
        url=f"https://x.com/{handle}",
    )
    return embed
