"""HTTP fetcher com suporte a requisições condicionais.

Estratégia pra checar "sem se queimar":
    1. Se temos ETag salvo -> mando `If-None-Match`.
    2. Se temos Last-Modified salvo -> mando `If-Modified-Since`.
    3. Se o servidor retorna 304 Not Modified -> nada mudou, sem custo de body.
    4. Caso contrário, baixo o body e devolvo pro caller decidir o que hashear.

A comparação de conteúdo em si NÃO acontece aqui — quem decide se algo mudou
é o Watcher, que passa o body pelo `extractor` e compara texto extraído +
lista de assets. Isso mantém a extração separada do transporte.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

import aiohttp


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8", errors="replace")).hexdigest()


@dataclass
class FetchResult:
    status: int
    not_modified: bool         # True quando o servidor devolveu 304
    body_text: str | None      # None se 304 ou erro
    etag: str | None
    last_modified: str | None
    content_type: str | None


class Fetcher:
    def __init__(self, *, user_agent: str, timeout_seconds: int) -> None:
        # Headers "de browser" ajudam a passar em WAFs (Cloudflare, Akamai).
        # Não incluímos Cookie/Origin/Referer porque variam por site.
        self._headers = {
            "User-Agent": user_agent,
            "Accept": (
                "text/html,application/xhtml+xml,application/xml;q=0.9,"
                "image/avif,image/webp,*/*;q=0.8"
            ),
            "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
            "Accept-Encoding": "gzip, deflate",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
            "Upgrade-Insecure-Requests": "1",
        }
        self._timeout = aiohttp.ClientTimeout(total=timeout_seconds)
        self._session: aiohttp.ClientSession | None = None

    async def __aenter__(self) -> "Fetcher":
        self._session = aiohttp.ClientSession(
            timeout=self._timeout,
            headers=self._headers,
            trust_env=True,
        )
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self._session:
            await self._session.close()
            self._session = None

    async def fetch(
        self,
        url: str,
        *,
        prev_etag: str | None,
        prev_last_modified: str | None,
    ) -> FetchResult:
        if self._session is None:
            raise RuntimeError("Fetcher precisa ser usado como async context manager")

        headers: dict[str, str] = {}
        if prev_etag:
            headers["If-None-Match"] = prev_etag
        if prev_last_modified:
            headers["If-Modified-Since"] = prev_last_modified

        async with self._session.get(
            url, headers=headers, allow_redirects=True
        ) as resp:
            new_etag = resp.headers.get("ETag")
            new_last_modified = resp.headers.get("Last-Modified")
            content_type = resp.headers.get("Content-Type")

            if resp.status == 304:
                return FetchResult(
                    status=304,
                    not_modified=True,
                    body_text=None,
                    etag=new_etag or prev_etag,
                    last_modified=new_last_modified or prev_last_modified,
                    content_type=content_type,
                )

            body = await resp.read()

            # decodifica pra texto; ignora erros pra binário
            try:
                text = body.decode(resp.charset or "utf-8", errors="replace")
            except LookupError:
                text = body.decode("utf-8", errors="replace")

            return FetchResult(
                status=resp.status,
                not_modified=False,
                body_text=text,
                etag=new_etag,
                last_modified=new_last_modified,
                content_type=content_type,
            )
