"""
Lógica de análise de conta.

Duas rotinas:
- analyze_with_sources:  quando temos `sourceLabel` real (via twscrape).
                          Classifica cada tweet como padrão ou fora-do-padrão.
- analyze_content_only:   quando não temos source (via fxtwitter).
                          Heurística baseada em conteúdo/frequência.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from providers import TweetRecord


# ---------------------------------------------------------------------------
# Allowlist de clientes normais
# ---------------------------------------------------------------------------

# Estes são os `sourceLabel` que aparecem em contas humanas legítimas.
# Comparação sempre em lowercase.
STANDARD_SOURCES: set[str] = {
    "twitter web app",
    "twitter for iphone",
    "twitter for ipad",
    "twitter for android",
    "twitter for mac",
    "twitter web client",
    "twitter for advertisers",  # ads legítimos de contas comerciais
    # após o rebrand para X
    "x web app",
    "x for iphone",
    "x for ipad",
    "x for android",
    "x for mac",
    "x web client",
}

# Clientes vistos com frequência em invasões / promoção forçada de shitcoin.
# Não é uma lista exaustiva — qualquer source fora da STANDARD já é sinalizada.
KNOWN_SUSPICIOUS_HINTS: set[str] = {
    "guest manager",
    "tweetdeck",  # descontinuado para usuários finais em 2023
    "twitter media studio",
    "twitter ads composer",
    "advertising",
}


def is_standard_source(label: str | None) -> bool:
    if not label:
        return False
    return label.strip().lower() in STANDARD_SOURCES


def suspicious_hint(label: str | None) -> str | None:
    """Retorna o motivo se o source bater com algum padrão conhecido de invasão."""
    if not label:
        return None
    normalized = label.strip().lower()
    for hint in KNOWN_SUSPICIOUS_HINTS:
        if hint in normalized:
            return hint
    return None


# ---------------------------------------------------------------------------
# Estruturas de resultado
# ---------------------------------------------------------------------------


@dataclass
class SourceStat:
    label: str
    count: int
    is_standard: bool


@dataclass
class SuspiciousTweet:
    reason: str  # normalmente o sourceLabel; em modo heurístico, o motivo textual
    snippet: str
    url: str


@dataclass
class Verdict:
    handle: str
    total: int
    used_source_analysis: bool
    sources: list[SourceStat] = field(default_factory=list)
    suspicious: list[SuspiciousTweet] = field(default_factory=list)
    heuristic_flags: list[str] = field(default_factory=list)

    @property
    def unusual_count(self) -> int:
        return len(self.suspicious)

    @property
    def is_clean(self) -> bool:
        return self.unusual_count == 0

    @property
    def verdict_line(self) -> str:
        if self.is_clean:
            return f"Clean — {self.total}/{self.total} de fontes padrão"
        return (
            f"SUSPEITO — {self.unusual_count}/{self.total} tweet(s) de fontes/padrões incomuns"
        )


# ---------------------------------------------------------------------------
# Modo 1: análise por source real (twscrape)
# ---------------------------------------------------------------------------


def analyze_with_sources(handle: str, tweets: list[TweetRecord]) -> Verdict:
    counter: Counter[str] = Counter()
    for tw in tweets:
        counter[tw.source_label or "Desconhecido"] += 1

    sources = [
        SourceStat(label=label, count=count, is_standard=is_standard_source(label))
        for label, count in counter.most_common()
    ]

    suspicious: list[SuspiciousTweet] = []
    for tw in tweets:
        if is_standard_source(tw.source_label):
            continue
        suspicious.append(
            SuspiciousTweet(
                reason=tw.source_label or "Desconhecido",
                snippet=_snippet(tw.text),
                url=tw.url,
            )
        )

    return Verdict(
        handle=handle,
        total=len(tweets),
        used_source_analysis=True,
        sources=sources,
        suspicious=suspicious,
    )


# ---------------------------------------------------------------------------
# Modo 2: análise heurística (fxtwitter, sem source)
# ---------------------------------------------------------------------------


# Padrões de conteúdo comuns em contas invadidas para promover shitcoin/airdrop.
_TICKER_RE = re.compile(r"\$[A-Z]{2,10}\b")
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_CRYPTO_KEYWORDS = re.compile(
    r"\b(airdrop|claim(?:ing)?|mint(?:ing)?|presale|whitelist|launch(?:pad|ing)?|"
    r"token\s+sale|going\s+live|don'?t\s+miss|exclusive\s+access|"
    r"free\s+(?:mint|drop|nft))\b",
    re.IGNORECASE,
)
_SUSPICIOUS_TLDS = re.compile(
    r"https?://[^\s/]+\.(?:xyz|top|click|buzz|fund|finance|app)/",
    re.IGNORECASE,
)


def analyze_content_only(handle: str, tweets: list[TweetRecord]) -> Verdict:
    if not tweets:
        return Verdict(handle=handle, total=0, used_source_analysis=False)

    suspicious: list[SuspiciousTweet] = []
    flags: list[str] = []

    # Sinal 1: tweets crypto/airdrop
    crypto_tweets = []
    for tw in tweets:
        if _looks_like_crypto_shill(tw.text):
            crypto_tweets.append(tw)

    if crypto_tweets:
        flags.append(
            f"{len(crypto_tweets)} tweet(s) com padrão de crypto/airdrop/mint"
        )
        for tw in crypto_tweets:
            suspicious.append(
                SuspiciousTweet(
                    reason="Padrão crypto/airdrop",
                    snippet=_snippet(tw.text),
                    url=tw.url,
                )
            )

    # Sinal 2: burst temporal — muitos tweets em janela curta
    burst = _detect_burst(tweets)
    if burst > 0:
        flags.append(
            f"Rajada temporal: {burst} tweets em menos de 10 min"
        )

    # Sinal 3: domínios suspeitos
    for tw in tweets:
        if _SUSPICIOUS_TLDS.search(tw.text) and not any(
            s.url == tw.url for s in suspicious
        ):
            suspicious.append(
                SuspiciousTweet(
                    reason="Link em TLD suspeito",
                    snippet=_snippet(tw.text),
                    url=tw.url,
                )
            )

    return Verdict(
        handle=handle,
        total=len(tweets),
        used_source_analysis=False,
        sources=[],
        suspicious=suspicious,
        heuristic_flags=flags,
    )


def _looks_like_crypto_shill(text: str) -> bool:
    if not text:
        return False
    hits = 0
    if _TICKER_RE.search(text):
        hits += 1
    if _CRYPTO_KEYWORDS.search(text):
        hits += 1
    if _SUSPICIOUS_TLDS.search(text):
        hits += 1
    # 2+ sinais em um mesmo tweet = shill quase certeza
    return hits >= 2


def _detect_burst(tweets: list[TweetRecord], window_seconds: int = 600) -> int:
    """Retorna o maior número de tweets que caem em uma janela de N segundos."""
    stamps = sorted(t.created_ts for t in tweets if t.created_ts > 0)
    if len(stamps) < 3:
        return 0

    best = 0
    left = 0
    for right in range(len(stamps)):
        while stamps[right] - stamps[left] > window_seconds:
            left += 1
        best = max(best, right - left + 1)
    # 3+ tweets em 10 min é anômalo para contas normais
    return best if best >= 3 else 0


def _snippet(text: str, max_len: int = 70) -> str:
    text = " ".join((text or "").split())
    if len(text) <= max_len:
        return text
    return text[: max_len - 1].rstrip() + "…"
