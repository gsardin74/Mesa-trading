"""Curvas de renta fija argentina para la capa de datos (sin IA).

Con el maestro pipeline/ar_instruments.json, las cotizaciones de data912 y el CER del BCRA calcula:
- hard-dollar (especie D, USD MEP): TIR efectiva anual, duración modificada y vida promedio, con los flujos remanentes;
- Lecaps/Boncaps: TEM, TEA y TNA al pago final;
- Boncer cero cupón: tasa real (TEA y TEM) con el CER de 10 días hábiles antes de la liquidación;
- inflación breakeven mensual entre cada Boncer y la tasa fija de vencimiento más cercano (hasta 45 días).

Cada tasa mensual sale de dos maneras: con meses de 30 días (tem, la cotización de mercado de las Lecaps) y en doceavos de año
(sufijo _365_12: (1 + TEA)^(1/12) − 1, meses de 365/12 días), la única convención de los insumos del carry (charter sección 14).

Convenciones: liquidación T+1 hábil, ACT/365, precio de cotización como precio total (el cupón corrido de los
soberanos es chico). Todo resultado lleva el precio usado y su fuente.
"""
import datetime as dt
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
MES = 365 / 12  # doceavo de año: convención de los insumos del carry (AR_20261209_1, aprobada por Gastón el 15-dic-2026)


def _d(s):
    return dt.date.fromisoformat(str(s)[:10])


def next_business(d, n=1, holidays=()):
    while n > 0:
        d += dt.timedelta(days=1)
        if d.weekday() < 5 and d.isoformat() not in holidays:
            n -= 1
    return d


def prev_business(d, n, holidays=()):
    while n > 0:
        d -= dt.timedelta(days=1)
        if d.weekday() < 5 and d.isoformat() not in holidays:
            n -= 1
    return d


def irr(flows, price, settle):
    """flows [(fecha, monto)] futuros; devuelve (tir efectiva anual, duración modificada, vida promedio)."""
    ts = [((f - settle).days / 365.0, c) for f, c in flows if f > settle]
    if not ts or price <= 0:
        return None, None, None

    def pv(y):
        return sum(c / (1 + y) ** t for t, c in ts)

    lo, hi = -0.9, 5.0
    if (pv(lo) - price) * (pv(hi) - price) > 0:
        return None, None, None
    for _ in range(200):
        mid = (lo + hi) / 2
        if (pv(mid) - price) > 0:
            lo = mid
        else:
            hi = mid
    y = (lo + hi) / 2
    p = pv(y)
    mac = sum(t * c / (1 + y) ** t for t, c in ts) / p
    tot = sum(c for _, c in ts)
    return y, mac / (1 + y), sum(t * c for t, c in ts) / tot if tot else None


