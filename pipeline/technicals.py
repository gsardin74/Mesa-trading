"""Capa técnica diaria de la mesa (sin IA): indicadores, VWAP anclado, perfil de volumen, estructura de precio,
fuerza relativa y flujo de órdenes, para cada instrumento con historia en la capa de datos.

Es descriptiva: no genera órdenes. Los agentes la usan para niveles, timing y confirmación de tesis; una señal técnica
sólo se opera sola si es una estrategia pre-registrada y testeada (charter, sección 14).

Limitaciones: barras diarias. El VWAP es anclado (desde un evento) con el precio típico (máx + mín + cierre) / 3, no el
VWAP intradiario; el perfil de volumen reparte el volumen de cada día en su rango; el flujo de órdenes real (agresor
comprador/vendedor) existe sólo para cripto (Binance); para BYMA se publica el desequilibrio de puntas del último snapshot.
"""
import csv
import datetime as dt
import json
import math
import os


def _f(x):
    try:
        return float(x) if x not in (None, "") else None
    except (TypeError, ValueError):
        return None


def load(path):
    out = []
    try:
        with open(path) as fh:
            for r in csv.DictReader(fh):
                c = _f(r.get("c"))
                if c is None or c <= 0:
                    continue
                h, l, o = _f(r.get("h")) or c, _f(r.get("l")) or c, _f(r.get("o")) or c
                out.append({"d": r["date"], "o": o, "h": max(h, c, o), "l": min(l, c, o), "c": c, "v": _f(r.get("v")) or 0.0, "tb": _f(r.get("tb"))})
    except FileNotFoundError:
        pass
    out.sort(key=lambda b: b["d"])
    # quita ticks erróneos: salto > 30% que se revierte al día siguiente
    clean = []
    for i, b in enumerate(out):
        if 0 < i < len(out) - 1:
            a, n = out[i - 1]["c"], out[i + 1]["c"]
            if abs(b["c"] / a - 1) > 0.3 and abs(n / b["c"] - 1) > 0.25 and (b["c"] / a - 1) * (n / b["c"] - 1) < 0:
                continue
        clean.append(b)
    return clean


def sma(x, n):
    return sum(x[-n:]) / n if len(x) >= n else None


def ema_series(x, n):
    if len(x) < n:
        return []
    k, e = 2 / (n + 1), sum(x[:n]) / n
    out = [None] * (n - 1) + [e]
    for v in x[n:]:
        e = v * k + e * (1 - k)
        out.append(e)
    return out


def rsi(c, n):
    if len(c) <= n:
        return None
    g = l = 0.0
    for i in range(1, n + 1):
        d = c[i] - c[i - 1]
        g, l = g + max(d, 0), l + max(-d, 0)
    g, l = g / n, l / n
    for i in range(n + 1, len(c)):
        d = c[i] - c[i - 1]
        g, l = (g * (n - 1) + max(d, 0)) / n, (l * (n - 1) + max(-d, 0)) / n
    return 100.0 if l == 0 else 100 - 100 / (1 + g / l)


def wilder(x, n):
    if len(x) < n:
        return []
    a = sum(x[:n]) / n
    out = [None] * (n - 1) + [a]
    for v in x[n:]:
        a = (a * (n - 1) + v) / n
        out.append(a)
    return out


def true_range(b):
    return [b[0]["h"] - b[0]["l"]] + [max(b[i]["h"], b[i - 1]["c"]) - min(b[i]["l"], b[i - 1]["c"]) for i in range(1, len(b))]


def adx(b, n=14):
    if len(b) < 2 * n + 1:
        return None, None, None
    pdm, ndm = [0.0], [0.0]
    for i in range(1, len(b)):
        up, dn = b[i]["h"] - b[i - 1]["h"], b[i - 1]["l"] - b[i]["l"]
        pdm.append(up if up > dn and up > 0 else 0.0)
        ndm.append(dn if dn > up and dn > 0 else 0.0)
    tr = wilder(true_range(b), n)
    p, m = wilder(pdm, n), wilder(ndm, n)
    dx = []
    for i in range(len(b)):
        if tr[i] and p[i] is not None and m[i] is not None:
            pdi, ndi = 100 * p[i] / tr[i], 100 * m[i] / tr[i]
            dx.append((abs(pdi - ndi) / (pdi + ndi) * 100 if pdi + ndi else 0.0, pdi, ndi))
    if len(dx) < n:
        return None, None, None
    ax = sum(d[0] for d in dx[:n]) / n
    for d in dx[n:]:
        ax = (ax * (n - 1) + d[0]) / n
    return ax, dx[-1][1], dx[-1][2]


