"""Curvas de renta fija argentina para la capa de datos (sin IA).

Con el maestro pipeline/ar_instruments.json, las cotizaciones de data912 y el CER del BCRA calcula:
- hard-dollar (especie D, USD MEP): TIR efectiva anual, duración modificada y vida promedio, con los flujos remanentes;
- Lecaps/Boncaps: TEM, TEA y TNA al pago final;
- Boncer cero cupón: tasa real (TEA y TEM) con el CER de 10 días hábiles antes de la liquidación;
- inflación breakeven mensual entre cada Boncer y la tasa fija de vencimiento más cercano (hasta 45 días).

Cada tasa mensual sale de dos maneras: con meses de 30 días (tem, la cotización de mercado de las Lecaps) y en doceavos de año
(sufijo _365_12: (1 + TEA)^(1/12) − 1, meses de 365/12 días), la única convención de los insumos del carry (charter sección 14).

Además del último precio, cada letra y cada Boncer lleva la tasa al punto medio entre compra y venta (_medio) y el ancho de la punta
(punta_pct); punta_ancha marca las que pasan de 1%. La tasa publicada no cambia (AR_20261221_1). ref_carry elige con una regla fija la letra
y el Boncer de referencia de carry_v5 (AR_20261223_1): la letra con pago final verificado, volumen de al menos ARS 1.000 M y punta de hasta
1%, con el plazo más cercano a 4,5 meses y siempre entre 3 y 6; y el Boncer que cumple lo mismo con el vencimiento más cercano al de la letra (hasta 45 días).

dollar_linked: letras atadas al dólar mayorista (LELINK y duales D…, sin cupón). La tasa en dólares sale del punto medio contra el último A3500
publicado y la devaluación implícita, de compararla con la curva de Lecaps al mismo plazo (interpolada, también a punto medio). deval_ref
la da al plazo de la letra de referencia de ref_carry, sólo con especies de punta de hasta 1% (AR_20261209_2). El vencimiento se lee del
ticker. Los futuros de dólar de A3 siguen afuera: no hay fuente libre.

Convenciones: liquidación T+1 hábil, ACT/365, precio de cotización como precio total (el cupón corrido de los
soberanos es chico). Todo resultado lleva el precio usado y su fuente.
"""
import datetime as dt
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
REF_MESES, REF_RANGO, REF_VOL_MIN, REF_PUNTA_MAX, REF_CER_DIAS = 4.5, (3.0, 6.0), 1e9, 1.0, 45  # referencia de carry_v5, fijada el 2026-12-23 antes de su primera señal
HD_PUNTA_MAX, HD_VOL_MIN = 3.0, 50000.0  # hard-dollar: punta (%) y volumen del día (USD) desde los que el último precio se considera operable; sólo marcan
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


def cortes(holidays=(), desde="2025-01-01", master=None):
    """Cortes de cupón y amortización de los hard-dollar (AR_20261225_1). Por cada flujo del maestro: pago = fecha del flujo o el
    hábil siguiente; ex = el hábil anterior al pago, la primera rueda en que el comprador ya no cobra (liquidación T+1; coincide
    con las caídas de AL35D y AL30D del 8-ene-2026 y del 8-jul-2026). Mismas filas para la especie en pesos, D y C. Estimado:
    los feriados de años anteriores al de hist/feriados_ar.json no se conocen."""
    master = master or json.load(open(os.path.join(HERE, "ar_instruments.json")))
    hol = set(holidays or ())
    items = {}
    for t, b in master["hard_dollar"].items():
        rows = []
        for f, c, a in b.get("flows") or []:
            if f < desde:
                continue
            d = _d(f)
            pago = d if (d.weekday() < 5 and d.isoformat() not in hol) else next_business(d, 1, hol)
            rows.append({"ex": prev_business(pago, 1, hol).isoformat(), "pago": pago.isoformat(), "pago_teorico": f,
                         "cupon": round(float(c), 6), "amort": round(float(a), 6)})
        if rows:
            for sym in (t, t + "D", t + "C"):
                items[sym] = rows
    return items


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


def punta(r):
    """(punto medio, ancho en % del medio) o (None, None) si falta una punta o están cruzadas."""
    b, a = float(r.get("px_bid") or 0), float(r.get("px_ask") or 0)
    if b <= 0 or a <= 0 or a < b:
        return None, None
    m = (a + b) / 2
    return m, round((a - b) / m * 100, 3)


