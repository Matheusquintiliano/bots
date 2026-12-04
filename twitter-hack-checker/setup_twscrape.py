"""
Helper interativo para adicionar uma conta do X ao twscrape via COOKIES.

Uso:
    python setup_twscrape.py

Ele:
  1. Pede o username e os cookies `auth_token` e `ct0` (colados via prompt).
  2. Adiciona a conta em `accounts.db` já ativa (o twscrape não precisa
     fazer nenhum fluxo de login — os cookies já provam a sessão).
  3. Faz um teste rápido pra confirmar que os cookies funcionam.

Não precisa de senha, email nem código de verificação.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from twscrape import API, AccountsPool


ROOT = Path(__file__).resolve().parent
DEFAULT_DB = ROOT / "accounts.db"


def _prompt(text: str) -> str:
    while True:
        value = input(text).strip()
        if value:
            return value
        print("  ⚠️  Campo obrigatório. Tenta de novo.")


async def main() -> None:
    print("=" * 72)
    print(" Setup twscrape — adiciona conta do X via cookies (auth_token + ct0)")
    print("=" * 72)
    print()
    print(f"Banco de contas: {DEFAULT_DB}")
    print("(o arquivo já está no .gitignore, nunca vai pro git)")
    print()
    print("Se você ainda não pegou os cookies, siga o README do bot ou olhe")
    print("as instruções abaixo do output desse script. Volta e roda de novo.")
    print()

    username = _prompt("Username do X (sem @, ex.: 0xClaraaa): ").lstrip("@")
    auth_token = _prompt("Cole o valor do cookie 'auth_token': ").strip()
    ct0 = _prompt("Cole o valor do cookie 'ct0': ").strip()

    cookie_string = f"auth_token={auth_token}; ct0={ct0}"

    print()
    print(f"Adicionando @{username} em {DEFAULT_DB.name}...")

    pool = AccountsPool(str(DEFAULT_DB))
    try:
        await pool.add_account_cookies(username, cookie_string)
    except Exception as exc:
        print(f"❌ Erro ao adicionar conta: {exc}")
        sys.exit(1)

    print(f"  ✓ conta @{username} adicionada.")
    print()

    # Estatísticas do pool
    print("-" * 72)
    print(" Status do pool")
    print("-" * 72)
    try:
        stats = await pool.stats()
        for key in ("total", "active", "inactive"):
            print(f"  {key}: {stats.get(key, 0)}")
    except Exception as exc:
        print(f"  (não foi possível ler stats: {exc})")

    print()

    # Teste rápido: buscar um perfil público qualquer
    print("-" * 72)
    print(" Teste rápido — buscando @twitter pra validar a sessão")
    print("-" * 72)
    api = API(pool)
    try:
        user = await api.user_by_login("twitter")
        if user is None:
            print("⚠️  Sessão respondeu, mas não achou @twitter (esquisito).")
            print("   Cookies podem estar aceitos mas com escopo limitado.")
        else:
            print(f"  ✓ sessão válida. @twitter tem {user.followersCount:,} followers.")
    except Exception as exc:
        print(f"❌ Falha na consulta de teste: {exc}")
        print("   Os cookies provavelmente expiraram ou o formato está errado.")
        print("   Confira se copiou auth_token e ct0 corretos e sem espaços.")
        sys.exit(1)

    print()
    print("=" * 72)
    print(" Tudo pronto!")
    print("=" * 72)
    print()
    print("Próximos passos:")
    print("  1. No .env, mude USE_TWSCRAPE=false para USE_TWSCRAPE=true")
    print("  2. Rode:  ..\\.venv\\Scripts\\python.exe main.py")
    print("  3. No Discord, teste:  /check @amyy_yanggg")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nCancelado.")
