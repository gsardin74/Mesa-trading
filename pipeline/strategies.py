#!/usr/bin/env python3
"""Estrategias reglables de la mesa (corre en GitHub Actions después de fetch.py, modo full).

Cada estrategia es una función pura de los datos: señal al cierre del día de señal, ejecución en la apertura de la
rueda siguiente (o al cierre si no hay OHLC), costos del venue tomados de params.json con las funciones del motor,
cash remunerado a cash_rate_usd. El mismo código produce el backtest y el registro forward (desde forward_start),
así que lo que se ve en vivo es exactamente la regla pre-registrada.
"""
import argparse, csv, datetime as dt, importlib.util, json, math, os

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
CASH_RATE = P.d.get("cash_rate_usd", 0.03)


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


def is_period_end(cal, i, freq):
    if freq == "daily":
        return True
    if i + 1 >= len(cal):
        return True  # último dato disponible: puede ser fin de período
    a, b = dt.date.fromisoformat(cal[i]), dt.date.fromisoformat(cal[i + 1])
    if freq == "weekly":
        return a.isocalendar()[:2] != b.isocalendar()[:2]
    if freq == "monthly":
        return (a.year, a.month) != (b.year, b.month)
    raise ValueError(freq)


# ---------------- reglas ----------------
def w_trend(st, day):
    cfg = P.d["shadow"]["trend"]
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
    c = st["cfg"]["params"]
    w = w_lrs(st, day)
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


RULES = {"lrs_v1": (w_lrs, {}, "us"), "lrs_v2": (w_lrs_var, {}, "us"), "trend_multi_v1": (w_trend, {"BTC": "crypto"}, "us"), "rsi2_us_v1": (w_rsi2, {}, "us"), "sector_mom_v1": (w_sector, {}, "us"),
         "crypto_trend_v1": (w_crypto, {}, "crypto"), "ar_mom_v1": (w_armom, {}, "ar_usd")}
COST_KEY = {"lrs_v1": lambda s: ("cfd", "Exness", "USD"), "lrs_v2": lambda s: ("cfd", "Exness", "USD"), "trend_multi_v1": lambda s: ("crypto", "Binance", "USD") if s == "BTC" else ("cedear", "Cocos", "USD"),
            "rsi2_us_v1": lambda s: ("cfd", "Exness", "USD"), "sector_mom_v1": lambda s: ("cedear", "Cocos", "USD"),
            "crypto_trend_v1": lambda s: ("crypto", "Binance", "USD"), "ar_mom_v1": lambda s: ("stock_ar", "Cocos", "ARS")}


def cost_frac(sid, sym):
    ac, vn, ccy = COST_KEY[sid](sym)
    return P.comm(ac, vn) + P.slip(ac, True, vn) + P.conv(ccy, ac, vn), ac in E.DERIV


# ---------------- simulador ----------------
def simulate(sid, st, cal, start=None, diag=None):
    fn = RULES[sid][0]
    st = dict(st)
    st["hold"] = {}
    st["diag"] = diag if diag is not None else {}
    st["count_from"] = start or ""
    cash, qty, nav_hist, trades, pending = INIT, {}, [], [], None
    band = 0.02
    started = False
    last_px = {}
    prev_day = None
    for i, day in enumerate(cal):
        if start and day < start:
            # las reglas con estado (RSI2) necesitan correr también antes del inicio para no arrancar a ciegas
            if is_period_end(cal, i, st["freq"]):
                pending = fn(st, day)
            continue
        if not started:
            started, prev_day = True, day
        for s in st["assets"]:
            b = st["px"][s].get(day)
            if b:
                last_px[s] = b["c"]
        if prev_day and cash > 0:
            cash += cash * CASH_RATE * (dt.date.fromisoformat(day) - dt.date.fromisoformat(prev_day)).days / 365.0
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
        if is_period_end(cal, i, st["freq"]):
            pending = fn(st, day)
    return nav_hist, trades, qty, pending


def metrics(nav_hist, trades):
    if len(nav_hist) < 3:
        return {"n_days": len(nav_hist)}
    v = [x[1] for x in nav_hist]
    r = [v[i] / v[i - 1] - 1 for i in range(1, len(v))]
    yrs = max((dt.date.fromisoformat(nav_hist[-1][0]) - dt.date.fromisoformat(nav_hist[0][0])).days / 365.25, 1 / 365)
    mu = sum(r) / len(r)
    sd = math.sqrt(sum((x - mu) ** 2 for x in r) / (len(r) - 1)) if len(r) > 1 else 0
    per = len(r) / yrs
    peak, mdd = v[0], 0.0
    for x in v:
        peak = max(peak, x)
        mdd = min(mdd, x / peak - 1)
    cagr = (v[-1] / v[0]) ** (1 / yrs) - 1 if yrs >= 0.25 else None
    return {"from": nav_hist[0][0], "to": nav_hist[-1][0], "years": round(yrs, 2), "total_pct": round((v[-1] / v[0] - 1) * 100, 2),
            "cagr_pct": round(cagr * 100, 2) if cagr is not None else None, "vol_pct": round(sd * math.sqrt(per) * 100, 2),
            "sharpe": round((mu * per - CASH_RATE) / (sd * math.sqrt(per)), 2) if sd > 0 and yrs >= 0.25 else None,
            "maxdd_pct": round(mdd * 100, 2), "trades": len(trades), "trades_per_year": round(len(trades) / yrs, 1) if yrs >= 0.25 else None,
            "costs_usd": round(sum(t["cost_usd"] for t in trades), 2)}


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