def ref_carry(fijas, cers, vol_cierre=None):
    """Letra y Boncer de referencia de carry_v5 con criterio fijo. Devuelve también por qué quedó afuera cada especie.
    El volumen es el mayor entre el de la consulta y el de la última rueda cerrada (vol_cierre): con la rueda recién abierta el del día
    no dice nada (el 23-dic a las 11:09 la referencia saltaba de T30A7 a S26F7 sólo por eso)."""
    fuera = {}
    vol = lambda x: max(float(x.get("v") or 0), float((vol_cierre or {}).get(x["ticker"]) or 0))  # noqa: E731

    def apta(x):
        mot = [m for m, malo in (("volumen menor a ARS 1.000 M", vol(x) < REF_VOL_MIN), ("sin las dos puntas", x.get("punta_pct") is None),
                                 ("punta de más de 1%", (x.get("punta_pct") or 0) > REF_PUNTA_MAX),
                                 ("pago final sin verificar", x.get("redemption_status", "verificado") != "verificado")) if malo]
        if mot:
            fuera[x["ticker"]] = "; ".join(mot)
        return not mot

    f = min((x for x in fijas if apta(x) and REF_RANGO[0] <= x["meses_365_12"] <= REF_RANGO[1]), key=lambda x: (abs(x["meses_365_12"] - REF_MESES), -vol(x)), default=None)
    c = min((x for x in cers if apta(x) and f and abs(x["days"] - f["days"]) <= REF_CER_DIAS), key=lambda x: (abs(x["days"] - f["days"]), -vol(x)), default=None)
    return {"rule_version": "carry_v5", "cer_real_source": "punto_medio", "criterio": "plazo más cercano a 4,5 meses, entre 3 y 6; ARS 1.000 M o más en la última rueda cerrada o en la del día; punta de hasta 1%; pago final verificado",
            "fija": f and {k: f[k] for k in ("ticker", "maturity", "tem_medio_365_12", "tem_365_12", "meses_365_12", "punta_pct", "v")},
            "cer": c and {k: c[k] for k in ("ticker", "maturity", "tem_real_medio_365_12", "tem_real_365_12", "meses_365_12", "punta_pct", "v")}, "fuera": fuera}


MES_TK = {"E": 1, "F": 2, "M": 3, "A": 4, "Y": 5, "J": 6, "L": 7, "G": 8, "S": 9, "O": 10, "N": 11, "D": 12}


def interp(puntos, x):
    """Interpolación lineal; afuera del rango, el extremo más cercano. Devuelve (valor, extrapolado)."""
    ps = sorted(puntos)
    if not ps:
        return None, None
    if x <= ps[0][0] or x >= ps[-1][0]:
        return (ps[0] if x <= ps[0][0] else ps[-1])[1], not ps[0][0] - 0.05 <= x <= ps[-1][0] + 0.05
    for (a, u), (b, v) in zip(ps, ps[1:]):
        if a <= x <= b:
            return u + (v - u) * (x - a) / (b - a), False


def dollar_linked(q, fijas, a3500, settle, ref=None):
    """Devaluación implícita del mercado: LELINK contra Lecaps, al punto medio y en doceavos de año."""
    curva = [(f["meses_365_12"], f["tem_medio_365_12"]) for f in fijas if f.get("tem_medio_365_12") is not None and not f.get("punta_ancha")]
    a = a3500[-1] if a3500 else None
    if not a or not curva:
        return None
    e, out = float(a["v"]), []
    for s, r in q.items():
        if len(s) != 5 or s[0] != "D" or not s[1:3].isdigit() or s[3] not in MES_TK or not s[4].isdigit():
            continue
        try:
            mat = dt.date(2020 + int(s[4]), MES_TK[s[3]], int(s[1:3]))
        except ValueError:
            continue
        pm, anc = punta(r)
        days = (mat - settle).days
        if not pm or days <= 0:
            continue
        m = days / MES
        tu = (100 * e / pm) ** (MES / days) - 1
        tl, ex = interp(curva, m)
        out.append({"ticker": s, "maturity": mat.isoformat(), "days": days, "meses_365_12": round(m, 3), "px_medio": pm, "punta_pct": anc, "punta_ancha": anc > REF_PUNTA_MAX,
                    "v": r.get("v"), "q_op": r.get("q_op"), "iliquida": (r.get("q_op") or 0) < 20, "tem_usd_medio_365_12": round(tu, 6), "tea_usd": round((1 + tu) ** 12 - 1, 5),
                    "tem_lecap_365_12": round(tl, 6), "lecap_extrapolada": ex, "deval_implicita_365_12": round((1 + tl) / (1 + tu) - 1, 6)})
    out.sort(key=lambda x: x["maturity"])
    buenos = [(x["meses_365_12"], x["deval_implicita_365_12"]) for x in out if not x["punta_ancha"]]
    d, ex = interp(buenos, ref["meses_365_12"]) if ref and buenos else (None, None)
    # por plazo, aunque no haya letra de referencia ese día (AR_20261225_2): dice con qué especies y si está extrapolada
    usa, calidad = (buenos, "punta de hasta 1%") if buenos else ([(x["meses_365_12"], x["deval_implicita_365_12"]) for x in out], "sólo puntas anchas")
    plazos = []
    for m_ in (3, 4, 5, 6):
        d_, ex_ = interp(usa, m_) if usa else (None, None)
        if d_ is not None:
            plazos.append({"meses_365_12": m_, "deval_implicita_365_12": round(d_, 6), "extrapolada": ex_, "calidad": calidad})
    return {"a3500": e, "a3500_date": a["date"], "nota": "vencimiento leído del ticker; punto medio; iliquida: menos de 20 operaciones; deval_implicita = (1 + TEM de la Lecap al mismo plazo) / (1 + TEM en USD) − 1",
            "deval_plazos": plazos, "items": out, "deval_ref": None if d is None else {"plazo_de": ref["ticker"], "meses_365_12": ref["meses_365_12"], "deval_implicita_365_12": round(d, 6), "extrapolada": ex,
                                                               "con": [x["ticker"] for x in out if not x["punta_ancha"]]}}


