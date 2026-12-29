import json, subprocess, os, sys, copy, math, tempfile
W = tempfile.mkdtemp(prefix="mesa_tests_")
os.makedirs(W, exist_ok=True)
HERE = os.path.dirname(os.path.abspath(__file__))
E = [sys.executable, os.path.join(HERE, "engine.py")]
P = os.path.join(HERE, "params.json")
# Núcleo con CFD a 1,5x (lrs_v1/lrs_v2, hasta el 2026-12-20): sus pruebas usan el tope anterior de 150% del NAV
_p15 = json.load(open(P))
_p15["limits"]["max_systematic_notional"] = 1.5
P15 = os.path.join(W, "params_tope150.json")
json.dump(_p15, open(P15, "w"))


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
o1 = run("size", "--state", w("o_st.json", st0), "--idea", w("o_core.json", core), "--params", P15, "--regime", "NEUTRAL")
assert o1["ok"] and abs(o1["notional_pct"] - 75) < 0.5 and o1["binding_constraint"] == "nocional_objetivo", o1
st1 = dict(st0, pending_orders=[dict(core, qty=o1["qty"], price=6800)])
o2 = run("size", "--state", w("o_st1.json", st1), "--idea", w("o_core2.json", dict(core, id="20261209-CIO-02", instrument="USTEC", entry={"type": "MKT", "price": 24000})), "--params", P15, "--regime", "NEUTRAL")
assert o2["ok"] and abs(o2["notional_pct"] - 75) < 2.5, o2
o3 = run("size", "--state", w("o_st2.json", dict(st1, pending_orders=st1["pending_orders"] + [dict(core, instrument="USTEC", qty=o2["qty"], price=24000)])),
         "--idea", w("o_core3.json", dict(core, id="20261209-CIO-03", instrument="US30")), "--params", P15, "--regime", "NEUTRAL")
assert o3["binding_constraint"] == "tope_nucleo" and o3["qty"] < 0.01 + 1e-9, o3  # el tope de 150% ya está usado
bad = run("validate", "--idea", w("o_bad.json", dict(core, rule_signal=None)), "--params", P15)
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


# P-T: motor 1.5 (núcleo sin riesgo a stop ni concentración por emisor, size neto, país por instrumento, barras provisorias)
def bars_spy(days, base=600.0):
    return [{"date": d, "o": base + i, "h": base + i + 3, "l": base + i - 3, "c": base + i + 1} for i, d in enumerate(days)]

stP = copy.deepcopy(seed)
coreP = {"sleeve": "systematic", "strategy_tag": "systematic_core", "asset_class": "cfd", "venue": "Exness", "margin_class": "index_us", "ccy": "USD",
         "direction": "long", "type": "MKT", "valid_from": "2026-12-14", "valid_until": "2026-12-16", "rule_signal": {"strategy_id": "lrs_v2", "signal": 0.75},
         "issuer": "US500", "broad_etf": True, "lot": 0.01}
stP["pending_orders"] = [dict(coreP, idea_id="P-US500", instrument="US500", proxy="SPY.US", proxy_ratio=10, qty=1.25),
                         dict(coreP, idea_id="P-USTEC", instrument="USTEC", proxy="QQQ.US", proxy_ratio=40, qty=0.25, issuer="USTEC")]
pxP = {"asof": "2026-12-15", "mep": {"value": 1450.0}, "items": {
    "SPY.US": {"ccy": "USD", "source": "t", "closes": bars_spy(["2026-12-11", "2026-12-14"])},
    "QQQ.US": {"ccy": "USD", "source": "t", "closes": bars_spy(["2026-12-11", "2026-12-14"], 620.0)}}}
oP = run("step", "--state", w("sP.json", stP), "--prices", w("pP.json", pxP), "--params", P15, "--asof", "2026-12-15")
stP = oP["state"]
assert len(stP["positions"]) == 2 and stP["open_risk_pct"] == 0, (stP["open_risk_pct"], stP["positions"])
assert "US500" not in stP["exposures_pct"]["by_issuer"] and stP["exposures_pct"]["by_sleeve"]["systematic"] > 130, stP["exposures_pct"]
ckP = {r["name"]: r for r in run("check", "--state", w("sP2.json", stP), "--params", P15)["limits"]}
assert ckP["riesgo_abierto_total_pct"]["status"] == "ok" and not [k for k in ckP if k.startswith("emisor:US")], ckP
satP = {"id": "P-GLD", "instrument": "XAUUSD", "asset_class": "cfd", "ccy": "USD", "venue": "Exness", "margin_class": "metal", "direction": "long",
        "entry": {"type": "MKT", "price": 2600}, "stop": 2500, "targets": [2800], "atr": 30, "lot": 0.01, "multiplier": 1, "sleeve": "tactical",
        "strategy_tag": "commodity_trend", "horizon_days": 30, "adv_usd": 1e9}
sP = run("size", "--state", w("sP3.json", stP), "--idea", w("iP.json", full(satP)), "--params", P15, "--regime", "NEUTRAL")
assert sP["qty"] > 0 and sP["binding_constraint"] != "riesgo_abierto_total", sP
print("P ok: núcleo al %.0f%% sin riesgo a stop (riesgo abierto %s%%) ni emisor; satélite qty %s (límite %s)" % (
    stP["exposures_pct"]["by_sleeve"]["systematic"], stP["open_risk_pct"], sP["qty"], sP["binding_constraint"]))

# Q: size del núcleo neto de la posición existente
us = next(x for x in stP["positions"] if x["instrument"] == "US500")
held_pct = us["qty"] * 6000 / stP["nav_usd"] * 100
ideaQ = {"id": "Q-US500", "head": "CIO", "sleeve": "systematic", "strategy_tag": "systematic_core", "instrument": "US500", "asset_class": "cfd", "venue": "Exness",
         "margin_class": "index_us", "direction": "long", "ccy": "USD", "entry": {"type": "MKT", "price": 6000}, "multiplier": 1, "lot": 0.01,
         "rule_signal": {"strategy_id": "lrs_v2", "signal": 0.75}}
q1 = run("size", "--state", w("sQ.json", stP), "--idea", w("iQ.json", dict(ideaQ, target_notional_pct=round(held_pct, 2))), "--params", P15, "--regime", "NEUTRAL")
assert q1["accion"] == "nada" and q1["qty"] == 0 and not q1["ok"], q1
q2 = run("size", "--state", w("sQ.json", stP), "--idea", w("iQ2.json", dict(ideaQ, target_notional_pct=round(held_pct + 5, 2))), "--params", P15, "--regime", "NEUTRAL")
assert q2["ok"] and q2["accion"] == "comprar" and abs(q2["notional_pct"] - 5) < 0.7, q2
q3 = run("size", "--state", w("sQ.json", stP), "--idea", w("iQ3.json", dict(ideaQ, target_notional_pct=round(held_pct - 10, 2))), "--params", P15, "--regime", "NEUTRAL")
assert q3["accion"] == "reducir" and abs(q3["reducir_qty"] * 6000 / stP["nav_usd"] * 100 - 10) < 0.7 and q3["qty"] == 0, q3
print("Q ok: núcleo neto: igual al objetivo -> nada; +5 pp -> compra %s%%; -10 pp -> reducir %s" % (q2["notional_pct"], q3["reducir_qty"]))

# R: riesgo Argentina por instrumento (bono vía Cocos sin country)
stR = copy.deepcopy(seed)
stR["pending_orders"] = [{"idea_id": "R-GD35", "instrument": "GD35D", "venue": "Cocos", "asset_class": "bond", "ccy": "USD", "direction": "long", "qty": 10000,
                          "multiplier": 0.01, "type": "MKT", "valid_from": "2026-12-07", "valid_until": "2026-12-10", "stop": 50, "targets": [90],
                          "sleeve": "core", "strategy_tag": "ar_hd_duration", "horizon_until": "2027-12-01", "issuer": "Soberano AR"}]
pxR = {"asof": "2026-12-08", "mep": {"value": 1450.0}, "items": {"GD35D": {"ccy": "USD", "source": "t", "closes": [{"date": "2026-12-07", "c": 70.0}]}}}
stR = run("step", "--state", w("sR.json", stR), "--prices", w("pR.json", pxR), "--params", P, "--asof", "2026-12-08")["state"]
ckR = {r["name"]: r for r in run("check", "--state", w("sR2.json", stR), "--params", P)["limits"]}
assert ckR["riesgo_argentina_pct"]["status"] == "breach" and ckR["riesgo_argentina_pct"]["value"] > 60, ckR["riesgo_argentina_pct"]
ideaR2 = {"id": "R-AL30", "instrument": "AL30D", "asset_class": "bond", "ccy": "USD", "direction": "long", "entry": {"type": "LMT", "price": 60},
          "stop": 55, "targets": [70], "atr": 1, "multiplier": 0.01, "sleeve": "tactical", "strategy_tag": "ar_hd_duration", "horizon_days": 90, "adv_usd": 1e8}
sR = run("size", "--state", w("sR3.json", stR), "--idea", w("iR2.json", full(ideaR2)), "--params", P, "--regime", "NEUTRAL")
assert sR["binding_constraint"] == "riesgo_argentina" and sR["qty"] == 0, sR
print("R ok: GD35D vía Cocos cuenta como Argentina (%.0f%%, breach) y frena otra idea AR" % ckR["riesgo_argentina_pct"]["value"])

# S: barras provisorias: sólo marcan; la oficial llena, saca y vence
ordS = dict(ordL, type="MKT", price=None, stop=95.0, targets=[130.0], valid_until="2026-12-08")
stS = copy.deepcopy(oA["state"])
stS["positions"], stS["pending_orders"] = [], [ordS]
pxS1 = {"asof": "2026-12-08", "mep": {"value": 1450.0}, "items": {"TST": {"ccy": "USD", "source": "t", "closes": [
    {"date": "2026-12-07", "o": 100, "h": 101, "l": 99, "c": 100}, {"date": "2026-12-08", "o": 100, "h": 100, "l": 97, "c": 97, "provisional": True}]}}}
oS1 = run("step", "--state", w("sS.json", stS), "--prices", w("pS1.json", dict(pxS1, items={"TST": {"ccy": "USD", "source": "t", "closes": pxS1["items"]["TST"]["closes"][1:]}})),
          "--params", P, "--asof", "2026-12-08")
assert not oS1["ledger"] and len(oS1["state"]["pending_orders"]) == 1 and not oS1["expired_orders"], (oS1["ledger"], oS1["expired_orders"])
pxS2 = {"asof": "2026-12-09", "mep": {"value": 1450.0}, "items": {"TST": {"ccy": "USD", "source": "t", "closes": [
    {"date": "2026-12-08", "o": 98, "h": 99, "l": 94, "c": 97}]}}}
oS2 = run("step", "--state", w("sS2.json", oS1["state"]), "--prices", w("pS2.json", pxS2), "--params", P, "--asof", "2026-12-09")
rS = [(l["reason"], round(l["px"], 4)) for l in oS2["ledger"]]
assert rS == [("entry", round(98 * (1 + slipL), 4)), ("stop", round(95 * (1 - slipL), 4))], rS
stS3 = copy.deepcopy(oA["state"])
stS3["positions"], stS3["pending_orders"] = [], [dict(ordS, valid_until="2026-12-10")]
oS3 = run("step", "--state", w("sS3.json", stS3), "--prices", w("pS3.json", {"asof": "2026-12-08", "mep": {"value": 1450.0}, "items": {"TST": {"ccy": "USD", "source": "t", "closes": [
    {"date": "2026-12-07", "o": 100, "h": 101, "l": 99, "c": 100}]}}}), "--params", P, "--asof", "2026-12-08")
pos3 = oS3["state"]["positions"][0]
oS4 = run("step", "--state", w("sS4.json", oS3["state"]), "--prices", w("pS4.json", pxS1), "--params", P, "--asof", "2026-12-08")
assert not oS4["closed"] and oS4["state"]["positions"][0]["last_eval"] == pos3["last_eval"] and oS4["state"]["positions"][0]["last_px"] == 97, oS4["closed"]
oS5 = run("step", "--state", w("sS5.json", oS4["state"]), "--prices", w("pS5.json", pxS2), "--params", P, "--asof", "2026-12-09")
assert [c["reason"] for c in oS5["closed"]] == ["stop"], oS5["closed"]
print("S ok: provisoria sin fill, sin salida y sin vencimiento (marca a %s); con la oficial: %s y stop al día siguiente" % (oS4["state"]["positions"][0]["last_px"], rS))

# T: carry_v3 sin exp_deval_monthly y emisor de ETF amplio con su límite de 35%
t1 = run("carry", "--inputs", w("t1.json", {k: v for k, v in dict(v3b, fx_chg_20d=0.01, exp_deval_ref=0.012).items() if k != "exp_deval_monthly"}), "--params", P)
assert t1["on"] == n2["on"] and t1["spread_ref"] == n2["spread_ref"] and any("exp_deval_monthly" in x for x in t1["warnings"]), t1
stT = copy.deepcopy(stR)
for x in stT["positions"]:
    x.update(issuer="SPY", broad_etf=True, country="US")
