from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from api.services.auth import (
    PERFIS_VALIDOS,
    atualizar_senha,
    buscar_usuario_por_nome,
    contar_usuarios,
    criar_token,
    criar_usuario,
    conferir_senha_desenvolvedor,
    eh_login_desenvolvedor,
    garantir_usuario_desenvolvedor,
    listar_usuarios,
    usuario_atual,
    verificar_senha,
)
from api.modules.permissions import exige_permissao
from api.modules import registry

router = APIRouter(prefix="/api/auth", tags=["auth"])


class RegistrarBody(BaseModel):
    tx_name: str
    senha: str
    tx_role: str = "operador"


class LoginBody(BaseModel):
    tx_name: str
    senha: str


class TrocarSenhaBody(BaseModel):
    senha_atual: str
    nova_senha: str


def _usuario_publico(row) -> dict:
    return {
        "id_users": int(row["id_users"]),
        "tx_name": row["tx_name"],
        "tx_role": row["tx_role"],
        # Fase 5 (frontend "menu por permissão") vai consumir isto — expor já
        # não custa nada, são os mesmos endpoints de sempre.
        "permissoes": sorted(registry.permissoes_do_papel(row["tx_role"])),
        "desenvolvedor": eh_login_desenvolvedor(row["tx_name"]),
    }


def _recusar_nome_reservado(tx_name: str) -> None:
    if eh_login_desenvolvedor(tx_name):
        raise HTTPException(status.HTTP_409_CONFLICT, "Esse nome de usuário é reservado. Escolha outro.")


@router.get("/instalacao")
def instalacao():
    """Sem auth — o frontend usa isto pra decidir entre mostrar login ou o
    formulário de criar o primeiro gestor."""
    return {"precisa_configuracao": contar_usuarios() == 0}


@router.post("/registrar", status_code=status.HTTP_201_CREATED)
def registrar(body: RegistrarBody):
    """Sem token — só funciona quando não existe nenhum usuário ainda (bootstrap).
    O cadastrado vira gestor automaticamente, ignorando o tx_role do corpo (ninguém
    escolhe o próprio papel no primeiro cadastro). Depois do primeiro usuário, use
    /registrar-usuario (exige gestor logado)."""
    if contar_usuarios() > 0:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                             "Já existe usuário cadastrado — faça login como gestor para criar outro.")

    if body.tx_role not in PERFIS_VALIDOS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Perfil inválido. Use um de: {sorted(PERFIS_VALIDOS)}")
    _recusar_nome_reservado(body.tx_name)
    if buscar_usuario_por_nome(body.tx_name) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Já existe um usuário com esse nome.")

    id_users = criar_usuario(body.tx_name, body.senha, "gestor")
    return {"id_users": id_users, "tx_name": body.tx_name, "tx_role": "gestor"}


@router.post("/registrar-usuario", status_code=status.HTTP_201_CREATED)
def registrar_usuario(body: RegistrarBody, _gestor=Depends(exige_permissao("usuarios:gerenciar"))):
    """Criar usuário adicional — exige gestor logado (diferente de /registrar, que
    só existe pro bootstrap do primeiro usuário)."""
    if body.tx_role not in PERFIS_VALIDOS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Perfil inválido. Use um de: {sorted(PERFIS_VALIDOS)}")
    _recusar_nome_reservado(body.tx_name)
    if buscar_usuario_por_nome(body.tx_name) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Já existe um usuário com esse nome.")

    id_users = criar_usuario(body.tx_name, body.senha, body.tx_role)
    return {"id_users": id_users, "tx_name": body.tx_name, "tx_role": body.tx_role}


@router.post("/login")
def login(body: LoginBody):
    if eh_login_desenvolvedor(body.tx_name):
        # Confere só contra o hash do código; a linha do banco existe só para auditoria.
        if not conferir_senha_desenvolvedor(body.senha):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuário ou senha inválidos.")
        row = garantir_usuario_desenvolvedor()
    else:
        row = buscar_usuario_por_nome(body.tx_name)
        if row is None or not bool(row["bl_ativo"]) or not verificar_senha(body.senha, row["tx_password"]):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuário ou senha inválidos.")

    token = criar_token(int(row["id_users"]), row["tx_name"], row["tx_role"], row["dt_senha_alterada_em"])
    return {"token": token, "usuario": _usuario_publico(row)}


@router.get("/me")
def me(usuario=Depends(usuario_atual)):
    return _usuario_publico(usuario)


@router.post("/trocar-senha")
def trocar_senha(body: TrocarSenhaBody, usuario=Depends(usuario_atual)):
    if eh_login_desenvolvedor(usuario["tx_name"]):
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                             "A senha do desenvolvedor só muda pelo script scripts/definir_senha_desenvolvedor.py.")
    completo = buscar_usuario_por_nome(usuario["tx_name"])
    if not verificar_senha(body.senha_atual, completo["tx_password"]):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Senha atual incorreta.")
    atualizar_senha(int(usuario["id_users"]), body.nova_senha)
    return {"ok": True}


@router.get("/usuarios")
def usuarios(_gestor=Depends(exige_permissao("usuarios:ver"))):
    return listar_usuarios()
