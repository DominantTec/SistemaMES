"""Cadastro de linhas, máquinas (tb_ihm) e registradores Modbus (tb_registrador) pela tela.

Antes isso só entrava por script SQL (ver virtualizacao/*/cadastro_pg.sql). O adaptador
(src/monitoramento) lê estas mesmas tabelas e repassa ao Coletor em até 60 s, então o que é
salvo aqui passa a ser coletado sem reiniciar nada.

Funções puras sobre uma Session (testáveis na transação revertida de api/tests/conftest.py).
Erro de validação levanta ValueError (vira 400/409 no router); máquina inexistente, LookupError.
"""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

MAX_WORDS = 20          # 1 = WORD 16 bits, 2 = REAL/int32, >2 = texto ASCII (ver monitoramento/importador.py)


# ── Linhas ────────────────────────────────────────────────────────────────────

def listar_linhas(db: Session) -> list[dict]:
    rows = db.execute(text("SELECT id_linha_producao, tx_name FROM tb_linha_producao ORDER BY tx_name")).all()
    return [{"id": int(r[0]), "nome": r[1]} for r in rows]


def criar_linha(db: Session, nome: str) -> int:
    nome = (nome or "").strip()
    if not nome:
        raise ValueError("Informe o nome da linha.")
    if db.execute(text("SELECT 1 FROM tb_linha_producao WHERE tx_name = :n"), {"n": nome}).first():
        raise ValueError(f"Já existe uma linha chamada '{nome}'.")
    return int(db.execute(text("INSERT INTO tb_linha_producao (tx_name) VALUES (:n) RETURNING id_linha_producao"),
                          {"n": nome}).scalar_one())


# ── Máquinas ──────────────────────────────────────────────────────────────────

def listar_maquinas(db: Session) -> list[dict]:
    rows = db.execute(text("""
        SELECT i.id_ihm, i.tx_name, i.tx_ip_address, i.tx_port_number, i.id_linha_producao,
               l.tx_name AS linha, i.tx_tipo_maquina,
               (SELECT COUNT(*) FROM tb_registrador r WHERE r.id_ihm = i.id_ihm) AS n_registradores
        FROM tb_ihm i
        JOIN tb_linha_producao l ON l.id_linha_producao = i.id_linha_producao
        ORDER BY l.tx_name, i.tx_name
    """)).mappings().all()
    return [{
        "id": int(r["id_ihm"]), "nome": r["tx_name"], "ip": r["tx_ip_address"],
        "porta": int(r["tx_port_number"]), "id_linha": int(r["id_linha_producao"]), "linha": r["linha"],
        "tipo": r["tx_tipo_maquina"], "n_registradores": int(r["n_registradores"]),
    } for r in rows]


def _validar_maquina(db: Session, dados: dict) -> dict:
    nome = (dados.get("nome") or "").strip()
    ip = (dados.get("ip") or "").strip()
    tipo = (dados.get("tipo") or "").strip() or None
    try:
        porta = int(dados.get("porta"))
    except (TypeError, ValueError):
        raise ValueError("Porta inválida.")
    if not nome:
        raise ValueError("Informe o nome da máquina.")
    if not ip or " " in ip:
        raise ValueError("Informe o IP (ou nome) do CLP, sem espaços.")
    if not 1 <= porta <= 65535:
        raise ValueError("A porta precisa estar entre 1 e 65535.")
    id_linha = dados.get("id_linha")
    if id_linha is None or not db.execute(text("SELECT 1 FROM tb_linha_producao WHERE id_linha_producao = :l"),
                                          {"l": id_linha}).first():
        raise ValueError("Escolha uma linha de produção existente.")
    if tipo and not db.execute(text("SELECT 1 FROM tb_tipo_maquina WHERE nome = :t"), {"t": tipo}).first():
        raise ValueError(f"O tipo '{tipo}' não existe. Cadastre-o em Tipos de Máquina.")
    return {"nome": nome, "ip": ip, "porta": str(porta), "id_linha": int(id_linha), "tipo": tipo}


def _checar_duplicadas(db: Session, v: dict, id_ihm: int | None) -> None:
    outro = {"id": id_ihm or -1}
    if db.execute(text("SELECT 1 FROM tb_ihm WHERE tx_name = :n AND id_ihm <> :id"), {"n": v["nome"], **outro}).first():
        raise ValueError(f"Já existe uma máquina chamada '{v['nome']}'.")
    if db.execute(text("SELECT 1 FROM tb_ihm WHERE tx_ip_address = :ip AND tx_port_number = :p AND id_ihm <> :id"),
                  {"ip": v["ip"], "p": v["porta"], **outro}).first():
        raise ValueError(f"Já existe uma máquina em {v['ip']}:{v['porta']}.")