stT = run("step", "--state", w("sT0.json", stT), "--prices", w("pR.json", pxR), "--params", P, "--asof", "2026-12-08")["state"]
ckT = {r["name"]: r for r in run("check", "--state", w("sT.json", stT), "--params", P)["limits"]}
assert ckT["emisor:SPY"]["limit"] == 35.0 and ckT["riesgo_argentina_pct"]["value"] == 0, ckT
print("T ok: carry_v3 sin exp_deval_monthly (misma señal), límite de ETF amplio en check")
print("TODOS LOS TESTS OK (incl. P, Q, R, S y T)")


# U-W: motor 1.6 (cripto desde el día UTC siguiente, carry_v4, NAV sin interés y SPY desde la primera apertura)
stU = copy.deepcopy(oA["state"])
ordU = {"idea_id": "U-BTC", "instrument": "BTC", "venue": "Binance", "asset_class": "crypto", "ccy": "USD", "direction": "long", "side": "BUY", "qty": 0.01,
        "multiplier": 1, "lot": 0.0001, "type": "LMT", "price": 90000.0, "valid_from": "2026-12-14", "valid_until": "2026-12-17", "stop": 85000.0,
        "targets": [100000.0], "strategy_tag": "crypto_trend", "horizon_until": "2027-02-01"}
stU["positions"], stU["pending_orders"] = [], [ordU]
barsU = [{"date": "2026-12-14", "o": 92000, "h": 93000, "l": 89000, "c": 92500}, {"date": "2026-12-15", "o": 92500, "h": 94000, "l": 91000, "c": 93000}]
oU = run("step", "--state", w("sU.json", stU), "--prices", w("pU.json", {"asof": "2026-12-16", "mep": {"value": 1450.0}, "items": {"BTC": {"ccy": "USD", "source": "t", "closes": barsU}}}),
         "--params", P, "--asof", "2026-12-16")
assert not oU["ledger"] and len(oU["state"]["pending_orders"]) == 1, oU["ledger"]  # el mínimo del día de la decisión no cuenta
barsU2 = barsU + [{"date": "2026-12-16", "o": 91000, "h": 91500, "l": 89500, "c": 90500}]
oU2 = run("step", "--state", w("sU2.json", oU["state"]), "--prices", w("pU2.json", {"asof": "2026-12-17", "mep": {"value": 1450.0}, "items": {"BTC": {"ccy": "USD", "source": "t", "closes": barsU2}}}),
          "--params", P, "--asof", "2026-12-17")
assert [(l["reason"], l["date"], l["px"]) for l in oU2["ledger"]] == [("entry", "2026-12-16", 90000.0)], oU2["ledger"]
stU3 = copy.deepcopy(oA["state"])
stU3["positions"], stU3["pending_orders"] = [], [dict(ordU, type="MKT", price=None)]
oU3 = run("step", "--state", w("sU3.json", stU3), "--prices", w("pU3.json", {"asof": "2026-12-16", "mep": {"value": 1450.0}, "items": {"BTC": {"ccy": "USD", "source": "t", "closes": barsU}}}),
          "--params", P, "--asof", "2026-12-16")
assert [(l["date"], round(l["px"], 2)) for l in oU3["ledger"]] == [("2026-12-15", round(92500 * 1.0005, 2))], oU3["ledger"]  # MKT a la apertura del día siguiente
print("U ok: cripto válida desde el día UTC siguiente (LMT sin fill el día de la decisión; MKT a la apertura del 15)")

# V: carry_v4
v4b = dict(v3b, rule_version="carry_v4", fx_chg_20d=0.01, exp_deval_ref=0.012, cer_ticker="TZXA7", cer_real_monthly=0.004, cer_rt_cost_pct=2.4)
v4_thr = (1.0223 / 1.004 - 1) - 0.001  # breakeven fija/CER menos el margen
va = run("carry", "--inputs", w("va.json", dict(v4b, exp_infl_monthly=v4_thr + 0.0003, prev_choice="fija")), "--params", P)
assert va["rule_version"] == "carry_v4" and va["choice"] == "fija" and set(va["ramas"]) == {"fija", "cer"}, va  # dentro de la banda: sigue en fija
vb = run("carry", "--inputs", w("vb.json", dict(v4b, exp_infl_monthly=v4_thr + 0.0003)), "--params", P)
assert vb["choice"] == "cer", vb  # sin previa: regla de carry_v3
vc = run("carry", "--inputs", w("vc.json", dict(v4b, exp_infl_monthly=v4_thr + 0.0007, prev_choice="fija")), "--params", P)
assert vc["choice"] == "cer" and abs(vc["ramas"]["cer"]["hurdle_monthly"] - (0.024 / 4.7 + 0.0025)) < 1e-5 and vc["hurdle_monthly"] == vc["ramas"]["cer"]["hurdle_monthly"], vc
v3c = run("carry", "--inputs", w("v3c.json", {k: v for k, v in dict(v4b, exp_infl_monthly=v4_thr + 0.0007).items() if k not in ("rule_version",)}), "--params", P)
assert v3c["rule_version"] == "carry_v3" and abs(v3c["hurdle_monthly"] - (0.019 / 4.7 + 0.0025)) < 1e-5, v3c  # carry_v3 intacta
print("V ok: carry_v4 con banda (%.4f), ramas y costo propio del CER; carry_v3 sin cambios" % va["choice_band_monthly"])

# W: NAV sin interés, 60/40 sin interés y SPY desde la primera apertura
stW = copy.deepcopy(oA["state"])
stW["positions"], stW["pending_orders"] = [], []
pxW = {"asof": "2026-12-09", "mep": {"value": 1450.0}, "items": {"SPY": {"ccy": "USD", "closes": [{"date": "2026-12-08", "c": 735.0}], "source": "t"}}}
oW = run("step", "--state", w("sW.json", stW), "--prices", w("pW.json", pxW), "--params", P, "--asof", "2026-12-09")
nW = oW["nav"]
exp_int = 10000 * 0.03 * 4 / 365
assert close(nW["interest_cum_usd"], round(exp_int, 2), 1e-3) and close(nW["nav_ex_interes_usd"], 10000.0, 1e-6), nW
assert close(nW["bench"]["b6040_ex_interes_cum_pct"], round(0.6 * (735 / 728.08 - 1) * 100, 3), 1e-3) and close(nW["bench"]["spy_desde_primera_apertura_pct"], round((735 / 724.86 - 1) * 100, 3), 1e-3), nW["bench"]
stW2 = copy.deepcopy(stW)
stW2["engine"].pop("interest_cum_usd", None)
stW2["engine"]["bench"].pop("b6040x", None)
oW2 = run("step", "--state", w("sW2.json", stW2), "--prices", w("pW.json", pxW), "--params", P, "--asof", "2026-12-09")
assert any("semilla" in x for x in oW2["audit"]), oW2["audit"]  # estado viejo: arranca de la semilla de params
print("W ok: NAV sin interés %.2f (interés %.2f), 60/40 sin interés %s%%, SPY desde la apertura del 7-dic %s%%" % (
    nW["nav_ex_interes_usd"], nW["interest_cum_usd"], nW["bench"]["b6040_ex_interes_cum_pct"], nW["bench"]["spy_desde_primera_apertura_pct"]))
print("TODOS LOS TESTS OK (incl. U, V y W)")


# X-Y: motor 1.7 (comandos regime y risk: MAC_20261210_1 y RSK_20261211_2)
import datetime as _dt


def bdays(a, b):
    d, out = _dt.date.fromisoformat(a), []
    while d <= _dt.date.fromisoformat(b):
        if d.weekday() < 5:
            out.append(str(d))
        d += _dt.timedelta(days=1)
    return out


