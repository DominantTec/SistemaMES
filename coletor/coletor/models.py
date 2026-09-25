"""Contrato de dados do Coletor.

O coletor só conhece DOIS conceitos:

* **Dispositivo** — um equipamento que fala um protocolo (hoje: Modbus TCP).
* **Tag** — uma grandeza lida (ou escrita) nesse dispositivo: endereço, tipo, escala.

Ele não sabe o que é OP, turno, meta ou produção. Essa semântica pertence a quem
consome (o MES, o ERP de um cliente, um frontend qualquer). Os nomes (`id` do
dispositivo, `name` da tag) são *slugs* porque viram parte de URL e de tópico MQTT.
"""
from __future__ import annotations

import re
from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,62}$")


def _slug(value: str) -> str:
    if not _SLUG_RE.match(value):
        raise ValueError(
            "use minúsculas, dígitos, '_', '-' ou '.' (1 a 63 caracteres, começando por "
            "letra ou dígito) — o nome vira parte de URL e de tópico MQTT"
        )
    return value


class Protocol(str, Enum):
    modbus_tcp = "modbus_tcp"


class RegisterKind(str, Enum):
    """Área de memória Modbus."""
    holding = "holding"      # FC03 leitura / FC16 escrita
    input = "input"          # FC04 (somente leitura)
    coil = "coil"            # FC01 leitura / FC05 escrita (bit)
    discrete = "discrete"    # FC02 (bit, somente leitura)


class DataType(str, Enum):
    bool = "bool"
    u16 = "u16"
    i16 = "i16"
    u32 = "u32"
    i32 = "i32"
    f32 = "f32"
    string = "string"        # ASCII, 2 caracteres por registrador (byte alto primeiro)


class WordOrder(str, Enum):
    """Ordem das words em valores de 32 bits (u32/i32/f32).

    `low_first` (padrão) = word baixa no endereço menor — é o que os CLPs Delta fazem.
    """
    low_first = "low_first"
    high_first = "high_first"


class Access(str, Enum):
    r = "r"
    rw = "rw"


class Quality(str, Enum):
    good = "good"
    bad = "bad"              # sem leitura válida (offline, endereço rejeitado, decode falhou)


class TagConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    address: int = Field(ge=0, le=65535, description="Endereço base 0, como no protocolo")
    kind: RegisterKind = RegisterKind.holding
    datatype: DataType = DataType.u16
    length: int | None = Field(
        default=None, ge=1, le=125,
        description="Só para string: nº de registradores (2 caracteres cada)")
    word_order: WordOrder = WordOrder.low_first
    scale: float = Field(default=1.0, description="valor = bruto × scale + offset")
    offset: float = 0.0
    decimals: int | None = Field(
        default=None, ge=0, le=12,
        description="Casas decimais do valor calculado (padrão: 6 para números com escala/float)")
    unit: str | None = None
    description: str | None = None
    access: Access = Access.r
    poll_interval_ms: int | None = Field(
        default=None, ge=50,
        description="Sobrescreve o intervalo do dispositivo para esta tag")
    deadband: float = Field(
        default=0.0, ge=0,
        description="Variação mínima para publicar evento (0 = qualquer mudança)")
    heartbeat_s: float = Field(
        default=60.0, ge=0,
        description="Republica o valor mesmo sem mudança a cada N segundos (0 = nunca). "
                    "É o que permite distinguir 'estável' de 'morto' no histórico.")
    enabled: bool = True
    labels: dict[str, str] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return _slug(v)

    @field_validator("scale")
    @classmethod
    def _scale(cls, v: float) -> float:
        if v == 0:
            raise ValueError("scale não pode ser 0")
        return v

    @model_validator(mode="after")
    def _coerencia(self) -> "TagConfig":
        bit = self.kind in (RegisterKind.coil, RegisterKind.discrete)
        if bit and self.datatype != DataType.bool:
            raise ValueError(f"kind '{self.kind.value}' só aceita datatype 'bool'")
        if self.kind in (RegisterKind.input, RegisterKind.discrete) and self.access == Access.rw:
            raise ValueError(f"kind '{self.kind.value}' é somente leitura (access='r')")
        if self.datatype == DataType.string and not self.length:
            raise ValueError("datatype 'string' exige 'length' (registradores)")
        if self.address + self.words - 1 > 65535:
            raise ValueError("a tag ultrapassa o endereço 65535")
        return self

    @property
    def words(self) -> int:
        """Quantos registradores (ou bits) a tag ocupa."""
        if self.datatype == DataType.string:
            return int(self.length or 1)
        if self.datatype in (DataType.u32, DataType.i32, DataType.f32):
            return 2
        return 1

    @property
    def is_bit(self) -> bool:
        return self.kind in (RegisterKind.coil, RegisterKind.discrete)


class DeviceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str | None = None
    description: str | None = None
    protocol: Protocol = Protocol.modbus_tcp
    host: str = Field(min_length=1)
    port: int = Field(default=502, ge=1, le=65535)
    unit_id: int = Field(default=1, ge=0, le=247)
    poll_interval_ms: int = Field(default=1000, ge=50)
    timeout_s: float = Field(default=3.0, gt=0, le=60)
    retries: int = Field(default=1, ge=0, le=10)
    max_gap: int = Field(
        default=4, ge=0, le=125,
        description="Registradores não usados que podem ser lidos junto para fundir "
                    "duas tags num único bloco (0 = só funde tags coladas)")
    max_block: int = Field(
        default=100, ge=1, le=125,
        description="Máximo de registradores por requisição (o DVP da Delta aceita ~100)")
    enabled: bool = True
    labels: dict[str, str] = Field(
        default_factory=dict,
        description="Metadados livres (site, linha, tipo de máquina...) devolvidos junto do dispositivo")

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        return _slug(v)


class DeviceWithTags(DeviceConfig):
    tags: list[TagConfig] = Field(default_factory=list)

    @model_validator(mode="after")
    def _tags_unicas(self) -> "DeviceWithTags":
        vistos: set[str] = set()
        for t in self.tags:
            if t.name in vistos:
                raise ValueError(f"tag duplicada no dispositivo '{self.id}': {t.name}")
            vistos.add(t.name)
        return self


class ConfigDoc(BaseModel):
    """Documento completo de configuração (import/export em JSON ou YAML)."""
    model_config = ConfigDict(extra="forbid")

    version: int = 1
    devices: list[DeviceWithTags] = Field(default_factory=list)

    @model_validator(mode="after")
    def _devices_unicos(self) -> "ConfigDoc":
        ids = [d.id for d in self.devices]
        if len(ids) != len(set(ids)):
            raise ValueError("ids de dispositivo duplicados no documento")
        return self


# ─── Runtime ──────────────────────────────────────────────────────────────────

class TagValue(BaseModel):
    """Uma leitura. É também o payload dos eventos de WebSocket (e, depois, do MQTT)."""
    device: str
    tag: str
    value: bool | int | float | str | None = None
    quality: Quality
    ts: datetime = Field(description="Quando esta amostra foi coletada (UTC)")
    last_good_ts: datetime | None = Field(
        default=None, description="Quando o valor foi lido com sucesso pela última vez")
    unit: str | None = None
    error: str | None = None


class DeviceState(str, Enum):
    connecting = "connecting"
    online = "online"
    offline = "offline"
    idle = "idle"            # habilitado, mas sem tags habilitadas
    disabled = "disabled"


class DeviceStatus(BaseModel):
    state: DeviceState = DeviceState.disabled
    since: datetime | None = None
    last_ok: datetime | None = None
    last_error: str | None = None
    consecutive_failures: int = 0
    reconnects: int = 0
    polls_ok: int = 0
    polls_error: int = 0
    latency_ms: float | None = None


class DeviceOut(DeviceConfig):
    tag_count: int = 0
    status: DeviceStatus = Field(default_factory=DeviceStatus)


class TagOut(TagConfig):
    device_id: str
    current: TagValue | None = None


class WriteRequest(BaseModel):
    value: bool | int | float | str


class WriteResult(BaseModel):
    device: str
    tag: str
    written: Any
