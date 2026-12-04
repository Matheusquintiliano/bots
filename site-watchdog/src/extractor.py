"""Extrai conteúdo relevante do HTML pra ter detecção genérica em qualquer site.

Retorna 3 coisas de um HTML:
    - `text`   : texto visível "achatado", sem tags/scripts/styles/comentários.
                 É o que a gente compara pra detectar "novo parágrafo, aba nova,
                 título mudou" sem falso-positivo de whitespace/marcação.
    - `assets` : lista ordenada e deduplicada de URLs de <script src> e
                 <link rel=stylesheet>. Numa SPA, quando o bundle troca de nome
                 (`main.abc123.js` -> `main.xyz789.js`) isso muda -> deploy novo.
    - `title`  : conteúdo do <title>, útil pro embed do Discord.

Se um seletor CSS for passado, o texto é extraído SÓ desse pedaço da página.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Comment


# tags cujo conteúdo NUNCA é texto visível pro usuário
_INVISIBLE_TAGS = {"script", "style", "noscript", "template", "svg", "meta", "link"}


@dataclass
class Extracted:
    text: str
    assets: list[str]
    title: str | None


def _looks_like_html(content_type: str | None, body: str) -> bool:
    if content_type and (
        "html" in content_type.lower() or "xml" in content_type.lower()
    ):
        return True
    head = body[:200].lstrip().lower()
    return head.startswith("<!doctype html") or head.startswith("<html") or "<body" in head[:200]


def extract(
    body: str,
    *,
    base_url: str,
    content_type: str | None,
    selector: str | None = None,
) -> Extracted:
    """Retorna Extracted a partir de um body de resposta.

    Se o body não parecer HTML (ex.: JSON de uma API), retorna o body inteiro
    como `text` e assets vazios — isso ainda funciona pra detectar mudança em
    endpoints JSON, sitemap.xml, robots.txt, etc.
    """
    if not _looks_like_html(content_type, body):
        return Extracted(text=body.strip(), assets=[], title=None)

    soup = BeautifulSoup(body, "html.parser")

    # título (útil pro embed)
    title_tag = soup.title
    title = title_tag.get_text(strip=True) if title_tag else None

    # 1) coletar assets ANTES de remover as tags <script>/<link>
    assets: list[str] = []
    for s in soup.find_all("script", src=True):
        src = s.get("src")
        if src:
            assets.append(urljoin(base_url, src))
    for link in soup.find_all("link"):
        rels = link.get("rel") or []
        if isinstance(rels, str):
            rels = [rels]
        rels = [r.lower() for r in rels]
        if any(r in rels for r in ("stylesheet", "modulepreload", "preload")):
            href = link.get("href")
            if href:
                assets.append(urljoin(base_url, href))

    # dedupe preservando ordem
    seen: set[str] = set()
    assets = [a for a in assets if not (a in seen or seen.add(a))]

    # 2) escolher raiz de extração (seletor opcional)
    root = soup
    if selector:
        try:
            selected = soup.select_one(selector)
        except Exception:
            selected = None
        if selected is not None:
            root = selected

    # 3) remover tudo que não é texto visível
    for tag_name in _INVISIBLE_TAGS:
        for tag in root.find_all(tag_name):
            tag.decompose()
    for c in root.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()

    # 4) extrair texto e normalizar whitespace
    raw_text = root.get_text(separator="\n", strip=True)
    lines = [ln.strip() for ln in raw_text.splitlines()]
    # colapsa linhas vazias consecutivas e whitespace interno
    cleaned: list[str] = []
    prev_blank = False
    for ln in lines:
        ln = re.sub(r"\s+", " ", ln)
        if not ln:
            if prev_blank:
                continue
            prev_blank = True
            cleaned.append("")
        else:
            prev_blank = False
            cleaned.append(ln)
    text = "\n".join(cleaned).strip()

    return Extracted(text=text, assets=assets, title=title)
