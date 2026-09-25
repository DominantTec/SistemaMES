"""Qualidade, pessoas/ativos/manutenção, MRP+agenda, permissões, API pública/relatórios e volume."""
from __future__ import annotations

import time
from datetime import date, timedelta

import requests

from .base import API, Cliente, D, escalar, sql
from .contexto import Ctx


def qualidade(x: Ctx) -> None:
    c, f, ok = x.c, x.f, x.ok
    x.rel.cenario("QUALIDADE — plano, inspeção, bloqueio de lote, NC, CEP")
    item = x.id("AC-PERFIL6")
    r = c.post("/api/qualidade/planos", {"item_id": item, "nome": "Dimensional", "caracteristicas": [
        {"nome": "Espessura", "tipo": "variavel", "unidade": "mm", "lie": 2.9, "lse": 3.1, "alvo": 3.0},
        {"nome": "Acabamento", "tipo": "atributo"}]})
    ok(r.status == 201, "cria plano de inspeção", str(r)[:200])
    plano = r.json
    esp, aca = [ch["id"] for ch in plano["caracteristicas"]]
    ok(c.post("/api/qualidade/planos", {"item_id": item, "nome": "X", "caracteristicas": [{"nome": "Y", "tipo": "variavel"}]}).status in (400, 422), "variável sem LIE/LSE rejeitada")
    ok(c.post("/api/qualidade/planos", {"item_id": item, "nome": "X", "caracteristicas": [{"nome": "Y", "tipo": "variavel", "lie": 5, "lse": 1}]}).status in (400, 422), "LIE > LSE rejeitado")
    ok(c.post("/api/qualidade/planos", {"item_id": 99999, "nome": "X", "caracteristicas": [{"nome": "Y", "tipo": "atributo"}]}).status in (400, 404, 422), "plano de item inexistente rejeitado")

    lotes = c.get(f"/api/estoque/lotes?item_id={item}").json
    lote = next(l for l in lotes if l["status"] == "liberado")
    r = c.post("/api/qualidade/inspecoes", {"plano_id": plano["id"], "medicoes": {str(esp): 3.02, str(aca): 1}, "lote_id": lote["id"]})
    ok(r.status == 201 and r.json["resultado"] == "aprovado", "inspeção conforme é aprovada", str(r)[:200])
    r = c.post("/api/qualidade/inspecoes", {"plano_id": plano["id"], "medicoes": {str(esp): 3.02}})
    ok(r.status in (400, 422), "inspeção sem todas as medições rejeitada", str(r)[:200])
    r = c.post("/api/qualidade/inspecoes", {"plano_id": plano["id"], "medicoes": {str(esp): 3.02, str(aca): 1, "99999": 1}})
    ok(r.status in (400, 422), "medição de característica de outro plano rejeitada", str(r)[:200])
    r = c.post("/api/qualidade/inspecoes", {"plano_id": plano["id"], "medicoes": {str(esp): 3.5, str(aca): 1}, "lote_id": lote["id"]})
    ok(r.status == 201 and r.json["resultado"] == "reprovado", "espessura 3,5 fora da tolerância → reprovada", str(r)[:200])
    lotes = {l["id"]: l for l in c.get(f"/api/estoque/lotes?item_id={item}").json}
    ok(lotes[lote["id"]]["status"] == "bloqueado", "lote reprovado é BLOQUEADO automaticamente", lotes[lote["id"]]["status"])
    x.esperar_outbox()
    ncs = c.get("/api/qualidade/nao-conformidades?status=aberta").json
    ok(len(ncs) >= 1, "reprovação abre não conformidade", str(ncs)[:200])
    # lote bloqueado não sai na expedição
    saldo_l = D(next((l["saldo"] for l in c.get(f"/api/estoque/itens/{item}").json["locais"] if l["lote_id"] == lote["id"]), 0))
    ped = x.pedido("BETA", [("AC-PERFIL6", 5)])
    r = x.expedir(ped["id"], [(1, 5)])
    lotes_saldo = {l["lote_id"]: D(l["saldo"]) for l in c.get(f"/api/estoque/itens/{item}").json["locais"]}
    ok(r.status != 200 or lotes_saldo.get(lote["id"], 0) == saldo_l, "expedição não consome lote bloqueado", f"status {r.status}, saldo do lote {saldo_l} → {lotes_saldo.get(lote['id'])}")
    # liberar exige justificativa
    ok(c.post(f"/api/qualidade/lotes/{lote['id']}/liberar", {"justificativa": "curta"}).status in (400, 422), "liberar lote exige justificativa (mín. 10 caracteres)")
    ok(c.post(f"/api/qualidade/lotes/{lote['id']}/liberar", {"justificativa": "Reinspeção aprovada pelo responsável"}).status == 200, "libera com justificativa")
    # NC
    nc = ncs[0]
    ok(c.post(f"/api/qualidade/nao-conformidades/{nc['id']}/tratar", {"status": "fechada"}).status in (400, 422), "fechar NC exige disposição, causa e ação")
    r = c.post(f"/api/qualidade/nao-conformidades/{nc['id']}/tratar", {"status": "fechada", "disposicao": "retrabalho", "causa": "Desgaste da matriz", "acao_corretiva": "Trocar matriz"})
    ok(r.status in (200, 422), "trata NC", str(r)[:200])
    ok(c.post("/api/qualidade/nao-conformidades", {"descricao": "x"}).status in (400, 422), "NC com descrição curta rejeitada")
    # CEP
    for i in range(12):
        c.post("/api/qualidade/inspecoes", {"plano_id": plano["id"], "medicoes": {str(esp): 2.95 + (i % 5) * 0.03, str(aca): 1}})
    r = c.get(f"/api/qualidade/cep/{esp}?ultimas=30")
    ok(r.status == 200, "CEP calcula limites de controle", str(r)[:200])
    ok(c.get(f"/api/qualidade/cep/{aca}").status in (400, 422), "CEP de atributo é recusado")
    ok(c.get("/api/qualidade/indicadores").status == 200, "indicadores de qualidade")


