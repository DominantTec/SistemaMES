# PCP 2.0 — MES + ERP/PCP com IA

Sistema de **monitoramento de chão de fábrica (MES)** e **planejamento e controle da produção (ERP/PCP)**.
Lê CLPs/IHMs por Modbus TCP, calcula produção, turnos e OEE em tempo real e, sobre isso, oferece
cadastros, estoque, MRP, capacidade finita, ordens de produção, qualidade, manutenção, financeiro e
agentes de IA. Todo o sistema roda sobre **PostgreSQL + TimescaleDB**.

> O projeto roda **uma instância por cliente** (um banco, um `.env`, um `docker compose up`). Não é SaaS multi-tenant.

## Componentes

| Pasta | O que é | Tecnologia |
|---|---|---|
| `src/api/` | API do MES/ERP: domínios, autenticação, módulos, eventos | FastAPI, SQLAlchemy, Alembic |
| `src/frontend/` | Interface web, painéis de TV e o **Twin 3D** (`src/twin/`) | React, Vite, three.js / R3F |
| `src/monitoramento/` | Adaptador do MES: sincroniza cadastro com o Coletor e grava telemetria | Python |
| `coletor/` | Serviço **independente** de coleta Modbus (REST + WebSocket, MQTT e histórico opcionais) | Python — veja [`coletor/README.md`](coletor/README.md) |
| `virtualizacao/` | Mocks de CLP e gêmeos digitais das máquinas (prensa, extrusoras, tração e flexão, forno) | Modbus TCP |
| `docs/` | Design, plano, mapa do legado e status do PCP 2.0 | — |
| `demo/` | Scripts e roteiro de apresentação | PowerShell |

## Início rápido

### Pré-requisitos

- [Docker](https://docs.docker.com/get-docker/) com Docker Compose v2
- Git
- Opcional, para desenvolver fora dos containers: Python 3.12+ e Node 22+

### 1. Clonar

```bash
git clone https://github.com/DominantTec/SistemaMES.git
cd SistemaMES/src
```

### 2. Configurar o ambiente

```bash
cp .env.v2.example .env.v2
```

Edite o `.env.v2` e troque **todos** os valores de exemplo:

| Variável | Para que serve |
|---|---|
| `PG_PASSWORD` | Senha do PostgreSQL |
| `AUTH_SECRET_KEY` | Chave de assinatura do login (JWT). Gere com `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `COLETOR_ADMIN_KEY` | Chave de administração do Coletor (gere do mesmo jeito) |
| `COLETOR_READ_KEY` | Chave só de leitura do Coletor, opcional |
| `MODULES` | Módulos habilitados (o padrão liga todos) |
| `IHMS` | IDs das máquinas monitoradas. `*` = todas as cadastradas |
| `TWIN_DEMO_COMANDOS` | Deixe `false` se for ligar CLP físico |

> **Nunca** faça commit do `.env.v2`. O `.gitignore` já o protege; só os arquivos `*.example` vão para o Git.

### 3. Subir a stack

```bash
docker compose -p pcp-v2 -f docker-compose.v2.yml --env-file .env.v2 up -d --build
```

O schema do banco é criado sozinho: o container `api` roda `alembic upgrade head` antes de iniciar.
A primeira build demora alguns minutos.

| Serviço | URL |
|---|---|
| Frontend | http://localhost:3010 |
| API | http://localhost:8021 (documentação interativa em `/docs`) |
| Coletor | http://localhost:8110/docs |
| PostgreSQL | `localhost:55710` |

### 4. Primeiro acesso

Como ainda não existe usuário, a tela de login mostra o formulário de **criar o primeiro gestor**.
Esse cadastro vira `gestor` automaticamente. Depois, crie `supervisor` e `operador` em
*Configurações → Usuários*.

### 5. Ver dados sem CLP físico (opcional)

Popule dados de demonstração (fábrica fictícia) com um usuário gestor:

```bash
python scripts/seed_demo_erp.py --base http://localhost:8021 --user <gestor> --senha '<senha>' --ihm-extrusora 1
```

Para ver telemetria, suba um mock de CLP do repositório, por exemplo
`virtualizacao/extrusora_bausano/clp/mock_clp_bausano.py`, e cadastre a máquina em *Configurações*.
Os CLPs e mocks no host são alcançados de dentro dos containers por `host.docker.internal`.

### Parar e limpar

```bash
docker compose -p pcp-v2 -f docker-compose.v2.yml down        # para, mantém os dados
docker compose -p pcp-v2 -f docker-compose.v2.yml down -v     # para e APAGA o banco
```

## Desenvolvimento

### Banco de desenvolvimento e testes da API

```bash
# Postgres local em localhost:55700
docker compose -p pcp-pg-dev -f src/docker-compose.pg-dev.yml up -d

cd src
pip install -r requirements.txt pytest
PG_DSN=postgresql+psycopg://pcp:pcp_dev@localhost:55700/pcp alembic -c alembic_pg.ini upgrade head
python -m pytest api/tests        # roda no banco acima, com transação revertida
```

No PowerShell, defina a variável antes: `$env:PG_DSN = "postgresql+psycopg://pcp:pcp_dev@localhost:55700/pcp"`.

### Frontend

```bash
cd src/frontend
npm install
npm run dev       # servidor Vite com hot reload
npm run lint
npm run build
```

### Coletor

```bash
cd coletor
pip install -r requirements-dev.txt
python -m pytest
python -m coletor        # http://localhost:8100/docs
```

### Convenções do projeto

- **Schema do banco:** é responsabilidade do Alembic (`src/alembic_pg/`). Não altere tabelas à mão; crie uma migration.
- **Permissões:** módulos e permissões `ver`/`gerenciar` são declarados em `src/api/modules/`. O frontend filtra menu e telas por permissão.
- **Contratos congelados:** as APIs do Coletor e do Twin têm testes de contrato (`coletor/tests/test_contrato_api.py`, `src/api/tests/test_contratos_congelados.py`). Mudança que quebra esses testes é mudança de contrato.
- **Branches:** trabalhe em uma branch (`feature/seu-nome`) e abra Pull Request para `main`.

## Agentes de IA (opcional)

Defina `ANTHROPIC_API_KEY` no ambiente da API para habilitar os agentes. Sem a chave, o sistema funciona
normalmente e a tela de IA avisa; o briefing de dados continua disponível. `IA_PROVEDOR=desligado` desliga
a IA. O nível de autonomia de cada agente é configurado na tela *IA → Agentes e autonomia*.

## Documentação

- [`docs/PCP2_STATUS.md`](docs/PCP2_STATUS.md) — o que está pronto, como foi verificado e o que falta
- [`docs/PCP2_PLANO.md`](docs/PCP2_PLANO.md) e [`docs/PCP2_DESIGN.md`](docs/PCP2_DESIGN.md) — plano e desenho
- [`docs/PCP2_MAPA_CORE.md`](docs/PCP2_MAPA_CORE.md) — mapa do código legado
- [`coletor/README.md`](coletor/README.md) — o Coletor de dados
- [`virtualizacao/README.md`](virtualizacao/README.md) — mocks de CLP e gêmeos digitais
- [`ROADMAP.md`](ROADMAP.md) — direção do produto
- [`docs/README_LEGADO.md`](docs/README_LEGADO.md) — instalação da stack antiga com SQL Server, mantida por referência

## Limitações conhecidas

- A emissão fiscal usa um emissor **simulado**, sem valor fiscal.
- A conversa real com a API da Anthropic e o comportamento com CLP físico ainda não foram verificados de ponta a ponta.
- Existem alertas de dependências desatualizadas no Dependabot do repositório.
