#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Motor contable determinístico de la Mesa de Trading.

Separa la contabilidad (este código, fijo y versionado) del juicio (los agentes).
Todo entra y sale como JSON. Sin red. Mismo input -> mismo output.

Comandos:
  step     procesa eventos, fills, salidas, financiación e intereses; marca a mercado; NAV y benchmarks
  size     dimensiona una idea y corre todos los chequeos de límites, costos y validación
  validate valida una idea (campos, lados de stop y targets, unidades, especie D, hurdle) antes de registrarla
  check    utilización de límites del libro actual
  cost     costo ida y vuelta y hurdle de una idea (para los heads antes de proponer)
  indicators  indicadores técnicos de una serie (SMA, momentum, vol, ATR, RSI)
  trend    señales y pesos del shadow book de tendencia a partir de historias
  carry    pesos del shadow book de carry en pesos
  shadow   marca y rebalancea un shadow book
  replay   simula una idea (rechazada o con otra política de salida) sobre un path de cierres

Cambios 1.5 (2026-12-13): el núcleo sistemático (sleeve systematic) no suma riesgo a stop ni concentración por emisor
(se controla por VaR/CVaR, margen y su tope); size del núcleo devuelve el delta contra lo que ya hay (banda de 2 puntos);
riesgo Argentina por instrumento y no por venue; filas provisional: true sólo marcan (sin fills, salidas ni vencimientos);
check usa el límite de ETF amplio; carry_v3 no exige exp_deval_monthly.
Cambios 1.6 (2026-12-15, aprobados por Gastón el 13-dic): órdenes de cripto válidas desde el día UTC siguiente a la
decisión (ENG_20261213_1); carry_v4 con las dos ramas, costo propio del CER y banda de indiferencia (AR_20261211_1);
NAV y retorno también sin el interés del cash, y 60/40 sin interés (BO_20261208_2); SPY desde la primera apertura
del libro (CIOW_20261212_1).

Convenciones:
  qty en unidades del instrumento; valor = qty * px * multiplier (bonos y letras cotizan por 100 VN -> multiplier 0.01;
  opciones BYMA -> 100). ccy "ARS" se convierte a USD con el MEP; "USD" sin conversión.
  asset_class: stock_ar, cedear, bond, on, letra, option, cfd, fx_cfd, crypto. cfd/fx_cfd son derivados (sólo P&L en cash).
