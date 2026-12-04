from __future__ import annotations

from telethon.tl.types import (
    MessageEntityBold,
    MessageEntityCode,
    MessageEntityItalic,
    MessageEntityPre,
    MessageEntitySpoiler,
    MessageEntityStrike,
    MessageEntityTextUrl,
    MessageEntityUnderline,
)


def _apply_entity(text: str, start: int, end: int, prefix: str, suffix: str) -> str:
    before = text[:start]
    middle = text[start:end]
    after = text[end:]
    return f"{before}{prefix}{middle}{suffix}{after}"


def telegram_entities_to_markdown(text: str, entities: list | None) -> str:
    if not text or not entities:
        return text or ""

    # Aplica da direita para a esquerda para não deslocar offsets.
    sorted_entities = sorted(entities, key=lambda entity: entity.offset, reverse=True)

    for entity in sorted_entities:
        start = entity.offset
        end = entity.offset + entity.length
        segment = text[start:end]

        if isinstance(entity, MessageEntityBold):
            text = _apply_entity(text, start, end, "**", "**")
        elif isinstance(entity, MessageEntityItalic):
            text = _apply_entity(text, start, end, "*", "*")
        elif isinstance(entity, MessageEntityUnderline):
            text = _apply_entity(text, start, end, "__", "__")
        elif isinstance(entity, MessageEntityStrike):
            text = _apply_entity(text, start, end, "~~", "~~")
        elif isinstance(entity, MessageEntitySpoiler):
            text = _apply_entity(text, start, end, "||", "||")
        elif isinstance(entity, MessageEntityCode):
            text = _apply_entity(text, start, end, "`", "`")
        elif isinstance(entity, MessageEntityPre):
            text = _apply_entity(text, start, end, "```\n", "\n```")
        elif isinstance(entity, MessageEntityTextUrl):
            text = _apply_entity(text, start, end, f"[{segment}]({entity.url})", "")

    return text


def split_discord_content(content: str, limit: int = 2000) -> list[str]:
    if len(content) <= limit:
        return [content] if content else []

    chunks: list[str] = []
    remaining = content
    while remaining:
        if len(remaining) <= limit:
            chunks.append(remaining)
            break
        split_at = remaining.rfind("\n", 0, limit)
        if split_at <= 0:
            split_at = limit
        chunks.append(remaining[:split_at])
        remaining = remaining[split_at:].lstrip("\n")
    return chunks
