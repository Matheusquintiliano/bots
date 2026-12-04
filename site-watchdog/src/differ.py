"""Gera diffs legíveis pra postar no Discord.

Existem 2 tipos de diff:
    - `text_diff`   : linha-a-linha do texto visível (modo padrão). Muito legível
                      porque compara só o que o humano vê na página.
    - `assets_diff` : mostra assets adicionados/removidos (bundles JS/CSS).
                      Útil pra SPAs onde o texto do HTML nunca muda mas o bundle
                      trocando de hash indica deploy novo.

Limites do Discord embed:
    - description  máx 4096 chars
    - field value  máx 1024 chars
"""
from __future__ import annotations

import difflib


MAX_LINE_LEN = 200
MAX_LINES = 40
MAX_TOTAL_CHARS = 3500


def _truncate(line: str) -> str:
    if len(line) > MAX_LINE_LEN:
        return line[:MAX_LINE_LEN] + "…"
    return line


def _clip_block(text: str) -> str:
    if len(text) > MAX_TOTAL_CHARS:
        return text[:MAX_TOTAL_CHARS] + "\n…(truncado)"
    return text


def text_diff(old: str | None, new: str) -> str:
    """Diff do texto visível. Foco em legibilidade humana.

    Retorna algo como:
        + "Nova promoção de Natal 30% OFF"
        + "Aba: Contato"
        - "Aviso: manutenção terça"

    Se `old` for None (primeira captura), retorna preview do texto atual.
    """
    if old is None:
        preview = "\n".join(_truncate(l) for l in new.splitlines()[:20] if l.strip())
        return _clip_block(f"(primeira captura — sem diff)\n\n{preview}")

    old_lines = [l for l in old.splitlines() if l.strip()]
    new_lines = [l for l in new.splitlines() if l.strip()]

    matcher = difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=False)
    added: list[str] = []
    removed: list[str] = []
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            continue
        if op in ("replace", "delete"):
            for line in old_lines[i1:i2]:
                removed.append(line)
        if op in ("replace", "insert"):
            for line in new_lines[j1:j2]:
                added.append(line)

    if not added and not removed:
        return "(sem diferenças de texto visível — mudança pode ser em scripts/estilos, veja Assets)"

    parts: list[str] = [f"+{len(added)} / -{len(removed)} linhas de texto"]
    shown = 0
    for line in added:
        parts.append(f"+ {_truncate(line)}")
        shown += 1
        if shown >= MAX_LINES:
            break
    for line in removed:
        if shown >= MAX_LINES:
            break
        parts.append(f"- {_truncate(line)}")
        shown += 1
    if len(added) + len(removed) > MAX_LINES:
        parts.append(f"... (mostrando {MAX_LINES} de {len(added) + len(removed)} mudanças)")

    return _clip_block("\n".join(parts))


def raw_diff(old: str | None, new: str) -> str:
    """Diff unificado do body bruto — modo 'raw'."""
    if old is None:
        preview_lines = new.splitlines()[:20]
        preview = "\n".join(_truncate(l) for l in preview_lines)
        return _clip_block(f"(primeira captura — sem diff)\n\n{preview}")

    diff = list(
        difflib.unified_diff(
            old.splitlines(),
            new.splitlines(),
            fromfile="antes",
            tofile="depois",
            lineterm="",
            n=2,
        )
    )
    if not diff:
        return "(sem diferenças textuais)"

    diff = [l for l in diff if not (l.startswith("---") or l.startswith("+++"))]
    filtered: list[str] = []
    added = removed = 0
    for line in diff:
        if line.startswith("+"):
            added += 1
        elif line.startswith("-"):
            removed += 1
        filtered.append(_truncate(line))
        if len(filtered) >= MAX_LINES:
            filtered.append(f"... (truncado; mostrando {MAX_LINES} linhas)")
            break
    return _clip_block(f"+{added} / -{removed} linhas\n" + "\n".join(filtered))


def assets_diff(old_assets: list[str] | None, new_assets: list[str]) -> str | None:
    """Retorna descrição de assets adicionados/removidos, ou None se nada mudou."""
    old_set = set(old_assets or [])
    new_set = set(new_assets)
    added = sorted(new_set - old_set)
    removed = sorted(old_set - new_set)
    if not added and not removed:
        return None

    parts: list[str] = []
    if added:
        parts.append("Novos assets (indica deploy):")
        for a in added[:10]:
            parts.append(f"+ {_truncate(a)}")
        if len(added) > 10:
            parts.append(f"... (+{len(added) - 10} outros)")
    if removed:
        if parts:
            parts.append("")
        parts.append("Assets removidos:")
        for a in removed[:10]:
            parts.append(f"- {_truncate(a)}")
        if len(removed) > 10:
            parts.append(f"... (-{len(removed) - 10} outros)")
    return _clip_block("\n".join(parts))
