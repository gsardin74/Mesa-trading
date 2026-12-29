#!/usr/bin/env python3
"""Estrategias reglables de la mesa (corre en GitHub Actions después de fetch.py, modo full).

Cada estrategia es una función pura de los datos: señal al cierre del día de señal, ejecución en la apertura de la
rueda siguiente (o al cierre si no hay OHLC), costos del venue tomados de params.json con las funciones del motor,
cash remunerado a cash_rate_usd. El mismo código produce el backtest y el registro forward (desde forward_start),
así que lo que se ve en vivo es exactamente la regla pre-registrada.
"""
import argparse, bisect, csv, datetime as dt, hashlib, importlib.util, json, math, os

ap = argparse.ArgumentParser()
ap.add_argument("--data", required=True)
ap.add_argument("--engine", required=True)
ap.add_argument("--params", required=True)
ap.add_argument("--config", default=os.path.join(os.path.dirname(__file__), "strategies.json"))
A = ap.parse_args()

spec = importlib.util.spec_from_file_location("engine", A.engine)
E = importlib.util.module_from_spec(spec)
spec.loader.exec_module(E)
P = E.Params(json.load(open(A.params)))
CFG = json.load(open(A.config))
FWD = CFG["forward_start"]
INIT = float(CFG["initial_capital"])
CASH_RATE = P.d.get("cash_rate_usd", 0.03)  # forward: la tasa registrada (no se reescribe el registro forward)
TRIALS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "research", "trials.json")


def _sha(path):
    try:
        return hashlib.sha256(open(path, "rb").read()).hexdigest()[:12]
    except OSError:
        return None


CODE_SHA = {"strategies_py": _sha(os.path.abspath(__file__)), "strategies_json": _sha(A.config), "params": _sha(A.params)}


def rcsv(rel):
    try:
        with open(os.path.join(A.data, rel)) as f:
            return list(csv.DictReader(f))
    except FileNotFoundError:
        return []


def series(rel):
    out = {}
    for r in rcsv(rel):
        try:
            c = float(r["c"])
        except (KeyError, TypeError, ValueError):
            continue
        f = lambda k: float(r[k]) if r.get(k) not in (None, "") else None
        out[r["date"]] = {"o": f("o"), "h": f("h"), "l": f("l"), "c": c}
    return despike(out)


def despike(s):
    """Saca ruedas con error de datos: salto de más de 30% que se revierte al día siguiente (p. ej. precios a la mitad un día)."""
    ks = sorted(s)
    bad = set()
    for i in range(1, len(ks) - 1):
        a, b, c = s[ks[i - 1]]["c"], s[ks[i]]["c"], s[ks[i + 1]]["c"]
        if a and b and c and abs(b / a - 1) > 0.30 and abs(c / b - 1) > 0.25 and (b / a - 1) * (c / b - 1) < 0:
            bad.add(ks[i])
    return {k: v for k, v in s.items() if k not in bad}


MEP = {k: v["c"] for k, v in despike({r["date"]: {"c": float(r["mep"])} for r in rcsv("hist/mep.csv") if r.get("mep")}).items()}


# cash de los backtests (BO_20261208_2, aprobada el 13-dic; spread 0 decidido el 15-dic): tasa de letras del Tesoro a 3 meses
# (FRED DGS3MO) del día anterior, sin spread. Antes del primer dato de la serie, cash_rate_usd.
_CS = sorted((r["date"], float(r["v"]) / 100) for r in rcsv("hist/fred/DGS3MO.csv") if r.get("v") not in (None, "", "."))
_CS_D = [d for d, _ in _CS]


def cash_rate_bt(day):
    i = bisect.bisect_right(_CS_D, day) - 1
    return _CS[i][1] if i >= 0 else CASH_RATE


def mep_on(day, _cache={}):
    if day in MEP:
        return MEP[day]
    ks = [k for k in sorted(MEP) if k <= day]
    return MEP[ks[-1]] if ks else None


def load_asset(sym, kind):
    if kind == "us":
        return series("hist/us/%s.csv" % sym)
    if kind == "crypto":
        return series("hist/crypto/%s.csv" % sym)
    if kind == "ar_usd":  # acción en pesos convertida a USD con el MEP del día
        s = series("hist/ar/%s.csv" % sym)
        out = {}
        for d, b in s.items():
            m = mep_on(d)
            if m:
                out[d] = {k: (v / m if v is not None else None) for k, v in b.items()}
        return out
    raise ValueError(kind)


def sma(vals, n):
    return sum(vals[-n:]) / n if len(vals) >= n else None


def rsi(vals, n=2):
    if len(vals) <= n:
        return None
    g = [max(0.0, vals[i] - vals[i - 1]) for i in range(len(vals) - n, len(vals))]
    l = [max(0.0, vals[i - 1] - vals[i]) for i in range(len(vals) - n, len(vals))]
    ag, al = sum(g) / n, sum(l) / n
    return 100.0 if al == 0 else 100 - 100 / (1 + ag / al)


def is_period_end(cal, i, freq, cerrado=None):
    """cerrado(fecha): días hábiles sin rueda. Sólo se usa en el último dato, para saber si la próxima rueda cae en otro período: con un
    viernes feriado la semana cierra el jueves y target_next sale ese día (MAC_20261228_1). La historia ya usa la última barra de cada semana."""
    if freq == "daily":
        return True
    a = dt.date.fromisoformat(cal[i])
    if i + 1 >= len(cal):  # último dato: es fin de período sólo si la próxima rueda hábil cae en otro período (EXT_20261213_3)
        b = a + dt.timedelta(days=1)
        while b.weekday() >= 5 or (cerrado and cerrado(b)):
            b += dt.timedelta(days=1)
    else:
        b = dt.date.fromisoformat(cal[i + 1])
    if freq == "weekly":
        return a.isocalendar()[:2] != b.isocalendar()[:2]
    if freq == "monthly":
        return (a.year, a.month) != (b.year, b.month)
    raise ValueError(freq)