def main():
    bench = load_asset("SPY", "us")
    os.makedirs(os.path.join(A.data, "strategies"), exist_ok=True)
    index = []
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
        st = {"assets": assets, "px": px, "freq": cfg["freq"], "bench": bench, "cfg": cfg}
        fwd = cfg.get("forward_start", FWD)  # una regla registrada después del 2026-12-07 corre forward desde su publicación
        bt_diag, fw_diag, now_diag = {}, {}, {}
        bt, bt_trades, _, _ = simulate(sid, st, cal, diag=bt_diag)
        fw, fw_trades, fw_qty, fw_pending = simulate(sid, st, cal, start=fwd, diag=fw_diag)
        # benchmark SPY en el mismo período
        def bench_curve(hist):
            if not hist or not bench:
                return []
            b0 = next((bench[d]["c"] for d, _ in hist if d in bench), None)
            return [(d, round((bench[d]["c"] / b0 - 1) * 100, 3)) for d, _ in hist if d in bench and b0]
        last_day = cal[-1]
        now_w = fn(dict(st, hold={}, diag=now_diag), last_day) if sid != "rsi2_us_v1" else None
        rec = {"id": sid, "name": cfg["name"], "status": cfg.get("status", "activa"), "status_note": cfg.get("status_note"), "family": cfg["family"], "freq": cfg["freq"], "venue": cfg["venue"], "rule": cfg["rule"],
               "assets": assets, "missing": missing, "asof": last_day, "forward_start": fwd,
               "backtest": metrics(bt, bt_trades),
               "backtest_curve": [(d, round((v / INIT - 1) * 100, 2)) for d, v in weekly(bt)],
               "backtest_bench": [(d, v) for d, v in bench_curve(weekly(bt))] if kind != "ar_usd" else [],
               "forward": metrics(fw, fw_trades) if fw else {"n_days": 0},
               "forward_curve": [(d, round((v / INIT - 1) * 100, 3)) for d, v in fw],
               "forward_bench": bench_curve(fw),
               "forward_trades": fw_trades[-40:],
               "positions_now": {s: round(q, 6) for s, q in fw_qty.items()},
               "target_next": {k: round(v, 4) for k, v in (fw_pending or {}).items()} if fw_pending is not None else None,
               "signal_now": {k: round(v, 4) for k, v in (now_w or {}).items()} if now_w is not None else None,
               "engine_version": E.ENGINE_VERSION, "params_version": P.d.get("version")}
        if bt_diag or now_diag:  # lrs_v2: tope de VaR (días con señal y con tope en backtest y forward; cálculo del último cierre)
            rec["var_cap"] = {"params": cfg.get("params"), "now": now_diag.get("last"),
                              "backtest": {"dias_con_senal": bt_diag.get("signal_days", 0), "dias_con_tope": bt_diag.get("capped_days", 0)},
                              "forward": {"dias_con_senal": fw_diag.get("signal_days", 0), "dias_con_tope": fw_diag.get("capped_days", 0)}}
        with open(os.path.join(A.data, "strategies", sid + ".json"), "w") as f:
            json.dump(rec, f, ensure_ascii=False, separators=(",", ":"))
        index.append({k: rec[k] for k in ("id", "name", "status", "status_note", "family", "freq", "venue", "rule", "asof", "forward_start", "backtest", "forward",
                                          "positions_now", "signal_now", "missing")} | ({"var_cap": rec["var_cap"]} if "var_cap" in rec else {}) |
                     {"forward_cum_pct": rec["forward_curve"][-1][1] if rec["forward_curve"] else 0.0,
                      "bench_cum_pct": rec["forward_bench"][-1][1] if rec["forward_bench"] else 0.0})
        print(sid, "bt", rec["backtest"].get("cagr_pct"), "sharpe", rec["backtest"].get("sharpe"), "dd", rec["backtest"].get("maxdd_pct"),
              "trades/año", rec["backtest"].get("trades_per_year"), "| fwd días", len(fw), "| faltan", missing)
    with open(os.path.join(A.data, "strategies", "index.json"), "w") as f:
        json.dump({"generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                   "forward_start": FWD, "strategies": index}, f, ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":
    main()
