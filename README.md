# json-db-sync

Pipeline de sincronización **archivo JSON → base de datos** con upsert idempotente por lotes. El eslabón Python de un flujo low-code típico:

```
Formulario / Lista (SharePoint, Forms, etc.)
        │  automatizador (Power Automate, Zapier)
        ▼
   export.json  ──sincronizador de archivos──▶  disco local
        │
        ▼
   json-db-sync (este repo, agendado)
        │
        ▼
   tabla destino (MERGE idempotente por lotes)
```

Nació de un pipeline real en producción: un formulario corporativo cuyo automatizador exporta JSON, un sincronizador de archivos que lo deja en disco, y un job agendado que lo carga a Oracle vía `MERGE` en lotes de 500. Este repo generaliza ese patrón y lo hace ejecutable sin infraestructura: el motor implementa el mismo contrato sobre SQLite (`INSERT ... ON CONFLICT DO UPDATE`).

## Propiedades del diseño

- **Idempotencia**: correr dos veces el mismo archivo deja la tabla idéntica. La corrida reporta `insertados / actualizados / sin cambios`, así que un re-proceso accidental es visible e inofensivo.
- **Commit por lote**: una corrida interrumpida a mitad de camino conserva los lotes ya procesados; el siguiente run retoma sin duplicar (gracias a la idempotencia).
- **Un registro malo no bota la corrida**: los registros con llave o campos obligatorios vacíos se separan como `rechazados` con motivo explícito. Código de salida 2 = corrida OK con rechazos (distinguible de 0 = limpia y 1 = error fatal), útil para alertar desde el scheduler.
- **JSON a medio escribir es un caso esperado**: los sincronizadores de archivos (OneDrive, Drive) pueden tardar en copiar; un JSON truncado produce un error claro que dice exactamente eso, no un stacktrace críptico.
- **Claves inconsistentes se normalizan**: `"id solicitud "` y `"ID_SOLICITUD"` son el mismo campo; los exports de herramientas low-code rara vez son prolijos.
- **BOM de Windows** (`utf-8-sig`) y envoltorio `{"value": [...]}` de las APIs de listas de Microsoft, soportados de fábrica.

## Uso

```bash
PYTHONPATH=src python -m jsondbsync.cli \
  --input examples/cancelaciones.json \
  --db sync.db --table CANCELACIONES \
  --key ID_SOLICITUD --required ESTADO
```

Salida de la primera corrida:

```
Entrada  : 3 válidos, 2 rechazados
Sync     : 3 procesados: 3 insertados, 0 actualizados, 0 sin cambios
Rechazados:
  - {'ID_SOLICITUD': ''}: Campos obligatorios vacíos: ['ID_SOLICITUD']
  - {'ID_SOLICITUD': 'S-1004'}: Campos obligatorios vacíos: ['ESTADO']
```

Y de la segunda (mismo archivo — nótese la idempotencia):

```
Sync     : 3 procesados: 0 insertados, 0 actualizados, 3 sin cambios
```

El JSON de ejemplo (`examples/cancelaciones.json`) trae casos borde intencionales: claves en mayúsculas/minúsculas mezcladas, una clave con espacio, una llave vacía y un campo obligatorio nulo.

## Agendamiento

Pensado para correr con Task Scheduler (Windows) o cron después de la ventana de sincronización del archivo. Lección de producción: si el archivo lo deposita un sincronizador corporativo, medir cuánto tarda realmente en llegar (puede ser horas, no minutos) y agendar el job después de esa ventana, no junto al trigger del automatizador.

## Tests

```bash
PYTHONPATH=src python -m pytest tests/ -v
```

12 tests cubren normalización de claves, validación con rechazos, JSON truncado, BOM, idempotencia, distinción update/unchanged, lotes y valores anidados.

## Adaptación a otros motores

`UpsertEngine` concentra todo el SQL. Para Oracle, la misma interfaz (`ensure_table` + `sync`) se implementa con `MERGE INTO ... USING ... ON ... WHEN MATCHED / WHEN NOT MATCHED` y `executemany` por lote; para Postgres, el `ON CONFLICT` es casi idéntico al de SQLite.

## Estructura

```
├── examples/cancelaciones.json   # export de ejemplo con casos borde
├── src/jsondbsync/
│   ├── loader.py                 # lectura, normalización y validación
│   ├── engine.py                 # upsert idempotente por lotes
│   └── cli.py                    # orquestador y códigos de salida
└── tests/
```