def ativos_pessoas(x: Ctx) -> None:
    c, f, ok = x.c, x.f, x.ok
    x.rel.cenario("ATIVOS, PESSOAS, MANUTENÇÃO E ALERTAS")
    centro = f.centros["EXT-01"]
    ok(c.post("/api/ativos/preventivas", {"centro_id": centro, "nome": "Lubrificação", "periodicidade_dias": 30}).status == 201, "cria preventiva por dias")
    ok(c.post("/api/ativos/preventivas", {"centro_id": centro, "nome": "Sem período"}).status in (400, 422), "preventiva sem periodicidade rejeitada", severidade="atencao")
    ok(c.post("/api/ativos/preventivas", {"centro_id": 99999, "nome": "Inexistente", "periodicidade_dias": 10}).status in (400, 404, 422), "preventiva de centro inexistente rejeitada")
    p = c.post("/api/ativos/preventivas", {"centro_id": centro, "nome": "Troca de filtro", "periodicidade_dias": 7, "ultima_execucao": (date.today() - timedelta(days=20)).isoformat()}).json
    ls = c.get("/api/ativos/preventivas").json
    ok(any(y["plano_id"] == p["id"] and y["status"] == "vencida" for y in ls), "preventiva com última execução há 20 dias (ciclo 7) aparece VENCIDA", str([y for y in ls if y['plano_id'] == p['id']])[:200])
    ok(c.post(f"/api/ativos/preventivas/{p['id']}/executar", {"data": date.today().isoformat(), "observacao": "ok"}).status in (200, 201), "registra execução")
    ok(c.post(f"/api/ativos/preventivas/{p['id']}/executar", {"data": (date.today() + timedelta(days=5)).isoformat()}).status in (400, 422), "execução com data futura rejeitada", severidade="atencao")
    ok(c.get(f"/api/ativos/confiabilidade/{f.ihms['EXT-01']}?dias=30").status == 200, "confiabilidade (MTBF/MTTR) responde")
    ok(c.get(f"/api/ativos/confiabilidade/{f.ihms['EXT-01']}?dias=1").status == 422, "confiabilidade com janela < 7 dias rejeitada")

    # pessoas
    col = c.post("/api/pessoas/colaboradores", {"nome": "Ana Operadora", "matricula": "M001", "cargo": "Operadora"}).json
    ok(c.post("/api/pessoas/colaboradores", {"nome": "Duplicada", "matricula": "M001"}).status in (400, 409, 422), "matrícula duplicada rejeitada", severidade="atencao")
    hab = c.post("/api/pessoas/habilidades", {"nome": "Operar extrusora"}).json
    ok(c.post("/api/pessoas/atribuir", {"colaborador_id": col["id"], "habilidade_id": hab["id"], "nivel": 5}).status in (400, 422), "nível 5 rejeitado (1–4)")
    ok(c.post("/api/pessoas/atribuir", {"colaborador_id": col["id"], "habilidade_id": hab["id"], "nivel": 3}).status in (200, 201), "atribui habilidade nível 3")
    ok(c.post("/api/pessoas/requisitos", {"centro_id": centro, "habilidade_id": hab["id"], "nivel_minimo": 2}).status in (200, 201), "exige habilidade no centro")
    r = c.post("/api/pessoas/escala", {"colaborador_id": col["id"], "centro_id": centro, "data": date.today().isoformat(), "turno": "dia"})
    ok(r.status in (200, 201), "escala a colaboradora habilitada", str(r)[:200])
    col2 = c.post("/api/pessoas/colaboradores", {"nome": "Beto Novato", "matricula": "M002"}).json
    r = c.post("/api/pessoas/escala", {"colaborador_id": col2["id"], "centro_id": centro, "data": date.today().isoformat(), "turno": "dia"})
    ok(r.status in (400, 409, 422), "não escala quem não tem a habilitação exigida", str(r)[:200])
    r = c.post("/api/pessoas/escala", {"colaborador_id": col["id"], "centro_id": f.centros["PRE-01"], "data": date.today().isoformat(), "turno": "dia"})
    ok(r.status in (400, 409, 422), "não escala a mesma pessoa em dois centros no mesmo turno", str(r)[:200], severidade="atencao")
    ok(c.get(f"/api/pessoas/cobertura?data={date.today().isoformat()}").status == 200, "cobertura de escala")
    ok(c.get("/api/pessoas/matriz").status == 200 and c.get("/api/pessoas/certificacoes?dias=60").status == 200, "matriz de habilidades e certificações")

    # manutenção (OS) no chão de fábrica
    ihm = f.ihms["EXT-01"]
    r = c.post("/api/manutencao", {"id_ihm": ihm, "nome_ihm": "Extrusora 01", "motivo_abertura": "Ruído no redutor"})
    ok(r.status in (200, 201), "abre OS de manutenção", str(r)[:200])
    os_id = (r.json or {}).get("id_os") or (r.json or {}).get("id") or (r.json or {}).get("os_id")
    if os_id:
        ok(c.patch(f"/api/manutencao/{os_id}/iniciar", {"manutentor": "Zé"}).status == 200, "inicia OS")
        ok(c.patch(f"/api/manutencao/{os_id}/iniciar", {"manutentor": "Zé"}).status == 409, "iniciar OS em andamento de novo é rejeitado")
        ok(c.patch(f"/api/manutencao/{os_id}/concluir", {"problema": "Folga", "solucao": "Troca de rolamento", "manutentor": "Zé"}).status == 200, "conclui OS")
        ok(c.patch(f"/api/manutencao/{os_id}/concluir", {"problema": "x"}).status == 409, "concluir OS já concluída é rejeitado")
        ok(c.patch(f"/api/manutencao/{os_id}/cancelar", {"motivo": "tarde"}).status == 409, "OS concluída não cancela")
    ok(c.patch("/api/manutencao/999999/concluir", {}).status == 409, "OS inexistente não conclui (resposta de erro, não 'ok')")
    ok(c.get("/api/manutencao/stats").status == 200, "estatísticas de manutenção")
    ok(c.post("/api/manutencao", {"id_ihm": 99999}).status in (400, 404, 422), "OS para máquina inexistente rejeitada", severidade="atencao")
    ok(c.get("/api/alertas").status == 200 and c.get("/api/alertas/stats").status == 200, "alertas e estatísticas")


