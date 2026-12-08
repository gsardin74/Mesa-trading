# Uso: python3 research/variantes_2026-12-08.py <carpeta de la rama data> <raíz del repo>
"""Variantes técnicas de las reglas registradas (prueba del 2026-12-08).

Lista cerrada y parámetros fijados ANTES de correr (no se agregan variantes ni se ajustan parámetros después de
ver resultados). Mismo simulador y costos que pipeline/strategies.py: señal al cierre, ejecución en la apertura
siguiente, costos de params.json, cash remunerado.

Variantes:
  lrs_band15   núcleo con banda de histéresis: entra si cierre > SMA200 x 1,015 y sale si cierre < SMA200 x 0,985.
  lrs_2c       núcleo con confirmación: entra con 2 cierres seguidos sobre la SMA200 y sale con 2 seguidos debajo.
  crypto_vt40  tendencia cripto con tamaño por volatilidad: peso = 0,5 x min(1; 40% / vol anual de 30 días).
  crypto_flow  tendencia cripto con filtro de flujo: además de la tendencia, proporción de compras agresivas de
               20 días >= la de 120 días (taker buy / volumen de Binance).

Criterio de decisión (fijado antes):
  - Se registra como v2 en paralelo (paper, sin reemplazar a la v1) si el Sharpe supera al de la v1 en el período
    completo y en las dos mitades (hasta 2021 y desde 2022), la caída máxima no empeora más de 3 puntos y el
    bootstrap pareado de la diferencia de Sharpe da p < 0,20 (p < 0,10 para crypto_flow, que tiene menos respaldo
    previo).
  - Si no, se descarta y cuenta como prueba para el Deflated Sharpe.
"""
import importlib.util
import json
import math
import random
import statistics as stt
import sys

