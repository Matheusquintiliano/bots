#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# Instala o Checker Bot como servico systemd na VPS.
# Executar como root, dentro de /opt/checker_bot, DEPOIS de ter feito upload
# dos arquivos do projeto e do .env + accounts.db.
#
#   cd /opt/checker_bot
#   bash deploy/install_on_vps.sh
# ---------------------------------------------------------------------------
set -euo pipefail

INSTALL_DIR="/opt/checker_bot"
SERVICE_NAME="checker-bot"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"

echo "==> Verificando pre-requisitos..."
if [[ $EUID -ne 0 ]]; then
    echo "ERRO: rode como root (sudo bash deploy/install_on_vps.sh)"
    exit 1
fi

if [[ ! -f "$INSTALL_DIR/main.py" ]]; then
    echo "ERRO: $INSTALL_DIR/main.py nao existe."
    echo "      Faca upload dos arquivos antes de rodar este script."
    exit 1
fi

if [[ ! -f "$INSTALL_DIR/.env" ]]; then
    echo "ERRO: $INSTALL_DIR/.env nao existe."
    echo "      Faca upload do .env antes de rodar este script."
    exit 1
fi

if [[ ! -f "$INSTALL_DIR/accounts.db" ]]; then
    echo "AVISO: $INSTALL_DIR/accounts.db nao existe."
    echo "       Se USE_TWSCRAPE=true no .env, o bot vai cair pra modo heuristico."
fi

echo "==> Instalando dependencias do sistema..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip ca-certificates

echo "==> Criando virtualenv em $INSTALL_DIR/.venv ..."
cd "$INSTALL_DIR"
if [[ ! -d ".venv" ]]; then
    python3 -m venv .venv
fi
./.venv/bin/pip install --quiet --upgrade pip
./.venv/bin/pip install --quiet -r requirements.txt

echo "==> Restringindo permissoes de arquivos sensiveis..."
chmod 600 "$INSTALL_DIR/.env"
[[ -f "$INSTALL_DIR/accounts.db" ]] && chmod 600 "$INSTALL_DIR/accounts.db"

echo "==> Instalando systemd unit em $SERVICE_FILE ..."
cp "$INSTALL_DIR/deploy/checker-bot.service" "$SERVICE_FILE"
systemctl daemon-reload
systemctl enable "$SERVICE_NAME.service" >/dev/null 2>&1
systemctl restart "$SERVICE_NAME.service"

sleep 2

echo ""
echo "==> Status do servico:"
systemctl --no-pager --lines=15 status "$SERVICE_NAME.service" || true

echo ""
echo "==> Ultimas linhas do log:"
journalctl -u "$SERVICE_NAME.service" --no-pager -n 20 || true

echo ""
echo "==========================================================================="
echo "  Instalado. Comandos uteis:"
echo "==========================================================================="
echo "  journalctl -u $SERVICE_NAME -f        # logs em tempo real"
echo "  systemctl restart $SERVICE_NAME       # reiniciar"
echo "  systemctl stop $SERVICE_NAME          # parar"
echo "  systemctl status $SERVICE_NAME        # status"
echo "  systemctl disable $SERVICE_NAME       # desligar auto-start no boot"
echo "==========================================================================="