def pivots(b, k=3):
    hi, lo = [], []
    for i in range(k, len(b) - k):
        win = b[i - k:i + k + 1]
        if b[i]["h"] == max(x["h"] for x in win):
            hi.append((b[i]["d"], b[i]["h"], i))
        if b[i]["l"] == min(x["l"] for x in win):
            lo.append((b[i]["d"], b[i]["l"], i))
    return hi, lo


def avwap(b, i0):
    num = den = 0.0
    for x in b[i0:]:
        if x["v"] > 0:
            tp = (x["h"] + x["l"] + x["c"]) / 3
            num, den = num + tp * x["v"], den + x["v"]
    return num / den if den else None


def volume_profile(b, n=60, bins=40):
    w = [x for x in b[-n:] if x["v"] > 0]
    if len(w) < 20:
        return None
    lo, hi = min(x["l"] for x in w), max(x["h"] for x in w)
    if hi <= lo:
        return None
    step = (hi - lo) / bins
    vol = [0.0] * bins
    for x in w:
        a, z = int((x["l"] - lo) / step), int((x["h"] - lo) / step)
        a, z = max(0, min(bins - 1, a)), max(0, min(bins - 1, z))
        share = x["v"] / (z - a + 1)
        for k in range(a, z + 1):
            vol[k] += share
    poc = max(range(bins), key=lambda k: vol[k])
    tot, acc, lo_k, hi_k = sum(vol), vol[poc], poc, poc
    while acc < 0.7 * tot and (lo_k > 0 or hi_k < bins - 1):
        nxt_lo = vol[lo_k - 1] if lo_k > 0 else -1
        nxt_hi = vol[hi_k + 1] if hi_k < bins - 1 else -1
        if nxt_hi >= nxt_lo:
            hi_k += 1
            acc += vol[hi_k]
        else:
            lo_k -= 1
            acc += vol[lo_k]
    mid = lambda k: lo + (k + 0.5) * step
    return {"poc": mid(poc), "val": lo + lo_k * step, "vah": lo + (hi_k + 1) * step, "days": len(w)}


def levels(b, atr_v, hi_p, lo_p, n=250):
    """Soportes y resistencias: pivotes del último año agrupados a media ATR, con cantidad de toques."""
    if not atr_v:
        return None, None
    cut = b[-n]["d"] if len(b) > n else b[0]["d"]
    pts = sorted([p[1] for p in hi_p + lo_p if p[0] >= cut])
    clusters = []
    for p in pts:
        if clusters and p - clusters[-1][-1] <= 0.5 * atr_v:
            clusters[-1].append(p)
        else:
            clusters.append([p])
    lv = [(sum(c) / len(c), len(c)) for c in clusters]
    c = b[-1]["c"]
    sup = [x for x in lv if x[0] < c]
    res = [x for x in lv if x[0] > c]
    s = max(sup, key=lambda x: x[0]) if sup else None
    r = min(res, key=lambda x: x[0]) if res else None
    return s, r


def pct_rank(x, v):
    x = [a for a in x if a is not None]
    return sum(1 for a in x if a <= v) / len(x) if x and v is not None else None


def r(x, n=4):
    return None if x is None else round(x, n)


