"""Autenticação (JWT + bcrypt) e checagem de perfil — Fase 3 do plano multi-cliente.

Sem framework de auth (nem Pydantic model pra usuário) de propósito: o resto do
projeto acessa linhas de banco como pandas Series (df.iloc[0]["campo"]), não como
classes tipadas — seguir o mesmo idioma aqui evita introduzir um padrão novo.
"""
import hashlib
import hmac
import os
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
import pandas as pd
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from api.services import credencial_desenvolvedor
from api.services.db import run_query, run_query_update, run_query_insert

SECRET_KEY = os.getenv("AUTH_SECRET_KEY")
ALGORITHM = "HS256"
TOKEN_TTL = timedelta(hours=12)  # dura um turno longo; expira = precisa logar de novo

# Hierarquia de papéis — "supervisor" cobre tudo que "operador" cobre, e assim por
# diante. Granularidade por ação (catálogo de permissões nomeadas) fica pra Fase 4.
PERFIS_ORDEM = {"operador": 0, "supervisor": 1, "gestor": 2}
PERFIS_VALIDOS = frozenset(PERFIS_ORDEM)

_bearer = HTTPBearer(auto_error=False)

# ── Acesso desenvolvedor ──────────────────────────────────────────────────────
# Login fixo da equipe de desenvolvimento, igual em todos os clientes (mesmo molde do
# projeto da máquina de tração). A senha não fica no banco nem no código: só o hash
# PBKDF2 em credencial_desenvolvedor.py (gerado por scripts/definir_senha_desenvolvedor.py).
# No banco existe uma linha em tb_users só para as FKs de auditoria; ela não aparece na
# lista de usuários, não conta para o "primeiro acesso" e não tem senha utilizável.
DESENVOLVEDOR_LOGIN = "desenvolvedor"
_SEM_SENHA = "!desenvolvedor-senha-so-pelo-hash"   # não é um hash bcrypt: verificar_senha sempre falha


def eh_login_desenvolvedor(tx_name) -> bool:
    return str(tx_name or "").strip().lower() == DESENVOLVEDOR_LOGIN


def desenvolvedor_ativo() -> bool:
    return bool(credencial_desenvolvedor.SENHA_HASH)


def conferir_senha_desenvolvedor(senha: str) -> bool:
    if not desenvolvedor_ativo():
        return False
    try:
        _alg, it, salt, esperado = credencial_desenvolvedor.SENHA_HASH.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), bytes.fromhex(salt), int(it))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(dk.hex(), esperado)


def garantir_usuario_desenvolvedor():
    """Cria (ou reativa como gestor) a linha do desenvolvedor em tb_users e a devolve."""
    row = buscar_usuario_por_nome(DESENVOLVEDOR_LOGIN)
    if row is None:
        run_query_insert("""
            INSERT INTO dbo.tb_users (tx_name, tx_password, tx_role)
            OUTPUT INSERTED.id_users
            VALUES (:name, :pwd, 'gestor')
        """, {"name": DESENVOLVEDOR_LOGIN, "pwd": _SEM_SENHA})
    elif row["tx_role"] != "gestor" or not bool(row["bl_ativo"]) or row["tx_password"] != _SEM_SENHA:
        run_query_update("""
            UPDATE dbo.tb_users SET tx_role = 'gestor', bl_ativo = 1, tx_password = :pwd
            WHERE id_users = :id
        """, {"pwd": _SEM_SENHA, "id": int(row["id_users"])})
    return buscar_usuario_por_nome(DESENVOLVEDOR_LOGIN)


