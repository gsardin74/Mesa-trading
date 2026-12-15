"""Backtest descriptivo del score de régimen (MAC_20261210_1, motor 1.7).

Qué mide (fijado antes de correr): con las definiciones de params.regime_score y el mismo código del motor
(engine.regime_score y engine.regime_effective), una lectura por cada corrida de Global Macro (lunes y jueves, con
datos hasta el día anterior) desde que hay 40 semanas de SPY. Para cada régimen efectivo: cantidad de lecturas y,
desde el último cierre conocido, el retorno de SPY a 21 ruedas (promedio y mediana), la volatilidad realizada de
esas 21 ruedas (anualizada) y la frecuencia de una caída de más de 5% dentro de ellas. No es una estrategia: no se
registra ni cuenta como prueba para el Deflated Sharpe.

Limitaciones: el crédito (HY OAS de ICE en FRED) sólo tiene historia desde 2023-12-15: antes, el score tiene 5
componentes y no puede llegar a los mismos valores. FRED publica con un día de rezago y el backtest no lo modela.

Uso: python3 research/regimen_2026-12-15.py <clon de la rama data> [salida.json]
"""
import datetime as dt
import functools
import json
import math
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import engine  # noqa: E402

engine._csv_series = functools.lru_cache(maxsize=None)(engine._csv_series)


def main(data, out=None):
    cfg = json.load(open(os.path.join(os.path.dirname(HERE), "params.json")))["regime_score"]
    spy = engine._csv_series(os.path.join(data, "hist/us/SPY.csv"))
    dates = [d for d, _ in spy]
    px = dict(spy)
    first = dt.date.fromisoformat(dates[0]) + dt.timedelta(weeks=cfg["sma_long_weeks"] + 1)
    last = dt.date.fromisoformat(dates[-1])
    hist, rows = [], []
    d = first
    while d <= last:
        if d.weekday() in (0, 3):  # lunes y jueves, como Global Macro
            asof = str(d - dt.timedelta(days=1))
            res = engine.regime_score(data, asof, cfg)
            eff, _ = engine.regime_effective(res["raw"], res["score"], hist)
            hist = (hist + [{"date": asof, "score": res["score"], "raw": res["raw"], "effective": eff}])[-6:]
            known = [x for x in dates if x <= asof]
            i0 = dates.index(known[-1])
            row = {"lectura": str(d), "asof": asof, "score": res["score"], "raw": res["raw"], "effective": eff,
                   "componentes": len(res["components"])}
            if i0 + 21 < len(dates):
                path = [px[x] for x in dates[i0:i0 + 22]]
                rets = [path[k] / path[k - 1] - 1 for k in range(1, len(path))]
                row.update(fwd21_pct=round((path[-1] / path[0] - 1) * 100, 3),
                           vol21_pct=round(statistics.stdev(rets) * math.sqrt(252) * 100, 2),
                           caida5=min(path) / path[0] - 1 < -0.05)
            rows.append(row)
        d += dt.timedelta(days=1)

    def resumen(rs):
        f = [r for r in rs if "fwd21_pct" in r]
        if not f:
            return {"lecturas": len(rs)}
        return {"lecturas": len(rs), "con_21_ruedas": len(f), "fwd21_prom_pct": round(statistics.mean(r["fwd21_pct"] for r in f), 2),
                "fwd21_mediana_pct": round(statistics.median(r["fwd21_pct"] for r in f), 2),
                "vol21_prom_pct": round(statistics.mean(r["vol21_pct"] for r in f), 1),
                "caida_mayor_5_pct_frec": round(sum(r["caida5"] for r in f) / len(f), 3)}
    regs = ["RISK-ON", "NEUTRAL", "RISK-OFF", "CRISIS"]
    out_d = {"generado": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "engine_version": engine.ENGINE_VERSION,
             "desde": rows[0]["lectura"], "hasta": rows[-1]["lectura"], "lecturas": len(rows),
             "por_regimen_efectivo": {g: resumen([r for r in rows if r["effective"] == g]) for g in regs},
             "por_regimen_efectivo_con_credito": {g: resumen([r for r in rows if r["effective"] == g and r["componentes"] == 6]) for g in regs},
             "todas": resumen(rows), "cambios_de_regimen": sum(1 for a, b in zip(rows, rows[1:]) if a["effective"] != b["effective"]),
             "lecturas_detalle": rows}
    if out:
        json.dump(out_d, open(out, "w"), ensure_ascii=False, indent=1)
    return out_d


if __name__ == "__main__":
    r = main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
    print(json.dumps({k: v for k, v in r.items() if k != "lecturas_detalle"}, ensure_ascii=False, indent=1))