def analyze(b, bench=None):
    if len(b) < 60:
        return None
    c = [x["c"] for x in b]
    last = b[-1]
    o = {"date": last["d"], "close": r(last["c"], 6), "bars": len(b)}
    e20, e50, e200 = ema_series(c, 20), ema_series(c, 50), ema_series(c, 200)
    o["ema20"], o["ema50"], o["ema200"] = r(e20[-1] if e20 else None, 6), r(e50[-1] if e50 else None, 6), r(e200[-1] if e200 else None, 6)
    o["sma200"] = r(sma(c, 200), 6)
    slope50 = (e50[-1] / e50[-21] - 1) if len(e50) > 21 and e50[-21] else None
    o["ema50_slope_20d_pct"] = r(slope50 * 100 if slope50 is not None else None, 2)
    for k, e in (("vs_ema20_pct", o["ema20"]), ("vs_ema50_pct", o["ema50"]), ("vs_ema200_pct", o["ema200"])):
        o[k] = r((last["c"] / e - 1) * 100, 2) if e else None
    ts = 0
    if o["ema50"]:
        ts += 1 if last["c"] > o["ema50"] else -1
    if o["ema50"] and o["ema200"]:
        ts += 1 if o["ema50"] > o["ema200"] else -1
    if slope50 is not None:
        ts += 1 if slope50 > 0 else -1
    o["trend_score"] = ts  # -3 (bajista pleno) a +3 (alcista pleno)
    # momentum
    o["rsi14"], o["rsi2"] = r(rsi(c, 14), 1), r(rsi(c, 2), 1)
    m12 = ema_series(c, 12)
    m26 = ema_series(c, 26)
    if m26:
        macd = [a - z for a, z in zip(m12[-len(m26):], m26) if a is not None and z is not None]
        sig = ema_series(macd, 9)
        if sig:
            o["macd"], o["macd_signal"], o["macd_hist"] = r(macd[-1], 6), r(sig[-1], 6), r(macd[-1] - sig[-1], 6)
    for k, n in (("ret_1m_pct", 21), ("ret_3m_pct", 63), ("ret_6m_pct", 126), ("ret_12m_pct", 252)):
        o[k] = r((c[-1] / c[-1 - n] - 1) * 100, 2) if len(c) > n else None
    o["mom_12_1_pct"] = r((c[-22] / c[-253] - 1) * 100, 2) if len(c) > 253 else None
    w52 = b[-252:]
    hi52, lo52 = max(x["h"] for x in w52), min(x["l"] for x in w52)
    o["high_52w"], o["low_52w"] = r(hi52, 6), r(lo52, 6)
    o["from_high_52w_pct"], o["from_low_52w_pct"] = r((last["c"] / hi52 - 1) * 100, 2), r((last["c"] / lo52 - 1) * 100, 2)
    # volatilidad
    tr = true_range(b)
    atr_s = wilder(tr, 14)
    atr_v = atr_s[-1] if atr_s else None
    o["atr14"], o["atr14_pct"] = r(atr_v, 6), r(atr_v / last["c"] * 100 if atr_v else None, 2)
    vr = [a / x["c"] for a, x in zip(atr_s[-252:], b[-252:]) if a and x["c"]] if atr_s else []
    # percentil de ATR(14)/cierre en un año (mínimo 100 ruedas): freno a las rupturas alcistas de EE.UU. (CLAUDE_20261223_1)
    o["atr_pctl_1y"] = r(pct_rank(vr, vr[-1]), 3) if len(vr) >= 100 else None
    ax, pdi, ndi = adx(b)
    o["adx14"], o["di_plus"], o["di_minus"] = r(ax, 1), r(pdi, 1), r(ndi, 1)
    rets = [c[i] / c[i - 1] - 1 for i in range(1, len(c))]
    for k, n in (("vol20_pct", 20), ("vol60_pct", 60)):
        w = rets[-n:]
        if len(w) == n:
            mu = sum(w) / n
            o[k] = r(math.sqrt(sum((x - mu) ** 2 for x in w) / (n - 1)) * math.sqrt(252) * 100, 1)
    if len(c) >= 20:
        m, sd = sma(c, 20), math.sqrt(sum((x - sma(c, 20)) ** 2 for x in c[-20:]) / 20)
        up, dn = m + 2 * sd, m - 2 * sd
        o["bb_pctb"] = r((last["c"] - dn) / (up - dn) if up > dn else None, 3)
        widths = []
        for i in range(max(20, len(c) - 252), len(c) + 1):
            w = c[i - 20:i]
            mm = sum(w) / 20
            s2 = math.sqrt(sum((x - mm) ** 2 for x in w) / 20)
            widths.append(4 * s2 / mm if mm else None)
        o["bb_width_pctile_1y"] = r(pct_rank(widths, widths[-1]), 3)
        if atr_v and e20:
            o["squeeze"] = bool(up < e20[-1] + 1.5 * atr_v and dn > e20[-1] - 1.5 * atr_v)  # Bollinger dentro de Keltner
    for n in (20, 55):
        if len(b) > n:
            ph, pl = max(x["h"] for x in b[-n - 1:-1]), min(x["l"] for x in b[-n - 1:-1])
            o["donchian%d_high" % n], o["donchian%d_low" % n] = r(ph, 6), r(pl, 6)
            o["breakout%d" % n] = "alcista" if last["c"] > ph else "bajista" if last["c"] < pl else None
    # volumen, VWAP anclado y perfil
    vols = [x["v"] for x in b]
    if sum(vols[-20:]) > 0:
        av = sum(vols[-21:-1]) / 20
        o["rel_volume"] = r(last["v"] / av if av else None, 2)
        hi_i = max(range(len(b) - len(w52), len(b)), key=lambda i: b[i]["h"])
        lo_i = min(range(len(b) - len(w52), len(b)), key=lambda i: b[i]["l"])
        ytd = next((i for i, x in enumerate(b) if x["d"][:4] == last["d"][:4]), None)
        hp, lp = pivots(b)
        anchors = {"52w_high": hi_i, "52w_low": lo_i, "ytd": ytd, "last_swing_low": lp[-1][2] if lp else None, "last_swing_high": hp[-1][2] if hp else None}
        av_out = {}
        for k, i0 in anchors.items():
            if i0 is not None:
                v = avwap(b, i0)
                if v:
                    av_out[k] = {"from": b[i0]["d"], "vwap": r(v, 6), "vs_pct": r((last["c"] / v - 1) * 100, 2)}
        o["avwap"] = av_out
        vp = volume_profile(b)
        if vp:
            o["vprofile_60d"] = {"poc": r(vp["poc"], 6), "val": r(vp["val"], 6), "vah": r(vp["vah"], 6),
                                 "pos": "sobre el área de valor" if last["c"] > vp["vah"] else "bajo el área de valor" if last["c"] < vp["val"] else "dentro del área de valor"}
        obv, run = [0.0], 0.0
        for i in range(1, len(b)):
            run += vols[i] if c[i] > c[i - 1] else -vols[i] if c[i] < c[i - 1] else 0
            obv.append(run)
        o["obv_slope_20d"] = "sube" if obv[-1] > obv[-21] else "baja" if obv[-1] < obv[-21] else "plano"
    else:
        hp, lp = pivots(b)
    # estructura de precio
    o["swing_highs"] = [[d, r(p, 6)] for d, p, _ in hp[-3:]]
    o["swing_lows"] = [[d, r(p, 6)] for d, p, _ in lp[-3:]]
    if len(hp) >= 2 and len(lp) >= 2:
        hh, hl = hp[-1][1] > hp[-2][1], lp[-1][1] > lp[-2][1]
        o["structure"] = "alcista (máximos y mínimos más altos)" if hh and hl else "bajista (máximos y mínimos más bajos)" if not hh and not hl else "mixta"
    s, rr = levels(b, atr_v, hp, lp)
    o["support"] = {"level": r(s[0], 6), "touches": s[1], "dist_atr": r((last["c"] - s[0]) / atr_v, 2)} if s and atr_v else None
    o["resistance"] = {"level": r(rr[0], 6), "touches": rr[1], "dist_atr": r((rr[0] - last["c"]) / atr_v, 2)} if rr and atr_v else None
    prev = b[-2]
    o["inside_bar"] = bool(last["h"] <= prev["h"] and last["l"] >= prev["l"])
    rng = [x["h"] - x["l"] for x in b[-7:]]
    o["nr7"] = bool(len(rng) == 7 and rng[-1] == min(rng))
    o["gap_pct"] = r((last["o"] / prev["c"] - 1) * 100, 2)
    # semanal
    wk, lastk = [], None
    for x in b:
        k = dt.date.fromisoformat(x["d"]).isocalendar()[:2]
        if wk and k == lastk:
            wk[-1] = x["c"]
        else:
            wk.append(x["c"])
        lastk = k
    s40 = sma(wk, 40)
    o["weekly_trend"] = None if s40 is None else ("alcista" if wk[-1] > s40 else "bajista")
    # fuerza relativa
    if bench:
        bm = {x["d"]: x["c"] for x in bench}
        for k, n in (("rs_3m_pct", 63), ("rs_6m_pct", 126)):
            if len(b) > n and b[-1 - n]["d"] in bm and last["d"] in bm:
                o[k] = r(((last["c"] / b[-1 - n]["c"]) / (bm[last["d"]] / bm[b[-1 - n]["d"]]) - 1) * 100, 2)
    # flujo de órdenes (cripto): agresor comprador vs vendedor
    if last.get("tb") is not None and last["v"]:
        delta = [(2 * x["tb"] - x["v"]) for x in b[-60:] if x.get("tb") is not None]
        o["orderflow"] = {"taker_buy_ratio_1d": r(last["tb"] / last["v"], 3),
                          "taker_buy_ratio_7d": r(sum(x["tb"] for x in b[-7:]) / sum(x["v"] for x in b[-7:]), 3),
                          "cvd_20d": r(sum(delta[-20:]), 2), "cvd_60d": r(sum(delta), 2)}
        p20 = c[-1] / c[-21] - 1 if len(c) > 21 else 0
        cvd20 = sum(delta[-20:])
        o["orderflow"]["divergence"] = ("precio sube con venta agresiva neta" if p20 > 0 and cvd20 < 0 else
                                        "precio baja con compra agresiva neta" if p20 < 0 and cvd20 > 0 else None)
    # setups descriptivos
    tags = []
    if ts >= 2 and atr_v and o["ema20"] and last["l"] <= o["ema20"] + 0.25 * atr_v and last["c"] > o["ema20"]:
        tags.append("tendencia alcista: retroceso a EMA20")
    if ts >= 2 and atr_v and o["ema50"] and last["l"] <= o["ema50"] + 0.25 * atr_v and last["c"] > o["ema50"]:
        tags.append("tendencia alcista: retroceso a EMA50")
    if o.get("breakout55") == "alcista":
        tags.append("ruptura de máximo de 55 ruedas" + (" con volumen" if (o.get("rel_volume") or 0) >= 1.5 else ""))
    if o.get("breakout55") == "bajista":
        tags.append("ruptura de mínimo de 55 ruedas")
    if o.get("squeeze"):
        tags.append("compresión de volatilidad (Bollinger dentro de Keltner)")
    if o["sma200"] and last["c"] > o["sma200"] and (o["rsi2"] or 100) < 10:
        tags.append("sobreventa de corto plazo sobre la media de 200 (condición de RSI2)")
    if o["sma200"] and prev["c"] >= o["sma200"] > last["c"]:
        tags.append("perdió la media de 200")
    if o["sma200"] and prev["c"] <= o["sma200"] < last["c"]:
        tags.append("recuperó la media de 200")
    if (o.get("orderflow") or {}).get("divergence"):
        tags.append("divergencia de flujo: " + o["orderflow"]["divergence"])
    o["setups"] = tags
    return o


