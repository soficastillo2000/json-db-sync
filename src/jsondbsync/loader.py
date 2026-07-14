"""Lectura y normalización del archivo de entrada (export JSON).

El caso típico: un automatizador low-code (Power Automate, Zapier, etc.)
exporta una lista o formulario a JSON, y ese archivo se sincroniza a disco.
Este módulo lo convierte en registros limpios listos para el upsert.

Lecciones de producción incorporadas:
- El archivo puede estar a medio escribir por el sincronizador (OneDrive/Drive):
  un JSON truncado se reporta como error claro, no como stacktrace críptico.
- Los registros vienen con claves inconsistentes (mayúsculas, espacios):
  se normalizan antes de validar.
- Un registro inválido no bota la corrida: se separa en `rechazados` con motivo.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class LoadResult:
    """Resultado de la carga: registros válidos y rechazados con su motivo."""

    records: list[dict[str, Any]] = field(default_factory=list)
    rejected: list[tuple[dict[str, Any], str]] = field(default_factory=list)

    @property
    def summary(self) -> str:
        return f"{len(self.records)} válidos, {len(self.rejected)} rechazados"


def _normalize_keys(record: dict[str, Any]) -> dict[str, Any]:
    """Claves a MAYÚSCULAS sin espacios extremos: 'id contrato ' -> 'ID CONTRATO'."""
    return {str(k).strip().upper(): v for k, v in record.items()}


def load_export(
    path: str | Path,
    key_fields: list[str],
    required_fields: list[str] | None = None,
) -> LoadResult:
    """Lee el export JSON y devuelve registros normalizados y validados.

    Args:
        path: ruta al archivo JSON (lista de objetos, o un objeto con clave 'value'
              como exportan las APIs de listas de Microsoft).
        key_fields: campos que forman la llave del registro (obligatorios y no vacíos).
        required_fields: otros campos obligatorios.

    Raises:
        FileNotFoundError: si el archivo no existe.
        ValueError: si el JSON está corrupto/truncado o no es una lista de objetos.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"No existe el archivo de entrada: {path}")

    raw = path.read_text(encoding="utf-8-sig")  # BOM frecuente en exports de Windows
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(
            f"JSON inválido o truncado en {path.name} (línea {e.lineno}): "
            "si el archivo lo escribe un sincronizador, puede estar a medio copiar. "
            "Reintentar cuando termine la sincronización."
        ) from e

    # Soporta tanto lista directa como envoltorio {'value': [...]}
    if isinstance(data, dict) and isinstance(data.get("value"), list):
        data = data["value"]
    if not isinstance(data, list):
        raise ValueError(f"Se esperaba una lista de registros en {path.name}")

    key_fields = [k.strip().upper() for k in key_fields]
    required = [k.strip().upper() for k in (required_fields or [])]

    result = LoadResult()
    for item in data:
        if not isinstance(item, dict):
            result.rejected.append(({"_raw": item}, "El registro no es un objeto JSON"))
            continue
        record = _normalize_keys(item)
        vacios = [
            c for c in key_fields + required
            if record.get(c) in (None, "") or str(record.get(c)).strip() == ""
        ]
        if vacios:
            result.rejected.append((record, f"Campos obligatorios vacíos: {vacios}"))
            continue
        result.records.append(record)

    return result