def agenda_mrp(x: Ctx) -> None:
    c, f, ok = x.c, x.f, x.ok
    x.rel.cenario("PCP — MRP com estoque de segurança, agenda, promessa de entrega")
    # política de estoque de segurança gera reposição
    it = c.get(f"/api/cadastros/itens/{x.id('AC-TAMPA')}").json
    it["estoque_seguranca"] = 5000
    ok(c.put(f"/api/cadastros/itens/{x.id('AC-TAMPA')}", it).status == 200, "define estoque de segurança de 5000 tampas")
    r = c.post("/api/pcp/mrp/executar", {"horizonte_dias": 30})
    ok(r.status == 200, "MRP executa", str(r)[:120])
    rep = [s for s in r.json["sugestoes"] if s["item_id"] == x.id("AC-TAMPA") and s["tipo"] == "producao"]
    abertas = D(escalar("SELECT COALESCE(SUM(quantidade - quantidade_produzida),0) FROM erp.ordem_producao WHERE item_id=%s AND status IN ('planejada','firme','liberada','em_execucao')", x.id("AC-TAMPA")))
    ok(rep and sum(D(s["quantidade"]) for s in rep) + x.fisico("AC-TAMPA") + abertas >= 5000,
       "MRP sugere o suficiente (estoque + OPs abertas + sugestão) para repor o estoque de segurança (5000)", str(rep)[:200])
    ok(c.post("/api/pcp/mrp/executar", {"horizonte_dias": 0}).status in (400, 422), "horizonte 0 rejeitado")
    ok(c.post("/api/pcp/mrp/executar", {"horizonte_dias": 9999}).status in (400, 422), "horizonte 9999 rejeitado")
    if rep:
        ok(c.post(f"/api/pcp/mrp/sugestoes/{rep[0]['id']}/descartar").status == 200, "descarta sugestão")
        ok(c.post(f"/api/pcp/mrp/sugestoes/{rep[0]['id']}/descartar").status == 409, "descartar de novo é rejeitado")
    r2 = c.post("/api/pcp/mrp/executar", {"horizonte_dias": 30})
    ok(r2.status == 200 and len(c.get("/api/pcp/mrp/sugestoes").json) == len(r2.json["sugestoes"]), "nova execução substitui as sugestões antigas não convertidas")
    it["estoque_seguranca"] = 0
    c.put(f"/api/cadastros/itens/{x.id('AC-TAMPA')}", it)

    # agenda
    ops = [x.op("AC-SUPORTE", 500, necessario_em=(date.today() + timedelta(days=d)).isoformat(), prioridade=p) for d, p in ((3, 0), (5, 5), (20, 0), (2, 1))]
    r = c.post("/api/pcp/agenda/simular", {"regra": "edd"})
    ok(r.status == 200 and len(r.json["janelas"]) >= 4, "simula a agenda (EDD)", str(r)[:200])
    ok(all(j["fim"] > j["inicio"] for j in r.json["janelas"]), "toda janela termina depois de começar")
    for regra in ("prioridade", "spt"):
        ok(c.post("/api/pcp/agenda/simular", {"regra": regra}).status == 200, f"simula regra {regra}")
    ok(c.post("/api/pcp/agenda/simular", {"regra": "xpto"}).status in (400, 422), "regra inexistente rejeitada")
    # sem sobreposição no mesmo centro
    js = sorted([j for j in r.json["janelas"] if j["centro_id"] == f.centros["PRE-01"]], key=lambda j: j["inicio"])
    ok(all(js[i]["fim"][:19] <= js[i + 1]["inicio"][:19] for i in range(len(js) - 1)), "sem sobreposição de janelas na mesma máquina (capacidade finita)")
    r = c.post("/api/pcp/agenda/reprogramar", {"regra": "edd"})
    ok(r.status == 200, "reprograma e grava as janelas", str(r)[:160])
    g = c.get("/api/pcp/agenda/gantt").json
    ok(len(g) >= 8, "gantt lista as operações programadas", str(len(g)))
    ok(c.get(f"/api/pcp/agenda/carga?desde={date.today()}&ate={date.today() + timedelta(days=30)}").status == 200, "carga por centro")
    ok(c.get(f"/api/pcp/agenda/carga?desde=2026-12-01&ate=2026-01-01").status in (200, 400, 422), "carga com período invertido não quebra")
    r = c.get(f"/api/pcp/promessa?item_id={x.id('AC-SUPORTE')}&quantidade=1000")
    ok(r.status == 200, "promessa de entrega", str(r)[:200])
    ok(c.get(f"/api/pcp/promessa?item_id={x.id('AC-SUPORTE')}&quantidade=0").status == 422, "promessa com quantidade zero rejeitada")
    # centro parado: a agenda desvia/atrasa
    parado = {str(f.centros["PRE-01"]): [(date.today() + timedelta(days=i)).isoformat() for i in range(0, 5)]}
    r2 = c.post("/api/pcp/agenda/simular", {"regra": "edd", "centros_parados": parado})
    ok(r2.status == 200 and min(j["inicio"] for j in r2.json["janelas"] if j["centro_id"] == f.centros["PRE-01"]) >= (date.today() + timedelta(days=5)).isoformat(),
       "prensa parada 5 dias: nada é programado nela nesse período", str(r2)[:160])
    for o in ops:                                                   # limpa
        c.post(f"/api/pcp/ordens/{o['id']}/cancelar")


