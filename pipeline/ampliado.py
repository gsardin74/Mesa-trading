"""Universo ampliado (sin IA): historia diaria de más acciones de EE.UU. y más criptos, para que el generador de candidatas y los
analistas tengan de dónde sacar ideas. Corre antes de fetch.py en la completa; la lista está en universe.json (us_ampliado y
crypto_ampliado). Escribe hist/us/<T>.csv y hist/crypto/<T>.csv con el mismo formato y hist/ampliado_meta.json con el estado.

Fuentes: EE.UU., Yahoo Finance (gráfico diario, 10 años la primera vez y después incremental; OHLC ajustado por splits, sin ajustar por
dividendos) con stockanalysis de respaldo (6 meses); cripto, Binance spot. Los papeles del universo base no se tocan: los baja fetch.py.
"""
import argparse
import datetime as dt
import importlib.util
import json
import os
import time
import urllib.parse

AQUI = os.path.dirname(os.path.abspath(__file__))


def modulo(nombre):
    s = importlib.util.spec_from_file_location(nombre, os.path.join(AQUI, nombre + ".py"))
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


F = modulo("fetch")


def yahoo(sym, rango):
    """Barras diarias de la rueda regular. La barra de hoy entra sólo si la rueda ya terminó."""
    j = err = None
    for host in ("query1", "query2"):
        try:
            j = F.get_json("https://%s.finance.yahoo.com/v8/finance/chart/%s?range=%s&interval=1d&includePrePost=false" % (host, urllib.parse.quote(sym), rango), headers=F.UA_BROWSER, timeout=25)
            break
        except Exception as e:  # noqa: BLE001
            err = e
    if j is None:
        raise err
    r = ((j.get("chart") or {}).get("result") or [None])[0]
    if not r or not r.get("timestamp"):
        raise ValueError("sin filas")
    fin = (((r.get("meta") or {}).get("currentTradingPeriod") or {}).get("regular") or {}).get("end")
    q, out, hoy = r["indicators"]["quote"][0], [], F.et_today()
    cerro = fin is None or time.time() > fin + 300
    for i, t in enumerate(r["timestamp"]):
        d = dt.datetime.fromtimestamp(t, dt.timezone.utc).astimezone(F.ZoneInfo("America/New_York")).date().isoformat()
        o, h, l, c, v = (q[k][i] for k in ("open", "high", "low", "close", "volume"))
        if None in (o, h, l, c) or min(o, h, l, c) <= 0 or d > hoy or (d == hoy and not cerro):
            continue
        out.append({"date": d, "o": round(o, 4), "h": round(max(h, o, c), 4), "l": round(min(l, o, c), 4), "c": round(c, 4), "v": v or 0})
    ult = {x["date"]: x for x in out}
    if not ult:
        raise ValueError("sin filas")
    return [ult[d] for d in sorted(ult)]


def dividendos(sym):
    """Dividendos del último año de un ETF [{ex, monto}] (Yahoo). Son la base de las referencias con dividendos (CIOW_20261219_2)."""
    j = F.get_json("https://query1.finance.yahoo.com/v8/finance/chart/%s?range=1y&interval=1d&events=div" % sym, headers=F.UA_BROWSER, timeout=25)
    ev = ((j["chart"]["result"][0].get("events") or {}).get("dividends") or {}).values()
    ny = F.ZoneInfo("America/New_York")
    return sorted(({"ex": dt.datetime.fromtimestamp(e["date"], dt.timezone.utc).astimezone(ny).date().isoformat(), "monto": round(float(e["amount"]), 6)} for e in ev), key=lambda x: x["ex"])


def cambio_de_base(viejas, nuevas):
    """True si la historia guardada y la nueva no están en la misma base (split entre medio): hay que rehacerla entera."""
    a, b = {r["date"]: float(r["c"]) for r in viejas if r.get("c")}, {r["date"]: float(r["c"]) for r in nuevas}
    com = sorted(set(a) & set(b))[:-1]
    return bool(com) and sum(abs(a[d] / b[d] - 1) > 0.02 for d in com) > len(com) / 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--solo", default="", help="lista separada por comas (pruebas)")
    a = ap.parse_args()
    uni = json.load(open(os.path.join(AQUI, "universe.json")))
    base = set(uni["us_etfs"]) | set(uni["us_stocks"])
    solo = [x for x in a.solo.split(",") if x]
    lista = [s for s in (solo or uni.get("us_ampliado") or []) if s not in base]
    meta = F.rjson(a.out, "hist/ampliado_meta.json", {}) or {}
    ok, fallas, seguidas = 0, {}, 0
    for s in lista:
        f = "hist/us/%s.csv" % s
        viejas, rows, src = F.rcsv(a.out, f), None, "yahoo"
        corta = len(viejas) < 260
        if seguidas < 6:  # si Yahoo no contesta 6 veces seguidas, se deja de insistir en esta corrida
            try:
                rows = yahoo(s, "10y" if corta else "1mo")
                if not corta and cambio_de_base(viejas, rows):
                    viejas, rows = [], yahoo(s, "10y")
                seguidas = 0
            except Exception as e:  # noqa: BLE001
                seguidas += 1
                fallas[s] = repr(e)[:120]
        if not rows:
            try:
                rows, src = F.sa_hist(s, "stocks"), "stockanalysis"
                rows = F.recent_only(viejas, rows)
            except Exception as e:  # noqa: BLE001
                fallas[s] = (fallas.get(s, "") + " | sa " + repr(e))[:200]
        if rows:
            F.wcsv(a.out, f, F.merge_hist(viejas, rows, 2600), ["date", "o", "h", "l", "c", "v"])
            meta[s] = {"src": src, "ultima": rows[-1]["date"]}
            ok += 1
        time.sleep(0.12)
    for s in [] if solo else uni.get("crypto_ampliado") or []:
        f = "hist/crypto/%s.csv" % s
        viejas = F.rcsv(a.out, f)
        try:
            desde = (dt.date.fromisoformat(viejas[-1]["date"]) - dt.timedelta(days=330)).isoformat() if len(viejas) > 330 else "2017-08-17"
            rows = F.binance_daily(s + "USDT", desde)
            F.wcsv(a.out, f, F.merge_hist(viejas, rows, 4200), ["date", "o", "h", "l", "c", "v", "tb", "n"])
            meta[s] = {"src": "binance spot", "ultima": rows[-1]["date"]}
            ok += 1
        except Exception as e:  # noqa: BLE001
            fallas[s] = repr(e)[:160]
    # dividendos de los índices de referencia: los verificados a mano (universe.json) mandan sobre los de Yahoo
    div = F.rjson(a.out, "hist/us_dividends.json", {}) or {}
    for s in ("SPY", "QQQ"):
        m = {x["ex"]: x for x in div.get(s) or []}
        try:
            m.update({x["ex"]: {**x, "src": "yahoo"} for x in dividendos(s)})
        except Exception as e:  # noqa: BLE001
            fallas["div:" + s] = repr(e)[:120]
        m.update({x["ex"]: x for x in (uni.get("dividendos_verificados") or {}).get(s) or []})
        div[s] = [m[k] for k in sorted(m)]
    F.wjson(a.out, "hist/us_dividends.json", div)
    F.wjson(a.out, "hist/ampliado_meta.json", meta | {"_estado": {"asof": F.STAMP, "ok": ok, "fallas": fallas}})
    print(json.dumps({"ok": ok, "fallas": len(fallas), "detalle": dict(list(fallas.items())[:5])}, ensure_ascii=False))


if __name__ == "__main__":
    main()
