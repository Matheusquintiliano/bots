# Discord Watchdog

Bot Discord que monitora sites e reporta qualquer alteração no HTML/CSS/JS servido pela URL, via **webhook**.

- 🔍 Polling HTTP com `If-None-Match` + `If-Modified-Since` → baixa o body só quando algo mudou (barato pro alvo e pro seu servidor)
- 🐇 Intervalo configurável por site (mínimo 15s por padrão)
- 🧠 **Modo TEXTO (padrão)**: extrai só o texto visível com BeautifulSoup — ignora scripts, styles, comentários, CSRF e whitespace. Diff mostra "texto adicionado / removido" em vez de HTML.
- 📦 **Modo ASSETS automático**: hasheia URLs de bundles JS/CSS em paralelo → detecta deploy em SPAs (React/Vue/Next) mesmo quando o HTML não muda.
- 🎯 **Seletor CSS opcional** por site: `/watch url:... selector:'main article'` monitora só um pedaço específico da página.
- 🗄️ SQLite (sobrevive a restart)
- 🎛️ Slash commands: `/watch`, `/unwatch`, `/list`, `/check`, `/interval`, `/pause`, `/resume`
- 🔧 Pronto pra rodar como serviço `systemd` no Ubuntu

## Como funciona a detecção "quase em tempo real"

Fazer polling agressivo (< 5s) em qualquer site é uma boa forma de tomar ban ou virar carga inútil. A abordagem aqui é diferente:

1. Na primeira captura o bot salva o `ETag` e `Last-Modified` do servidor.
2. Nas checagens seguintes ele manda `If-None-Match` e `If-Modified-Since`.
3. Se nada mudou, o servidor responde **`304 Not Modified`** — resposta minúscula, custa quase nada em ambos os lados.
4. Só quando o servidor devolve `200` ele baixa o body inteiro, roda o extractor e compara.

Isso permite checar a cada **15–30 segundos** sem "atacar" o site — a maior parte das checagens é um round-trip HEAD-like.

Se o alvo não mandar `ETag`/`Last-Modified` (comum em SPAs), o bot cai no modo padrão: baixa e compara hash do texto extraído. Nesse caso vale um intervalo maior (60s+) pra não puxar payload toda hora.

## Modos de detecção

O bot compara **duas coisas** em toda checagem, e dispara notificação se qualquer uma mudou:

### 1. Texto visível (modo `text` — padrão)

O HTML passa pelo BeautifulSoup:
- remove `<script>`, `<style>`, `<noscript>`, `<template>`, comentários HTML
- extrai só o texto que o usuário realmente vê
- normaliza whitespace

O diff no webhook mostra **texto adicionado / removido linha a linha**, tipo:
```
+8 / -2 linhas de texto
+ Nova promoção de Natal 30% OFF
+ Contato
- Aviso: manutenção terça-feira
```

Isso funciona muito bem em: sites estáticos, blogs, WordPress, notícias, docs, e-commerce, landing pages, páginas de repo do GitHub, sitemap.xml, robots.txt, endpoints JSON públicos.

### 2. Assets referenciados (sempre ativo em modo `text`)

Em paralelo, o bot coleta as URLs de `<script src>` e `<link rel="stylesheet">`. Bundlers modernos (webpack, vite, next.js) colocam **hash de conteúdo no nome do arquivo** (`main.abc123.js`). Quando o site faz deploy, esse nome muda.

Resultado: mesmo em SPAs onde o HTML é um shell vazio, você recebe notificação em cada deploy, com um field extra no embed:
```
Novos assets (indica deploy):
+ https://app.exemplo.com/static/js/main.def456.js
+ https://app.exemplo.com/static/css/main.xyz789.css
```

### 3. Seletor CSS (opcional, precisão cirúrgica)

Se você quer monitorar só um pedaço da página (ex: bloco de preço de um produto, seção de notícias, nav), passe `selector`:

```
/watch url:https://loja.com/produto/123  selector:.produto-preco
/watch url:https://site.com               selector:main article
```

O extractor limita a extração de texto a esse elemento — **zero falso-positivo** de banner de cookie, footer que mostra ano atual, etc.

### 4. Modo `raw` (escape hatch)

Se você precisa monitorar o HTML bruto (incluindo `<head>`, meta tags, ordem de atributos), passe `mode:raw`:

```
/watch url:https://site.com  mode:raw
```

Menos legível, mais barulhento, mas cobre casos edge onde a mudança está em algo que o modo texto ignora.

---

## Setup — Discord

1. Vá em https://discord.com/developers/applications → **New Application**
2. Aba **Bot** → **Reset Token** → copie o token (será `DISCORD_BOT_TOKEN`)
3. Aba **General Information** → copie o **Application ID** (`DISCORD_APP_ID`)
4. Aba **OAuth2 → URL Generator**:
   - Scopes: `bot`, `applications.commands`
   - Bot Permissions: `Send Messages`, `Use Slash Commands`
   - Abra a URL gerada e adicione o bot ao seu servidor
