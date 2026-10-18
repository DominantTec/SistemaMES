"""Reseta a senha de um usuário do PCP direto no banco (usa a mesma lógica de hash/invalidação do login).

Roda dentro do container da API, que já tem as variáveis PG_* e o código:

    docker exec -it pcp-v2-api python scripts/resetar_senha.py Bruno
    docker exec -it pcp-v2-api python scripts/resetar_senha.py --listar

Se a imagem for antiga e não tiver este arquivo:

    docker cp scripts/resetar_senha.py pcp-v2-api:/app/scripts/resetar_senha.py

Fora do Docker, rode de `src/` com PG_DSN (ou PG_HOST/PG_PORT/PG_NAME/PG_USER/PG_PASSWORD) definido.
A senha é pedida sem eco no terminal; `--senha` existe para automação, mas fica no histórico do shell.
Trocar a senha invalida as sessões abertas do usuário. `--ativar` também reativa um usuário inativo.
"""
from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api.services.auth import atualizar_senha, buscar_usuario_por_nome, listar_usuarios  # noqa: E402
from api.services.db import run_query_update  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("usuario", nargs="?", help="tx_name do usuário (ex.: Bruno)")
    ap.add_argument("--senha", help="nova senha (se omitida, é pedida sem eco)")
    ap.add_argument("--ativar", action="store_true", help="reativa o usuário se estiver inativo")
    ap.add_argument("--listar", action="store_true", help="só lista os usuários e sai")
    a = ap.parse_args()

    if a.listar:
        for u in listar_usuarios():
            print(f"{u['id_users']:>4}  {u['tx_name']:<24} {u['tx_role']:<12} {'ativo' if u['bl_ativo'] else 'INATIVO'}")
        return 0
    if not a.usuario:
        ap.error("informe o usuário (ou use --listar)")

    u = buscar_usuario_por_nome(a.usuario)
    if u is None:
        print(f"Usuário '{a.usuario}' não existe. Use --listar para ver os cadastrados.", file=sys.stderr)
        return 1

    senha = a.senha
    if not senha:
        senha = getpass.getpass("Nova senha: ")
        if senha != getpass.getpass("Repita a senha: "):
            print("As senhas não conferem.", file=sys.stderr)
            return 1
    if len(senha) < 8:
        print("Use pelo menos 8 caracteres.", file=sys.stderr)
        return 1

    id_users = int(u["id_users"])
    atualizar_senha(id_users, senha)
    if a.ativar:
        run_query_update("UPDATE dbo.tb_users SET bl_ativo = TRUE WHERE id_users = :id", {"id": id_users})
    aviso = ""
    if not u["bl_ativo"] and not a.ativar:
        aviso = " ATENÇÃO: o usuário está INATIVO — rode de novo com --ativar."
    print(f"Senha de '{u['tx_name']}' ({u['tx_role']}) atualizada; sessões antigas invalidadas.{aviso}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
