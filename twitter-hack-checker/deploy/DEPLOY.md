# Deploy — Checker Bot na VPS Ubuntu (root)

Guia direto para colocar o bot rodando 24/7 na sua VPS.

Alvo: **`root@217.196.60.21`** em Ubuntu 22.04/24.04.

Tempo estimado: **5-10 minutos** se você já tem acesso SSH funcionando.

---

## Pré-requisitos no seu Windows

Você precisa ter o cliente SSH da Microsoft (vem por padrão no Windows 10+).
Confira abrindo o PowerShell:

```powershell
ssh -V
scp -V
tar --version
```

Se algum retornar erro de "comando não encontrado", instale o **OpenSSH Client**
em: Configurações → Aplicativos → Recursos opcionais → Adicionar recurso →
"OpenSSH Client".

## Passo 1 — Empacotar o projeto (Windows)

No PowerShell da sua máquina, dentro da pasta pai do projeto:

```powershell
cd C:\Users\mthws0x\Projects\Bets-Foward

tar --exclude='checker_bot/.venv' `
    --exclude='checker_bot/__pycache__' `
    --exclude='checker_bot/_*.tmp' `
    --exclude='checker_bot/_*.py' `
    -czf checker_bot.tar.gz checker_bot
```

Isso cria `checker_bot.tar.gz` na pasta `Bets-Foward/`, contendo:

- Todo o código (`main.py`, `providers.py`, etc.)
- Seu `.env` já configurado
- Seu `accounts.db` já com a sessão da `@0xClaraaa` gravada
- A pasta `deploy/` com o script de instalação
- **Sem** `.venv` (que é Windows-specific e será recriada na VPS)

## Passo 2 — Enviar pra VPS

Ainda no PowerShell:

```powershell
scp checker_bot.tar.gz root@217.196.60.21:/opt/
```

Na primeira conexão o SSH vai perguntar se você confia no host. Digite `yes`.
Depois vai pedir a senha do root — cole a que sua VPS mandou por email/painel.

## Passo 3 — Instalar na VPS

Conecte via SSH:

```powershell
ssh root@217.196.60.21
```

Já dentro da VPS:

```bash
cd /opt
tar -xzf checker_bot.tar.gz
rm checker_bot.tar.gz
cd checker_bot
bash deploy/install_on_vps.sh
```

O script `install_on_vps.sh` vai:

1. Instalar Python 3 + venv + pip (via `apt-get`)
2. Criar `.venv` dentro de `/opt/checker_bot/`
3. Instalar `discord.py`, `twscrape`, etc.
4. Reduzir permissões de `.env` e `accounts.db` para `600` (só root lê)
5. Instalar o unit file em `/etc/systemd/system/checker-bot.service`
6. Habilitar auto-start no boot
7. Iniciar o bot já

Ao final ele imprime o status e as últimas 20 linhas de log. Você deve ver
algo tipo:

```
● checker-bot.service - Checker Bot - Discord Twitter account checker
     Loaded: loaded (/etc/systemd/system/checker-bot.service; enabled; preset: enabled)
     Active: active (running) since ...

... [checker] provider ativo: twscrape (source real, contas em accounts.db)
... [checker] 2 slash command(s) sincronizado(s).
... [checker] Online como <SeuBot>#0000
```

## Passo 4 — Verificar no Discord

O bot já deve aparecer online no seu servidor. Rode:

```
/checker_status
/check @elonmusk
```

Se responder com o embed, tá funcionando 24/7. Fim.

---

## Comandos úteis no dia-a-dia

Todos rodados via SSH na VPS:

```bash
journalctl -u checker-bot -f          # logs em tempo real (Ctrl+C pra sair)
journalctl -u checker-bot -n 100      # últimas 100 linhas
systemctl status checker-bot          # está rodando?
systemctl restart checker-bot         # reiniciar
systemctl stop checker-bot            # parar
systemctl start checker-bot           # subir
systemctl disable checker-bot         # não iniciar no boot
```

## Como atualizar o código depois de mudar algo no Windows

Pipeline enxuto — do Windows:

```powershell
cd C:\Users\mthws0x\Projects\Bets-Foward
tar --exclude='checker_bot/.venv' `
    --exclude='checker_bot/__pycache__' `
    --exclude='checker_bot/_*.tmp' `
    --exclude='checker_bot/_*.py' `
    -czf checker_bot.tar.gz checker_bot
scp checker_bot.tar.gz root@217.196.60.21:/opt/
ssh root@217.196.60.21 "cd /opt && tar -xzf checker_bot.tar.gz && rm checker_bot.tar.gz && systemctl restart checker-bot && journalctl -u checker-bot -n 20 --no-pager"
```

Isso: empacota → sobe → extrai → reinicia → mostra os 20 últimos logs. Se o
código mudar as dependências (novo pacote no `requirements.txt`), rode antes
`ssh root@217.196.60.21 "cd /opt/checker_bot && .venv/bin/pip install -r requirements.txt"`.

## Como trocar o token do Discord ou os cookies do X depois

**Trocar `DISCORD_TOKEN`:**

```bash
ssh root@217.196.60.21
nano /opt/checker_bot/.env      # edita a linha do DISCORD_TOKEN
systemctl restart checker-bot
```

**Trocar cookies do X (se @0xClaraaa for suspensa ou expirar):**

Do seu Windows, extraia cookies novos (Chrome DevTools → Application → Cookies)
e execute:

```powershell
ssh root@217.196.60.21
# na VPS:
cd /opt/checker_bot
rm accounts.db                 # apaga sessão antiga
.venv/bin/python setup_twscrape.py    # cola os cookies novos quando pedir
systemctl restart checker-bot
```

## Segurança — recomendações finais

1. **Troque a senha SSH do root** ou, melhor, configure autenticação por chave
   (`ssh-keygen` + `ssh-copy-id`) e desabilite login por senha em
   `/etc/ssh/sshd_config`.

2. **Rode o bot como usuário dedicado** (não-root) para reduzir superfície de
   ataque. Se quiser fazer isso depois:

   ```bash
   useradd -r -s /bin/false -d /opt/checker_bot checkerbot
   chown -R checkerbot:checkerbot /opt/checker_bot
   sed -i 's/User=root/User=checkerbot/' /etc/systemd/system/checker-bot.service
   systemctl daemon-reload && systemctl restart checker-bot
   ```

3. **UFW/firewall:** o bot só faz saída (Discord + X). Não precisa abrir porta.
   Se você tem UFW ativo, garanta que a saída está liberada
   (`ufw default allow outgoing`).

4. **Rotacionar credenciais:** o token do Discord e a senha da `@0xClaraaa`
   passaram pelo nosso chat — trocar ambos depois que tudo estiver rodando.

## Troubleshooting rápido

| Sintoma | Causa provável | Solução |
|---------|----------------|---------|
| `systemctl status` mostra `activating` em loop, `Restart=on-failure` disparando | Token do Discord inválido | `nano .env`, corrigir, `systemctl restart checker-bot` |
| Log diz `provider ativo: fxtwitter` (queria twscrape) | `accounts.db` não subiu no tar | Refazer o `tar` e conferir se o arquivo tá lá |
| `/check` retorna "unauthorized" ou "401" | Cookies do X expiraram | Refazer setup dos cookies (seção acima) |
| Nada aparece no Discord | Bot não foi convidado no servidor, ou faltou scope `applications.commands` | Refazer URL de convite no Developer Portal |
| `ModuleNotFoundError: twscrape` | `pip install` falhou no install script | `cd /opt/checker_bot && .venv/bin/pip install -r requirements.txt` |
