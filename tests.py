import json, subprocess, os, sys, copy, math, tempfile
W = tempfile.mkdtemp(prefix="mesa_tests_")
os.makedirs(W, exist_ok=True)
HERE = os.path.dirname(os.path.abspath(__file__))
E = [sys.executable, os.path.join(HERE, "engine.py")]
P = os.path.join(HERE, "params.json")


def w(name, obj):
    p = os.path.join(W, name)
    json.dump(obj, open(p, "w"))
    return p


def full(idea, **kw):
    """Completa una idea de prueba con los campos de pre-registro que exige el validador."""
    d = {"head": "TEST", "conviction": 3, "thesis": "prueba", "invalidation": "prueba", "charter_version": "1.5",
         "data_refs": [{"what": "test"}]}
    ac = idea.get("asset_class")
    d["venue"] = {"cfd": "Pepperstone", "fx_cfd": "Pepperstone", "crypto": "Binance"}.get(ac, "Cocos")
    if ac == "cedear" and idea.get("ccy") == "USD":
        d["d_factor"] = 1.0
    if idea.get("sleeve") == "core":
        d.update(expected_return_12m_pct=15, valuation_anchor="prueba")
    d.update(idea)
    d.update(kw)
    return d


def run(*args):
    out = os.path.join(W, "out.json")
    r = subprocess.run(E + list(args) + ["--out", out], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.load(open(out))


def close(a, b, tol=1e-6):
    return abs(a - b) <= tol * max(1, abs(b))


seed = {"asof": "2026-12-06", "inception": "2026-12-07", "initial_capital": 10000, "nav_usd": 10000, "cash_usd": 10000,
        "peak_nav": 10000, "dd_pct": 0, "regime": "NEUTRAL", "positions": [], "pending_orders": []}

# A: primera corrida, sin posiciones
pxA = {"asof": "2026-12-07", "mep": {"value": 1450.0}, "items": {"SPY": {"ccy": "USD", "closes": [{"date": "2026-12-04", "c": 728.08}], "source": "stockanalysis"}}}
oA = run("step", "--state", w("s0.json", seed), "--prices", w("pA.json", pxA), "--params", P, "--asof", "2026-12-07")
st = oA["state"]
assert st["nav_usd"] == 10000 and oA["nav"]["date"] == "2026-12-04", oA["nav"]
assert st["engine"]["bench"]["spy_base"] == 728.08
print("A ok: nav", st["nav_usd"], "bench base", st["engine"]["bench"]["spy_base"])

# B: órdenes aprobadas el 7/12
st["pending_orders"] = [
    {"idea_id": "I-QQQD", "instrument": "QQQD", "venue": "BYMA", "asset_class": "cedear", "ccy": "USD", "direction": "long", "qty": 50,
     "type": "MKT", "valid_from": "2026-12-07", "valid_until": "2026-12-10", "stop": 33, "targets": [37.5, 40], "atr": 0.6,
     "sleeve": "tactical", "strategy_tag": "us_sector_rotation", "horizon_until": "2027-01-31", "issuer": "QQQ", "broad_etf": True},
    {"idea_id": "I-LECAP", "instrument": "S30J7", "venue": "BYMA", "asset_class": "letra", "ccy": "ARS", "direction": "long", "qty": 1000000,
     "multiplier": 0.01, "type": "MKT", "valid_from": "2026-12-07", "valid_until": "2026-12-10", "stop": 105, "targets": [118],
     "sleeve": "tactical", "strategy_tag": "ar_carry_pesos", "horizon_until": "2027-03-15", "country": "AR"},
    {"idea_id": "I-US500", "instrument": "US500", "venue": "Pepperstone", "asset_class": "cfd", "ccy": "USD", "direction": "short", "qty": 0.5,
     "type": "MKT", "valid_from": "2026-12-07", "valid_until": "2026-12-10", "stop": 7500, "targets": [7000], "proxy": "SPY", "proxy_ratio": 10,
     "sleeve": "opportunistic", "strategy_tag": "hedge", "horizon_until": "2026-12-20"},
    {"idea_id": "I-GGAL", "instrument": "GGAL", "venue": "BYMA", "asset_class": "stock_ar", "ccy": "ARS", "direction": "long", "qty": 100,
     "type": "LMT", "price": 6400, "valid_from": "2026-12-07", "valid_until": "2026-12-09", "stop": 6000, "targets": [7200],
     "sleeve": "opportunistic", "strategy_tag": "ar_equity_momentum", "liquid": True, "atr": 200},
]
pxB = {"asof": "2026-12-08", "mep": {"value": 1450.0}, "items": {
    "SPY": {"ccy": "USD", "closes": [{"date": "2026-12-07", "c": 730.0}], "source": "stockanalysis"},
    "QQQD": {"ccy": "USD", "closes": [{"date": "2026-12-07", "c": 35.2}], "source": "data912"},
    "S30J7": {"ccy": "ARS", "closes": [{"date": "2026-12-07", "c": 112.6}], "source": "data912"},
    "GGAL": {"ccy": "ARS", "closes": [{"date": "2026-12-07", "c": 6500}], "source": "data912"}}}
oB = run("step", "--state", w("s1.json", st), "--prices", w("pB.json", pxB), "--params", P, "--asof", "2026-12-08")
st = oB["state"]
pos = {p["instrument"]: p for p in st["positions"]}
assert close(pos["QQQD"]["entry_px"], 35.2 * 1.002)
assert close(pos["S30J7"]["entry_px"], 112.6 * 1.0005)
assert close(pos["US500"]["entry_px"], 7300 * (1 - 0.0003)), pos["US500"]["entry_px"]
assert pos["QQQD"]["exit_policy"] == "trailing_atr" and pos["S30J7"]["exit_policy"] == "carry_hold" and pos["US500"]["exit_policy"] == "time"
q_cost = 50 * 35.2 * 1.002 * 0.006
l_not = 1000000 * 112.6 * 1.0005 * 0.01 / 1450
l_cost = l_not * (0.002 + 0.005)
c_cost = 0.0  # Pepperstone: CFD de índice sin comisión (spread en el slippage)
exp_cash = 10000 * (1 + 0.03 * 3 / 365) - (50 * 35.2 * 1.002 + q_cost) - (l_not + l_cost) - c_cost
assert close(st["cash_usd"], exp_cash, 1e-6), (st["cash_usd"], exp_cash)
assert len(st["pending_orders"]) == 1 and st["pending_orders"][0]["instrument"] == "GGAL"
assert len(oB["ledger"]) == 3
print("B ok: 3 fills, cash", round(st["cash_usd"], 2), "nav", st["nav_usd"], "gross", st["gross_pct"], "open risk", st["open_risk_pct"])

# idempotencia: misma corrida otra vez
oB2 = run("step", "--state", w("s1b.json", st), "--prices", w("pB.json", pxB), "--params", P, "--asof", "2026-12-08")
assert len(oB2["ledger"]) == 0 and oB2["state"]["nav_usd"] == st["nav_usd"], (oB2["ledger"], oB2["state"]["nav_usd"], st["nav_usd"])
print("idempotencia ok")

# C: dos sesiones nuevas: QQQD sube (trailing) y luego toca el stop; GGAL vence; MEP sube
pxC = {"asof": "2026-12-10", "mep": {"value": 1480.0}, "items": {
    "SPY": {"ccy": "USD", "closes": [{"date": "2026-12-08", "c": 735.0}, {"date": "2026-12-09", "c": 725.0}], "source": "stockanalysis"},
    "QQQD": {"ccy": "USD", "closes": [{"date": "2026-12-08", "c": 37.6}, {"date": "2026-12-09", "c": 35.7}], "source": "data912"},
    "S30J7": {"ccy": "ARS", "closes": [{"date": "2026-12-09", "c": 113.1}], "source": "data912"},
    "GGAL": {"ccy": "ARS", "closes": [{"date": "2026-12-09", "c": 6450}], "source": "data912"}}}
oC = run("step", "--state", w("s2.json", st), "--prices", w("pC.json", pxC), "--params", P, "--asof", "2026-12-10")
st = oC["state"]
cl = {c["instrument"]: c for c in oC["closed"]}
assert "QQQD" in cl and cl["QQQD"]["reason"] == "stop", oC["closed"]
assert close(cl["QQQD"]["exit_px"], 35.7 * 0.998, 1e-5)
assert "I-GGAL" in oC["expired_orders"]
up = {u["idea_id"]: u["set"] for u in oC["idea_updates"]}
assert up["I-QQQD"]["status"] == "closed" and up["I-GGAL"]["status"] == "expired"
pos = {p["instrument"]: p for p in st["positions"]}
assert "US500" in pos and pos["US500"]["financing_usd"] != 0
print("C ok: QQQD trailing stop a %.4f, R=%s, pnl=%s; GGAL vencida; Lecap upl %s USD (MEP 1450->1480); financiación CFD %.4f" % (
    cl["QQQD"]["exit_px"], cl["QQQD"]["r_multiple"], cl["QQQD"]["pnl_usd"], pos["S30J7"]["upl_usd"], pos["US500"]["financing_usd"]))

# D: cupón + amortización de AL30 (especie en pesos, paga USD) y vencimiento de la Lecap
st["positions"].append({"pos_id": "I-AL30", "idea_id": "I-AL30", "instrument": "AL30", "venue": "BYMA", "asset_class": "bond", "ccy": "ARS", "direction": "long",
                        "qty": 10000, "qty_init": 10000, "multiplier": 0.01, "entry_px": 84490, "entry_date": "2026-12-01", "fx_entry": 1 / 1450,
                        "entry_costs_usd": 30, "stop": 70000, "init_stop": 70000, "targets": [95000], "exit_policy": "t1_be", "hw": 84490, "lw": 84490,
                        "risk_init_usd": 10000 * (84490 - 70000) * 0.01 / 1450, "realized_usd": 0, "financing_usd": 0, "exit_qty": 0, "exit_value": 0,
                        "last_eval": "2026-12-01", "last_px": 84490, "last_date": "2026-12-01", "sleeve": "tactical", "lot": 1})
cash0 = st["cash_usd"]
ev = [{"type": "coupon", "instrument": "AL30", "date": "2027-01-09", "cash_per_unit": 0.00375, "ccy": "USD", "source": "prospecto"},
      {"type": "amortization", "instrument": "AL30", "date": "2027-01-09", "cash_per_unit": 0.04, "ccy": "USD", "source": "prospecto"}]
pxD = {"asof": "2027-01-11", "mep": {"value": 1500.0}, "items": {"AL30": {"ccy": "ARS", "closes": [{"date": "2027-01-08", "c": 85000}], "source": "data912"}}}
oD = run("step", "--state", w("s3.json", st), "--prices", w("pD.json", pxD), "--events", w("eD.json", ev), "--params", P, "--asof", "2027-01-11")
st = oD["state"]
flows = [l for l in oD["ledger"] if l["reason"] in ("coupon", "amortization")]
assert len(flows) == 2 and close(sum(l["net_usd"] for l in flows), 437.5), flows
oD2 = run("step", "--state", w("s3b.json", st), "--prices", w("pD.json", pxD), "--events", w("eD.json", ev), "--params", P, "--asof", "2027-01-11")
assert not [l for l in oD2["ledger"] if l["reason"] in ("coupon", "amortization")], "evento aplicado dos veces"
print("D ok: cupón+amortización AL30 = USD %.2f, sin doble aplicación" % sum(l["net_usd"] for l in flows))

# E: t1_be: parcial en T1, stop a break-even, salida del resto en BE
st2 = copy.deepcopy(seed)
st2["pending_orders"] = [{"idea_id": "I-GD", "instrument": "GD35D", "venue": "BYMA", "asset_class": "bond", "ccy": "USD", "direction": "long", "qty": 4000,
                          "multiplier": 0.01, "type": "MKT", "valid_from": "2026-12-07", "valid_until": "2026-12-10", "stop": 70, "targets": [80, 85],
                          "sleeve": "tactical", "strategy_tag": "ar_hd_duration", "horizon_until": "2027-03-01", "lot": 1}]
pxE = {"asof": "2026-12-14", "mep": {"value": 1450.0}, "items": {"GD35D": {"ccy": "USD", "source": "data912", "closes": [
    {"date": "2026-12-07", "c": 75.0}, {"date": "2026-12-08", "c": 80.5}, {"date": "2026-12-09", "c": 78.0}, {"date": "2026-12-10", "c": 75.0}]}}}
oE = run("step", "--state", w("s4.json", st2), "--prices", w("pE.json", pxE), "--params", P, "--asof", "2026-12-14")
reasons = [l["reason"] for l in oE["ledger"]]
assert reasons == ["entry", "target1", "breakeven"], reasons
print("E ok: secuencia", reasons, "R final", oE["closed"][0]["r_multiple"])

# F: sizing
stF = oA["state"]
ideaF = {"id": "I-NAS", "instrument": "NAS100", "asset_class": "cfd", "ccy": "USD", "direction": "long", "entry": {"type": "MKT", "price": 25000},
         "stop": 24250, "targets": [26500], "atr": 300, "lot": 0.1, "sleeve": "opportunistic", "strategy_tag": "macro_trend", "horizon_days": 15, "adv_usd": 1e9, "broad_etf": True}
sF = run("size", "--state", w("sF.json", stF), "--idea", w("iF.json", full(ideaF)), "--params", P, "--regime", "NEUTRAL")
assert sF["ok"], sF
ideaG = {"id": "I-AMZN", "instrument": "AMZND", "asset_class": "cedear", "ccy": "USD", "direction": "long", "entry": {"type": "LMT", "price": 1.86},
         "stop": 1.80, "targets": [1.93], "atr": 0.03, "sleeve": "opportunistic", "strategy_tag": "us_technical_breakout", "horizon_days": 7, "adv_usd": 130000}
sG = run("size", "--state", w("sF.json", stF), "--idea", w("iG.json", full(ideaG)), "--params", P, "--regime", "NEUTRAL")
hur = [c for c in sG["checks"] if c["name"] == "hurdle_costos"][0]
assert not sG["ok"] and not hur["ok"], sG
print("F ok: NAS100 CFD qty %s (límite: %s, riesgo %.2f%%); AMZND swing rechazada por costos (%.2f%% ida y vuelta vs movimiento %.2f%%)" % (
    sF["qty"], sF["binding_constraint"], sF["risk_pct"], sG["rt_cost_pct"], hur["value"] * 100))
cF = run("check", "--state", w("sB.json", oB["state"]), "--params", P)
print("   check:", [(r["name"], r["status"]) for r in cF["limits"]][:5])

# G: replay de una idea rechazada con dos políticas
path = [{"date": "2026-12-%02d" % d, "c": c} for d, c in zip(range(7, 22), [100, 102, 104, 103, 107, 110, 108, 112, 115, 111, 109, 113, 117, 116, 114])]
ideaR = {"id": "I-R", "instrument": "XYZ", "asset_class": "cedear", "ccy": "USD", "direction": "long", "entry": {"type": "MKT"}, "stop": 96,
         "targets": [108, 116], "atr": 2.0, "created_at": "2026-12-07", "horizon_days": 30, "strategy_tag": "us_technical_breakout"}
rA = run("replay", "--idea", w("iR.json", ideaR), "--path", w("path.json", path), "--params", P)
rB = run("replay", "--idea", w("iR.json", ideaR), "--path", w("path.json", path), "--params", P, "--policy", "t1_be")
rC = run("replay", "--idea", w("iR.json", ideaR), "--path", w("path.json", path), "--params", P, "--policy", "target_full")
print("G ok: replay trailing:", rA["status"], rA.get("reason"), rA.get("r_multiple"), "| t1_be:", rB["status"], rB.get("reason"), rB.get("r_multiple"), "| target_full:", rC["status"], rC.get("reason"), rC.get("r_multiple"))

# H: tendencia + shadow
import random
random.seed(7)
def walk(n, mu, sig, start):
    c, rows = start, []
    for i in range(n):
        c *= math.exp(random.gauss(mu, sig))
        rows.append({"date": "2025-%02d-%02d" % (1 + i // 28 % 12, 1 + i % 28) if False else str(__import__("datetime").date(2025, 12, 1) + __import__("datetime").timedelta(weeks=i - n)), "c": round(c, 4)})
    return rows
hist = {"SPY": walk(60, 0.004, 0.02, 500), "QQQ": walk(60, 0.005, 0.03, 400), "IWM": walk(60, -0.002, 0.03, 200), "EEM": walk(60, 0.002, 0.025, 40),
        "GLD": walk(60, 0.006, 0.02, 180), "TLT": walk(60, -0.004, 0.02, 100), "BTC": walk(60, 0.01, 0.08, 40000)}
tr = run("trend", "--hist", w("hist.json", hist), "--params", P, "--freq", "weekly")
print("H trend weights:", tr["weights"], "cash", tr["cash_weight"])
pxS = {"asof": "2026-12-07", "items": {k: {"ccy": "USD", "closes": [v[-1]], "source": "test"} for k, v in hist.items()}}
sh = run("shadow", "--prices", w("pS.json", pxS), "--targets", w("tS.json", {"rebalance": True, "weights": tr["weights"], "meta": tr["meta"], "rule": tr["rule"]}),
         "--params", P, "--asof", "2026-12-07", "--name", "trend")
bkS = sh["book"]
assert close(bkS["nav_usd"], 10000 - bkS["costs_usd"], 1e-3), (bkS["nav_usd"], bkS["costs_usd"])
pxS2 = {"asof": "2026-12-10", "items": {k: {"ccy": "USD", "closes": [{"date": "2026-12-09", "c": v[-1]["c"] * 1.02}], "source": "test"} for k, v in hist.items()}}
sh2 = run("shadow", "--book", w("bS.json", bkS), "--prices", w("pS2.json", pxS2), "--params", P, "--asof", "2026-12-10")
print("H ok: shadow nav %s -> %s, costos %.2f, trades %d" % (bkS["nav_usd"], sh2["book"]["nav_usd"], bkS["costs_usd"], len(sh["trades"])))
ca = run("carry", "--inputs", w("ci.json", {"ticker": "S30J7", "tem_monthly": 0.022, "exp_deval_monthly": 0.01, "rp_change_4w_bp": 40}), "--params", P)
assert ca["on"] and ca["weights"] == {"S30J7": 1.0}
print("carry ok:", ca["spread_monthly"], ca["on"])
# M. carry_v2: tasa real e inflación breakeven
base = {"ticker": "S30J7", "tem_monthly": 0.022, "exp_deval_monthly": 0.01, "rp_change_4w_bp": 40}
m1 = run("carry", "--inputs", w("m1.json", dict(base, exp_infl_monthly=0.025)), "--params", P)
assert not m1["on"] and not m1["real_ok"] and m1["real_rate_monthly"] < 0, m1  # spread USD ok pero tasa real negativa: no carry
m2 = run("carry", "--inputs", w("m2.json", dict(base, exp_infl_monthly=0.015, cer_ticker="TZXY7", cer_real_monthly=0.004)), "--params", P)
assert m2["on"] and m2["choice"] == "fija" and m2["weights"] == {"S30J7": 1.0}, m2  # breakeven 1,79% > 1,5% + margen: fija
m3 = run("carry", "--inputs", w("m3.json", dict(base, exp_infl_monthly=0.018, cer_ticker="TZXY7", cer_real_monthly=0.004)), "--params", P)
assert m3["choice"] == "cer" and m3["weights"] == {"TZXY7": 1.0} and m3["on"], m3  # inflación esperada >= breakeven - margen: CER
assert abs(m3["spread_monthly"] - ((1.004 * 1.018 - 1) - 0.01)) < 1e-5
m4 = run("carry", "--inputs", w("m4.json", base), "--params", P)
assert m4["on"] and m4["warnings"], m4  # sin inflación: regla en USD y advertencia
# N. carry_v3: referencia independiente, control de mercado, costo por mes y freno cambiario
v3b = dict(base, tem_monthly=0.0223, exp_infl_monthly=0.01774, exp_deval_ref=0.0158, exp_deval_market=0.021, rt_cost_pct=1.9, months_to_maturity=4.7, rp_change_4w_bp=-16)
n1 = run("carry", "--inputs", w("n1.json", dict(v3b, fx_chg_20d=0.045)), "--params", P)
assert n1["rule_version"] == "carry_v3" and not n1["on"] and not n1["fx_ok"] and n1["spread_market"] > 0, n1  # dólar +4,5% en 20 ruedas: no
n2 = run("carry", "--inputs", w("n2.json", dict(v3b, fx_chg_20d=0.01, exp_deval_ref=0.012)), "--params", P)
assert n2["on"] and abs(n2["hurdle_monthly"] - (0.019 / 4.7 + 0.0025)) < 1e-5, n2
n3 = run("carry", "--inputs", w("n3.json", dict(v3b, fx_chg_20d=0.01, exp_deval_ref=0.012, exp_deval_market=0.025)), "--params", P)
assert not n3["on"] and n3["spread_market"] < 0, n3  # rinde menos que la devaluación que descuenta el mercado: no
# O. núcleo sistemático: orden por nocional, sin stop, fuera de los topes de los satélites
st0 = {"nav_usd": 10000, "cash_usd": 10000, "regime": "NEUTRAL", "positions": [], "pending_orders": [], "exposures_pct": {}, "gross_pct": 0, "mep": 1600}
core = {"id": "20261209-CIO-01", "head": "CIO", "sleeve": "systematic", "strategy_tag": "systematic_core", "instrument": "US500", "asset_class": "cfd",
        "venue": "Exness", "margin_class": "index_us", "direction": "long", "ccy": "USD", "entry": {"type": "MKT", "price": 6800}, "multiplier": 1, "lot": 0.01,
        "rule_signal": {"strategy_id": "lrs_v1", "signal": 0.75}, "target_notional_pct": 75}
o1 = run("size", "--state", w("o_st.json", st0), "--idea", w("o_core.json", core), "--params", P, "--regime", "NEUTRAL")
assert o1["ok"] and abs(o1["notional_pct"] - 75) < 0.5 and o1["binding_constraint"] == "nocional_objetivo", o1
st1 = dict(st0, pending_orders=[dict(core, qty=o1["qty"], price=6800)])
o2 = run("size", "--state", w("o_st1.json", st1), "--idea", w("o_core2.json", dict(core, id="20261209-CIO-02", instrument="USTEC", entry={"type": "MKT", "price": 24000})), "--params", P, "--regime", "NEUTRAL")
assert o2["ok"] and abs(o2["notional_pct"] - 75) < 2.5, o2
o3 = run("size", "--state", w("o_st2.json", dict(st1, pending_orders=st1["pending_orders"] + [dict(core, instrument="USTEC", qty=o2["qty"], price=24000)])),
         "--idea", w("o_core3.json", dict(core, id="20261209-CIO-03", instrument="US30")), "--params", P, "--regime", "NEUTRAL")
assert o3["binding_constraint"] == "tope_nucleo" and o3["qty"] < 0.01 + 1e-9, o3  # el tope de 150% ya está usado
bad = run("validate", "--idea", w("o_bad.json", dict(core, rule_signal=None)), "--params", P)
assert not bad["ok"], bad
print("O ok: núcleo sistemático %s%% + %s%% del NAV, tope de 150%% respetado" % (o1["notional_pct"], o2["notional_pct"]))
print("N ok: carry_v3 freno cambiario, mínimo %.4f, control de mercado" % n2["hurdle_monthly"])
print("M ok: carry_v2 tasa real %s / fija %s / CER %s / sin dato %s" % (m1["real_rate_monthly"], m2["breakeven_infl_monthly"], m3["choice"], m4["warnings"][0][:30]))
ind = run("indicators", "--closes", w("cl.json", hist["SPY"]), "--freq", "weekly")
print("indicators ok:", {k: ind[k] for k in ("n_obs", "sma_long", "mom_12_1", "vol_ann", "trend_on")})
print("TODOS LOS TESTS OK")

# I: sizing secuencial con órdenes pendientes
stI = copy.deepcopy(oA["state"])
ideaI = {"id": "I-SPYD", "instrument": "SPYD", "asset_class": "cedear", "ccy": "USD", "direction": "long", "entry": {"type": "LMT", "price": 30.0},
         "stop": 27.0, "targets": [36.0], "atr": 0.5, "sleeve": "core", "strategy_tag": "us_quality_compounder", "issuer": "SPY", "broad_etf": True,
         "target_weight_pct": 30, "horizon_days": 365, "adv_usd": 5e6}
s1 = run("size", "--state", w("sI.json", stI), "--idea", w("iI.json", full(ideaI)), "--params", P, "--regime", "NEUTRAL")
stI["pending_orders"].append({"idea_id": "I-SPYD", "instrument": "SPYD", "asset_class": "cedear", "ccy": "USD", "direction": "long", "qty": s1["qty"],
                              "type": "LMT", "price": 30.0, "stop": 27.0, "sleeve": "core", "issuer": "SPY"})
s2 = run("size", "--state", w("sI2.json", stI), "--idea", w("iI.json", full(ideaI)), "--params", P, "--regime", "NEUTRAL")
assert s2["qty"] < s1["qty"], (s1["qty"], s2["qty"])
print("I ok: segunda aprobación del mismo emisor limitada %s -> %s (límite %s)" % (s1["qty"], s2["qty"], s2["binding_constraint"]))
print("TODOS LOS TESTS OK (incl. I)")

# J: costos por venue y apalancamiento
idea_us = {"instrument": "SPYD", "asset_class": "cedear", "ccy": "USD", "venue": "Cocos", "direction": "long", "entry": {"price": 30}, "targets": [33], "horizon_days": 20}
cj = run("cost", "--idea", w("cj.json", idea_us), "--params", P)
print("J costos ida y vuelta (20 días):", [(x["venue"], x["asset_class"], x["rt_cost_pct"]) for x in cj["alternatives_by_venue"]][:8])
print("   CEDEAR en Cocos: %.2f%%" % cj["rt_cost_pct"])
for hd in (20, 90, 365):
    cfd_x = run("cost", "--idea", w("cx.json", {**idea_us, "asset_class": "cfd", "venue": "Exness", "horizon_days": hd}), "--params", P)["rt_cost_pct"]
    cfd_p = run("cost", "--idea", w("cp.json", {**idea_us, "asset_class": "cfd", "venue": "Pepperstone", "horizon_days": hd}), "--params", P)["rt_cost_pct"]
    print("   %3d días: CFD Exness %.3f%% | CFD Pepperstone %.3f%% | CEDEAR Cocos %.3f%%" % (hd, cfd_x, cfd_p, cj["rt_cost_pct"]))
lec = run("cost", "--idea", w("cl2.json", {"instrument": "S30J7", "asset_class": "letra", "ccy": "ARS", "venue": "Cocos", "entry": {"price": 112}, "targets": [120], "horizon_days": 120}), "--params", P)
lecb = run("cost", "--idea", w("cl3.json", {"instrument": "S30J7", "asset_class": "letra", "ccy": "ARS", "venue": "Balanz", "entry": {"price": 112}, "targets": [120], "horizon_days": 120}), "--params", P)
print("   Lecap 120 días: Cocos %.3f%% | Balanz %.3f%%" % (lec["rt_cost_pct"], lecb["rt_cost_pct"]))
ideaN = {"id": "I-USTEC", "instrument": "USTEC", "asset_class": "cfd", "ccy": "USD", "venue": "Exness", "margin_class": "index_us", "direction": "long",
         "entry": {"price": 25000}, "stop": 24250, "targets": [26500], "atr": 300, "lot": 0.01, "sleeve": "opportunistic", "strategy_tag": "macro_trend",
         "horizon_days": 15, "adv_usd": 1e9, "broad_etf": True}
sN = run("size", "--state", w("sF.json", oA["state"]), "--idea", w("iN.json", full(ideaN)), "--params", P, "--regime", "NEUTRAL")
assert sN["ok"], sN
print("   USTEC Exness lote 0,01: qty %s, nocional USD %s, riesgo %.2f%%, límite %s" % (sN["qty"], sN["notional_usd"], sN["risk_pct"], sN["binding_constraint"]))
print("TODOS LOS TESTS OK (incl. J)")

# K: validador de ideas (charter v1.4-1.5: especie D, lados, unidades)
pxK = {"asof": "2026-12-04", "mep": {"value": 1660.57}, "items": {"MSFTD": {"ccy": "USD", "source": "data912", "closes": [{"date": "2026-12-04", "c": 15.90}]}}}
baseK = full({"id": "K-MSFT", "instrument": "MSFTD", "asset_class": "cedear", "ccy": "USD", "direction": "long", "sleeve": "core",
              "strategy_tag": "us_quality_compounder", "entry": {"type": "LMT", "price": 14.67}, "stop": 12.83, "targets": [18.67, 20.0],
              "atr": 0.52, "horizon_days": 365, "adv_usd": 5e5, "d_factor": 1.06, "underlying": {"entry": 440, "stop": 385, "ratio": 30}})
vK1 = run("validate", "--idea", w("vk1.json", baseK), "--params", P, "--prices", w("pk.json", pxK))
assert not vK1["ok"] and any("subyacente" in e for e in vK1["errors"]), vK1
okK = dict(baseK, entry={"type": "LMT", "price": 15.55}, stop=13.60, targets=[19.79, 21.2])
vK2 = run("validate", "--idea", w("vk2.json", okK), "--params", P, "--prices", w("pk.json", pxK))
assert vK2["ok"], vK2
vK3 = run("validate", "--idea", w("vk3.json", dict(okK, stop=16.0)), "--params", P)
assert not vK3["ok"] and any("stop < entrada" in e for e in vK3["errors"]), vK3
vK4 = run("validate", "--idea", w("vk4.json", dict(okK, entry={"type": "LMT", "price": 26280.0}, stop=24000.0, targets=[33000.0], underlying={})), "--params", P, "--prices", w("pk.json", pxK))
assert not vK4["ok"] and any("unidades" in e for e in vK4["errors"]), vK4
vK5 = run("validate", "--idea", w("vk5.json", {k: v for k, v in okK.items() if k != "d_factor"}), "--params", P)
assert not vK5["ok"] and any("d_factor" in e for e in vK5["errors"]), vK5
sK = run("size", "--state", w("sK.json", oA["state"]), "--idea", w("vk1.json", baseK), "--params", P, "--regime", "NEUTRAL", "--prices", w("pk.json", pxK))
assert not sK["ok"] and [c for c in sK["checks"] if c["name"] == "validacion"][0]["ok"] is False, sK
print("K ok: validador frena MSFTD mal convertida (%s), stop del lado equivocado, error de unidades y falta de d_factor" % vK1["computed"].get("entry_from_underlying"))


# L: fills y salidas con OHLC (intradía conservador)
def stepL(order, bars, asof):
    st = copy.deepcopy(oA["state"])
    st["positions"], st["pending_orders"] = [], [order]
    px = {"asof": asof, "mep": {"value": 1450.0}, "items": {"TST": {"ccy": "USD", "source": "t", "closes": bars}}}
    return run("step", "--state", w("sL.json", st), "--prices", w("pL.json", px), "--params", P, "--asof", asof)

ordL = {"idea_id": "L1", "instrument": "TST", "asset_class": "cfd", "venue": "Exness", "ccy": "USD", "direction": "long", "side": "BUY", "qty": 1,
        "multiplier": 1, "lot": 1, "type": "LMT", "price": 100.0, "valid_from": "2026-12-07", "valid_until": "2026-12-11", "stop": 95.0,
        "targets": [110.0], "strategy_tag": "us_mean_reversion", "horizon_until": "2027-01-30", "margin_class": "index_us"}
slipL = 0.0003
o1 = stepL(ordL, [{"date": "2026-12-07", "o": 103, "h": 104, "l": 99.5, "c": 102}, {"date": "2026-12-08", "o": 101, "h": 111, "l": 94, "c": 105}], "2026-12-08")
r1 = [(l["reason"], round(l["px"], 4)) for l in o1["ledger"]]
assert r1 == [("entry", 100.0), ("stop", round(95 * (1 - slipL), 4))], r1
o2 = stepL(ordL, [{"date": "2026-12-07", "o": 98, "h": 99, "l": 97, "c": 98.5}, {"date": "2026-12-08", "o": 112, "h": 113, "l": 111, "c": 112}], "2026-12-08")
r2 = [(l["reason"], round(l["px"], 4)) for l in o2["ledger"]]
assert r2 == [("entry", 98.0), ("target", 112.0)], r2
o3 = stepL(dict(ordL, type="MKT", price=None, qty=2, stop=96.0, targets=[105.0, 115.0], strategy_tag="rates_duration"),
           [{"date": "2026-12-07", "o": 100, "h": 101, "l": 99, "c": 100.5}, {"date": "2026-12-08", "o": 101, "h": 106, "l": 100.5, "c": 104},
            {"date": "2026-12-09", "o": 103, "h": 116, "l": 102, "c": 114}], "2026-12-09")
r3 = [(l["reason"], l["qty"], round(l["px"], 4)) for l in o3["ledger"]]
assert r3 == [("entry", 2.0, round(100 * (1 + slipL), 4)), ("target1", 1.0, 105.0), ("target2", 1.0, 115.0)], r3
o4 = stepL(dict(ordL, stop=97.0), [{"date": "2026-12-07", "o": 101, "h": 102, "l": 96, "c": 98}], "2026-12-07")
r4 = [(l["reason"], round(l["px"], 4)) for l in o4["ledger"]]
assert r4 == [("entry", 100.0), ("stop", round(97 * (1 - slipL), 4))], r4
print("L ok: OHLC -> límite tocado, gap a favor, T1/T2 parciales y stop el mismo día:", r1, r2, r3, r4)
print("TODOS LOS TESTS OK (incl. K, L, M, N y O)")
