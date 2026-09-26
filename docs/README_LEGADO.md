> **Documento legado.** Descreve a stack antiga (SQL Server + `docker-compose.yml`). Para o PCP 2.0 (PostgreSQL + TimescaleDB) veja o [README principal](../README.md).

# Monitoramento de IHM

Projeto para realizar o monitoramento dos dados de IHM's em fábricas.

Para funcionamento do projeto siga as instruções a seguir:

# 1. Gere o Ambiente Virtual (Opcional)

> :warning: O venv não é mais necessário para execução. Utilize o venv apenas para Debug fora dos containers.

Instale o virtualenv:

```bash
pip3 install virtualenv
```

Crie um ambiente virtual de python 3.12:

```bash
virtualenv .\venv -p python312
```

Ative o ambiente:

```bash
venv\Scripts\activate
```

Atualize a versão do pip:

```bash
python -m pip install --upgrade pip
```

Instale os requirements:

```bash
pip install -r requirements.txt
```

# 2. Suba a base de dados

## 2.1 Bridge

Na primeira vez é necessário construir uma bridge do docker, para isso use o comando:

```bash
docker network create docker-host-bridge
```

## 2.2 Container

No repositório `/src`, faça uma cópia do arquivo `.env.example` e troque o nome da cópia para `.env`.
Nesse arquivo insira uma senha para seu usuário administrador, lembre-se que a senha tem que seguir os critérios do SQL Server.
Exemplo de senha `Str0ng!Passw0rd2025`.

Entre na pasta `/src` e rode o seguinte comando para subir a base de dados com o docker:

```bash
docker compose up --build
```

# 3. Abrir o tunelamento para IHM's

Para abrir o tunelamento para IHM's:

1. Abra o DIAcom.
2. Faça o login.
3. Mude para opção `Static`.
4. Insira o range de IP das máquinas.
5. Clique no botão `Create Tunel`.

Na lista de conexões, verifique se os `Status` estão `Online`.

# 4. Onboarding de um cliente novo

O PCP é pensado pra rodar **uma instância por cliente** (um banco, um `.env`, um
`docker compose up` — não é SaaS multi-tenant). Cada peça abaixo já existe, feita
numa fase separada do projeto; isto aqui é só o mapa de onde cada uma se encaixa
na hora de ligar um cliente novo:

1. **`.env` próprio** — copie `src/.env.example` pra `src/.env` e preencha:
   - `DB_PASSWORD`/`TS_DB_PASSWORD` — senhas próprias dessa instalação, nunca
     reaproveitadas de outro cliente.
   - `AUTH_SECRET_KEY` — chave própria, gere com
     `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
   - `MODULES` — quais módulos esse cliente contratou (`base` é sempre incluído;
     `op`/`os`/`alertas` são opcionais — ver `api/modules/manifestos.py`).
   - `IHMS` — os IDs de IHM reais da fábrica desse cliente (ou `*` para todas as
     cadastradas). Máquina fora do ar não trava as outras.
   - `COLETOR_ADMIN_KEY` — chave do Coletor, própria por instalação (mesmo comando
     do `AUTH_SECRET_KEY`). `COLETOR_READ_KEY` (opcional) é a chave só de leitura para
     entregar a frontends/ERPs de terceiros.
   - `BRANDING_NOME`/`BRANDING_ICONE` — identidade visual (mesma imagem Docker
     pra todo cliente; isto só muda o que aparece na tela, não precisa rebuild).
2. **Subir a stack** — `docker compose up --build` (rede `docker-host-bridge`
   precisa existir, passo 2.1 acima). O schema é criado sozinho: o container `api`
   roda `alembic upgrade head` antes de subir (`docker-compose.yml`), então um
   banco vazio já sai com todas as tabelas — não precisa rodar nada à mão.
3. **Sem dados de exemplo automáticos** — `init.sql` só cria o banco vazio. Se
   quiser popular dados de demonstração (linha/IHM/turnos fictícios), use
   `src/scripts/seed_dev_acm.sql` como referência de como escrever o seed dessa
   instalação — ele carrega dados de UMA fábrica específica (ACM), não é
   genérico; rodar sem adaptar não faz sentido pra um cliente de verdade.
4. **Primeiro acesso** — abra o frontend; como não existe nenhum usuário ainda, a
   tela de login mostra automaticamente o formulário de criar o primeiro gestor.
   Esse primeiro cadastro vira `gestor` sozinho; gestores adicionais/outros
   papéis (`supervisor`/`operador`) se criam depois em Configurações → Usuários.
5. **Cadastrar as máquinas e seus tipos** — em Configurações → Tipos de Máquina,
   cadastre os tipos de máquina desse cliente (ex. um tipo por processo
   diferente); depois vincule cada IHM ao tipo certo no roteiro da peça.
6. **Coleta (Coletor)** — a coleta Modbus é um serviço independente, `coletor/`
   (REST + WebSocket, e MQTT/histórico opcionais — ver `coletor/README.md`). O container
   `monitoramento` é só o *adaptador* do MES: copia o cadastro de máquinas/registradores
   (Configurações) para o Coletor a cada 60 s, grava a telemetria em `tb_log_registrador`
   (TimescaleDB) e leva meta/turno do MES ao CLP. Cadastrou uma máquina nova? Em até 1 minuto
   ela está sendo coletada, sem reiniciar nada. Os CLPs/mocks no host são alcançados por
   `host.docker.internal` (é o que vai em `tx_ip_address` no cadastro).
7. **Telemetria histórica (opcional)** — desde 2026-09-24 a telemetria é gravada **só** no
   TimescaleDB; a tabela `dbo.tb_log_registrador` do SQL Server ficou sem uso (não é apagada).
   Para trazer histórico antigo de uma instalação que rodava com SQL Server, use
   `src/scripts/backfill_telemetria_timescale.py`.