# ---------------- reglas ----------------
TREND_V1 = {"target_vol": 0.12, "max_mult": 1.5}  # regla registrada de trend_multi_v1: 1/7 × min(1,5; 12% / vol de 26 semanas)


def w_trend(st, day):
    cfg = TREND_V1 if (st.get("cfg") or {}).get("id") == "trend_multi_v1" else P.d["shadow"]["trend"]
    w = {}
    for sym in st["assets"]:
        rows = [{"date": d, "c": b["c"], "h": b["h"], "l": b["l"]} for d, b in sorted(st["px"][sym].items()) if d <= day]
        wk, last = [], None
        for r in rows:  # cierre semanal = último dato de cada semana ISO
            k = dt.date.fromisoformat(r["date"]).isocalendar()[:2]
            if last is not None and k == last:
                wk[-1] = r
            else:
                wk.append(r)
            last = k
        ind = E.indicators(wk, "weekly")
        if ind.get("trend_on") and ind.get("data_ok") and ind.get("vol_ann"):
            w[sym] = (1.0 / len(st["assets"])) * min(cfg["max_mult"], cfg["target_vol"] / ind["vol_ann"])
    tot = sum(w.values())
    return {k: v / tot for k, v in w.items()} if tot > 1 else w


def w_rsi2(st, day):
    w = {}
    hold = st.setdefault("hold", {})
    for sym in st["assets"]:
        c = [b["c"] for d, b in sorted(st["px"][sym].items()) if d <= day]
        if len(c) < 201:
            continue
        if sym in hold:
            hold[sym] += 1
            if c[-1] > sma(c, 5) or hold[sym] >= 10:
                hold.pop(sym)
            else:
                w[sym] = 0.5
        elif c[-1] > sma(c, 200) and rsi(c, 2) < 10:
            hold[sym] = 0
            w[sym] = 0.5
    return w


def w_lrs(st, day):
    w = {}
    for sym in st["assets"]:
        c = [b["c"] for d, b in sorted(st["px"][sym].items()) if d <= day]
        if len(c) >= 200 and c[-1] > sma(c, 200):
            w[sym] = 0.75  # 1,5x sobre la mitad del capital
    return w


def ewma_sigma(st, day, w, lam=0.94, n=250):
    """σ diaria EWMA (media cero, pesos normalizados) de la canasta con los pesos w, sobre los últimos n retornos de cierre
    en fechas comunes. None si no hay n retornos."""
    tot = sum(w.values())
    ser = {s: {d: b["c"] for d, b in st["px"][s].items() if d <= day} for s in w}
    common = sorted(set.intersection(*[set(v) for v in ser.values()]))[-(n + 1):]
    if len(common) < n + 1:
        return None
    r = [sum(w[s] / tot * (ser[s][common[i]] / ser[s][common[i - 1]] - 1) for s in w) for i in range(1, len(common))]
    num = sum(lam ** k * x * x for k, x in enumerate(reversed(r)))
    den = sum(lam ** k for k in range(len(r)))
    return math.sqrt(num / den)


def w_lrs_var(st, day):
    """lrs_v2 (registrada 2026-12-13, CP-2 opción A): la señal de lrs_v1 con tope de VaR 95% a 1 día del núcleo solo.
    Nocional compatible total = var_limit / (z × σ), σ = EWMA de la canasta con los pesos de la señal; si el objetivo total
    lo supera, los dos índices se escalan en la misma proporción. Sin σ (menos de 250 retornos), sin posición."""
    return _var_cap(st, day, w_lrs(st, day))


def w_bh(st, day):
    """nucleo_bh_v1 (registrada 2026-12-20, CIOW_20261219_1, decisión de Gastón): 50/50 S&P 500 y Nasdaq 100 comprado y
    mantenido, sin apalancar, con CEDEARs especie D (SPYD y QQQD) en Cocos. Siempre invertido; rebalanceo con la banda de
    params.band (4% del capital del núcleo = 2 puntos del NAV del libro con el núcleo en 50%)."""
    return {s: 0.5 for s in st["assets"]}


def _var_cap(st, day, w):
    """Tope de VaR 95% a 1 día del núcleo solo (charter sección 4) sobre los pesos w de la señal."""
    c = st["cfg"]["params"]
    dg = st.setdefault("diag", {})
    if not w:
        dg["last"] = {"date": day, "target_pct": 0.0, "scale": None}
        return w
    tot = sum(w.values())
    sig = ewma_sigma(st, day, w, c["lambda"], c["min_obs"])
    count = day >= st.get("count_from", "")  # el forward cuenta desde su inicio (antes sólo se calcula la señal pendiente)
    dg["signal_days"] = dg.get("signal_days", 0) + count
    if sig is None:
        dg["last"] = {"date": day, "target_pct": round(tot * 100, 2), "sigma_d": None, "scale": 0.0}
        return {}
    comp = c["var_limit"] / (c["z"] * sig)
    scale = min(1.0, comp / tot)
    if scale < 1:
        dg["capped_days"] = dg.get("capped_days", 0) + count
    dg["last"] = {"date": day, "sigma_d_pct": round(sig * 100, 4), "nocional_compatible_pct": round(comp * 100, 2),
                  "target_pct": round(tot * 100, 2), "scale": round(scale, 4)}
    return {s: v * scale for s, v in w.items()}