def permissoes(x: Ctx) -> None:
    c, f, ok = x.c, x.f, x.ok
    x.rel.cenario("SEGURANÇA — perfis, token inválido, rotas protegidas")
    r = requests.get(f"{API}/api/pcp/ordens")
    ok(r.status_code == 401, "sem token = 401", str(r.status_code))
    r = requests.get(f"{API}/api/pcp/ordens", headers={"Authorization": "Bearer lixo.lixo.lixo"})
    ok(r.status_code == 401, "token inválido = 401", str(r.status_code))
    for nome, perfil in (("sim_op", "operador"), ("sim_sup", "supervisor")):
        c.post("/api/auth/registrar-usuario", {"tx_name": nome, "senha": "Sim!Senha2026", "tx_role": perfil})
    op = Cliente(x.rel, "sim_op", "Sim!Senha2026").login()
    sup = Cliente(x.rel, "sim_sup", "Sim!Senha2026").login()
    ok(op.get("/api/pcp/ordens").status == 200, "operador consulta OPs")
    ok(op.post("/api/pcp/ordens", {"item_id": x.id("AC-TAMPA"), "quantidade": 1}).status == 403, "operador não cria OP (403)")
    ok(op.post("/api/comercial/pedidos", {"cliente_id": f.clientes["ALFA"], "itens": [{"item_id": x.id("AC-TAMPA"), "quantidade": 1}]}).status == 403, "operador não cria pedido de venda")
    ok(op.post("/api/financeiro/titulos", {"tipo": "receber", "valor": 1, "vencimento": "2026-12-01", "descricao": "x"}).status == 403, "operador não cria título")
    ok(op.post("/api/auth/registrar-usuario", {"tx_name": "x1", "senha": "Sim!Senha2026", "tx_role": "gestor"}).status == 403, "operador não cria usuário")
    ok(op.get("/api/auth/usuarios").status == 403, "operador não lista usuários")
    ok(op.get("/api/financeiro/resumo").status in (200, 403), "operador e o resumo financeiro responde de forma controlada")
    ok(op.post("/api/cadastros/itens", {"codigo": "HACK", "descricao": "x", "tipo": "acabado"}).status == 403, "operador não cadastra item")
    ok(op.post("/api/estoque/movimentos", {"item_id": x.id("MP-CAIXA"), "tipo": "ajuste", "quantidade": 10}).status == 403, "operador não ajusta estoque")
    ok(sup.get("/api/pcp/ordens").status == 200, "supervisor consulta OPs")
    r = sup.post("/api/pcp/ordens", {"item_id": x.id("AC-TAMPA"), "quantidade": 1})
    x.rel.nota("perfil supervisor cria OP?", f"status {r.status}", "info")
    ok(c.post("/api/auth/registrar-usuario", {"tx_name": "sim_op", "senha": "Sim!Senha2026", "tx_role": "operador"}).status == 409, "usuário duplicado = 409")
    ok(c.post("/api/auth/registrar-usuario", {"tx_name": "zz", "senha": "Sim!Senha2026", "tx_role": "deus"}).status == 400, "perfil inexistente = 400")
    ok(requests.post(f"{API}/api/auth/login", json={"tx_name": "sim_op", "senha": "errada"}).status_code == 401, "senha errada = 401")
    ok(requests.post(f"{API}/api/auth/registrar", json={"tx_name": "invasor", "senha": "abc12345"}).status_code == 401, "bootstrap fechado depois do 1º usuário")
    # injeção / entradas hostis
    r = c.get("/api/cadastros/itens?q=' OR 1=1 --")
    ok(r.status == 200 and isinstance(r.json, list), "busca com aspas/SQL é tratada como texto", str(r)[:120])
    r = c.post("/api/cadastros/pessoas", {"razao_social": "<script>alert(1)</script>", "eh_cliente": True})
    ok(r.status == 201, "texto com HTML é aceito como texto", str(r)[:120])
    r = c.post("/api/cadastros/itens", {"codigo": "X" * 5000, "descricao": "grande", "tipo": "acabado"})
    ok(r.status in (201, 400, 422), "código gigante não derruba o servidor", str(r.status))
    r = c.post("/api/pcp/ordens", {"item_id": x.id("AC-TAMPA"), "quantidade": 1e30})
    ok(r.status in (400, 422), "quantidade astronômica rejeitada (overflow numérico)", f"veio {r.status}: {r.text[:120]}")
    r = c.post("/api/pcp/ordens", {"item_id": x.id("AC-TAMPA"), "quantidade": "abc"})
    ok(r.status == 422, "quantidade não numérica = 422")
    r = c.post("/api/pcp/ordens", {"item_id": x.id("AC-TAMPA"), "quantidade": 0.00001})
    ok(r.status in (400, 422), "quantidade menor que a precisão (0,00001) rejeitada", f"veio {r.status}", severidade="atencao")