def build(quotes, cer_rows, today, holidays=()):
    master = json.load(open(os.path.join(HERE, "ar_instruments.json")))
    q = {}
    for k in ("ar_bonds", "ar_notes"):
        for s, r in ((quotes or {}).get(k) or {}).items():
            q[s] = r
    settle = next_business(today, 1, holidays)
    out = {"settle": settle.isoformat(), "conventions": "T+1 hábil, ACT/365, precio de cotización (último; si no hay, punta vendedora)",
           "conventions_mes": "tem, tem_real e infl_breakeven_mensual: meses de 30 días; los campos _365_12 (y meses_365_12): doceavos de año, la convención de los insumos del carry",
           "hard_dollar": [], "pesos_fixed": [], "pesos_cer": [], "breakevens": [], "warnings": []}

    def px(sym):
        r = q.get(sym) or {}
        p = r.get("c") or r.get("px_ask") or r.get("px_bid")
        return (float(p), r) if p else (None, r)

    # hard-dollar en especie D
    for t, b in master["hard_dollar"].items():
        sym = t + "D"
        p, r = px(sym)
        if not p:
            continue
        flows = [(_d(f), float(c) + float(a)) for f, c, a in b["flows"]]
        resid = 100 - sum(float(a) for f, c, a in b["flows"] if _d(f) <= settle)
        y, md, life = irr(flows, p, settle)
        if y is None:
            out["warnings"].append("sin TIR para %s (precio %s)" % (sym, p))
            continue
        out["hard_dollar"].append({"ticker": sym, "ley": b["ley"], "maturity": b["maturity"], "px": p, "v": r.get("v"),
                                   "tir": round(y, 5), "md": round(md, 3), "vida_promedio": round(life, 3),
                                   "residual": round(resid, 4), "paridad": round(p / resid, 4) if resid > 0 else None})
    # pesos: tasa fija
    for t, i in master["pesos"].items():
        if i["family"] != "FIXED" or not i.get("redemption"):
            continue
        p, r = px(t)
        mat = _d(i["maturity"])
        days = (mat - settle).days
        if not p or days <= 0:
            continue
        g = float(i["redemption"]) / p
        out["pesos_fixed"].append({"ticker": t, "kind": i.get("kind"), "maturity": i["maturity"], "days": days, "px": p, "v": r.get("v"),
                                   "redemption": i["redemption"], "tem": round(g ** (30 / days) - 1, 6),
                                   "tem_365_12": round(g ** (MES / days) - 1, 6), "meses_365_12": round(days / MES, 3), "tea": round(g ** (365 / days) - 1, 5),
                                   "tna": round((g - 1) * 365 / days, 5), "redemption_status": i.get("status", "verificado")})
    # pesos: CER cero cupón
    cer = {r["date"]: float(r["v"]) for r in cer_rows or [] if r.get("v") not in (None, "")}
    ref_date = prev_business(settle, 10, holidays).isoformat()
    cer_ref = cer.get(ref_date)
    if cer_ref is None and cer:
        ks = [k for k in sorted(cer) if k <= ref_date]
        cer_ref = cer[ks[-1]] if ks else None
    if cer_ref is None:
        out["warnings"].append("sin CER de referencia: no se calcula la tasa real")
    for t, i in master["pesos"].items():
        if i["family"] != "CER" or not i.get("cer_base") or cer_ref is None:
            continue
        fl = i.get("flows") or [{"date": i["maturity"], "interest": 0.0, "amortization": 100.0}]
        if not t.startswith("TZX") or i.get("coupon") or len(fl) != 1 or float(fl[0].get("interest") or 0):
            continue  # sólo Boncer cero cupón (TX con cupón, Lecer y duales: pendiente)
        p, r = px(t)
        mat = _d(i["maturity"])
        days = (mat - settle).days
        if not p or days < 30:
            continue  # a menos de 30 días el rezago del CER distorsiona la tasa real
        tech = 100 * cer_ref / float(i["cer_base"])
        rr = (tech / p) ** (365 / days) - 1
        out["pesos_cer"].append({"ticker": t, "maturity": i["maturity"], "days": days, "px": p, "v": r.get("v"), "valor_tecnico": round(tech, 4),
                                 "tir_real": round(rr, 5), "tem_real": round((1 + rr) ** (30 / 365) - 1, 6),
                                 "tem_real_365_12": round((1 + rr) ** (1 / 12) - 1, 6), "meses_365_12": round(days / MES, 3)})
    out["cer_ref"] = {"date": ref_date, "value": cer_ref}
    # breakevens fija / CER (vencimiento más cercano, hasta 45 días)
    for c in out["pesos_cer"]:
        cands = [f for f in out["pesos_fixed"] if abs((_d(f["maturity"]) - _d(c["maturity"])).days) <= 45]
        if not cands:
            continue
        f = min(cands, key=lambda f: abs((_d(f["maturity"]) - _d(c["maturity"])).days))
        out["breakevens"].append({"cer": c["ticker"], "fija": f["ticker"], "maturity_cer": c["maturity"], "maturity_fija": f["maturity"],
                                  "infl_breakeven_mensual": round((1 + f["tem"]) / (1 + c["tem_real"]) - 1, 6),
                                  "infl_breakeven_mensual_365_12": round((1 + f["tem_365_12"]) / (1 + c["tem_real_365_12"]) - 1, 6)})
    for k in ("hard_dollar", "pesos_fixed", "pesos_cer"):
        out[k].sort(key=lambda x: x["maturity"])
    return out