def wcsv(path, header, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(",".join(header) + "\n")
        for r in rows:
            f.write(",".join(repr(x) if isinstance(x, float) else str(x) for x in r) + "\n")


def mkregime(name, up=(True, True), hy=3.0, vix=14.0, real_jump=0.0, usd_chg=-0.02):
    root = os.path.join(W, name)
    days = bdays("2025-11-03", "2026-12-11")
    n = len(days)
    for sym, u in zip(("SPY", "EEM"), up):
        a, b = (500.0, 700.0) if u else (700.0, 500.0)
        wcsv(os.path.join(root, "hist/us/%s.csv" % sym), ["date", "c"], [(d, a + (b - a) * i / (n - 1)) for i, d in enumerate(days)])
    wcsv(os.path.join(root, "hist/fred/BAMLH0A0HYM2.csv"), ["date", "v"], [(d, hy) for d in days])
    wcsv(os.path.join(root, "hist/vix.csv"), ["date", "c"], [(d, vix) for d in days])
    wcsv(os.path.join(root, "hist/fred/VIXCLS.csv"), ["date", "v"], [(d, 30.0) for d in days[:-1]])  # FRED un día atrás: manda la más nueva
    wcsv(os.path.join(root, "hist/ust_real_curve.csv"), ["date", "10 YR"], [(d, 2.0 + (real_jump if d > "2026-11-20" else 0.0)) for d in days])
    wcsv(os.path.join(root, "hist/fred/DTWEXBGS.csv"), ["date", "v"], [(d, 100.0 * (1 + (usd_chg if d >= "2026-11-02" else 0.0))) for d in days])
    return root


h_neutral = [{"date": "2026-12-10", "score": 0, "raw": "NEUTRAL", "effective": "NEUTRAL"}]
dX1 = mkregime("rgX1")
x1 = run("regime", "--data", dX1, "--params", P, "--asof", "2026-12-11")
assert {c["name"]: c["value"] for c in x1["components"]} == {"tendencia_spy": 1, "tendencia_eem": 1, "credito": 1, "volatilidad": 1, "tasas": 0, "dolar": 1}, x1["components"]
assert x1["score"] == 5 and x1["raw"] == "RISK-ON" and x1["effective"] == "RISK-ON" and not x1["notes"], x1
assert [c["data"] for c in x1["components"] if c["name"] == "volatilidad"] == [{"vix": 14.0, "date": "2026-12-11"}], x1["components"]
x1b = run("regime", "--data", dX1, "--params", P, "--asof", "2026-12-11", "--history", w("hX1.json", h_neutral))
assert x1b["effective"] == "NEUTRAL", x1b["histeresis"]  # subir pide dos lecturas seguidas
x1c = run("regime", "--data", dX1, "--params", P, "--asof", "2026-12-14", "--history", w("hX1c.json", x1b["history_next"]))
assert x1c["effective"] == "RISK-ON", x1c["histeresis"]
x1d = run("regime", "--data", dX1, "--params", P, "--asof", "2026-12-11", "--history", w("hX1d.json", x1b["history_next"]))
assert x1d["effective"] == "NEUTRAL" and len(x1d["history_next"]) == 2, x1d  # relectura del mismo día: no es segunda lectura
dX2 = mkregime("rgX2", up=(False, False), hy=4.0, vix=20.0, real_jump=0.5, usd_chg=0.0)
x2 = run("regime", "--data", dX2, "--params", P, "--asof", "2026-12-11", "--history", w("hX2.json", [dict(h_neutral[0], score=-2)]))
assert x2["score"] == -3 and x2["raw"] == "RISK-OFF" and x2["effective"] == "NEUTRAL", (x2["score"], x2["histeresis"])  # cae 1 punto: dos lecturas
x2b = run("regime", "--data", dX2, "--params", P, "--asof", "2026-12-14", "--history", w("hX2b.json", x2["history_next"]))
assert x2b["effective"] == "RISK-OFF", x2b["histeresis"]
dX3 = mkregime("rgX3", up=(False, False), hy=4.0, vix=20.0, real_jump=0.5, usd_chg=0.05)
x3 = run("regime", "--data", dX3, "--params", P, "--asof", "2026-12-11", "--history", w("hX3.json", [dict(h_neutral[0], score=-2)]))
assert x3["score"] == -4 and x3["effective"] == "RISK-OFF", (x3["score"], x3["histeresis"])  # cae 2: baja inmediata
dX4 = mkregime("rgX4", up=(False, False), hy=4.0, vix=40.0, real_jump=0.5, usd_chg=0.05)
x4 = run("regime", "--data", dX4, "--params", P, "--asof", "2026-12-11", "--history", w("hX4.json", [dict(h_neutral[0], raw="RISK-ON", effective="RISK-ON", score=4)]))
assert x4["raw"] == "CRISIS" and x4["effective"] == "CRISIS" and x4["crisis"]["checks"] == {"vix": True, "hy": False, "spy_caida": False}, x4["crisis"]
print("X ok: regime score %s %s, histéresis (sube con 2 lecturas, relectura del mismo día no cuenta, baja de 1 punto con 2, de 2 inmediata), CRISIS" % (x1["score"], x1["raw"]))

# Y: risk con series sintéticas (betas exactas, conversión a MEP, stress por clase)
rootY = os.path.join(W, "rkY")
daysY = bdays("2025-10-01", "2026-12-11")
rs = [0.01 * math.sin(t * 1.7) + 0.002 * math.cos(t * 0.3) for t in range(len(daysY))]


def path_from(rets, p0=100.0):
    out, p = [], p0
    for r in rets:
        p *= 1 + r
        out.append(p)
    return out


spyY, qqqY, tstY, tstaY = path_from(rs, 500.0), path_from([1.5 * r for r in rs], 400.0), path_from([1.2 * r for r in rs], 50.0), path_from([0.8 * r for r in rs], 10.0)
mepY = [1400.0 * 1.001 ** i for i in range(len(daysY))]
gldY = path_from([0.005 * math.sin(t * 2.3) for t in range(len(daysY))], 200.0)
alY = path_from([0.5 * r + 0.004 * math.cos(t * 1.1) for t, r in enumerate(rs)], 60.0)
for sym, ser in (("SPY", spyY), ("QQQ", qqqY), ("TST", tstY), ("GLD", gldY)):
    wcsv(os.path.join(rootY, "hist/us/%s.csv" % sym), ["date", "c", "v"], [(d, c, 1e6) for d, c in zip(daysY, ser)])
wcsv(os.path.join(rootY, "hist/ar/TSTD.csv"), ["date", "c", "v"], [(d, c / 5, 1e5) for d, c in zip(daysY, tstY)])
wcsv(os.path.join(rootY, "hist/ar/TSTA.csv"), ["date", "c", "v"], [(d, c * m, 2e5) for d, c, m in zip(daysY, tstaY, mepY)])
wcsv(os.path.join(rootY, "hist/ar/AL30D.csv"), ["date", "c", "v"], [(d, c, 1e6) for d, c in zip(daysY, alY)])
wcsv(os.path.join(rootY, "hist/mep.csv"), ["date", "mep"], list(zip(daysY, mepY)))
json.dump({"items": {"CANJE_PCT": {"px": 5.7875, "date": "2026-12-11"}}}, open(os.path.join(rootY, "latest.json"), "w"))
allY = [str(_dt.date(2025, 10, 1) + _dt.timedelta(days=i)) for i in range(437)]
wcsv(os.path.join(rootY, "hist/crypto/BTC.csv"), ["date", "c", "v"], [(d, 50000.0 + 10 * i + 500 * math.sin(i), 1e3) for i, d in enumerate(allY)])  # con fines de semana


def qlin(xs, p):
    s_ = sorted(xs)
    k = (len(s_) - 1) * p
    f = int(math.floor(k))
    c = min(f + 1, len(s_) - 1)
    return s_[f] + (s_[c] - s_[f]) * (k - f)


r250 = rs[-250:]
stY0 = {"asof": "2026-12-11", "nav_usd": 10000.0, "positions": []}
pfY = {"nucleo": [{"key": "SPY.US", "weight": 0.75}, {"key": "QQQ.US", "weight": 0.75}]}
y0 = run("risk", "--state", w("stY0.json", stY0), "--data", rootY, "--params", P, "--asof", "2026-12-11", "--proforma", w("pfY.json", pfY))
nY = y0["pro_forma"]["nucleo"]
pnlY = [1.875 * r for r in r250]
sigY = math.sqrt(sum(0.94 ** k * x * x for k, x in enumerate(reversed(pnlY))) / sum(0.94 ** k for k in range(250)))
assert y0["libro"]["n_obs"] == 0 and not y0["warnings"], (y0["libro"], y0["warnings"])
assert nY["n_obs"] == 250 and close(nY["var95_hist_pct"], round(-qlin(pnlY, 0.05) * 100, 3), 1e-6) and close(nY["var95_param_ewma_pct"], round(1.645 * sigY * 100, 3), 1e-6), nY
assert close(nY["beta_spy"], 1.875, 1e-6) and close(y0["capacidad_nucleo"]["nocional_compatible_pct"], round(0.035 / (1.645 * sigY / 1.5) * 100, 1), 1e-3), (nY, y0["capacidad_nucleo"])
stressY0 = {s_["scenario"][0]: s_["pro_forma_pnl_pct"]["nucleo"] for s_ in y0["stress"]}
assert stressY0["1"] == -18.75 and stressY0["3"] == -7.5 and stressY0["6"] == -65.625 and stressY0["2"] == 0, stressY0
stY = dict(stY0, positions=[
    {"instrument": "TSTD", "asset_class": "cedear", "ccy": "USD", "direction": "long", "qty": 100, "mv_usd": 1000.0, "entry_px": 10.0, "last_px": 10.0, "stop": 9.0, "atr": 0.5},
    {"instrument": "TSTA", "asset_class": "stock_ar", "ccy": "ARS", "direction": "long", "qty": 50, "mv_usd": 1500.0, "entry_px": 14000.0, "last_px": 14000.0},
    {"instrument": "US500", "proxy": "SPY.US", "asset_class": "cfd", "ccy": "USD", "direction": "short", "qty": 0.4, "notional_usd": 2000.0, "mv_usd": 30.0}])
y1 = run("risk", "--state", w("stY.json", stY), "--data", rootY, "--params", P, "--asof", "2026-12-11", "--proforma", w("pfY.json", pfY))
lb = y1["libro"]
assert close(lb["beta_spy"], 0.04, 1e-6) and close(lb["var95_hist_pct"], round(-qlin([0.04 * r for r in r250], 0.05) * 100, 3), 1e-6), lb  # 0,1×1,2 + 0,15×0,8 − 0,2 (TSTA a MEP)
stY1 = {s_["scenario"][0]: (s_["pnl_pct"], s_["pro_forma_pnl_pct"]["nucleo"]) for s_ in y1["stress"]}
assert stY1["1"] == (0.35, -18.4) and stY1["2"] == (-4.8, -4.8) and stY1["3"] == (-0.35, -7.85), stY1  # CEDEAR D por beta / us_stock + canje; acción AR por ar_equity
assert [(x["instrument"], x["status"]) for x in y1["liquidity"]] == [("TSTD", "ok"), ("TSTA", "ok"), ("US500", "ok")] and y1["stop_quality"] == [{"instrument": "TSTD", "dist_atr": 2.0, "status": "ok"}], (y1["liquidity"], y1["stop_quality"])
print("Y ok: risk VaR núcleo %.3f%% (beta %.3f), capacidad %.1f%%, libro beta %.3f, stress 1/2/3 %s" % (nY["var95_hist_pct"], nY["beta_spy"], y0["capacidad_nucleo"]["nocional_compatible_pct"], lb["beta_spy"], [stY1[k][0] for k in "123"]))
print("TODOS LOS TESTS OK (incl. X e Y)")


# Z: motor 1.8 (financiación medida en la cuenta, rangos con CP-1, avisos con barra provisoria, clave de los CFD de acciones)
PD = json.load(open(P))
RU = lambda on: {"cp1_reglas": ["lrs_v1", "trend_multi_v1"], "en_cash": on, "asof": "2026-12-18"}


def stepZ(st, items, asof, **kw):
    return run("step", "--state", w("sZ.json", st), "--prices", w("pZ.json", dict({"asof": asof, "mep": {"value": 1662.91, "source": "t"}, "items": items}, **kw)), "--params", P, "--asof", asof)


spyZ = {"SPY.US": {"ccy": "USD", "source": "t", "closes": [{"date": "2026-12-17", "c": 719.14}, {"date": "2026-12-18", "c": 727.37}]}}
# Z1. rangos de sleeves: CP-1 con las reglas en cash, los del régimen si alguna tiene posición, y check con los mismos rangos (BO_20261215_1)
z1 = stepZ(seed, spyZ, "2026-12-18", rules=RU(True))["state"]
assert {k: v["range"] for k, v in z1["sleeves"].items() if k != "exploration"} == {"core": [0, 50], "tactical": [0, 35], "opportunistic": [0, 30], "cash": [10, 100]}, z1["sleeves"]
ck = {r["name"]: r["status"] for r in run("check", "--state", w("sZc.json", z1), "--params", P)["limits"] if r["name"].startswith("sleeve:")}
assert set(ck.values()) == {"ok"}, ck
z1b = stepZ(seed, spyZ, "2026-12-18", rules=RU(False))["state"]
assert z1b["sleeves"]["core"]["range"] == [25, 50] and z1b["sleeves"]["cash"]["range"] == [10, 50], z1b["sleeves"]
z1c = stepZ(dict(seed, regime="RISK-OFF"), spyZ, "2026-12-18", rules=RU(True))["state"]  # el régimen más restrictivo manda en máximos de satélites y mínimo de cash
assert z1c["sleeves"]["core"]["range"] == [0, 40] and z1c["sleeves"]["cash"]["range"] == [30, 100], z1c["sleeves"]
z1d = stepZ(z1, spyZ, "2026-12-18")["state"]  # sin rules en prices.json: el del estado anterior
assert z1d["sleeves"]["core"]["range"] == [0, 50] and stepZ(seed, spyZ, "2026-12-18")["state"]["sleeves"]["core"]["range"] == [25, 50]
# Z2. barra provisoria que cruza el stop (caso LLY del 18-dic): avisa, no ejecuta ni cambia el NAV; con la oficial sale (BO_20261218_1)
lly = {"idea_id": "Z-LLY", "instrument": "LLY.US", "asset_class": "cfd", "venue": "Exness", "margin_class": "stock", "ccy": "USD", "direction": "long", "qty": 1.39, "multiplier": 1, "lot": 0.01,
       "type": "MKT", "valid_from": "2026-12-16", "stop": 1288.0, "targets": [1451.26, 1528.0], "atr": 37.14, "strategy_tag": "us_earnings_momentum", "horizon_until": "2027-01-30", "sleeve": "tactical"}
bz = [{"date": "2026-12-16", "o": 1331.7256, "h": 1341.06, "l": 1320, "c": 1331.11}, {"date": "2026-12-17", "o": 1320, "h": 1331.5, "l": 1315.25, "c": 1325}]
prov = {"date": "2026-12-18", "o": 1320.77, "h": 1325.0, "l": 1285.48, "c": 1315.76, "provisional": True}
IT = lambda last: dict(spyZ, **{"LLY.US": {"ccy": "USD", "source": "t", "closes": bz + [last]}})
z2 = stepZ(dict(copy.deepcopy(seed), pending_orders=[lly]), IT(prov), "2026-12-18", rules=RU(True))
al = z2["alertas_provisorias"]
assert [l["reason"] for l in z2["ledger"]] == ["entry"] and len(al) == 1 and al[0]["tipo"] == "salida_posible_con_barra_provisoria" and al[0]["motivo"] == "stop" and al[0]["nivel"] == 1288.0, al
assert close(al[0]["px_estimado"], 1288 * (1 - 0.0003)) and al[0]["efecto_nav_usd"] < 0 and any("SALIDA POSIBLE" in x for x in z2["warnings"]), al
assert z2["state"]["positions"][0]["last_eval"] == "2026-12-17" and z2["state"]["alertas_provisorias"] == al
sin = stepZ(dict(copy.deepcopy(seed), pending_orders=[lly]), IT(dict(prov, l=1300.0)), "2026-12-18", rules=RU(True))
assert not sin["alertas_provisorias"] and sin["nav"]["nav_usd"] == z2["nav"]["nav_usd"]  # el aviso no mueve el NAV
z2b = stepZ(z2["state"], IT({k: v for k, v in prov.items() if k != "provisional"}), "2026-12-21", rules=RU(True))
assert [l["reason"] for l in z2b["ledger"]] == ["stop"] and close(z2b["ledger"][0]["px"], al[0]["px_estimado"]) and not z2b["alertas_provisorias"], z2b["ledger"]
lim = dict(lly, type="LMT", price=1290.0, stop=1250.0, valid_from="2026-12-18", valid_until="2026-12-22")
z2c = stepZ(dict(copy.deepcopy(seed), pending_orders=[lim]), IT(prov), "2026-12-18", rules=RU(True))
assert not z2c["ledger"] and len(z2c["state"]["pending_orders"]) == 1 and z2c["alertas_provisorias"][0]["tipo"] == "fill_posible_con_barra_provisoria", z2c["alertas_provisorias"]
# Z3. CFD sobre una acción: la clave es TICKER.US; el ticker solo es el CEDEAR en pesos (EQ_20261216_1)
pxZ = {"asof": "2026-12-16", "mep": {"value": 1662.81}, "items": {"LLY": {"ccy": "ARS", "source": "t", "closes": [{"date": "2026-12-15", "c": 42160.0}]},
                                                                  "LLY.US": {"ccy": "USD", "source": "t", "closes": [{"date": "2026-12-15", "c": 1331.0}]}}}
idZ = full({"id": "Z-L", "instrument": "LLY", "proxy": "LLY.US", "proxy_ratio": 1, "asset_class": "cfd", "venue": "Exness", "margin_class": "stock", "ccy": "USD", "direction": "long", "sleeve": "tactical",
            "strategy_tag": "us_earnings_momentum", "entry": {"type": "MKT", "price": 1331.0}, "stop": 1288.0, "targets": [1451.26], "atr": 37.0, "horizon_days": 45})
z3 = run("validate", "--idea", w("iZ3.json", idZ), "--params", P, "--prices", w("pZ3.json", pxZ))
assert not z3["ok"] and any("LLY.US" in e and "pesos" in e for e in z3["errors"]) and not any("unidades" in e for e in z3["errors"]), z3
z3b = run("validate", "--idea", w("iZ3b.json", dict(idZ, instrument="LLY.US", proxy=None, proxy_ratio=None)), "--params", P, "--prices", w("pZ3.json", pxZ))
assert z3b["ok"] and any("sin verificar" in x for x in z3b["warnings"]), z3b
# Z4. financiación medida en la cuenta: por instrumento, sólo largos, hasta el día de la salida (EXT_20261213_2)
FZ = PD["venues"]["Exness"]["financing"]
core = {"idea_id": "Z-US500", "instrument": "US500", "proxy": "SPY.US", "proxy_ratio": 10, "asset_class": "cfd", "venue": "Exness", "margin_class": "index_us", "ccy": "USD", "direction": "long", "qty": 1.0,
        "multiplier": 1, "lot": 0.01, "type": "MKT", "valid_from": "2026-12-21", "sleeve": "systematic", "strategy_tag": "systematic_core"}
flat = lambda ds: {"SPY.US": {"ccy": "USD", "source": "t", "closes": [{"date": d, "o": 727.0, "h": 727.0, "l": 727.0, "c": 727.0} for d in ds]}}
z4 = stepZ(dict(copy.deepcopy(seed), pending_orders=[core]), flat(["2026-12-18", "2026-12-21", "2026-12-31"]), "2026-12-31", rules=RU(False))
esp = 7270.0 * FZ["US500"]["largo_anual"] * 10 / 365
assert close(z4["state"]["financing_cum_usd"], round(esp, 2)) and close(z4["nav"]["financing_cum_usd"], round(esp, 2)) and esp > 14, (z4["state"]["financing_cum_usd"], esp)
cerrar = dict(z4["state"], pending_orders=[{"action": "close", "pos_id": "Z-US500", "instrument": "US500", "valid_from": "2027-01-04", "proxy": "SPY.US", "proxy_ratio": 10}])
z4b = stepZ(cerrar, flat(["2026-12-18", "2026-12-21", "2026-12-31", "2027-01-04"]), "2027-01-04", rules=RU(False))
assert close(z4b["state"]["financing_cum_usd"], round(7270.0 * FZ["US500"]["largo_anual"] * 14 / 365, 2)) and not z4b["state"]["positions"], z4b["state"]["financing_cum_usd"]
corto = stepZ(dict(copy.deepcopy(seed), pending_orders=[dict(core, direction="short")]), flat(["2026-12-18", "2026-12-21", "2026-12-31"]), "2026-12-31", rules=RU(False))
assert corto["state"]["financing_cum_usd"] == 0
cst = lambda **k: run("cost", "--idea", w("cZ.json", dict({"asset_class": "cfd", "ccy": "USD", "venue": "Exness", "direction": "long", "entry": {"price": 100}, "targets": [110], "horizon_days": 45}, **k)), "--params", P)
c5, cl = cst(instrument="US500", margin_class="index_us"), cst(instrument="LLY.US", margin_class="stock")
# desde params 1.3 (EQ_20261216_2) el CFD de acciones supone 7,7% anual en los largos hasta copiar el swap de la plataforma
assert close(c5["rt_cost_pct"], round((0.0006 + FZ["US500"]["largo_anual"] * 45 / 365) * 100, 3), 1e-3) and cl["rt_cost_pct"] == round((0.0006 + FZ["stock"]["largo_anual"] * 45 / 365) * 100, 3), (c5["rt_cost_pct"], cl["rt_cost_pct"])
assert [x for x in cl["alternatives_by_venue"] if x["venue"] == "Exness"][0].get("financiacion_sin_verificar")
print("Z ok: CP-1 en step y check; aviso con barra provisoria sin tocar ledger ni NAV; clave de CFD de acciones; financiación US500 %.2f USD en 10 noches, costo a 45 días %.2f%%" % (esp, c5["rt_cost_pct"]))
print("TODOS LOS TESTS OK (incl. Z)")

# AA. motor 1.9: núcleo con CEDEARs especie D, sin apalancar, limitado por cash (CIOW_20261219_1)
coreC = {"id": "AA-SPYD", "head": "CIO", "sleeve": "systematic", "strategy_tag": "systematic_core", "instrument": "SPYD", "asset_class": "cedear",
         "venue": "Cocos", "direction": "long", "ccy": "USD", "entry": {"type": "MKT", "price": 13.5}, "multiplier": 1, "lot": 1,
         "rule_signal": {"strategy_id": "nucleo_bh_v1", "signal": 0.5}, "target_notional_pct": 25}
va = run("validate", "--idea", w("aa_v.json", coreC), "--params", P)
assert va["ok"] and not any("margin_class" in x for x in va["warnings"]), va
vb = run("validate", "--idea", w("aa_vb.json", dict(coreC, instrument="SPY", ccy="ARS")), "--params", P)
assert not vb["ok"] and any("especie D" in e for e in vb["errors"]), vb
vc = run("validate", "--idea", w("aa_vc.json", dict(coreC, venue="Binance")), "--params", P)
assert not vc["ok"] and any("no opera cedear" in e for e in vc["errors"]), vc
vd = run("validate", "--idea", w("aa_vd.json", dict(coreC, target_notional_pct=75)), "--params", P)
assert not vd["ok"] and any("0 a 60" in e for e in vd["errors"]), vd
stA = {"nav_usd": 10000, "cash_usd": 10000, "regime": "NEUTRAL", "positions": [], "pending_orders": [], "exposures_pct": {}, "gross_pct": 0, "mep": 1600}
a1 = run("size", "--state", w("aa_s1.json", stA), "--idea", w("aa_i1.json", coreC), "--params", P, "--regime", "NEUTRAL")
assert a1["ok"] and a1["binding_constraint"] == "nocional_objetivo" and abs(a1["notional_pct"] - 25) < 0.2 and "margen" not in a1["caps_qty"], a1
# poco cash: manda el cash disponible, neto de una compra pendiente de CEDEAR
stB = dict(stA, cash_usd=3000, pending_orders=[{"instrument": "QQQD", "asset_class": "cedear", "venue": "Cocos", "ccy": "USD", "direction": "long", "qty": 50, "price": 38.0, "multiplier": 1,
                                                "sleeve": "systematic"}])
a2 = run("size", "--state", w("aa_s2.json", stB), "--idea", w("aa_i2.json", coreC), "--params", P, "--regime", "NEUTRAL")
assert a2["binding_constraint"] == "cash_disponible" and a2["notional_usd"] <= 3000 - 50 * 38.0 * 1.0063 + 1e-6 and a2["qty"] > 0, a2
ordC = {"idea_id": "AA-SPYD", "instrument": "SPYD", "asset_class": "cedear", "venue": "Cocos", "ccy": "USD", "direction": "long", "qty": 100, "multiplier": 1, "lot": 1,
        "type": "MKT", "valid_from": "2026-12-22", "sleeve": "systematic", "strategy_tag": "systematic_core"}
pxC = {"SPYD": {"ccy": "USD", "source": "t", "closes": [{"date": d, "o": 13.5, "h": 13.6, "l": 13.4, "c": 13.5} for d in ("2026-12-21", "2026-12-22")]}}
a3 = stepZ(dict(copy.deepcopy(seed), pending_orders=[ordC]), pxC, "2026-12-22", rules=RU(False))
posC = [x for x in a3["state"]["positions"] if x["instrument"] == "SPYD"]
assert posC and posC[0]["sleeve"] == "systematic" and a3["state"]["cash_usd"] < 10000 - 1350 + 1e-6 and not a3["state"].get("financing_cum_usd"), (posC, a3["state"]["cash_usd"])
assert "SPYD" not in a3["state"]["exposures_pct"].get("by_issuer", {}), a3["state"]["exposures_pct"]
print("AA ok: núcleo con CEDEARs SPYD %s%% del NAV por cash (sin margen); con poco cash compra %s USD; especie D, venue y tope de 60%% validados" % (a1["notional_pct"], a2["notional_usd"]))
print("TODOS LOS TESTS OK (incl. AA)")

# AB. motor 1.10 (ENG 2026-12-23): sector sin núcleo ni ETF amplios, edad del dato en regime, órdenes MKT con barra provisoria,
# día del NAV y benchmark con la barra oficial, financiación supuesta de CFD de acciones
nucleo = lambda inst, q, px_: {"idea_id": "AB-" + inst, "instrument": inst, "asset_class": "cedear", "venue": "Cocos", "ccy": "USD", "direction": "long", "qty": q,
                               "multiplier": 1, "lot": 1, "type": "MKT", "valid_from": "2026-12-21", "valid_until": "2026-12-23", "sleeve": "systematic",
                               "strategy_tag": "systematic_core", "broad_etf": True, "sector": "Índice amplio", "issuer": inst}
msft = {"idea_id": "AB-MSFTD", "instrument": "MSFTD", "asset_class": "cedear", "venue": "Cocos", "ccy": "USD", "direction": "long", "qty": 48, "multiplier": 1, "lot": 1,
        "type": "MKT", "valid_from": "2026-12-21", "stop": 13.55, "targets": [19.0], "sleeve": "core", "strategy_tag": "us_quality_compounder", "sector": "Technology",
        "issuer": "Microsoft", "horizon_until": "2027-06-30"}
barsAB = lambda c, days=("2026-12-21", "2026-12-22"), **kw: [dict({"date": d, "o": c, "h": c, "l": c, "c": c}, **kw) for d in days]
itAB = {"SPYD": {"ccy": "USD", "source": "t", "closes": barsAB(12.83)}, "QQQD": {"ccy": "USD", "source": "t", "closes": barsAB(35.75)},
        "MSFTD": {"ccy": "USD", "source": "t", "closes": barsAB(16.1)}, "SPY.US": {"ccy": "USD", "source": "t", "closes": barsAB(728.0)}}
ab1 = stepZ(dict(copy.deepcopy(seed), pending_orders=[nucleo("SPYD", 194, 12.83), nucleo("QQQD", 69, 35.75), msft]), itAB, "2026-12-22", rules=RU(False))["state"]
assert "Índice amplio" not in ab1["exposures_pct"]["by_sector"] and ab1["exposures_pct"]["by_sector"].get("Information Technology"), ab1["exposures_pct"]["by_sector"]
ckAB = {r["name"]: r["status"] for r in run("check", "--state", w("sAB1.json", ab1), "--params", P, "--regime", "RISK-OFF")["limits"]}
assert not any(k.startswith("sector:Índice") for k in ckAB) and ckAB["sector:Information Technology"] == "ok" and "breach" not in ckAB.values(), ckAB
ideaAB = full({"id": "AB-IWMD", "instrument": "IWMD", "asset_class": "cedear", "ccy": "USD", "direction": "long", "sleeve": "tactical", "strategy_tag": "us_sector_rotation",
               "entry": {"type": "MKT", "price": 10.0}, "stop": 9.0, "targets": [12.0], "atr": 0.3, "horizon_days": 60, "broad_etf": True, "sector": "Índice amplio",
               "issuer": "iShares Russell 2000", "adv_usd": 1e6})
szAB = run("size", "--state", w("sAB2.json", ab1), "--idea", w("iAB2.json", ideaAB), "--params", P, "--regime", "NEUTRAL")
assert "sector" not in szAB["caps_qty"] and "emisor" in szAB["caps_qty"], szAB["caps_qty"]
szAB2 = run("size", "--state", w("sAB3.json", ab1), "--idea", w("iAB3.json", dict(ideaAB, id="AB-XLKD", instrument="XLKD", broad_etf=False, sector="Technology", issuer="XLK")), "--params", P, "--regime", "NEUTRAL")
assert "sector" in szAB2["caps_qty"], szAB2["caps_qty"]
# edad del dato en regime: dólar 10 días y crédito 4 días atrás se informan sin cambiar el score
dAB = mkregime("rgAB")
for f, cut in (("hist/fred/DTWEXBGS.csv", "2026-12-01"), ("hist/fred/BAMLH0A0HYM2.csv", "2026-12-07")):
    fp = os.path.join(dAB, f)
    rows = open(fp).read().splitlines()
    open(fp, "w").write("\n".join([rows[0]] + [r for r in rows[1:] if r.split(",")[0] <= cut]) + "\n")
xab = run("regime", "--data", dAB, "--params", P, "--asof", "2026-12-11")
ages = {c["name"]: (c["age_days"], c["stale"]) for c in xab["components"]}
assert ages["dolar"] == (10, True) and ages["credito"] == (4, True) and ages["volatilidad"] == (0, False), ages
assert xab["score"] == sum(c["value"] for c in xab["components"]) and xab["score"] == x1["score"], (xab["score"], x1["score"])
assert len([n for n in xab["notes"] if n.startswith("dato viejo")]) == 2 and any("dolar" in n and "10 días" in n for n in xab["notes"]), xab["notes"]
# orden MKT con barra provisoria: se avisa con el nocional estimado y no se llena ni mueve el NAV
provAB = {"SPYD": {"ccy": "USD", "source": "t", "closes": barsAB(12.81, days=("2026-12-21",), provisional=True)}, "SPY.US": {"ccy": "USD", "source": "t", "closes": barsAB(731.48, days=("2026-12-21",), provisional=True)}}
ab3 = stepZ(dict(copy.deepcopy(seed), pending_orders=[nucleo("SPYD", 194, 12.83)]), provAB, "2026-12-21", rules=RU(False))
alAB = ab3["alertas_provisorias"]
assert len(alAB) == 1 and alAB[0]["tipo"] == "mkt_pendiente_barra_provisoria" and alAB[0]["qty"] == 194 and close(alAB[0]["px_estimado"], 12.81 * 1.002), alAB
assert close(alAB[0]["nocional_estimado_usd"], round(194 * 12.81 * 1.002, 2), 1e-4) and not ab3["ledger"] and len(ab3["state"]["pending_orders"]) == 1 and ab3["nav"]["nav_usd"] == 10000, (ab3["ledger"], ab3["nav"])
# día del NAV: el lunes antes de la apertura, sin cripto en cartera, es el viernes (no el domingo de la barra de BTC)
lunes = {"SPY.US": {"ccy": "USD", "source": "t", "closes": barsAB(727.39, days=("2026-12-17", "2026-12-18"))},
         "BTC": {"ccy": "USD", "source": "t", "closes": barsAB(90000.0, days=("2026-12-18", "2026-12-19", "2026-12-20"))}}
ab4 = stepZ(copy.deepcopy(seed), lunes, "2026-12-21", rules=RU(False))
assert ab4["nav"]["date"] == "2026-12-18", ab4["nav"]["date"]
btc = {"idea_id": "AB-BTC", "instrument": "BTC", "asset_class": "crypto", "venue": "Binance", "ccy": "USD", "direction": "long", "qty": 0.01, "multiplier": 1, "lot": 0.0001,
       "type": "MKT", "valid_from": "2026-12-25", "stop": 80000, "targets": [100000], "sleeve": "opportunistic", "strategy_tag": "crypto_trend", "horizon_until": "2027-01-31"}
assert stepZ(dict(copy.deepcopy(seed), pending_orders=[btc]), lunes, "2026-12-21", rules=RU(False))["nav"]["date"] == "2026-12-20"  # con cripto en el libro: el día UTC
# benchmark: la barra oficial reemplaza a la provisoria del mismo día y se rehace ese día
spyP = {"SPY.US": {"ccy": "USD", "source": "t", "closes": [{"date": "2026-12-17", "c": 719.14}, {"date": "2026-12-18", "c": 727.37, "provisional": True}]}}
s0 = stepZ(copy.deepcopy(seed), {"SPY.US": {"ccy": "USD", "source": "t", "closes": [{"date": "2026-12-17", "c": 719.14}]}}, "2026-12-17", rules=RU(False))["state"]
s1 = stepZ(s0, spyP, "2026-12-18", rules=RU(False))["state"]
s2o = stepZ(s1, {"SPY.US": {"ccy": "USD", "source": "t", "closes": [{"date": "2026-12-17", "c": 719.14}, {"date": "2026-12-18", "c": 727.39}]}}, "2026-12-21", rules=RU(False))
b2 = s2o["state"]["engine"]["bench"]
assert b2["spy_last"] == 727.39 and s2o["nav"]["bench"]["spy_close"] == 727.39 and any("revisado" in x for x in s2o["audit"]), (b2, s2o["audit"])
assert close(b2["b6040x"], 1 + 0.6 * (727.39 / 719.14 - 1)) and close(b2["b6040"], 1 + 0.6 * (727.39 / 719.14 - 1) + 0.4 * PD["cash_rate_usd"] / 365), b2
# CFD de acciones con la financiación supuesta: se iguala con el CEDEAR en dólares cerca de los 75 días (CP-10)
cA = lambda hd: run("cost", "--idea", w("cAB.json", {"asset_class": "cfd", "ccy": "USD", "venue": "Exness", "direction": "long", "instrument": "LLY.US", "margin_class": "stock",
                                                         "entry": {"price": 1300}, "targets": [1400], "horizon_days": hd}), "--params", P)
alt = lambda o, ac: [x["rt_cost_pct"] for x in o["alternatives_by_venue"] if x["venue"] == ("Exness" if ac == "cfd" else "Cocos") and x["asset_class"] == ac][0]
c45, c120 = cA(45), cA(120)
assert alt(c45, "cfd") < alt(c45, "cedear") < alt(c120, "cfd") and c120["rt_cost_pct"] == round((0.0006 + 0.077 * 120 / 365) * 100, 3), (c45["rt_cost_pct"], c120["rt_cost_pct"])
print("AB ok: sin breach de sector por el núcleo; regime marca dólar 10 d y crédito 4 d; MKT con barra provisoria %.2f USD estimado; NAV del lunes al viernes; SPY revisado a 727,39; CFD LLY 45 d %.3f%% y 120 d %.3f%%"
      % (alAB[0]["nocional_estimado_usd"], c45["rt_cost_pct"], c120["rt_cost_pct"]))

# AC. motor 2.0: exploración, hipótesis, prob_t1, stop_basis, rupturas con volatilidad alta, gemelos, score y arreglos técnicos
import csv as _csv, datetime as _dt, random as _rnd
PJ = json.load(open(P))
XP = PJ["exploration"]
exp = full({"id": "AB-1", "sleeve": "exploration", "strategy_tag": "us_mean_reversion", "instrument": "KO.US", "asset_class": "cfd", "margin_class": "stock", "direction": "long", "ccy": "USD",
            "entry": {"type": "MKT", "price": 100.0}, "stop": 95.0, "targets": [105.0], "atr": 2.5, "horizon_days": 10, "lot": 0.01, "issuer": "KO", "sector": "Consumo", "adv_usd": 1e9},
           venue="Exness", charter_version="1.13", prob_t1=0.5, stop_basis="toque")
val = lambda i, **k: run("validate", "--idea", w("ab.json", dict(i, **k)), "--params", P)
siz = lambda s, i, r="RISK-OFF", **k: run("size", "--state", w("abs.json", s), "--idea", w("abi.json", dict(i, **k)), "--params", P, "--regime", r)
stX = {"nav_usd": 10000, "cash_usd": 4200, "regime": "RISK-OFF", "positions": [], "pending_orders": [], "exposures_pct": {"by_sleeve": {"systematic": 50}}, "gross_pct": 50, "mep": 1600}
assert val(exp)["ok"], val(exp)
assert not val(exp, prob_t1=None)["ok"] and not val(exp, stop_basis=None)["ok"] and not val(exp, prob_t1=1.4)["ok"]
assert val(exp, prob_t1=None, stop_basis=None, charter_version="1.12")["ok"], "las ideas anteriores al charter 1.13 no quedan bloqueadas"
assert not val(exp, sleeve="tactical")["ok"], "rr 1,0 sólo vale en exploración"
assert not val(exp, horizon_days=90)["ok"] and not val(exp, targets=[100.5], stop=99.5)["ok"]
z = siz(stX, exp)
assert z["ok"] and z["binding_constraint"] == "riesgo_objetivo" and 0.2 < z["risk_pct"] <= 0.2501, z
llena = dict(stX, positions=[{"sleeve": "exploration", "instrument": "T%d" % i, "issuer": "T%d" % i, "risk_to_stop_usd": 5} for i in range(XP["max_positions"])])
assert not siz(llena, exp)["ok"], "cupo de posiciones"
tope = siz(dict(stX, positions=[{"sleeve": "exploration", "instrument": "T", "issuer": "T", "risk_to_stop_usd": XP["max_open_risk"] * 10000 - 10}]), exp)
assert tope["binding_constraint"] == "riesgo_exploracion" and tope["risk_usd"] <= 10.01, tope
assert not siz(dict(stX, positions=[{"sleeve": "exploration", "instrument": "KO.US", "issuer": "KO", "risk_to_stop_usd": 5}]), exp)["ok"], "un caso por emisor"
assert not siz(dict(stX, breakers_active=["dd12_sin_nuevas_oportunisticas"]), exp)["ok"] and not siz(stX, exp, "CRISIS")["ok"]
rup = dict(exp, strategy_tag="us_technical_breakout", stop=94.0, targets=[109.0])
assert not val(rup)["ok"] and val(rup, technical={"atr_pctl_1y": 0.5})["ok"] and not val(rup, technical={"atr_pctl_1y": 0.93})["ok"]
assert val(rup, technical={"atr_pctl_1y": 0.93, "setup": "retroceso a EMA50"})["ok"], "un retroceso no es una ruptura"
hip = {"id": "AB-H", "status": "hypothesis", "head": "MAC", "instrument": "TLT.US", "direction": "long", "strategy_tag": "rates_duration", "entry": {"type": "MKT", "price": 100.0}, "stop": 97.0,
       "targets": [104.0], "atr": 1.0, "horizon_days": 30, "prob_t1": 0.45, "stop_basis": "cierre", "motivo": "sin vehículo", "charter_version": "1.13", "data_refs": [1]}
assert val(hip)["ok"] and not val(hip, targets=[96.0])["ok"] and not val(hip, prob_t1=None)["ok"], val(hip)
hz = siz(stX, dict(exp, status="hypothesis", motivo="x"))
assert not hz["ok"] and any(c["name"] == "no_es_hipotesis" and not c["ok"] for c in hz["checks"])
stk = dict(exp, sleeve="tactical", targets=[112.0], horizon_days=120, strategy_tag="us_earnings_momentum")
assert not val(stk)["ok"] and val(stk, ruteo_justificacion="sin CEDEAR")["ok"], val(stk)
# datos sintéticos: paseo al azar de 1.500 ruedas y un tramo final conocido
DD = os.path.join(W, "data")
os.makedirs(os.path.join(DD, "hist/us"), exist_ok=True)
rg, px_, dia, filas = _rnd.Random(5), 100.0, _dt.date(2021, 1, 4), []
while len(filas) < 1500:
    if dia.weekday() < 5:
        o_ = px_ * (1 + rg.gauss(0, 0.004))
        c_ = o_ * (1 + rg.gauss(0.0002, 0.012))
        filas.append([str(dia), o_, max(o_, c_) * 1.004, min(o_, c_) * 0.996, c_, 1e6])
        px_ = c_
    dia += _dt.timedelta(days=1)
base_ = filas[-1][4]
f0 = str(dia)
cola = [(0, 1, -1, 0), (0, 1, -6, -1), (-1, 6, -1, 5)]  # % contra la base: día 2 toca −6 y cierra −1; día 3 toca +6
for k, (o_, h_, l_, c_) in enumerate(cola):
    while dia.weekday() >= 5:
        dia += _dt.timedelta(days=1)
    filas.append([str(dia)] + [base_ * (1 + v / 100) for v in (o_, h_, l_, c_)] + [1e6])
    dia += _dt.timedelta(days=1)
with open(os.path.join(DD, "hist/us/ZZZ.csv"), "w", newline="") as fh:
    _csv.writer(fh).writerows([["date", "o", "h", "l", "c", "v"]] + filas)
caso = dict(exp, id="AB-Z", instrument="ZZZ.US", issuer="ZZZ", created_at=f0, entry={"type": "MKT", "price": base_}, stop=base_ * 0.95, targets=[base_ * 1.05], atr=base_ * 0.017, stop_basis="cierre")
sc = lambda ids, **k: run("score", "--ideas", w("ab_l.json", ids), "--data", DD, "--params", P, "--asof", str(dia), "--n", "60")
s1 = sc([caso, dict(caso, id="AB-ZH", status="hypothesis", motivo="x", prob_t1=0.3), dict(caso, id="AB-P", created_at="2099-01-01"), {"id": "rota"}])
e1 = {x["idea_id"]: x for x in s1["scores"]}
assert e1["AB-Z"]["estado"] == "cerrada" and e1["AB-Z"]["r"] < -0.9 and e1["AB-Z"]["r_stop_cierre"] > 0.9, e1["AB-Z"]
assert e1["AB-Z"]["toco_t1"] == 0 and close(e1["AB-ZH"]["brier"], 0.09) and close(e1["AB-ZH"]["brier_neutral"], 0.25, 1e-3)
assert e1["AB-P"]["estado"] == "pendiente" and e1["rota"]["estado"] == "error"
g1 = e1["AB-Z"]["gemelos"]
assert g1["n"] >= 50 and g1["percentil"] < 60 and g1 == {x["idea_id"]: x for x in sc([caso])["scores"]}["AB-Z"]["gemelos"], g1
assert s1["resumen"]["todas"]["n"] == 2 and s1["resumen"]["todas"]["brier_skill"] is not None
# libro: fecha del NAV sin cripto, sector sin núcleo, orden MKT con barra provisoria, benchmark con barra oficial y dividendos
spy = lambda c18, prov=False: {"SPY.US": {"ccy": "USD", "source": "t", "closes": [{"date": "2026-12-04", "c": 728.08}, {"date": "2026-12-17", "c": 719.14}, dict({"date": "2026-12-18", "c": c18}, **({"provisional": True} if prov else {}))]},
                               "BTC": {"ccy": "USD", "source": "t", "closes": [{"date": "2026-12-20", "c": 46000}]}}
def stepB(state, items, asof, div=None):
    return run("step", "--state", w("abst.json", state), "--prices", w("abpx.json", {"asof": asof, "mep": {"value": 1600}, "items": items, "dividends": div or {}}), "--params", P, "--asof", asof)
b0 = stepB(copy.deepcopy(seed), {"SPY.US": {"ccy": "USD", "source": "t", "closes": [{"date": "2026-12-04", "c": 728.08}]}}, "2026-12-07")
b1 = stepB(b0["state"], {"SPY.US": {"ccy": "USD", "source": "t", "closes": spy(1)["SPY.US"]["closes"][:2]}}, "2026-12-17")
b2 = stepB(b1["state"], spy(727.37, True), "2026-12-18")
b3 = stepB(b2["state"], spy(727.39), "2026-12-21", {"SPY.US": [{"ex": "2026-12-18", "monto": 2.336525}]})
assert b3["nav"]["date"] == "2026-12-18" and b3["nav"]["bench"]["spy_close"] == 727.39, b3["nav"]
dir_ = stepB(b1["state"], spy(727.39), "2026-12-18")
assert close(b3["nav"]["bench"]["b6040_cum_pct"], dir_["nav"]["bench"]["b6040_cum_pct"], 1e-3)
assert close(b3["nav"]["bench"]["spy_tr_cum_pct"], ((727.39 / 728.08) * (1 + 2.336525 / 727.39) - 1) * 100, 1e-2) and b3["nav"]["bench"]["spy_cum_pct"] < 0 < b3["nav"]["bench"]["spy_tr_cum_pct"], b3["nav"]["bench"]
b4 = stepB(b3["state"], spy(727.39), "2026-12-21", {"SPY.US": [{"ex": "2026-12-18", "monto": 2.336525}]})
assert b4["nav"]["bench"]["spy_tr_cum_pct"] == b3["nav"]["bench"]["spy_tr_cum_pct"], "el dividendo se suma una sola vez"
prov = {"SPYD": {"ccy": "USD", "source": "t", "closes": [{"date": "2026-12-21", "c": 13.4}, {"date": "2026-12-22", "c": 13.5, "provisional": True}]}}
b5 = stepB(dict(copy.deepcopy(seed), pending_orders=[dict(ordC, sector="Índice amplio")]), prov, "2026-12-22")
assert [x["tipo"] for x in b5["alertas_provisorias"]] == ["mkt_pendiente_barra_provisoria"] and not b5["ledger"] and not b5["state"]["positions"], b5["alertas_provisorias"]
b6 = stepB(dict(copy.deepcopy(seed), pending_orders=[dict(ordC, qty=360, sector="Índice amplio")]), pxC, "2026-12-22")
ck = run("check", "--state", w("abck.json", b6["state"]), "--params", P)
assert b6["state"]["exposures_pct"]["by_sleeve"]["systematic"] > 35 and not [x for x in ck["limits"] if x["name"].startswith("sector:")], ck
vieja = copy.deepcopy(b6["state"])
vieja["engine"]["version"] = "1.9"
vieja["exposures_pct"]["by_sector"] = {"Índice amplio": vieja["exposures_pct"]["by_sleeve"]["systematic"]}
assert [x for x in run("check", "--state", w("abck2.json", vieja), "--params", P)["limits"] if x["name"].startswith("sector:")][0]["status"] == "ok"
# posición de exploración en el libro y su resumen
b7 = stepB(dict(copy.deepcopy(seed), pending_orders=[{"idea_id": "AB-1", "instrument": "KO.US", "venue": "Exness", "asset_class": "cfd", "margin_class": "stock", "ccy": "USD", "direction": "long", "qty": 4, "type": "MKT",
           "valid_from": "2026-12-22", "stop": 95.0, "targets": [105.0], "atr": 2.5, "sleeve": "exploration", "strategy_tag": "us_mean_reversion", "stop_basis": "toque", "prob_t1": 0.5}]),
           {"KO.US": {"ccy": "USD", "source": "t", "closes": [{"date": "2026-12-22", "o": 100, "h": 101, "l": 99, "c": 100.5}]}}, "2026-12-22")
xs = b7["state"]["sleeves"]["exploration"]
assert xs["posiciones"] == 1 and close(xs["riesgo_abierto_pct"], 0.22, 0.02) and b7["state"]["positions"][0]["prob_t1"] == 0.5, xs
# régimen: edad del dato; carry_v5
cin = {"ticker": "T31Y7", "tem_monthly": 0.0218, "exp_deval_ref": 0.016, "exp_deval_market": 0.0169, "rt_cost_pct": 1.86, "months_to_maturity": 5.3, "fx_chg_20d": 0.01, "exp_infl_monthly": 0.0177,
       "cer_ticker": "TZXY7", "cer_real_monthly": 0.005, "cer_rt_cost_pct": 2.7, "cer_months_to_maturity": 5.3, "prev_choice": "fija", "rp_change_4w_bp": 0}
c4, c5_ = run("carry", "--inputs", w("c4.json", dict(cin, rule_version="carry_v4")), "--params", P), run("carry", "--inputs", w("c5.json", dict(cin, rule_version="carry_v5", cer_real_source="mediana_3r")), "--params", P)
assert c5_["rule_version"] == "carry_v5" and c4["rule_version"] == "carry_v4" and {k: v for k, v in c4.items() if k not in ("rule_version", "rule", "cer_real_source")} == {k: v for k, v in c5_.items() if k not in ("rule_version", "rule", "cer_real_source")}
# pilares con dos condiciones unidas (EQ_20261223_1)
def pil(txt):
    return [x for x in run("validate", "--idea", w("pil.json", dict(hip, thesis_pillars=[{"id": "P3", "pilar": "x", "refuta_si": txt}])), "--params", P)["warnings"] if "refuta_si" in x]
assert pil("FCF TTM < 51 mil M con ventas a/a < 15%") and pil("margen bruto < 60% y capex > 40 mil M")
assert not pil("FCF TTM < 51 mil M") and not pil("margen < 60% o capex > 40 mil M") and not pil("pierde el liderazgo en consumo y servicios")
# referencia determinística de carry_v5 (AR_20261221_1, AR_20261223_1)
import importlib.util as _il
_s = _il.spec_from_file_location("ar_curves", os.path.join(os.path.dirname(os.path.abspath(__file__)), "pipeline", "ar_curves.py")); _m = _il.module_from_spec(_s); _s.loader.exec_module(_m)
_f = [dict(ticker=t_, maturity="2027-01-01", days=int(m_ * _m.MES), meses_365_12=m_, v=v_, punta_pct=a_, redemption_status=st_, tem_medio_365_12=0.02, tem_365_12=0.02)
      for t_, m_, v_, a_, st_ in (("A", 4.4, 5e8, 0.1, "verificado"), ("B", 4.6, 5e9, 3.0, "verificado"), ("C", 4.55, 5e9, 0.1, "derivado"), ("D", 5.2, 5e9, 0.2, "verificado"), ("E", 3.0, 9e9, 0.2, "verificado"))]
_c = [dict(ticker=t_, maturity="2027-01-01", days=d_, meses_365_12=d_ / _m.MES, v=v_, punta_pct=0.3, tem_real_medio_365_12=0.005, tem_real_365_12=0.005) for t_, d_, v_ in (("X", 158, 1e7), ("Y", 140, 5e9), ("Z", 260, 5e9))]
_r = _m.ref_carry(_f, _c)
assert _r["fija"]["ticker"] == "D" and _r["cer"]["ticker"] == "Y" and set(_r["fuera"]) == {"A", "B", "C", "X"} and _m.ref_carry([], _c)["fija"] is None and _m.punta({"px_bid": 101, "px_ask": 99}) == (None, None)
print("AC ok: exploración %.2f%% del NAV por idea; hipótesis validadas sin capital; toque %.2fR contra cierre %.2fR; %d gemelos (percentil %.0f); SPY con dividendo %.3f%% contra %.3f%%"
      % (z["risk_pct"], e1["AB-Z"]["r"], e1["AB-Z"]["r_stop_cierre"], g1["n"], g1["percentil"], b3["nav"]["bench"]["spy_tr_cum_pct"], b3["nav"]["bench"]["spy_cum_pct"]))
print("TODOS LOS TESTS OK (incl. AC)")

# AD. motor 2.1: cupo de 30 con reserva para Argentina, máximo de NAV oficial, sector GICS, risk pro forma con país y moneda,
# control UUP del dólar y corte de cupón de los hard-dollar
us_pos = lambda i: {"sleeve": "exploration", "instrument": "U%d.US" % i, "issuer": "U%d" % i, "asset_class": "cfd", "risk_to_stop_usd": 20}
ar_pos = lambda i: {"sleeve": "exploration", "instrument": "AR%d" % i, "issuer": "AR%d" % i, "asset_class": "stock_ar", "country": "AR", "risk_to_stop_usd": 20}
expAR = dict(exp, id="AD-AR", instrument="METR", issuer="METR", asset_class="stock_ar", ccy="ARS", venue="Cocos", country="AR", margin_class=None, sector="Utilities (gas)",
             targets=[115.0], stop=95.0, horizon_days=30, adv_usd=1e9, multiplier=1)
st14 = dict(stX, cash_usd=9000, positions=[us_pos(i) for i in range(12)] + [ar_pos(i) for i in range(2)])
assert siz(st14, exp)["ok"] and siz(st14, expAR)["ok"], "con 14 (12 de EE.UU. y 2 de Argentina) entran una de EE.UU. y una de Argentina"
st22 = dict(st14, positions=[us_pos(i) for i in range(22)] + [ar_pos(i) for i in range(2)])
r23 = siz(st22, exp)
assert not r23["ok"] and [c for c in r23["checks"] if c["name"] == "cupo_exploracion_fuera_de_argentina" and not c["ok"]], "la 23 fuera de Argentina no entra"
assert siz(st22, expAR)["ok"], "los 8 lugares de Argentina siguen libres"
st30 = dict(st14, positions=[us_pos(i) for i in range(22)] + [ar_pos(i) for i in range(8)])
assert not siz(st30, expAR)["ok"], "30 lugares en total"
assert XP["max_positions"] == 30 and XP["reserva_ar"] == 8 and XP["max_open_risk"] == 0.075 and XP["max_notional"] == 0.9 and XP["risk_per_idea"] == 0.0025
# máximo de NAV: una barra provisoria no lo sube; el re-marcado oficial del mismo día lo fija (CIOW_20261226_3)
pk0 = stepB(dict(copy.deepcopy(seed), pending_orders=[dict(ordC, qty=300)]), pxC, "2026-12-22")["state"]
base_pk = pk0["peak_nav"]
pxP = lambda c, prov: {"SPYD": {"ccy": "USD", "source": "t", "closes": pxC["SPYD"]["closes"] + [dict({"date": "2026-12-23", "o": 13.5, "h": c, "l": 13.5, "c": c}, **({"provisional": True} if prov else {}))]}}
pk1 = stepB(copy.deepcopy(pk0), pxP(14.5, True), "2026-12-23")
assert pk1["state"]["nav_usd"] > base_pk and pk1["state"]["peak_nav"] == base_pk and pk1["state"]["dd_pct"] == 0 and pk1["nav"]["provisional"], (pk1["state"]["peak_nav"], base_pk)
pk2 = stepB(pk1["state"], pxP(14.0, False), "2026-12-24")
assert pk2["state"]["peak_nav"] == pk2["state"]["nav_usd"] < pk1["state"]["nav_usd"] and pk2["state"]["dd_pct"] == 0 and not pk2["nav"]["provisional"], pk2["state"]["peak_nav"]
pk3 = stepB(pk2["state"], pxP(13.9, False), "2026-12-24")  # re-marcado del mismo día más bajo: el máximo es el de ese día, no el anterior
assert pk3["state"]["peak_nav"] == pk3["state"]["nav_usd"] and pk3["state"]["dd_pct"] == 0, (pk3["state"]["peak_nav"], pk3["state"]["nav_usd"])
mig = copy.deepcopy(pk0)
mig["peak_nav"] = 10038.74
mig["engine"].pop("peak_oficial", None)
pkm = stepB(mig, pxC, "2026-12-22")
assert pkm["state"]["peak_nav"] == max(10025.82, pkm["state"]["nav_usd"]) and any("peak_nav" in x for x in pkm["audit"]), (pkm["state"]["peak_nav"], pkm["audit"])
# sector: textos libres al mismo sector GICS (CIO_20261225_2)
pkS = stepB(dict(copy.deepcopy(seed), pending_orders=[dict(ordC, qty=1, sleeve="exploration", strategy_tag="us_mean_reversion", instrument="SPYD", sector="Healthcare (biotecnología)", stop=12.0, targets=[15.0], idea_id="AD-S1"),
                                                      dict(ordC, qty=1, sleeve="exploration", strategy_tag="us_mean_reversion", instrument="SPYD", sector="Health Care (farmacéutica)", stop=12.0, targets=[15.0], idea_id="AD-S2")]), pxC, "2026-12-22")
assert list(pkS["state"]["exposures_pct"]["by_sector"]) == ["Health Care"], pkS["state"]["exposures_pct"]["by_sector"]
vieja2 = dict(stX, engine={"version": "2.0.1"}, exposures_pct={"by_sleeve": {"systematic": 50}, "by_sector": {"Health Care (farmacéutica)": 20.0, "Healthcare (biotecnología)": 12.0}})
cs = siz(vieja2, dict(exp, sector="Health Care (diagnóstico)", issuer="DX", instrument="DX.US"))
assert close(cs["caps_qty"]["sector"], 3.0, 1e-6), cs["caps_qty"]  # 35% − 32% = 3% del NAV = 300 USD a 100 USD
assert any("GICS" in x for x in val(exp, sector="Consumo")["warnings"]) and not any("GICS" in x for x in val(exp, sector="Consumer Staples (bebidas)")["warnings"])
# risk: ventana corta con aviso; pro forma de una orden en pesos con su moneda y su país (RSK_20261225_1)
wcsv(os.path.join(rootY, "hist/us/CORTA.csv"), ["date", "c", "v"], [(d, c, 1e6) for d, c in zip(daysY[-120:], path_from(rs[-120:], 30.0))])
yC = run("risk", "--state", w("stYC.json", dict(stY0, positions=[{"instrument": "CORTA.US", "asset_class": "cfd", "ccy": "USD", "direction": "long", "qty": 10, "notional_usd": 1000.0, "mv_usd": 0.0}])), "--data", rootY, "--params", P, "--asof", "2026-12-11")
assert yC["libro"]["n_obs"] < 200 and yC["libro"]["ventana_corta_por"] == ["CORTA.US"] and any("80%" in x for x in yC["warnings"]), (yC["libro"], yC["warnings"])
ordA = {"idea_id": "AD-A", "instrument": "TSTA", "asset_class": "stock_ar", "ccy": "ARS", "direction": "long", "qty": 50, "sleeve": "exploration"}
yP = run("risk", "--state", w("stYP.json", dict(stY0, pending_orders=[ordA])), "--data", rootY, "--params", P, "--asof", "2026-12-11", "--proforma", w("pfYP.json", {"ordenes": [{"key": "TSTA", "weight": 0.15}]}))
yQ = run("risk", "--state", w("stYQ.json", dict(stY0, positions=[{"instrument": "TSTA", "asset_class": "stock_ar", "ccy": "ARS", "direction": "long", "qty": 50, "mv_usd": 1500.0, "entry_px": 14000.0, "last_px": 14000.0}])), "--data", rootY, "--params", P, "--asof", "2026-12-11")
s2P = [s_["pro_forma_pnl_pct"]["ordenes"] for s_ in yP["stress"] if s_["scenario"].startswith("2")][0]
s2Q = [s_["pnl_pct"] for s_ in yQ["stress"] if s_["scenario"].startswith("2")][0]
assert s2P == s2Q == -4.5 and yP["pro_forma"]["ordenes"]["var95_hist_pct"] == yQ["libro"]["var95_hist_pct"], (s2P, s2Q, yP["pro_forma"]["ordenes"], yQ["libro"])
yP2 = run("risk", "--state", w("stYP2.json", stY0), "--data", rootY, "--params", P, "--asof", "2026-12-11", "--proforma", w("pfYP2.json", {"ordenes": [{"key": "TSTA", "weight": 0.15, "asset_class": "stock_ar", "ccy": "ARS", "country": "AR"}]}))
assert [s_["pro_forma_pnl_pct"]["ordenes"] for s_ in yP2["stress"] if s_["scenario"].startswith("2")][0] == -4.5
# regime: control UUP cuando el dólar amplio está viejo, sin cambiar el score (MAC_20261223_1)
dU = mkregime("rgU", usd_chg=0.05)
dUd = bdays("2025-11-03", "2026-12-04")
wcsv(os.path.join(dU, "hist/fred/DTWEXBGS.csv"), ["date", "v"], [(d, 100.0 * (1.05 if d >= "2026-11-02" else 1.0)) for d in dUd])  # 7 días de rezago
u0 = run("regime", "--data", dU, "--params", P, "--asof", "2026-12-11")
dol0 = [c for c in u0["components"] if c["name"] == "dolar"][0]
assert dol0["stale"] and "control_uup" not in dol0, dol0  # sin UUP en la capa: nada
uD = bdays("2025-11-03", "2026-12-11")
wcsv(os.path.join(dU, "hist/us/UUP.csv"), ["date", "c"], [(d, 28.0 * (0.98 if d >= "2026-10-01" else 1.0)) for d in uD])
u1 = run("regime", "--data", dU, "--params", P, "--asof", "2026-12-11")
dol1 = [c for c in u1["components"] if c["name"] == "dolar"][0]
assert dol1["value"] == -1 and dol1["control_uup"]["valor_con_los_mismos_umbrales"] == 1 and u1["score"] == u0["score"] and any("UUP" in x for x in u1["notes"]), (dol1, u1["notes"])
# corte de cupón de los hard-dollar: validate avisa y score marca (AR_20261225_1)
cortes = {"AL35D": [{"ex": "2027-01-08", "pago": "2027-01-11", "cupon": 2.0625, "amort": 0.0}]}
hd = full({"id": "AD-HD", "sleeve": "exploration", "strategy_tag": "ar_hd_duration", "instrument": "AL35D", "asset_class": "bond", "direction": "long", "ccy": "USD", "multiplier": 0.01,
           "entry": {"type": "MKT", "price": 76.0}, "stop": 74.0, "targets": [79.0], "atr": 0.8, "created_at": "2026-12-25T15:00:00Z", "horizon_days": 20, "adv_usd": 1e7},
          charter_version="1.13", prob_t1=0.45, stop_basis="toque")
pxHD = {"asof": "2026-12-24", "mep": {"value": 1600}, "items": {"AL35D": {"ccy": "USD", "source": "t", "closes": [{"date": "2026-12-24", "c": 76.1}]}}, "cortes": cortes}
vh = run("validate", "--idea", w("vh.json", hd), "--params", P, "--prices", w("pxhd.json", pxHD))
assert vh["ok"] and vh["computed"]["cruza_corte"][0]["ex"] == "2027-01-08" and close(vh["computed"]["cruza_corte"][0]["caida_estimada_pct"], 2.71, 1e-2) and any("corte" in x for x in vh["warnings"]), vh
vh2 = run("validate", "--idea", w("vh2.json", dict(hd, horizon_days=10)), "--params", P, "--prices", w("pxhd.json", pxHD))
assert "cruza_corte" not in vh2["computed"] and not any("corte del" in x for x in vh2["warnings"])
vhh = run("validate", "--idea", w("vhh.json", dict(hip, id="AD-HH", instrument="AL35D", entry={"type": "MKT", "price": 76.0}, stop=74.0, targets=[79.0], atr=0.8, created_at="2026-12-25", horizon_days=20)), "--params", P, "--prices", w("pxhd.json", pxHD))
assert vhh["ok"] and vhh["computed"].get("cruza_corte"), vhh
DC = os.path.join(W, "dcortes")
wcsv(os.path.join(DC, "hist/ar/AL35D.csv"), ["date", "o", "h", "l", "c"], [(d, 76.0, 76.5, 75.5, 76.0 if d < "2027-01-08" else 74.0) for d in bdays("2026-09-01", "2027-01-15")])
json.dump({"items": cortes}, open(os.path.join(DC, "hist/ar_cortes.json"), "w"))
sc = run("score", "--ideas", w("schd.json", [dict(hd, created_at="2026-12-28T12:00:00Z")]), "--data", DC, "--params", P, "--asof", "2027-01-15")["scores"][0]
assert sc["estado"] == "cerrada" and sc["cruza_corte"] == ["2027-01-08"] and sc["motivo"] == "stop", sc
print("AD ok: cupo 30 con 8 para Argentina; máximo de NAV oficial %.2f con provisorio %.2f; sector GICS; pro forma AR %.1f%%; UUP %+d contra DTWEXBGS %+d; corte de AL35D %.2f%%"
      % (pk2["state"]["peak_nav"], pk1["state"]["nav_usd"], s2P, dol1["control_uup"]["valor_con_los_mismos_umbrales"], dol1["value"], vh["computed"]["cruza_corte"][0]["caida_estimada_pct"]))
print("TODOS LOS TESTS OK (incl. AD)")

import importlib.util as _iu2
_e = _iu2.spec_from_file_location("eng_t", E[1]); EN = _iu2.module_from_spec(_e); _e.loader.exec_module(EN)
EN_t1, EN_replay = EN.toco_t1, lambda i, b: EN.replay_core(EN.Params(json.load(open(P))), i, b)
# AE. motor 2.2: mínimos con el núcleo, neto de EE.UU., entrada con límite y anulación, gemelos de la misma fecha, fuente de prob_t1, escenario 7
sysp = lambda pc: stepZ(dict(copy.deepcopy(seed), pending_orders=[dict(ordC, qty=int(pc * 100 / 13.5))]), pxC, "2026-12-22", rules=RU(False))["state"]
s50, s30 = sysp(50), sysp(30)
assert s50["sleeves"]["core"]["range"] == [0, 50] and s50["sleeves"]["tactical"]["range"][0] == 0 and s50["sleeves"]["opportunistic"]["range"][0] == 0 and s50["sleeves"]["cash"]["range"] == [10, 50], s50["sleeves"]
assert s30["sleeves"]["core"]["range"] == [25, 50], "con el núcleo en 30% vuelven los mínimos del régimen"
ck5 = {x["name"]: x for x in run("check", "--state", w("ae5.json", s50), "--params", P)["limits"]}
assert ck5["sleeve:core"]["status"] == "ok" and ck5["sleeve:core"]["limit"][0] == 0 and "núcleo" in s50["sleeves_note"], ck5["sleeve:core"]
# neto en acciones de EE.UU.
largo = lambda i, n, d="long", k=None: {"sleeve": "exploration", "instrument": k or "N%d.US" % i, "issuer": "N%d" % i, "asset_class": "cfd", "margin_class": "stock", "country": "US", "direction": d, "notional_usd": n, "risk_to_stop_usd": 10}
sN = dict(stX, positions=[largo(i, 780) for i in range(5)])  # 39% del NAV neto
nr = siz(sN, exp, "RISK-OFF")
assert not nr["ok"] and [c for c in nr["checks"] if c["name"] == "exploracion_neto_acciones_us" and not c["ok"]] and nr["qty"] > 3, nr
assert siz(sN, exp, "NEUTRAL")["ok"], "en NEUTRAL el tope es 60%"
assert siz(sN, dict(exp, direction="short", stop=105.0, targets=[95.0]), "RISK-OFF")["ok"], "una venta baja el neto"
assert siz(dict(sN, positions=sN["positions"] + [largo(9, 500, "short")]), exp, "RISK-OFF")["ok"], "las ventas restan"
assert siz(dict(sN, positions=[largo(i, 780, k="GLD.US") for i in range(1)] + sN["positions"][:4]), exp, "RISK-OFF")["ok"], "el oro no es acciones de EE.UU."
assert not [c for c in siz(sN, expAR, "RISK-OFF")["checks"] if "neto" in c["name"]]
# orden de entrada: límite a la referencia + 0,3 ATR por 2 ruedas y anulación al llenarse
e15 = dict(exp, charter_version="1.15", stop=95.0, targets=[108.0], atr=2.5, prob_t1_fuente="juicio", prob_t1=0.45)
z15 = siz(stX, e15, "NEUTRAL", )
assert z15["ok"] and z15["orden"]["type"] == "LMT" and close(z15["orden"]["price"], 100.75) and z15["orden"]["valid_sessions"] == 2 and z15["orden"]["control_fill"] == {"stop_min_atr": 1.0, "min_rr": 1.0}, z15.get("orden")
assert "orden" not in siz(stX, exp, "NEUTRAL"), "las ideas del charter 1.14 siguen a mercado"
assert close(val(dict(e15, direction="short", stop=105.0, targets=[92.0]))["computed"]["orden"]["price"], 99.25)
def fila15(bars, **k):
    o = {"idea_id": "AE", "instrument": "KO.US", "venue": "Exness", "asset_class": "cfd", "margin_class": "stock", "ccy": "USD", "direction": "long", "qty": 4, "valid_from": "2026-12-28",
         "stop": 95.0, "targets": [108.0], "atr": 2.5, "sleeve": "exploration", "strategy_tag": "us_mean_reversion", "stop_basis": "toque", "prob_t1": 0.5, **z15["orden"], **k}
    return stepB(dict(copy.deepcopy(seed), pending_orders=[o]), {"KO.US": {"ccy": "USD", "source": "t", "closes": bars}}, bars[-1]["date"])
B_ = lambda d, o, h, l, c: {"date": d, "o": o, "h": h, "l": l, "c": c}
f1 = fila15([B_("2026-12-28", 100.2, 101.5, 99.8, 101.0)])
assert close(f1["state"]["positions"][0]["entry_px"], round(100.2 * 1.0003, 6)), "abre bajo el límite: entra a la apertura con el slippage de una orden a mercado"
f1b = fila15([B_("2026-12-28", 100.74, 101.5, 99.8, 101.0)])
assert f1b["state"]["positions"][0]["entry_px"] == 100.75, "el slippage no pasa del límite"
f2 = fila15([B_("2026-12-28", 102.0, 103.0, 101.2, 102.5)])
assert not f2["state"]["positions"] and len(f2["state"]["pending_orders"]) == 1, "primera rueda sin tocar el límite: sigue viva"
f3 = fila15([B_("2026-12-28", 102.0, 103.0, 101.2, 102.5), B_("2026-12-30", 102.0, 103.0, 101.0, 102.5)])
assert not f3["state"]["pending_orders"] and f3["idea_updates"][0]["set"]["status"] == "expired" and "2 ruedas" in f3["idea_updates"][0]["set"]["expired"]["reason"], f3["idea_updates"]
f4 = fila15([B_("2026-12-28", 97.0, 98.0, 96.5, 97.5)])  # abre a 0,8 ATR del stop
assert not f4["state"]["positions"] and not f4["ledger"] and f4["anuladas"][0]["motivo"].startswith("el stop queda a 0.81 ATR") and f4["idea_updates"][0]["set"]["expired"]["anulada"], f4.get("anuladas")
f5 = fila15([B_("2026-12-28", 101.6, 102.0, 100.6, 101.0)], targets=[106.0])  # entra a 100,75: (106 − 100,75) / 5,75 = 0,91
assert not f5["state"]["positions"] and "ganancia/riesgo" in f5["anuladas"][0]["motivo"], f5.get("anuladas")
f6 = fila15([dict(B_("2026-12-28", 97.0, 98.0, 96.5, 97.5), provisional=True)])
assert len(f6["state"]["pending_orders"]) == 1 and f6["alertas_provisorias"][0]["tipo"] == "anulacion_posible_con_barra_provisoria", f6["alertas_provisorias"]
# hallazgos de la revisión del 28-dic: orden sin los campos, sin valid_from, barra que falta, alerta de una orden vencida, cripto con valid_from del día siguiente
cruda = {k: None for k in ("control_fill", "valid_sessions", "valid_until", "ref_px")}
g1 = fila15([B_("2026-12-28", 97.0, 98.0, 96.5, 97.5)], **dict(cruda, type="MKT", price=100.0, charter_version="1.15"))
assert g1["anuladas"] and [x for x in g1["warnings"] if "ORDEN COMPLETADA" in x], "si el CIO no copia la regla, la aplica el motor"
g2 = fila15([B_("2026-12-28", 97.0, 98.0, 96.5, 97.5)], **dict(cruda, type="MKT", price=100.0, charter_version="1.14", valid_until="2026-12-30"))
assert len(g2["state"]["positions"]) == 1 and not g2.get("anuladas"), "las órdenes del charter 1.14 siguen a mercado"
g3 = fila15([B_("2026-12-28", 102.0, 103.0, 101.2, 102.5)], valid_from=None)
assert g3["state"]["pending_orders"][0]["valid_from"] == "2026-12-28"
g4 = fila15([B_("2026-12-28", 102.0, 103.0, 101.2, 102.5), B_("2026-12-30", 100.0, 101.0, 99.0, 100.5)])
assert not g4["state"]["positions"] and not g4["state"]["pending_orders"], "falta la barra del 29: la orden vence igual el 29"
g5 = fila15([B_("2026-12-28", 102.0, 103.0, 101.2, 102.5), B_("2026-12-29", 102.0, 103.0, 101.2, 102.5), dict(B_("2026-12-30", 100.0, 101.0, 99.0, 100.5), provisional=True)])
assert not g5["state"]["pending_orders"] and not g5["alertas_provisorias"], "una orden vencida no avisa un llenado posible"
oA = {"idea_id": "AE-C", "instrument": "ADA", "venue": "Binance", "asset_class": "crypto", "ccy": "USD", "direction": "long", "qty": 1000, "type": "MKT", "valid_from": "2026-12-29", "valid_until": "2026-12-31", "decided_at": "2026-12-28T12:58:00Z",
      "stop": 0.10, "targets": [0.15], "sleeve": "exploration", "strategy_tag": "crypto_trend", "charter_version": "1.14"}
bA = [B_("2026-12-28", 0.12, 0.125, 0.118, 0.121), B_("2026-12-29", 0.122, 0.125, 0.119, 0.123), B_("2026-12-30", 0.13, 0.131, 0.128, 0.129)]
cA = lambda **k: stepB(dict(copy.deepcopy(seed), pending_orders=[dict(oA, **k)]), {"ADA": {"ccy": "USD", "source": "t", "closes": bA}}, "2026-12-30")["state"]["positions"][0]["entry_date"]
assert cA() == "2026-12-29" and cA(valid_from="2026-12-28") == "2026-12-29" and cA(decided_at=None) == "2026-12-30", "cripto: el día UTC siguiente a la decisión, ni antes ni después"
assert [x for x in val(dict(e15, stop=98.0, targets=[104.0]))["warnings"] if "nace anulada" in x] and not [x for x in val(e15)["warnings"] if "nace anulada" in x]
# score: la misma regla en hipótesis; gemelos de la misma fecha; Brier por fuente
DF = os.path.join(W, "dfecha")
dias_ = bdays("2025-06-02", "2026-12-31")
def serie(k, seed_, final=None):
    g_, px0, out_ = _rnd.Random(seed_), 100.0, []
    for d in dias_:
        o__ = px0 * (1 + g_.gauss(0, 0.003)); c__ = o__ * (1 + g_.gauss(0.0004, 0.01)) if d < "2026-12-01" or final is None else o__ * (1 + final)
        out_.append((d, o__, max(o__, c__) * 1.003, min(o__, c__) * 0.997, c__, 1e6)); px0 = c__
    wcsv(os.path.join(DF, "hist/us/%s.csv" % k), ["date", "o", "h", "l", "c", "v"], out_)
    return out_
sA = serie("AAA", 1, 0.012)
for i in range(40):
    serie("T%02d" % i, 100 + i, 0.006 if i % 2 else -0.004)
json.dump({"items": dict({"AAA.US": "us"}, **{"T%02d.US" % i: "us" for i in range(40)}, **{"XX.US": "etf"})}, open(os.path.join(DF, "hist/mercados.json"), "w"))
ref_ = [r for r in sA if r[0] < "2026-12-02"][-1][4]
hA = {"id": "20261202-EQ-H01", "status": "hypothesis", "head": "EQ", "instrument": "AAA.US", "direction": "long", "strategy_tag": "us_mean_reversion", "entry": {"type": "MKT", "price": ref_}, "stop": ref_ * 0.95,
      "targets": [ref_ * 1.06], "atr": ref_ * 0.02, "horizon_days": 20, "prob_t1": 0.4, "prob_t1_fuente": "juicio", "stop_basis": "toque", "motivo": "x", "charter_version": "1.15", "created_at": "2026-12-02T12:00:00Z", "issuer": "AAA"}
hB = dict(hA, id="20261202-EQ-H02", stop=ref_ * 0.985, prob_t1_fuente="base_generador")  # stop a 0,75 ATR de la referencia: se anula al llenarse
sf = run("score", "--ideas", w("aeid.json", [hA, hB]), "--data", DF, "--params", P, "--asof", "2026-12-31", "--n", "60")
rA, rB = sf["scores"]
gf = rA["gemelos_fecha"]
assert rA["estado"] == "cerrada" and rA["regla_entrada"]["type"] == "LMT" and gf["mercado"] == "us" and gf["n"] >= 10 and gf["exceso_r"] > 0.3 and gf["n"] + gf["sin_entrar"] <= 40 and gf["completo"], (rA["estado"], gf)
assert rB["estado"] == "anulada" and rB["sin_regla"]["estado"] in ("cerrada", "pendiente") and rB["sin_regla"]["r"] is not None, rB
assert sf["resumen"]["prob_t1:juicio"]["n"] == 1 and sf["resumen"]["todas"]["n_gemelos_fecha"] == 1 and sf["resumen"]["todas"]["percentil_gemelos_fecha"] == gf["percentil"], sf["resumen"].keys()
assert run("score", "--ideas", w("aeid2.json", [hA]), "--data", DF, "--params", P, "--asof", "2026-12-31", "--n", "60")["scores"][0]["gemelos_fecha"] == gf, "siempre da lo mismo"
# con decisión del CIO la entrada se cuenta desde que rigió la orden, y el toque de T1 desde que entró
hC = dict(hA, id="20261202-EQ-03", status="closed", sleeve="exploration", asset_class="cfd", cio_decision={"decision": "approved", "ts": "2026-12-04T12:58:00Z"})
rC = run("replay", "--idea", w("aeid3.json", hC), "--path", w("aepath3.json", [B_(d, 100, 101, 99, 100) for d in ("2026-12-02", "2026-12-03", "2026-12-04", "2026-12-07")]), "--params", w("aeP.json", json.load(open(P))))
assert rC.get("entry_date") in (None, "2026-12-04"), rC
hD = dict(hA, id="20261202-EQ-04", entry={"type": "MKT", "price": 100.0}, stop=95.0, targets=[107.0], atr=2.5)
pD = [B_("2026-12-02", 102.0, 107.5, 101.5, 102.0), B_("2026-12-03", 100.5, 101.0, 99.5, 100.0), B_("2026-12-04", 96.0, 96.5, 94.0, 94.5)]
rD = EN_replay(hD, pD)
assert rD["entry_date"] == "2026-12-03" and rD["r_multiple"] < 0 and EN_t1(hD, pD, rD["entry_date"]) == 0 and EN_t1(hD, pD, "2026-12-02") == 1, rD
avisos = lambda **k: [x for x in val(dict(e15, **k))["warnings"] if "prob_t1" in x]
assert not avisos() and avisos(prob_t1_fuente=None) and avisos(base_rate={"prob_t1": 0.45}) and avisos(prob_t1=0.3846) and avisos(prob_t1_fuente="neutral", prob_t1=0.5) and avisos(prob_t1_fuente="base_generador") and avisos(prob_t1_fuente="base_generador", origen="candidata propia: x") and not avisos(prob_t1_fuente="base_generador", origen="candidata:20261224-ruptura_55-F") and avisos(prob_t1_fuente="base_propia")
assert not val(dict(e15, prob_t1_fuente="ojo"))["ok"] and not val(dict(e15, atr=None))["ok"] and not avisos(prob_t1_fuente="base_propia", prob_t1_base={"n": 40, "fuente": "x"})
# escenario 7 y sector de la cripto
s7 = [x for x in y1["stress"] if x["scenario"].startswith("7")][0]
assert close(s7["pnl_pct"], round(-0.1 * 5.7875 / 1.057875, 3), 1e-2) and s7["informativo"] and "5.79%" in s7["supuesto"], s7  # sólo TSTD (10% del NAV)
ada = full({"id": "AE-ADA", "sleeve": "exploration", "strategy_tag": "crypto_trend", "instrument": "ADA", "asset_class": "crypto", "direction": "long", "ccy": "USD", "entry": {"type": "MKT", "price": 0.12}, "stop": 0.11,
            "targets": [0.14], "atr": 0.008, "horizon_days": 20, "sector": "Cripto (capa 1)", "issuer": "ADA"}, venue="Binance", charter_version="1.15", prob_t1=0.4, prob_t1_fuente="juicio", stop_basis="toque")
assert val(ada)["ok"] and not [x for x in val(ada)["warnings"] if "GICS" in x], val(ada)
assert {str(d) for d in EN.feriados_nyse(2026)} == {"2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25"}
assert {str(d) for d in EN.feriados_nyse(2027)} == {"2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24"}
assert str(EN.ruedas_despues(_dt.date(2026, 12, 31), 2)) == "2027-01-04"
print("AE ok: mínimos en 0 con el núcleo en %.1f%%; neto EE.UU.; límite %.2f y %d anuladas; gemelos de la fecha %d (percentil %.0f); canje %.3f%% del NAV" % (
    s50["sleeves"]["systematic"]["pct"], z15["orden"]["price"], 2, gf["n"], gf["percentil"], s7["pnl_pct"]))
print("TODOS LOS TESTS OK (incl. AE)")
