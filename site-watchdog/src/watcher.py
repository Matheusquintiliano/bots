"""Loop de background que checa cada site no seu próprio intervalo.

Cada watch é um job APScheduler independente, permitindo intervalos diferentes
por site (/interval).

Fluxo de um check:
    1. GET com If-None-Match/If-Modified-Since (barato quando nada muda -> 304)
    2. Se 200, roda o extractor:
         - modo 'text'  -> extrai texto visível + lista de assets
         - modo 'raw'   -> usa body inteiro, sem extração
    3. Compara text_hash e assets_hash com os últimos salvos
    4. Se qualquer um mudou -> gera diff legível + notifica no webhook
    5. Persiste os novos hashes/snapshot
"""
from __future__ import annotations

import asyncio
import json
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from .db import Database, Watch
from .differ import assets_diff, raw_diff, text_diff
from .extractor import Extracted, extract
from .fetcher import FetchResult, Fetcher, sha256_text
from .notifier import DiscordNotifier


log = logging.getLogger(__name__)


class Watcher:
    def __init__(
        self,
        *,
        db: Database,
        webhook_url: str,
        user_agent: str,
        http_timeout: int,
        min_interval: int,
        notify_on_failure: bool = False,
    ) -> None:
        self._db = db
        self._webhook_url = webhook_url
        self._user_agent = user_agent
        self._http_timeout = http_timeout
        self._min_interval = min_interval
        self._notify_on_failure = notify_on_failure
        self._scheduler: AsyncIOScheduler | None = None
        self._fetcher: Fetcher | None = None
        self._notifier: DiscordNotifier | None = None
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        self._fetcher = await Fetcher(
            user_agent=self._user_agent, timeout_seconds=self._http_timeout
        ).__aenter__()
        self._notifier = await DiscordNotifier(
            self._webhook_url, user_agent=self._user_agent
        ).__aenter__()
        self._scheduler = AsyncIOScheduler(timezone="UTC")
        self._scheduler.start()
        for w in self._db.list_enabled():
            self._schedule_watch(w)
        log.info("Watcher iniciado com %d watches", len(self._db.list_enabled()))

    async def stop(self) -> None:
        if self._scheduler:
            self._scheduler.shutdown(wait=False)
            self._scheduler = None
        if self._fetcher:
            await self._fetcher.__aexit__(None, None, None)
            self._fetcher = None
        if self._notifier:
            await self._notifier.__aexit__(None, None, None)
            self._notifier = None

    # ---------- job scheduling ----------

    def _job_id(self, watch_id: int) -> str:
        return f"watch:{watch_id}"

    def _schedule_watch(self, watch: Watch) -> None:
        assert self._scheduler is not None
        interval = max(watch.interval_sec, self._min_interval)
        self._scheduler.add_job(
            self._check_watch,
            "interval",
            id=self._job_id(watch.id),
            seconds=interval,
            args=[watch.id],
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        log.info("Agendado watch id=%d url=%s a cada %ds", watch.id, watch.url, interval)

    def add(self, watch: Watch) -> None:
        self._schedule_watch(watch)

    def remove(self, watch_id: int) -> None:
        if self._scheduler:
            try:
                self._scheduler.remove_job(self._job_id(watch_id))
            except Exception:
                pass

    def reschedule(self, watch: Watch) -> None:
        self.remove(watch.id)
        self._schedule_watch(watch)

    # ---------- check ----------

    async def check_now(self, url: str) -> tuple[bool, str]:
        """Executa uma checagem sob demanda. Retorna (changed, msg)."""
        w = self._db.get_by_url(url)
        if not w:
            return False, "URL não está na watchlist"
        changed = await self._check_watch(w.id, force_notify=True)
        return changed, "check executado"

    def _extract_for_watch(
        self, watch: Watch, result: FetchResult
    ) -> tuple[Extracted, str, str]:
        """Roda o extractor conforme o modo do watch. Retorna (extracted, content_hash, assets_hash)."""
        body = result.body_text or ""
        if watch.mode == "raw":
            ext = Extracted(text=body, assets=[], title=None)
        else:
            ext = extract(
                body,
                base_url=watch.url,
                content_type=result.content_type,
                selector=watch.selector,
            )
        content_hash = sha256_text(ext.text)
        assets_hash = sha256_text("\n".join(ext.assets))
        return ext, content_hash, assets_hash

    async def _check_watch(self, watch_id: int, *, force_notify: bool = False) -> bool:
        assert self._fetcher and self._notifier
        watches = {w.id: w for w in self._db.list_all()}
        watch = watches.get(watch_id)
        if not watch or not watch.enabled:
            return False

        log.debug("Checando %s", watch.url)
        try:
            result = await self._fetcher.fetch(
                watch.url,
                prev_etag=watch.etag,
                prev_last_modified=watch.last_modified,
            )
        except Exception as e:
            fails = self._db.record_failure(watch.id)
            log.warning("Falha checando %s (fail_count=%d): %s", watch.url, fails, e)
            # notifica no webhook SÓ se habilitado E na 1ª falha (não spamma)
            if self._notify_on_failure and fails == 1:
                await self._notifier.post_error(url=watch.url, message=str(e))
            return False

        if result.status >= 400:
            fails = self._db.record_failure(watch.id)
            # rate-limit / servidor pedindo pra abrandar
            if result.status in (429, 503):
                log.warning(
                    "⚠️  RATE LIMIT em %s (HTTP %d) — o site está pedindo pra abrandar. "
                    "Aumente o intervalo com: /interval url:%s seconds:<maior>",
                    watch.url, result.status, watch.url,
                )
            else:
                log.warning(
                    "HTTP %d em %s (fail_count=%d)", result.status, watch.url, fails
                )
            if self._notify_on_failure and fails == 1:
                await self._notifier.post_error(
                    url=watch.url,
                    message=f"HTTP {result.status} ao acessar o site",
                )
            return False

        # 304: servidor confirma que nada mudou. Sem download, sem extração.
        if result.not_modified:
            self._db.update_after_check(
                watch.id,
                etag=result.etag,
                last_modified=result.last_modified,
                content_hash=watch.content_hash,
                assets_hash=watch.assets_hash,
                snapshot=None,
                assets=None,
                changed=False,
            )
            if force_notify:
                log.info("check manual: %s 304 Not Modified", watch.url)
            return False

        # extrai texto + assets conforme o modo
        ext, content_hash, assets_hash = self._extract_for_watch(watch, result)

        text_changed = watch.content_hash != content_hash
        assets_changed = watch.assets_hash != assets_hash
        changed = text_changed or assets_changed

        if not changed:
            self._db.update_after_check(
                watch.id,
                etag=result.etag,
                last_modified=result.last_modified,
                content_hash=content_hash,
                assets_hash=assets_hash,
                snapshot=None,
                assets=None,
                changed=False,
            )
            if force_notify:
                log.info("check manual: %s sem mudanças", watch.url)
            return False

        # MUDOU! (Contexto: em sites como HN/G1 isso é comum a cada poucos segundos)
        parts = []
        if text_changed:
            parts.append("texto")
        if assets_changed:
            parts.append("assets")
        log.info("🔔 Mudança em %s [%s] — enviando ao webhook",
                 watch.url, "+".join(parts))

        # diff principal: só se o texto mudou; senão mensagem informativa
        if text_changed:
            if watch.mode == "raw":
                diff = raw_diff(watch.last_snapshot, ext.text)
            else:
                diff = text_diff(watch.last_snapshot, ext.text)
        else:
            diff = "(texto visível inalterado — apenas assets/bundles mudaram, veja abaixo)"

        # diff de assets: só se assets mudaram
        prev_assets = json.loads(watch.last_assets) if watch.last_assets else None
        adiff = assets_diff(prev_assets, ext.assets) if assets_changed else None

        self._db.update_after_check(
            watch.id,
            etag=result.etag,
            last_modified=result.last_modified,
            content_hash=content_hash,
            assets_hash=assets_hash,
            snapshot=ext.text,
            assets=json.dumps(ext.assets),
            changed=True,
        )
        await self._notifier.post_change(
            url=watch.url,
            page_title=ext.title,
            diff_text=diff,
            assets_diff_text=adiff,
            mode=watch.mode,
            status=result.status,
            content_hash=content_hash,
        )
        return True
