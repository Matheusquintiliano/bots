"""Blacklist de sites que sabemos que não funcionam.

Objetivo: quando um usuário tenta `/watch` num site que não vai dar certo,
rejeita com uma explicação clara e sugere alternativa. Evita frustração de
"adicionei mas não recebo nada".

Como editar:
    - Cada regra é um `BlacklistRule` com `domains` (lista de hostnames).
    - Match é por hostname exato OU subdomínio (`x.com` bate em `www.x.com`).
    - `allow_if_matches` (regex) permite abrir exceção pra caminhos específicos
      dentro de um domínio blacklistado (ex: liberar `.json` do reddit).
    - `reason` e `alternative` viram texto na resposta do bot no Discord.

Pra desativar uma regra, comenta ela na lista `BLACKLIST` no final do arquivo.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlparse


@dataclass
class BlacklistRule:
    name: str
    reason: str
    domains: list[str] = field(default_factory=list)
    alternative: str | None = None
    allow_if_matches: re.Pattern | None = None


@dataclass
class BlacklistHit:
    rule: BlacklistRule
    matched_domain: str


# ============================================================================
#  REGRAS
# ============================================================================

_RULES: list[BlacklistRule] = [
    # ------------------------------------------------------------------------
    # Geo-bloqueio (US-only)
    # ------------------------------------------------------------------------
    BlacklistRule(
        name="Corretoras dos EUA",
        reason=(
            "Corretoras americanas (Robinhood, Schwab, Fidelity, E*TRADE, "
            "TD Ameritrade, Vanguard) bloqueiam IPs fora dos EUA. Não dá pra "
            "monitorar de uma VPS/PC no Brasil."
        ),
        domains=[
            "robinhood.com", "schwab.com", "fidelity.com",
            "etrade.com", "etradefinancial.com", "tdameritrade.com",
            "vanguard.com", "merrilledge.com",
        ],
        alternative=(
            "Rode o bot numa VPS nos EUA (Oracle Free Tier `US-East-Ashburn`, "
            "AWS `us-east-1`, DigitalOcean NYC)."
        ),
    ),

    # ------------------------------------------------------------------------
    # Redes sociais com anti-bot / login obrigatório
    # ------------------------------------------------------------------------
    BlacklistRule(
        name="Twitter / X",
        reason=(
            "Twitter/X bloqueou scraping em 2023. Sem login retorna página vazia; "
            "com login, banimento rápido."
        ),
        domains=["twitter.com", "x.com", "t.co", "mobile.twitter.com"],
        alternative=(
            "API oficial paga do X, ou mirrors tipo Nitter (instáveis)."
        ),
    ),
    BlacklistRule(
        name="Meta (Instagram, Facebook, Threads, WhatsApp)",
        reason=(
            "Meta exige login pra qualquer feed e bloqueia bots agressivamente. "
            "Mesmo com Chrome UA, retorna página de login."
        ),
        domains=[
            "instagram.com", "facebook.com", "fb.com", "fb.watch",
            "threads.net", "messenger.com", "whatsapp.com",
        ],
        alternative=(
            "Meta Graph API (requer conta Business + aprovação de app)."
        ),
    ),
    BlacklistRule(
        name="LinkedIn",
        reason=(
            "LinkedIn tem um dos anti-bots mais agressivos da internet. "
            "Requer login pra praticamente tudo."
        ),
        domains=["linkedin.com", "lnkd.in"],
        alternative="LinkedIn Marketing API (parceria empresarial).",
    ),
    BlacklistRule(
        name="TikTok",
        reason=(
            "TikTok exige execução de JavaScript pesado (Playwright) e tem "
            "anti-bot. HTML estático é inútil."
        ),
        domains=["tiktok.com"],
        alternative="TikTok Research API (limitada, requer aprovação).",
    ),

    # ------------------------------------------------------------------------
    # Streaming (login + conteúdo personalizado)
    # ------------------------------------------------------------------------
    BlacklistRule(
        name="Serviços de streaming",
        reason=(
            "Netflix, Prime, Disney+, HBO Max, Spotify etc. exigem login e "
            "servem catálogos personalizados. Sem sessão, só aparece página de marketing."
        ),
        domains=[
            "netflix.com", "primevideo.com",
            "disneyplus.com", "hbomax.com", "max.com", "hulu.com",
            "paramountplus.com", "spotify.com",
            "globoplay.globo.com", "starplus.com", "crunchyroll.com",
        ],
        alternative=(
            "Feeds RSS do JustWatch (BR) ou New On Netflix pra monitorar catálogo."
        ),
    ),

    # ------------------------------------------------------------------------
    # Bancos e fintechs (login + 2FA)
    # ------------------------------------------------------------------------
    BlacklistRule(
        name="Bancos e fintechs",
        reason=(
            "Áreas de banco/fintech exigem login + 2FA + às vezes certificado. "
            "O bot não tem sessão."
        ),
        domains=[
            # BR
            "itau.com.br", "bradesco.com.br", "santander.com.br",
            "caixa.gov.br", "bb.com.br", "nubank.com.br", "inter.co",
            "picpay.com", "c6bank.com.br", "xpi.com.br", "xp.com.br",
            "rico.com.vc", "clear.com.br", "modalmais.com.br",
            "bancointer.com.br", "next.me", "willbank.com.br",
            # global
            "paypal.com", "wise.com", "revolut.com", "n26.com", "stripe.com",
        ],
        alternative=(
            "Open Finance / Open Banking APIs (requer registro no Banco Central)."
        ),
    ),

    # ------------------------------------------------------------------------
    # Reddit HTML (permite .json)
    # ------------------------------------------------------------------------
    BlacklistRule(
        name="Reddit (páginas HTML)",
        reason=(
            "As páginas HTML do Reddit têm anti-bot que serve conteúdo cache stale "
            "ou página quase vazia pra User-Agents automatizados."
        ),
        domains=[
            "reddit.com", "www.reddit.com",
            "old.reddit.com", "new.reddit.com", "np.reddit.com",
        ],
        alternative=(
            "Use a versão `.json` — funciona sem auth e sem anti-bot:\n"
            "• Subreddit: `https://www.reddit.com/r/programming/new.json`\n"
            "• Usuário:   `https://www.reddit.com/user/<nome>/submitted.json`\n"
            "• Comentários: `https://www.reddit.com/r/programming/comments.json`"
        ),
        allow_if_matches=re.compile(r"\.json(\?|$)"),
    ),

    # ------------------------------------------------------------------------
    # YouTube páginas HTML (permite RSS feeds)
    # ------------------------------------------------------------------------
    BlacklistRule(
        name="YouTube (páginas de vídeo/canal)",
        reason=(
            "Páginas de vídeo/canal do YouTube são SPAs pesadas. Título, views, "
            "comentários vêm por JavaScript depois do load — o bot não vê."
        ),
        domains=[
            "youtube.com", "youtu.be",
            "m.youtube.com", "music.youtube.com",
        ],
        alternative=(
            "Use os RSS feeds oficiais do YouTube (grátis, sem auth):\n"
            "• Canal:    `https://www.youtube.com/feeds/videos.xml?channel_id=UCxxxxxx`\n"
            "• Playlist: `https://www.youtube.com/feeds/videos.xml?playlist_id=PLxxxxxx`\n"
            "Pegue o `channel_id` no HTML fonte da página do canal (Ctrl+U, procura por `channelId`)."
        ),
        allow_if_matches=re.compile(r"/feeds/videos\.xml"),
    ),

    # ------------------------------------------------------------------------
    # Outros gigantes com anti-bot pesado
    # ------------------------------------------------------------------------
    BlacklistRule(
        name="Google Search / Google apps",
        reason=(
            "Google Search retorna captcha pra bots depois de poucas requests. "
            "Gmail/Drive/Calendar exigem login."
        ),
        domains=[
            "google.com", "www.google.com",
            "mail.google.com", "drive.google.com",
            "calendar.google.com", "docs.google.com",
        ],
        alternative=(
            "Use Google APIs (Custom Search JSON API pra busca, Gmail API pra email)."
        ),
    ),
    BlacklistRule(
        name="Discord (páginas do app)",
        reason=(
            "As páginas do app Discord são SPAs autenticadas. Sem sessão, só "
            "aparece a landing page."
        ),
        domains=["discord.com", "discordapp.com"],
        alternative=(
            "Use a API oficial do Discord com bot token (você já tem um bot!)."
        ),
    ),
]


# ============================================================================
#  API pública
# ============================================================================

def check(url: str) -> BlacklistHit | None:
    """Retorna BlacklistHit se a URL bate na blacklist, ou None se pode passar."""
    try:
        parsed = urlparse(url)
    except Exception:
        return None
    host = (parsed.hostname or "").lower()
    if not host:
        return None

    lower_url = url.lower()
    for rule in _RULES:
        for domain in rule.domains:
            d = domain.lower()
            if host == d or host.endswith("." + d):
                # exceção: se a URL bate no allow_if_matches, deixa passar
                if rule.allow_if_matches and rule.allow_if_matches.search(lower_url):
                    return None
                return BlacklistHit(rule=rule, matched_domain=domain)
    return None


def format_rejection(hit: BlacklistHit) -> str:
    r = hit.rule
    parts = [
        f"🚫 **Não é possível monitorar `{r.name}`**",
        "",
        f"**Por quê:** {r.reason}",
    ]
    if r.alternative:
        parts.append("")
        parts.append(f"💡 **Alternativa:** {r.alternative}")
    return "\n".join(parts)


def list_all() -> list[BlacklistRule]:
    """Retorna as regras pra listar no comando /blacklist."""
    return list(_RULES)
