"""Senha do acesso desenvolvedor (login: desenvolvedor): só o hash PBKDF2-SHA256.

É o mesmo acesso em todos os clientes e fica com a equipe de desenvolvimento. A senha
nunca é gravada em arquivo. Não edite à mão: para definir ou trocar, rode a partir de src/

    python scripts/definir_senha_desenvolvedor.py

faça commit deste arquivo e atualize os clientes (git pull + docker compose up -d --build).
Vazio = login do desenvolvedor desativado.
"""

SENHA_HASH = "pbkdf2_sha256$200000$aebdd2c1b870554a24297b773659536e$b78204edd5dfa0813032793fcff2e312459733fd876e349c78949fccecb864d9"
