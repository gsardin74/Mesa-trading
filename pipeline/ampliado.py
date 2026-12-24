"""Universo ampliado (sin IA): historia diaria de más acciones de EE.UU. y más criptos, para que el generador de candidatas y los
analistas tengan de dónde sacar ideas. Corre antes de fetch.py en la completa; la lista está en universe.json (us_ampliado y
crypto_ampliado). Escribe hist/us/<T>.csv y hist/crypto/<T>.csv con el mismo formato y hist/ampliado_meta.json con el estado.

Fuentes: EE.UU., stockanalysis (la misma del respaldo de fetch.py: 6 meses por pedido, que se acumulan corrida a corrida; con menos de
200 ruedas el generador usa la media de 100, ver candidatas.py); cripto, Binance spot. Yahoo queda afuera: frena las descargas
automáticas (429). Para tener 10 años de cada papel haría falta una API con clave gratuita (p. ej. Tiingo), que tiene que crear Gastón.
Los papeles del universo base no se tocan: los baja fetch.py. También escribe hist/us_dividends.json (dividendos de SPY y QQQ para las
referencias): los verificados a mano en universe.json y los que fetch.py detecta cuando el ETF corta (manifest.chg_mismatch).
"""
import argparse
import datetime as dt
import importlib.util
import json
import os
import time

AQUI = os.path.dirname(os.path.abspath(__file__))


def modulo(nombre):
    s = importlib.util.spec_from_file_location(nombre, os.path.join(AQUI, nombre + ".py"))
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


F = modulo("fetch")


def cambio_de_base(viejas, nuevas):
    """True si la historia guardada y la nueva no están en la misma base (split entre medio): se descarta la vieja."""
    a, b = {r["date"]: float(r["c"]) for r in viejas if r.get("c")}, {r["date"]: float(r["c"]) for r in nuevas}
    com = sorted(set(a) & set(b))[:-1]
    return bool(com) and sum(abs(a[d] / b[d] - 1) > 0.02 for d in com) > len(com) / 2


def dividendos(verificados, previos, desvios):
    """Une los dividendos conocidos por fecha de corte. Manda el verificado a mano; después el detectado por la diferencia de variación."""
    out = {}
    for s in ("SPY", "QQQ"):
        m = {x["ex"]: x for x in (previos or {}).get(s) or []}
        for d in desvios or []:
            dif = d.get("diferencia_usd") or 0
            if d.get("symbol") == s and 0 < dif < 0.015 * (d.get("cierre_previo") or 0) and "se publica la de los cierres" in (d.get("nota") or ""):
                m.setdefault(d["date"], {"ex": d["date"], "monto": dif, "src": "deducido de la variación del proveedor (aproximado)"})
        m.update({x["ex"]: x for x in (verificados or {}).get(s) or []})
        out[s] = [m[k] for k in sorted(m)]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    uni = json.load(open(os.path.join(AQUI, "universe.json")))
    base = set(uni["us_etfs"]) | set(uni["us_stocks"])
    meta = F.rjson(a.out, "hist/ampliado_meta.json", {}) or {}
    ok, fallas, seguidas = 0, {}, 0
    # con la rueda recién cerrada entra también la barra de hoy, marcada como provisoria igual que las del universo base: marca el NAV y
    # avisa de las órdenes pendientes, sin fills ni salidas; la completa siguiente la confirma (BO_20261223_1)
    cerrada, prov = None, []
    try:
        q = F.sa_quote("SPY", "etf")
        cerrada = q.get("session_date") if q.get("session_closed") and q.get("session_date") == F.et_today() else None
    except Exception as e:  # noqa: BLE001
        print("sin estado de la rueda:", repr(e)[:120])
    for s in [x for x in uni.get("us_ampliado") or [] if x not in base]:
        if seguidas >= 5:
            fallas[s] = "omitida: la fuente no responde"
            continue
        f = "hist/us/%s.csv" % s
        viejas = F.rcsv(a.out, f)
        try:
            rows = F.sa_hist(s, "stocks", cerrada)
            seguidas = 0
        except Exception as e:  # noqa: BLE001
            seguidas += 1
            fallas[s] = repr(e)[:120]
            rows = None
        if rows:
            if cambio_de_base(viejas, rows):
                viejas = []
            F.wcsv(a.out, f, F.merge_hist(viejas, rows, 2600), ["date", "o", "h", "l", "c", "v"])
            meta[s] = {"src": "stockanalysis.com", "ultima": rows[-1]["date"]}
            ok += 1
            if cerrada and rows[-1]["date"] == cerrada:
                prov.append(s)
        time.sleep(0.4)
    for s in uni.get("crypto_ampliado") or []:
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
    F.wjson(a.out, "hist/us_dividends.json", dividendos(uni.get("dividendos_verificados"), F.rjson(a.out, "hist/us_dividends.json", {}), (F.rjson(a.out, "manifest.json", {}) or {}).get("chg_mismatch")))
    F.wjson(a.out, "hist/ampliado_meta.json", meta | {"_estado": {"asof": F.STAMP, "ok": ok, "fallas": fallas, "provisorias": {"date": cerrada, "symbols": prov} if prov else None}})
    print(json.dumps({"ok": ok, "fallas": len(fallas), "detalle": dict(list(fallas.items())[:5])}, ensure_ascii=False))


if __name__ == "__main__":
    main()
