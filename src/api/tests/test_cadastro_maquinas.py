"""Cadastro de linha, máquina e registradores pela tela (api/services/cadastro_maquinas.py) e o
acesso desenvolvedor (api/services/auth.py)."""
import hashlib

import pytest
from sqlalchemy import text

from api.services import auth, cadastro_maquinas as cad
from api.services import credencial_desenvolvedor


# ── Acesso desenvolvedor (puro, sem banco) ────────────────────────────────────

def _hash(senha, salt="00" * 16, it=1000):
    return f"pbkdf2_sha256${it}${salt}${hashlib.pbkdf2_hmac('sha256', senha.encode(), bytes.fromhex(salt), it).hex()}"


def test_senha_do_desenvolvedor_confere_so_com_o_hash(monkeypatch):
    monkeypatch.setattr(credencial_desenvolvedor, "SENHA_HASH", _hash("Senha-Certa-123"))
    assert auth.desenvolvedor_ativo()
    assert auth.conferir_senha_desenvolvedor("Senha-Certa-123")
    assert not auth.conferir_senha_desenvolvedor("senha-errada")


def test_sem_hash_o_login_do_desenvolvedor_fica_desativado(monkeypatch):
    monkeypatch.setattr(credencial_desenvolvedor, "SENHA_HASH", "")
    assert not auth.desenvolvedor_ativo()
    assert not auth.conferir_senha_desenvolvedor("")


def test_login_desenvolvedor_e_reservado_sem_diferenciar_maiusculas():
    assert auth.eh_login_desenvolvedor(" Desenvolvedor ")
    assert not auth.eh_login_desenvolvedor("dev")


def test_hash_versionado_e_pbkdf2_e_nao_a_senha():
    h = credencial_desenvolvedor.SENHA_HASH
    assert h == "" or (h.startswith("pbkdf2_sha256$") and len(h.split("$")) == 4)


# ── Cadastro (banco de dev, transação revertida) ──────────────────────────────

@pytest.fixture()
def linha(db):
    return cad.criar_linha(db, "LINHA-CAD-TESTE")


def _maquina(db, linha, **extra):
    dados = {"nome": "MAQ-CAD-TESTE", "ip": "10.77.0.1", "porta": 502, "id_linha": linha, **extra}
    return cad.criar_maquina(db, dados)


def test_cria_linha_e_recusa_nome_repetido(db, linha):
    assert any(l["id"] == linha for l in cad.listar_linhas(db))
    with pytest.raises(ValueError, match="Já existe"):
        cad.criar_linha(db, "LINHA-CAD-TESTE")


def test_cria_e_edita_maquina(db, linha):
    id_ihm = _maquina(db, linha)
    m = next(m for m in cad.listar_maquinas(db) if m["id"] == id_ihm)
    assert (m["ip"], m["porta"], m["tipo"], m["n_registradores"]) == ("10.77.0.1", 502, None, 0)

    cad.atualizar_maquina(db, id_ihm, {"nome": "MAQ-CAD-TESTE", "ip": "10.77.0.2", "porta": 503, "id_linha": linha})
    m = next(m for m in cad.listar_maquinas(db) if m["id"] == id_ihm)
    assert (m["ip"], m["porta"]) == ("10.77.0.2", 503)


@pytest.mark.parametrize("extra, erro", [
    ({"porta": 70000}, "porta"),
    ({"ip": ""}, "IP"),
    ({"nome": " "}, "nome"),
    ({"tipo": "TIPO-QUE-NAO-EXISTE"}, "não existe"),
    ({"id_linha": -1}, "linha"),
])
def test_maquina_invalida_e_recusada(db, linha, extra, erro):
    with pytest.raises(ValueError, match=erro):
        _maquina(db, linha, **extra)


def test_maquina_com_nome_ou_ip_porta_repetidos_e_recusada(db, linha):
    _maquina(db, linha)
    with pytest.raises(ValueError, match="chamada"):
        _maquina(db, linha, ip="10.77.0.9")
    with pytest.raises(ValueError, match="10.77.0.1:502"):
        _maquina(db, linha, nome="OUTRA-MAQ-CAD")


def test_salvar_registradores_cria_atualiza_e_apaga(db, linha):
    id_ihm = _maquina(db, linha)
    r = cad.salvar_registradores(db, id_ihm, [
        {"endereco": 4096, "nome": "status_maquina", "words": 1, "divisor": 1},
        {"endereco": 7108, "nome": "forca_n", "words": 2, "divisor": 1},
    ])
    assert r == {"criados": 2, "atualizados": 0, "apagados": 0}
    regs = cad.listar_registradores(db, id_ihm)
    status, forca = regs

    r = cad.salvar_registradores(db, id_ihm, [
        {"id": forca["id"], "endereco": 7110, "nome": "forca_n", "words": 2, "divisor": 10},
        {"endereco": 4097, "nome": "produzido"},
    ])
    assert r == {"criados": 1, "atualizados": 1, "apagados": 1}
    regs = {x["nome"]: x for x in cad.listar_registradores(db, id_ihm)}
    assert set(regs) == {"forca_n", "produzido"}
    assert (regs["forca_n"]["id"], regs["forca_n"]["endereco"], regs["forca_n"]["divisor"]) == (forca["id"], 7110, 10.0)
    assert db.execute(text("SELECT COUNT(*) FROM tb_registrador WHERE id_registrador = :i"), {"i": status["id"]}).scalar() == 0


@pytest.mark.parametrize("reg, erro", [
    ({"endereco": 1, "nome": ""}, "nome"),
    ({"endereco": 1, "nome": "com espaco"}, "espaços"),
    ({"endereco": 70000, "nome": "x"}, "endereço"),
    ({"endereco": 1, "nome": "x", "words": 0}, "words"),
    ({"endereco": 1, "nome": "x", "divisor": 0}, "divisor"),
])
def test_registrador_invalido_e_recusado_sem_gravar_nada(db, linha, reg, erro):
    id_ihm = _maquina(db, linha)
    with pytest.raises(ValueError, match=erro):
        cad.salvar_registradores(db, id_ihm, [{"endereco": 4096, "nome": "status_maquina"}, reg])
    assert cad.listar_registradores(db, id_ihm) == []


def test_nome_de_registrador_repetido_e_recusado(db, linha):
    id_ihm = _maquina(db, linha)
    with pytest.raises(ValueError, match="mais de uma vez"):
        cad.salvar_registradores(db, id_ihm, [{"endereco": 1, "nome": "a"}, {"endereco": 2, "nome": "a"}])


def test_nao_mexe_em_registrador_de_outra_maquina(db, linha):
    a = _maquina(db, linha)
    b = _maquina(db, linha, nome="MAQ-CAD-B", ip="10.77.0.5")
    cad.salvar_registradores(db, a, [{"endereco": 1, "nome": "x"}])
    id_de_a = cad.listar_registradores(db, a)[0]["id"]
    with pytest.raises(ValueError, match="não pertence"):
        cad.salvar_registradores(db, b, [{"id": id_de_a, "endereco": 2, "nome": "x"}])


def test_maquina_inexistente(db):
    with pytest.raises(LookupError):
        cad.listar_registradores(db, -999)