def build(quotes, cer_rows, today, holidays=(), a3500_rows=(), vol_cierre=None):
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
        prox = next(((f, c, a) for f, c, a in b["flows"] if _d(f) >= settle), None)
        if prox:
            pg = _d(prox[0]) if (_d(prox[0]).weekday() < 5 and prox[0] not in holidays) else next_business(_d(prox[0]), 1, holidays)
            prox = {"pago": pg.isoformat(), "ex": prev_business(pg, 1, holidays).isoformat(), "cupon": float(prox[1]), "amort": float(prox[2]),
                    "caida_estimada_pct": round((float(prox[1]) + float(prox[2])) / p * 100, 2)}
        # qué tan operable es el precio que fija la TIR (AR_20261228_1): puntas, volumen en nominales y en USD, y la TIR al punto medio
        pm, anc = punta(r)
        ymid, mdm, _ = irr(flows, pm, settle) if pm else (None, None, None)
        v_usd = max(float(r.get("v") or 0), float((vol_cierre or {}).get(sym) or 0)) * p / 100  # con la rueda recién abierta manda el volumen de la anterior
        out["hard_dollar"].append({"ticker": sym, "ley": b["ley"], "maturity": b["maturity"], "px": p, "v": r.get("v"), "proximo_pago": prox,
                                   "px_bid": r.get("px_bid"), "px_ask": r.get("px_ask"), "px_medio": pm, "punta_pct": anc, "punta_ancha": anc is None or anc > HD_PUNTA_MAX,
                                   "v_usd": round(v_usd), "q_op": r.get("q_op"), "iliquida": v_usd < HD_VOL_MIN, "tir_medio": round(ymid, 5) if ymid is not None else None,
                                   "operable": anc is not None and anc <= HD_PUNTA_MAX and v_usd >= HD_VOL_MIN,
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
        pm, anc = punta(r)
        out["pesos_fixed"].append({"ticker": t, "kind": i.get("kind"), "maturity": i["maturity"], "days": days, "px": p, "v": r.get("v"),
                                   "redemption": i["redemption"], "tem": round(g ** (30 / days) - 1, 6),
                                   "tem_365_12": round(g ** (MES / days) - 1, 6), "meses_365_12": round(days / MES, 3), "tea": round(g ** (365 / days) - 1, 5),
                                   "tna": round((g - 1) * 365 / days, 5), "redemption_status": i.get("status", "verificado"),
                                   "px_medio": pm, "punta_pct": anc, "punta_ancha": anc is None or anc > REF_PUNTA_MAX,
                                   "tem_medio_365_12": round((float(i["redemption"]) / pm) ** (MES / days) - 1, 6) if pm else None})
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
        pm, anc = punta(r)
        out["pesos_cer"].append({"ticker": t, "maturity": i["maturity"], "days": days, "px": p, "v": r.get("v"), "valor_tecnico": round(tech, 4),
                                 "tir_real": round(rr, 5), "tem_real": round((1 + rr) ** (30 / 365) - 1, 6),
                                 "tem_real_365_12": round((1 + rr) ** (1 / 12) - 1, 6), "meses_365_12": round(days / MES, 3),
                                 "px_medio": pm, "punta_pct": anc, "punta_ancha": anc is None or anc > REF_PUNTA_MAX,
                                 "tem_real_medio_365_12": round((tech / pm) ** (MES / days) - 1, 6) if pm else None})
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
    out["ref_carry"] = ref_carry(out["pesos_fixed"], out["pesos_cer"], vol_cierre)
    out["dollar_linked"] = dollar_linked(q, out["pesos_fixed"], [r for r in a3500_rows or [] if r.get("v") not in (None, "")], settle, out["ref_carry"]["fija"])
    for k in ("hard_dollar", "pesos_fixed", "pesos_cer"):
        out[k].sort(key=lambda x: x["maturity"])
    return out