def hash_senha(senha: str) -> str:
    return bcrypt.hashpw(senha.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verificar_senha(senha: str, hash_: str) -> bool:
    try:
        return bcrypt.checkpw(senha.encode("utf-8"), hash_.encode("utf-8"))
    except (ValueError, AttributeError):
        # Hash ausente/corrompido (ex.: linha morta pré-existente em tb_users, de
        # antes desta feature) — nunca autentica, só falha fechado.
        return False


def criar_token(id_users: int, tx_name: str, tx_role: str, senha_alterada_em) -> str:
    payload = {
        "sub": str(id_users),
        "tx_name": tx_name,
        "tx_role": tx_role,
        # Vai junto no token pra invalidar sessões antigas ao trocar a senha, sem
        # precisar de tabela de revogação — ver _payload_para_usuario.
        "senha_alterada_em": None if pd.isna(senha_alterada_em) else senha_alterada_em.isoformat(),
        "exp": datetime.now(timezone.utc) + TOKEN_TTL,
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def _carregar_usuario(id_users: int):
    df = run_query("""
        SELECT id_users, tx_name, tx_role, bl_ativo, dt_senha_alterada_em
        FROM dbo.tb_users WHERE id_users = :id
    """, {"id": id_users})
    return None if df.empty else df.iloc[0]


def _payload_para_usuario(payload: dict):
    """Resolve um payload de JWT já decodificado pro usuário atual no banco,
    validando que ele ainda existe, está ativo, e que o token não é anterior à
    última troca de senha. Lança HTTPException 401 — quem chama via WebSocket
    (autenticar_websocket) converte isso em None."""
    row = _carregar_usuario(int(payload["sub"]))
    if row is None or not bool(row["bl_ativo"]):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuário inválido ou desativado.")
    if eh_login_desenvolvedor(row["tx_name"]) and not desenvolvedor_ativo():
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Acesso desenvolvedor desativado.")

    alterada_em = row["dt_senha_alterada_em"]
    if not pd.isna(alterada_em) and payload.get("senha_alterada_em") != alterada_em.isoformat():
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                             "Sessão expirada — a senha foi alterada, faça login novamente.")
    return row


def usuario_atual(credentials: HTTPAuthorizationCredentials = Depends(_bearer)):
    if credentials is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Não autenticado.")
    try:
        payload = jwt.decode(credentials.credentials, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token inválido ou expirado.")
    return _payload_para_usuario(payload)


# ── Acesso a dados (co-locado aqui, não em _core.py — auth é infraestrutura
# transversal, não uma "query" de domínio de produção) ─────────────────────────

def contar_usuarios() -> int:
    df = run_query("SELECT COUNT(*) AS n FROM dbo.tb_users WHERE tx_name <> :dev", {"dev": DESENVOLVEDOR_LOGIN})
    return int(df.iloc[0]["n"])


def buscar_usuario_por_nome(tx_name: str):
    df = run_query("""
        SELECT id_users, tx_name, tx_password, tx_role, bl_ativo, dt_senha_alterada_em
        FROM dbo.tb_users WHERE tx_name = :n
    """, {"n": tx_name})
    return None if df.empty else df.iloc[0]


def criar_usuario(tx_name: str, senha: str, tx_role: str) -> int:
    return run_query_insert("""
        INSERT INTO dbo.tb_users (tx_name, tx_password, tx_role)
        OUTPUT INSERTED.id_users
        VALUES (:name, :pwd, :role)
    """, {"name": tx_name, "pwd": hash_senha(senha), "role": tx_role})


def listar_usuarios() -> list:
    df = run_query("""
        SELECT id_users, tx_name, tx_role, bl_ativo, dt_created_at
        FROM dbo.tb_users WHERE tx_name <> :dev ORDER BY tx_name
    """, {"dev": DESENVOLVEDOR_LOGIN})
    return df.to_dict(orient="records")


def atualizar_senha(id_users: int, nova_senha: str) -> None:
    # Naive/hora local, mesma convenção usada no resto do projeto (GETDATE(), não
    # SYSUTCDATETIME()) para o que a aplicação escreve a partir de agora — truncado
    # a segundo pra bater exatamente com a precisão de DATETIME2(0) na comparação
    # de round-trip em _payload_para_usuario.
    agora = datetime.now().replace(microsecond=0)
    run_query_update("""
        UPDATE dbo.tb_users
        SET tx_password = :pwd, dt_senha_alterada_em = :dt, dt_modified_at = :dt
        WHERE id_users = :id
    """, {"pwd": hash_senha(nova_senha), "dt": agora, "id": id_users})


async def autenticar_websocket(websocket):
    """Mesma checagem de usuario_atual, mas lendo o token de ?token= na URL —
    WebSocket nativo do browser não manda Authorization no handshake. Retorna None
    em qualquer falha (token ausente/inválido/expirado/usuário desativado); quem
    chama fecha a conexão com code 1008, nunca aceita sem validar."""
    token = websocket.query_params.get("token")
    if not token:
        return None
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return _payload_para_usuario(payload)
    except (jwt.PyJWTError, HTTPException):
        return None
