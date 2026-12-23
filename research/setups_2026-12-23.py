"""Tasas base de los setups del generador de candidatas (pipeline/candidatas.py).

Fijado el 2026-12-23 ANTES de correr:
- Setups, parámetros, mercados y criterio de "apta": los del encabezado de pipeline/candidatas.py (lista cerrada de 10).
- Simulación igual a la del motor con barra diaria: entrada a la apertura siguiente con slippage, stop antes que target el mismo día,
  trailing con el ATR de la señal, salida por tiempo al cierre, comisión, conversión y financiación (acciones 7,75% anual los largos).
- Una operación abierta por papel y setup. Mitades: hasta 2021 y desde 2022 (BYMA sólo tiene desde 2023: mitades por fecha mediana).
- Gemelos: 200 entradas al azar del mismo papel, mismo lado de la SMA200 (cualquiera en deriva y sectores), mismos niveles en ATR y
  misma salida. p = remuestreo por mes de la diferencia (una cola).
- Apta: n >= 30, R medio neto > 0 y ninguna mitad < -0,10 R.
- us_corta: los mismos papeles de us, con la media de 100 en lugar de la de 200 (es el filtro que usa el generador con historia corta).
- Son 10 setups en hasta 6 mercados: mirar una p suelta engaña. No son reglas registradas; si una se promueve a regla, las 10 cuentan
  como pruebas en trials.json.
Uso: python3 research/setups_2026-12-23.py --data <clon de la rama data>. Escribe research/setups_base.json.
"""
import argparse
import datetime as dt
import json
import os
import sys

import numpy as np
from numba import njit

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(AQUI, "..", "pipeline"))
import candidatas as K  # noqa: E402

POL = {"trailing_atr": 0, "target_full": 1, "time": 2}


@njit(cache=False)
def sim(o, h, l, c, dn, a, i, s, ks, kt, pol, hd, slip, lado, fin):
    """(R neto, tocó T1 antes que el stop: 1/0/-1, índice de salida) o R = nan si no terminó."""
    n = len(c)
    if i + 1 >= n or not a[i] > 0:
        return np.nan, -1, n
    A = a[i]
    st, tg = c[i] - s * ks * A, c[i] + s * kt * A
    st0 = st
    e = o[i + 1] * (1 + s * slip)
    if s * (e - st) <= 0:
        return np.nan, -1, i + 1  # abrió más allá del stop: no se opera
    risk = abs(e - st)
    hw, x, t1, vivo, j = e, np.nan, -1, True, i + 1
    fin_d = dn[i + 1] + hd
    while j < n:
        if vivo:
            sal = np.nan
            if j > i + 1 and s * (o[j] - st) <= 0:
                sal = o[j] * (1 - s * slip)
            elif j > i + 1 and pol == 1 and s * (o[j] - tg) >= 0:
                sal = o[j]
            elif (s > 0 and l[j] <= st) or (s < 0 and h[j] >= st):
                lv = min(o[j], st) if s > 0 else max(o[j], st)
                sal = lv * (1 - s * slip)
            elif j > i + 1 and pol == 1 and ((s > 0 and h[j] >= tg) or (s < 0 and l[j] <= tg)):
                sal = tg
            elif dn[j] >= fin_d:
                sal = c[j] * (1 - s * slip)
            if not np.isnan(sal):
                x, vivo, js = sal, False, j
            else:
                hw = max(hw, c[j]) if s > 0 else min(hw, c[j])
                if pol == 0:
                    tr = hw - s * 3 * A
                    st = max(st, tr) if s > 0 else min(st, tr)
        if t1 < 0:  # probabilidad de tocar T1 antes que el stop inicial, dentro del horizonte
            if (s > 0 and l[j] <= st0) or (s < 0 and h[j] >= st0):
                t1 = 0
            elif (s > 0 and h[j] >= tg) or (s < 0 and l[j] <= tg):
                t1 = 1
            elif dn[j] >= fin_d:
                t1 = 0
        if not vivo and t1 >= 0:
            break
        j += 1
    if vivo or t1 < 0:
        return np.nan, -1, n
    dias = dn[js] - dn[i + 1]
    pnl = s * (x - e) - (lado * e + lado * x) - fin * e * dias / 365.0
    return pnl / risk, t1, js