DATA, REPO = sys.argv[1], sys.argv[2]
sys.argv = ["x", "--data", DATA, "--engine", REPO + "/engine.py", "--params", REPO + "/params.json", "--config", REPO + "/pipeline/strategies.json"]
spec = importlib.util.spec_from_file_location("S", REPO + "/pipeline/strategies.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
SPLIT = "2022-01-01"


def closes(st, sym, day):
    return [b["c"] for d, b in sorted(st["px"][sym].items()) if d <= day]


def w_lrs_band(st, day, b=0.015):
    on = st.setdefault("on", {})
    w = {}
    for sym in st["assets"]:
        c = closes(st, sym, day)
        if len(c) < 200:
            continue
        m = S.sma(c, 200)
        if on.get(sym):
            on[sym] = c[-1] >= m * (1 - b)
        else:
            on[sym] = c[-1] > m * (1 + b)
        if on[sym]:
            w[sym] = 0.75
    return w


def w_lrs_2c(st, day):
    on = st.setdefault("on", {})
    w = {}
    for sym in st["assets"]:
        c = closes(st, sym, day)
        if len(c) < 201:
            continue
        a1, a0 = c[-1] > S.sma(c, 200), c[-2] > S.sma(c[:-1], 200)
        if a1 and a0:
            on[sym] = True
        elif not a1 and not a0:
            on[sym] = False
        if on.get(sym):
            w[sym] = 0.75
    return w


def w_crypto_vt(st, day, target=0.40):
    w = {}
    for sym in st["assets"]:
        c = closes(st, sym, day)
        if len(c) >= 200 and c[-1] > S.sma(c, 50) > S.sma(c, 200):
            r = [math.log(c[i] / c[i - 1]) for i in range(len(c) - 30, len(c))]
            vol = stt.stdev(r) * math.sqrt(365)
            w[sym] = 0.5 * min(1.0, target / vol) if vol > 0 else 0.5
    return w


def w_crypto_flow(st, day):
    w = {}
    for sym in st["assets"]:
        c = closes(st, sym, day)
        if not (len(c) >= 200 and c[-1] > S.sma(c, 50) > S.sma(c, 200)):
            continue
        fl = [x for x in st["flow"][sym] if x[0] <= day]
        if len(fl) < 120:
            continue

        def tbr(n):
            v = sum(x[1] for x in fl[-n:])
            return sum(x[2] for x in fl[-n:]) / v if v else 0.5
        if tbr(20) >= tbr(120):
            w[sym] = 0.5
    return w


def rets(nav):
    return [(nav[i][0], nav[i][1] / nav[i - 1][1] - 1) for i in range(1, len(nav))]


def sub(nav, a=None, b=None):
    return [x for x in nav if (a is None or x[0] >= a) and (b is None or x[0] < b)]


def m_short(nav, trades=()):
    m = S.metrics(nav, list(trades))
    return {k: m.get(k) for k in ("from", "to", "cagr_pct", "vol_pct", "sharpe", "maxdd_pct", "trades_per_year", "costs_usd")}


def sharpe_ann(r, per):
    sd = stt.stdev(r)
    return (stt.mean(r) * per - S.CASH_RATE) / (sd * math.sqrt(per)) if sd > 0 else 0.0


def boot_diff(nav_v, nav_b, per, n=2000, block=20, seed=7):
    """Bootstrap por bloques de la diferencia de Sharpe (variante - v1) sobre los mismos días. p = P(dif <= 0)."""
    rv, rb = dict(rets(nav_v)), dict(rets(nav_b))
    days = sorted(set(rv) & set(rb))
    a, b = [rv[d] for d in days], [rb[d] for d in days]
    obs = sharpe_ann(a, per) - sharpe_ann(b, per)
    rnd = random.Random(seed)
    T, k, le = len(days), math.ceil(len(days) / block), 0
    for _ in range(n):
        idx = []
        for _ in range(k):
            s = rnd.randrange(0, T - block)
            idx.extend(range(s, s + block))
        idx = idx[:T]
        d = sharpe_ann([a[i] for i in idx], per) - sharpe_ann([b[i] for i in idx], per)
        le += d <= 0
    return round(obs, 3), round(le / n, 3)


def dsr(nav, per, n_trials, sr_var_ann):
    """Deflated Sharpe Ratio (Bailey y López de Prado 2014). Sharpe en unidades por período."""
    r = [x for _, x in rets(nav)]
    T = len(r)
    sr = (stt.mean(r) - S.CASH_RATE / per) / stt.stdev(r)
    mu = stt.mean(r)
    sd = stt.pstdev(r)
    g3 = sum((x - mu) ** 3 for x in r) / T / sd ** 3
    g4 = sum((x - mu) ** 4 for x in r) / T / sd ** 4
    nd = __import__("statistics").NormalDist()
    em = 0.5772156649
    v = sr_var_ann / per
    sr0 = math.sqrt(v) * ((1 - em) * nd.inv_cdf(1 - 1 / n_trials) + em * nd.inv_cdf(1 - 1 / (n_trials * math.e)))
    z = (sr - sr0) * math.sqrt(T - 1) / math.sqrt(1 - g3 * sr + (g4 - 1) / 4 * sr ** 2)
    return round(nd.cdf(z), 3)


def run(cid, fn, base, extra=None):
    sid_b, (fn_b, overrides, kind) = base, S.RULES[base]
    cfg = next(c for c in S.CFG["strategies"] if c["id"] == base)
    px = {s: S.load_asset(s, overrides.get(s, kind)) for s in cfg["assets"]}
    bench = S.load_asset("SPY", "us")
    cal = sorted(bench if kind == "us" else px[cfg["assets"][0]])
    st = {"assets": cfg["assets"], "px": px, "freq": cfg["freq"], "bench": bench}
    if extra:
        st.update(extra)
    S.RULES[cid] = (fn, overrides, kind)
    S.COST_KEY[cid] = S.COST_KEY[base]
    nav, tr, _, _ = S.simulate(cid, dict(st), cal)
    navb, trb, _, _ = S.simulate(sid_b, dict(st), cal)
    per = 252 if kind == "us" else 365
    return nav, tr, navb, trb, per


def flows():
    out = {}
    for sym in ("BTC", "ETH"):
        rows = S.rcsv("hist/crypto/%s.csv" % sym)
        out[sym] = [(r["date"], float(r["v"]), float(r["tb"])) for r in rows if r.get("v") and r.get("tb")]
    return out


if __name__ == "__main__":
    VARS = [("lrs_band15", w_lrs_band, "lrs_v1", None, 0.20), ("lrs_2c", w_lrs_2c, "lrs_v1", None, 0.20),
            ("crypto_vt40", w_crypto_vt, "crypto_trend_v1", None, 0.20), ("crypto_flow", w_crypto_flow, "crypto_trend_v1", {"flow": flows()}, 0.10)]
    # varianza de Sharpe entre pruebas: Sharpe anual de las 6 reglas registradas y de las 4 variantes
    reg_sr = [0.69, 0.33, 0.63, 0.02, 0.95, -0.10]
    res, all_sr = {}, list(reg_sr)
    raw = {}
    for cid, fn, base, extra, pmax in VARS:
        nav, tr, navb, trb, per = run(cid, fn, base, extra)
        raw[cid] = (nav, tr, navb, trb, per, base, pmax)
        all_sr.append(S.metrics(nav, tr).get("sharpe") or 0)
    sr_var = stt.variance(all_sr)
    N = 6 + 5 + 4  # registradas + candidatas descartadas el 7-dic + estas variantes
    for cid, (nav, tr, navb, trb, per, base, pmax) in raw.items():
        full, fullb = m_short(nav, tr), m_short(navb, trb)
        is_v, is_b = m_short(sub(nav, b=SPLIT)), m_short(sub(navb, b=SPLIT))
        os_v, os_b = m_short(sub(nav, a=SPLIT)), m_short(sub(navb, a=SPLIT))
        diff, p = boot_diff(nav, navb, per)
        ok = (full["sharpe"] > fullb["sharpe"] and is_v["sharpe"] > is_b["sharpe"] and os_v["sharpe"] > os_b["sharpe"]
              and full["maxdd_pct"] >= fullb["maxdd_pct"] - 3 and p < pmax)
        res[cid] = {"base": base, "full": full, "full_v1": fullb, "hasta_2021": [is_v, is_b], "desde_2022": [os_v, os_b],
                    "sharpe_diff": diff, "p_boot": p, "dsr": dsr(nav, per, N, sr_var), "dsr_v1": dsr(navb, per, N, sr_var), "registrar_v2": ok}
    print(json.dumps({"n_trials": N, "sr_var_ann": round(sr_var, 4), "res": res}, ensure_ascii=False, indent=1))
