"""O contrato de um módulo — Fase 4 do plano multi-cliente.

Deliberadamente mais simples que o `Modulo` do sistema de lojas (referência que
inspirou este padrão): sem `permissoes_do_funcionario` (aqui são 3 papéis —
operador/supervisor/gestor —, não 2) e sem `tabelas` (o Alembic da Fase 2 não
depende de import de model Python pra saber o schema — é SQL cru versionado, então
não existe o risco de `DROP TABLE` de módulo desligado que motivou aquele campo lá).

Cada módulo aqui é só metadado apontando pro router que já existe em
`api/routers/` — não um pacote próprio com models/service/repository. Fatiar a
lógica de negócio (`services/queries/_core.py`) por domínio é um refactor maior,
deliberadamente fora desta fase.
"""
from dataclasses import dataclass
from typing import Optional

from fastapi import APIRouter


@dataclass(frozen=True)
class Modulo:
    nome: str
    router: Optional[APIRouter] = None
    # Ex.: ("ordens:ver", "ordens:gerenciar"). Por padrão ":ver" vai pros 3 papéis
    # (ver_minimo="operador") e ":gerenciar" só pros papéis com rank >=
    # gerenciar_minimo. Módulo "usuarios" é a exceção: ver_minimo="gestor" também —
    # listar usuários já era exclusivo de gestor desde a Fase 3, não é pra afrouxar
    # isso só porque ":ver" normalmente é liberado geral.
    permissoes: tuple[str, ...] = ()
    ver_minimo: str = "operador"
    gerenciar_minimo: str = "supervisor"
    depende_de: tuple[str, ...] = ()
    # None = sempre ativo. Senão, é a mesma string checada por
    # api.services.settings.is_enabled() (env var MODULES) — não introduz um
    # mecanismo de configuração novo, só formaliza o que já existe.
    flag: Optional[str] = None
    # Domínios do PCP 2.0 (ERP/PCP/IA) vivem no banco unificado: sem `DB_BACKEND=postgres` o módulo nem sobe.
    requer_postgres: bool = False
    # Permissões com perfil mínimo PRÓPRIO (ex.: {"qualidade:liberar": "gestor"}); as demais seguem ver_minimo/gerenciar_minimo.
    minimos: tuple[tuple[str, str], ...] = ()
