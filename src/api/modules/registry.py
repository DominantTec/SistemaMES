"""Registry — único lugar que sabe quais módulos existem, resolve flags contra
`is_enabled()`, monta o catálogo de permissões e registra os routers. Mesmo espírito
do registry do sistema de lojas: `instalar(app)` roda uma vez no startup, e é aqui
que a flag de instalação vira ausência de rota (o router de um módulo desligado
nunca é registrado — 404, não 403) e ausência de permissão no catálogo.
"""
from fastapi import FastAPI

from api.modules.manifesto import Modulo
from api.services.auth import PERFIS_ORDEM
from api.services.db import USA_POSTGRES
from api.services.settings import is_enabled

def _modulos():
    # import tardio: manifestos importa os routers, que importam este módulo (ciclo)
    from api.modules.manifestos import MODULOS
    return MODULOS


def __getattr__(nome):          # `registry.MODULOS` continua funcionando, sem importar manifestos no topo
    if nome == "MODULOS":
        return _modulos()
    raise AttributeError(nome)


_catalogo: dict[str, frozenset[str]] = {}
_instalado = False


def habilitado(modulo: Modulo) -> bool:
    if modulo.requer_postgres and not USA_POSTGRES:
        return False
    return modulo.flag is None or is_enabled(modulo.flag)


def _conferir_dependencias(habilitados: set[str]) -> None:
    for m in _modulos():
        if m.nome not in habilitados:
            continue
        faltando = [dep for dep in m.depende_de if dep not in habilitados]
        if faltando:
            raise RuntimeError(
                f"Módulo '{m.nome}' depende de {faltando}, que não está habilitado. "
                f"Ajuste MODULES no .env."
            )


def _montar_catalogo(habilitados: set[str]) -> dict[str, frozenset[str]]:
    papeis: dict[str, set[str]] = {p: set() for p in PERFIS_ORDEM}
    for m in _modulos():
        if m.nome not in habilitados:
            continue
        for permissao in m.permissoes:
            eh_gerenciar = permissao.endswith(":gerenciar")
            minimo = dict(m.minimos).get(permissao) or (m.gerenciar_minimo if eh_gerenciar else m.ver_minimo)
            rank_minimo = PERFIS_ORDEM[minimo]
            for papel, rank in PERFIS_ORDEM.items():
                if rank >= rank_minimo:
                    papeis[papel].add(permissao)
    return {papel: frozenset(perms) for papel, perms in papeis.items()}


def instalar(app: FastAPI) -> None:
    """Resolve flags, valida dependências, monta o catálogo de permissões e
    registra os routers dos módulos habilitados. Chamado uma vez no startup."""
    global _catalogo, _instalado

    from api.domains.nucleo.erros import instalar_handlers
    instalar_handlers(app)          # ErroNegocio -> 400/404/409/422

    habilitados = {m.nome for m in _modulos() if habilitado(m)}
    _conferir_dependencias(habilitados)
    _catalogo = _montar_catalogo(habilitados)

    for m in _modulos():
        if m.nome in habilitados and m.router is not None:
            app.include_router(m.router)

    _instalado = True


def permissoes_do_papel(papel: str) -> frozenset[str]:
    return _catalogo.get(papel, frozenset())
