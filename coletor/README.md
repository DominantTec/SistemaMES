# Coletor

Serviço **independente** de coleta industrial. Lê CLPs/IHMs por Modbus TCP e expõe os dados por
REST e WebSocket, para qualquer consumidor: o MES do PCP, o ERP de um cliente, um frontend de
terceiros. Não conhece OP, turno, meta nem produção — só **dispositivos** e **tags**.

```
CLP/IHM ──Modbus TCP──►  COLETOR  ──► REST + WebSocket   (rede local: tempo real, baixa latência)
                         (1 task    ──► MQTT              (cloud)
                          por CLP)  ──► TimescaleDB       (histórico, /v1/history)
                             ▲
              banco próprio (SQLite) + CRUD REST + import/export YAML
```

| Fase | Conteúdo | Estado |
|------|----------|--------|
| 1 | Núcleo: config, engine Modbus assíncrona, valor atual, REST, WebSocket, escrita | **pronta** |
| 2 | Histórico no TimescaleDB + `GET /v1/history` | **pronta** |
| 3 | Publicação MQTT com buffer (store-and-forward) | **pronta** |
| 4 | Importador de `tb_ihm`/`tb_registrador` (máquinas atuais do MES) | **pronta** — `src/monitoramento/importador.py` |
| 5 | MES passa a consumir o coletor; desligar o dual-write com o SQL Server | **pronta** — ver "Integração com o MES" |

## Rodar

```bash
pip install -r requirements.txt
python -m coletor                       # http://localhost:8100/docs (OpenAPI completo)
```

Com Docker: `COLETOR_ADMIN_KEY=segredo docker compose up -d --build`.

Para ver funcionando sem CLP, suba um mock do repositório e importe a config de exemplo:

```bash
python ../virtualizacao/extrusora_bausano/clp/mock_clp_bausano.py     # Modbus :5033
COLETOR_SEED_FILE=examples/bausano.yaml python -m coletor
curl localhost:8100/v1/values?tag=etapa
```

### Configuração do processo (`COLETOR_*`)

| Variável | Padrão | Função |
|----------|--------|--------|
| `COLETOR_PORT` / `COLETOR_HOST` | `8100` / `0.0.0.0` | onde escuta |
| `COLETOR_DB_PATH` | `data/coletor.db` | banco de configuração (SQLite) |
| `COLETOR_ADMIN_KEY` | — | chave de administração (tudo) |
| `COLETOR_READ_KEY` | — | chave só de leitura — entregue a frontends de terceiros |
| `COLETOR_CORS_ORIGINS` | `*` | origens de navegador permitidas (separadas por vírgula) |
| `COLETOR_SEED_FILE` | — | YAML/JSON importado no boot **se o banco estiver vazio** |
| `COLETOR_HISTORY_DSN` | — | `postgresql://user:senha@host:5432/banco`. Sem isto, sem histórico |
| `COLETOR_HISTORY_RETENTION_DAYS` | — | retenção automática (só com TimescaleDB) |
| `COLETOR_MQTT_HOST` / `_PORT` | — / `1883` | broker. Sem host, sem MQTT |
| `COLETOR_MQTT_USERNAME` / `_PASSWORD` / `_TLS` | — | credenciais e TLS do broker |
| `COLETOR_SITE` | `default` | identifica a instalação nos tópicos |
| `COLETOR_MQTT_PREFIX` | `pcp` | raiz dos tópicos |
| `COLETOR_MQTT_COMMANDS` | `false` | aceita escrita em CLP via tópico `.../set` |

> Sem nenhuma chave configurada a API fica **aberta**. Serve para bancada, nunca para cliente.

## Modelo de dados

**Dispositivo** — `id` (slug), `host`, `port` (502), `unit_id` (1), `poll_interval_ms` (1000),
`timeout_s`, `retries`, `max_gap`/`max_block` (fusão de leituras), `enabled`, `labels` (metadados livres).

**Tag** — `name` (slug), `address` (base 0), `kind` (`holding`|`input`|`coil`|`discrete`),
`datatype` (`bool`|`u16`|`i16`|`u32`|`i32`|`f32`|`string`), `word_order` (`low_first` = padrão Delta),
`scale`/`offset` (`valor = bruto × scale + offset`), `decimals`, `unit`, `access` (`r`|`rw`),
`poll_interval_ms` (por tag), `deadband`, `heartbeat_s`, `labels`.

`id` e `name` são slugs (`a-z0-9_.-`) porque viram parte de URL e, na Fase 3, de tópico MQTT.

