# Checker Bot — Discord

Um bot para Discord que analisa contas do X/Twitter e devolve um veredito sobre a
probabilidade da conta estar sendo operada por um invasor / bot promocional.

Replica o comportamento do "Checker Twitter" do Telegram: você chama `/check @conta`
e o bot puxa os últimos ~20 tweets, olha de qual **cliente** (source) cada tweet
foi postado, e sinaliza contas que estão postando de fontes esquisitas
(`Guest Manager`, `TweetDeck`, etc.), típico de invasões para promover
shitcoin / airdrop.

## Modos de operação

O bot tem **dois modos** que você escolhe no `.env`:

| Modo | `.env` | Custo | Precisão | Setup |
|------|--------|-------|----------|-------|
| **Heurístico** (padrão) | `USE_TWSCRAPE=false` | R$ 0 | Média (por conteúdo, sem `source`) | 2 minutos |
| **Source real** (avançado) | `USE_TWSCRAPE=true` | R$ 0, mas exige contas descartáveis do X | Alta (idêntico ao bot do Telegram) | ~15 minutos |

Você pode começar no modo heurístico hoje mesmo e migrar depois sem trocar código.

### Modo heurístico — como o veredito é calculado

Não temos acesso ao campo `source` gratuitamente via API oficial, então o modo
padrão analisa **padrões de conteúdo** dos últimos 20 tweets:

- Tickers (`$WARP`, `$SOL`…) combinados com palavras-chave (`airdrop`, `claim`,
  `mint`, `presale`, `whitelist`, `going live`).
- Links em TLDs suspeitos (`.xyz`, `.top`, `.click`, `.buzz`, `.fund`, `.app`,
  `.finance`).
- Rajadas temporais (3+ tweets em menos de 10 minutos).

É menos preciso que o bot do Telegram — pode dar falso-positivo em contas
legitimamente de crypto — mas pega os casos óbvios de invasão.

### Modo source real — como funciona

Usa a biblioteca [`twscrape`](https://github.com/vladkens/twscrape) para consultar
o GraphQL interno do X. Isso exige uma ou mais **contas descartáveis do X** logadas
uma única vez. A partir daí o bot lê o `sourceLabel` exato de cada tweet, igual
o bot original do Telegram faz.

## Setup — passo a passo

### 1. Criar o bot no Discord

1. Abra <https://discord.com/developers/applications> → **New Application**.
2. Aba **Bot** → **Reset Token** → copie o token.
3. Nada de intents privilegiados é necessário.
4. Aba **OAuth2 → URL Generator**:
   - Scopes: `bot` **e** `applications.commands`
   - Permissões do bot: `Send Messages`, `Embed Links`, `Read Message History`
5. Abra a URL gerada e convide o bot para o seu servidor.

### 2. Instalar dependências

No PowerShell, dentro desta pasta:

```powershell
cd C:\Users\mthws0x\Projects\Bets-Foward\checker_bot
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

### 3. Configurar `.env`

Abra `.env` e cole seu token:

```dotenv
DISCORD_TOKEN=cole_o_token_aqui
TWEETS_TO_ANALYZE=20
USE_TWSCRAPE=false
```

### 4. Rodar

```powershell
python main.py
```

Aguarde a linha `[checker] Online como <nome do bot>` e a sincronização dos
comandos slash. No Discord digite `/` e você deve ver `check` e `checker_status`.

## Uso

```
/check @amyy_yanggg
/check https://x.com/fractality_fi
/check MarZubricky
```

O bot responde com um embed idêntico em espírito ao do Telegram: lista de
`sources` encontrados, tweets suspeitos com trechinho + link, e uma linha final
de **Verdict** (`Clean N/N` ou `SUSPEITO N/M`).

Use `/checker_status` para ver qual provider está ativo.

## Ativando o modo `source real` (opcional, mas recomendado)

Se você quiser resultado **idêntico ao bot do Telegram**:

### A) Instalar a lib

```powershell
.\.venv\Scripts\Activate.ps1
pip install twscrape
```

### B) Preparar contas descartáveis do X

Você vai precisar de **1 a 3 contas do X que você não use para nada**. Elas serão
usadas como "leitoras" — o bot faz login uma vez, guarda os cookies em `accounts.db`
e nunca mais precisa dos passwords. Se uma cair em suspensão você troca.

Boa prática:

- Criar via [temp-mail.org](https://temp-mail.org) ou similar
- Não seguir ninguém, não postar nada — só criar e logar
- Idealmente com um número virtual (SMS-Activate, etc.) se o X pedir verificação

Passe as credenciais num arquivo `contas.txt` (uma por linha), formato:

```text
username1:password1:email1@example.com:email_password1
username2:password2:email2@example.com:email_password2
```

### C) Popular o `accounts.db` do twscrape

```powershell
twscrape add_accounts contas.txt username:password:email:email_password
twscrape login_accounts
```

O `login_accounts` abre uma sessão para cada conta, resolve challenge se aparecer
e salva os cookies em `accounts.db`. Se der erro em alguma, você pode reintentar
com `twscrape relogin <username>`.

### D) Ligar no `.env`

```dotenv
USE_TWSCRAPE=true
TWSCRAPE_ACCOUNTS_DB=accounts.db
```

Reinicie `python main.py`. Rode `/checker_status` — deve mostrar `provider: twscrape`.
Agora `/check @conta` vai usar `sourceLabel` real.

**Se o bot não achar o `accounts.db` ou o `twscrape` não estiver instalado, ele
cai automaticamente pro modo heurístico** e reporta o motivo em `/checker_status`.

## Custos — resumo honesto

| Item | Custo |
|------|-------|
| API do X (oficial) | ❌ não usada |
| Discord bot | R$ 0 |
| Hospedagem | R$ 0 se rodar na sua máquina; qualquer VPS de R$ 10/mês serve |
| `fxtwitter.com` | R$ 0 (público) |
| `twscrape` | R$ 0 (biblioteca open-source) |
| Contas descartáveis do X | R$ 0 (só o trabalho de criar) |

**Total: zero.** O único "custo" é o tempo de criar as contas do X se você quiser
o modo source-real.

## Estrutura

```
checker_bot/
├── main.py          # bot, slash commands, orquestração
├── providers.py     # FxTwitterProvider (grátis) + TwscrapeProvider (source real)
├── analyzer.py      # allowlist de sources + heurísticas de conteúdo
├── formatting.py    # embed do Discord no estilo do bot do Telegram
├── requirements.txt
├── .env.example
├── .gitignore
└── README.md
```

## Rodando 24/7

Enquanto o `python main.py` estiver rodando o bot fica online. Opções:

- **Deixar o PC ligado** com o terminal aberto (mais simples).
- **Windows Task Scheduler** com trigger "at logon" apontando pra
  `checker_bot\.venv\Scripts\python.exe checker_bot\main.py`.
- **Uma VPS baratinha** (Oracle Cloud Free Tier ou Contabo de R$ 15/mês) rodando
  em `screen` / `tmux` / `systemd`.

## Limitações conhecidas

- Contas privadas não são analisáveis por nenhum dos modos.
- No modo `twscrape`, se todas as contas forem suspensas, o bot para de responder
  até você repor.
- A allowlist de `STANDARD_SOURCES` em `analyzer.py` é conservadora. Se você ver
  falsos-positivos frequentes de algum cliente legítimo (ex.: um app regional),
  é só adicionar lá.

## Licença

Uso pessoal. Não me responsabilizo por bans de contas descartáveis do X — é a
mesma zona cinza em que qualquer scraper vive.
