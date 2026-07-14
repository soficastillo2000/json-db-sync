"""Upsert por lotes hacia la base de datos (patrón MERGE idempotente).

El diseño replica el patrón usado en producción contra Oracle:

    MERGE INTO destino d
    USING (SELECT :1 AS llave, ... FROM dual) s
    ON (d.llave = s.llave)
    WHEN MATCHED THEN UPDATE SET ...
    WHEN NOT MATCHED THEN INSERT ...

procesando en lotes (batch) para no saturar la sesión. La versión de este
repo implementa el mismo contrato sobre SQLite (INSERT ... ON CONFLICT DO
UPDATE), de modo que el pipeline completo es ejecutable sin infraestructura.

Propiedades que importan:
- Idempotencia: correr dos veces el mismo archivo deja la tabla igual.
- Lotes con commit por lote: una corrida interrumpida conserva lo ya procesado.
- Métricas de corrida: insertados vs actualizados vs sin cambio.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class SyncStats:
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0

    @property
    def total(self) -> int:
        return self.inserted + self.updated + self.unchanged

    @property
    def summary(self) -> str:
        return (
            f"{self.total} procesados: {self.inserted} insertados, "
            f"{self.updated} actualizados, {self.unchanged} sin cambios"
        )


class UpsertEngine:
    """Aplica upserts por lotes sobre una tabla SQLite."""

    def __init__(self, db_path: str | Path, table: str, key_fields: list[str], batch_size: int = 500):
        self.db_path = str(db_path)
        self.table = table
        self.key_fields = [k.upper() for k in key_fields]
        self.batch_size = batch_size

    def ensure_table(self, columns: list[str]) -> None:
        """Crea la tabla destino si no existe, con llave primaria compuesta."""
        columns = [c.upper() for c in columns]
        faltan = [k for k in self.key_fields if k not in columns]
        if faltan:
            raise ValueError(f"Los campos de llave {faltan} no están entre las columnas {columns}")
        cols_sql = ", ".join(f'"{c}" TEXT' for c in columns)
        pk = ", ".join(f'"{k}"' for k in self.key_fields)
        with sqlite3.connect(self.db_path) as con:
            con.execute(f'CREATE TABLE IF NOT EXISTS "{self.table}" ({cols_sql}, PRIMARY KEY ({pk}))')

    def sync(self, records: list[dict[str, Any]]) -> SyncStats:
        """Upsert de todos los registros, en lotes, con commit por lote."""
        stats = SyncStats()
        if not records:
            return stats

        columns = sorted({c for r in records for c in r})
        self.ensure_table(columns)

        con = sqlite3.connect(self.db_path)
        try:
            for inicio in range(0, len(records), self.batch_size):
                lote = records[inicio : inicio + self.batch_size]
                for record in lote:
                    self._upsert_one(con, columns, record, stats)
                con.commit()  # commit por lote: corrida interrumpida conserva lo procesado
        finally:
            con.close()
        return stats

    def _upsert_one(
        self,
        con: sqlite3.Connection,
        columns: list[str],
        record: dict[str, Any],
        stats: SyncStats,
    ) -> None:
        valores = {c: _to_db(record.get(c)) for c in columns}

        # ¿Existe ya, y con los mismos valores? (para distinguir updated de unchanged)
        where = " AND ".join(f'"{k}" = ?' for k in self.key_fields)
        cur = con.execute(
            f'SELECT {", ".join(f"""\"{c}\"""" for c in columns)} FROM "{self.table}" WHERE {where}',
            [valores[k] for k in self.key_fields],
        )
        existente = cur.fetchone()

        if existente is not None and list(existente) == [valores[c] for c in columns]:
            stats.unchanged += 1
            return

        placeholders = ", ".join("?" for _ in columns)
        cols_sql = ", ".join(f'"{c}"' for c in columns)
        pk = ", ".join(f'"{k}"' for k in self.key_fields)
        no_llave = [c for c in columns if c not in self.key_fields]
        set_sql = ", ".join(f'"{c}" = excluded."{c}"' for c in no_llave) or f'"{self.key_fields[0]}" = excluded."{self.key_fields[0]}"'

        con.execute(
            f'INSERT INTO "{self.table}" ({cols_sql}) VALUES ({placeholders}) '
            f"ON CONFLICT ({pk}) DO UPDATE SET {set_sql}",
            [valores[c] for c in columns],
        )
        if existente is None:
            stats.inserted += 1
        else:
            stats.updated += 1


def _to_db(value: Any) -> Any:
    """Normaliza valores para la BD: dicts/listas anidadas se serializan como texto."""
    if isinstance(value, (dict, list)):
        import json

        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return value
