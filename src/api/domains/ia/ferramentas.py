"""Ferramentas (tools) que os agentes podem chamar. Cada uma:
- declara `permissao` do catálogo (o agente só recebe ferramentas que o USUÁRIO da conversa poderia usar);
- devolve dados enxutos e JSON-serializáveis (o resultado entra no contexto do modelo);
- LEITURA por padrão. Escrita só por `propor_acao` (governada, ver `acoes.py`) e `registrar_licao` (aprovada por humano).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Callable, Optional

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from api.domains.ia import acoes, dados, episodios
from api.domains.ia.models import Licao

D = Decimal


@dataclass
class Contexto:
    usuario: str
    papel: str
    agente: str
    permissoes: frozenset[str]
    nivel: int = 1
    conversa_id: Optional[int] = None
    limites: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Ferramenta:
    nome: str
    descricao: str
    schema: dict
    fn: Callable[[Session, dict, Contexto], Any]
    permissao: Optional[str] = None
    minimo_nivel: int = 0

    def definicao(self) -> dict:
        return {"name": self.nome, "description": self.descricao, "input_schema": {"type": "object", **self.schema, "additionalProperties": False}}


def _props(props: dict, obrigatorios: tuple[str, ...] = ()) -> dict:
    return {"properties": props, "required": list(obrigatorios)}


def _f(x, casas: int = 2):
    return None if x is None else round(float(x), casas)


# ── fábrica / PCP ──────────────────────────────────────────────────────────────
def resumo_fabrica(s: Session, a: dict, c: Contexto) -> dict:
    from api.domains.pcp.models import STATUS_ABERTOS, MrpSugestao, OrdemProducao
    from api.domains.comercial.models import PedidoVenda
    from api.domains.estoque import service as estoque
    from api.domains.ia.models import Acao
    hoje = date.today()
    ops = s.scalars(select(OrdemProducao).where(OrdemProducao.status.in_(STATUS_ABERTOS))).all()
    por_status: dict[str, int] = {}
    for o in ops:
        por_status[o.status] = por_status.get(o.status, 0) + 1
    atrasadas = [o for o in ops if o.necessario_em and ((o.fim_planejado and o.fim_planejado.date() > o.necessario_em) or o.necessario_em < hoje)]
    pedidos = s.execute(select(PedidoVenda.status, func.count()).where(PedidoVenda.status.in_(("aprovado", "em_producao", "parcial"))).group_by(PedidoVenda.status)).all()
    return {"hoje": hoje.isoformat(), "ordens_abertas": len(ops), "ordens_por_status": por_status,
            "ordens_atrasadas": [{"ordem_id": o.id, "numero": o.numero, "necessario_em": o.necessario_em.isoformat() if o.necessario_em else None,
                                  "fim_planejado": o.fim_planejado.isoformat() if o.fim_planejado else None} for o in atrasadas[:10]],
            "pedidos_de_venda_abertos": {st: n for st, n in pedidos},
            "itens_abaixo_do_minimo": len(estoque.posicoes(s, abaixo_minimo=True, limit=1000)),
            "sugestoes_mrp_pendentes": s.scalar(select(func.count()).select_from(MrpSugestao).where(MrpSugestao.status == "sugerida")),
            "acoes_de_ia_pendentes": s.scalar(select(func.count()).select_from(Acao).where(Acao.status == "proposta"))}


def buscar_itens(s: Session, a: dict, c: Contexto) -> list:
    from api.domains.cadastros import service as cad
    return [{"id": i.id, "codigo": i.codigo, "descricao": i.descricao, "tipo": i.tipo, "unidade": i.unidade, "lead_time_dias": i.lead_time_dias,
             "estoque_minimo": _f(i.estoque_minimo), "preco_venda": _f(i.preco_venda), "custo_padrao": _f(i.custo_padrao)}
            for i in cad.listar_itens(s, q=a.get("q"), tipo=a.get("tipo"), limit=min(int(a.get("limite", 15)), 50))]


def posicao_estoque(s: Session, a: dict, c: Contexto) -> list:
    from api.domains.estoque import service as estoque
    linhas = estoque.posicoes(s, q=a.get("q"), abaixo_minimo=bool(a.get("abaixo_minimo")), limit=min(int(a.get("limite", 20)), 60))
    return [{"item_id": l["item"].id, "codigo": l["item"].codigo, "descricao": l["item"].descricao, "fisico": _f(l["fisico"]), "reservado": _f(l["reservado"]),
             "disponivel": _f(l["disponivel"]), "minimo": _f(l["item"].estoque_minimo), "abaixo_minimo": l["abaixo_minimo"]} for l in linhas]


def pedidos_venda(s: Session, a: dict, c: Contexto) -> list:
    from api.domains.comercial import service as pv
    return [{"id": p.id, "numero": p.numero, "cliente_id": p.cliente_id, "status": p.status, "entrega_prometida": p.entrega_prometida.isoformat() if p.entrega_prometida else None,
             "total": _f(p.total), "itens": [{"item_id": i.item_id, "quantidade": _f(i.quantidade), "atendida": _f(i.quantidade_atendida)} for i in p.itens]}
            for p in pv.listar(s, status=a.get("status"), limit=min(int(a.get("limite", 15)), 40))]


def pedidos_compra(s: Session, a: dict, c: Contexto) -> list:
    from api.domains.suprimentos import service as pc
    return [{"id": p.id, "numero": p.numero, "fornecedor_id": p.fornecedor_id, "status": p.status,
             "previsao_entrega": p.previsao_entrega.isoformat() if p.previsao_entrega else None, "total": _f(p.total),
             "itens": [{"item_id": i.item_id, "pendente": _f(i.pendente)} for i in p.itens]}
            for p in pc.listar(s, status=a.get("status"), limit=min(int(a.get("limite", 15)), 40))]


def ordens_producao(s: Session, a: dict, c: Contexto) -> list:
    from api.domains.pcp import service as ops
    return [{"id": o.id, "numero": o.numero, "item_id": o.item_id, "quantidade": _f(o.quantidade), "produzida": _f(o.quantidade_produzida),
             "refugo": _f(o.quantidade_refugo), "status": o.status, "prioridade": o.prioridade, "necessario_em": o.necessario_em.isoformat() if o.necessario_em else None,
             "inicio_planejado": o.inicio_planejado.isoformat() if o.inicio_planejado else None, "fim_planejado": o.fim_planejado.isoformat() if o.fim_planejado else None,
             "operacoes": [{"seq": x.sequencia, "centro": x.centro_trabalho_id, "boa": _f(x.quantidade_boa), "status": x.status} for x in o.operacoes]}
            for o in ops.listar(s, status=a.get("status"), abertas=bool(a.get("abertas", True)), limit=min(int(a.get("limite", 15)), 40))]


def explodir_bom(s: Session, a: dict, c: Contexto) -> dict:
    from api.domains.cadastros import service as cad
    exp, itens = cad.explodir_item(s, int(a["item_id"]), D(str(a.get("quantidade", 1))))
    return {"itens": [{"item": itens[n.item_id].codigo, "descricao": itens[n.item_id].descricao, "nivel": n.nivel, "quantidade": _f(n.quantidade, 3)} for n in exp.itens[:60]],
            "consolidado": {itens[i].codigo: _f(q, 3) for i, q in exp.consolidada().items()}}


def sugestoes_mrp(s: Session, a: dict, c: Contexto) -> list:
    from api.domains.pcp import mrp_service
    return [{"id": x.id, "item_id": x.item_id, "tipo": x.tipo, "quantidade": _f(x.quantidade), "liberar_em": x.liberar_em.isoformat(),
             "necessario_em": x.necessario_em.isoformat(), "atrasada": x.atrasada, "origens": (x.detalhes or {}).get("origens", [])}
            for x in mrp_service.listar_sugestoes(s, tipo=a.get("tipo"), limit=min(int(a.get("limite", 30)), 80))]


def executar_mrp(s: Session, a: dict, c: Contexto) -> dict:
    from api.domains.pcp import mrp_service
    ex, sugs, res = mrp_service.executar(s, horizonte_dias=int(a.get("horizonte_dias", 90)), usuario=f"agente:{c.agente}")
    return {"execucao_id": ex.id, "resumo": ex.resumo, "alertas": res.alertas[:10]}


def carga_centros(s: Session, a: dict, c: Contexto) -> list:
    from api.domains.pcp import agenda_service as ags
    dias = int(a.get("dias", 14))
    linhas = ags.carga(s, date.today(), date.today() + timedelta(days=dias))
    return [{"centro_id": l["centro_id"], "dia": l["dia"].isoformat(), "horas": _f(l["horas"]), "utilizacao_pct": _f(l["utilizacao_pct"], 0)} for l in linhas]


def simular_agenda(s: Session, a: dict, c: Contexto) -> dict:
    from api.domains.pcp import agenda_service as ags
    parados = {int(k): [date.fromisoformat(d) for d in v] for k, v in (a.get("centros_parados") or {}).items()}
    over = {int(k): int(v) for k, v in (a.get("prioridade_override") or {}).items()}
    base, _ = ags.simular(s)
    cen, _ = ags.simular(s, regra=a.get("regra", "edd"), centros_parados=parados or None, prioridade_override=over or None,
                         excluir=tuple(int(x) for x in a.get("excluir", [])))
    fim = lambda r_: {o: max(j.fim for j in r_.janelas if j.ordem_id == o).isoformat() for o in {j.ordem_id for j in r_.janelas}}
    return {"atrasos_base": len(base.atrasos), "atrasos_cenario": len(cen.atrasos), "detalhe_atrasos_cenario": [
        {"ordem_id": x["ordem_id"], "dias_atraso": x["dias_atraso"]} for x in cen.atrasos[:15]], "fim_por_ordem_base": fim(base), "fim_por_ordem_cenario": fim(cen)}


def promessa_entrega(s: Session, a: dict, c: Contexto) -> dict:
    from api.domains.pcp import agenda_service as ags
    r = ags.promessa_entrega(s, int(a["item_id"]), D(str(a["quantidade"])))
    return {**r, "data_prometida": r["data_prometida"].isoformat()}


# ── máquinas / processo ─────────────────────────────────────────────────────────
def listar_maquinas(s: Session, a: dict, c: Contexto) -> list:
    from api.services.db import run_query
    df = run_query("SELECT i.id_ihm, i.tx_name, COALESCE(i.tx_tipo_maquina,'') AS tipo, l.tx_name AS linha FROM dbo.tb_ihm i "
                   "JOIN dbo.tb_linha_producao l ON l.id_linha_producao = i.id_linha_producao ORDER BY i.id_ihm")
    return [{"id": int(r["id_ihm"]), "nome": r["tx_name"], "tipo": r["tipo"], "linha": r["linha"]} for _, r in df.iterrows()]


def estado_maquina(s: Session, a: dict, c: Contexto) -> dict:
    mid = int(a["machine_id"])
    m = dados.maquina(mid)
    if m is None:
        return {"erro": f"Máquina {mid} não encontrada"}
    vals = dados.ultimos_valores(mid)
    return {"maquina": m, "ultimos_valores": {k: {"valor": _f(v["valor"], 3), "quando": v["quando"]} for k, v in list(vals.items())[:80]}}


def serie_maquina(s: Session, a: dict, c: Contexto) -> dict:
    return dados.estatisticas(int(a["machine_id"]), a["tag"], float(a.get("minutos", 60)))


def _exige_bausano(mid: int) -> dict:
    m = dados.maquina(mid)
    if m is None:
        raise ValueError(f"Máquina {mid} não encontrada")
    if "bausano" not in m["tipo"].lower():
        raise ValueError(f"O gêmeo digital só está disponível para a Extrusora Bausano (a máquina {mid} é '{m['tipo'] or 'sem tipo'}')")
    return m


def simular_twin(s: Session, a: dict, c: Contexto) -> dict:
    from api.services.twin import telemetria as tw
    mid = int(a["machine_id"])
    _exige_bausano(mid)
    r = tw.simular_cenario(mid, rpm_pct=float(a.get("rpm_pct", 100)), offset_c=float(a.get("offset_c", 0)),
                           motores_ativos=a.get("motores_ativos"), horizonte_min=float(a.get("horizonte_min", 30)))
    return {"cenario": r["cenario"], "resumo": r["resumo"], "eventos": r["eventos"][:10]}


def otimizar_twin(s: Session, a: dict, c: Contexto) -> dict:
    from api.services.twin import telemetria as tw
    mid = int(a["machine_id"])
    _exige_bausano(mid)
    return tw.otimizar_cenario(mid, a.get("motores_ativos"))


def previsao_maquina(s: Session, a: dict, c: Contexto) -> dict:
    from api.services.twin import telemetria as tw
    mid = int(a["machine_id"])
    _exige_bausano(mid)
    return tw.previsao(mid, int(a.get("janela_min", 15)))


def saude_maquina(s: Session, a: dict, c: Contexto) -> dict:
    from api.services.twin import telemetria as tw
    mid = int(a["machine_id"])
    _exige_bausano(mid)
    return tw.saude(mid, int(a.get("janela_min", 15)))


def analisar_ciclo_operacao(s: Session, a: dict, c: Contexto) -> dict:
    """O caso-âncora: aprende com o histórico como a pressão reage à rotação e diz se compensa operar em ciclos."""
    from api.services.twin.fisica_bausano import DEFAULT
    mid = int(a["machine_id"])
    _exige_bausano(mid)
    horas = float(a.get("horas", 24))
    df = dados.serie_processo(mid, horas * 60)
    if df.empty:
        return {"suficiente": False, "mensagem": f"Sem telemetria da máquina {mid} nas últimas {horas:.0f} h."}
    eps = episodios.segmentar(df)
    r = episodios.analisar_ciclos(eps, pressao_parada=DEFAULT.pressao_parada, descanso_min=a.get("descanso_min"))
    return {**r.para_dict(), "episodios_encontrados": len(eps), "episodios": [e.para_dict() for e in eps[-8:]],
            "aviso_metodologico": "Correlação do histórico, não causalidade: valide no gêmeo digital (simular_twin) antes de propor ao processo."}


# ── financeiro / custos ─────────────────────────────────────────────────────────
def resumo_financeiro(s: Session, a: dict, c: Contexto) -> dict:
    from api.domains.financeiro import service as fin
    return fin.resumo(s)


def fluxo_caixa(s: Session, a: dict, c: Contexto) -> list:
    from api.domains.financeiro import service as fin
    return [{**j, "de": j["de"].isoformat(), "ate": j["ate"].isoformat()} for j in fin.fluxo_caixa(s, dias=int(a.get("dias", 60)), passo=int(a.get("passo", 7)))]


def custo_ordem(s: Session, a: dict, c: Contexto) -> dict:
    from api.domains.custos import service as custos
    return custos.custo_ordem(s, int(a["ordem_id"]))


def margem_pedido(s: Session, a: dict, c: Contexto) -> dict:
    from api.domains.custos import service as custos
    return custos.margem_pedido(s, int(a["pedido_id"]))


# ── qualidade / ativos / pessoas ────────────────────────────────────────────────
def indicadores_qualidade(s: Session, a: dict, c: Contexto) -> dict:
    from api.domains.qualidade import service as q
    return q.indicadores(s)


def cep_caracteristica(s: Session, a: dict, c: Contexto) -> dict:
    from api.domains.qualidade import service as q
    r = q.cep(s, int(a["carac_id"]), int(a.get("ultimas", 60)))
    r["pontos"] = r["pontos"][-15:]                          # o modelo não precisa da série inteira: estatísticas + últimos pontos
    return r


def preventivas_status(s: Session, a: dict, c: Contexto) -> list:
    from api.domains.ativos import service as at
    return [{"plano_id": x.plano.id, "centro_id": x.plano.centro_id, "nome": x.plano.nome, "status": x.status, "percentual": round(x.percentual, 1),
             "dias_desde": x.dias_desde, "horas_desde": round(x.horas_desde, 1)} for x in at.situacao(s) if x.status != "ok"]


def confiabilidade_maquina(s: Session, a: dict, c: Contexto) -> dict:
    from api.domains.ativos import service as at
    return at.confiabilidade(s, int(a["machine_id"]), dias=int(a.get("dias", 90)))


def cobertura_equipe(s: Session, a: dict, c: Contexto) -> list:
    from api.domains.pessoas import service as pe
    return pe.cobertura(s, date.fromisoformat(a["data"]) if a.get("data") else date.today())


# ── ações e memória ─────────────────────────────────────────────────────────────
def propor_acao(s: Session, a: dict, c: Contexto) -> dict:
    ac = acoes.propor(s, agente=c.agente, tipo=a["tipo"], parametros=a.get("parametros") or {}, justificativa=a["justificativa"], conversa_id=c.conversa_id)
    return {"acao_id": ac.id, "status": ac.status, "risco": ac.risco, "previa": ac.previa, "automatica": ac.automatica,
            "proximo_passo": "executada automaticamente (faixa segura)" if ac.status == "executada" else "aguardando aprovação de um gestor na tela de Ações de IA"}


def registrar_licao(s: Session, a: dict, c: Contexto) -> dict:
    lic = Licao(agente=c.agente, texto=a["texto"].strip()[:1000], evidencia=a.get("evidencia"))
    s.add(lic)
    s.flush()
    return {"licao_id": lic.id, "status": "proposta — só entra no meu contexto depois que um gestor aprovar"}


def _t(nome, desc, props, obrig, fn, perm=None, nivel=0):
    return Ferramenta(nome, desc, _props(props, obrig), fn, perm, nivel)


I, N, S_, B = {"type": "integer"}, {"type": "number"}, {"type": "string"}, {"type": "boolean"}
FERRAMENTAS: dict[str, Ferramenta] = {f.nome: f for f in (
    _t("resumo_fabrica", "Visão geral agora: OPs abertas/atrasadas, pedidos, itens abaixo do mínimo, sugestões MRP e ações de IA pendentes. Comece por aqui em perguntas amplas.",
       {}, (), resumo_fabrica, "pcp:ver"),
    _t("buscar_itens", "Busca itens por código/descrição (id, tipo, lead time, custo, preço).", {"q": S_, "tipo": S_, "limite": I}, (), buscar_itens, "cadastros:ver"),
    _t("posicao_estoque", "Estoque físico, reservado e disponível por item; filtre por texto ou só os abaixo do mínimo.", {"q": S_, "abaixo_minimo": B, "limite": I}, (), posicao_estoque, "estoque:ver"),
    _t("pedidos_venda", "Pedidos de venda com status, entrega prometida e itens. status: rascunho|aprovado|em_producao|parcial|atendido|cancelado.", {"status": S_, "limite": I}, (), pedidos_venda, "comercial:ver"),
    _t("pedidos_compra", "Pedidos de compra com status, previsão e pendências. status: rascunho|enviado|parcial|recebido|cancelado.", {"status": S_, "limite": I}, (), pedidos_compra, "suprimentos:ver"),
    _t("ordens_producao", "Ordens de produção (status, quantidades, prazo, janelas planejadas, operações). abertas=true por padrão.", {"status": S_, "abertas": B, "limite": I}, (), ordens_producao, "pcp:ver"),
    _t("explodir_bom", "Explode a BOM multinível de um item para uma quantidade (componentes e consolidado).", {"item_id": I, "quantidade": N}, ("item_id",), explodir_bom, "cadastros:ver"),
    _t("sugestoes_mrp", "Sugestões abertas do MRP (produzir/comprar, quando liberar, origem da demanda).", {"tipo": S_, "limite": I}, (), sugestoes_mrp, "pcp:ver"),
    _t("executar_mrp", "Roda o MRP de novo (substitui as sugestões não convertidas). Use quando o cenário mudou.", {"horizonte_dias": I}, (), executar_mrp, "pcp:gerenciar"),
    _t("carga_centros", "Utilização (%) dos centros de trabalho por dia nos próximos N dias.", {"dias": I}, (), carga_centros, "pcp:ver"),
    _t("simular_agenda", "What-if da programação SEM gravar: máquina parada (centros_parados {id:[YYYY-MM-DD]}), prioridade_override {ordem_id:prioridade}, excluir [ordem_id], regra edd|prioridade|spt. Compara atrasos e fim por ordem com o plano base.",
       {"regra": S_, "centros_parados": {"type": "object"}, "prioridade_override": {"type": "object"}, "excluir": {"type": "array", "items": I}}, (), simular_agenda, "pcp:ver"),
    _t("promessa_entrega", "Data que dá para prometer para uma quantidade de um item (estoque, senão simula produção no fim da fila + espera de material).", {"item_id": I, "quantidade": N}, ("item_id", "quantidade"), promessa_entrega, "pcp:ver"),
    _t("listar_maquinas", "Lista as máquinas (id, nome, tipo, linha).", {}, (), listar_maquinas, "maquinas:ver"),
    _t("estado_maquina", "Últimos valores de todas as tags de uma máquina (pressão, corrente, temperaturas, rotação, alarmes…).", {"machine_id": I}, ("machine_id",), estado_maquina, "maquinas:ver"),
    _t("serie_maquina", "Estatísticas (min/máx/média/último/tendência) de uma tag nos últimos N minutos. Ex.: tag 'pressao_cabeca_bar'.", {"machine_id": I, "tag": S_, "minutos": N}, ("machine_id", "tag"), serie_maquina, "maquinas:ver"),
    _t("simular_twin", "Simula no gêmeo digital (Extrusora Bausano) um cenário: rpm_pct (20–150), offset_c (setpoint), motores_ativos, horizonte_min. Devolve risco, pressão, corrente, vazão e eventos (ex.: parada por pressão).",
       {"machine_id": I, "rpm_pct": N, "offset_c": N, "motores_ativos": I, "horizonte_min": N}, ("machine_id",), simular_twin, "twin:ver"),
    _t("otimizar_twin", "Recomendação prescritiva do gêmeo digital: ajuste que maximiza a vazão dentro dos limites seguros.", {"machine_id": I, "motores_ativos": I}, ("machine_id",), otimizar_twin, "twin:ver"),
    _t("previsao_maquina", "Tendência e tempo estimado até o limite (pressão, corrente) — previsão de parada.", {"machine_id": I, "janela_min": I}, ("machine_id",), previsao_maquina, "twin:ver"),
    _t("saude_maquina", "Índice de saúde por peça (motores, zonas) e desvios do modelo.", {"machine_id": I, "janela_min": I}, ("machine_id",), saude_maquina, "twin:ver"),
    _t("analisar_ciclo_operacao", "Aprende com o histórico (episódios) como a pressão reage à rotação e diz se compensa operar em CICLOS (opera X min, descansa Y) ou contínuo; devolve modelo, R², ganho e avisos.",
       {"machine_id": I, "horas": N, "descanso_min": N}, ("machine_id",), analisar_ciclo_operacao, "twin:ver"),
    _t("resumo_financeiro", "Contas a receber e a pagar: total em aberto, vencido e aging (a vencer, 1–30, 31–60, 61+ dias) e saldo líquido.", {}, (), resumo_financeiro, "financeiro:ver"),
    _t("fluxo_caixa", "Fluxo de caixa projetado por janelas (entradas, saídas, saldo acumulado) a partir dos vencimentos em aberto.", {"dias": I, "passo": I}, (), fluxo_caixa, "financeiro:ver"),
    _t("custo_ordem", "Custo padrão × real de uma OP (material, máquina, variação %, custo do refugo). Só OPs com produção apontada.", {"ordem_id": I}, ("ordem_id",), custo_ordem, "financeiro:ver"),
    _t("margem_pedido", "Receita, custo e margem (R$ e %) de um pedido de venda, por linha.", {"pedido_id": I}, ("pedido_id",), margem_pedido, "financeiro:ver"),
    _t("indicadores_qualidade", "Qualidade: nº de inspeções, taxa de aprovação, NCs abertas e as características que mais reprovam.", {}, (), indicadores_qualidade, "qualidade:ver"),
    _t("cep_caracteristica", "CEP de uma característica medida (média, σ, limites de controle, Cp/Cpk, regras violadas: tendência, deslocamento, ponto fora).", {"carac_id": I, "ultimas": I}, ("carac_id",), cep_caracteristica, "qualidade:ver"),
    _t("preventivas_status", "Planos de manutenção preventiva vencidos ou próximos de vencer (por calendário ou horas de uso).", {}, (), preventivas_status, "ativos:ver"),
    _t("confiabilidade_maquina", "MTTR, MTBF e nº de chamados de manutenção de uma máquina (machine_id = id da IHM) nos últimos N dias.", {"machine_id": I, "dias": I}, ("machine_id",), confiabilidade_maquina, "ativos:ver"),
    _t("cobertura_equipe", "Cobertura de pessoas qualificadas por centro de trabalho num dia (YYYY-MM-DD; padrão hoje).", {"data": S_}, (), cobertura_equipe, "pessoas:ver"),
    _t("propor_acao", "Propõe UMA ação governada (aprovação humana conforme o nível). Tipos: " + ", ".join(sorted(acoes.TIPOS)) + ". 'parametros' depende do tipo; 'justificativa' deve dizer o quê, por quê e com base em qual dado.",
       {"tipo": S_, "parametros": {"type": "object"}, "justificativa": S_}, ("tipo", "parametros", "justificativa"), propor_acao, None, 2),
    _t("registrar_licao", "Registra uma lição aprendida (padrão observado) para revisão de um gestor. Só use com evidência concreta.", {"texto": S_, "evidencia": {"type": "object"}}, ("texto",), registrar_licao, None, 1),
)}


def disponiveis(ctx: Contexto) -> list[Ferramenta]:
    """Só o que o usuário pode usar E o nível do agente permite."""
    return [f for f in FERRAMENTAS.values()
            if (f.permissao is None or f.permissao in ctx.permissoes) and ctx.nivel >= f.minimo_nivel]