"""
import argparse, json, math, copy
import datetime as dt

ENGINE_VERSION = "1.6"
DERIV = {"cfd", "fx_cfd"}
EPS = 1e-9
AR_CLASSES = {"stock_ar", "bond", "on", "letra"}  # riesgo Argentina por instrumento (charter sección 5), no por venue
AR_VENUES = {"BYMA", "A3", "MAE", "Cocos", "Balanz"}


def country_of(o):
    """País de riesgo: el campo country si viene; CEDEAR -> US; bonos, ONs, letras y acciones locales -> AR;
    opciones en un venue local (BYMA vía Cocos o Balanz) -> AR; el resto GLOBAL."""
    if o.get("country"):
        return o["country"]
    ac = o.get("asset_class")
    if ac == "cedear":
        return "US"
    if ac in AR_CLASSES or (ac == "option" and o.get("venue") in AR_VENUES):
        return "AR"
    return "GLOBAL"


# ---------------- utilidades ----------------
def jload(path, default=None):
    if not path:
        return copy.deepcopy(default)
    with open(path) as f:
        return json.load(f)


def jdump(obj, path):
    s = json.dumps(obj, ensure_ascii=False, indent=1)
    if path:
        with open(path, "w") as f:
            f.write(s)
    else:
        print(s)


def D(s):
    return dt.date.fromisoformat(str(s)[:10])


def rnd(x, n=2):
    return None if x is None else round(float(x), n)


def floor_lot(x, lot):
    lot = float(lot or 1)
    return math.floor(x / lot + EPS) * lot


class Params:
    def __init__(self, d):
        self.d = d

    def venue(self, name):
        return (self.d.get("venues") or {}).get(name or "") or {}

    def comm(self, ac, venue=None, days=None):
        """Comisión por lado (fracción del monto), con IVA y derechos de mercado si el venue los define."""
        v = self.venue(venue)
        if ac in (v.get("commission") or {}):
            c = v["commission"][ac]
            if isinstance(c, dict):  # p. ej. letras cobradas como TNA prorrateada al plazo
                c = float(c.get("tna", 0)) * max(1, int(days or 90)) / 365.0
            c = float(c) * (1 + self.d.get("vat", 0.21) if v.get("vat") else 1)
            return c + float((v.get("market_fees") or {}).get(ac, 0))
        return self.d["commission"].get(ac, 0.006)

    def slip(self, ac, liquid=False, venue=None):
        v = self.venue(venue)
        if ac in (v.get("slippage") or {}):
            return float(v["slippage"][ac])
        sl = self.d["slippage"]
        if ac == "stock_ar":
            return sl["stock_ar_liquid"] if liquid else sl["stock_ar"]
        return sl.get(ac, 0.005)

    def conv(self, ccy, ac, venue=None):
        if ac in DERIV or ccy != "ARS":
            return 0.0
        return float(self.venue(venue).get("conversion_ars", self.d["conversion_ars"]))

    def financing_rate(self, venue, direction):
        """Tasa anual de financiación overnight de un CFD (negativa = cobra). 0 si el venue es swap-free."""
        if self.venue(venue).get("swap_free"):
            return 0.0
        ref, spr = self.d["cfd_ref_rate"], self.d["cfd_financing_spread"]
        return (ref + spr) if sgn(direction) > 0 else -(ref - spr)

    def margin_rate(self, venue, ac, margin_class=None):
        mr = self.venue(venue).get("margin_rate") or self.d.get("default_margin_rate") or {}
        key = margin_class or ("fx" if ac == "fx_cfd" else "index")
        return float(mr.get(key, mr.get("default", 0.05)))

    def policy_for(self, tag, override=None):
        if override:
            return override
        return self.d["exit_policy_by_tag"].get(tag or "", self.d.get("default_exit_policy", "t1_be"))

    def regime(self, name):
        return self.d["regimes"].get(name or "NEUTRAL", self.d["regimes"]["NEUTRAL"])

    def family(self, tag):
        for f, tags in self.d.get("families", {}).items():
            if tag in tags:
                return f
        return "otra"


def fxu(ccy, mep):
    if ccy in (None, "USD"):
        return 1.0
    if not mep:
        raise ValueError("Falta MEP para valuar un instrumento en ARS")
    return 1.0 / float(mep)


def sgn(direction):
    return -1 if str(direction).lower() in ("short", "sell", "corto") else 1


# ---------------- precios ----------------
class Prices:
    def __init__(self, d):
        d = d or {}
        self.items = d.get("items", {})
        m = d.get("mep") or {}
        self.mep = m.get("value") if isinstance(m, dict) else m
        self.mep_by_date = d.get("mep_by_date", {})
        self.asof = d.get("asof")

    def mep_for(self, day):
        return self.mep_by_date.get(str(day), self.mep)

    def series(self, inst, obj=None):
        """Lista ordenada de (fecha, cierre) y fuente. Usa proxy * proxy_ratio si no hay precio directo."""
        it = self.items.get(inst)
        if it:
            rows = it.get("closes")
            if rows is None and it.get("c") is not None:
                rows = [{"date": it.get("date") or self.asof, "c": it["c"]}]
            out = sorted({D(r["date"]): float(r["c"]) for r in rows or [] if r.get("c") is not None}.items())
            return out, it.get("source", "")
        if obj and obj.get("proxy") and obj.get("proxy_ratio"):
            pr = self.items.get(obj["proxy"])
            if pr:
                ser, src = self.series(obj["proxy"])
                k = float(obj["proxy_ratio"])
                return [(d, c * k) for d, c in ser], "proxy %s x %s (%s)" % (obj["proxy"], k, src)
        return [], None

    def last(self, inst, obj=None):
        ser, src = self.series(inst, obj)
        return (ser[-1][0], ser[-1][1], src) if ser else (None, None, None)

    def _rows(self, inst, obj=None):
        it = self.items.get(inst)
        k = 1.0
        if not it and obj and obj.get("proxy") and obj.get("proxy_ratio"):
            it, k = self.items.get(obj["proxy"]), float(obj["proxy_ratio"])
        return (it or {}).get("closes") or [], k

    def prov(self, inst, obj=None):
        """Fechas con barra provisoria (provisional: true): sirven para marcar el NAV, no para fills ni salidas
        (charter secciones 7 y 10). El step siguiente las procesa con la barra oficial."""
        rows, _ = self._rows(inst, obj)
        return {D(r["date"]) for r in rows if r.get("provisional")}

    def bars(self, inst, obj=None):
        """{fecha: {o, h, l, c}} sólo para filas con máximo y mínimo (OHLC) y no provisorias. Proxy escalado si no hay precio directo."""
        rows, k = self._rows(inst, obj)
        out = {}
        for r in rows:
            if r.get("c") is None or r.get("h") is None or r.get("l") is None or r.get("provisional"):
                continue
            c, h, l = float(r["c"]) * k, float(r["h"]) * k, float(r["l"]) * k
            o = float(r["o"]) * k if r.get("o") is not None else c
            if not (l <= min(o, c) + EPS and h >= max(o, c) - EPS):
                continue  # barra inconsistente: se ignora y se usa sólo el cierre
            out[D(r["date"])] = {"o": o, "h": h, "l": l, "c": c}
        return out


# ---------------- costos ----------------
def round_trip_cost(p, ac, ccy, liquid=False, horizon_days=0, direction="long", venue=None):
    days = horizon_days or 90
    rt = 2 * (p.comm(ac, venue, days) + p.slip(ac, liquid, venue)) + 2 * p.conv(ccy, ac, venue)
    if ac in DERIV and horizon_days:
        rt += max(0.0, p.financing_rate(venue, direction)) * float(horizon_days) / 360.0
    return rt


# ---------------- núcleo de ejecución ----------------
class Book:
    def __init__(self, state, p, prices, out):
        self.st = state
        self.p = p
        self.px = prices
        self.out = out
        e = state.setdefault("engine", {})
        e.setdefault("ledger_seq", {})
        e.setdefault("applied_events", [])
        state.setdefault("positions", [])
        state.setdefault("pending_orders", [])
        state.setdefault("cash_usd", float(p.d.get("initial_capital", 10000)))

    # ledger
    def ledger(self, day, **kw):
        seq = self.st["engine"]["ledger_seq"]
        k = day.strftime("%Y%m%d")
        seq[k] = seq.get(k, 0) + 1
        rec = {"id": "%s-%02d" % (k, seq[k]), "date": str(day), "ts": str(day) + "T20:00:00Z", "engine_version": ENGINE_VERSION}
        rec.update({k2: (rnd(v, 6) if isinstance(v, float) else v) for k2, v in kw.items()})
        self.out["ledger"].append(rec)
        return rec

    def idea_update(self, idea_id, **fields):
        if not idea_id:
            return
        for u in self.out["idea_updates"]:
            if u["idea_id"] == idea_id:
                u["set"].update(fields)
                return
        self.out["idea_updates"].append({"idea_id": idea_id, "set": fields})

    # apertura
    def open_position(self, o, day, px, src):
        p = self.p
        s = sgn(o.get("direction", "long"))
        ac, ccy = o["asset_class"], o.get("ccy", "USD")
        q, m = float(o["qty"]), float(o.get("multiplier", 1))
        mep = self.px.mep_for(day)
        fx = fxu(ccy, mep)
        notional = q * px * m * fx
        days_left = (D(o["horizon_until"]) - day).days if o.get("horizon_until") else None
        comm = notional * p.comm(ac, o.get("venue"), days_left)
        conv = notional * p.conv(ccy, ac, o.get("venue"))
        if ac in DERIV:
            self.st["cash_usd"] -= comm
        else:
            self.st["cash_usd"] -= s * notional + comm + conv
        stop = o.get("stop")
        risk_unit = abs(px - float(stop)) * m * fx if stop is not None else px * m * fx
        pos = {
            "pos_id": o.get("pos_id") or o.get("idea_id") or "%s-%s" % (o["instrument"], day),
            "idea_id": o.get("idea_id"), "instrument": o["instrument"], "venue": o.get("venue"),
            "asset_class": ac, "ccy": ccy, "direction": "short" if s < 0 else "long",
            "qty": q, "qty_init": q, "multiplier": m, "lot": o.get("lot", 1), "liquid": bool(o.get("liquid")),
            "entry_px": px, "entry_date": str(day), "fx_entry": fx, "entry_costs_usd": comm + conv,
            "stop": float(stop) if stop is not None else None, "init_stop": float(stop) if stop is not None else None,
            "targets": [float(t) for t in (o.get("targets") or []) if t is not None],
            "t1_done": False, "horizon_until": o.get("horizon_until"), "atr": o.get("atr"),
            "exit_policy": p.policy_for(o.get("strategy_tag"), o.get("exit_policy")),
            "hw": px, "lw": px, "sleeve": o.get("sleeve"), "strategy_tag": o.get("strategy_tag"),
            "head": o.get("head"), "issuer": o.get("issuer"), "sector": o.get("sector"),
            "country": o.get("country"), "broad_etf": bool(o.get("broad_etf")), "margin_class": o.get("margin_class"),
            "proxy": o.get("proxy"), "proxy_ratio": o.get("proxy_ratio"),
            "risk_init_usd": q * risk_unit, "realized_usd": 0.0, "financing_usd": 0.0,
            "exit_qty": 0.0, "exit_value": 0.0, "last_eval": str(day), "last_fin_date": str(day),
            "last_px": px, "last_date": str(day), "px_source": src, "charter_version": o.get("charter_version"),
        }
        self.st["positions"].append(pos)
        led = self.ledger(day, idea_id=o.get("idea_id"), pos_id=pos["pos_id"], instrument=o["instrument"],
                          venue=o.get("venue"), side="BUY" if s > 0 else "SELL", qty=q, px=px, ccy=ccy,
                          fx_mep=mep if ccy == "ARS" else None, gross_usd=notional, costs_usd=comm + conv,
                          net_usd=-(s * notional) - comm - conv if ac not in DERIV else -comm,
                          reason="entry", px_source=src)
        self.idea_update(o.get("idea_id"), status="open",
                         fill={"date": str(day), "px": rnd(px, 6), "qty": q, "source": src, "ledger_id": led["id"]})
        return pos

    # salida (total o parcial)
    def exit_position(self, pos, qty, day, px, reason, src, no_costs=False):
        p = self.p
        s = sgn(pos["direction"])
        ac, ccy, m = pos["asset_class"], pos["ccy"], pos["multiplier"]
        qty = min(qty, pos["qty"])
        if qty <= EPS:
            return
        mep = self.px.mep_for(day)
        fx = fxu(ccy, mep)
        notional = qty * px * m * fx
        days_left = (D(pos["horizon_until"]) - day).days if pos.get("horizon_until") else None
        comm = 0.0 if no_costs else notional * p.comm(ac, pos.get("venue"), days_left)
        conv = 0.0 if no_costs else notional * p.conv(ccy, ac, pos.get("venue"))
        if ac in DERIV:
            gross = s * qty * (px - pos["entry_px"]) * m * fx
            self.st["cash_usd"] += gross - comm
            cash_delta = gross - comm
        else:
            basis = qty * pos["entry_px"] * m * pos["fx_entry"]
            gross = s * (notional - basis)
            self.st["cash_usd"] += s * notional - comm - conv
            cash_delta = s * notional - comm - conv
        entry_alloc = pos["entry_costs_usd"] * qty / pos["qty_init"]
        pos["realized_usd"] += gross - comm - conv - entry_alloc
        pos["exit_qty"] += qty
        pos["exit_value"] += qty * px
        pos["qty"] -= qty
        self.ledger(day, idea_id=pos.get("idea_id"), pos_id=pos["pos_id"], instrument=pos["instrument"],
                    venue=pos.get("venue"), side="SELL" if s > 0 else "BUY", qty=qty, px=px, ccy=ccy,
                    fx_mep=mep if ccy == "ARS" else None, gross_usd=notional, costs_usd=comm + conv,
                    net_usd=cash_delta, reason=reason, px_source=src)
        if pos["qty"] <= EPS:
            pos["qty"] = 0.0
            pnl = pos["realized_usd"] - pos["financing_usd"]
            outcome = {"exit_px": rnd(pos["exit_value"] / pos["exit_qty"], 6), "exit_date": str(day), "reason": reason,
                       "pnl_usd": rnd(pnl), "r_multiple": rnd(pnl / pos["risk_init_usd"], 3) if pos["risk_init_usd"] else None,
                       "pnl_pct": rnd(pnl / (pos["qty_init"] * pos["entry_px"] * m * pos["fx_entry"]) * 100, 3),
                       "exit_policy": pos.get("exit_policy"), "engine_version": ENGINE_VERSION}
            pos["closed"] = True
            self.idea_update(pos.get("idea_id"), status="closed", outcome=outcome)
            self.out["closed"].append({"pos_id": pos["pos_id"], "instrument": pos["instrument"], **outcome})

    # política de salida con barra diaria OHLC (charter sección 7: intradía conservador)
    def eval_bar(self, pos, day, b):
        p = self.p
        s = sgn(pos["direction"])
        o, h, l, c = b["o"], b["h"], b["l"], b["c"]
        sl = p.slip(pos["asset_class"], pos.get("liquid"), pos.get("venue"))
        pol = pos.get("exit_policy", "t1_be")
        T = pos.get("targets") or []
        lot = pos.get("lot", 1)
        q = pos["qty"]
        exits = []
        touched_fav = lambda lvl: lvl is not None and ((s > 0 and h >= lvl) or (s < 0 and l <= lvl))
        touched_adv = lambda lvl: lvl is not None and ((s > 0 and l <= lvl) or (s < 0 and h >= lvl))
        gap_fav = lambda lvl: lvl is not None and ((s > 0 and o >= lvl) or (s < 0 and o <= lvl))
        gap_adv = lambda lvl: lvl is not None and ((s > 0 and o <= lvl) or (s < 0 and o >= lvl))
        tgt_px = lambda lvl: max(o, lvl) if s > 0 else min(o, lvl)  # orden límite en el target: ese precio o mejor
        stop_px = lambda lvl: (min(o, lvl) if s > 0 else max(o, lvl)) * (1 - s * sl)  # stop: ese precio o peor, con slippage
        stop_reason = lambda: "breakeven" if pos.get("t1_done") else "stop"

        def take_targets(only_gap):
            nonlocal q
            ok = gap_fav if only_gap else touched_fav
            if pol == "t1_be" and T:
                t1, t2 = T[0], (T[1] if len(T) > 1 else None)
                if not pos.get("t1_done") and ok(t1):
                    half = floor_lot(q / 2.0, lot)
                    if half <= EPS:
                        exits.append((q, tgt_px(t1), "target"))
                        q = 0.0
                        return
                    exits.append((half, tgt_px(t1), "target1"))
                    q -= half
                    pos["t1_done"] = True
                    pos["stop"] = pos["entry_px"]
                if pos.get("t1_done") and q > EPS and ok(t2):
                    exits.append((q, tgt_px(t2), "target2"))
                    q = 0.0
            elif pol == "target_full" and T and ok(T[0]):
                exits.append((q, tgt_px(T[0]), "target"))
                q = 0.0

        stop = pos.get("stop")
        if stop is not None and gap_adv(stop):  # apertura más allá del stop: sale a la apertura
            return [(q, o * (1 - s * sl), stop_reason())]
        take_targets(only_gap=True)  # targets superados en la apertura se llenan primero
        if q > EPS and touched_adv(pos.get("stop")):  # mismo día stop y target: se asume el stop
            exits.append((q, stop_px(pos["stop"]), stop_reason()))
            return exits
        if q > EPS:
            take_targets(only_gap=False)
            if q > EPS and pos.get("t1_done") and pos.get("stop") is not None and ((s > 0 and c <= pos["stop"]) or (s < 0 and c >= pos["stop"])):
                exits.append((q, pos["stop"] * (1 - s * sl), "breakeven"))
                q = 0.0
        pos["hw"] = max(pos.get("hw", c), c)
        pos["lw"] = min(pos.get("lw", c), c)
        if q > EPS and pol == "trailing_atr" and pos.get("atr") and pos.get("stop") is not None:
            k = p.d["trailing_atr_k"]
            trail = pos["hw"] - k * pos["atr"] if s > 0 else pos["lw"] + k * pos["atr"]
            pos["stop"] = max(pos["stop"], trail) if s > 0 else min(pos["stop"], trail)
        hu = pos.get("horizon_until")
        if q > EPS and hu and day >= D(hu):
            exits.append((q, c * (1 - s * sl), "time"))
        return exits

    # política de salida por cierre
    def eval_close(self, pos, day, c, bar=None):
        if bar:
            return self.eval_bar(pos, day, bar)
        p = self.p
        s = sgn(pos["direction"])
        pos["hw"] = max(pos.get("hw", c), c)
        pos["lw"] = min(pos.get("lw", c), c)
        pol = pos.get("exit_policy", "t1_be")
        if pol == "trailing_atr" and pos.get("atr") and pos.get("stop") is not None:
            k = p.d["trailing_atr_k"]
            trail = pos["hw"] - k * pos["atr"] if s > 0 else pos["lw"] + k * pos["atr"]
            pos["stop"] = max(pos["stop"], trail) if s > 0 else min(pos["stop"], trail)
        out_px = c * (1 - s * p.slip(pos["asset_class"], pos.get("liquid"), pos.get("venue")))
        hit = lambda lvl: lvl is not None and ((s > 0 and c >= lvl) or (s < 0 and c <= lvl))
        stop = pos.get("stop")
        if stop is not None and ((s > 0 and c <= stop) or (s < 0 and c >= stop)):
            return [(pos["qty"], out_px, "breakeven" if pos.get("t1_done") else "stop")]
        T = pos.get("targets") or []
        exits, q = [], pos["qty"]
        if pol == "t1_be" and T:
            t1, t2 = T[0], (T[1] if len(T) > 1 else None)
            if not pos.get("t1_done") and hit(t1):
                half = floor_lot(q / 2.0, pos.get("lot", 1))
                if hit(t2) or half <= EPS:
                    return [(q, out_px, "target")]
                pos["t1_done"] = True
                pos["stop"] = pos["entry_px"]
                exits.append((half, out_px, "target1"))
                q -= half
            elif pos.get("t1_done") and hit(t2):
                return [(q, out_px, "target2")]
        elif pol == "target_full" and T and hit(T[0]):
            return [(q, out_px, "target")]
        hu = pos.get("horizon_until")
        if hu and day >= D(hu) and q > EPS:
            exits.append((q, out_px, "time"))
        return exits

    def fill_price(self, o, c, bar=None):
        """Precio de llenado o None. Con barra OHLC: MKT a la apertura, LMT si el rango lo toca (a ese precio o mejor
        si abre más allá), STOP si el rango lo toca (a ese precio o peor). Sin barra: al cierre (modelo v1.1)."""
        p = self.p
        s = 1 if str(o.get("side", "BUY" if sgn(o.get("direction")) > 0 else "SELL")).upper() == "BUY" else -1
        slip = p.slip(o["asset_class"], o.get("liquid"), o.get("venue"))
        typ = str(o.get("type", "MKT")).upper()
        if bar:
            op, h, l = bar["o"], bar["h"], bar["l"]
            if typ == "LMT":
                lim = float(o["price"])
                if (s > 0 and l > lim) or (s < 0 and h < lim):
                    return None
                return min(op, lim) if s > 0 else max(op, lim)
            if typ == "STOP":
                stp = float(o["price"])
                if (s > 0 and h < stp) or (s < 0 and l > stp):
                    return None
                return (max(op, stp) if s > 0 else min(op, stp)) * (1 + s * slip)
            return op * (1 + s * slip)
        px = c * (1 + s * slip)
        if typ == "LMT":
            lim = float(o["price"])
            if (s > 0 and c > lim) or (s < 0 and c < lim):
                return None
            px = min(px, lim) if s > 0 else max(px, lim)
        elif typ == "STOP":
            stp = float(o["price"])
            if (s > 0 and c < stp) or (s < 0 and c > stp):
                return None
        return px

    def apply_event(self, ev, applied):
        eid = "%s:%s:%s" % (ev["type"], ev["instrument"], ev["date"])
        if eid in applied:
            return
        day = D(ev["date"])
        for pos in [x for x in self.st["positions"] if x["instrument"] == ev["instrument"] and not x.get("closed")]:
            if D(pos["entry_date"]) >= day:
                continue
            s = sgn(pos["direction"])
            t = ev["type"]
            if t in ("coupon", "amortization", "dividend"):
                ccy = ev.get("ccy", pos["ccy"])
                amt = s * pos["qty"] * float(ev["cash_per_unit"]) * fxu(ccy, self.px.mep_for(day))
                self.st["cash_usd"] += amt
                pos["realized_usd"] += amt
                self.ledger(day, idea_id=pos.get("idea_id"), pos_id=pos["pos_id"], instrument=pos["instrument"],
                            side="CASH", qty=pos["qty"], px=float(ev["cash_per_unit"]), ccy=ccy, gross_usd=amt,
                            costs_usd=0.0, net_usd=amt, reason=t, px_source=ev.get("source", "evento"))
            elif t in ("maturity", "expiry"):
                self.exit_position(pos, pos["qty"], day, float(ev["settle_px"]), t, ev.get("source", "evento"),
                                   no_costs=(t == "maturity"))
            elif t == "split":
                r = float(ev["ratio"])
                for k in ("qty", "qty_init", "exit_qty"):
                    pos[k] *= r
                for k in ("entry_px", "stop", "init_stop", "hw", "lw", "last_px", "atr"):
                    if pos.get(k) is not None:
                        pos[k] /= r
                pos["targets"] = [t2 / r for t2 in pos.get("targets", [])]
                self.out["audit"].append("split %s ratio %s aplicado" % (pos["instrument"], r))
        applied.append(eid)

    def run(self, events, asof):
        st, p = self.st, self.p
        applied = st["engine"]["applied_events"]
        # 1) acciones inmediatas: ajustar stops (sólo si reduce riesgo)
        keep = []
        for o in st["pending_orders"]:
            if o.get("action") == "adjust_stop":
                pos = next((x for x in st["positions"] if x["pos_id"] == o.get("pos_id") and not x.get("closed")), None)
                if pos and o.get("new_stop") is not None:
                    s, ns = sgn(pos["direction"]), float(o["new_stop"])
                    if pos["stop"] is None or (s > 0 and ns > pos["stop"]) or (s < 0 and ns < pos["stop"]):
                        self.out["audit"].append("stop %s: %s -> %s (%s)" % (pos["pos_id"], pos["stop"], ns, o.get("reason", "")))
                        pos["stop"] = ns
                    else:
                        self.out["warnings"].append("adjust_stop rechazado (aumenta riesgo): %s" % pos["pos_id"])
                continue
            keep.append(o)
        st["pending_orders"] = keep
        # 2) sesiones en orden cronológico
        insts = {o["instrument"]: o for o in st["pending_orders"]}
        insts.update({x["instrument"]: x for x in st["positions"] if not x.get("closed")})
        sers = {i: self.px.series(i, obj) for i, obj in insts.items()}
        bars = {i: self.px.bars(i, obj) for i, obj in insts.items()}
        provs = {i: self.px.prov(i, obj) for i, obj in insts.items()}
        for i, pv in provs.items():
            if pv:
                self.out["audit"].append("barra provisoria de %s (%s): sólo marca, sin fills ni salidas" % (i, ", ".join(sorted(str(d) for d in pv))))
        days = sorted({d for ser, _ in sers.values() for d, _ in ser} |
                      {D(e["date"]) for e in events if D(e["date"]) <= asof})
        filled = set()

        def start_day(o):
            """Primer día en que vale la orden. Cripto (sesión = día UTC): el día UTC siguiente a la decisión, porque el
            CIO decide a mitad del día y el rango de ese día incluye horas anteriores a la orden (ENG_20261213_1)."""
            d0 = D(o.get("valid_from") or asof)
            ac = o.get("asset_class")
            if ac is None and o.get("action") == "close":
                pos = next((x for x in st["positions"] if x["pos_id"] == o.get("pos_id")), None)
                ac = pos.get("asset_class") if pos else None
            return d0 + dt.timedelta(days=1) if ac == "crypto" else d0
        starts = [start_day(o) for o in st["pending_orders"]]
        for day in days:
            for ev in sorted([e for e in events if D(e["date"]) == day], key=lambda e: e["type"]):
                self.apply_event(ev, applied)
            for i, o in enumerate(st["pending_orders"]):
                if i in filled:
                    continue
                ser, src = sers.get(o["instrument"], ([], None))
                c = dict(ser).get(day)
                if c is None or day < starts[i] or (o.get("valid_until") and day > D(o["valid_until"])):
                    continue
                if day in provs.get(o["instrument"], ()):
                    continue  # barra provisoria: la orden se evalúa con la oficial en el step siguiente
                bar = bars.get(o["instrument"], {}).get(day)
                if o.get("action") == "close":
                    pos = next((x for x in st["positions"] if x["pos_id"] == o.get("pos_id") and not x.get("closed")), None)
                    if pos:
                        s = sgn(pos["direction"])
                        q = float(o.get("qty") or pos["qty"])
                        ref = bar["o"] if bar else c  # decidido antes de la apertura: con OHLC sale a la apertura
                        px = ref * (1 - s * p.slip(pos["asset_class"], pos.get("liquid"), pos.get("venue")))
                        self.exit_position(pos, q, day, px, o.get("reason", "discretionary"), (src or "") + (" (apertura)" if bar else ""))
                    filled.add(i)
                    continue
                px = self.fill_price(o, c, bar)
                if px is not None:
                    pos = self.open_position(o, day, px, (src or "") + (" (OHLC)" if bar else ""))
                    filled.add(i)
                    if bar and pos.get("stop") is not None:  # stop tocado el mismo día de la entrada
                        s = sgn(pos["direction"])
                        sl = p.slip(pos["asset_class"], pos.get("liquid"), pos.get("venue"))
                        typ = str(o.get("type", "MKT")).upper()
                        hit = (s > 0 and bar["l"] <= pos["stop"]) or (s < 0 and bar["h"] >= pos["stop"])
                        if typ == "STOP":  # la entrada por ruptura no dice si el mínimo fue antes: sólo cuenta el cierre
                            hit = (s > 0 and c <= pos["stop"]) or (s < 0 and c >= pos["stop"])
                            xp = c * (1 - s * sl)
                        else:
                            xp = (min(px, pos["stop"]) if s > 0 else max(px, pos["stop"])) * (1 - s * sl)
                        if hit:
                            self.exit_position(pos, pos["qty"], day, xp, "stop", (src or "") + " (OHLC, mismo día)")
                        pos["last_eval"] = str(day)
            for pos in st["positions"]:
                if pos.get("closed") or day <= D(pos["entry_date"]) or day <= D(pos.get("last_eval", "1900-01-01")):
                    continue
                ser, src = sers.get(pos["instrument"], ([], None))
                c = dict(ser).get(day)
                if c is None or day in provs.get(pos["instrument"], ()):
                    continue  # sin precio o barra provisoria: no se evalúa ni se marca last_eval
                for q, px, reason in self.eval_close(pos, day, c, bars.get(pos["instrument"], {}).get(day)):
                    self.exit_position(pos, q, day, px, reason, src)
                    if pos.get("closed"):
                        break
                pos["last_eval"] = str(day)
        for ev in events:  # eventos fechados sin sesiones de precio
            if D(ev["date"]) <= asof:
                self.apply_event(ev, applied)
        # 3) vencimiento de órdenes no llenadas
        keep = []
        for i, o in enumerate(st["pending_orders"]):
            if i in filled:
                continue
            ser, _ = sers.get(o["instrument"], ([], None))
            vu = D(o["valid_until"]) if o.get("valid_until") else None
            pv = provs.get(o["instrument"], set())
            last = next((d for d, _ in reversed(ser) if d not in pv), None) if ser else None  # última sesión oficial
            if vu and ((last and last >= vu) or asof > vu + dt.timedelta(days=3)):
                self.idea_update(o.get("idea_id"), status="expired", expired={"date": str(asof), "reason": "no se llenó antes de valid_until"})
                self.out["expired_orders"].append(o.get("idea_id") or o["instrument"])
                continue
            if not ser:
                self.out["warnings"].append("sin precio para orden pendiente %s" % o["instrument"])
            keep.append(o)
        st["pending_orders"] = keep

    def accrue(self, nav_day):
        st, p, e = self.st, self.p, self.st["engine"]
        for pos in st["positions"]:
            if pos.get("closed") or pos["asset_class"] not in DERIV:
                continue
            last = D(pos.get("last_fin_date") or pos["entry_date"])
            days = (nav_day - last).days
            if days <= 0:
                continue
            s = sgn(pos["direction"])
            fx = fxu(pos["ccy"], self.px.mep)
            notional = pos["qty"] * pos["last_px"] * pos["multiplier"] * fx
            rate = p.financing_rate(pos.get("venue"), pos["direction"])
            cost = notional * rate * days / 360.0
            st["cash_usd"] -= cost
            pos["financing_usd"] += cost
            pos["last_fin_date"] = str(nav_day)

    def accrue_cash(self, nav_day):
        """Interés del cash USD ocioso desde la última fecha, sobre el saldo previo a las operaciones del período."""
        st, p, e = self.st, self.p, self.st["engine"]
        li = e.get("last_interest_date")
        if "interest_cum_usd" not in e:  # estados anteriores a 1.6: semilla con lo acreditado hasta seeds.through
            sd = p.d.get("seeds") or {}
            e["interest_cum_usd"] = float(sd.get("cash_interest_usd", 0.0)) if li else 0.0
            if li:
                self.out["audit"].append("interés acumulado inicial %.2f USD (semilla de params al %s; estado al %s)" % (e["interest_cum_usd"], sd.get("through"), li))
        if li:
            days = (nav_day - D(li)).days
            if days > 0 and st["cash_usd"] > 0:
                amt = st["cash_usd"] * p.d["cash_rate_usd"] * days / 365.0
                st["cash_usd"] += amt
                e["interest_cum_usd"] += amt
                self.out["audit"].append("interés cash %.2f USD (%d días)" % (amt, days))
        if not li or nav_day > D(li):
            e["last_interest_date"] = str(nav_day)


def mark_and_metrics(st, p, px, asof, out):
    days = [d for i in px.items for d, _ in px.series(i)[0]]
    nav_day = max(days) if days else asof
    if nav_day > asof:
        nav_day = asof
    reg = p.regime(st.get("regime"))
    expo = {"by_sleeve": {}, "by_issuer": {}, "by_sector": {}, "by_country": {}, "by_asset_class": {}, "by_ccy": {}, "by_venue": {}}
    mv_sum, gross, net, open_risk, crypto, opt_prem, margin = 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
    live = []
    for pos in st["positions"]:
        if pos.get("closed"):
            continue
        d, c, src = px.last(pos["instrument"], pos)
        if c is not None:
            pos["last_px"], pos["last_date"], pos["px_source"] = c, str(d), src
            if (nav_day - d).days > 4:
                out["warnings"].append("precio viejo para %s (%s)" % (pos["instrument"], d))
        else:
            out["warnings"].append("sin precio nuevo para %s; se mantiene el último" % pos["instrument"])
        s, m = sgn(pos["direction"]), pos["multiplier"]
        fx = fxu(pos["ccy"], px.mep)
        notional = pos["qty"] * pos["last_px"] * m * fx
        basis = pos["qty"] * pos["entry_px"] * m * pos["fx_entry"]
        if pos["asset_class"] in DERIV:
            mv = s * pos["qty"] * (pos["last_px"] - pos["entry_px"]) * m * fx
            upl = mv
        else:
            mv = s * notional
            upl = s * (notional - basis)
        pos["mv_usd"] = rnd(mv)
        pos["notional_usd"] = rnd(notional)
        pos["upl_usd"] = rnd(upl - (pos["financing_usd"] if pos["asset_class"] in DERIV else 0))
        pos["upl_pct"] = rnd(upl / basis * 100, 2) if basis else None
        core = pos.get("sleeve") == "systematic"
        if core:  # núcleo por regla: sin stop; su riesgo se mide por VaR/CVaR, margen y su tope (charter secciones 4 y 5)
            rs = 0.0
            pos["risk_basis"] = "nucleo: sin stop, riesgo por VaR"
        else:
            rs = max(0.0, s * (pos["last_px"] - pos["stop"]) * pos["qty"] * m * fx) if pos.get("stop") is not None else notional
        pos["risk_to_stop_usd"] = rnd(rs)
        mv_sum += mv
        gross += notional
        net += s * notional
        open_risk += rs
        if pos["asset_class"] in DERIV:
            margin += notional * p.margin_rate(pos.get("venue"), pos["asset_class"], pos.get("margin_class"))
        if pos["asset_class"] == "crypto":
            crypto += notional
        if pos["asset_class"] == "option" and s > 0:
            opt_prem += notional
        country = country_of(pos)
        for key, val in (("by_sleeve", pos.get("sleeve") or "otro"), ("by_issuer", None if core else (pos.get("issuer") or pos["instrument"])),
                         ("by_sector", pos.get("sector") or "s/d"), ("by_country", country),
                         ("by_asset_class", pos["asset_class"]), ("by_ccy", pos["ccy"]), ("by_venue", pos.get("venue") or "s/d")):
            if val is None:
                continue  # el núcleo queda fuera de la concentración por emisor / ETF amplio (charter sección 5)
            expo[key][val] = expo[key].get(val, 0.0) + notional
        live.append(pos)
    st["positions"] = live
    nav = st["cash_usd"] + mv_sum
    pct = lambda x: rnd(x / nav * 100, 2) if nav else None
    st["nav_usd"] = rnd(nav)
    st["cash_usd"] = round(st["cash_usd"], 6)
    st["peak_nav"] = rnd(max(st.get("peak_nav") or nav, nav))
    st["dd_pct"] = rnd((nav / st["peak_nav"] - 1) * 100, 2)
    init = float(p.d.get("initial_capital", 10000))
    st["pnl_total_usd"] = rnd(nav - init)
    st["pnl_total_pct"] = rnd((nav / init - 1) * 100, 2)
    st["gross_pct"], st["net_pct"], st["open_risk_pct"] = pct(gross), pct(net), pct(open_risk)  # riesgo abierto: sólo satélites
    st["mep"] = px.mep
    st["exposures_pct"] = {k: {kk: pct(vv) for kk, vv in v.items()} for k, v in expo.items()}
    st["crypto_pct"], st["option_premium_pct"], st["margin_used_pct"] = pct(crypto), pct(opt_prem), pct(margin)
    sl = {k: {"pct": pct(expo["by_sleeve"].get(k, 0.0)), "range": reg["sleeves"][k]} for k in ("core", "tactical", "opportunistic")}
    sl["cash"] = {"pct": pct(max(0.0, st["cash_usd"])), "range": reg["sleeves"]["cash"]}
    if expo["by_sleeve"].get("systematic"):
        sl["systematic"] = {"pct": pct(expo["by_sleeve"]["systematic"]), "range": [0, p.d["limits"].get("max_systematic_notional", 1.5) * 100], "nota": "nocional del núcleo por regla"}
    st["sleeves"] = sl
    st["gross_cap_pct"] = reg["gross"]
    act = [b["name"] for b in p.d["breakers"] if st["dd_pct"] <= b["dd"]]
    new = [b for b in act if b not in (st.get("breakers_active") or [])]
    if new:
        out["warnings"].append("circuit breakers activados: %s" % ", ".join(new))
    st["breakers_active"] = act
    # benchmarks
    e = st["engine"]
    b = e.setdefault("bench", {})
    d, c, _ = px.last("SPY.US") if "SPY.US" in px.items else px.last("SPY")  # capa de datos: EE.UU. con sufijo .US
    if c is not None:
        if "spy_base" not in b:
            b.update(spy_base=c, spy_last=c, spy_last_date=str(d), b6040=1.0, b6040x=1.0)
        else:
            if "b6040x" not in b:  # estados anteriores a 1.6: 60/40 sin interés desde la semilla de params
                b["b6040x"] = float((p.d.get("seeds") or {}).get("b6040_ex_interest", b["b6040"]))
            if d > D(b["spy_last_date"]):
                r = c / b["spy_last"] - 1
                days_ = (d - D(b["spy_last_date"])).days
                b["b6040"] *= 1 + 0.6 * r + 0.4 * p.d["cash_rate_usd"] * days_ / 365.0
                b["b6040x"] *= 1 + 0.6 * r
                b["spy_last"], b["spy_last_date"] = c, str(d)
    fo = p.d.get("bench_first_open") or {}
    bench = {"spy_close": b.get("spy_last"), "spy_cum_pct": rnd((b["spy_last"] / b["spy_base"] - 1) * 100, 3) if b.get("spy_base") else None,
             "b6040_cum_pct": rnd((b["b6040"] - 1) * 100, 3) if b.get("b6040") else None,
             "b6040_ex_interes_cum_pct": rnd((b["b6040x"] - 1) * 100, 3) if b.get("b6040x") else None,
             "spy_desde_primera_apertura_pct": rnd((b["spy_last"] / float(fo["spy_open"]) - 1) * 100, 3) if fo.get("spy_open") and b.get("spy_last") else None}
    ln = e.get("last_nav")
    if not ln or nav_day > D(ln["date"]):
        e["prev_nav"] = ln
    prev = e.get("prev_nav")
    e["last_nav"] = {"date": str(nav_day), "nav": rnd(nav)}
    pnl_day = nav - prev["nav"] if prev else nav - init
    icum = float(e.get("interest_cum_usd") or 0.0)
    st["interest_cum_usd"] = rnd(icum)
    st["nav_ex_interes_usd"] = rnd(nav - icum)
    st["pnl_total_ex_interes_pct"] = rnd((nav - icum) / init * 100 - 100, 2)
    out["nav"] = {"date": str(nav_day), "nav_usd": rnd(nav), "cash_usd": rnd(st["cash_usd"]), "pnl_day_usd": rnd(pnl_day),
                  "pnl_day_pct": rnd(pnl_day / (nav - pnl_day) * 100, 3) if nav - pnl_day else None,
                  "pnl_cum_pct": st["pnl_total_pct"], "interest_cum_usd": rnd(icum), "nav_ex_interes_usd": rnd(nav - icum),
                  "pnl_cum_ex_interes_pct": st["pnl_total_ex_interes_pct"], "peak_nav": st["peak_nav"], "dd_pct": st["dd_pct"],
                  "gross_pct": st["gross_pct"], "net_pct": st["net_pct"], "open_risk_pct": st["open_risk_pct"],
                  "by_sleeve": {k: v["pct"] for k, v in sl.items()}, "bench": bench, "regime": st.get("regime"),
                  "engine_version": ENGINE_VERSION}
    st["asof"] = str(asof)
    e["version"] = ENGINE_VERSION
    return nav_day


def cmd_step(a):
    p = Params(jload(a.params))
    st = jload(a.state)
    px = Prices(jload(a.prices, {}))
    events = jload(a.events, [])
    asof = D(a.asof or px.asof or dt.date.today())
    out = {"engine_version": ENGINE_VERSION, "ledger": [], "idea_updates": [], "closed": [], "expired_orders": [],
           "warnings": [], "audit": []}
    if px.mep is None and any(x.get("ccy") == "ARS" for x in st.get("positions", []) + st.get("pending_orders", [])):
        out["warnings"].append("falta MEP: no se pueden valuar posiciones en ARS")
    bk = Book(st, p, px, out)
    days = [d for i in px.items for d, _ in px.series(i)[0]]
    nav_day = min(max(days), asof) if days else asof
    bk.accrue_cash(nav_day)
    bk.run(events, asof)
    bk.accrue(nav_day)
    mark_and_metrics(st, p, px, asof, out)
    out["state"] = st
    jdump(out, a.out)


# ---------------- validación de ideas (charter secciones 6, 8 y 9) ----------------
ASSET_CLASSES = {"stock_ar", "cedear", "bond", "on", "letra", "option", "cfd", "fx_cfd", "crypto"}
SLEEVES = {"core", "tactical", "opportunistic", "systematic"}


def validate_idea(p, idea, prices=None):
    """Errores (bloquean) y advertencias de una idea antes de registrarla o dimensionarla."""
    E, W, C = [], [], {}
    g = idea.get
    if g("sleeve") == "systematic":
        return validate_systematic(p, idea, prices)
    for f in ("id", "head", "sleeve", "strategy_tag", "venue", "instrument", "asset_class", "direction", "entry",
              "stop", "targets", "conviction", "ccy", "thesis", "invalidation"):
        if g(f) in (None, "", []):
            E.append("falta el campo %s" % f)
    if not (g("horizon_days") or g("horizon_until")):
        E.append("falta horizon_days u horizon_until")
    if E:
        return {"ok": False, "errors": E, "warnings": W, "computed": C}
    ac, venue, tag, sleeve = g("asset_class"), g("venue"), g("strategy_tag"), g("sleeve")
    if ac not in ASSET_CLASSES:
        E.append("asset_class desconocida: %s" % ac)
    if sleeve not in SLEEVES:
        E.append("sleeve desconocido: %s" % sleeve)
    if tag not in (p.d.get("exit_policy_by_tag") or {}):
        E.append("strategy_tag fuera de la lista del charter: %s" % tag)
    vns = p.d.get("venues") or {}
    if venue not in vns:
        E.append("venue desconocido: %s" % venue)
    elif ac not in (vns[venue].get("serves") or []):
        E.append("%s no opera %s" % (venue, ac))
    if g("ccy") not in ("USD", "ARS"):
        E.append("ccy tiene que ser USD o ARS")
    s = sgn(g("direction"))
    entry = g("entry") or {}
    typ = str(entry.get("type", "MKT")).upper()
    if typ not in ("MKT", "LMT", "STOP"):
        E.append("entry.type tiene que ser MKT, LMT o STOP")
    try:
        px = float(entry.get("price") or g("ref_px"))
        stop = float(g("stop"))
        T = [float(t) for t in g("targets") if t is not None]
    except (TypeError, ValueError):
        E.append("entrada, stop y targets tienen que ser números (entry.price o ref_px)")
        return {"ok": False, "errors": E, "warnings": W, "computed": C}
    if not T:
        E.append("falta T1")
        return {"ok": False, "errors": E, "warnings": W, "computed": C}
    lv = [stop, px] + T
    if any(x <= 0 for x in lv):
        E.append("niveles no positivos")
    if s > 0 and not (stop < px < T[0] and all(T[i] < T[i + 1] for i in range(len(T) - 1))):
        E.append("largo: tiene que cumplirse stop < entrada < T1 < T2 (stop %s, entrada %s, targets %s)" % (stop, px, T))
    if s < 0 and not (stop > px > T[0] and all(T[i] > T[i + 1] for i in range(len(T) - 1))):
        E.append("corto: tiene que cumplirse stop > entrada > T1 > T2 (stop %s, entrada %s, targets %s)" % (stop, px, T))
    risk = abs(px - stop)
    rr = abs(T[0] - px) / risk if risk > EPS else 0.0
    C["rr"] = rnd(rr, 3)
    pol = p.policy_for(tag, g("exit_policy"))
    if sleeve in ("tactical", "opportunistic") and pol != "carry_hold" and rr < p.d["limits"]["min_rr"] and not g("rr_justification"):
        E.append("rr %.2f < %s en %s sin rr_justification" % (rr, p.d["limits"]["min_rr"], sleeve))
    if g("rr") is not None and abs(float(g("rr")) - rr) > 0.15:
        W.append("rr declarado %s distinto del calculado %.2f" % (g("rr"), rr))
    hd = g("horizon_days") or 0
    rt = round_trip_cost(p, ac, g("ccy"), g("liquid"), hd, g("direction", "long"), venue)
    move = abs(T[0] - px) / px
    C.update(rt_cost_pct=rnd(rt * 100, 3), move_to_t1_pct=rnd(move * 100, 3), hurdle_mult=rnd(move / rt, 2) if rt else None,
             exit_policy=pol, family=p.family(tag))
    if move < p.d["cost_hurdle_mult"] * rt and not g("hurdle_override_reason"):
        E.append("no pasa el hurdle de costos: movimiento a T1 %.2f%% < %sx costo %.2f%%" % (move * 100, p.d["cost_hurdle_mult"], rt * 100))
    if g("atr"):
        k = risk / float(g("atr"))
        C["stop_atr"] = rnd(k, 2)
        if k < 0.5:
            W.append("stop a %.2f ATR: dentro del ruido" % k)
        elif k > 6:
            W.append("stop a %.1f ATR: riesgo de cola" % k)
    elif ac != "letra":
        W.append("sin atr: el sizing no aplica el colchón de 0,5 ATR")
    m = float(g("multiplier") or 1)
    if ac in ("bond", "letra", "on") and abs(m - 0.01) > EPS:
        W.append("bonos, ONs y letras cotizan cada 100 VN: multiplier esperado 0,01 (es %s)" % m)
    if ac == "option" and venue == "Cocos" and abs(m - 100) > EPS:
        W.append("opciones BYMA: multiplier esperado 100 (es %s)" % m)
    if ac in DERIV and not g("margin_class"):
        W.append("CFD sin margin_class")
    if ac == "cedear" and g("ccy") == "USD":
        df = g("d_factor")
        if df is None:
            E.append("CEDEAR en especie D sin d_factor (charter sección 9: precio D = subyacente / ratio x CCL/MEP)")
        else:
            df = float(df)
            if not 0.85 <= df <= 1.25:
                E.append("d_factor %.3f fuera de rango plausible (0,85-1,25)" % df)
            u = g("underlying") or {}
            if u.get("entry") and u.get("ratio"):
                imp = float(u["entry"]) / float(u["ratio"]) * df
                C["entry_from_underlying"] = rnd(imp, 4)
                if abs(px / imp - 1) > 0.015:
                    E.append("la entrada %.4f no corresponde al subyacente %.2f / ratio %s x d_factor %.3f = %.4f" % (px, float(u["entry"]), u["ratio"], df, imp))
            if u.get("stop") and u.get("ratio") and abs(stop / (float(u["stop"]) / float(u["ratio"]) * df) - 1) > 0.015:
                E.append("el stop no corresponde al stop del subyacente convertido con d_factor")
    if prices is not None:
        d, last, src = prices.last(g("instrument"), idea)
        if last:
            dev = px / last - 1
            C.update(last_px=last, last_date=str(d), entry_vs_last_pct=rnd(dev * 100, 2))
            if abs(dev) > 0.30:
                E.append("entrada %.4f a %.0f%% del último precio %.4f (%s): probable error de unidades o especie" % (px, dev * 100, last, d))
            elif typ == "LMT" and ((s > 0 and px > last * 1.02) or (s < 0 and px < last * 0.98)):
                W.append("límite del lado comprador por encima del mercado (se llena como MKT)")
            elif typ == "LMT" and abs(dev) > 0.12:
                W.append("límite a %.1f%% del último precio: probabilidad de llenado baja" % (dev * 100))
            if (s > 0 and stop >= last) or (s < 0 and stop <= last):
                E.append("el stop ya está superado por el último precio %.4f" % last)
        else:
            W.append("sin precio de referencia para %s" % g("instrument"))
    if not g("charter_version"):
        W.append("falta charter_version")
    if not g("data_refs"):
        W.append("faltan data_refs (precio, fuente y timestamp)")
    if sleeve == "core" and not (g("expected_return_12m_pct") and g("valuation_anchor")):
        E.append("core requiere expected_return_12m_pct y valuation_anchor")
    return {"ok": not E, "errors": E, "warnings": W, "computed": C}


def validate_systematic(p, idea, prices=None):
    """Orden del núcleo sistemático: la entrada y la salida las decide la regla pre-registrada (rule_signal), no un stop."""
    E, W, C = [], [], {}
    g = idea.get
    for f in ("id", "head", "instrument", "asset_class", "venue", "direction", "ccy", "rule_signal", "target_notional_pct"):
        if g(f) in (None, "", []):
            E.append("falta el campo %s" % f)
    rs = g("rule_signal") or {}
    if g("rule_signal") and not rs.get("strategy_id"):
        E.append("rule_signal sin strategy_id")
    if g("asset_class") not in DERIV:
        E.append("el núcleo sistemático se opera con CFDs (asset_class cfd)")
    vns = p.d.get("venues") or {}
    if g("venue") not in vns:
        E.append("venue desconocido: %s" % g("venue"))
    try:
        t = float(g("target_notional_pct"))
        if not 0 < t <= p.d["limits"].get("max_systematic_notional", 1.5) * 100 + EPS:
            E.append("target_notional_pct fuera de rango (0 a %s)" % (p.d["limits"].get("max_systematic_notional", 1.5) * 100))
    except (TypeError, ValueError):
        E.append("target_notional_pct tiene que ser un número")
    if not g("margin_class"):
        W.append("CFD sin margin_class")
    if prices is not None:
        d, last, src = prices.last(g("instrument"), idea)
        if last:
            C.update(last_px=last, last_date=str(d))
        else:
            W.append("sin precio de referencia para %s" % g("instrument"))
    return {"ok": not E, "errors": E, "warnings": W, "computed": C}


def cmd_validate(a):
    p = Params(jload(a.params))
    idea = jload(a.idea)
    px = Prices(jload(a.prices)) if a.prices else None
    res = validate_idea(p, idea, px)
    res["engine_version"] = ENGINE_VERSION
    res["idea_id"] = idea.get("id")
    jdump(res, a.out)


# ---------------- sizing y límites ----------------
def exposures(st):
    return st.get("exposures_pct") or {}


def cmd_size(a):
    p = Params(jload(a.params))
    st = jload(a.state)
    idea = jload(a.idea)
    vetoes = jload(a.vetoes, [])
    reg_name = a.regime or st.get("regime") or "NEUTRAL"
    reg = p.regime(reg_name)
    L = p.d["limits"]
    nav = float(st["nav_usd"])
    mep = float(a.mep) if a.mep else st.get("mep")
    ac, ccy = idea["asset_class"], idea.get("ccy", "USD")
    s = sgn(idea.get("direction", "long"))
    m = float(idea.get("multiplier", 1))
    entry = idea.get("entry") or {}
    px = float(entry.get("price") or idea.get("ref_px"))
    stop = idea.get("stop")
    T = [float(t) for t in (idea.get("targets") or []) if t is not None]
    atr = float(idea.get("atr") or 0)
    lot = float(idea.get("lot") or 1)
    sleeve = idea.get("sleeve", "tactical")
    tag = idea.get("strategy_tag")
    policy = p.policy_for(tag, idea.get("exit_policy"))
    fx = fxu(ccy, mep)
    unit = px * m * fx
    venue = idea.get("venue")
    rt = round_trip_cost(p, ac, ccy, idea.get("liquid"), idea.get("horizon_days") or 0, idea.get("direction", "long"), venue)
    checks, warns, caps = [], [], {}

    def chk(name, value, limit, ok, hard=True):
        checks.append({"name": name, "value": rnd(value, 4) if isinstance(value, float) else value, "limit": limit, "ok": bool(ok), "hard": hard})

    sys_now = (exposures(st).get("by_sleeve") or {}).get("systematic", 0) or 0  # % del NAV ya en el núcleo
    for o in st.get("pending_orders", []):
        if o.get("sleeve") == "systematic" and not o.get("action"):
            try:
                sys_now += float(o["qty"]) * float(o.get("price") or o.get("ref_px")) * float(o.get("multiplier", 1)) * fxu(o.get("ccy", "USD"), mep) / nav * 100
            except (TypeError, ValueError, KeyError):
                warns.append("orden del núcleo sin precio de referencia")
    if sleeve == "systematic":
        # Núcleo por regla: el tamaño es el delta entre el objetivo y lo que ya hay del mismo instrumento (posiciones
        # del núcleo + órdenes pendientes del núcleo), valuado al precio de referencia de la orden. Se rebalancea sólo si
        # el desvío supera la banda (2 puntos del NAV, la misma de la regla registrada); el exceso se cierra con close y qty.
        max_sys = p.d["limits"].get("max_systematic_notional", 1.5)
        band = p.d["limits"].get("systematic_band", 0.02)
        tgt = float(idea.get("target_notional_pct") or 0) / 100.0
        held_q = sum(float(x["qty"]) * sgn(x.get("direction")) for x in st.get("positions", [])
                     if not x.get("closed") and x.get("sleeve") == "systematic" and x.get("instrument") == idea["instrument"])
        pend_q = sum(float(o["qty"]) * sgn(o.get("direction")) for o in st.get("pending_orders", [])
                     if o.get("sleeve") == "systematic" and not o.get("action") and o.get("instrument") == idea["instrument"])
        cur = (held_q + pend_q) * unit * s  # nocional actual en la dirección de la orden
        delta = tgt * nav - cur
        accion = "comprar" if delta > band * nav + EPS else "reducir" if delta < -band * nav - EPS else "nada"
        if accion == "nada":
            warns.append("dentro de la banda de %.0f puntos del NAV: actual %.2f%%, objetivo %.2f%%; no se opera" % (band * 100, cur / nav * 100, tgt * 100))
        caps["nocional_objetivo"] = max(0.0, delta) / unit if accion == "comprar" else 0.0
        caps["tope_nucleo"] = max(0.0, max_sys * nav - sys_now / 100.0 * nav) / unit
        mr = p.margin_rate(venue, ac, idea.get("margin_class"))
        L_ = p.d["limits"]
        caps["margen"] = max(0.0, L_.get("max_margin", 0.30) * nav - (st.get("margin_used_pct") or 0) / 100.0 * nav) / (unit * mr) if mr else float("inf")
        binding = min(caps, key=caps.get)
        qty = floor_lot(max(0.0, caps[binding]), lot)
        reducir = floor_lot(-delta / unit, lot) if accion == "reducir" else 0.0
        if accion == "reducir":
            warns.append("exceso sobre el objetivo: cerrar %s con action close y qty (actual %.2f%%, objetivo %.2f%%)" % (reducir, cur / nav * 100, tgt * 100))
        if accion == "comprar":
            chk("cantidad_minima", qty, ">= lote %s" % lot, qty >= lot - EPS)
        else:
            chk("sin_compra", accion, "comprar sólo si el objetivo supera lo actual en más de la banda", False, hard=True)
        chk("veto_risk", idea.get("id"), "sin veto", not any(v in vetoes for v in (idea.get("id"), idea["instrument"])))
        val = validate_idea(p, idea, Prices(jload(a.prices)) if getattr(a, "prices", None) else None)
        chk("validacion", len(val["errors"]), "0 errores: " + " | ".join(val["errors"])[:400] if val["errors"] else "0 errores", val["ok"])
        warns.extend(val["warnings"])
        jdump({"engine_version": ENGINE_VERSION, "ok": all(c["ok"] for c in checks if c["hard"]), "qty": qty, "binding_constraint": binding,
               "accion": accion, "reducir_qty": reducir, "actual_pct": rnd(cur / nav * 100, 2), "objetivo_pct": rnd(tgt * 100, 2),
               "delta_pct": rnd(delta / nav * 100, 2),
               "notional_usd": rnd(qty * unit), "notional_pct": rnd(qty * unit / nav * 100, 2), "risk_usd": None, "risk_pct": None,
               "rt_cost_pct": rnd(rt * 100, 3), "exit_policy": "regla", "family": "sistematico", "regime": reg_name,
               "checks": checks, "caps_qty": {k: rnd(v, 4) for k, v in caps.items()}, "warnings": warns}, a.out)
        return

    lo, hi = p.d["risk_per_idea"].get(sleeve, p.d["risk_per_idea"]["tactical"])
    target_risk = (lo + hi) / 2.0
    br = st.get("breakers_active") or []
    if any("dd8" in b for b in br) and sleeve == "opportunistic":
        target_risk *= 0.5
    gross_cap = reg["gross"] * (0.75 if any("dd12" in b for b in br) else 1.0)
    chk("breaker_sin_oportunisticas", sleeve, "no opportunistic con dd12", not (sleeve == "opportunistic" and any(("dd12" in b) or ("dd18" in b) or ("dd20" in b) for b in br)))
    chk("breaker_solo_core", sleeve, "sólo core/hedge con dd18", not (any(("dd18" in b) or ("dd20" in b) for b in br) and sleeve != "core" and tag not in ("hedge", "gold_hedge")))
    risk_unit = ((abs(px - float(stop)) + p.d["atr_buffer"] * atr) * m * fx if stop is not None else unit) + rt * unit
    if sleeve == "core":
        w = float(idea.get("target_weight_pct") or p.d["core_default_weight"] * 100) / 100.0
        caps["peso_core"] = w * nav / unit
    else:
        caps["riesgo_objetivo"] = target_risk * nav / risk_unit
    ex = copy.deepcopy(exposures(st))
    # las órdenes pendientes (ya aprobadas) cuentan como si estuvieran llenadas
    pend_cash = pend_risk = 0.0
    for o in st.get("pending_orders", []):
        if o.get("action"):
            continue
        try:
            o_px = float(o.get("price") or o.get("ref_px"))
        except (TypeError, ValueError):
            warns.append("orden pendiente sin precio de referencia: %s" % o.get("instrument"))
            continue
        o_fx = fxu(o.get("ccy", "USD"), mep)
        o_not = float(o["qty"]) * o_px * float(o.get("multiplier", 1)) * o_fx
        o_pct = o_not / nav * 100
        o_core = o.get("sleeve") == "systematic"
        for key, val in (("by_issuer", None if o_core else (o.get("issuer") or o["instrument"])), ("by_sector", o.get("sector") or "s/d"),
                         ("by_country", country_of(o)), ("by_sleeve", o.get("sleeve") or "otro")):
            if val is None:
                continue
            ex.setdefault(key, {})[val] = (ex.get(key, {}).get(val) or 0) + o_pct
        st["gross_pct"] = (st.get("gross_pct") or 0) + o_pct
        if o["asset_class"] == "crypto":
            st["crypto_pct"] = (st.get("crypto_pct") or 0) + o_pct
        if o["asset_class"] == "option" and sgn(o.get("direction")) > 0:
            st["option_premium_pct"] = (st.get("option_premium_pct") or 0) + o_pct
        if o.get("stop") is not None:
            pend_risk += float(o["qty"]) * abs(o_px - float(o["stop"])) * float(o.get("multiplier", 1)) * o_fx
        if o["asset_class"] not in DERIV and sgn(o.get("direction")) > 0:
            pend_cash += o_not * (1 + p.comm(o["asset_class"], o.get("venue")) + p.conv(o.get("ccy", "USD"), o["asset_class"], o.get("venue")))
        if o["asset_class"] in DERIV:
            st["margin_used_pct"] = (st.get("margin_used_pct") or 0) + o_pct * p.margin_rate(o.get("venue"), o["asset_class"], o.get("margin_class"))
    st["open_risk_pct"] = (st.get("open_risk_pct") or 0) + pend_risk / nav * 100
    st["cash_usd"] = st.get("cash_usd", 0) - pend_cash
    issuer = idea.get("issuer") or idea["instrument"]
    lim_iss = L["max_broad_etf"] if idea.get("broad_etf") else L["max_issuer"]
    caps["emisor"] = max(0.0, lim_iss * nav - (ex.get("by_issuer", {}).get(issuer, 0) or 0) / 100.0 * nav) / unit
    if idea.get("sector"):
        caps["sector"] = max(0.0, L["max_sector"] * nav - (ex.get("by_sector", {}).get(idea["sector"], 0) or 0) / 100.0 * nav) / unit
    country = country_of(idea)
    if country == "AR":
        caps["riesgo_argentina"] = max(0.0, L["max_country_ar"] * nav - (ex.get("by_country", {}).get("AR", 0) or 0) / 100.0 * nav) / unit
    if ac == "crypto":
        caps["cripto"] = max(0.0, L["max_crypto"] * nav - (st.get("crypto_pct") or 0) / 100.0 * nav) / unit
    if ac == "option" and s > 0:
        caps["prima_opciones"] = max(0.0, L["max_option_premium"] * nav - (st.get("option_premium_pct") or 0) / 100.0 * nav) / unit
    caps["exposicion_bruta"] = max(0.0, gross_cap / 100.0 * nav - ((st.get("gross_pct") or 0) - sys_now) / 100.0 * nav) / unit
    sl_hi = reg["sleeves"].get(sleeve, [0, 100])[1]
    caps["rango_sleeve"] = max(0.0, sl_hi / 100.0 * nav - (ex.get("by_sleeve", {}).get(sleeve, 0) or 0) / 100.0 * nav) / unit
    if idea.get("adv_usd"):
        caps["liquidez"] = L["liquidity_frac"] * float(idea["adv_usd"]) / unit
    else:
        warns.append("sin adv_usd: no se pudo verificar liquidez")
    if ac not in DERIV and s > 0:
        caps["cash_disponible"] = max(0.0, st["cash_usd"]) / (unit * (1 + p.comm(ac, venue) + p.conv(ccy, ac, venue)))
    if ac in DERIV:
        mr = p.margin_rate(venue, ac, idea.get("margin_class"))
        caps["margen"] = max(0.0, L.get("max_margin", 0.30) * nav - (st.get("margin_used_pct") or 0) / 100.0 * nav) / (unit * mr) if mr else float("inf")
    rem_risk = max(0.0, L["max_open_risk"] * nav - (st.get("open_risk_pct") or 0) / 100.0 * nav)
    caps["riesgo_abierto_total"] = rem_risk / risk_unit
    binding = min(caps, key=caps.get)
    qty = floor_lot(max(0.0, caps[binding]), lot)
    notional = qty * unit
    risk_usd = qty * risk_unit
    chk("cantidad_minima", qty, ">= lote %s" % lot, qty >= lot - EPS)
    move = abs(T[0] - px) / px if T else 0.0
    chk("hurdle_costos", move, ">= %sx costo ida y vuelta (%.2f%%)" % (p.d["cost_hurdle_mult"], rt * 100), move >= p.d["cost_hurdle_mult"] * rt)
    if stop is not None and T:
        rr = abs(T[0] - px) / abs(px - float(stop)) if abs(px - float(stop)) > EPS else 0
        need = sleeve in ("tactical", "opportunistic") and policy != "carry_hold"
        chk("rr_minimo", rr, ">= %s" % L["min_rr"], rr >= L["min_rr"] or not need, hard=need)
    chk("stop_definido", stop, "obligatorio", stop is not None)
    chk("veto_risk", idea.get("id"), "sin veto", not any(v in vetoes for v in (idea.get("id"), idea["instrument"])))
    val = validate_idea(p, idea, Prices(jload(a.prices)) if getattr(a, "prices", None) else None)
    chk("validacion", len(val["errors"]), "0 errores: " + " | ".join(val["errors"])[:400] if val["errors"] else "0 errores", val["ok"])
    warns.extend(val["warnings"])
    if sleeve != "core" and risk_usd < 0.5 * target_risk * nav and qty >= lot:
        warns.append("tamaño menor al objetivo por el límite '%s'" % binding)
    ok = all(c["ok"] for c in checks if c["hard"])
    jdump({"engine_version": ENGINE_VERSION, "ok": ok, "qty": qty, "binding_constraint": binding,
           "notional_usd": rnd(notional), "risk_usd": rnd(risk_usd), "risk_pct": rnd(risk_usd / nav * 100, 3),
           "rt_cost_pct": rnd(rt * 100, 3), "exit_policy": policy, "family": p.family(tag), "regime": reg_name,
           "checks": checks, "caps_qty": {k: rnd(v, 4) for k, v in caps.items()}, "warnings": warns}, a.out)


def cmd_check(a):
    p = Params(jload(a.params))
    st = jload(a.state)
    reg = p.regime(a.regime or st.get("regime"))
    L = p.d["limits"]
    ex = exposures(st)
    rows = []

    def row(name, value, limit):
        v = value or 0.0
        util = v / limit * 100 if limit else 0
        rows.append({"name": name, "value": rnd(v, 2), "limit": limit, "util_pct": rnd(util, 1),
                     "status": "breach" if util > 100 else "warn" if util >= 80 else "ok"})

    row("riesgo_abierto_total_pct", st.get("open_risk_pct"), L["max_open_risk"] * 100)  # satélites (el núcleo va por VaR)
    sysp = (ex.get("by_sleeve") or {}).get("systematic") or 0
    row("exposicion_bruta_satelites_pct", (st.get("gross_pct") or 0) - sysp, reg["gross"])
    row("nucleo_sistematico_pct", sysp, L.get("max_systematic_notional", 1.5) * 100)
    row("riesgo_argentina_pct", ex.get("by_country", {}).get("AR"), L["max_country_ar"] * 100)
    row("cripto_pct", st.get("crypto_pct"), L["max_crypto"] * 100)
    row("prima_opciones_pct", st.get("option_premium_pct"), L["max_option_premium"] * 100)
    broad = {x.get("issuer") or x["instrument"] for x in st.get("positions", []) if x.get("broad_etf") and x.get("sleeve") != "systematic"}
    for k, v in (ex.get("by_issuer") or {}).items():
        row("emisor:" + k, v, (L["max_broad_etf"] if k in broad else L["max_issuer"]) * 100)
    for k, v in (ex.get("by_sector") or {}).items():
        if k != "s/d":
            row("sector:" + k, v, L["max_sector"] * 100)
    for k, rg in reg["sleeves"].items():
        v = (st.get("sleeves") or {}).get(k, {}).get("pct") or 0.0
        rows.append({"name": "sleeve:" + k, "value": v, "limit": rg, "util_pct": None,
                     "status": "ok" if rg[0] - EPS <= v <= rg[1] + EPS else "warn"})
    row("margen_usado_pct", st.get("margin_used_pct"), L.get("max_margin", 0.30) * 100)
    if st.get("cash_usd", 0) < 0:
        rows.append({"name": "cash_negativo", "value": st["cash_usd"], "limit": 0, "util_pct": None, "status": "breach"})
    jdump({"engine_version": ENGINE_VERSION, "limits": rows, "breakers_active": st.get("breakers_active", [])}, a.out)


def cmd_cost(a):
    p = Params(jload(a.params))
    idea = jload(a.idea)
    entry = idea.get("entry") or {}
    px = float(entry.get("price") or idea.get("ref_px"))
    T = [float(t) for t in (idea.get("targets") or []) if t is not None]
    hd = idea.get("horizon_days") or 0
    rt = round_trip_cost(p, idea["asset_class"], idea.get("ccy", "USD"), idea.get("liquid"), hd, idea.get("direction", "long"), idea.get("venue"))
    move = abs(T[0] - px) / px if T else None
    need = p.d["cost_hurdle_mult"] * rt
    alts = []
    for vn, v in (p.d.get("venues") or {}).items():
        for ac2 in v.get("serves", []):
            ccy2 = "ARS" if (ac2 in ("letra", "stock_ar") or (idea.get("ccy") == "ARS" and ac2 not in DERIV and ac2 != "crypto")) else "USD"
            alts.append({"venue": vn, "asset_class": ac2, "rt_cost_pct": rnd(round_trip_cost(p, ac2, ccy2, idea.get("liquid"), hd, idea.get("direction", "long"), vn) * 100, 3)})
    jdump({"rt_cost_pct": rnd(rt * 100, 3), "move_to_t1_pct": rnd(move * 100, 3) if move is not None else None,
           "hurdle_pct": rnd(need * 100, 3), "hurdle_ok": (move or 0) >= need,
           "exit_policy": p.policy_for(idea.get("strategy_tag"), idea.get("exit_policy")),
           "family": p.family(idea.get("strategy_tag")), "venue": idea.get("venue"),
           "alternatives_by_venue": sorted(alts, key=lambda x: x["rt_cost_pct"])}, a.out)


# ---------------- indicadores y shadow books ----------------
def indicators(rows, freq="daily"):
    rows = sorted([r for r in rows if r.get("c") is not None], key=lambda r: str(r["date"]))
    c = [float(r["c"]) for r in rows]
    n = len(c)
    per_year = 52 if freq == "weekly" else 252
    long_n, mid_n = (40, 10) if freq == "weekly" else (200, 50)
    skip, look = (4, 52) if freq == "weekly" else (21, 252)
    vol_n = 26 if freq == "weekly" else 60
    sma = lambda k: sum(c[-k:]) / k if n >= k else None
    res = {"n_obs": n, "freq": freq, "last_date": str(rows[-1]["date"])[:10] if rows else None, "c": c[-1] if c else None,
           "sma_mid": sma(mid_n), "sma_long": sma(long_n), "sma20": sma(20) if freq == "daily" else sma(4)}
    res["mom_12_1"] = (c[-1 - skip] / c[-1 - look] - 1) if n > look else None
    res["ret_1m"] = (c[-1] / c[-1 - (4 if freq == "weekly" else 21)] - 1) if n > (4 if freq == "weekly" else 21) else None
    res["ret_3m"] = (c[-1] / c[-1 - (13 if freq == "weekly" else 63)] - 1) if n > (13 if freq == "weekly" else 63) else None
    lr = [math.log(c[i] / c[i - 1]) for i in range(max(1, n - vol_n), n)] if n > 2 else []
    if len(lr) > 2:
        mu = sum(lr) / len(lr)
        res["vol_ann"] = math.sqrt(sum((x - mu) ** 2 for x in lr) / (len(lr) - 1)) * math.sqrt(per_year)
    else:
        res["vol_ann"] = None
    if n > 15:
        tr = []
        for i in range(n - 14, n):
            h, l = rows[i].get("h"), rows[i].get("l")
            if h is not None and l is not None:
                tr.append(max(float(h) - float(l), abs(float(h) - c[i - 1]), abs(float(l) - c[i - 1])))
            else:
                tr.append(abs(c[i] - c[i - 1]) * 1.25)
        res["atr14"] = sum(tr) / len(tr)
        gains = [max(0.0, c[i] - c[i - 1]) for i in range(n - 14, n)]
        losses = [max(0.0, c[i - 1] - c[i]) for i in range(n - 14, n)]
        ag, al = sum(gains) / 14, sum(losses) / 14
        res["rsi14"] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    res["trend_on"] = (res["sma_long"] is not None and res["mom_12_1"] is not None and c[-1] > res["sma_long"] and res["mom_12_1"] > 0)
    res["data_ok"] = res["sma_long"] is not None and res["mom_12_1"] is not None and res["vol_ann"] is not None
    return {k: (rnd(v, 6) if isinstance(v, float) else v) for k, v in res.items()}


def cmd_indicators(a):
    jdump(indicators(jload(a.closes), a.freq), a.out)


def cmd_trend(a):
    p = Params(jload(a.params))
    cfg = p.d["shadow"]["trend"]
    hist = jload(a.hist)
    uni = cfg["universe"]
    N = len(uni)
    sig, w = {}, {}
    for sym in uni:
        rows = hist.get(sym)
        if not rows:
            sig[sym] = {"data_ok": False, "trend_on": False, "nota": "sin historia"}
            continue
        ind = indicators(rows, a.freq)
        sig[sym] = ind
        if ind["trend_on"] and ind["data_ok"] and ind["vol_ann"]:
            w[sym] = (1.0 / N) * min(cfg["max_mult"], cfg["target_vol"] / ind["vol_ann"])
    tot = sum(w.values())
    if tot > 1:
        w = {k: v / tot for k, v in w.items()}
    meta = {sym: {"asset_class": cfg["asset_class"].get(sym, cfg["default_asset_class"]), "ccy": "USD", "multiplier": 1} for sym in uni}
    jdump({"engine_version": ENGINE_VERSION, "rule": "largo si cierre > SMA larga y momentum 12-1 > 0; peso = 1/N x min(%s, vol objetivo %s / vol)" % (cfg["max_mult"], cfg["target_vol"]),
           "signals": sig, "weights": {k: rnd(v, 4) for k, v in w.items()}, "cash_weight": rnd(1 - sum(w.values()), 4), "meta": meta}, a.out)


def cmd_carry(a):
    """Carry en pesos, regla carry_v2: spread en USD + tasa real ex-ante + elección fija/CER por inflación breakeven."""
    p = Params(jload(a.params))
    cfg = p.d["shadow"]["carry"]
    i = jload(a.inputs)
    warn = []
    tem = float(i["tem_monthly"])
    dev_in = i.get("exp_deval_monthly")
    if dev_in in (None, ""):  # carry_v3 no lo usa para decidir: sólo para spread_usd_fija/cer informativos
        dev_in = i.get("exp_deval_market") if i.get("exp_deval_market") not in (None, "") else i.get("exp_deval_ref")
        if dev_in in (None, ""):
            raise SystemExit("carry: falta exp_deval_monthly (v2) o exp_deval_ref / exp_deval_market (v3)")
        warn.append("sin exp_deval_monthly: spread_usd_fija y spread_usd_cer informativos con exp_deval_market (o exp_deval_ref)")
    dev = float(dev_in)
    rp_ok = float(i.get("rp_change_4w_bp") or 0) <= cfg["max_rp_change_bp"]
    infl = i.get("exp_infl_monthly")
    infl = float(infl) if infl not in (None, "") else None
    cer_real = i.get("cer_real_monthly")
    cer_real = float(cer_real) if cer_real not in (None, "") else None
    cer_tk = i.get("cer_ticker")
    min_real = cfg.get("min_real_rate_monthly", 0.0)
    margin = cfg.get("infl_margin_monthly", 0.001)
    # 1) tasa fija: carry en USD y tasa real
    spread_fija = tem - dev
    real = (1 + tem) / (1 + infl) - 1 if infl is not None else None
    # 2) CER: inflación breakeven y retorno nominal esperado del CER con la inflación esperada
    be = (1 + tem) / (1 + cer_real) - 1 if cer_real is not None else None
    cer_nominal = (1 + cer_real) * (1 + infl) - 1 if (cer_real is not None and infl is not None) else None
    spread_cer = cer_nominal - dev if cer_nominal is not None else None
    v4 = str(i.get("rule_version") or "") == "carry_v4"
    band = cfg.get("choice_band_monthly", 0.0005)
    prev = i.get("prev_choice") if i.get("prev_choice") in ("fija", "cer") else None
    choice, tk, spread = "fija", i["ticker"], spread_fija
    choice_reason = None
    if be is not None and infl is not None and cer_tk:
        thr = be - margin
        if v4 and prev:  # carry_v4: banda de indiferencia alrededor del umbral; se cambia sólo si la diferencia la supera
            to_cer = infl > thr + band if prev == "fija" else not (infl < thr - band)
            choice_reason = "previa %s; umbral %.5f ± banda %.5f; inflación esperada %.5f" % (prev, thr, band, infl)
        else:
            to_cer = infl > thr
        if to_cer:
            choice, tk, spread = "cer", cer_tk, spread_cer  # la inflación esperada se come el premio de la tasa fija: CER protege
    if v4 and not prev:
        warn.append("carry_v4 sin prev_choice: elección sin banda (primera corrida o sin historia)")
    if infl is None:
        warn.append("sin inflación esperada: no se evalúa la tasa real ni la elección fija/CER")
    elif cer_real is None or not cer_tk:
        warn.append("sin bono CER comparable: se evalúa sólo la tasa fija")
    real_ok = True if real is None else real >= min_real
    v3 = i.get("exp_deval_ref") not in (None, "")
    if v4 and not v3:
        raise SystemExit("carry_v4 necesita los insumos de carry_v3 (exp_deval_ref, exp_deval_market, rt_cost_pct, months_to_maturity, fx_chg_20d)")
    if v3:
        # carry_v3: devaluación de referencia independiente del mercado (inflación esperada local - EE.UU.),
        # la implícita del mercado como control, mínimo = costo ida y vuelta por mes + premio, y freno por suba reciente del dólar
        ref = float(i["exp_deval_ref"])
        mkt = i.get("exp_deval_market")
        if mkt in (None, ""):
            warn.append("sin exp_deval_market: el control (b) usa %s" % ("exp_deval_monthly" if i.get("exp_deval_monthly") not in (None, "") else "la devaluación de referencia"))
        mkt = float(mkt) if mkt not in (None, "") else dev
        months = max(float(i.get("months_to_maturity") or 4), 0.5)
        ramas = {"fija": {"exp_ret": 1 + tem, "hurdle": float(i.get("rt_cost_pct") or 0) / 100 / months + cfg.get("premium_monthly", 0.0025)}}
        if cer_nominal is not None:
            if v4:  # carry_v4: la rama CER con su propio costo ida y vuelta y su plazo
                if i.get("cer_rt_cost_pct") in (None, ""):
                    warn.append("carry_v4 sin cer_rt_cost_pct: la rama CER usa el costo de la letra")
                c_cost = float(i.get("cer_rt_cost_pct") if i.get("cer_rt_cost_pct") not in (None, "") else (i.get("rt_cost_pct") or 0))
                c_months = max(float(i.get("cer_months_to_maturity") or months), 0.5)
                ramas["cer"] = {"exp_ret": 1 + cer_nominal, "hurdle": c_cost / 100 / c_months + cfg.get("premium_monthly", 0.0025)}
            else:
                ramas["cer"] = {"exp_ret": 1 + cer_nominal, "hurdle": ramas["fija"]["hurdle"]}
        for r_ in ramas.values():
            r_["spread_ref"] = r_["exp_ret"] - 1 - ref
            r_["spread_market"] = r_["exp_ret"] - 1 - mkt
        sel = ramas.get(choice) or ramas["fija"]
        spread, spread_mkt, hurdle = sel["spread_ref"], sel["spread_market"], sel["hurdle"]
        fx20 = i.get("fx_chg_20d")
        fx_ok = True if fx20 in (None, "") else float(fx20) <= cfg.get("max_fx_chg_20d", 0.03)
        if fx20 in (None, ""):
            warn.append("sin variación del A3500 en 20 ruedas: no se evalúa el freno cambiario")
        if not i.get("rt_cost_pct"):
            warn.append("sin costo ida y vuelta: el mínimo es sólo el premio")
        on = spread >= hurdle and spread_mkt >= 0 and fx_ok and rp_ok and real_ok
    else:
        on = spread >= cfg["min_spread_monthly"] and rp_ok and real_ok
    w = {tk: 1.0} if on else {}
    meta = {i["ticker"]: {"asset_class": cfg["asset_class"], "ccy": "ARS", "multiplier": float(i.get("multiplier", 0.01))}}
    if cer_tk:
        meta[cer_tk] = {"asset_class": cfg.get("cer_asset_class", "bond"), "ccy": "ARS", "multiplier": float(i.get("cer_multiplier", 0.01))}
    if v4:
        rule = ("carry_v4: carry_v3 con (1) el resultado de las dos ramas, fija y CER, (2) la rama CER con su propio costo ida y vuelta "
                "(cer_rt_cost_pct) y plazo, y (3) banda de indiferencia de %.2f%% mensual alrededor del umbral fija/CER (inflación esperada contra "
                "breakeven menos %.2f%%): se cambia de rama sólo si la diferencia supera la banda respecto de la elección previa (prev_choice)"
                % (band * 100, margin * 100))
        extra = {"spread_ref": rnd(spread, 5), "spread_market": rnd(spread_mkt, 5), "hurdle_monthly": rnd(hurdle, 5), "fx_ok": fx_ok,
                 "exp_deval_ref": float(i["exp_deval_ref"]), "exp_deval_market": mkt, "prev_choice": prev, "choice_band_monthly": band,
                 "choice_reason": choice_reason,
                 "ramas": {k: {"spread_ref": rnd(v["spread_ref"], 5), "spread_market": rnd(v["spread_market"], 5), "hurdle_monthly": rnd(v["hurdle"], 5),
                               "pasa": v["spread_ref"] >= v["hurdle"] and v["spread_market"] >= 0} for k, v in ramas.items()}}
    elif v3:
        rule = ("carry_v3: en pesos si (a) rendimiento esperado - devaluación de referencia (inflación esperada local - EE.UU.) >= costo ida y vuelta por mes + %.2f%%, "
                "(b) no rinde menos que la devaluación implícita del mercado, (c) tasa real ex-ante >= %.2f%% mensual, (d) el A3500 no subió más de %.1f%% en 20 ruedas "
                "y (e) el riesgo país no sube > %s pb en 4 semanas; fija salvo que la inflación esperada supere la breakeven fija/CER menos %.2f%%, en cuyo caso CER"
                % (cfg.get("premium_monthly", 0.0025) * 100, min_real * 100, cfg.get("max_fx_chg_20d", 0.03) * 100, cfg["max_rp_change_bp"], margin * 100))
        extra = {"spread_ref": rnd(spread, 5), "spread_market": rnd(spread_mkt, 5), "hurdle_monthly": rnd(hurdle, 5), "fx_ok": fx_ok,
                 "exp_deval_ref": float(i["exp_deval_ref"]), "exp_deval_market": mkt}
    else:
        rule = ("carry_v2: en pesos si el spread en USD (rendimiento esperado - devaluación esperada) >= %.2f%% mensual, la tasa real ex-ante >= %.2f%% mensual "
                "y el riesgo país no sube > %s pb en 4 semanas; fija salvo que la inflación esperada supere la breakeven fija/CER menos %.2f%%, en cuyo caso CER"
                % (cfg["min_spread_monthly"] * 100, min_real * 100, cfg["max_rp_change_bp"], margin * 100))
        extra = {}
    jdump({"engine_version": ENGINE_VERSION, "rule_version": "carry_v4" if v4 else "carry_v3" if v3 else "carry_v2", "rule": rule, **extra,
           "spread_monthly": rnd(spread, 5), "spread_usd_fija": rnd(spread_fija, 5), "spread_usd_cer": rnd(spread_cer, 5),
           "real_rate_monthly": rnd(real, 5), "real_ok": real_ok, "breakeven_infl_monthly": rnd(be, 5), "exp_infl_monthly": infl,
           "choice": choice, "rp_ok": rp_ok, "on": on, "weights": w, "cash_weight": 0.0 if on else 1.0, "meta": meta, "warnings": warn}, a.out)


def cmd_shadow(a):
    p = Params(jload(a.params))
    bk = jload(a.book) or {}
    px = Prices(jload(a.prices, {}))
    tg = jload(a.targets, {}) or {}
    asof = D(a.asof or px.asof or dt.date.today())
    init = float(p.d.get("initial_capital", 10000))
    bk.setdefault("book", a.name or "shadow")
    bk.setdefault("inception", str(asof))
    bk.setdefault("cash_usd", init)
    bk.setdefault("positions", {})
    bk.setdefault("nav_hist", [])
    bk.setdefault("costs_usd", 0.0)
    meta = dict(bk.get("meta", {}))
    meta.update(tg.get("meta", {}))
    bk["meta"] = meta
    warns, trades = [], []
    last_day = D(bk["nav_hist"][-1]["date"]) if bk["nav_hist"] else None

    def val(sym, q):
        mt = meta.get(sym, {})
        d, c, _ = px.last(sym)
        if c is None:
            c = bk["positions"][sym].get("last_px") if sym in bk["positions"] else None
            if c is None:
                return None, None
            warns.append("sin precio para %s; se usa el último" % sym)
        return q * c * float(mt.get("multiplier", 1)) * fxu(mt.get("ccy", "USD"), px.mep), c

    days = [d for i in px.items for d, _ in px.series(i)[0]]
    nav_day = min(max(days), asof) if days else asof
    if last_day and bk["cash_usd"] > 0 and nav_day > last_day:
        bk["cash_usd"] += bk["cash_usd"] * p.d["cash_rate_usd"] * (nav_day - last_day).days / 365.0
    nav = bk["cash_usd"]
    for sym, pos in bk["positions"].items():
        v, c = val(sym, pos["qty"])
        if v is not None:
            pos["last_px"] = c
            pos["mv_usd"] = v
            nav += v
    if tg.get("rebalance") and "weights" in tg:
        W = tg["weights"]
        band = p.d["shadow"]["band_frac"] * nav
        syms = sorted(set(W) | set(bk["positions"]))
        orders = []
        for sym in syms:
            mt = meta.get(sym, {})
            d, c, src = px.last(sym)
            if c is None:
                warns.append("no se rebalancea %s: sin precio" % sym)
                continue
            unit = c * float(mt.get("multiplier", 1)) * fxu(mt.get("ccy", "USD"), px.mep)
            cur = bk["positions"].get(sym, {}).get("qty", 0.0) * unit
            tgt = float(W.get(sym, 0.0)) * nav
            if abs(tgt - cur) > band or (tgt == 0 and cur > 0):
                orders.append((tgt - cur, sym, unit, c, mt, src))
        for delta, sym, unit, c, mt, src in sorted(orders):  # ventas primero
            ac, ccy = mt.get("asset_class", "cedear"), mt.get("ccy", "USD")
            vn = mt.get("venue")
            sl = p.slip(ac, False, vn)
            fill = c * (1 + sl) if delta > 0 else c * (1 - sl)
            funit = unit * fill / c
            q = delta / funit
            gross = abs(q) * funit
            cost = gross * (p.comm(ac, vn) + p.conv(ccy, ac, vn))
            bk["cash_usd"] -= q * funit + cost
            bk["costs_usd"] += cost + abs(q) * abs(funit - unit)
            pos = bk["positions"].setdefault(sym, {"qty": 0.0})
            pos["qty"] += q
            pos["last_px"] = c
            if abs(pos["qty"] * unit) < 1:
                bk["positions"].pop(sym)
            trades.append({"date": str(nav_day), "sym": sym, "side": "BUY" if q > 0 else "SELL", "qty": rnd(q, 6), "px": rnd(fill, 6), "cost_usd": rnd(cost, 2), "source": src})
        bk["last_rebalance"] = str(nav_day)
        nav = bk["cash_usd"] + sum((val(s2, ps["qty"])[0] or 0) for s2, ps in bk["positions"].items())
    rec = {"date": str(nav_day), "nav": rnd(nav), "cum_pct": rnd((nav / init - 1) * 100, 3)}
    bk["nav_hist"] = [r for r in bk["nav_hist"] if r["date"] != rec["date"]] + [rec]
    bk["nav_usd"] = rnd(nav)
    bk["asof"] = str(asof)
    bk["engine_version"] = ENGINE_VERSION
    bk.setdefault("trades_recent", [])
    bk["trades_recent"] = (bk["trades_recent"] + trades)[-60:]
    if tg.get("rule"):
        bk["rule"] = tg["rule"]
    jdump({"engine_version": ENGINE_VERSION, "book": bk, "trades": trades, "warnings": warns}, a.out)


def cmd_replay(a):
    """Simula una idea sobre un path de cierres con las mismas reglas que el libro real."""
    p = Params(jload(a.params))
    idea = jload(a.idea)
    path = jload(a.path)
    mep = float(a.mep) if a.mep else None
    entry = idea.get("entry") or {}
    created = str(idea.get("decision_date") or idea.get("created_at") or path[0]["date"])[:10]
    hd = int(idea.get("horizon_days") or 30)
    o = {"idea_id": idea.get("id"), "instrument": idea["instrument"], "asset_class": idea["asset_class"],
         "ccy": idea.get("ccy", "USD"), "direction": idea.get("direction", "long"), "qty": float(idea.get("qty") or 1),
         "multiplier": idea.get("multiplier", 1), "type": entry.get("type", "MKT"), "price": entry.get("price"),
         "valid_from": created, "valid_until": entry.get("valid_until") or str(D(created) + dt.timedelta(days=5)),
         "stop": idea.get("stop"), "targets": idea.get("targets"), "atr": idea.get("atr"), "lot": idea.get("lot", 1),
         "horizon_until": idea.get("horizon_until") or str(D(created) + dt.timedelta(days=hd)),
         "strategy_tag": idea.get("strategy_tag"), "exit_policy": a.policy or idea.get("exit_policy"), "liquid": idea.get("liquid")}
    st = {"cash_usd": 1e12, "positions": [], "pending_orders": [o], "engine": {}}
    out = {"ledger": [], "idea_updates": [], "closed": [], "expired_orders": [], "warnings": [], "audit": []}
    px = Prices({"items": {idea["instrument"]: {"closes": path, "ccy": idea.get("ccy", "USD"), "source": "replay"}}, "mep": {"value": mep}})
    asof = D(path[-1]["date"])
    bk = Book(st, p, px, out)
    bk.run([], asof)
    res = {"engine_version": ENGINE_VERSION, "idea_id": idea.get("id"), "policy": p.policy_for(idea.get("strategy_tag"), o["exit_policy"]),
           "family": p.family(idea.get("strategy_tag"))}
    if out["closed"]:
        res.update(status="closed", **{k: v for k, v in out["closed"][0].items() if k not in ("pos_id", "instrument")})
    elif st["positions"]:
        pos = st["positions"][0]
        c = path[-1]["c"]
        s = sgn(pos["direction"])
        unreal = s * pos["qty"] * (float(c) - pos["entry_px"]) * pos["multiplier"] * fxu(pos["ccy"], mep)
        tot = pos["realized_usd"] + unreal
        res.update(status="open_at_end", mark_px=c, pnl_usd=rnd(tot, 4), r_multiple=rnd(tot / pos["risk_init_usd"], 3) if pos["risk_init_usd"] else None)
    else:
        res.update(status="not_filled")
    jdump(res, a.out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    def add(name, fn, *opts):
        sp = sub.add_parser(name)
        for o in opts:
            sp.add_argument("--" + o)
        sp.set_defaults(fn=fn)
        return sp
    add("step", cmd_step, "state", "prices", "events", "params", "asof", "out")
    add("size", cmd_size, "state", "idea", "params", "regime", "vetoes", "mep", "prices", "out")
    add("validate", cmd_validate, "idea", "params", "prices", "out")
    add("check", cmd_check, "state", "params", "regime", "out")
    add("cost", cmd_cost, "idea", "params", "out")
    add("indicators", cmd_indicators, "closes", "freq", "out")
    add("trend", cmd_trend, "hist", "params", "freq", "out")
    add("carry", cmd_carry, "inputs", "params", "out")
    add("shadow", cmd_shadow, "book", "prices", "targets", "params", "asof", "name", "out")
    add("replay", cmd_replay, "idea", "path", "params", "policy", "mep", "out")
    a = ap.parse_args()
    if getattr(a, "freq", None) is None and a.cmd in ("indicators", "trend"):
        a.freq = "daily"
    a.fn(a)


if __name__ == "__main__":
    main()
