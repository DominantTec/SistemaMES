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
| `virtualizacao/` | Mocks de CLP (Modbus TCP) e mapas de registradores das máquinas: prensa, extrusoras, tração e flexão, forno | Python |
| `docs/` | Design, plano, mapa do legado e status do PCP 2.0 | — |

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
| PostgreSQL | `localhost:15710` |

### 4. Primeiro acesso

Como ainda não existe usuário, a tela de login mostra o formulário de **criar o primeiro gestor**.
Esse cadastro vira `gestor` automaticamente. Depois, crie `supervisor` e `operador` em
*Configurações → Usuários*.

### 5. Máquina virtual, Twin e painel do Coletor (sem CLP físico)

A Extrusora Bausano roda como **CLP virtual** (servidor Modbus TCP em Python) na sua máquina. O Coletor lê
esse CLP como leria um físico, o PCP mostra a máquina e o Twin 3D a anima.

**a) Instale o mock e ligue-o** (num terminal separado, deixe aberto):

```bash
pip install pymodbus==3.8.3
python virtualizacao/extrusora_bausano/clp/mock_clp_bausano.py     # Modbus TCP em :5033
```

Na primeira vez o Windows pode pedir permissão de firewall: permita. Os containers alcançam o mock por
`host.docker.internal`.

**b) Cadastre a máquina no PCP** (uma vez; é idempotente). Com a stack de pé:

```bash
docker cp ../virtualizacao/extrusora_bausano/cadastro_pg.sql pcp-v2-pg:/tmp/cadastro.sql
docker exec pcp-v2-pg psql -U pcp -d pcp -v ON_ERROR_STOP=1 -f /tmp/cadastro.sql
```

(`-U` e `-d` são `PG_USER` e `PG_NAME` do seu `.env.v2`.) Em até 1 minuto o adaptador copia a máquina para o
Coletor. Ela aparece no PCP como `Extrusora Bausano` (id 1).

**c) Use:**

| O quê | Onde |
|---|---|
| Máquina em tempo real | http://localhost:3010/maquina/1 |
| **Twin 3D** | http://localhost:3010/twin/1 (ou o botão *Gêmeo digital* na tela da máquina). A máquina nasce **parada**: veja "Ligar a máquina" abaixo |
| Documentação da API do Coletor | http://localhost:8110/docs |
| **Painel do Coletor** (sistema "de terceiros", sem PCP nem banco) | abra `coletor/examples/painel_terceiros.html` no navegador com `?key=<COLETOR_READ_KEY>&api=http://localhost:8110&device=ihm-1`, ou abra sem parâmetros e preencha o formulário |

`COLETOR_READ_KEY` é a chave só de leitura do seu `.env.v2`.

**Já cadastrou a máquina antes?** A tela e o twin usam registradores novos (dosador, alimentação e ajuste da ferramenta: D8, D9, D28 e D29).
Rode o `cadastro_pg.sql` de novo (é idempotente e só acrescenta o que falta) e reinicie o mock de CLP.

**Ligar a máquina.** O CLP virtual começa parado (o twin mostra tudo frio). No Twin, com um usuário **gestor**,
abra o menu **Demonstração** (ícone de raio, na barra do topo) e clique em **Dar partida** → *Enviar*. As 18 zonas
aquecem (~1 min de relógio) e a máquina entra em produção sozinha quando todas chegam ao setpoint. No mesmo menu:
*Parar a máquina*, *Alarme de aviso*, *Alarme de parada*, *Reset de alarmes*, *Falha gradual em um motor* e
*Superaquecer uma zona*. O menu só aparece em máquina virtual e para quem tem permissão `twin:gerenciar`.

**d) Dados de demonstração do ERP** (opcional; itens, BOM, pedidos e OPs de uma fábrica fictícia), com o gestor criado no passo 4:

```bash
pip install httpx
python scripts/seed_demo_erp.py --base http://localhost:8021 --user <gestor> --senha '<senha>' --ihm-extrusora 1
```

Para cadastrar **outra** máquina, use *Configurações* no PCP (tipo, linha, máquina e registradores).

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
- [`virtualizacao/README.md`](virtualizacao/README.md) — mocks de CLP e mapas de registradores
- [`ROADMAP.md`](ROADMAP.md) — direção do produto
- Tag `legado-pre-limpeza` — último estado com SQL Server, instância Dominant, twins 3D em HTML e scripts de paridade/migração

## Limitações conhecidas

- A emissão fiscal usa um emissor **simulado**, sem valor fiscal.
- A conversa real com a API da Anthropic e o comportamento com CLP físico ainda não foram verificados de ponta a ponta.
- Existem alertas de dependências desatualizadas no Dependabot do repositório.