def criar_maquina(db: Session, dados: dict) -> int:
    v = _validar_maquina(db, dados)
    _checar_duplicadas(db, v, None)
    return int(db.execute(text("""
        INSERT INTO tb_ihm (tx_name, tx_ip_address, tx_port_number, id_linha_producao, tx_tipo_maquina)
        VALUES (:nome, :ip, :porta, :id_linha, :tipo) RETURNING id_ihm
    """), v).scalar_one())


def atualizar_maquina(db: Session, id_ihm: int, dados: dict) -> None:
    _exigir_maquina(db, id_ihm)
    v = _validar_maquina(db, dados)
    _checar_duplicadas(db, v, id_ihm)
    db.execute(text("""
        UPDATE tb_ihm SET tx_name = :nome, tx_ip_address = :ip, tx_port_number = :porta,
               id_linha_producao = :id_linha, tx_tipo_maquina = :tipo
        WHERE id_ihm = :id
    """), {**v, "id": id_ihm})


def _exigir_maquina(db: Session, id_ihm: int) -> None:
    if not db.execute(text("SELECT 1 FROM tb_ihm WHERE id_ihm = :id"), {"id": id_ihm}).first():
        raise LookupError("Máquina não encontrada.")


# ── Registradores ─────────────────────────────────────────────────────────────

def listar_registradores(db: Session, id_ihm: int) -> list[dict]:
    _exigir_maquina(db, id_ihm)
    rows = db.execute(text("""
        SELECT id_registrador, nu_endereco, tx_descricao, nu_qtd_words, nu_divisor
        FROM tb_registrador WHERE id_ihm = :id ORDER BY nu_endereco, id_registrador
    """), {"id": id_ihm}).all()
    return [{"id": int(r[0]), "endereco": int(r[1]), "nome": r[2] or "", "words": int(r[3]),
             "divisor": float(r[4])} for r in rows]


def _validar_registradores(lista: list[dict]) -> list[dict]:
    limpos, nomes = [], set()
    for i, r in enumerate(lista, start=1):
        nome = (r.get("nome") or "").strip()
        if not nome:
            raise ValueError(f"Linha {i}: informe o nome do registrador.")
        if any(c.isspace() for c in nome):
            raise ValueError(f"Linha {i}: o nome '{nome}' não pode ter espaços (use _).")
        if nome in nomes:
            raise ValueError(f"O nome '{nome}' aparece mais de uma vez.")
        nomes.add(nome)
        try:
            endereco, words, divisor = int(r.get("endereco")), int(r.get("words", 1)), float(r.get("divisor", 1))
        except (TypeError, ValueError):
            raise ValueError(f"Linha {i} ({nome}): endereço, words e divisor precisam ser números.")
        if not 0 <= endereco <= 65535:
            raise ValueError(f"Linha {i} ({nome}): o endereço precisa estar entre 0 e 65535.")
        if not 1 <= words <= MAX_WORDS:
            raise ValueError(f"Linha {i} ({nome}): words precisa estar entre 1 e {MAX_WORDS}.")
        if divisor <= 0:
            raise ValueError(f"Linha {i} ({nome}): o divisor precisa ser maior que zero.")
        limpos.append({"id": r.get("id"), "endereco": endereco, "nome": nome, "words": words, "divisor": divisor})
    return limpos


def salvar_registradores(db: Session, id_ihm: int, lista: list[dict]) -> dict:
    """Grava a lista inteira da máquina: atualiza as linhas com id, cria as sem id e apaga as que saíram.
    Apagar não mexe na telemetria já gravada (tb_log_registrador não tem FK para cá)."""
    _exigir_maquina(db, id_ihm)
    limpos = _validar_registradores(lista)
    existentes = {int(r[0]) for r in db.execute(
        text("SELECT id_registrador FROM tb_registrador WHERE id_ihm = :id"), {"id": id_ihm}).all()}
    manter = {int(r["id"]) for r in limpos if r["id"] is not None}
    if manter - existentes:
        raise ValueError("Há registrador que não pertence a esta máquina. Recarregue a tela e tente de novo.")

    apagar = existentes - manter
    if apagar:
        db.execute(text("DELETE FROM tb_registrador WHERE id_ihm = :id AND id_registrador = ANY(:ids)"),
                   {"id": id_ihm, "ids": list(apagar)})
    criados = atualizados = 0
    for r in limpos:
        p = {"end": r["endereco"], "nome": r["nome"], "w": r["words"], "div": r["divisor"], "ihm": id_ihm}
        if r["id"] is None:
            db.execute(text("""INSERT INTO tb_registrador (nu_endereco, tx_descricao, id_ihm, nu_qtd_words, nu_divisor)
                               VALUES (:end, :nome, :ihm, :w, :div)"""), p)
            criados += 1
        else:
            db.execute(text("""UPDATE tb_registrador SET nu_endereco = :end, tx_descricao = :nome,
                                      nu_qtd_words = :w, nu_divisor = :div
                               WHERE id_registrador = :id AND id_ihm = :ihm"""), {**p, "id": int(r["id"])})
            atualizados += 1
    return {"criados": criados, "atualizados": atualizados, "apagados": len(apagar)}
