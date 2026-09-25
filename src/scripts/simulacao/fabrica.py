"""Monta a fábrica simulada: máquinas (com IHM), cadastros, BOMs e roteiros — com resultados em peça, metro, kg e m²."""
from __future__ import annotations

from dataclasses import dataclass, field

from .base import Cliente, Relatorio, escalar


# Resultado de cada máquina (ver migration 0010): unidade de saída, valor de 1 pulso do contador e rendimento em unidades do item.
MEDICAO = {
    "EXT-01": {"unidade_saida": "M", "fator_contador": 0.001},        # encoder: 1 pulso = 1 mm; extrusora mede metros de perfil
    "MIS-01": {"unidade_saida": "KG", "fator_contador": 0.1},         # balança do misturador: 1 pulso = 100 g
    "LAM-01": {"unidade_saida": "M", "fator_contador": 1},            # laminadora: metros lineares de bobina
    "INJ-01": {"unidade_saida": "KG", "fator_contador": 0.001},       # injetora pesa a saída em gramas
    "op:AC-PERFIL6:10": {"fator_item": 1 / 6},                        # barra de 6 m: 1 m = 1/6 peça
    "op:AC-PERFILM:10": {"fator_item": 1},                            # vendido por metro: 1 m = 1 m
    "op:AC-PAINEL:10": {"fator_item": 1.25},                          # bobina de 1,25 m de largura: 1 m linear = 1,25 m²
    "op:AC-TAMPA:10": {"fator_item": 4},                              # tampa de 250 g: 1 kg = 4 peças
}


@dataclass
class Fabrica:
    centros: dict[str, int] = field(default_factory=dict)      # codigo -> id
    ihms: dict[str, int] = field(default_factory=dict)         # codigo -> id_ihm
    itens: dict[str, int] = field(default_factory=dict)        # codigo -> id
    clientes: dict[str, int] = field(default_factory=dict)
    fornecedores: dict[str, int] = field(default_factory=dict)


def _garantir_linha_e_ihms(c: Cliente, f: Fabrica) -> None:
    linha = escalar("SELECT id_linha_producao FROM tb_linha_producao WHERE tx_name = 'Linha Simulada'")
    if linha is None:
        linha = escalar("INSERT INTO tb_linha_producao (tx_name) VALUES ('Linha Simulada') RETURNING id_linha_producao")
    for tipo in ("Prensa", "Extrusora Sim", "Misturador", "Laminadora", "Injetora"):
        c.post("/api/config/tipos-maquina", {"nome": tipo, "descricao": "simulação"})
    maquinas = [("PRE-01", "Prensa 01", "Prensa"), ("EXT-01", "Extrusora 01", "Extrusora Sim"), ("MIS-01", "Misturador 01", "Misturador"),
                ("LAM-01", "Laminadora 01", "Laminadora"), ("INJ-01", "Injetora 01", "Injetora")]
    for i, (cod, nome, tipo) in enumerate(maquinas, start=1):
        ihm = escalar("SELECT id_ihm FROM tb_ihm WHERE tx_name = %s", nome)
        if ihm is None:
            ihm = escalar("INSERT INTO tb_ihm (tx_ip_address, tx_port_number, id_linha_producao, tx_name, tx_tipo_maquina) "
                          "VALUES (%s, '502', %s, %s, %s) RETURNING id_ihm", f"10.99.0.{i}", linha, nome, tipo)
        f.ihms[cod] = ihm


def _pessoa(c: Cliente, razao: str, **kw) -> int:
    return c.obrigar(c.post("/api/cadastros/pessoas", {"razao_social": razao, **kw})).json["id"]


def _item(c: Cliente, cod: str, desc: str, tipo: str, un: str, **kw) -> int:
    return c.obrigar(c.post("/api/cadastros/itens", {"codigo": cod, "descricao": desc, "tipo": tipo, "unidade": un, **kw})).json["id"]


