"""Persistência dos canais monitorados.

Guarda em disco a lista de canais Telegram que devem ser encaminhados
para o Discord. É consumido pelo listener (para saber o que escutar)
e pelos comandos slash do Discord (para adicionar/remover).
"""

from __future__ import annotations

import asyncio
import json
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path


MAX_CHANNELS = 20


@dataclass
class TrackedChannel:
    telegram_id: int
    name: str = ""
    username: str | None = None
    added_by: int | None = None
    added_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    )

    def display(self) -> str:
        parts = [self.name or "(sem nome)"]
        if self.username:
            parts.append(f"@{self.username}")
        parts.append(f"`{self.telegram_id}`")
        return " · ".join(parts)


class ChannelLimitReached(RuntimeError):
    """Levantada quando tentam adicionar acima de MAX_CHANNELS."""


class ChannelAlreadyExists(RuntimeError):
    """Levantada quando o canal já está monitorado."""


class ChannelNotFound(RuntimeError):
    """Levantada ao remover um canal inexistente."""


class ChannelStore:
    """Store thread-safe (via asyncio.Lock) de canais monitorados.

    O arquivo JSON tem o formato:
        {
          "channels": [
            {"telegram_id": -100..., "name": "...", "username": "...",
             "added_by": 123, "added_at": "2026-..."}
          ]
        }
    """

    def __init__(self, path: Path, max_channels: int = MAX_CHANNELS) -> None:
        self._path = path
        self._max = max_channels
        self._lock = asyncio.Lock()
        self._channels: dict[int, TrackedChannel] = {}
        self._loaded = False

    @property
    def max_channels(self) -> int:
        return self._max

    async def load(self) -> None:
        async with self._lock:
            self._load_unlocked()

    def _load_unlocked(self) -> None:
        self._channels.clear()
        if self._path.exists():
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as error:
                raise RuntimeError(
                    f"Arquivo {self._path} está corrompido: {error}"
                ) from error
            for entry in raw.get("channels", []):
                channel = TrackedChannel(
                    telegram_id=int(entry["telegram_id"]),
                    name=str(entry.get("name", "")),
                    username=entry.get("username") or None,
                    added_by=(
                        int(entry["added_by"]) if entry.get("added_by") is not None else None
                    ),
                    added_at=str(
                        entry.get(
                            "added_at",
                            datetime.now(timezone.utc).isoformat(timespec="seconds"),
                        )
                    ),
                )
                self._channels[channel.telegram_id] = channel
        self._loaded = True

    def _save_unlocked(self) -> None:
        payload = {
            "channels": [asdict(channel) for channel in self._channels.values()],
        }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        # Escrita atômica: escreve em arquivo temporário e depois renomeia.
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=str(self._path.parent),
            delete=False,
        ) as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            tmp_path = Path(handle.name)
        tmp_path.replace(self._path)

    async def list_channels(self) -> list[TrackedChannel]:
        async with self._lock:
            if not self._loaded:
                self._load_unlocked()
            return list(self._channels.values())

    async def contains(self, telegram_id: int) -> bool:
        async with self._lock:
            if not self._loaded:
                self._load_unlocked()
            return telegram_id in self._channels

    async def ids(self) -> list[int]:
        async with self._lock:
            if not self._loaded:
                self._load_unlocked()
            return list(self._channels.keys())

    async def count(self) -> int:
        async with self._lock:
            if not self._loaded:
                self._load_unlocked()
            return len(self._channels)

    async def add(
        self,
        telegram_id: int,
        *,
        name: str = "",
        username: str | None = None,
        added_by: int | None = None,
    ) -> TrackedChannel:
        async with self._lock:
            if not self._loaded:
                self._load_unlocked()

            if telegram_id in self._channels:
                raise ChannelAlreadyExists(
                    f"Canal {telegram_id} já está sendo monitorado."
                )

            if len(self._channels) >= self._max:
                raise ChannelLimitReached(
                    f"Limite de {self._max} canais atingido. "
                    "Remova um antes de adicionar outro."
                )

            channel = TrackedChannel(
                telegram_id=telegram_id,
                name=name.strip(),
                username=(username or "").strip() or None,
                added_by=added_by,
            )
            self._channels[telegram_id] = channel
            self._save_unlocked()
            return channel

    async def remove(self, telegram_id: int) -> TrackedChannel:
        async with self._lock:
            if not self._loaded:
                self._load_unlocked()

            channel = self._channels.pop(telegram_id, None)
            if channel is None:
                raise ChannelNotFound(
                    f"Canal {telegram_id} não está na lista."
                )
            self._save_unlocked()
            return channel