def w_sector(st, day):
    spy = [b["c"] for d, b in sorted(st["bench"].items()) if d <= day]
    if len(spy) < 200 or spy[-1] <= sma(spy, 200):
        return {}
    sc = {}
    for sym in st["assets"]:
        c = [b["c"] for d, b in sorted(st["px"][sym].items()) if d <= day]
        if len(c) > 253:
            sc[sym] = c[-22] / c[-253] - 1
    top = sorted(sc, key=sc.get, reverse=True)[:3]
    return {s: 1 / 3 for s in top}


def w_crypto(st, day):
    w = {}
    for sym in st["assets"]:
        c = [b["c"] for d, b in sorted(st["px"][sym].items()) if d <= day]
        if len(c) >= 200 and c[-1] > sma(c, 50) > sma(c, 200):
            w[sym] = 0.5
    return w


def w_armom(st, day):
    sc = {}
    for sym in st["assets"]:
        c = [b["c"] for d, b in sorted(st["px"][sym].items()) if d <= day]
        if len(c) > 127:
            r = c[-22] / c[-127] - 1
            if r > 0:
                sc[sym] = r
    top = sorted(sc, key=sc.get, reverse=True)[:3]
    return {s: 1 / 3 for s in top}


RULES = {"lrs_v1": (w_lrs, {}, "us"), "lrs_v2": (w_lrs_var, {}, "us"), "nucleo_bh_v1": (w_bh, {}, "us"), "trend_multi_v1": (w_trend, {"BTC": "crypto"}, "us"), "rsi2_us_v1": (w_rsi2, {}, "us"), "sector_mom_v1": (w_sector, {}, "us"),
         "crypto_trend_v1": (w_crypto, {}, "crypto"), "ar_mom_v1": (w_armom, {}, "ar_usd")}
COST_KEY = {"lrs_v1": lambda s: ("cfd", "Exness", "USD"), "lrs_v2": lambda s: ("cfd", "Exness", "USD"), "nucleo_bh_v1": lambda s: ("cedear", "Cocos", "USD"), "trend_multi_v1": lambda s: ("crypto", "Binance", "USD") if s == "BTC" else ("cedear", "Cocos", "USD"),
            "rsi2_us_v1": lambda s: ("cfd", "Exness", "USD"), "sector_mom_v1": lambda s: ("cedear", "Cocos", "USD"),
            "crypto_trend_v1": lambda s: ("crypto", "Binance", "USD"), "ar_mom_v1": lambda s: ("stock_ar", "Cocos", "ARS")}


def cost_frac(sid, sym):
    ac, vn, ccy = COST_KEY[sid](sym)
    return P.comm(ac, vn) + P.slip(ac, True, vn) + P.conv(ccy, ac, vn), ac in E.DERIV


# ---------------- simulador ----------------
def simulate(sid, st, cal, start=None, diag=None, rf_out=None, fin=None, cash_zero=False):
    """rf_out (lista): recibe (fecha, rendimiento del cash de ese período) para medir el Sharpe sobre el cash usado.
    fin(activo, fecha) -> tasa anual y cash_zero sólo se usan para la sensibilidad a costos reales (neto_realista, EXT_20261213_2):
    cargo diario sobre el nocional al cierre anterior, los 365 días, y cash sin interés. Sin ellos, la regla registrada."""
    fn = RULES[sid][0]
    st = dict(st)
    st["hold"] = {}
    st["diag"] = diag if diag is not None else {}
    st["count_from"] = start or ""
    cash, qty, nav_hist, trades, pending = INIT, {}, [], [], None
    band = float(((st.get("cfg") or {}).get("params") or {}).get("band", 0.02))  # 2% del capital salvo que la regla fije otra
    started = False
    last_px = {}
    prev_day = None
    for i, day in enumerate(cal):
        if start and day < start:
            # las reglas con estado (RSI2) necesitan correr también antes del inicio para no arrancar a ciegas
            if is_period_end(cal, i, st["freq"], st.get("cerrado")):
                pending = fn(st, day)
            continue
        if not started:
            started, prev_day = True, day
        if fin and prev_day and qty:
            cargo = sum(abs(q) * last_px.get(s, 0) * fin(s, prev_day) for s, q in qty.items()) * (dt.date.fromisoformat(day) - dt.date.fromisoformat(prev_day)).days / 365.0
            cash -= cargo
            st["diag"]["financing_usd"] = st["diag"].get("financing_usd", 0.0) + cargo
        for s in st["assets"]:
            b = st["px"][s].get(day)
            if b:
                last_px[s] = b["c"]
        rate = 0.0 if cash_zero else CASH_RATE if start else cash_rate_bt(prev_day)
        frac = rate * (dt.date.fromisoformat(day) - dt.date.fromisoformat(prev_day)).days / 365.0 if prev_day else 0.0
        if prev_day and cash > 0:
            cash += cash * frac
            st["diag"]["interest_usd"] = st["diag"].get("interest_usd", 0.0) + cash * frac / (1 + frac)
        if rf_out is not None:
            rf_out.append((day, frac))
        prev_day = day
        if pending is not None:  # ejecutar en la apertura
            opx = {}
            for s in set(qty) | set(pending):
                b = st["px"][s].get(day)
                if b:
                    opx[s] = b["o"] if b.get("o") else b["c"]
            nav_o = cash + sum(q * opx.get(s, last_px.get(s, 0)) for s, q in qty.items())
            for s in sorted(set(qty) | set(pending), key=lambda s: pending.get(s, 0)):  # ventas primero
                if s not in opx:
                    continue
                cur = qty.get(s, 0.0) * opx[s]
                tgt = pending.get(s, 0.0) * nav_o
                if abs(tgt - cur) <= band * nav_o and not (tgt == 0 and cur > 0):
                    continue
                cf, _ = cost_frac(sid, s)
                dq = (tgt - cur) / opx[s]
                cost = abs(dq) * opx[s] * cf
                cash -= dq * opx[s] + cost
                qty[s] = qty.get(s, 0.0) + dq
                if abs(qty[s] * opx[s]) < 1:
                    qty.pop(s)
                trades.append({"date": day, "sym": s, "side": "BUY" if dq > 0 else "SELL", "px": round(opx[s], 4), "usd": round(abs(dq) * opx[s], 2), "cost_usd": round(cost, 2)})
            pending = None
        nav = cash + sum(q * last_px.get(s, 0) for s, q in qty.items())
        nav_hist.append((day, nav))
        if is_period_end(cal, i, st["freq"], st.get("cerrado")):
            pending = fn(st, day)
    return nav_hist, trades, qty, pending


