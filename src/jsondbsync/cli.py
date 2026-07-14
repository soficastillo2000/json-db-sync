"""CLI del pipeline: JSON de entrada -> validación -> upsert por lotes -> resumen.

Uso:
    python -m jsondbsync.cli --input examples/cancelaciones.json \
        --db sync.db --table CANCELACIONES \
        --key ID_SOLICITUD --required ESTADO

Pensado para correr agendado (Task Scheduler / cron) después de que el
automatizador deposita el archivo. El código de salida distingue:
    0 = corrida limpia; 2 = corrida OK pero con registros rechazados;
    1 = error fatal (archivo ausente/corrupto).
"""

from __future__ import annotations

import argparse
import sys

from jsondbsync.engine import UpsertEngine
from jsondbsync.loader import load_export


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sincroniza un export JSON hacia una tabla de base de datos")
    parser.add_argument("--input", required=True, help="Archivo JSON de entrada")
    parser.add_argument("--db", required=True, help="Ruta de la base SQLite destino")
    parser.add_argument("--table", required=True, help="Tabla destino")
    parser.add_argument("--key", required=True, nargs="+", help="Campo(s) que forman la llave")
    parser.add_argument("--required", nargs="*", default=[], help="Otros campos obligatorios")
    parser.add_argument("--batch-size", type=int, default=500, help="Registros por lote (default 500)")
    args = parser.parse_args(argv)

    try:
        carga = load_export(args.input, key_fields=args.key, required_fields=args.required)
    except (FileNotFoundError, ValueError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    engine = UpsertEngine(args.db, args.table, key_fields=args.key, batch_size=args.batch_size)
    stats = engine.sync(carga.records)

    print(f"Entrada  : {carga.summary}")
    print(f"Sync     : {stats.summary}")
    if carga.rejected:
        print("Rechazados:")
        for record, motivo in carga.rejected[:10]:
            llave = {k: record.get(k) for k in (k.upper() for k in args.key)}
            print(f"  - {llave}: {motivo}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
