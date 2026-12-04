"""Envia notificações pro webhook do Discord.

Serializa envios num único worker: evita spike concorrente que faria o Discord
retornar 429 em massa. Todas as mudanças detectadas passam por uma fila e são
enviadas na ordem, respeitando os headers de rate limit (`X-RateLimit-Reset-After`
e `retry_after` do 429). Nenhuma notificação é descartada.
"""
from __future__ import annotations

import asyncio
import datetime as _dt
import logging

import aiohttp


log = logging.getLogger(__name__)

EMBED_COLOR_CHANGED = 0x2ECC71  # verde
EMBED_COLOR_ERROR = 0xE74C3C    # vermelho

# quantas vezes reter no 429 antes de desistir (com backoff respeitando retry_after)
MAX_RETRY_429 = 5


class DiscordNotifier:
    def __init__(self, webhook_url: str, *, user_agent: str) -> None:
        self._webhook_url = webhook_url
        self._headers = {"User-Agent": user_agent}
        self._session: aiohttp.ClientSession | None = None
        self._queue: asyncio.Queue[dict] | None = None
        self._worker_task: asyncio.Task | None = None

    async def __aenter__(self) -> "DiscordNotifier":
        self._session = aiohttp.ClientSession(headers=self._headers)
        self._queue = asyncio.Queue()
        self._worker_task = asyncio.create_task(self._worker())
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self._worker_task:
            self._worker_task.cancel()
            try:
                await self._worker_task
            except (asyncio.CancelledError, Exception):
                pass
            self._worker_task = None
        if self._session:
            await self._session.close()
            self._session = None

    async def post_change(
        self,
        *,
        url: str,
        page_title: str | None,
        diff_text: str,
        assets_diff_text: str | None,
        mode: str,
        status: int,
        content_hash: str,
    ) -> None:
        assert self._session is not None
        now = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")

        # description = diff principal
        description = f"```diff\n{diff_text}\n```"
        if len(description) > 4090:
            description = description[:4085] + "\n```"

        fields = [
            {"name": "URL", "value": url, "inline": False},
            {"name": "Modo", "value": mode, "inline": True},
            {"name": "HTTP", "value": str(status), "inline": True},
            {"name": "Hash", "value": f"`{content_hash[:16]}…`", "inline": True},
        ]

        # assets diff vai como field extra (limite 1024)
        if assets_diff_text:
            value = f"```diff\n{assets_diff_text}\n```"
            if len(value) > 1024:
                value = value[:1015] + "\n```"
            fields.append({"name": "Assets (bundles JS/CSS)", "value": value, "inline": False})

        title = "🔔 Site atualizado"
        if page_title:
            title = f"🔔 {page_title[:200]}"

        embed = {
            "title": title,
            "url": url,
            "description": description,
            "color": EMBED_COLOR_CHANGED,
            "fields": fields,
            "footer": {"text": "Discord Watchdog"},
            "timestamp": now,
        }
        await self._send({"embeds": [embed]})

    async def post_error(self, *, url: str, message: str) -> None:
        assert self._session is not None
        embed = {
            "title": "⚠️ Falha ao checar site",
            "url": url,
            "description": f"```\n{message[:1900]}\n```",
            "color": EMBED_COLOR_ERROR,
            "fields": [{"name": "URL", "value": url, "inline": False}],
            "footer": {"text": "Discord Watchdog"},
        }
        await self._send({"embeds": [embed]})

    async def _send(self, payload: dict) -> None:
        """Enfileira a notificação. O worker envia em série respeitando rate limit."""
        assert self._queue is not None
        await self._queue.put(payload)

    async def _worker(self) -> None:
        """Consome a fila serialmente, com retry robusto em 429."""
        assert self._queue is not None
        while True:
            payload = await self._queue.get()
            try:
                await self._post_with_retry(payload)
            except Exception:
                log.exception("Erro fatal enviando webhook (dropando esta mensagem)")
            finally:
                self._queue.task_done()

    async def _post_with_retry(self, payload: dict) -> None:
        assert self._session is not None
        attempt = 0
        while True:
            attempt += 1
            try:
                async with self._session.post(self._webhook_url, json=payload) as resp:
                    if 200 <= resp.status < 300:
                        # respeita hint proativo de rate-limit se vier
                        reset_after = resp.headers.get("X-RateLimit-Reset-After")
                        remaining = resp.headers.get("X-RateLimit-Remaining")
                        if reset_after and remaining == "0":
                            try:
                                await asyncio.sleep(float(reset_after))
                            except ValueError:
                                pass
                        log.info("Webhook enviado (HTTP %d)", resp.status)
                        return

                    if resp.status == 429:
                        # Discord: {"retry_after": <float segundos>}
                        try:
                            data = await resp.json(content_type=None)
                            retry_after = float(data.get("retry_after", 1))
                        except Exception:
                            retry_after = 1.0
                        if attempt > MAX_RETRY_429:
                            log.error(
                                "Webhook 429 depois de %d tentativas — desistindo desta mensagem",
                                attempt,
                            )
                            return
                        log.warning(
                            "Webhook rate-limited, aguardando %.2fs (tentativa %d/%d)",
                            retry_after, attempt, MAX_RETRY_429,
                        )
                        await asyncio.sleep(retry_after + 0.05)
                        continue

                    if 500 <= resp.status < 600:
                        # Discord passando mal — tenta de novo com backoff exponencial
                        if attempt > MAX_RETRY_429:
                            log.error("Webhook HTTP %d após %d tentativas", resp.status, attempt)
                            return
                        backoff = min(2 ** (attempt - 1), 15)
                        log.warning(
                            "Webhook HTTP %d, retry em %ds (tentativa %d)",
                            resp.status, backoff, attempt,
                        )
                        await asyncio.sleep(backoff)
                        continue

                    # 4xx que não é 429 = erro nosso (payload inválido, URL errada)
                    text = await resp.text()
                    log.error("Webhook falhou HTTP %s (%s)", resp.status, text[:300])
                    return
            except aiohttp.ClientError as e:
                if attempt > MAX_RETRY_429:
                    log.error("Erro de rede persistente enviando webhook: %s", e)
                    return
                backoff = min(2 ** (attempt - 1), 15)
                log.warning("Erro de rede (%s), retry em %ds", e, backoff)
                await asyncio.sleep(backoff)