## API

Autenticação: `X-API-Key: <chave>` (ou `Authorization: Bearer`; no WebSocket, `?api_key=`).
`/health` é público. A chave de leitura só acessa os `GET` e o WebSocket.

| Método | Rota | O que faz |
|--------|------|-----------|
| GET | `/v1/devices` | dispositivos + status de conexão |
| POST | `/v1/devices` | cria |
| GET / PATCH / DELETE | `/v1/devices/{id}` | detalhe / edita parcial / apaga |
| GET | `/v1/devices/{id}/tags` | tags + valor atual |
| POST | `/v1/devices/{id}/tags` | cria uma tag **ou uma lista** |
| GET / PATCH / DELETE | `/v1/devices/{id}/tags/{tag}` | detalhe / edita / apaga |
| POST | `/v1/devices/{id}/tags/{tag}/write` | `{"value": ...}` — escreve no CLP (só `access=rw`) |
| GET | `/v1/values` | valores atuais; filtros `?device=&tag=&quality=` (repetíveis) |
| GET | `/v1/devices/{id}/values[/{tag}]` | valores de um dispositivo / de uma tag |
| GET | `/v1/history` | série temporal — ver abaixo |
| GET | `/v1/config?format=yaml` | exporta tudo |
| PUT | `/v1/config[?replace=true]` | importa YAML/JSON; sem `replace` faz upsert por dispositivo |
| WS | `/v1/ws?device=&tag=` | snapshot + eventos |

Toda edição vale **na hora**, sem reiniciar: o dispositivo afetado é recarregado e os demais
seguem lendo.

### Valor (`TagValue`)

```json
{ "device": "bausano-01", "tag": "zona01_pv", "value": 133.7, "quality": "good",
  "ts": "2026-09-24T03:53:52.225Z", "last_good_ts": "2026-09-24T03:53:52.225Z",
  "unit": "°C", "error": null }
```

* `quality: "good"` — leitura válida. `"bad"` — dispositivo offline, endereço recusado ou decode falhou.
  Em `bad`, `value` traz o **último valor bom** e `last_good_ts` diz de quando é; `error` diz o motivo.
* `ts` é UTC, resolução de milissegundo.
* Uma tag ruim **nunca** afeta as outras; um dispositivo offline **nunca** afeta os demais.

### WebSocket

Ao conectar: `{"type":"snapshot","devices":{...},"values":[...]}`. Depois, um evento por mudança:

* `{"type":"value", ...TagValue}` — política **por exceção**: emite na primeira leitura, ao mudar de
  qualidade, quando o valor varia mais que o `deadband`, e a cada `heartbeat_s` mesmo sem mudança
  (é o que permite distinguir "estável" de "morto"). `GET /v1/values` reflete cada leitura, emitida ou não.
* `{"type":"device", "device":"...", "state":"online|offline|connecting|idle|disabled", ...}`.

Consumidor lento perde amostras antigas (fila limitada) — nunca trava o coletor.

### Exemplo: cadastrar uma máquina

```bash
curl -X POST localhost:8100/v1/devices -H 'X-API-Key: segredo' -H 'content-type: application/json' \
  -d '{"id":"prensa-01","host":"192.168.0.50","labels":{"linha":"A"}}'

curl -X POST localhost:8100/v1/devices/prensa-01/tags -H 'X-API-Key: segredo' -H 'content-type: application/json' \
  -d '[{"name":"forca","address":1,"scale":0.1,"unit":"N"},
       {"name":"meta","address":6,"access":"rw"}]'
```

Ou versionar tudo num arquivo — ver [`examples/bausano.yaml`](examples/bausano.yaml) (55 tags).

## Histórico (`/v1/history`)

Precisa de `COLETOR_HISTORY_DSN` (PostgreSQL; com a extensão TimescaleDB vira hypertable e aceita
retenção automática). O coletor grava em lote os mesmos eventos do WebSocket; se o banco cair, guarda
até 100 mil eventos em memória e grava tudo quando voltar. `GET /health` mostra `queued`/`written`/`dropped`.

```
GET /v1/history?device=bausano-01&tag=zona01_pv&tag=pressao_cabeca
                &start=2026-09-24T00:00:00Z&end=2026-09-24T06:00:00Z&bucket=5m&agg=avg
```