def metrics(nav_hist, trades, rf=None):
    """rf: {fecha: rendimiento del cash en ese período}; sin rf, el Sharpe descuenta cash_rate_usd (como hasta el 15-dic)."""
    if len(nav_hist) < 3:
        return {"n_days": len(nav_hist)}
    v = [x[1] for x in nav_hist]
    r = [v[i] / v[i - 1] - 1 for i in range(1, len(v))]
    yrs = max((dt.date.fromisoformat(nav_hist[-1][0]) - dt.date.fromisoformat(nav_hist[0][0])).days / 365.25, 1 / 365)
    mu = sum(r) / len(r)
    sd = math.sqrt(sum((x - mu) ** 2 for x in r) / (len(r) - 1)) if len(r) > 1 else 0
    per = len(r) / yrs
    if rf is not None:
        ex = [r[i - 1] - rf.get(nav_hist[i][0], 0.0) for i in range(1, len(v))]
        rf_ann = sum(rf.get(nav_hist[i][0], 0.0) for i in range(1, len(v))) / yrs
    else:
        ex = [x - CASH_RATE / per for x in r]
        rf_ann = CASH_RATE
    me = sum(ex) / len(ex)
    se = math.sqrt(sum((x - me) ** 2 for x in ex) / (len(ex) - 1)) if len(ex) > 1 else 0
    sk = (sum((x - me) ** 3 for x in ex) / len(ex)) / se ** 3 if se else None
    ku = (sum((x - me) ** 4 for x in ex) / len(ex)) / se ** 4 if se else None
    peak, mdd = v[0], 0.0
    for x in v:
        peak = max(peak, x)
        mdd = min(mdd, x / peak - 1)
    cagr = (v[-1] / v[0]) ** (1 / yrs) - 1 if yrs >= 0.25 else None
    return {"from": nav_hist[0][0], "to": nav_hist[-1][0], "years": round(yrs, 2), "total_pct": round((v[-1] / v[0] - 1) * 100, 2),
            "cagr_pct": round(cagr * 100, 2) if cagr is not None else None, "vol_pct": round(sd * math.sqrt(per) * 100, 2),
            "sharpe": round(me / se * math.sqrt(per), 2) if se > 0 and yrs >= 0.25 else None,
            "cash_ann_pct": round(rf_ann * 100, 2), "n_obs": len(ex), "per_year": round(per, 1),
            "sr_period": round(me / se, 5) if se > 0 else None, "skew": round(sk, 3) if sk is not None else None,
            "kurt": round(ku, 3) if ku is not None else None,
            "maxdd_pct": round(mdd * 100, 2), "trades": len(trades), "trades_per_year": round(len(trades) / yrs, 1) if yrs >= 0.25 else None,
            "costs_usd": round(sum(t["cost_usd"] for t in trades), 2)}


# ---------------- sensibilidad del núcleo a la financiación real (EXT_20261213_2, aprobada por Gastón el 13-dic) ----------------
NETO_IDS = ("lrs_v1", "lrs_v2", "rsi2_us_v1")  # rsi2_us_v1 también opera CFD de US500 y USTEC (CLAUDE_20261223_5)
CFD_DE = {"SPY": "US500", "QQQ": "USTEC"}  # activo de la regla -> símbolo del CFD que se opera en Exness


