# Mesa-trading

Motor contable de la Mesa de Trading paper (libro único en USD, inicio 2026-12-07).

Los agentes programados de la mesa deciden; este motor calcula. Hace los fills, las salidas por política, los eventos (cupones, dividendos, vencimientos), el FX a MEP, la financiación de CFDs, el NAV y los benchmarks, el sizing con todos los límites, los costos por venue, los indicadores, las carteras de comparación y el replay de ideas.

## Archivos

| Archivo | Qué es |
|---|---|
| `engine.py` | Motor (Python 3, sin dependencias). `python3 engine.py <comando> --help` |
| `params.json` | Parámetros: costos por venue, límites, regímenes, políticas de salida |
| `tests.py` | Escenarios A–J. `python3 tests.py` tiene que terminar en `TODOS LOS TESTS OK` |

Comandos: `step`, `size`, `check`, `cost`, `indicators`, `trend`, `carry`, `shadow`, `replay`.

## Cómo lo usan los agentes

1. Leen `config/engine` en la base del dashboard: `engine_url`, `params_url` y `sha256`.
2. Bajan `engine.py` y `params.json` con `curl` desde `raw.githubusercontent.com`.
3. Verifican el sha256 de `engine.py`. Si no coincide, no lo usan y anotan "sin motor".

Por eso, **cada cambio a `engine.py` exige actualizar el sha256 en `config/engine`**. Si no, los agentes lo rechazan.

## Qué no va en este repo

Nada sensible. No hay claves, cuentas, saldos ni posiciones; el estado del libro vive en la base del dashboard. El repo es público para que los agentes lo descarguen sin credenciales.

Las ideas y los resultados son hipótesis de un libro paper, no asesoramiento financiero.