def publica_relatorios(x: Ctx) -> None:
    c, f, ok = x.c, x.f, x.ok
    x.rel.cenario("API PÚBLICA (chave) e RELATÓRIOS")
    esc = c.get("/api/integracoes/escopos").json
    r = c.post("/api/integracoes/chaves", {"nome": "ERP externo", "escopos": [e if isinstance(e, str) else e.get("codigo", e.get("escopo")) for e in esc][:3]})
    ok(r.status == 201, "cria chave de API", str(r)[:160])
    chave = (r.json or {}).get("chave") or (r.json or {}).get("token")
    if chave:
        H = {"Authorization": f"Bearer {chave}", "X-API-Key": chave}
        for caminho in ("itens", "estoque", "ordens-producao", "titulos", "pedidos-venda"):
            rr = requests.get(f"{API}/api/publica/v1/{caminho}", headers=H)
            x.rel.nota(f"API pública /{caminho}", f"status {rr.status_code}", "info")
        ok(requests.get(f"{API}/api/publica/v1/itens", headers={"Authorization": "Bearer chave-falsa"}).status_code in (401, 403), "chave falsa é recusada")
    ok(requests.get(f"{API}/api/publica/v1/itens").status_code in (401, 403), "sem chave é recusado")
    rels = c.get("/api/relatorios").json
    nomes = [r_["nome"] if isinstance(r_, dict) else r_ for r_ in rels]
    ok(len(nomes) > 0, "lista de relatórios", str(nomes)[:200])
    for nome in nomes:
        for fmt in ("json", "csv", "xlsx"):
            rr = c.get(f"/api/relatorios/{nome}?formato={fmt}")
            if rr.status not in (200,):
                ok(False, f"relatório {nome} em {fmt}", f"status {rr.status} {rr.text[:150]}")
    ok(c.get("/api/relatorios/nao-existe").status == 404, "relatório inexistente = 404")
    ok(c.get(f"/api/relatorios/{nomes[0]}?formato=pdf").status in (400, 422), "formato inválido rejeitado", severidade="atencao")