def neto_realista(sid, st, cal, fwd, bt_rf):
    """La misma regla (señal, ejecución, banda y costos) con financiación del CFD de 0, 4, 8 y 12% anual y con el swap de la
    cuenta de Gastón (params.venues.Exness.financing) de dos maneras: la tasa de hoy fija en todo el período (castiga de más a los
    años de tasas bajas) y letras a 3 meses + el margen que paga hoy; además, con el cash sin interés. No cambia ni reemplaza el backtest ni el
    registro forward de la regla, y no suma pruebas al Deflated Sharpe: es una cuenta de costos. Criterio fijado el 2026-12-13:
    si el retorno anual queda más de 1 punto debajo del 50/50 comprado y mantenido, el núcleo vuelve a revisión con Gastón."""
    fz = P.venue("Exness").get("financing") or {}
    cuenta = {s: float((fz.get(CFD_DE.get(s)) or {}).get("largo_anual") or 0.0) for s in st["assets"]}
    rf, filas = dict(bt_rf), []
    casos = [("%d%% anual" % x, (lambda s, d, r=x / 100: r) if x else None, False) for x in (0, 4, 8, 12)]
    fija = lambda s, d: cuenta.get(s, 0.0)
    if any(cuenta.values()):
        txt = ", ".join("%s %.2f%%" % (CFD_DE[s], cuenta[s] * 100) for s in st["assets"])
        hoy = cash_rate_bt(str(fz.get("fecha") or cal[-1]))
        margen = {s: cuenta[s] - hoy for s in st["assets"]}
        var = lambda s, d: cash_rate_bt(d) + margen[s]
        casos += [("swap de la cuenta, tasa de hoy fija (%s)" % txt, fija, False),
                  ("swap de la cuenta, letras + %.1f puntos" % (sum(margen.values()) / len(margen) * 100), var, False),
                  ("swap de la cuenta, letras + %.1f puntos" % (sum(margen.values()) / len(margen) * 100), var, True)]
    hist0 = None
    for nombre, fin, cz in casos:
        dg = {}
        h, tr, _, _ = simulate(sid, st, cal, diag=dg, fin=fin, cash_zero=cz)
        hist0 = hist0 or h
        m = metrics(h, tr, rf)
        filas.append({"financiacion": nombre, "cash": "sin interés" if cz else "letras a 3 meses", "cagr_pct": m.get("cagr_pct"), "maxdd_pct": m.get("maxdd_pct"),
                      "vol_pct": m.get("vol_pct"), "sharpe": m.get("sharpe"), "financiacion_usd": round(dg.get("financing_usd", 0.0), 2)})
    ds = [d for d, _ in hist0 if all(d in st["px"][s] for s in st["assets"])]
    bh = [(d, INIT * sum(st["px"][s][d]["c"] / st["px"][s][ds[0]]["c"] for s in st["assets"]) / len(st["assets"])) for d in ds]
    mb = metrics(bh, [], rf)
    lim = round(mb["cagr_pct"] - 1.0, 2)
    for f in filas:
        f["vs_comprado_pp"] = round(f["cagr_pct"] - mb["cagr_pct"], 2)
        f["criterio_superado"] = f["cagr_pct"] < lim
    dg = {}
    fh, ft, _, _ = simulate(sid, st, cal, start=fwd, diag=dg, fin=fija, cash_zero=True)
    return {"nota": "sensibilidad a costos; no es una regla nueva ni reemplaza el backtest o el forward registrados",
            "fuente_swap": fz.get("source"), "swap_cuenta_pct_anual": {CFD_DE[s]: round(v * 100, 2) for s, v in cuenta.items()}, "filas": filas,
            "comprado_y_mantenido_50_50": {"cagr_pct": mb["cagr_pct"], "maxdd_pct": mb["maxdd_pct"], "vol_pct": mb["vol_pct"], "sharpe": mb["sharpe"], "nota": "sin dividendos ni costos"},
            "criterio": {"texto": "retorno anual más de 1 punto debajo del 50/50 comprado y mantenido: el núcleo vuelve a revisión con Gastón (aprobado el 2026-12-13)",
                         "umbral_cagr_pct": lim, "superado_con_swap_de_la_cuenta": all(f["criterio_superado"] for f in filas if f["financiacion"].startswith("swap")) if any(cuenta.values()) else None},
            "forward": {"desde": fwd, "hasta": fh[-1][0] if fh else None, "total_pct": round((fh[-1][1] / INIT - 1) * 100, 3) if fh else None,
                        "financiacion_usd": round(dg.get("financing_usd", 0.0), 2), "trades": len(ft), "supuesto": "swap de la cuenta y cash sin interés"}}


def weekly(nav_hist):
    out, last = [], None
    for d, v in nav_hist:
        k = dt.date.fromisoformat(d).isocalendar()[:2]
        if out and k == last:
            out[-1] = (d, v)
        else:
            out.append((d, v))
        last = k
    return out


def bench_curve(hist, kind, st, bench):
    """Referencia en el mismo período, con base en el primer punto de hist: SPY para las reglas de EE.UU.; para cripto y el
    panel argentino, comprar y mantener equiponderado de sus activos desde esa fecha (BO_20261208_1)."""
    if not hist:
        return []
    if kind == "us":
        if not bench:
            return []
        b0 = next((bench[d]["c"] for d, _ in hist if d in bench), None)
        return [(d, round((bench[d]["c"] / b0 - 1) * 100, 3)) for d, _ in hist if d in bench and b0]
    base = hist[0][0]
    ser = {s_: sorted((d, b["c"]) for d, b in st["px"][s_].items()) for s_ in st["assets"]}
    def px_on(s_, d):
        xs = ser[s_]
        k = bisect.bisect_right(xs, (d, float("inf"))) - 1
        return xs[k][1] if k >= 0 else None
    p0 = {s_: px_on(s_, base) for s_ in st["assets"]}
    p0 = {s_: v for s_, v in p0.items() if v}
    if not p0:
        return []
    return [(d, round((sum(px_on(s_, d) / v for s_, v in p0.items()) / len(p0) - 1) * 100, 3)) for d, _ in hist]


