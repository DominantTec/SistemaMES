from dataclasses import dataclass

from api.domains.nucleo.eventos import BarramentoEventos, Evento


@dataclass(frozen=True)
class OPConcluida(Evento):
    id_op: int


@dataclass(frozen=True)
class OPQualquer(Evento):
    pass


@dataclass(frozen=True)
class OPFilha(OPQualquer):
    id_op: int = 0


def test_publica_para_assinantes_do_tipo():
    bus, visto = BarramentoEventos(), []
    bus.assinar(OPConcluida, lambda e: visto.append(e.id_op))
    bus.publicar(OPConcluida(id_op=7))
    assert visto == [7]


def test_assinante_do_tipo_pai_recebe_filhos():
    bus, visto = BarramentoEventos(), []
    bus.assinar(OPQualquer, lambda e: visto.append(type(e).__name__))
    bus.publicar(OPFilha(id_op=1))
    assert visto == ["OPFilha"]


def test_falha_de_um_handler_nao_derruba_os_outros_nem_o_publicador():
    bus, visto = BarramentoEventos(), []

    @bus.ao_receber(OPConcluida)
    def ruim(_):
        raise RuntimeError("boom")

    bus.assinar(OPConcluida, lambda e: visto.append("ok"))
    erros = bus.publicar(OPConcluida(id_op=1))
    assert visto == ["ok"] and len(erros) == 1


def test_persistidor_grava_antes_de_despachar():
    ordem = []

    class P:
        def gravar(self, e):
            ordem.append("gravou")

    bus = BarramentoEventos(persistidor=P())
    bus.assinar(OPConcluida, lambda e: ordem.append("despachou"))
    bus.publicar(OPConcluida(id_op=1))
    assert ordem == ["gravou", "despachou"]


def test_nome_do_evento():
    assert OPConcluida.nome().endswith(".OPConcluida")
