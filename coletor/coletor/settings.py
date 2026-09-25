"""Configuração do PROCESSO (variáveis de ambiente `COLETOR_*`).

Dispositivos e tags NÃO ficam aqui: vivem no banco do coletor e são editados em
runtime pela API (`/v1/devices`, `/v1/config`).
"""
from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="COLETOR_", env_file=".env", extra="ignore",
                                      env_ignore_empty=True)

    host: str = "0.0.0.0"
    port: int = 8100
    db_path: str = "data/coletor.db"

    # Chaves de API. Sem nenhuma configurada a API fica ABERTA (ok em bancada, nunca em cliente).
    #   admin_key -> tudo (CRUD de dispositivos/tags, escrita em CLP, import de config)
    #   read_key  -> só leitura (valores, status, WebSocket) — pode ser dada a frontends de terceiros
    admin_key: str | None = None
    read_key: str | None = None

    # Origens permitidas para navegador (CORS). "*" = qualquer uma.
    cors_origins: str = "*"

    # Se o banco estiver vazio no boot, importa este YAML/JSON (config como código).
    seed_file: str | None = None

    # Histórico (Fase 2) — PostgreSQL/TimescaleDB. Sem DSN, o histórico fica desligado.
    #   ex.: postgresql://usuario:senha@host:5432/banco
    history_dsn: str | None = None
    history_retention_days: int | None = None      # só com TimescaleDB
    history_batch: int = 500
    history_flush_s: float = 1.0
    history_buffer_max: int = 100_000

    # MQTT (Fase 3) — canal de nuvem. Sem host, fica desligado.
    #   tópicos: {mqtt_prefix}/{site}/{device}/{tag}  (ver coletor/sinks/mqtt.py)
    mqtt_host: str | None = None
    mqtt_port: int = 1883
    mqtt_username: str | None = None
    mqtt_password: str | None = None
    mqtt_tls: bool = False
    mqtt_prefix: str = "pcp"
    mqtt_client_id: str | None = None
    mqtt_commands: bool = False                    # aceita escrita em CLP via tópico .../set
    mqtt_buffer_max: int = 50_000
    site: str = "default"                          # identifica a instalação nos tópicos

    log_level: str = "INFO"

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]