def dsr(sr_ann, per_year, T, skew, kurt, trials_sr):
    """Deflated Sharpe (Bailey y López de Prado, 2014) con el método fijado en research/trials.json."""
    from statistics import NormalDist
    nd = NormalDist()
    n = len(trials_sr)
    if n < 2 or T is None or T < 3 or sr_ann is None or skew is None or kurt is None:
        return None
    m = sum(trials_sr) / n
    v = sum((x - m) ** 2 for x in trials_sr) / (n - 1)
    g = 0.5772156649
    sr0_ann = math.sqrt(v) * ((1 - g) * nd.inv_cdf(1 - 1 / n) + g * nd.inv_cdf(1 - 1 / (n * math.e)))
    sr, sr0 = sr_ann / math.sqrt(per_year), sr0_ann / math.sqrt(per_year)
    den = 1 - skew * sr + (kurt - 1) / 4 * sr * sr
    if den <= 0:
        return None
    return {"dsr": round(nd.cdf((sr - sr0) * math.sqrt(T - 1) / math.sqrt(den)), 3), "sr_ann": sr_ann, "sr0_ann": round(sr0_ann, 3),
            "v_sr_ann": round(v, 4), "n_trials": n, "T": T, "skew": skew, "kurt": kurt}


# diferencias del registro con causa verificada: se siguen publicando, pero no marcan error. Valen sólo para ese par exacto de
# valores: si el registro o la re-simulación cambian, vuelve a saltar.
FWD_EXPLICADAS = {("ar_mom_v1", "2026-12-16", 10612.96, 10697.81): (
    "registrado el 16-dic 21:58Z con el MEP del 15-dic (1.662,81), porque AL30/AL30D todavía no tenía la barra del 16 (1.649,81); desde el 18-dic no se registra una rueda sin su MEP"),
    ("nucleo_bh_v1", "2026-12-21", 9904.39, 9904.42): (
    "dato revisado: la apertura de QQQ del 21-dic pasó de 679,91 a 679,905 entre la completa de las 11:03Z y la de las 21:43Z del 22-dic "
    "(la primera vino de la fuente de respaldo, con 2 decimales); la compra se hace a la apertura: 7,353914 → 7,353969 QQQ (BO_20261222_1). "
    "closes_sha no lo vio porque sólo hashea cierres; desde el 2026-12-23 cada línea guarda también bars_sha")}


def _closes_sha(st, day):
    """Hash de cierres como se registró hasta el 2026-12-22 (ventana final de la lista concatenada de activos)."""
    closes = [(s_, d_, round(b["c"], 6)) for s_ in st["assets"] for d_, b in sorted(st["px"][s_].items()) if d_ <= day][-300 * len(st["assets"]):]
    return hashlib.sha256(json.dumps(closes).encode()).hexdigest()[:12]


def _bars_sha(st, day, kind=None):
    """Hash de lo que fija el NAV de la regla hasta day (BO_20261222_1): apertura y cierre de las últimas 300 ruedas de cada activo
    (los fills son a la apertura) y, en reglas en pesos, el MEP de esos días."""
    rows = []
    for s_ in st["assets"]:
        ser = [(d_, b) for d_, b in sorted(st["px"][s_].items()) if d_ <= day][-300:]
        rows += [(s_, d_, round(b.get("o") if b.get("o") is not None else b["c"], 6), round(b["c"], 6)) for d_, b in ser]
    if kind == "ar_usd":
        rows += [("MEP", d_, round(v, 6)) for d_, v in sorted(MEP.items()) if d_ <= day][-300:]
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()[:12]


