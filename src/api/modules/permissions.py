"""Dependency de permissão — substitui o exige_perfil() da Fase 3 (checava a
hierarquia de papel direto); agora checa o catálogo do registry, montado por módulo
em registry.instalar()."""
from fastapi import Depends, HTTPException, status

from api.services.auth import usuario_atual


def exige_permissao(nome: str):
    """`Depends(exige_permissao("ordens:gerenciar"))` — 403 se o papel do usuário
    logado não tiver essa permissão no catálogo montado por registry.instalar()."""
    def _checar(usuario=Depends(usuario_atual)):
        from api.modules import registry   # import tardio: registry -> manifestos -> routers -> permissions (ciclo)
        if nome not in registry.permissoes_do_papel(usuario["tx_role"]):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Sem a permissão '{nome}'.")
        return usuario
    return _checar
