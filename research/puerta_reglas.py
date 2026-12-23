"""Puerta para reglas nuevas (charter sección 14, CLAUDE_20261223_4). Herramienta reutilizable; no es retroactiva.

1. Prueba de ruido. La serie de pesos de la regla se desplaza en el tiempo contra los retornos de sus activos (corrimiento circular al azar,
   200 veces, de 60 ruedas o más). Cada versión conserva la exposición media, la duración de las posiciones y los costos de la regla, y sólo
   pierde el momento elegido. Pasa si el Sharpe de la regla supera al 95% de las versiones corridas. Una regla que gana sólo por estar
   comprada en un mercado que sube no pasa: eso lo da el activo, no la regla.
2. Datos bajo llave. Los últimos 24 meses se separan antes de diseñar (cortar()). abrir() los usa UNA vez por regla, con el criterio escrito
   antes, y deja el resultado en research/llave.json aunque sea malo; una segunda apertura de la misma regla da error.

Uso con una regla de pipeline/strategies.py:
  python3 research/puerta_reglas.py --data <clon de la rama data> --regla crypto_trend_v1
Uso desde el script de una regla nueva:
  import puerta_reglas as G
  dis, llave = G.cortar(fechas)                       # diseñar y elegir sólo con dis
  G.ruido(pesos, retornos, costo)                     # sobre el tramo de diseño
  G.abrir("regla_v1", "Sharpe > 0,3 y caída < 25%", lambda: evaluar(llave))
"""
import argparse
import datetime as dt
import importlib.util
import json
import math
import os
import sys

import numpy as np

AQUI = os.path.dirname(os.path.abspath(__file__))
LLAVE = os.path.join(AQUI, "llave.json")
N, PASA, MIN_CORR, MESES = 200, 0.95, 60, 24


def sharpe(x, por_anio=252):
    s = x.std(ddof=1)
    return float(x.mean() / s * math.sqrt(por_anio)) if s > 0 else 0.0


def neto(pesos, ret, costo, corr=0):
    """Retorno diario de la cartera. pesos[t, k] es lo que se tiene durante el retorno t; costo por activo sobre |cambio de peso|."""
    w = np.roll(pesos, corr, axis=0)
    dw = np.abs(np.diff(w, axis=0, prepend=w[:1] * 0))
    return (w * ret).sum(1) - (dw * costo).sum(1)


def ruido(pesos, ret, costo, n=N, semilla=7, por_anio=252):
    pesos, ret, costo = np.asarray(pesos, float), np.asarray(ret, float), np.asarray(costo, float)
    T = len(ret)
    if T < 4 * MIN_CORR:
        raise ValueError("historia corta para la prueba de ruido: %d ruedas" % T)
    obs = sharpe(neto(pesos, ret, costo), por_anio)
    rng = np.random.default_rng(semilla)
    nulos = np.array([sharpe(neto(pesos, ret, costo, int(c)), por_anio) for c in rng.integers(MIN_CORR, T - MIN_CORR, n)])
    # igual que el azar no alcanza: los empates cuentan en contra (comprar y mantener da percentil 0)
    pct = float((nulos < obs - 1e-9).mean())
    return {"sharpe": round(obs, 3), "sharpe_azar_medio": round(float(nulos.mean()), 3), "sharpe_azar_p95": round(float(np.quantile(nulos, 0.95)), 3), "percentil": round(pct * 100, 1),
            "exposicion_media": round(float(np.abs(pesos).sum(1).mean()), 3), "ruedas": T, "versiones": n, "pasa": pct >= PASA}


def cortar(fechas, meses=MESES):
    """(fechas de diseño, fechas bajo llave): los últimos 24 meses quedan afuera del diseño."""
    f = sorted(fechas)
    u = dt.date.fromisoformat(f[-1])
    m = u.year * 12 + u.month - 1 - meses
    c = "%04d-%02d-%02d" % (m // 12, m % 12 + 1, min(u.day, 28))
    return [x for x in f if x <= c], [x for x in f if x > c]


def abrir(regla, criterio, evaluar, ruta=LLAVE):
    """Abre la llave una sola vez. evaluar() devuelve {pasa: bool, ...}; se anota antes de devolverlo."""
    reg = json.load(open(ruta)) if os.path.exists(ruta) else {}
    if regla in reg:
        raise SystemExit("la llave de %s ya se abrió el %s: %s. Una variante es una regla nueva y suma una prueba." % (regla, reg[regla]["abierta"], reg[regla]["resultado"]))
    if not criterio:
        raise SystemExit("falta el criterio, escrito antes de abrir")
    r = evaluar()
    reg[regla] = {"abierta": dt.date.today().isoformat(), "criterio": criterio, "resultado": r}
    with open(ruta, "w") as f:
        json.dump(reg, f, ensure_ascii=False, indent=1)
    return r


def de_strategies(regla, data):
    """Pesos, retornos de apertura a apertura y costos de una regla de pipeline/strategies.py (señal al cierre t, ejecución en la apertura t+1)."""
    raiz = os.path.join(AQUI, "..")
    sys.argv = ["x", "--data", data, "--engine", raiz + "/engine.py", "--params", raiz + "/params.json", "--config", raiz + "/pipeline/strategies.json"]
    s = importlib.util.spec_from_file_location("S", raiz + "/pipeline/strategies.py")
    S = importlib.util.module_from_spec(s)
    s.loader.exec_module(S)
    cfg = next(c for c in S.CFG["strategies"] if c["id"] == regla)
    fn, tipos, base = S.RULES[regla]
    px = {a: S.load_asset(a, tipos.get(a, base)) for a in cfg["assets"]}
    bench = S.load_asset("SPY", "us")
    cal = sorted(set.intersection(*[set(v) for v in px.values()]))
    st = {"assets": cfg["assets"], "px": px, "cfg": cfg, "bench": bench, "freq": cfg["freq"], "hold": {}, "diag": {}}
    w, W = {}, []
    for i, d in enumerate(cal):
        if S.is_period_end(cal, i, cfg["freq"]):
            w = fn(st, d) or {}
        W.append([w.get(a, 0.0) for a in cfg["assets"]])
    ap = np.array([[px[a][d].get("o") or px[a][d]["c"] for a in cfg["assets"]] for d in cal])
    ret = ap[2:] / ap[1:-1] - 1  # apertura t+1 a apertura t+2
    ini = next((i for i, x in enumerate(W) if any(x)), 0)
    costo = [S.cost_frac(regla, a)[0] for a in cfg["assets"]]
    return cal[ini + 1:-1], np.array(W[:-2])[ini:], ret[ini:], costo, 365 if base == "crypto" else 252


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--regla", required=True)
    a = ap.parse_args()
    f, w, r, c, pa = de_strategies(a.regla, a.data)
    print(json.dumps({"regla": a.regla, "desde": f[0], "hasta": f[-1], **ruido(w, r, c, por_anio=pa)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