def forward_log(sid, rec, fw, st, last_day, kind=None):
    """Registro forward inmutable (EXT_20261213_3): una línea por fecha en strategies/forward_log/<id>.jsonl que nunca se
    reescribe, con el código y los cierres usados; cada completa re-simula y compara con lo registrado."""
    d = os.path.join(A.data, "strategies", "forward_log")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, sid + ".jsonl")
    try:
        old = [json.loads(x) for x in open(p) if x.strip()]
    except FileNotFoundError:
        old = []
    entry = {"date": last_day, "logged_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
             "nav": round(fw[-1][1], 2) if fw else None, "positions": rec["positions_now"], "target_next": rec["target_next"],
             "signal": rec["signal_now"], "n_trades": len(rec.get("_fw_trades_all") or []), "code": CODE_SHA,
             "closes_sha": _closes_sha(st, last_day), "bars_sha": _bars_sha(st, last_day, kind)}
    resim = {dd: round(v, 2) for dd, v in fw}
    mism = [{"date": e["date"], "registrado": e["nav"], "re_simulado": resim.get(e["date"])} for e in old
            if e.get("nav") is not None and e["date"] in resim and abs(resim[e["date"]] - e["nav"]) > 0.01]
    try:  # una barra provisoria de EE.UU. (apertura = cierre anterior) no se registra: se registra con la oficial
        pv = (json.load(open(os.path.join(A.data, "manifest.json"))) or {}).get("us_provisional_bars") or {}
    except (OSError, ValueError):
        pv = {}
    by_date = {e["date"]: e for e in old}
    for m in mism:
        why = FWD_EXPLICADAS.get((sid, m["date"], m["registrado"], m["re_simulado"]))
        if why:
            m["explicada"] = why
            continue
        # dato revisado (BO_20261222_1): si cambiaron los precios con que se registró ese día, la diferencia se informa pero no es
        # una alteración del registro; con los mismos precios, una diferencia sigue marcando error
        e = by_date.get(m["date"]) or {}
        if e.get("bars_sha"):
            now_sha, was = _bars_sha(st, m["date"], kind), e["bars_sha"]
        else:
            now_sha, was = _closes_sha(st, m["date"]), e.get("closes_sha")
        if was and now_sha != was:
            m["dato_revisado"] = True
            m["explicada"] = "dato revisado: los precios de ese día cambiaron desde el registro (%s %s → %s); el registro no se reescribe" % (
                "bars_sha" if e.get("bars_sha") else "closes_sha", was, now_sha)
    provisional = pv.get("date") == last_day and any(s_ in (pv.get("symbols") or []) for s_ in st["assets"])
    if kind == "ar_usd" and last_day not in MEP:  # precios de hoy con el MEP de ayer: se registra cuando esté el MEP del día
        provisional = True
    if fw and last_day >= rec["forward_start"] and not provisional and not any(e["date"] == last_day for e in old):
        with open(p, "a") as f:
            f.write(json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n")
        old.append(entry)
    return {"ok": all(m.get("explicada") for m in mism), "registros": len(old), "desde": old[0]["date"] if old else None, "diferencias": mism[:10],
            "pendiente_por_provisoria": provisional,
            "datos_revisados": sum(1 for m in mism if m.get("dato_revisado")),
            "nota": "re-simulado contra registrado (NAV, tolerancia USD 0,01); el registro no se reescribe; un día con barra provisoria o sin MEP del día se registra con la oficial; "
                    "una diferencia con precios revisados (bars_sha o closes_sha distinto) se informa como dato revisado y no marca error"}


CP1_REGLAS = ("lrs_v1", "trend_multi_v1")  # charter sección 4, reglas en cash


def publicar_estado_reglas(recs):
    """Agrega a engine/prices_universe.json el estado de las reglas (posiciones y próximo objetivo) para que el motor calcule los
    rangos de sleeves con CP-1 sin que nadie los corrija a mano (BO_20261215_1). En cash = sin posiciones en el registro forward."""
    p = os.path.join(A.data, "engine", "prices_universe.json")
    try:
        d = json.load(open(p))
    except (OSError, ValueError):
        return None
    reglas = {sid: {"asof": r["asof"], "en_cash": not r["positions_now"], "target_next": r["target_next"], "status": r["status"]} for sid, (r, _) in recs.items()}
    if not all(x in reglas for x in CP1_REGLAS):
        return None
    d["rules"] = {"cp1_reglas": list(CP1_REGLAS), "en_cash": all(reglas[x]["en_cash"] for x in CP1_REGLAS),
                  "asof": min(reglas[x]["asof"] for x in CP1_REGLAS), "reglas": reglas}
    with open(p, "w") as f:
        json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
    return d["rules"]


def main():
    bench = load_asset("SPY", "us")
    try:
        DIVS = json.load(open(os.path.join(A.data, "hist/us_dividends.json")))
    except (OSError, ValueError):
        DIVS = {}
    os.makedirs(os.path.join(A.data, "strategies"), exist_ok=True)
    try:
        TR = json.load(open(TRIALS))
    except (OSError, ValueError):
        TR = {"trials": [], "metodo": None}
    try:
        FER_AR = set(json.load(open(os.path.join(A.data, "hist/feriados_ar.json"))) or [])
    except (OSError, ValueError):
        FER_AR = set()
    index, recs = [], {}
    for cfg in CFG["strategies"]:
        sid = cfg["id"]
        fn, overrides, kind = RULES[sid]
        px = {s: load_asset(s, overrides.get(s, kind)) for s in cfg["assets"]}
        missing = [s for s, v in px.items() if len(v) < 60]
        assets = [s for s in cfg["assets"] if s not in missing]
        if not assets:
            index.append({"id": sid, "name": cfg["name"], "status": "sin datos", "missing": missing})
            continue
        cal_src = px[assets[0]] if kind != "us" else (bench or px[assets[0]])
        cal = sorted(cal_src)
        st = {"assets": assets, "px": px, "freq": cfg["freq"], "bench": bench, "cfg": cfg,
              "cerrado": (lambda d: d in E.feriados_nyse(d.year)) if kind == "us" else (lambda d: d.isoformat() in FER_AR or (d.month, d.day) == (12, 31)) if kind == "ar_usd" else None}
        fwd = cfg.get("forward_start", FWD)  # una regla registrada después del 2026-12-07 corre forward desde su publicación
        bt_diag, fw_diag, now_diag, bt_rf = {}, {}, {}, []
        bt, bt_trades, _, _ = simulate(sid, st, cal, diag=bt_diag, rf_out=bt_rf)
        fw, fw_trades, fw_qty, fw_pending = simulate(sid, st, cal, start=fwd, diag=fw_diag)
        # base única (CIOW_20261212_1): las curvas forward arrancan en 0 en el último cierre antes del forward_start
        prev = [d for d in cal if d < fwd]
        fw_b = ([(prev[-1], INIT)] if prev else []) + fw
        last_day = cal[-1]
        if sid == "rsi2_us_v1":  # regla con estado: la señal del último cierre es la que se ejecuta en la apertura siguiente
            now_w = fw_pending if fw_pending is not None else {}
        else:
            now_w = fn(dict(st, hold={}, diag=now_diag), last_day)
        rec = {"id": sid, "name": cfg["name"], "status": cfg.get("status", "activa"), "status_note": cfg.get("status_note"), "family": cfg["family"], "freq": cfg["freq"], "venue": cfg["venue"], "rule": cfg["rule"],
               "assets": assets, "missing": missing, "asof": last_day, "forward_start": fwd, "forward_base": fw_b[0][0] if fw_b else None,
               "backtest": metrics(bt, bt_trades, dict(bt_rf)) | {"cash": "letras a 3 meses (FRED DGS3MO) sin spread; antes del primer dato, %.1f%%" % (CASH_RATE * 100),
                                                                "interest_usd": round(bt_diag.get("interest_usd", 0.0), 2)},
               "backtest_curve": [(d, round((v / INIT - 1) * 100, 2)) for d, v in weekly(bt)],
               "backtest_bench": bench_curve(weekly(bt), kind, st, bench),
               "backtest_bench_name": "SPY" if kind == "us" else "comprar y mantener equiponderado de %s" % ", ".join(assets[:4] + (["…"] if len(assets) > 4 else [])),
               "forward": (metrics(fw_b, fw_trades) | {"interest_usd": round(fw_diag.get("interest_usd", 0.0), 2),
                                                       "total_ex_interes_pct": round((fw_b[-1][1] - fw_diag.get("interest_usd", 0.0)) / INIT * 100 - 100, 3)})
                          if len(fw_b) > 1 else {"n_days": 0},
               "forward_curve": [(d, round((v / INIT - 1) * 100, 3)) for d, v in fw_b],
               "forward_bench": bench_curve(fw_b, kind, st, bench),
               "forward_trades": fw_trades[-40:],
               "positions_now": {s: round(q, 6) for s, q in fw_qty.items()},
               "target_next": {k: round(v, 4) for k, v in (fw_pending or {}).items()} if fw_pending is not None else None,
               "signal_now": {k: round(v, 4) for k, v in (now_w or {}).items()},
               "engine_version": E.ENGINE_VERSION, "params_version": P.d.get("version"), "code": CODE_SHA}
        if bt_diag.get("signal_days") is not None or now_diag:  # lrs_v2: tope de VaR
            rec["var_cap"] = {"params": cfg.get("params"), "now": now_diag.get("last"),
                              "backtest": {"dias_con_senal": bt_diag.get("signal_days", 0), "dias_con_tope": bt_diag.get("capped_days", 0)},
                              "forward": {"dias_con_senal": fw_diag.get("signal_days", 0), "dias_con_tope": fw_diag.get("capped_days", 0)}}
        if kind == "us" and rec["forward_bench"]:  # referencia con dividendos de SPY (CIOW_20261219_2); la de sólo precio queda igual
            f0, f1 = rec["forward_bench"][0][0], rec["forward_bench"][-1][0]
            k = 1 + rec["forward_bench"][-1][1] / 100
            for v in DIVS.get("SPY") or []:
                if f0 < v["ex"] <= f1 and v["ex"] in bench:
                    k *= 1 + v["monto"] / bench[v["ex"]]["c"]
            rec["forward_bench_tr_cum_pct"] = round((k - 1) * 100, 3)
        if sid in NETO_IDS:
            rec["neto_realista"] = neto_realista(sid, st, cal, fwd, bt_rf)
        rec["_fw_trades_all"] = fw_trades
        rec["forward_check"] = forward_log(sid, rec, fw, st, last_day, kind)
        rec.pop("_fw_trades_all")
        recs[sid] = (rec, kind)
    # Deflated Sharpe (CIOW_20261212_2): todas las pruebas de research/trials.json; las registradas con su backtest vigente
    srs = []
    for t in TR.get("trials", []):
        if t.get("tipo") == "registrada":
            r_ = recs.get(t["id"], (None,))[0]
            if r_ and r_["backtest"].get("sharpe") is not None:
                srs.append(r_["backtest"]["sharpe"])
        elif t.get("sharpe_anual") is not None:
            srs.append(t["sharpe_anual"])
    for sid, (rec, kind) in recs.items():
        b = rec["backtest"]
        rec["dsr_backtest"] = dsr(b.get("sharpe"), b.get("per_year") or 252, b.get("n_obs"), b.get("skew"), b.get("kurt"), srs)
        f_ = rec["forward"]
        rec["dsr_forward"] = dsr(f_.get("sharpe"), f_.get("per_year") or 252, f_.get("n_obs"), f_.get("skew"), f_.get("kurt"), srs) if (f_.get("n_obs") or 0) >= 126 else None
        with open(os.path.join(A.data, "strategies", sid + ".json"), "w") as f:
            json.dump(rec, f, ensure_ascii=False, separators=(",", ":"))
        index.append({k: rec[k] for k in ("id", "name", "status", "status_note", "family", "freq", "venue", "rule", "asof", "forward_start", "forward_base",
                                          "backtest", "forward", "positions_now", "signal_now", "missing", "dsr_backtest", "dsr_forward", "forward_check")} |
                     ({"var_cap": rec["var_cap"]} if "var_cap" in rec else {}) |
                     ({"neto_realista": rec["neto_realista"]} if "neto_realista" in rec else {}) |
                     {"forward_cum_pct": rec["forward_curve"][-1][1] if rec["forward_curve"] else 0.0,
                      "bench_cum_pct": rec["forward_bench"][-1][1] if rec["forward_bench"] else 0.0, "bench_name": rec["backtest_bench_name"]})
        print(sid, "bt", rec["backtest"].get("cagr_pct"), "sharpe", rec["backtest"].get("sharpe"), "dd", rec["backtest"].get("maxdd_pct"),
              "dsr", (rec["dsr_backtest"] or {}).get("dsr"), "| fwd", rec["forward_curve"][-1] if rec["forward_curve"] else None,
              "| registro", rec["forward_check"]["registros"], "ok" if rec["forward_check"]["ok"] else "DIFERENCIAS")
    er = publicar_estado_reglas(recs)
    print("estado de las reglas en prices_universe:", (er or {}).get("en_cash"), (er or {}).get("asof"))
    order = {c["id"]: k for k, c in enumerate(CFG["strategies"])}
    index.sort(key=lambda x: order.get(x["id"], 99))
    with open(os.path.join(A.data, "strategies", "index.json"), "w") as f:
        json.dump({"generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                   "forward_start": FWD, "forward_check_ok": all((x.get("forward_check") or {}).get("ok", True) for x in index),
                   "dsr_method": TR.get("metodo"), "dsr_trials": len(srs), "strategies": index}, f, ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":
    main()