def build(data, quotes=None, provisional=None):
    """data: carpeta de la rama data. Devuelve {asof, method, instruments}.
    provisional: manifest.us_provisional_bars; esas barras de EE.UU. (sin rango confiable) no entran en el análisis."""
    pv = provisional or {}
    pv_syms, pv_date = set(pv.get("symbols") or []), pv.get("date")
    out, books = {}, {}
    for kind in ("ar_stocks", "ar_bonds", "ar_cedears", "ar_notes", "ar_corp"):
        for s, row in ((quotes or {}).get(kind) or {}).items():
            qb, qa = _f(row.get("q_bid")), _f(row.get("q_ask"))
            if qb is not None and qa is not None and qb + qa > 0:
                books[s] = r((qb - qa) / (qb + qa), 3)
    spy = load(os.path.join(data, "hist/us/SPY.csv"))
    if "SPY" in pv_syms and spy and spy[-1]["d"] == pv_date:
        spy = spy[:-1]
    btc = load(os.path.join(data, "hist/crypto/BTC.csv"))
    for sub, bench, key in (("hist/us", spy, lambda s: s + ".US"), ("hist/crypto", btc, lambda s: s), ("hist/ar", None, lambda s: s)):
        d = os.path.join(data, sub)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".csv"):
                continue
            sym = fn[:-4]
            b = load(os.path.join(d, fn))
            if sub == "hist/us":  # barras de relleno del proveedor (sin volumen ni rango): afuera de los indicadores (EXT_20261213_4)
                b = [x for x in b if not (x["v"] == 0 and x["o"] == x["h"] == x["l"] == x["c"])]
            if sub == "hist/us" and sym in pv_syms and b and b[-1]["d"] == pv_date:
                b = b[:-1]
            try:
                a = analyze(b, bench if sym not in ("SPY", "BTC") else None)
            except Exception as e:  # noqa: BLE001
                a = {"error": repr(e)[:160]}
            if a:
                if sym in books:
                    a["book_imbalance"] = books[sym]  # (cantidad compradora - vendedora) / total en las mejores puntas
                out[key(sym)] = a
    # acciones argentinas también en USD (cierre en pesos / MEP del día): el libro mide y opera en dólares (AR_20261216_1)
    usd, mep = {}, {}
    try:
        with open(os.path.join(data, "hist/mep.csv")) as f:
            mep = {x["date"]: float(x["mep"]) for x in csv.DictReader(f) if x.get("mep")}
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "universe.json")) as f:
            acciones = json.load(f)["ar_stocks"]
    except (OSError, ValueError, KeyError):
        acciones = []
    for sym in acciones:
        b = [{**x, **{k: x[k] / mep[x["d"]] for k in ("o", "h", "l", "c")}} for x in load(os.path.join(data, "hist/ar", sym + ".csv")) or [] if mep.get(x["d"])]
        try:
            a = analyze(b, spy) if b else None
        except Exception as e:  # noqa: BLE001
            a = {"error": repr(e)[:160]}
        if a:
            usd[sym] = {"moneda": "USD (pesos / MEP del día)", **a}
    return {"instruments_usd": usd, "method": __doc__.strip().split("\n\n")[0], "limits": __doc__.strip().split("\n\n")[1], "instruments": out}