* Sem `bucket`: leituras cruas (`ts`, `value`, `quality`); linhas `bad` vêm com `value: null`.
* Com `bucket` (`30s`, `5m`, `1h`, `1d`) e `agg` (`avg`, `min`, `max`, `sum`, `count`, `first`, `last`): uma linha por janela.
* Booleanos voltam como 0/1. `limit` (padrão 10 000, máx. 100 000); `truncated: true` avisa que cortou.
* Padrão sem `start`/`end`: a última hora.

## MQTT (nuvem)

Com `COLETOR_MQTT_HOST` definido, o coletor publica (QoS 1):

| Tópico | Conteúdo | Retido |
|--------|----------|:------:|
| `{prefix}/{site}/{device}/{tag}` | o mesmo JSON de `TagValue` | sim |
| `{prefix}/{site}/{device}/_status` | estado do dispositivo (`online`/`offline`...) | sim |
| `{prefix}/{site}/_coletor/status` | `online` / `offline` (LWT — vira `offline` se o coletor cair) | sim |
| `{prefix}/{site}/{device}/{tag}/set` | **entrada** (com `COLETOR_MQTT_COMMANDS=true`): `{"value": 800}` ou `800` | — |
| `{prefix}/{site}/{device}/{tag}/set/result` | `{"ok": true, "value": 800}` ou `{"ok": false, "error": "..."}` | não |

* Assinante que entra depois recebe na hora o valor atual de cada tag (retido).
* **Store-and-forward:** com o broker fora, os eventos ficam num buffer em memória (`COLETOR_MQTT_BUFFER_MAX`,
  padrão 50 000; descarta o mais antigo e conta em `dropped`) e saem em ordem na volta. A cada reconexão o estado
  atual é republicado. O buffer **não** sobrevive a um restart do processo — o histórico é que guarda o passado.
* Escrita por MQTT vem **desligada**: quem publica no broker passaria a comandar máquina. Só ligue com broker
  autenticado e ACL por tópico. Só tags `access=rw` aceitam escrita.
* Ids e nomes são slugs que não começam com `_`, então `_status`/`_coletor` nunca colidem com dispositivo ou tag.

## Como lê o CLP

* **Uma task por dispositivo**, com backoff exponencial (1 s → 30 s) na reconexão.
* **Leitura em blocos**: tags vizinhas viram uma única requisição (`max_gap`, `max_block`). Se o CLP
  recusar um bloco por causa de um vão não mapeado, o coletor desfaz a fusão sozinho e lê tag a tag.
* Intervalo por dispositivo e, opcionalmente, por tag (tags de intervalos diferentes ficam em grupos separados).
* Queda de conexão é detectada por exceção/timeout do protocolo — funciona em qualquer SO.

## Integração com o MES (adaptador)

O Coletor não conhece o MES; quem os liga é o adaptador em `src/monitoramento/` — um cliente
como qualquer outro, que só usa a API acima:

| Sentido | O que faz | Onde |
|---------|-----------|------|
| MES → Coletor | copia `tb_ihm`/`tb_registrador` para dispositivos/tags (`ihm-{id}`; ids do MES nos `labels`). Só reenvia quando o cadastro muda (`config_hash`), a cada 60 s | `importador.py`, `sincronizacao.py` |
| Coletor → MES | assina o WebSocket e grava `tb_log_registrador` (TimescaleDB) | `ingestao.py` |
| MES → CLP | meta e turno vão ao CLP por `POST .../write` | `sincronizacao.py` |

Regras da ingestão que preservam o comportamento antigo (as consultas do MES dependem delas):
quando **qualquer** registrador da máquina muda, grava o snapshot **completo** no mesmo segundo
(a duração "há N min neste status" é medida pela última linha com status diferente); snapshot
idêntico ao anterior não gera linha (heartbeats do Coletor não viram lixo); tag com leitura
ruim fica de fora em vez de derrubar o lote; máquina offline não grava.

O adaptador só mexe em dispositivos com `labels.origem = "mes"`; o que você cadastrar direto no
Coletor (outros clientes, ERP) não é tocado. Gerar o YAML sem subir nada:
`python -m importador --ihms 3008,8 > coletor.yaml` (dentro de `src/monitoramento`).

Para rodar o Coletor **sem** MES nenhum, ignore tudo isto: `docker compose up` nesta pasta.

## Testes

```bash
pip install -r requirements-dev.txt
python -m pytest tests
```

Os testes de integração sobem um servidor Modbus TCP real numa thread e exercitam REST, WebSocket,
queda/recuperação do CLP, escrita, edição em runtime, import/export e autenticação.
