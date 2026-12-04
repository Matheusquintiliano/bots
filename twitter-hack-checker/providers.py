"""
Provedores de dados de tweets.

Dois modos:
- FxTwitterProvider:  gratuito, público, NÃO devolve o campo `source` (client).
                      Usado para o modo "content-only" (heurística de texto).
- TwscrapeProvider:   usa a biblioteca `twscrape` com contas descartáveis do X;
                      devolve o `sourceLabel` de cada tweet (ex.: "Twitter Web App",
                      "Guest Manager") — replica exatamente o bot do Telegram.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

import aiohttp


FXTWITTER_BASE = "https://api.fxtwitter.com"


@dataclass(frozen=True)
class TweetRecord:
    """Representação normalizada de um tweet, agnóstica de provider."""

    id: str
    text: str
    source_label: str | None  # None quando o provider não expõe (fxtwitter)
    created_ts: int
    url: str
    is_repost: bool
    is_reply: bool
    author_handle: str

    @property
    def snippet(self, max_len: int = 60) -> str:
        text = " ".join(self.text.split())
        if len(text) <= max_len:
            return text
        return text[: max_len - 1].rstrip() + "…"


@runtime_checkable
class TweetProvider(Protocol):
    name: str
    supports_source: bool

    async def fetch_recent(
        self, username: str, count: int = 20
    ) -> list[TweetRecord]: ...


# ---------------------------------------------------------------------------
# Provider gratuito (sem source)
# ---------------------------------------------------------------------------


class FxTwitterProvider:
    """Consulta o endpoint público do fxtwitter.com. Não expõe o cliente/source."""

    name = "fxtwitter"
    supports_source = False

    def __init__(self, session: aiohttp.ClientSession) -> None:
        self._session = session

    async def fetch_recent(
        self, username: str, count: int = 20
    ) -> list[TweetRecord]:
        handle = username.lstrip("@")
        url = f"{FXTWITTER_BASE}/2/profile/{handle}/statuses"
        params = {"count": str(min(max(count, 1), 100))}
        headers = {"User-Agent": "CheckerBot/1.0 (+https://github.com/)"}

        async with self._session.get(url, params=params, headers=headers) as resp:
            if resp.status == 204:
                return []
            if resp.status == 404:
                raise LookupError(
                    f"Conta @{handle} não encontrada, suspensa ou privada."
                )
            if resp.status == 429:
                raise RuntimeError(
                    "fxtwitter aplicou rate-limit. Tenta de novo em alguns segundos."
                )
            resp.raise_for_status()
            payload = await resp.json()

        results = payload.get("results") or []
        tweets: list[TweetRecord] = []
        for item in results:
            record = _parse_fxtwitter_item(item, handle)
            if record is not None:
                tweets.append(record)
        return tweets[:count]


def _parse_fxtwitter_item(item: dict, fallback_handle: str) -> TweetRecord | None:
    if not isinstance(item, dict) or item.get("type") != "status":
        return None
    tweet_id = str(item.get("id") or "").strip()
    if not tweet_id:
        return None

    author = item.get("author") or {}
    handle = str(author.get("screen_name") or fallback_handle).lstrip("@")

    return TweetRecord(
        id=tweet_id,
        text=str(item.get("text") or item.get("raw_text") or "").strip(),
        source_label=None,
        created_ts=int(item.get("created_timestamp") or 0),
        url=str(item.get("url") or f"https://x.com/{handle}/status/{tweet_id}"),
        is_repost=item.get("reposted_by") is not None,
        is_reply=item.get("replying_to") is not None,
        author_handle=handle,
    )


# ---------------------------------------------------------------------------
# Provider completo (com source) — opcional, requer twscrape
# ---------------------------------------------------------------------------


class TwscrapeProvider:
    """
    Consulta o GraphQL interno do X via twscrape.

    Requer:
      - biblioteca `twscrape` instalada
      - banco de contas do X (arquivo .db) previamente populado com
        `twscrape add_accounts ... && twscrape login_accounts`

    Devolve o campo `sourceLabel` para cada tweet, permitindo classificar
    clientes suspeitos (Guest Manager, TweetDeck, etc.).
    """

    name = "twscrape"
    supports_source = True

    def __init__(self, accounts_db_path: str) -> None:
        # Import deferido: só carrega twscrape se este provider for realmente usado.
        from twscrape import API

        # raise_when_no_account=True: se todas as contas estiverem bloqueadas,
        # levanta exceção imediatamente em vez de esperar para sempre.
        # wait_timeout=30: nunca fica preso mais que 30s tentando pegar uma conta.
        self._api = API(
            accounts_db_path,
            raise_when_no_account=True,
            wait_timeout=30.0,
        )

    async def fetch_recent(
        self, username: str, count: int = 20
    ) -> list[TweetRecord]:
        handle = username.lstrip("@")

        user = await self._api.user_by_login(handle)
        if user is None:
            raise LookupError(
                f"Conta @{handle} não encontrada, suspensa ou privada."
            )

        collected: list[TweetRecord] = []
        async for tweet in self._api.user_tweets_and_replies(user.id, limit=count):
            if len(collected) >= count:
                break
            collected.append(_parse_twscrape_tweet(tweet, handle))

        # user_tweets_and_replies pode devolver menos que count em contas com
        # pouca atividade — apenas devolve o que veio.
        return collected


def _parse_twscrape_tweet(tweet, fallback_handle: str) -> TweetRecord:
    """Aceita um `twscrape.models.Tweet` e devolve TweetRecord."""
    user_obj = getattr(tweet, "user", None)
    handle = (
        getattr(user_obj, "username", None)
        or fallback_handle
    ).lstrip("@")

    date = getattr(tweet, "date", None)
    ts = int(date.timestamp()) if date is not None else 0

    return TweetRecord(
        id=str(getattr(tweet, "id", "") or getattr(tweet, "id_str", "")),
        text=str(getattr(tweet, "rawContent", "") or ""),
        source_label=getattr(tweet, "sourceLabel", None) or None,
        created_ts=ts,
        url=str(getattr(tweet, "url", "") or f"https://x.com/{handle}"),
        is_repost=getattr(tweet, "retweetedTweet", None) is not None,
        is_reply=getattr(tweet, "inReplyToTweetId", None) is not None,
        author_handle=handle,
    )