@njit(cache=False)
def todas(o, h, l, c, dn, a, idx, s, ks, kt, pol, hd, slip, lado, fin):
    R = np.empty(len(idx))
    for q in range(len(idx)):
        R[q] = sim(o, h, l, c, dn, a, idx[q], s, ks, kt, pol, hd, slip, lado, fin)[0]
    return R


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    a = ap.parse_args()
    raiz = os.path.join(AQUI, "..")
    E = K.modulo("engine", os.path.join(raiz, "engine.py"))
    p = E.Params(json.load(open(os.path.join(raiz, "params.json"))))
    uni = json.load(open(os.path.join(raiz, "pipeline", "universe.json")))
    man = json.load(open(os.path.join(a.data, "manifest.json")))
    U = K.universo(a.data, uni, man.get("us_provisional_bars"))
    fechas, rk = K.rank_sectores({k[:-3]: b for k, m, b in U if k[:-3] in K.SECTORES and k.endswith(".US")})
    rg = np.random.default_rng(23)
    ops = {}
    for k, m, b in [u for u in U if u[1] != "us_corta"] + [(k, "us_corta", b) for k, m, b in U if m == "us"]:
        I = K.indicadores(b)
        o, h, l, c = (np.array([x[z] for x in b]) for z in ("o", "h", "l", "c"))
        dn = np.array([dt.date.fromisoformat(x["d"]).toordinal() for x in b])
        at = np.array([x or np.nan for x in I["atr"]], float)
        s2 = np.array([x if x is not None else np.nan for x in I["s100" if m == "us_corta" else "s200"]], float)
        sec = m == "etf" and k[:-3] in K.SECTORES
        sen = {}
        for i in range(60, len(b) - 1):
            st = K.detectar(b, I, i, corto=m in ("us", "us_corta"), corta=(m == "us_corta"))
            if sec:
                st += K.entra_sector(fechas, rk, k[:-3], b[i]["d"])
            for x in st:
                sen.setdefault(x, []).append(i)
        for su, idx in sen.items():
            d, ks, kt, pol, hd = K.SETUPS[su]
            s = 1 if d == "long" else -1
            v = K.vehiculo(k, m, d) or {"asset_class": "cfd", "venue": "Exness", "margin_class": "stock", "ccy": "USD"}
            ac, ven = v["asset_class"], v["venue"]
            slip = p.slip(ac, False, ven)
            lado = p.comm(ac, ven, hd) + p.conv(v["ccy"], ac, ven)
            fin = p.financing_rate(ven, d, v.get("margin_class"), k) * 365.0 / 360.0 if ac == "cfd" and s > 0 else 0.0
            arg = (s, ks, kt, POL[pol], hd, slip, lado, fin)
            ult, mios = -1, []
            for i in idx:
                if i <= ult:
                    continue
                vp = K.atr_pctl(I, i) if su in ("ruptura_55", "salida_compresion") and m in ("us", "us_corta", "etf") else None
                if vp is not None and vp > K.VOL_MAX:
                    continue  # frenadas por volatilidad: no son candidatas aptas
                r, t1, j = sim(o, h, l, c, dn, at, i, *arg)
                ult = j
                if not np.isnan(r):
                    mios.append((b[i]["d"], i, r, t1))
            if not mios:
                continue
            lib = su.startswith("deriva") or su.endswith("sector")
            ok = np.where(~np.isnan(at) & (np.ones(len(c), bool) if lib else ((c > s2) if s > 0 else (c < s2))))[0]
            ok = ok[ok >= 60]
            W = todas(o, h, l, c, dn, at, ok, *arg)
            W = W[~np.isnan(W)]
            for f, i, r, t1 in mios:
                ops.setdefault("%s|%s" % (su, m), []).append((f, k, r, t1, float(rg.choice(W, 200).mean())))
    out = {}
    print("%-30s %5s %7s %7s %7s %7s %8s %6s %s" % ("setup|mercado", "n", "prob_t1", "R", "R 1a", "R 2a", "gemelos", "p", "apta"))
    for key in sorted(ops):
        q = ops[key]
        r, tw = np.array([x[2] for x in q]), np.array([x[4] for x in q])
        f = np.array([x[0] for x in q])
        corte = "2022-01-01" if key.split("|")[1] in ("us", "us_corta", "etf", "cripto") else str(np.sort(f)[len(f) // 2])
        r1, r2 = r[f < corte], r[f >= corte]
        mes = np.array([x[:7] for x in f])
        um = {z: k2 for k2, z in enumerate(np.unique(mes))}
        g = np.zeros((len(um), 2))
        for z, dif in zip(mes, r - tw):
            g[um[z]] += (dif, 1)
        bs = [(lambda w: w[0] / w[1])(g[rg.integers(0, len(g), len(g))].sum(0)) for _ in range(2000)]
        apta = bool(len(r) >= 30 and r.mean() > 0 and min(r1.mean() if len(r1) else 9, r2.mean() if len(r2) else 9) >= -0.10)
        out[key] = {"n": len(r), "prob_t1": round(float(np.mean([x[3] for x in q])), 3), "r_medio": round(float(r.mean()), 3),
                    "r_mitad1": round(float(r1.mean()), 3) if len(r1) else None, "r_mitad2": round(float(r2.mean()), 3) if len(r2) else None,
                    "r_gemelos": round(float(tw.mean()), 3), "p": round(float(np.mean(np.array(bs) <= 0)), 3), "desvio_r": round(float(r.std(ddof=1)), 2) if len(r) > 1 else None, "apta": apta}
        z = out[key]
        print("%-30s %5d %7.2f %+7.3f %+7.3f %+7.3f %+8.3f %6.3f %s" % (key, z["n"], z["prob_t1"], z["r_medio"], z["r_mitad1"] or 0, z["r_mitad2"] or 0, z["r_gemelos"], z["p"], apta))
    json.dump({"generado": str(dt.date.today()), "script": "research/setups_2026-12-23.py", "datos_al": man.get("last_full"), "papeles": len(U),
               "nota": "R neto de costos por operación. r_gemelos = promedio de 200 entradas al azar del mismo papel. Una p baja entre 30 combinaciones puede ser suerte.",
               "tasas": out}, open(os.path.join(AQUI, "setups_base.json"), "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