5. No servidor Discord: **Server Settings → Integrations → Webhooks → New Webhook**
   → Copie a URL (`DISCORD_WEBHOOK_URL`)
6. (Opcional mas recomendado) Ative **Developer Mode** no Discord → clique com o direito no servidor → **Copy ID** (`DISCORD_GUILD_ID`) — assim os slash commands aparecem instantaneamente, sem esperar 1h da propagação global.

---

## Deploy — Ubuntu VPS

```bash
# 1. dependências do sistema
sudo apt update
sudo apt install -y python3 python3-venv python3-pip git

# 2. usuário dedicado (segurança)
sudo useradd --system --home /opt/discord-watchdog --shell /usr/sbin/nologin watchdog

# 3. código
sudo mkdir -p /opt/discord-watchdog
sudo chown watchdog:watchdog /opt/discord-watchdog
# copie o projeto pra /opt/discord-watchdog (git clone, rsync, scp, etc)
# ex.: sudo -u watchdog git clone <seu-repo> /opt/discord-watchdog

# 4. venv + deps
cd /opt/discord-watchdog
sudo -u watchdog python3 -m venv .venv
sudo -u watchdog .venv/bin/pip install --upgrade pip
sudo -u watchdog .venv/bin/pip install -r requirements.txt

# 5. configuração
sudo -u watchdog cp .env.example .env
sudo -u watchdog nano .env    # preencha DISCORD_BOT_TOKEN / WEBHOOK_URL / etc

# 6. systemd
sudo cp deploy/watchdog.service /etc/systemd/system/
sudo touch /var/log/discord-watchdog.log
sudo chown watchdog:watchdog /var/log/discord-watchdog.log
sudo systemctl daemon-reload
sudo systemctl enable --now watchdog

# 7. status / logs
sudo systemctl status watchdog
sudo journalctl -u watchdog -f
tail -f /var/log/discord-watchdog.log
```

---

## Uso local (dev)

```bash
python -m venv .venv
.venv\Scripts\activate       # Windows
# source .venv/bin/activate   # Linux/Mac

pip install -r requirements.txt
copy .env.example .env       # Windows
# cp .env.example .env        # Linux/Mac

# edite .env preenchendo o token/webhook

python run.py
```

Depois no Discord:

```
# uso normal (modo texto padrão + assets automático)
/watch  url:https://example.com

# monitorar só o bloco principal de uma notícia
/watch  url:https://g1.globo.com/rj  selector:main

# checar de 20 em 20s
/watch  url:https://example.com/api/status  interval:20

# monitorar HTML bruto (incluindo head/meta)
/watch  url:https://example.com  mode:raw

/list
/check  url:https://example.com
/interval  url:https://example.com  seconds:60
/pause   url:https://example.com
/resume  url:https://example.com
/unwatch url:https://example.com
```

---

## Limitações honestas

- **SPAs cujo conteúdo é buscado via AJAX depois do load** (Twitter, Instagram, apps modernos): o texto real não aparece no HTML servido. Você **vai** receber notificação em cada deploy (via assets_hash), mas **não** vai receber "post novo do usuário X" — pra isso precisaria de um headless browser (Playwright), o que sai bem mais caro em CPU/RAM.
- **Cloudflare / anti-bot**: sites atrás de challenges podem bloquear o bot. Aumente o intervalo e coloque um `User-Agent` mais realista via `.env`.
- **Rate limits do Discord webhook**: 30 msg/min por canal. Se você monitora dezenas de sites que mudam ao mesmo tempo, algumas notificações são descartadas (loga o erro).
- **Conteúdo dinâmico legítimo** (contadores de visitas, "última atualização há 3s", banner rotativo): pode gerar falso-positivo em modo `raw`. Em modo `text` a maioria some porque o extractor remove tags/comentários e normaliza whitespace — o resto você resolve com `selector` apontando pro bloco que interessa.
- **Áreas logadas**: o bot não tem sessão, então só pega o que a URL serve sem cookie.

---

## Estrutura

```
discord-watchdog/
├── run.py                    # entry point
├── requirements.txt
├── .env.example
├── deploy/
│   └── watchdog.service      # unit systemd
└── src/
    ├── config.py             # carrega .env
    ├── db.py                 # persistência SQLite
    ├── fetcher.py            # HTTP + ETag/Last-Modified
    ├── extractor.py          # BeautifulSoup: texto visível + assets
    ├── differ.py             # text_diff / raw_diff / assets_diff
    ├── notifier.py           # webhook Discord com embed
    ├── watcher.py            # scheduler (APScheduler) + orquestração
    └── bot.py                # discord.py + slash commands
```
