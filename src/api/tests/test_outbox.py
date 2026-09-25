from dataclasses import dataclass

from sqlalchemy import text

from api.domains.nucleo import auditoria, outbox
from api.domains.nucleo.eventos import BarramentoEventos, Evento


@dataclass(frozen=True)
class PedidoAprovado(Evento):
    id_pedido: int
    cliente: str = ""


def test_registrar_e_processar_entrega_uma_vez(db):
    bus, recebidos = BarramentoEventos(), []
    bus.assinar(PedidoAprovado, lambda e: recebidos.append((e.id_pedido, e.cliente)))
    db.execute(text("DELETE FROM core.outbox_evento"))
    outbox.registrar(db, PedidoAprovado(id_pedido=7, cliente="ACME"))
    assert outbox.processar(db, bus) == 1
    assert recebidos == [(7, "ACME")]
    assert outbox.processar(db, bus) == 0            # já processado: não repete
    assert db.execute(text("select count(*) from core.outbox_evento where processado_em is null")).scalar() == 0


def test_handler_com_erro_gera_retentativa_e_nao_bloqueia_os_demais(db):
    bus, ok = BarramentoEventos(), []

    def quebra(e):
        raise RuntimeError("falhou")

    bus.assinar(PedidoAprovado, quebra)
    db.execute(text("DELETE FROM core.outbox_evento"))
    outbox.registrar(db, PedidoAprovado(id_pedido=1))
    assert outbox.processar(db, bus) == 0
    tent, erro = db.execute(text("select tentativas, ultimo_erro from core.outbox_evento")).one()
    assert tent == 1 and "RuntimeError: falhou" in erro
    bus.limpar()
    bus.assinar(PedidoAprovado, lambda e: ok.append(e.id_pedido))   # corrigiu o handler
    assert outbox.processar(db, bus) == 1 and ok == [1]


def test_auditoria_grava_detalhes(db):
    auditoria.registrar(db, usuario="bruno", acao="aprovar", entidade="pedido_venda", entidade_id=42, detalhes={"total": 10.5})
    u, e, d = db.execute(text("select usuario, entidade_id, detalhes from core.auditoria order by id desc limit 1")).one()
    assert (u, e) == ("bruno", "42") and d == {"total": 10.5}