def volume(x: Ctx) -> None:
    from concurrent.futures import ThreadPoolExecutor
    c, f, ok = x.c, x.f, x.ok
    x.rel.cenario("VOLUME — 150 OPs, 100 pedidos, 100 compras; tempos e consistência")
    for cod, q in (("MP-CHAPA", 20000), ("MP-CAIXA", 5000), ("MP-GRANULADO", 20000), ("MP-BOBINA", 5000), ("MP-ADESIVO", 5000)):
        x.comprar(cod, q)
    t0 = time.time()
    ops = []
    for i in range(150):
        cod = ("AC-SUPORTE", "AC-TAMPA", "AC-PAINEL")[i % 3]
        ops.append(x.op(cod, 20 + i % 30, necessario_em=(date.today() + timedelta(days=1 + i % 25)).isoformat(), prioridade=i % 4))
    dt = time.time() - t0
    ok(dt < 60, f"cria 150 OPs em {dt:.1f} s", str(dt), severidade="atencao")
    t0 = time.time()
    for o in ops[:100]:
        x.liberar(o["id"])
    x.rel.nota("liberar 100 OPs", f"{time.time() - t0:.1f} s", "info")
    # metade produz até o fim, 20 cancelam antes de produzir, 30 encerram no meio
    resultados = {"fim": 0, "cancelada": 0, "parcial": 0}
    def _produz(o):
        info = x.get_op(o["id"])
        if info["status"] != "em_execucao" and info["status"] != "liberada":
            return
        r = x.produzir_tudo(o["id"])
        return r
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(_produz, ops[:50]))
    for o in ops[:50]:
        if x.get_op(o["id"])["status"] == "encerrada":
            resultados["fim"] += 1
    ok(resultados["fim"] == 50, "50 OPs produzidas até o fim (em paralelo)", str(resultados))
    for o in ops[50:70]:
        if c.post(f"/api/pcp/ordens/{o['id']}/cancelar").status == 200:
            resultados["cancelada"] += 1
    ok(resultados["cancelada"] == 20, "20 OPs canceladas antes de produzir", str(resultados))
    for o in ops[70:100]:
        info = x.get_op(o["id"])
        seq0 = info["operacoes"][0]["sequencia"]
        x.apontar(o["id"], seq0, int(D(info["quantidade"]) / 2))
        if len(info["operacoes"]) > 1:
            x.apontar(o["id"], info["operacoes"][-1]["sequencia"], int(D(info["quantidade"]) / 4))
        if c.post(f"/api/pcp/ordens/{o['id']}/encerrar").status == 200:
            resultados["parcial"] += 1
    ok(resultados["parcial"] == 30, "30 OPs encerradas no meio (short close)", str(resultados))
    # 100 pedidos + expedição
    t0 = time.time()
    peds = []
    for i in range(100):
        cliente = ("ALFA", "BETA", "GAMA")[i % 3]
        peds.append(x.pedido(cliente, [(("AC-SUPORTE", "AC-TAMPA", "AC-PAINEL")[i % 3], 10 + i % 7)]))
    x.rel.nota("100 pedidos criados e aprovados", f"{time.time() - t0:.1f} s", "info")
    enviados = 0
    for p in peds:
        it = p["itens"][0]
        r = x.expedir(p["id"], [(1, float(it["quantidade"]))])
        enviados += r.status == 200
    x.rel.nota("expedições", f"{enviados}/100 (o resto sem estoque)", "info")
    for i in range(100):
        x.comprar(("MP-CHAPA", "MP-CAIXA", "MP-GRANULADO")[i % 3], 50 + i, receber=(i % 2 == 0), forn=("ACO", "QUI")[i % 2])
    x.esperar_outbox(60)
    # consistência global
    ledger = {r[0]: D(r[1]) for r in sql("SELECT item_id, SUM(quantidade) FROM erp.movimento_estoque GROUP BY 1")}
    pos = c.get("/api/estoque/posicao?limit=1000").json
    div = [(p["item"]["codigo"], p["fisico"], ledger.get(p["item"]["id"])) for p in pos if D(p["fisico"]) != ledger.get(p["item"]["id"], D(0))]
    ok(not div, "posição física == ledger em todos os itens", str(div))
    neg = [(p["item"]["codigo"], p["fisico"]) for p in pos if D(p["fisico"]) < 0]
    ok(not neg, "nenhum item com saldo negativo", str(neg), severidade="atencao")
    res_extra = [(p["item"]["codigo"], p["reservado"], p["fisico"]) for p in pos if D(p["reservado"]) > max(D(p["fisico"]), D(0)) + D("0.001")]
    ok(not res_extra, "reservado nunca excede o físico", str(res_extra), severidade="atencao")
    # OPs: produzido = soma dos apontamentos da última operação; entrada de estoque = produzido
    bad = sql("""SELECT o.numero, o.quantidade_produzida, COALESCE((SELECT SUM(a.quantidade_boa) FROM erp.apontamento a JOIN erp.ordem_operacao p ON p.id=a.operacao_id
                 WHERE p.ordem_id=o.id AND p.sequencia=(SELECT MAX(sequencia) FROM erp.ordem_operacao WHERE ordem_id=o.id)),0) AS soma
                 FROM erp.ordem_producao o WHERE o.quantidade_produzida <> COALESCE((SELECT SUM(a.quantidade_boa) FROM erp.apontamento a JOIN erp.ordem_operacao p ON p.id=a.operacao_id
                 WHERE p.ordem_id=o.id AND p.sequencia=(SELECT MAX(sequencia) FROM erp.ordem_operacao WHERE ordem_id=o.id)),0)""")
    ok(not bad, "produzido da OP == soma dos apontamentos da última operação", str(bad[:5]))
    bad = sql("""SELECT o.numero, o.quantidade_produzida, COALESCE(SUM(m.quantidade),0) FROM erp.ordem_producao o
                 LEFT JOIN erp.movimento_estoque m ON m.doc_tipo='ordem_producao' AND m.doc_id=o.id AND m.tipo='entrada_producao'
                 GROUP BY o.id, o.numero, o.quantidade_produzida HAVING o.quantidade_produzida <> COALESCE(SUM(m.quantidade),0)""")
    ok(not bad, "entrada de estoque de cada OP == quantidade produzida", str(bad[:5]))
    bad = sql("""SELECT o.numero FROM erp.ordem_producao o WHERE o.status IN ('cancelada') AND EXISTS (SELECT 1 FROM erp.reserva_estoque r WHERE r.doc_tipo='ordem_producao' AND r.doc_id=o.id AND r.status='ativa')
                 UNION SELECT o.numero FROM erp.ordem_producao o WHERE o.status='encerrada' AND EXISTS (SELECT 1 FROM erp.reserva_estoque r WHERE r.doc_tipo='ordem_producao' AND r.doc_id=o.id AND r.status='ativa')""")
    ok(not bad, "OP cancelada/encerrada não deixa reserva ativa", str(bad[:5]))
    # financeiro: títulos a receber == expedido
    receb = D(escalar("SELECT COALESCE(SUM(valor),0) FROM erp.titulo WHERE tipo='receber' AND origem_tipo='pedido_venda' AND status<>'cancelado'"))
    exped = D(escalar("SELECT COALESCE(SUM(i.quantidade_atendida * i.preco_unitario * (1 - i.desconto_pct/100)),0) FROM erp.pedido_venda_item i"))
    ok(abs(receb - exped) < D("0.01"), "contas a receber de vendas == valor expedido", f"{receb} vs {exped}")
    pago = D(escalar("SELECT COALESCE(SUM(valor),0) FROM erp.titulo WHERE tipo='pagar' AND origem_tipo='pedido_compra' AND status<>'cancelado'"))
    recebido = D(escalar("SELECT COALESCE(SUM(r.quantidade * i.preco_unitario),0) FROM erp.recebimento_item r JOIN erp.pedido_compra_item i ON i.id=r.pedido_item_id"))
    ok(abs(pago - recebido) < D("0.01"), "contas a pagar de compras == valor recebido", f"{pago} vs {recebido}")
    pend = escalar("SELECT count(*) FROM core.outbox_evento WHERE processado_em IS NULL")
    err = escalar("SELECT count(*) FROM core.outbox_evento WHERE tentativas > 0")
    ok(pend == 0 and err == 0, "outbox: nenhum evento pendente nem com erro", f"pendentes {pend}, com tentativas {err}")
    # latência
    lat = {k: sorted(v) for k, v in x.rel.latencias.items() if len(v) >= 20}
    lentas = [(k, f"p95 {v[int(len(v) * .95) - 1]:.0f} ms") for k, v in lat.items() if v[int(len(v) * .95) - 1] > 1500]
    ok(not lentas, "nenhum endpoint frequente com p95 > 1,5 s", str(lentas), severidade="atencao")
