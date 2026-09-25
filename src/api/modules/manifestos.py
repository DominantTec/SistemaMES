"""Um `Modulo` por domínio — lista explícita e ordenada (não é scan de diretório;
ordem legível por humano, mesmo espírito do registry do sistema de lojas).

`overview` fica sem `:gerenciar` de propósito — é leitura pública (painéis de TV,
sem login, ver Fase 3), não tem ação de escrita própria.
"""
from api.modules.manifesto import Modulo
from api.routers.auth import router as auth_router
from api.routers.line import router as line_router
from api.routers.machine import router as machine_router
from api.routers.overview import router as overview_router
from api.routers.config import router as config_router
from api.routers.historico import router as historico_router
from api.routers.ordens import router as ordens_router
from api.routers.alertas import router as alertas_router
from api.routers.manutencao import router as manutencao_router
from api.routers.twin import router as twin_router
from api.domains.cadastros.router import router as cadastros_router
from api.domains.estoque.router import router as estoque_router
from api.domains.comercial.router import router as comercial_router
from api.domains.suprimentos.router import router as suprimentos_router
from api.domains.pcp.router import router as pcp_router
from api.domains.ia.router import router as ia_router
from api.domains.financeiro.router import router as financeiro_router
from api.domains.qualidade.router import router as qualidade_router
from api.domains.ativos.router import router as ativos_router
from api.domains.pessoas.router import router as pessoas_router
from api.domains.integracoes.router import router as integracoes_router, publica as api_publica_router
from api.domains.fiscal.router import router as fiscal_router
from api.domains.relatorios.router import router as relatorios_router

MODULOS: tuple[Modulo, ...] = (
    Modulo(nome="linhas", router=line_router, permissoes=("linhas:ver",)),
    Modulo(nome="maquinas", router=machine_router, permissoes=("maquinas:ver",)),
    Modulo(nome="overview", router=overview_router, permissoes=("overview:ver",)),
    Modulo(nome="config", router=config_router,
           permissoes=("config:ver", "config:gerenciar")),
    Modulo(nome="historico", router=historico_router, permissoes=("historico:ver",)),
    Modulo(nome="ordens", router=ordens_router, flag="op",
           permissoes=("ordens:ver", "ordens:gerenciar")),
    Modulo(nome="alertas", router=alertas_router, flag="alertas",
           permissoes=("alertas:ver", "alertas:gerenciar")),
    Modulo(nome="manutencao", router=manutencao_router, flag="os",
           permissoes=("manutencao:ver", "manutencao:gerenciar")),
    # Gêmeo digital: estado leve, what-if, previsão, saúde, otimização. `:gerenciar` = calibrar
    # o modelo e (futuramente) aplicar recomendações no CLP.
    Modulo(nome="twin", router=twin_router, permissoes=("twin:ver", "twin:gerenciar")),
    # ── PCP 2.0 (banco unificado) ──
    Modulo(nome="cadastros", router=cadastros_router, flag="cadastros", requer_postgres=True,
           permissoes=("cadastros:ver", "cadastros:gerenciar")),
    Modulo(nome="estoque", router=estoque_router, flag="estoque", requer_postgres=True, depende_de=("cadastros",),
           permissoes=("estoque:ver", "estoque:gerenciar")),
    Modulo(nome="comercial", router=comercial_router, flag="comercial", requer_postgres=True, depende_de=("cadastros", "estoque"),
           permissoes=("comercial:ver", "comercial:gerenciar")),
    Modulo(nome="suprimentos", router=suprimentos_router, flag="suprimentos", requer_postgres=True, depende_de=("cadastros", "estoque"),
           permissoes=("suprimentos:ver", "suprimentos:gerenciar")),
    Modulo(nome="pcp", router=pcp_router, flag="pcp", requer_postgres=True, depende_de=("cadastros", "estoque", "comercial", "suprimentos"),
           permissoes=("pcp:ver", "pcp:gerenciar")),
    Modulo(nome="financeiro", router=financeiro_router, flag="financeiro", requer_postgres=True, depende_de=("comercial", "suprimentos", "pcp"),
           permissoes=("financeiro:ver", "financeiro:gerenciar"), ver_minimo="supervisor", gerenciar_minimo="gestor"),
    # `qualidade:liberar` (liberar lote bloqueado) é decisão de gestor, separada de registrar inspeção.
    Modulo(nome="qualidade", router=qualidade_router, flag="qualidade", requer_postgres=True, depende_de=("cadastros", "estoque"),
           permissoes=("qualidade:ver", "qualidade:gerenciar", "qualidade:liberar"), minimos=(("qualidade:liberar", "gestor"),)),
    Modulo(nome="ativos", router=ativos_router, flag="ativos", requer_postgres=True, depende_de=("cadastros",),
           permissoes=("ativos:ver", "ativos:gerenciar")),
    Modulo(nome="pessoas", router=pessoas_router, flag="pessoas", requer_postgres=True, depende_de=("cadastros",), ver_minimo="supervisor",
           permissoes=("pessoas:ver", "pessoas:gerenciar")),
    # Integrações são assunto de gestor (chaves e webhooks abrem a fábrica para fora). A API pública autentica por chave, não por sessão.
    Modulo(nome="integracoes", router=integracoes_router, flag="integracoes", requer_postgres=True, ver_minimo="gestor", gerenciar_minimo="gestor",
           permissoes=("integracoes:ver", "integracoes:gerenciar")),
    Modulo(nome="api_publica", router=api_publica_router, flag="integracoes", requer_postgres=True, depende_de=("cadastros", "estoque", "comercial", "pcp", "financeiro")),
    Modulo(nome="fiscal", router=fiscal_router, flag="fiscal", requer_postgres=True, depende_de=("comercial",), ver_minimo="supervisor", gerenciar_minimo="gestor",
           permissoes=("fiscal:ver", "fiscal:gerenciar")),
    Modulo(nome="relatorios", router=relatorios_router, flag="relatorios", requer_postgres=True, depende_de=("cadastros",), ver_minimo="supervisor",
           permissoes=("relatorios:ver",)),
    # Agentes de IA: `ia:ver` = conversar/ver ações; `ia:gerenciar` (só gestor) = níveis de autonomia, lições. Aprovar uma ação exige a
    # permissão do TIPO da ação (ex.: pcp:gerenciar), não `ia:*`.
    Modulo(nome="ia", router=ia_router, flag="ia", requer_postgres=True, gerenciar_minimo="gestor",
           permissoes=("ia:ver", "ia:gerenciar")),
    # Exceção à regra geral: mesmo ":ver" é exclusivo de gestor aqui — listar
    # usuários já era assim desde a Fase 3, não afrouxa só por causa do padrão.
    Modulo(nome="usuarios", router=auth_router,
           permissoes=("usuarios:ver", "usuarios:gerenciar"),
           ver_minimo="gestor", gerenciar_minimo="gestor"),
)
