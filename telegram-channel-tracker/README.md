# Bets-Foward V2

Encaminha mensagens de canais do Telegram para um canal do Discord.

Novidades da V2 em relação à V1:

- **Gerenciamento pelo próprio Discord**: em vez de editar `config.yaml` e
  reiniciar, você adiciona/remove canais em runtime via slash commands.
- **Destino único**: todas as mensagens vão para um único canal Discord
  configurado no `.env` (`DISCORD_DESTINATION_CHANNEL_ID`).
- **Autorização por role**: só quem tem o role
  `DISCORD_MANAGER_ROLE_ID` pode usar os comandos.
- **Limite de 20 canais** (global) imposto pelo `ChannelStore`.
- **Persistência**: a lista de canais fica em `channels.json`
  (gitignored) — sobrevive a restarts.

## Setup

1. Instale dependências (Python 3.11+ recomendado):

   ```powershell
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. Copie `.env.example` para `.env` e preencha:

   - `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `TELEGRAM_PHONE` — do
     [my.telegram.org/apps](https://my.telegram.org/apps).
   - `DISCORD_BOT_TOKEN` — do [Developer Portal](https://discord.com/developers/applications).
   - `DISCORD_DESTINATION_CHANNEL_ID` — ID do canal do Discord para
     onde tudo vai ser encaminhado. Ative o Developer Mode nas
     configurações do Discord e clique com o botão direito no canal
     → **Copy Channel ID**.
   - `DISCORD_MANAGER_ROLE_ID` — ID do role autorizado a usar os
     comandos (mesmo processo).
   - `DISCORD_GUILD_ID` *(opcional, mas recomendado em dev)*: ID do
     servidor Discord. Se preenchido, os slash commands ficam
     disponíveis imediatamente naquela guild. Deixe em branco para
     registro global (pode demorar até 1h para propagar).

3. Convide o bot com as permissões mínimas: **View Channel**, **Send
   Messages**, **Embed Links**, **Attach Files**, **Use Slash
   Commands**. Para o convite, use o escopo `bot` + `applications.commands`.

## Rodando

```powershell
python main.py
```

Na primeira execução, o Telethon vai pedir o código enviado ao seu
Telegram para autenticar a conta.

## Comandos disponíveis no Discord

Todos exigem o role configurado em `DISCORD_MANAGER_ROLE_ID`.

| Comando | Descrição |
|---|---|
| `/canais adicionar canal:<@user \| t.me/... \| ID>` | Adiciona um canal do Telegram à lista (máx. 20). |
| `/canais remover canal:<@user \| t.me/... \| ID>` | Remove um canal da lista. |
| `/canais listar` | Mostra os canais atuais com nome, username e ID. |

### Formatos aceitos para `canal`

- Username: `@meucanal` ou `meucanal`.
- Link: `https://t.me/meucanal` ou `t.me/meucanal` (também aceita links
  para mensagem tipo `t.me/meucanal/123` — o bot pega só o username).
- ID numérico: `-1002336623429` (o formato que aparece nos logs do
  Telethon).

> ⚠️ Convites privados (`t.me/+abcd...` ou `joinchat/...`) não são
> suportados: a conta Telegram configurada precisa **já estar dentro
> do canal**. Uma vez dentro, use o ID numérico ou o username.

## Como funciona

- `channel_store.py` — persiste a lista em `channels.json` com escrita
  atômica e `asyncio.Lock`. Impõe o limite de 20.
- `telegram_listener.py` — abre um `TelegramClient` (userbot) e
  registra um único handler `NewMessage()` sem filtro fixo; para cada
  evento consulta o store para decidir se encaminha ou ignora, o que
  permite adicionar/remover canais sem reiniciar.
- `discord_sender.py` — expõe o `commands.Bot` para cogs e faz o
  `tree.sync()` no `on_ready`.
- `discord_commands.py` — Cog com o grupo `/canais` e o check de role.
- `main.py` — carrega tudo, registra o cog **antes** de iniciar o
  Discord (para o sync já publicar os comandos) e depois inicia o
  bridge do Telegram.

## Migração da V1

A V1 continua intacta em `../Bets-Foward`. Para migrar as regras do
`config.yaml` da V1 para o `channels.json` da V2, transcreva cada
`telegram: <id>` para uma entrada em `channels.json`:

```json
{
  "channels": [
    {
      "telegram_id": -1002336623429,
      "name": "Canal Telegram 1",
      "username": null,
      "added_by": null,
      "added_at": "2026-09-11T00:00:00+00:00"
    }
  ]
}
```

O destino `discord: <id>` da V1 vira `DISCORD_DESTINATION_CHANNEL_ID`
no `.env`.