def _bom(c: Cliente, item: int, linhas: list[tuple[int, float, float]], base: float = 1) -> None:
    r = c.obrigar(c.post(f"/api/cadastros/itens/{item}/bom", {"quantidade_base": base, "linhas": [
        {"componente_id": comp, "quantidade": q, "perda_pct": p} for comp, q, p in linhas]}))
    c.obrigar(c.post(f"/api/cadastros/bom/{r.json['id']}/publicar"))


def _roteiro(c: Cliente, item: int, ops: list[dict]) -> None:
    r = c.obrigar(c.post(f"/api/cadastros/itens/{item}/roteiro", {"operacoes": ops}))
    c.obrigar(c.post(f"/api/cadastros/roteiro/{r.json['id']}/publicar"))


def montar(c: Cliente, rel: Relatorio, medicao: dict | None = None) -> Fabrica:
    """`medicao`: parâmetros de resultado por centro (unidade/fator do contador) e por operação ('op:ITEM:seq' → fator_item)."""
    f = Fabrica()
    _garantir_linha_e_ihms(c, f)
    medicao = medicao or {}

    centros = [("PRE-01", "Prensa 01", "PRE-01"), ("EXT-01", "Extrusora 01", "EXT-01"), ("MIS-01", "Misturador 01", "MIS-01"),
               ("LAM-01", "Laminadora 01", "LAM-01"), ("INJ-01", "Injetora 01", "INJ-01"), ("EMB-01", "Embalagem manual", None),
               ("QUA-01", "Bancada de qualidade", None)]
    for cod, nome, ihm in centros:
        corpo = {"codigo": cod, "nome": nome, "tipo": "maquina" if ihm else "estacao", "id_ihm": f.ihms.get(ihm) if ihm else None,
                 "capacidade_horas_dia": 16, "eficiencia_pct": 85, "custo_hora": 120 if ihm else 45}
        corpo.update(medicao.get(cod, {}))
        f.centros[cod] = c.obrigar(c.post("/api/cadastros/centros", corpo)).json["id"]

    f.clientes["ALFA"] = _pessoa(c, "Construtora Alfa", eh_cliente=True, condicao_pagamento_dias=30, prazo_entrega_dias=5, cidade="SP", uf="SP")
    f.clientes["BETA"] = _pessoa(c, "Metalúrgica Beta", eh_cliente=True, condicao_pagamento_dias=45, prazo_entrega_dias=10, uf="MG")
    f.clientes["GAMA"] = _pessoa(c, "Distribuidora Gama", eh_cliente=True, condicao_pagamento_dias=0, prazo_entrega_dias=3, uf="RJ")
    f.fornecedores["ACO"] = _pessoa(c, "Aços do Sul", eh_fornecedor=True, condicao_pagamento_dias=28, prazo_entrega_dias=12)
    f.fornecedores["QUI"] = _pessoa(c, "Química Norte", eh_fornecedor=True, condicao_pagamento_dias=15, prazo_entrega_dias=6)
    f.fornecedores["AMBOS"] = _pessoa(c, "Cooperativa Mista", eh_fornecedor=True, eh_cliente=True, condicao_pagamento_dias=20)

    I = f.itens
    I["MP-CHAPA"] = _item(c, "MP-CHAPA", "Chapa de aço", "materia_prima", "KG", custo_padrao=8.5, lead_time_dias=10, lote_multiplo=100)
    I["MP-RESINA"] = _item(c, "MP-RESINA", "Resina PVC", "materia_prima", "KG", custo_padrao=6.2, lead_time_dias=7, controla_lote=True)
    I["MP-ADITIVO"] = _item(c, "MP-ADITIVO", "Aditivo estabilizante", "materia_prima", "KG", custo_padrao=22, lead_time_dias=5)
    I["MP-BOBINA"] = _item(c, "MP-BOBINA", "Bobina de alumínio", "materia_prima", "M2", custo_padrao=31, lead_time_dias=15)
    I["MP-ADESIVO"] = _item(c, "MP-ADESIVO", "Filme adesivo", "materia_prima", "M2", custo_padrao=9, lead_time_dias=8)
    I["MP-GRANULADO"] = _item(c, "MP-GRANULADO", "Granulado PP", "materia_prima", "KG", custo_padrao=7, lead_time_dias=6)
    I["MP-CAIXA"] = _item(c, "MP-CAIXA", "Caixa de papelão", "embalagem", "UN", custo_padrao=2.4, lead_time_dias=3)
    I["SA-COMPOSTO"] = _item(c, "SA-COMPOSTO", "Composto PVC misturado", "semiacabado", "KG", custo_padrao=8.4)
    I["AC-SUPORTE"] = _item(c, "AC-SUPORTE", "Suporte metálico (peça)", "acabado", "UN", preco_venda=42)
    I["AC-PERFIL6"] = _item(c, "AC-PERFIL6", "Perfil PVC barra 6 m (peça)", "acabado", "UN", preco_venda=95, controla_lote=True)
    I["AC-PERFILM"] = _item(c, "AC-PERFILM", "Perfil PVC vendido por metro", "acabado", "M", preco_venda=17)
    I["AC-PAINEL"] = _item(c, "AC-PAINEL", "Painel composto (m²)", "acabado", "M2", preco_venda=210)
    I["AC-TAMPA"] = _item(c, "AC-TAMPA", "Tampa injetada (peça, 250 g)", "acabado", "UN", preco_venda=6.5)

    _bom(c, I["SA-COMPOSTO"], [(I["MP-RESINA"], 0.95, 2), (I["MP-ADITIVO"], 0.05, 0)])
    _bom(c, I["AC-SUPORTE"], [(I["MP-CHAPA"], 0.4, 5), (I["MP-CAIXA"], 0.1, 0)])
    _bom(c, I["AC-PERFIL6"], [(I["SA-COMPOSTO"], 1.8, 3)])
    _bom(c, I["AC-PERFILM"], [(I["SA-COMPOSTO"], 0.3, 3)])
    _bom(c, I["AC-PAINEL"], [(I["MP-BOBINA"], 1.05, 0), (I["MP-ADESIVO"], 1.0, 0)])
    _bom(c, I["AC-TAMPA"], [(I["MP-GRANULADO"], 0.25, 2)])

    C = f.centros
    op = lambda chave: medicao.get(f"op:{chave}", {})          # noqa: E731
    _roteiro(c, I["SA-COMPOSTO"], [{"sequencia": 10, "centro_trabalho_id": C["MIS-01"], "descricao": "Misturar", "setup_min": 20, "ciclo_seg": 2, **op("SA-COMPOSTO:10")}])
    _roteiro(c, I["AC-SUPORTE"], [{"sequencia": 10, "centro_trabalho_id": C["PRE-01"], "descricao": "Prensar", "setup_min": 30, "ciclo_seg": 6},
                                  {"sequencia": 20, "centro_trabalho_id": C["EMB-01"], "descricao": "Embalar", "setup_min": 0, "ciclo_seg": 4}])
    _roteiro(c, I["AC-PERFIL6"], [{"sequencia": 10, "centro_trabalho_id": C["EXT-01"], "descricao": "Extrudar", "setup_min": 45, "ciclo_seg": 30, **op("AC-PERFIL6:10")},
                                  {"sequencia": 20, "centro_trabalho_id": C["QUA-01"], "descricao": "Inspecionar", "ciclo_seg": 5}])
    _roteiro(c, I["AC-PERFILM"], [{"sequencia": 10, "centro_trabalho_id": C["EXT-01"], "descricao": "Extrudar", "setup_min": 45, "ciclo_seg": 5, **op("AC-PERFILM:10")}])
    _roteiro(c, I["AC-PAINEL"], [{"sequencia": 10, "centro_trabalho_id": C["LAM-01"], "descricao": "Laminar", "setup_min": 60, "ciclo_seg": 20, **op("AC-PAINEL:10")},
                                 {"sequencia": 20, "centro_trabalho_id": C["EMB-01"], "descricao": "Embalar", "ciclo_seg": 30}])
    _roteiro(c, I["AC-TAMPA"], [{"sequencia": 10, "centro_trabalho_id": C["INJ-01"], "descricao": "Injetar", "setup_min": 25, "ciclo_seg": 12, **op("AC-TAMPA:10")}])
    return f
