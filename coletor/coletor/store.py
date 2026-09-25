"""Banco de configuração do coletor (SQLite, arquivo próprio).

Guarda dispositivos e tags como documentos JSON validados pelos modelos pydantic —
o contrato evolui sem migração de coluna. É um banco de *configuração* (poucas linhas,
escrita rara); o histórico de telemetria vai para outro lugar (Fase 2).

Todas as chamadas são síncronas e rápidas; a API as chama direto do event loop.
"""
from __future__ import annotations

import functools
import sqlite3
import threading
from pathlib import Path
from typing import Any

from .models import ConfigDoc, DeviceConfig, DeviceWithTags, TagConfig


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


def _locked(fn):
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return fn(self, *args, **kwargs)
    return wrapper


class ConfigStore:
    """Seguro entre threads: endpoints síncronos do FastAPI rodam em threadpool, os
    assíncronos no event loop — todos passam pelo mesmo lock."""

    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute("PRAGMA foreign_keys = ON")
        if path != ":memory:":
            self._db.execute("PRAGMA journal_mode = WAL")
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS device (
                id   TEXT PRIMARY KEY,
                data TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS tag (
                device_id TEXT NOT NULL REFERENCES device(id) ON DELETE CASCADE,
                name      TEXT NOT NULL,
                data      TEXT NOT NULL,
                PRIMARY KEY (device_id, name)
            );
            """
        )
        self._db.commit()

    @_locked
    def close(self) -> None:
        self._db.close()

    # ── dispositivos ──────────────────────────────────────────────────────────
    @_locked
    def count_devices(self) -> int:
        return self._db.execute("SELECT COUNT(*) FROM device").fetchone()[0]

    @_locked
    def list_devices(self) -> list[DeviceConfig]:
        rows = self._db.execute("SELECT data FROM device ORDER BY id").fetchall()
        return [DeviceConfig.model_validate_json(r[0]) for r in rows]

    @_locked
    def get_device(self, device_id: str) -> DeviceConfig:
        row = self._db.execute("SELECT data FROM device WHERE id = ?", (device_id,)).fetchone()
        if row is None:
            raise NotFound(f"dispositivo '{device_id}' não existe")
        return DeviceConfig.model_validate_json(row[0])

    @_locked
    def add_device(self, device: DeviceConfig) -> DeviceConfig:
        try:
            self._db.execute(
                "INSERT INTO device (id, data) VALUES (?, ?)",
                (device.id, DeviceConfig(**device.model_dump(exclude={"tags"})).model_dump_json()),
            )
            self._db.commit()
        except sqlite3.IntegrityError:
            self._db.rollback()
            raise Conflict(f"dispositivo '{device.id}' já existe") from None
        return device

    @_locked
    def update_device(self, device_id: str, patch: dict[str, Any]) -> DeviceConfig:
        atual = self.get_device(device_id)
        if "id" in patch and patch["id"] != device_id:
            raise ValueError("o id do dispositivo não pode ser alterado")
        novo = DeviceConfig.model_validate({**atual.model_dump(), **patch})
        self._db.execute("UPDATE device SET data = ? WHERE id = ?", (novo.model_dump_json(), device_id))
        self._db.commit()
        return novo

    @_locked
    def delete_device(self, device_id: str) -> None:
        cur = self._db.execute("DELETE FROM device WHERE id = ?", (device_id,))
        self._db.commit()
        if cur.rowcount == 0:
            raise NotFound(f"dispositivo '{device_id}' não existe")

    # ── tags ──────────────────────────────────────────────────────────────────
    @_locked
    def list_tags(self, device_id: str) -> list[TagConfig]:
        self.get_device(device_id)
        rows = self._db.execute("SELECT data FROM tag WHERE device_id = ?", (device_id,)).fetchall()
        tags = [TagConfig.model_validate_json(r[0]) for r in rows]
        return sorted(tags, key=lambda t: (t.address, t.name))

    @_locked
    def count_tags(self, device_id: str) -> int:
        return self._db.execute("SELECT COUNT(*) FROM tag WHERE device_id = ?", (device_id,)).fetchone()[0]

    @_locked
    def get_tag(self, device_id: str, name: str) -> TagConfig:
        self.get_device(device_id)
        row = self._db.execute(
            "SELECT data FROM tag WHERE device_id = ? AND name = ?", (device_id, name)
        ).fetchone()
        if row is None:
            raise NotFound(f"tag '{name}' não existe no dispositivo '{device_id}'")
        return TagConfig.model_validate_json(row[0])

    @_locked
    def add_tags(self, device_id: str, tags: list[TagConfig]) -> list[TagConfig]:
        """Insere todas ou nenhuma."""
        self.get_device(device_id)
        try:
            for tag in tags:
                self._db.execute(
                    "INSERT INTO tag (device_id, name, data) VALUES (?, ?, ?)",
                    (device_id, tag.name, tag.model_dump_json()),
                )
            self._db.commit()
        except sqlite3.IntegrityError:
            self._db.rollback()
            raise Conflict("já existe uma tag com esse nome neste dispositivo") from None
        return tags

    @_locked
    def update_tag(self, device_id: str, name: str, patch: dict[str, Any]) -> TagConfig:
        atual = self.get_tag(device_id, name)
        novo = TagConfig.model_validate({**atual.model_dump(), **patch})
        if novo.name != name:
            raise ValueError("o nome da tag não pode ser alterado (apague e crie outra)")
        self._db.execute(
            "UPDATE tag SET data = ? WHERE device_id = ? AND name = ?",
            (novo.model_dump_json(), device_id, name),
        )
        self._db.commit()
        return novo

    @_locked
    def delete_tag(self, device_id: str, name: str) -> None:
        self.get_device(device_id)
        cur = self._db.execute("DELETE FROM tag WHERE device_id = ? AND name = ?", (device_id, name))
        self._db.commit()
        if cur.rowcount == 0:
            raise NotFound(f"tag '{name}' não existe no dispositivo '{device_id}'")

    # ── documento completo ────────────────────────────────────────────────────
    @_locked
    def export_doc(self) -> ConfigDoc:
        return ConfigDoc(devices=[
            DeviceWithTags(**dev.model_dump(), tags=self.list_tags(dev.id))
            for dev in self.list_devices()
        ])

    @_locked
    def import_doc(self, doc: ConfigDoc, replace: bool = False) -> set[str]:
        """Importa numa transação só. `replace=True` apaga tudo que não estiver no documento;
        caso contrário faz upsert por dispositivo (as tags do dispositivo são substituídas).
        Devolve os ids de dispositivo afetados (para o engine recarregar)."""
        afetados: set[str] = set()
        try:
            if replace:
                ids_novos = {d.id for d in doc.devices}
                for (dev_id,) in self._db.execute("SELECT id FROM device").fetchall():
                    if dev_id not in ids_novos:
                        self._db.execute("DELETE FROM device WHERE id = ?", (dev_id,))
                        afetados.add(dev_id)
            for dev in doc.devices:
                base = DeviceConfig(**dev.model_dump(exclude={"tags"}))
                self._db.execute(
                    "INSERT INTO device (id, data) VALUES (?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET data = excluded.data",
                    (dev.id, base.model_dump_json()),
                )
                self._db.execute("DELETE FROM tag WHERE device_id = ?", (dev.id,))
                for tag in dev.tags:
                    self._db.execute(
                        "INSERT INTO tag (device_id, name, data) VALUES (?, ?, ?)",
                        (dev.id, tag.name, tag.model_dump_json()),
                    )
                afetados.add(dev.id)
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise
        return afetados
