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
  twins    compara una idea con entradas al azar del mismo instrumento (gemelos)
  score    puntúa en lote ideas e hipótesis: resultado, stop por toque y por cierre, otras políticas, gemelos (fechas al azar y misma fecha) y Brier de prob_t1

Cambios 1.5 (2026-12-13): el núcleo sistemático (sleeve systematic) no suma riesgo a stop ni concentración por emisor
(se controla por VaR/CVaR, margen y su tope); size del núcleo devuelve el delta contra lo que ya hay (banda de 2 puntos);
riesgo Argentina por instrumento y no por venue; filas provisional: true sólo marcan (sin fills, salidas ni vencimientos);
check usa el límite de ETF amplio; carry_v3 no exige exp_deval_monthly.
Cambios 1.6 (2026-12-15, aprobados por Gastón el 13-dic): órdenes de cripto válidas desde el día UTC siguiente a la
decisión (ENG_20261213_1); carry_v4 con las dos ramas, costo propio del CER y banda de indiferencia (AR_20261211_1);
NAV y retorno también sin el interés del cash, y 60/40 sin interés (BO_20261208_2); SPY desde la primera apertura
del libro (CIOW_20261212_1).
Cambios 1.7 (2026-12-15, aprobados por Gastón el 13-dic): comando regime con las definiciones fijas en params.regime_score
(MAC_20261210_1) y comando risk que reproduce el cálculo de Market Risk con los supuestos en params.risk (RSK_20261211_2).
Cambios 1.8 (2026-12-20): financiación de CFDs por instrumento medida en la cuenta (params.venues.<venue>.financing), cobrada también
hasta el día de la salida, y financing_cum_usd en el NAV (EXT_20261213_2, aprobada por Gastón el 13-dic); rangos de sleeves con CP-1
según el estado de las reglas que publica la capa de datos (BO_20261215_1); aviso cuando una barra provisoria cruza un stop, un target
o una orden, sin ejecutar nada (BO_20261218_1); error explícito si un CFD usa la clave en pesos de un CEDEAR (EQ_20261216_1).
Cambios 1.9 (2026-12-20, CIOW_20261219_1, decisión de Gastón): el núcleo sistemático también se opera con CEDEARs especie D
(asset_class cedear, ccy USD, sin apalancar): validate lo acepta y size lo limita por el cash disponible (neto de las compras
pendientes) en lugar del margen. El tope del núcleo (limits.max_systematic_notional) baja a 60% del NAV en params.
Cambios 1.10 (2026-12-23): la concentración por sector no cuenta el núcleo ni los ETF amplios, que tienen su tope de 35% (CIO_20261222_1);
regime informa la edad de cada dato (age_days, stale si supera 3 días, y una nota) sin cambiar el score (MAC_20261221_1); aviso de
órdenes MKT que una barra provisoria llenaría, con el nocional estimado (BO_20261221_1); el día del NAV es el último con barra de algo
en cartera, en órdenes o de SPY (cripto sólo si está en el libro) y el benchmark rehace el día cuando la barra oficial reemplaza a la
provisoria (CIO_20261221_1). params 1.3: CFD de acciones en Exness con 7,7% anual supuesto en los largos (EQ_20261216_2, Gastón, 21-dic).
Cambios 2.0 (2026-12-23, decisiones de Gastón): modo exploración: sleeve exploration con cupo propio (params.exploration) y registro de
hipótesis sin capital (status hypothesis, EXT_20261213_5); toda idea declara prob_t1 y stop_basis (CIOW_20261219_3); comandos twins (gemelos
al azar, CLAUDE_20261223_2) y score (puntúa ideas e hipótesis en lote); freno a rupturas alcistas de EE.UU. con volatilidad alta
(CLAUDE_20261223_1); financiación supuesta y ruteo de CFDs de acciones (EQ_20261216_2); SPY y 60/40 con dividendos (CIOW_20261219_2);
carry_v5 (AR_20261216_2).
Cambios 2.0.1 (2026-12-23): validate avisa cuando la condición de ruptura de un pilar une dos condiciones con "y" (EQ_20261223_1).
Cambios 2.1.0 (2026-12-27): cupo de exploración de 30 lugares con 8 reservados para Argentina (las de otros países, hasta 22) y topes
de 7,5% de riesgo y 90% de nocional en params 1.5 (CIO_20261225_3, aprobada por Gastón el 25-dic); el máximo de NAV sale sólo de NAV
oficiales y el re-marcado con la barra oficial reemplaza el del día (CIOW_20261226_3); el sector del tope de 35% se lleva a los 11
GICS (sector_gics o el nombre antes del paréntesis; CIO_20261225_2); risk avisa la ventana corta y el pro forma toma moneda, clase y
país de cada ítem o de su orden (RSK_20261225_1); validate avisa el corte de cupón de los hard-dollar y score lo marca (cruza_corte;
AR_20261225_1); regime suma UUP como control cruzado del dólar cuando DTWEXBGS está viejo, sin cambiar el score (MAC_20261223_1).
Cambios 2.2.0 (2026-12-28, decisiones de Gastón del 28-dic): mínimos de los satélites en 0 con el núcleo en 40% del NAV o más
(CIO_20261225_1); tope al neto comprado en acciones de EE.UU. dentro de la exploración, 40% en RISK-OFF y 60% en NEUTRAL
(CIOW_20261226_2); exploración e hipótesis entran con límite a la referencia ± 0,3 ATR por 2 ruedas y se anulan si al llenarse el stop
queda a menos de 1 ATR o el rr baja de 1,0: size devuelve la orden, step y score la aplican (EQ_20261225_1; ideas del charter 1.15 en
adelante); gemelos de la misma fecha en score (CIOW_20261226_1); prob_t1_fuente y Brier por fuente (CIOW_20261226_4); escenario 7 de
stress con el canje observado (RSK_20261225_2). Técnico: la cripto, el oro y las monedas no piden sector GICS (CIO_20261228_1).

Convenciones:
  qty en unidades del instrumento; valor = qty * px * multiplier (bonos y letras cotizan por 100 VN -> multiplier 0.01;
  opciones BYMA -> 100). ccy "ARS" se convierte a USD con el MEP; "USD" sin conversión.
  asset_class: stock_ar, cedear, bond, on, letra, option, cfd, fx_cfd, crypto. cfd/fx_cfd son derivados (sólo P&L en cash).
"""
import argparse, csv, json, math, os, copy, re
import datetime as dt

ENGINE_VERSION = "2.2.0"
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


GICS = ("Energy", "Materials", "Industrials", "Consumer Discretionary", "Consumer Staples", "Health Care", "Financials",
        "Information Technology", "Communication Services", "Utilities", "Real Estate")
_GICS_ALIAS = {"energy": 0, "energía": 0, "energia": 0, "materials": 1, "materiales": 1, "basic materials": 1, "industrials": 2, "industriales": 2,
               "industria": 2, "consumer discretionary": 3, "consumo discrecional": 3, "consumer cyclical": 3, "consumer staples": 4,
               "consumo básico": 4, "consumo basico": 4, "consumo masivo": 4, "consumer defensive": 4, "health care": 5, "healthcare": 5,
               "salud": 5, "financials": 6, "financial services": 6, "finanzas": 6, "financiero": 6, "financieras": 6, "bancos": 6,
               "information technology": 7, "technology": 7, "tecnología": 7, "tecnologia": 7, "communication services": 8,
               "comunicaciones": 8, "telecomunicaciones": 8, "servicios de comunicación": 8, "utilities": 9, "servicios públicos": 9,
               "servicios publicos": 9, "real estate": 10, "inmobiliario": 10, "bienes raíces": 10}


def sector_key(o):
    """Sector para el tope de 35% (charter sección 5; CIO_20261225_2): sector_gics si viene; si no, el texto libre de sector
    llevado a uno de los 11 sectores GICS por su nombre antes del paréntesis ("Healthcare (biotecnología)" -> Health Care).
    Lo que no se reconoce queda con su texto (p. ej. soberanos)."""
    if o.get("sector_gics"):
        return o["sector_gics"]
    s = o.get("sector")
    if not s:
        return "s/d"
    k = str(s).split("(")[0].strip().lower()
    return GICS[_GICS_ALIAS[k]] if k in _GICS_ALIAS else s


# ---------------- utilidades ----------------
def feriados_nyse(y):
    """Días hábiles sin rueda en NYSE por regla (Año Nuevo, MLK, Presidentes, Viernes Santo, Memorial, Juneteenth, 4 de julio, Trabajo,
    Acción de Gracias y Navidad; si caen sábado pasan al viernes, salvo Año Nuevo, y si caen domingo al lunes). No incluye cierres extraordinarios."""
    def nth(m, wd, n):
        d = dt.date(y, m, 1)
        return d + dt.timedelta(days=(wd - d.weekday()) % 7 + 7 * (n - 1))
    a, b, c = y % 19, y // 100, y % 100  # Pascua (cómputo gregoriano)
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    k = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * k) // 451
    pascua = dt.date(y, (h + k - 7 * m + 114) // 31, (h + k - 7 * m + 114) % 31 + 1)
    mem = dt.date(y, 5, 31)
    out = {nth(1, 0, 3), nth(2, 0, 3), pascua - dt.timedelta(days=2), mem - dt.timedelta(days=mem.weekday()), nth(9, 0, 1), nth(11, 3, 4)}
    for mm, dd in ((1, 1), (6, 19), (7, 4), (12, 25)):
        d = dt.date(y, mm, dd)
        if d.weekday() == 6:
            out.add(d + dt.timedelta(days=1))
        elif d.weekday() == 5:
            if mm != 1:
                out.add(d - dt.timedelta(days=1))
        else:
            out.add(d)
    return out


def ruedas_despues(d, n, cerrados=None):
    """La n-ésima rueda contando d si es hábil (lunes a viernes sin los días de cerrados; None = calendario de NYSE)."""
    k = 0
    while True:
        cer = feriados_nyse(d.year) if cerrados is None else cerrados
        if d.weekday() < 5 and d not in cer and str(d) not in cer:
            k += 1
            if k >= n:
                return d
        d += dt.timedelta(days=1)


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

    def financing_entry(self, venue, margin_class=None, instrument=None):
        """Financiación medida en la cuenta: la del instrumento; si no, la de su margin_class; si no, default. None si el venue no la trae."""
        fz = self.venue(venue).get("financing")
        if not fz:
            return None
        return next((fz[k] for k in (instrument, margin_class, "default") if k and isinstance(fz.get(k), dict)), {})

    def financing_rate(self, venue, direction, margin_class=None, instrument=None):
        """Tasa anual (base 360, como la usa el motor) de financiación overnight de un CFD: positiva = paga, negativa = cobra.
        Manda la medida en la cuenta (venues.<venue>.financing); sin ella, 0 si el venue es swap-free o la tasa de referencia ± margen."""
        e = self.financing_entry(venue, margin_class, instrument)
        if e is not None:
            r = float(e.get("largo_anual" if sgn(direction) > 0 else "corto_anual") or 0.0)
            return r * 360.0 / float(self.venue(venue)["financing"].get("base_dias", 360))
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
        self.mep_source = m.get("source") if isinstance(m, dict) else None
        self.dividends = d.get("dividends")  # dividendos de los índices de referencia (capa de datos)
        self.d_base = None
        self.rules = d.get("rules")  # estado de las reglas (capa de datos): lo usa CP-1 para los rangos de sleeves
        self.mep_by_date = d.get("mep_by_date", {})
        self.asof = d.get("asof")
        self.cortes = d.get("cortes") or {}  # cortes de cupón y amortización de los hard-dollar (capa de datos, hist/ar_cortes.json)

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
def round_trip_cost(p, ac, ccy, liquid=False, horizon_days=0, direction="long", venue=None, margin_class=None, instrument=None):
    days = horizon_days or 90
    rt = 2 * (p.comm(ac, venue, days) + p.slip(ac, liquid, venue)) + 2 * p.conv(ccy, ac, venue)
    if ac in DERIV and horizon_days:
        rt += max(0.0, p.financing_rate(venue, direction, margin_class, instrument)) * float(horizon_days) / 360.0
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
        for k_ in ("stop_basis", "stop_basis_sim", "prob_t1", "origen"):
            if o.get(k_) is not None:
                pos[k_] = o[k_]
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
        self.accrue_pos(pos, day)  # la financiación corre hasta el día de la salida, no hasta el último step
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
        if pos.get("stop_basis_sim") == "cierre":  # sólo replay (CIOW_20261219_3): el stop se mira al cierre; la ejecución del libro no cambia
            take_targets(only_gap=False)
            if q > EPS and pos.get("stop") is not None and ((s > 0 and c <= pos["stop"]) or (s < 0 and c >= pos["stop"])):
                exits.append((q, c * (1 - s * sl), stop_reason()))
                return exits
            gap_adv = touched_adv = lambda lvl: False
            stop = None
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
                if o.get("control_fill") and o.get("valid_sessions"):  # límite a la referencia + 0,3 ATR: si abre mejor entra en la apertura y paga el mismo slippage que a mercado
                    op *= 1 + s * slip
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
            if not o.get("valid_from"):  # sin fecha la orden no vencería nunca: rige desde el primer step que la ve
                o["valid_from"] = str(asof)
            if o.get("sleeve") == "exploration" and not o.get("action") and not o.get("control_fill"):
                self.completar_orden(o)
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
            """Primer día en que vale la orden. Cripto (sesión = día UTC): el día UTC siguiente a la decisión (decided_at), porque el
            CIO decide a mitad del día y el rango de ese día incluye horas anteriores a la orden (ENG_20261213_1). Sin decided_at, el
            siguiente a valid_from; con decided_at no se suma otro día a un valid_from que ya es el siguiente."""
            d0 = D(o.get("valid_from") or asof)
            ac = o.get("asset_class")
            if ac is None and o.get("action") == "close":
                pos = next((x for x in st["positions"] if x["pos_id"] == o.get("pos_id")), None)
                ac = pos.get("asset_class") if pos else None
            if ac != "crypto":
                return d0
            return max(d0, D(str(o["decided_at"])[:10]) + dt.timedelta(days=1)) if o.get("decided_at") else d0 + dt.timedelta(days=1)
        starts = [start_day(o) for o in st["pending_orders"]]

        def vence(o, i):
            """Último día en que vale la orden: la n-ésima rueda desde que rige (valid_sessions) o valid_until; None si todavía no se sabe.
            Cripto y papeles .US por calendario (si falta una barra la orden no se estira); el resto, por sus barras oficiales."""
            if o.get("valid_sessions"):
                if o.get("asset_class") == "crypto":
                    return starts[i] + dt.timedelta(days=int(o["valid_sessions"]) - 1)
                if str(o["instrument"]).endswith(".US"):
                    return ruedas_despues(starts[i], int(o["valid_sessions"]))
                pv = provs.get(o["instrument"], ())
                ds = [d for d, _ in sers.get(o["instrument"], ([], None))[0] if d >= starts[i] and d not in pv]
                n = int(o["valid_sessions"])
                return ds[n - 1] if len(ds) >= n else None
            return D(o["valid_until"]) if o.get("valid_until") else None
        venc = [vence(o, i) for i, o in enumerate(st["pending_orders"])]
        for day in days:
            for ev in sorted([e for e in events if D(e["date"]) == day], key=lambda e: e["type"]):
                self.apply_event(ev, applied)
            for i, o in enumerate(st["pending_orders"]):
                if i in filled:
                    continue
                ser, src = sers.get(o["instrument"], ([], None))
                c = dict(ser).get(day)
                if c is None or day < starts[i] or (venc[i] and day > venc[i]):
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
                mot = anula_fill(o, px) if px is not None else None
                if mot:  # la orden se habría llenado fuera de lo pre-registrado: se anula (EQ_20261225_1)
                    filled.add(i)
                    self.idea_update(o.get("idea_id"), status="expired", expired={"date": str(day), "reason": "anulada al llenarse: " + mot, "anulada": True, "px": rnd(px, 6)})
                    self.out["expired_orders"].append(o.get("idea_id") or o["instrument"])
                    self.out.setdefault("anuladas", []).append({"idea_id": o.get("idea_id"), "instrument": o["instrument"], "fecha": str(day), "px": rnd(px, 6), "motivo": mot})
                    self.out["warnings"].append("ORDEN ANULADA: %s del %s, %s" % (o["instrument"], day, mot))
                    continue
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
                        if o.get("stop_basis_sim") == "cierre":
                            hit = (s > 0 and c <= pos["stop"]) or (s < 0 and c >= pos["stop"])
                            xp = c * (1 - s * sl)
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
        keep, hasta = [], {}
        for i, o in enumerate(st["pending_orders"]):
            if i in filled:
                continue
            ser, _ = sers.get(o["instrument"], ([], None))
            vu = venc[i]
            if vu is None and o.get("valid_sessions") and asof > starts[i] + dt.timedelta(days=10):
                vu = starts[i]  # sin ruedas en 10 días: vence igual
            pv = provs.get(o["instrument"], set())
            last = next((d for d, _ in reversed(ser) if d not in pv), None) if ser else None  # última sesión oficial
            if vu and ((last and last >= vu) or asof > vu + dt.timedelta(days=3)):
                self.idea_update(o.get("idea_id"), status="expired", expired={"date": str(asof), "reason": "no se llenó en %s ruedas" % o["valid_sessions"] if o.get("valid_sessions") else "no se llenó antes de valid_until"})
                self.out["expired_orders"].append(o.get("idea_id") or o["instrument"])
                continue
            if not ser:
                self.out["warnings"].append("sin precio para orden pendiente %s" % o["instrument"])
            keep.append(o)
            hasta[id(o)] = venc[i]
        st["pending_orders"] = keep
        self.alertas_provisorias(keep, start_day, lambda o: hasta.get(id(o)))

    def completar_orden(self, o):
        """Una orden de exploración del charter 1.15 que llega sin la regla de entrada se completa acá: la regla no depende de quién la copió."""
        cfg = (self.p.d.get("exploration") or {}).get("entrada")
        if not cfg or _version(o.get("charter_version")) < _version(cfg["desde_charter"]):
            return
        typ = str(o.get("type", "MKT")).upper()
        r14 = orden_cp14(self.p, {**o, "entry": {"type": typ, "price": o.get("price") or o.get("ref_px"), "valid_until": o.get("valid_until")}}, D(o["valid_from"]))
        if r14:
            o.update(r14)
            self.out["warnings"].append("ORDEN COMPLETADA: %s llegó sin la regla de entrada del charter 1.15; queda %s %s con control al llenarse" % (o["instrument"], o["type"], o.get("price")))
        else:
            self.out["warnings"].append("orden de exploración %s sin ATR o sin precio de referencia: no se puede aplicar la regla de entrada del charter 1.15" % o["instrument"])

    def alertas_provisorias(self, ordenes, start_day, hasta):
        """Qué pasaría si la barra provisoria fuera la oficial: salidas de posiciones, llenado de límites y stops de entrada y, desde 1.10,
        órdenes MKT que se llenan esa rueda (BO_20261221_1). Sólo avisa:
        no cambia posiciones, órdenes, ledger ni NAV; el fill o la salida se registran con la barra oficial (charter secciones 7 y 10)."""
        st, al = self.st, []

        def provisorias(inst, obj):
            rows, k = self.px._rows(inst, obj)
            src = self.px.series(inst, obj)[1]
            for r in rows:
                if r.get("provisional") and r.get("c") is not None:
                    v = {x: (float(r[x]) * k if r.get(x) is not None else None) for x in ("o", "h", "l", "c")}
                    bar = {"o": v["o"] if v["o"] is not None else v["c"], "h": v["h"], "l": v["l"], "c": v["c"]} if v["h"] is not None and v["l"] is not None else None
                    yield D(r["date"]), v["c"], bar, src
        for pos in st["positions"]:
            if pos.get("closed"):
                continue
            for day, c, bar, src in provisorias(pos["instrument"], pos):
                if day <= D(pos["entry_date"]) or day <= D(pos.get("last_eval", "1900-01-01")):
                    continue
                stop0 = pos.get("stop")
                ex = self.eval_close(copy.deepcopy(pos), day, c, bar)  # sobre una copia: no toca la posición
                if not ex:
                    continue
                s, u = sgn(pos["direction"]), pos["multiplier"] * fxu(pos["ccy"], self.px.mep_for(day))
                motivo = "+".join(x[2] for x in ex)
                al.append({"tipo": "salida_posible_con_barra_provisoria", "pos_id": pos["pos_id"], "idea_id": pos.get("idea_id"), "instrument": pos["instrument"],
                           "fecha": str(day), "motivo": motivo, "nivel": stop0 if ex[-1][2] in ("stop", "breakeven") else None, "barra": bar or {"c": c}, "fuente": src,
                           "qty": rnd(sum(x[0] for x in ex), 6), "px_estimado": rnd(ex[-1][1], 6),
                           "pnl_salida_usd": rnd(sum(s * q * (px - pos["entry_px"]) * u for q, px, _ in ex)),
                           "efecto_nav_usd": rnd(sum(s * q * (px - c) * u for q, px, _ in ex))})
                self.out["warnings"].append("SALIDA POSIBLE con barra provisoria: %s del %s cruza %s (%s); salida estimada %.4f, %.2f USD contra la marca; se registra con la barra oficial"
                                            % (pos["instrument"], day, stop0 if al[-1]["nivel"] is not None else "el objetivo o el plazo", motivo, ex[-1][1], al[-1]["efecto_nav_usd"]))
                break
        for o in ordenes:
            typ = str(o.get("type", "MKT")).upper()
            if o.get("action") or typ not in ("LMT", "STOP", "MKT"):
                continue
            mkt = str(o.get("type", "MKT")).upper() not in ("LMT", "STOP")
            for day, c, bar, src in provisorias(o["instrument"], o):
                if day < start_day(o) or (hasta(o) and day > hasta(o)):
                    continue
                if typ == "MKT":
                    # la orden se llena a la apertura de esa rueda, pero se registra con la barra oficial (BO_20261221_1): sólo se estima
                    pxm = self.fill_price(o, c, None)
                    fx = fxu(o.get("ccy", "USD"), self.px.mep_for(day))
                    al.append({"tipo": "mkt_pendiente_barra_provisoria", "idea_id": o.get("idea_id"), "instrument": o["instrument"], "sleeve": o.get("sleeve"),
                               "fecha": str(day), "barra": bar or {"c": c}, "fuente": src, "qty": o.get("qty"), "px_estimado": rnd(pxm, 6),
                               "nocional_estimado_usd": rnd(float(o.get("qty") or 0) * pxm * float(o.get("multiplier", 1)) * fx),
                               "nota": "estimado con el cierre provisorio ± slippage; el fill real es a la apertura y se registra con la barra oficial"})
                    self.out["warnings"].append("ORDEN MKT PENDIENTE con barra provisoria: %s %s del %s se llena con la barra oficial (estimado %.4f)" % (o.get("qty"), o["instrument"], day, pxm))
                    break
                px = self.fill_price(o, c, bar)
                if px is None:
                    continue
                if mkt:
                    al.append({"tipo": "mkt_pendiente_barra_provisoria", "idea_id": o.get("idea_id"), "instrument": o["instrument"], "sleeve": o.get("sleeve"), "fecha": str(day),
                               "barra": {"c": c}, "fuente": src, "qty": o.get("qty"), "px_estimado": rnd(px, 6)})
                    self.out["audit"].append("orden a mercado de %s: se llena con la barra oficial del %s (precio estimado %.4f)" % (o["instrument"], day, px))
                    break
                mot = anula_fill(o, px)
                al.append({"tipo": "anulacion_posible_con_barra_provisoria" if mot else "fill_posible_con_barra_provisoria", "idea_id": o.get("idea_id"), "instrument": o["instrument"], "fecha": str(day), "nivel": o.get("price"),
                           "barra": bar or {"c": c}, "fuente": src, "qty": o.get("qty"), "px_estimado": rnd(px, 6), **({"motivo": mot} if mot else {})})
                self.out["warnings"].append("FILL POSIBLE con barra provisoria: %s del %s toca %s; se registra con la barra oficial" % (o["instrument"], day, o.get("price")))
                break
        self.out["alertas_provisorias"] = st["alertas_provisorias"] = al

    def accrue_pos(self, pos, upto):
        """Financiación de un CFD desde la última fecha cobrada hasta upto, sobre el nocional a la última marca."""
        if pos["asset_class"] not in DERIV:
            return
        days = (upto - D(pos.get("last_fin_date") or pos["entry_date"])).days
        if days <= 0:
            return
        notional = pos["qty"] * pos["last_px"] * pos["multiplier"] * fxu(pos["ccy"], self.px.mep)
        cost = notional * self.p.financing_rate(pos.get("venue"), pos["direction"], pos.get("margin_class"), pos["instrument"]) * days / 360.0
        self.st["cash_usd"] -= cost
        pos["financing_usd"] += cost
        pos["last_fin_date"] = str(upto)
        e = self.st["engine"]
        e["financing_cum_usd"] = float(e.get("financing_cum_usd") or 0.0) + cost

    def accrue(self, nav_day):
        for pos in self.st["positions"]:
            if not pos.get("closed"):
                self.accrue_pos(pos, nav_day)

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


def sleeve_ranges(reg, en_cash, nucleo_pct=0.0, umbral=None):
    """Rangos de sleeves del régimen; con las reglas de tendencia en cash (charter sección 4, CP-1) los mínimos de los satélites pasan a 0 y
    el máximo de cash a 100%. Con el núcleo en umbral (40% del NAV) o más, los mínimos de los satélites son 0 en todo régimen
    (CIO_20261225_1). Los máximos de los satélites y el mínimo de cash siguen siendo los del régimen."""
    r = {k: list(v) for k, v in reg["sleeves"].items()}
    if en_cash or (umbral is not None and (nucleo_pct or 0) >= umbral * 100 - EPS):
        for k in ("core", "tactical", "opportunistic"):
            r[k][0] = 0
    if en_cash:
        r["cash"][1] = 100
    return r


def rules_state(st, px, nav_day, out):
    """Estado de las reglas de CP-1 (lrs_v1 y trend_multi_v1): el que trae prices.json (rules, capa de datos); si falta, el del estado anterior."""
    ru = px.rules
    if ru and ru.get("en_cash") is not None:
        res = {"en_cash": bool(ru["en_cash"]), "asof": ru.get("asof"), "reglas": ru.get("cp1_reglas")}
        if ru.get("asof") and (nav_day - D(ru["asof"])).days > 5:
            out["warnings"].append("estado de las reglas del %s: más de 5 días" % ru["asof"])
        return res
    if st.get("rules_state"):
        out["audit"].append("prices.json sin estado de las reglas: se usa el del %s" % st["rules_state"].get("asof"))
        return st["rules_state"]
    out["audit"].append("sin estado de las reglas (rules en engine/prices_universe.json): rangos de sleeves del régimen, sin CP-1")
    return None


def book_nav_day(st, px, asof):
    """Día del NAV (motor 1.10, CIO_20261221_1): el último con barra (oficial o provisoria) de algo en cartera, en órdenes o del
    benchmark (SPY.US). Las fechas de cripto (días UTC, también sábados y domingos) cuentan sólo si el libro tiene cripto en cartera
    o en órdenes. Sin nada de eso, el último día con precio de prices.json, como hasta 1.9."""
    days = []
    for obj in [x for x in st.get("positions", []) if not x.get("closed")] + list(st.get("pending_orders", [])):
        if obj.get("instrument"):
            days += [d for d, _ in px.series(obj["instrument"], obj)[0]]
    for b in ("SPY.US", "SPY"):
        if b in px.items:
            days += [d for d, _ in px.series(b)[0]]
            break
    if not days:
        days = [d for i in px.items for d, _ in px.series(i)[0]]
    return min(max(days), asof) if days else asof


def dividendos_bench(b, px, d):
    """Factor de reinversión de los dividendos de SPY desde la base del benchmark (CIOW_20261219_2). px.dividends: {"SPY.US": [{ex, monto}]}."""
    ap = b.setdefault("div_aplicados", [])
    f = float(b.get("spy_div_factor") or 1.0)
    f6 = float(b.get("b6040_div_factor") or 1.0)
    ser = dict(px.series("SPY.US")[0])
    base = D(b["base_date"]) if b.get("base_date") else D(px.d_base) if px.d_base else None
    for v in (px.dividends or {}).get("SPY.US") or []:
        ex = D(v["ex"])
        if str(ex) in ap or ex > d or (base and ex <= base):
            continue
        c = ser.get(ex) or b.get("spy_last")
        y = float(v["monto"]) / c
        f, f6 = f * (1 + y), f6 * (1 + 0.6 * y)
        ap.append(str(ex))
    b["spy_div_factor"], b["b6040_div_factor"] = f, f6
    return f, f6


def mark_and_metrics(st, p, px, asof, out, nav_day=None):
    if nav_day is None:
        nav_day = book_nav_day(st, px, asof)
    reg = p.regime(st.get("regime"))
    expo = {"by_sleeve": {}, "by_issuer": {}, "by_sector": {}, "by_country": {}, "by_asset_class": {}, "by_ccy": {}, "by_venue": {}}
    mv_sum, gross, net, open_risk, crypto, opt_prem, margin = 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
    live, prov_used = [], []
    for pos in st["positions"]:
        if pos.get("closed"):
            continue
        d, c, src = px.last(pos["instrument"], pos)
        if c is not None and d in px.prov(pos["instrument"], pos):
            prov_used.append(pos["instrument"])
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
                         ("by_sector", None if (core or pos.get("broad_etf")) else sector_key(pos)), ("by_country", country),
                         ("by_asset_class", pos["asset_class"]), ("by_ccy", pos["ccy"]), ("by_venue", pos.get("venue") or "s/d")):
            if val is None:
                continue  # el núcleo queda fuera de la concentración por emisor / ETF amplio, y un ETF amplio no es un sector: lo limita su tope de 35% (charter sección 5)
            expo[key][val] = expo[key].get(val, 0.0) + notional
        live.append(pos)
    st["positions"] = live
    nav = st["cash_usd"] + mv_sum
    pct = lambda x: rnd(x / nav * 100, 2) if nav else None
    st["nav_usd"] = rnd(nav)
    st["cash_usd"] = round(st["cash_usd"], 6)
    # máximo de NAV sólo con NAV oficiales (CIOW_20261226_3): un NAV marcado con alguna barra provisoria no sube el máximo, y el
    # re-marcado del mismo día con la barra oficial reemplaza el valor de ese día. engine.peak_oficial = {prev, date, nav}:
    # prev es el máximo oficial antes de date. Los breakers y la mitad de riesgo de la exploración se miden contra este máximo.
    e_ = st.setdefault("engine", {})
    po = e_.get("peak_oficial")
    if not po:
        pk0 = st.get("peak_nav") or nav
        sd = (p.d.get("seeds") or {}).get("peak_nav_oficial") or {}
        if sd.get("reemplaza") is not None and abs(float(pk0) - float(sd["reemplaza"])) < 0.01:
            pk0 = float(sd["value"])
            out["audit"].append("peak_nav: %s salía de un NAV provisorio; máximo oficial %s (%s, seeds.peak_nav_oficial)" % (sd["reemplaza"], sd["value"], sd.get("date")))
        po = {"prev": float(pk0), "date": None, "nav": float(pk0)}
    if not prov_used:
        if po["date"] is None or nav_day > D(po["date"]):
            po = {"prev": max(po["prev"], po["nav"]), "date": str(nav_day), "nav": nav}
        elif nav_day == D(po["date"]):
            po["nav"] = nav
    e_["peak_oficial"] = {"prev": rnd(po["prev"], 4), "date": po["date"], "nav": rnd(po["nav"], 4)}
    st["peak_nav"] = rnd(max(po["prev"], po["nav"]))
    st["dd_pct"] = rnd(min(0.0, (nav / st["peak_nav"] - 1) * 100), 2)
    st["nav_provisorio"] = bool(prov_used)
    if prov_used:
        st["nav_provisorio_por"] = sorted(set(prov_used))
        out["warnings"].append("NAV con barra provisoria (%s): no sube el máximo de NAV; lo fija el re-marcado con la barra oficial" % ", ".join(sorted(set(prov_used))[:6]))
    else:
        st.pop("nav_provisorio_por", None)
    init = float(p.d.get("initial_capital", 10000))
    st["pnl_total_usd"] = rnd(nav - init)
    st["pnl_total_pct"] = rnd((nav / init - 1) * 100, 2)
    st["gross_pct"], st["net_pct"], st["open_risk_pct"] = pct(gross), pct(net), pct(open_risk)  # riesgo abierto: sólo satélites
    st["mep"] = px.mep
    st["exposures_pct"] = {k: {kk: pct(vv) for kk, vv in v.items()} for k, v in expo.items()}
    st["crypto_pct"], st["option_premium_pct"], st["margin_used_pct"] = pct(crypto), pct(opt_prem), pct(margin)
    ru = rules_state(st, px, nav_day, out)
    en_cash = bool(ru and ru["en_cash"])
    nuc, umb = pct(expo["by_sleeve"].get("systematic", 0.0)) or 0.0, p.d["limits"].get("satelites_min0_nucleo")
    rg = sleeve_ranges(reg, en_cash, nuc, umb)
    min0 = umb is not None and nuc >= umb * 100 - EPS
    sl = {k: {"pct": pct(expo["by_sleeve"].get(k, 0.0)), "range": rg[k]} for k in ("core", "tactical", "opportunistic")}
    sl["cash"] = {"pct": pct(max(0.0, st["cash_usd"])), "range": rg["cash"]}
    if ru:
        st["rules_state"] = ru
        st["sleeves_note"] = "Rangos %s%s (motor %s, reglas al %s)" % (st.get("regime") or "NEUTRAL", " con CP-1: lrs_v1 y trend_multi_v1 en cash, mínimos de satélites en 0 y cash hasta 100%" if en_cash
                                                                        else ": mínimos de satélites en 0 porque el núcleo tiene %.1f%% del NAV (40%% o más)" % nuc if min0
                                                                        else ": las reglas tienen posición, rigen los mínimos del régimen", ENGINE_VERSION, ru.get("asof"))
    if px.mep is not None and px.mep_source:
        st["mep_source"] = "%s (precios al %s)" % (px.mep_source, px.asof or asof)
    if expo["by_sleeve"].get("systematic"):
        sl["systematic"] = {"pct": pct(expo["by_sleeve"]["systematic"]), "range": [0, p.d["limits"].get("max_systematic_notional", 1.5) * 100], "nota": "nocional del núcleo por regla"}
    cfg_x = p.d.get("exploration") or {}
    xs = [x for x in live if x.get("sleeve") == "exploration"]
    if cfg_x:
        rx = sum(x.get("risk_to_stop_usd") or 0.0 for x in xs)
        sl["exploration"] = {"pct": pct(expo["by_sleeve"].get("exploration", 0.0)), "range": [0, cfg_x["max_notional"] * 100], "posiciones": len(xs), "max_posiciones": cfg_x["max_positions"],
                             "posiciones_ar": sum(1 for x in xs if country_of(x) == "AR"), "reserva_ar": cfg_x.get("reserva_ar", 0),
                             "riesgo_abierto_pct": pct(rx), "max_riesgo_pct": cfg_x["max_open_risk"] * 100, "nota": "cupo de exploración: ideas chicas para juntar evidencia"}
        tn = (cfg_x.get("max_neto_us") or {}).get(st.get("regime") or "NEUTRAL")
        npos, ntot = neto_us_exploracion(p, st, px.mep)
        sl["exploration"].update(neto_us_pct=pct(npos), neto_us_con_ordenes_pct=pct(ntot), max_neto_us_pct=tn * 100 if tn is not None else None)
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
            b.update(spy_base=c, spy_last=c, spy_last_date=str(d), b6040=1.0, b6040x=1.0, base_date=str(d))
        else:
            if "b6040x" not in b:  # estados anteriores a 1.6: 60/40 sin interés desde la semilla de params
                b["b6040x"] = float((p.d.get("seeds") or {}).get("b6040_ex_interest", b["b6040"]))
            if d > D(b["spy_last_date"]):
                b["prev"] = {k: b[k] for k in ("spy_last", "spy_last_date", "b6040", "b6040x")}
                r = c / b["spy_last"] - 1
                days_ = (d - D(b["spy_last_date"])).days
                b["b6040"] *= 1 + 0.6 * r + 0.4 * p.d["cash_rate_usd"] * days_ / 365.0
                b["b6040x"] *= 1 + 0.6 * r
                b["spy_last"], b["spy_last_date"] = c, str(d)
            elif d == D(b["spy_last_date"]) and abs(c - b["spy_last"]) > EPS:
                # el cierre del último día cambió (barra provisoria reemplazada por la oficial, CIO_20261221_1): se rehace ese día
                pv = b.get("prev")
                old = b["spy_last"]
                if pv:
                    r = c / pv["spy_last"] - 1
                    days_ = (d - D(pv["spy_last_date"])).days
                    b["b6040"] = pv["b6040"] * (1 + 0.6 * r + 0.4 * p.d["cash_rate_usd"] * days_ / 365.0)
                    b["b6040x"] = pv["b6040x"] * (1 + 0.6 * r)
                else:  # estado anterior a 1.10, sin el día previo guardado: se ajusta por la diferencia (error de segundo orden)
                    f = c / old - 1
                    b["b6040"] *= 1 + 0.6 * f
                    b["b6040x"] *= 1 + 0.6 * f
                b["spy_last"] = c
                out["audit"].append("benchmark: cierre de SPY del %s revisado de %s a %s (barra oficial)" % (d, old, c))
    fo = p.d.get("bench_first_open") or {}
    fdiv = fdiv6 = None
    if b.get("spy_last") and px.dividends is not None:
        b.setdefault("base_date", str((p.d.get("seeds") or {}).get("bench_base_date") or b["spy_last_date"]))
        fdiv, fdiv6 = dividendos_bench(b, px, D(b["spy_last_date"]))
    bench = {"spy_tr_cum_pct": rnd((b["spy_last"] / b["spy_base"] * fdiv - 1) * 100, 3) if fdiv else None,
             "b6040_tr_cum_pct": rnd((b["b6040"] * fdiv6 - 1) * 100, 3) if fdiv6 else None,
             "b6040_ex_interes_tr_cum_pct": rnd((b["b6040x"] * fdiv6 - 1) * 100, 3) if fdiv6 else None,
             "spy_close": b.get("spy_last"), "spy_cum_pct": rnd((b["spy_last"] / b["spy_base"] - 1) * 100, 3) if b.get("spy_base") else None,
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
    fcum = float(e.get("financing_cum_usd") or 0.0)
    st["financing_cum_usd"] = rnd(fcum)
    st["nav_ex_interes_usd"] = rnd(nav - icum)
    st["pnl_total_ex_interes_pct"] = rnd((nav - icum) / init * 100 - 100, 2)
    out["nav"] = {"date": str(nav_day), "nav_usd": rnd(nav), "cash_usd": rnd(st["cash_usd"]), "pnl_day_usd": rnd(pnl_day),
                  "pnl_day_pct": rnd(pnl_day / (nav - pnl_day) * 100, 3) if nav - pnl_day else None,
                  "pnl_cum_pct": st["pnl_total_pct"], "financing_cum_usd": rnd(fcum), "interest_cum_usd": rnd(icum), "nav_ex_interes_usd": rnd(nav - icum),
                  "pnl_cum_ex_interes_pct": st["pnl_total_ex_interes_pct"], "peak_nav": st["peak_nav"], "dd_pct": st["dd_pct"], "provisional": st["nav_provisorio"],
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
    nav_day = book_nav_day(st, px, asof)
    bk.accrue_cash(nav_day)
    bk.run(events, asof)
    bk.accrue(nav_day)
    mark_and_metrics(st, p, px, asof, out, nav_day)
    out["state"] = st
    jdump(out, a.out)


# ---------------- entrada de exploración e hipótesis (charter sección 7, EQ_20261225_1) ----------------
def orden_cp14(p, idea, desde=None):
    """Orden de entrada de una idea de exploración o de una hipótesis desde el charter 1.15. entry MKT = límite a la referencia (entry.price)
    + 0,3 ATR en compras y − 0,3 ATR en ventas, válida 2 ruedas; una entrada LMT o STOP propia conserva su precio y su plazo. En todas,
    control_fill: la orden se anula si al llenarse el stop queda a menos de 1 ATR o el rr a T1 baja de 1,0. None si la regla no aplica."""
    cfg = (p.d.get("exploration") or {}).get("entrada")
    if not cfg or not (idea.get("sleeve") == "exploration" or idea.get("status") in ("hypothesis", "scored")):
        return None
    if _version(idea.get("charter_version")) < _version(cfg["desde_charter"]):
        return None
    e = idea.get("entry") or {}
    typ, ref = str(e.get("type", "MKT")).upper(), e.get("price") or idea.get("ref_px")
    try:
        ref, atr = float(ref), float(idea.get("atr") or 0)
    except (TypeError, ValueError):
        return None
    if atr <= 0:
        return None
    o = {"control_fill": {"stop_min_atr": cfg["stop_min_atr"], "min_rr": cfg["min_rr"]}}
    if typ == "MKT":
        o.update(type="LMT", price=rnd(ref + sgn(idea.get("direction", "long")) * cfg["lmt_atr"] * atr, 6), ref_px=ref, valid_sessions=int(cfg["sesiones"]))
        if desde is not None:
            cripto, us = idea.get("asset_class") == "crypto", str(idea.get("instrument")).endswith(".US")
            o["valid_until"] = str(desde + dt.timedelta(days=int(cfg["sesiones"])) if cripto else ruedas_despues(desde, int(cfg["sesiones"]), None if us else ()))
            if not cripto and not us:
                o["valid_until_nota"] = "sin contar feriados locales: mandan las 2 ruedas"
    else:
        o.update(type=typ, price=e.get("price"), ref_px=ref, **({"valid_until": e["valid_until"]} if e.get("valid_until") else {}))
    return o


def nace_anulada(idea, orden):
    """Motivo si la orden ya se anularía llenándose en la referencia (sólo entraría si abre peor), o None."""
    return anula_fill({**idea, "control_fill": orden["control_fill"]}, float(orden["ref_px"] if orden["type"] == "LMT" and orden.get("valid_sessions") else orden.get("price") or orden["ref_px"]))


def anula_fill(o, px):
    """Motivo para anular una orden con control_fill al precio px, o None."""
    c = o.get("control_fill")
    if not c or o.get("stop") is None:
        return None
    s, stop, atr = sgn(o.get("direction", "long")), float(o["stop"]), float(o.get("atr") or 0)
    d = s * (px - stop)
    if d <= EPS:
        return "el precio de entrada %.4f ya pasó el stop %.4f" % (px, stop)
    if atr > 0 and d < float(c.get("stop_min_atr", 0)) * atr - 1e-6 * atr:
        return "el stop queda a %.2f ATR del precio de entrada %.4f (mínimo %s)" % (d / atr, px, c["stop_min_atr"])
    T = [float(t) for t in o.get("targets") or [] if t is not None]
    if T and d > EPS and s * (T[0] - px) / d < float(c.get("min_rr", 0)) - 1e-6:
        return "la relación ganancia/riesgo a T1 queda en %.2f al precio de entrada %.4f (mínimo %s)" % (s * (T[0] - px) / d, px, c["min_rr"])
    return None


# ---------------- validación de ideas (charter secciones 6, 8 y 9) ----------------
ASSET_CLASSES = {"stock_ar", "cedear", "bond", "on", "letra", "option", "cfd", "fx_cfd", "crypto"}
SLEEVES = {"core", "tactical", "opportunistic", "systematic", "exploration"}
REGLAS_20 = (1, 13)  # desde esta versión del charter toda idea declara prob_t1 y stop_basis


def _version(v):
    try:
        return tuple(int(x) for x in str(v).lstrip("v").split(".")[:2])
    except ValueError:
        return (0, 0)


def chequeos_20(p, idea, E, W, C):
    """Reglas del charter 1.13 comunes a ideas e hipótesis: probabilidad declarada, base del stop y freno a rupturas con volatilidad alta."""
    g = idea.get
    hip = g("status") == "hypothesis"
    exige = hip or _version(g("charter_version")) >= REGLAS_20
    pr = g("prob_t1")
    if pr is None:
        (E if exige else W).append("falta prob_t1 (probabilidad, entre 0 y 1, de tocar T1 antes que el stop dentro del horizonte)")
    else:
        try:
            if not 0 < float(pr) < 1:
                E.append("prob_t1 tiene que estar entre 0 y 1 (es %s)" % pr)
        except (TypeError, ValueError):
            E.append("prob_t1 tiene que ser un número")
    # de dónde sale prob_t1 (CIOW_20261226_4, charter 1.15): la revisión mide el acierto del juicio aparte de las tasas base
    fu, v15 = g("prob_t1_fuente"), _version(g("charter_version")) >= (1, 15)
    if fu is None:
        if v15:
            W.append("falta prob_t1_fuente: base_generador | base_propia | juicio | neutral (de dónde sale prob_t1; charter sección 6)")
    elif fu not in ("base_generador", "base_propia", "juicio", "neutral"):
        E.append("prob_t1_fuente tiene que ser base_generador, base_propia, juicio o neutral (es %s)" % fu)
    elif isinstance(pr, (int, float)):
        bg = (g("base_rate") or g("tasa_base") or {}).get("prob_t1") if isinstance(g("base_rate") or g("tasa_base") or {}, dict) else None
        try:
            e0, s0, t0 = float((g("entry") or {}).get("price") or g("ref_px")), float(g("stop")), float((g("targets") or [None])[0])
            neu = abs(e0 - s0) / (abs(e0 - s0) + abs(t0 - e0))
        except (TypeError, ValueError, ZeroDivisionError):
            neu = None
        if fu == "juicio" and bg is not None and abs(float(pr) - float(bg)) < 0.005:
            W.append("prob_t1 %.3f es la tasa base del generador: la fuente es base_generador, no juicio" % float(pr))
        elif fu == "juicio" and neu is not None and abs(float(pr) - neu) < 0.005:
            W.append("prob_t1 %.3f es la neutral que sale de los niveles: la fuente es neutral, no juicio" % float(pr))
        elif fu == "neutral" and neu is not None and abs(float(pr) - neu) > 0.02:
            W.append("prob_t1_fuente dice neutral y prob_t1 %.3f no es la neutral %.3f" % (float(pr), neu))
        elif fu == "base_generador" and not str(g("origen") or "").startswith("candidata:"):
            W.append("prob_t1_fuente dice base_generador y la idea no viene de una candidata: una tasa base de otro setup no vale; usá la neutral o tu juicio")
        elif fu == "base_propia" and not (isinstance(g("prob_t1_base"), dict) and g("prob_t1_base").get("n") and g("prob_t1_base").get("fuente")):
            W.append("base_propia sin prob_t1_base {n, fuente}")
    if v15 and (hip or g("sleeve") == "exploration") and not g("atr"):
        (W if hip else E).append("sin atr no se puede armar la orden límite a la referencia ± 0,3 ATR (charter sección 7)%s" % ("; la hipótesis se puntúa a mercado" if hip else ""))
    r14 = orden_cp14(p, idea)
    if r14:
        C["orden"] = r14
        na = nace_anulada(idea, r14)
        if na:
            W.append("la orden nace anulada: a la referencia %s; alejá el stop o cambiá los niveles (charter sección 7)" % na)
    sb = g("stop_basis")
    if sb not in ("toque", "cierre"):
        (E if exige else W).append("falta stop_basis: 'toque' o 'cierre' (cómo se invalida la tesis; el libro ejecuta por toque)")
    elif sb == "toque" and "cierre" in str(g("invalidation") or "").lower():
        W.append("la invalidación habla de un cierre y stop_basis dice 'toque': revisar cuál es")
    for pl in g("thesis_pillars") or []:
        ref = str(pl.get("refuta_si") or "") if isinstance(pl, dict) else ""
        cond = r"(?:[<>≤≥=]|\b(?:menor|mayor|menos|más|debajo|encima|cae|baja|sube|supera|negativ[oa])\b)[^;]*"
        if re.search(cond + r"\b(?:y|con|and)\b\s[^;]*" + cond, ref, re.I) and not re.search(r"\bo\b", ref, re.I):
            W.append("pilar %s: refuta_si une dos condiciones; con una sola que no se cumpla el pilar no se rompe nunca. Dejá una condición, unilas con 'o' o hacé dos pilares (charter sección 6)" % pl.get("id", "?"))
    tec = g("technical") if isinstance(g("technical"), dict) else {}
    ent = g("entry") or {}
    ruptura = g("strategy_tag") == "us_technical_breakout" and "retroceso" not in str(tec.get("setup") or g("setup") or "").lower()
    ruptura = ruptura or "ruptura" in str(tec.get("setup") or g("setup") or "").lower() or str(ent.get("type", "")).upper() == "STOP"
    us = str(g("instrument") or "").endswith(".US") or g("asset_class") == "cedear"
    if ruptura and us and sgn(g("direction", "long")) > 0:
        vp, lim = tec.get("atr_pctl_1y", g("atr_pctl_1y")), p.d.get("breakout_vol_pctl_max", 0.80)
        if vp is None:
            (W if hip or not exige else E).append("ruptura alcista en EE.UU. sin atr_pctl_1y (quotes/technicals.json)")
        elif float(vp) > lim:
            C["frenada_por_volatilidad"] = True
            (W if hip else E).append("ruptura alcista con volatilidad alta (percentil %.2f > %.2f): no se compra; registrala como hipótesis (charter sección 15)" % (float(vp), lim))


def aviso_corte(idea, cortes, W, C, mep=None):
    """Bonos hard-dollar (AR_20261225_1): cotizan sucios y el día del corte el precio cae por el cupón y la amortización.
    Avisa si el horizonte cruza un corte (primera rueda sin el pago) y lo deja en computed.cruza_corte. No cambia niveles ni el ok."""
    lst = (cortes or {}).get(idea.get("instrument")) or []
    if not lst:
        return
    ini = D(str(idea.get("decision_date") or idea.get("created_at") or dt.date.today())[:10])
    try:
        fin = D(idea["horizon_until"]) if idea.get("horizon_until") else ini + dt.timedelta(days=int(idea.get("horizon_days") or 0))
    except (TypeError, ValueError):
        return
    hits = [x for x in lst if ini < D(x["ex"]) <= fin]
    if not hits:
        return
    try:
        px = float((idea.get("entry") or {}).get("price") or idea.get("ref_px"))
    except (TypeError, ValueError):
        px = None
    k = float(mep) if (idea.get("ccy") == "ARS" and mep) else 1.0 if idea.get("ccy", "USD") == "USD" else None
    C["cruza_corte"] = []
    for h in hits:
        pago = float(h.get("cupon") or 0) + float(h.get("amort") or 0)
        pct = pago * k / px * 100 if (px and k) else None
        C["cruza_corte"].append({"ex": h["ex"], "pago": h.get("pago"), "cupon": h.get("cupon"), "amort": h.get("amort"), "caida_estimada_pct": rnd(pct, 2) if pct is not None else None})
        W.append("el horizonte cruza el corte del %s (primera rueda sin el pago del %s: cupón %s y amortización %s por 100 VN%s): ese día el precio cae por el pago, "
                 "no por el mercado; un stop o un T1 cerca de ese salto se tocan sin movimiento real" % (
                     h["ex"], h.get("pago"), h.get("cupon"), h.get("amort"), ", ≈ %.1f%% del precio" % pct if pct is not None else ""))


def validate_hipotesis(p, idea, prices=None):
    """Hipótesis sin capital (charter sección 6): pocos campos, pero con niveles que se puedan puntuar después sin discusión."""
    E, W, C = [], [], {}
    g = idea.get
    for f in ("id", "head", "instrument", "direction", "strategy_tag", "entry", "stop", "targets", "motivo"):
        if g(f) in (None, "", []):
            E.append("falta el campo %s" % f)
    if not (g("horizon_days") or g("horizon_until")):
        E.append("falta horizon_days u horizon_until")
    if g("strategy_tag") and g("strategy_tag") not in (p.d.get("exit_policy_by_tag") or {}):
        E.append("strategy_tag fuera de la lista del charter: %s" % g("strategy_tag"))
    chequeos_20(p, idea, E, W, C)
    try:
        px, stop, T = float((g("entry") or {}).get("price") or g("ref_px")), float(g("stop")), [float(x) for x in g("targets") or []]
    except (TypeError, ValueError):
        E.append("entrada, stop y targets tienen que ser números (entry.price o ref_px)")
        return {"ok": False, "errors": E, "warnings": W, "computed": C}
    s = sgn(g("direction", "long"))
    if not T or not (s * (px - stop) > 0 and s * (T[0] - px) > 0):
        E.append("niveles del lado equivocado (stop %s, entrada %s, T1 %s, %s)" % (stop, px, T[:1], "venta" if s < 0 else "compra"))
    else:
        C["rr"] = rnd(abs(T[0] - px) / abs(px - stop), 3)
        C["prob_t1_neutral"] = rnd(abs(px - stop) / (abs(px - stop) + abs(T[0] - px)), 3)  # la de un precio sin tendencia ni costos
        if g("prob_t1") is not None and abs(float(g("prob_t1")) - C["prob_t1_neutral"]) > 0.25:
            W.append("prob_t1 %.2f muy lejos de la neutral %.2f que da la distancia a los niveles: justificala" % (float(g("prob_t1")), C["prob_t1_neutral"]))
    if g("atr") and s * (px - stop) > 0 and s * (px - stop) / float(g("atr")) < 0.75:
        W.append("stop a menos de 0,75 ATR: dentro del ruido")
    if prices is not None:
        d, last, _ = prices.last(g("instrument"), idea)
        if not last:
            E.append("sin historia de %s en la capa de datos: la hipótesis no se podría puntuar" % g("instrument"))
        else:
            C.update(last_px=last, last_date=str(d), entry_vs_last_pct=rnd((px / last - 1) * 100, 2))
            if abs(px / last - 1) > 0.30:
                E.append("entrada %.4f a %.0f%% del último precio %.4f: probable error de unidades o especie" % (px, (px / last - 1) * 100, last))
        aviso_corte(idea, prices.cortes, W, C, prices.mep)
    if not g("data_refs"):
        W.append("faltan data_refs")
    return {"ok": not E, "errors": E, "warnings": W, "computed": C}


def validate_idea(p, idea, prices=None):
    """Errores (bloquean) y advertencias de una idea antes de registrarla o dimensionarla."""
    E, W, C = [], [], {}
    g = idea.get
    if g("status") == "hypothesis":
        return validate_hipotesis(p, idea, prices)
    if g("sleeve") == "systematic":
        return validate_systematic(p, idea, prices)
    XP = (p.d.get("exploration") or {}) if g("sleeve") == "exploration" else None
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
    min_rr, hurdle = (XP["min_rr"], XP["cost_hurdle_mult"]) if XP else (p.d["limits"]["min_rr"], p.d["cost_hurdle_mult"])
    if (sleeve in ("tactical", "opportunistic") or XP) and pol != "carry_hold" and rr < min_rr - 1e-6 and not (g("rr_justification") and not XP):
        E.append("rr %.2f < %s en %s sin rr_justification" % (rr, min_rr, sleeve))
    if g("rr") is not None and abs(float(g("rr")) - rr) > 0.15:
        W.append("rr declarado %s distinto del calculado %.2f" % (g("rr"), rr))
    hd = g("horizon_days") or 0
    rt = round_trip_cost(p, ac, g("ccy"), g("liquid"), hd, g("direction", "long"), venue, g("margin_class"), g("instrument"))
    move = abs(T[0] - px) / px
    C.update(rt_cost_pct=rnd(rt * 100, 3), move_to_t1_pct=rnd(move * 100, 3), hurdle_mult=rnd(move / rt, 2) if rt else None,
             exit_policy=pol, family=p.family(tag))
    if move < hurdle * rt and not g("hurdle_override_reason"):
        E.append("no pasa el hurdle de costos: movimiento a T1 %.2f%% < %sx costo %.2f%%" % (move * 100, hurdle, rt * 100))
    dias = hd or ((D(g("horizon_until")) - D(g("created_at") or dt.date.today())).days if g("horizon_until") else 0)
    if XP and dias > XP["max_horizon_days"]:
        E.append("exploración: horizonte de %s días, máximo %s (el cupo es para cerrar casos rápido)" % (dias, XP["max_horizon_days"]))
    if XP and s < 0 and ac not in DERIV:
        E.append("exploración: las ventas van sólo por CFD")
    tope = p.d.get("cfd_stock_max_days")
    if ac == "cfd" and g("margin_class") == "stock" and s > 0 and tope and dias > tope and not g("ruteo_justificacion"):
        E.append("CFD de acción a %s días: desde %s días conviene el CEDEAR en dólares (charter sección 8) o agregá ruteo_justificacion" % (dias, tope))
    chequeos_20(p, idea, E, W, C)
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
    con_sector = ac in ("cedear", "stock_ar") or (ac == "cfd" and (g("margin_class") or "stock") == "stock")  # cripto, metales, energía, monedas e índices no tienen sector GICS (CIO_20261228_1)
    if con_sector and g("sector") and not g("broad_etf") and not g("sector_gics") and sector_key(idea) not in GICS and country_of(idea) != "AR":
        W.append("sector '%s' no se reconoce como uno de los 11 GICS: agregá sector_gics para que sume en el tope de 35%% con los demás" % g("sector"))
    fe = p.financing_entry(venue, g("margin_class"), g("instrument")) if ac in DERIV else None
    if fe is not None and not fe.get("verificado"):
        W.append("financiación de %s en %s sin verificar en la cuenta: el costo supone %.2f%% anual" % (g("margin_class") or ac, venue, p.financing_rate(venue, g("direction", "long"), g("margin_class"), g("instrument")) * 100))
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
        if ac in DERIV and (prices.items.get(g("instrument")) or {}).get("ccy") == "ARS":
            E.append("el instrument %s es la serie en pesos de BYMA: un CFD sobre una acción o ETF de EE.UU. se nombra con la clave de la capa de datos, %s.US" % (g("instrument"), g("instrument")))
        elif last:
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
        aviso_corte(idea, prices.cortes, W, C, prices.mep)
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
    ac = g("asset_class")
    if ac not in DERIV and ac != "cedear":
        E.append("el núcleo sistemático se opera con CFDs (asset_class cfd) o CEDEARs (asset_class cedear)")
    if ac == "cedear" and g("ccy") != "USD":
        E.append("núcleo con CEDEARs: especie D (ccy USD, p. ej. SPYD y QQQD), no la clave en pesos")
    if ac == "cedear" and g("direction", "long") != "long":
        E.append("núcleo con CEDEARs: sólo compras (direction long)")
    vns = p.d.get("venues") or {}
    if g("venue") not in vns:
        E.append("venue desconocido: %s" % g("venue"))
    elif ac and ac not in (vns[g("venue")].get("serves") or [ac]):
        E.append("el venue %s no opera %s" % (g("venue"), ac))
    try:
        t = float(g("target_notional_pct"))
        if not 0 < t <= p.d["limits"].get("max_systematic_notional", 1.5) * 100 + EPS:
            E.append("target_notional_pct fuera de rango (0 a %s)" % (p.d["limits"].get("max_systematic_notional", 1.5) * 100))
    except (TypeError, ValueError):
        E.append("target_notional_pct tiene que ser un número")
    if ac in DERIV and not g("margin_class"):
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
def accion_us(o, no_accion=()):
    """True si la posición u orden es exposición a acciones de EE.UU. (papeles, ETF de acciones de EE.UU. e índices): cuenta en el tope
    neto de la exploración (CIOW_20261226_2). Quedan afuera cripto, Argentina, emergentes, oro, petróleo, bonos y dólar (no_accion)."""
    ac, k = o.get("asset_class"), str(o.get("instrument") or "")
    if ac in AR_CLASSES or ac in ("crypto", "fx_cfd", "option") or country_of(o) not in ("US", "GLOBAL"):
        return False
    t = k[:-3] if k.endswith(".US") else k[:-1] if (ac == "cedear" and k.endswith("D")) else k
    if t in no_accion:
        return False
    return ac == "cedear" or o.get("margin_class") in ("stock", "index_us") or (o.get("margin_class") is None and k.endswith(".US"))


def neto_us_exploracion(p, st, mep=None):
    """Nocional neto (compras menos ventas) en acciones de EE.UU. de las posiciones y órdenes de exploración, en USD."""
    cfg, tot = p.d.get("exploration") or {}, 0.0
    for x in st.get("positions", []):
        if not x.get("closed") and x.get("sleeve") == "exploration" and accion_us(x, cfg.get("no_accion_us") or ()):
            tot += sgn(x.get("direction")) * float(x.get("notional_usd") or 0)
    pos = tot
    for o in st.get("pending_orders", []):
        if o.get("sleeve") == "exploration" and not o.get("action") and accion_us(o, cfg.get("no_accion_us") or ()):
            try:
                tot += sgn(o.get("direction")) * float(o["qty"]) * float(o.get("ref_px") or o.get("price")) * float(o.get("multiplier", 1)) * fxu(o.get("ccy", "USD"), mep or st.get("mep"))
            except (TypeError, ValueError, KeyError):
                continue
    return pos, tot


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
    rt = round_trip_cost(p, ac, ccy, idea.get("liquid"), idea.get("horizon_days") or 0, idea.get("direction", "long"), venue, idea.get("margin_class"), idea["instrument"])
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
        if ac in DERIV:
            mr = p.margin_rate(venue, ac, idea.get("margin_class"))
            L_ = p.d["limits"]
            caps["margen"] = max(0.0, L_.get("max_margin", 0.30) * nav - (st.get("margin_used_pct") or 0) / 100.0 * nav) / (unit * mr) if mr else float("inf")
        else:
            # CEDEARs: se pagan con cash; las compras pendientes que no son derivados ya lo comprometieron
            pend_c = 0.0
            for o in st.get("pending_orders", []):
                if o.get("asset_class") not in DERIV and sgn(o.get("direction")) > 0 and not o.get("action"):
                    try:
                        o_n = float(o["qty"]) * float(o.get("price") or o.get("ref_px")) * float(o.get("multiplier", 1)) * fxu(o.get("ccy", "USD"), mep)
                    except (TypeError, ValueError, KeyError):
                        continue
                    pend_c += o_n * (1 + p.comm(o["asset_class"], o.get("venue")) + p.conv(o.get("ccy", "USD"), o["asset_class"], o.get("venue")))
            caps["cash_disponible"] = max(0.0, float(st.get("cash_usd", 0)) - pend_c) / (unit * (1 + p.comm(ac, venue) + p.conv(ccy, ac, venue)))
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
    XP = (p.d.get("exploration") or {}) if sleeve == "exploration" else None
    if XP:
        target_risk = XP["risk_per_idea"]
    br = st.get("breakers_active") or []
    if any("dd8" in b for b in br) and sleeve in ("opportunistic", "exploration"):
        target_risk *= 0.5
    gross_cap = reg["gross"] * (0.75 if any("dd12" in b for b in br) else 1.0)
    chk("breaker_sin_oportunisticas", sleeve, "no opportunistic ni exploration con dd12", not (sleeve in ("opportunistic", "exploration") and any(("dd12" in b) or ("dd18" in b) or ("dd20" in b) for b in br)))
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
        for key, val in (("by_issuer", None if o_core else (o.get("issuer") or o["instrument"])), ("by_sector", None if (o_core or o.get("broad_etf")) else sector_key(o)),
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
    if (idea.get("sector") or idea.get("sector_gics")) and not idea.get("broad_etf") and sleeve != "systematic":
        sk = sector_key(idea)
        prev_sec = ex.get("by_sector", {})
        if _version((st.get("engine") or {}).get("version")) < (2, 1):  # estados anteriores a 2.1: sector con texto libre, se agrupa acá
            prev_sec = {}
            for k_, v_ in (ex.get("by_sector") or {}).items():
                kk = sector_key({"sector": k_}) if k_ != "s/d" else k_
                prev_sec[kk] = prev_sec.get(kk, 0) + (v_ or 0)
        caps["sector"] = max(0.0, L["max_sector"] * nav - (prev_sec.get(sk, 0) or 0) / 100.0 * nav) / unit
    country = country_of(idea)
    if country == "AR":
        caps["riesgo_argentina"] = max(0.0, L["max_country_ar"] * nav - (ex.get("by_country", {}).get("AR", 0) or 0) / 100.0 * nav) / unit
    if ac == "crypto":
        caps["cripto"] = max(0.0, L["max_crypto"] * nav - (st.get("crypto_pct") or 0) / 100.0 * nav) / unit
    if ac == "option" and s > 0:
        caps["prima_opciones"] = max(0.0, L["max_option_premium"] * nav - (st.get("option_premium_pct") or 0) / 100.0 * nav) / unit
    caps["exposicion_bruta"] = max(0.0, gross_cap / 100.0 * nav - ((st.get("gross_pct") or 0) - sys_now) / 100.0 * nav) / unit
    sl_hi = XP["max_notional"] * 100 if XP else reg["sleeves"].get(sleeve, [0, 100])[1]
    if XP:
        vivas = [x for x in st.get("positions", []) if not x.get("closed") and x.get("sleeve") == "exploration"]
        pend = [o for o in st.get("pending_orders", []) if o.get("sleeve") == "exploration" and not o.get("action")]
        rx = sum(float(x.get("risk_to_stop_usd") or 0) for x in vivas)
        for o in pend:
            if o.get("stop") is not None:
                rx += float(o["qty"]) * abs(float(o.get("price") or o.get("ref_px")) - float(o["stop"])) * float(o.get("multiplier", 1)) * fxu(o.get("ccy", "USD"), mep)
        caps["peso_exploracion"] = XP["max_weight"] * nav / unit
        caps["riesgo_exploracion"] = max(0.0, XP["max_open_risk"] * nav - rx) / risk_unit
        chk("cupo_exploracion", len(vivas) + len(pend), "menos de %s abiertas o pendientes" % XP["max_positions"], len(vivas) + len(pend) < XP["max_positions"])
        res_ar = int(XP.get("reserva_ar") or 0)
        if res_ar and country != "AR":  # lugares reservados para Argentina (CIO_20261225_3): las de otros países usan hasta max - reserva
            no_ar = sum(1 for x in vivas + pend if country_of(x) != "AR")
            chk("cupo_exploracion_fuera_de_argentina", no_ar, "menos de %s fuera de Argentina (%s lugares reservados para Argentina)" % (XP["max_positions"] - res_ar, res_ar),
                no_ar < XP["max_positions"] - res_ar)
        mismos = [x.get("issuer") or x["instrument"] for x in vivas + pend]
        chk("exploracion_un_caso_por_emisor", issuer, "sin otra exploración del mismo emisor", issuer not in mismos)
        chk("exploracion_sin_crisis", reg_name, "en CRISIS sólo ventas o coberturas", reg_name != "CRISIS" or s < 0)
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
    orden = None
    if XP:
        tn = (XP.get("max_neto_us") or {}).get(reg_name)
        if tn is not None and accion_us(idea, XP.get("no_accion_us") or ()):
            # se rechaza y no se achica: todas las ideas del cupo llevan el mismo riesgo, y la que no entra se registra como hipótesis
            net0 = neto_us_exploracion(p, st, mep)[1] / nav * 100
            net1 = net0 + s * notional / nav * 100
            chk("exploracion_neto_acciones_us", rnd(net1, 2), "neto comprado en acciones de EE.UU. hasta %.0f%% del NAV en %s (hoy %.1f%%); si no entra, hipótesis" % (tn * 100, reg_name, net0),
                s < 0 or net1 <= tn * 100 + EPS)
        orden = orden_cp14(p, idea, D(a.asof) if getattr(a, "asof", None) else dt.date.today())
    move = abs(T[0] - px) / px if T else 0.0
    hurdle, min_rr = (XP["cost_hurdle_mult"], XP["min_rr"]) if XP else (p.d["cost_hurdle_mult"], L["min_rr"])
    chk("hurdle_costos", move, ">= %sx costo ida y vuelta (%.2f%%)" % (hurdle, rt * 100), move >= hurdle * rt)
    if stop is not None and T:
        rr = abs(T[0] - px) / abs(px - float(stop)) if abs(px - float(stop)) > EPS else 0
        need = sleeve in ("tactical", "opportunistic", "exploration") and policy != "carry_hold"
        chk("rr_minimo", rr, ">= %s" % min_rr, rr >= min_rr - 1e-6 or not need, hard=need)
    chk("stop_definido", stop, "obligatorio", stop is not None)
    chk("veto_risk", idea.get("id"), "sin veto", not any(v in vetoes for v in (idea.get("id"), idea["instrument"])))
    val = validate_idea(p, idea, Prices(jload(a.prices)) if getattr(a, "prices", None) else None)
    chk("validacion", len(val["errors"]), "0 errores: " + " | ".join(val["errors"])[:400] if val["errors"] else "0 errores", val["ok"])
    warns.extend(val["warnings"])
    if sleeve != "core" and risk_usd < 0.5 * target_risk * nav and qty >= lot:
        warns.append("tamaño menor al objetivo por el límite '%s'" % binding)
    chk("no_es_hipotesis", idea.get("status"), "una hipótesis no recibe capital", idea.get("status") != "hypothesis")
    ok = all(c["ok"] for c in checks if c["hard"])
    jdump({"engine_version": ENGINE_VERSION, "ok": ok, "qty": qty, "binding_constraint": binding,
           "notional_usd": rnd(notional), "risk_usd": rnd(risk_usd), "risk_pct": rnd(risk_usd / nav * 100, 3),
           "rt_cost_pct": rnd(rt * 100, 3), "exit_policy": policy, "family": p.family(tag), "regime": reg_name, **({"orden": orden} if orden else {}),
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
    x_ = (st.get("sleeves") or {}).get("exploration")
    if x_ and p.d.get("exploration"):
        row("exploracion_nocional_pct", x_.get("pct"), p.d["exploration"]["max_notional"] * 100)
        row("exploracion_riesgo_abierto_pct", x_.get("riesgo_abierto_pct"), p.d["exploration"]["max_open_risk"] * 100)
        row("exploracion_posiciones", x_.get("posiciones"), p.d["exploration"]["max_positions"])
        tn = (p.d["exploration"].get("max_neto_us") or {}).get(a.regime or st.get("regime") or "NEUTRAL")
        if tn is not None and st.get("nav_usd"):
            row("exploracion_neto_us_con_ordenes_pct", max(0.0, neto_us_exploracion(p, st)[1] / float(st["nav_usd"]) * 100), tn * 100)
        if p.d["exploration"].get("reserva_ar") and x_.get("posiciones_ar") is not None:
            row("exploracion_posiciones_fuera_de_argentina", (x_.get("posiciones") or 0) - x_["posiciones_ar"], p.d["exploration"]["max_positions"] - p.d["exploration"]["reserva_ar"])
    broad = {x.get("issuer") or x["instrument"] for x in st.get("positions", []) if x.get("broad_etf") and x.get("sleeve") != "systematic"}
    for k, v in (ex.get("by_issuer") or {}).items():
        row("emisor:" + k, v, (L["max_broad_etf"] if k in broad else L["max_issuer"]) * 100)
    sis = {}
    if _version((st.get("engine") or {}).get("version")) < (2, 0):  # estados anteriores a 2.0 traen el núcleo dentro de by_sector
        for x in st.get("positions", []):
            if x.get("sleeve") == "systematic" and st.get("nav_usd"):
                sis[x.get("sector") or "s/d"] = sis.get(x.get("sector") or "s/d", 0) + (x.get("notional_usd") or 0) / st["nav_usd"] * 100
    for k, v in (ex.get("by_sector") or {}).items():
        v = max(0.0, (v or 0) - sis.get(k, 0))
        if k != "s/d":
            row("sector:" + k, v, L["max_sector"] * 100)
    for k, rg in sleeve_ranges(reg, bool((st.get("rules_state") or {}).get("en_cash")), sysp, L.get("satelites_min0_nucleo")).items():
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
    mc, ins = idea.get("margin_class"), idea.get("instrument")
    rt = round_trip_cost(p, idea["asset_class"], idea.get("ccy", "USD"), idea.get("liquid"), hd, idea.get("direction", "long"), idea.get("venue"), mc, ins)
    move = abs(T[0] - px) / px if T else None
    need = p.d["cost_hurdle_mult"] * rt
    alts = []
    for vn, v in (p.d.get("venues") or {}).items():
        for ac2 in v.get("serves", []):
            ccy2 = "ARS" if (ac2 in ("letra", "stock_ar") or (idea.get("ccy") == "ARS" and ac2 not in DERIV and ac2 != "crypto")) else "USD"
            alts.append({"venue": vn, "asset_class": ac2, "rt_cost_pct": rnd(round_trip_cost(p, ac2, ccy2, idea.get("liquid"), hd, idea.get("direction", "long"), vn, mc, ins) * 100, 3)})
            fe = p.financing_entry(vn, mc, ins) if ac2 in DERIV else None
            if fe is not None and not fe.get("verificado"):
                alts[-1]["financiacion_sin_verificar"] = True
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
    v5 = str(i.get("rule_version") or "") == "carry_v5"  # carry_v4 con la tasa del bono CER medida con un precio estable (AR_20261216_2)
    v4 = v5 or str(i.get("rule_version") or "") == "carry_v4"
    if v5 and i.get("cer_real_source") not in ("mediana_3r", "punto_medio"):
        raise SystemExit("carry_v5 necesita cer_real_source: 'mediana_3r' o 'punto_medio' (de quotes/ar_curves.json)")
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
        if v5:
            rule = "carry_v5: carry_v4 con la tasa real del bono CER medida con %s, no con el último precio. %s" % ("la mediana de 3 ruedas" if i["cer_real_source"] == "mediana_3r" else "el punto medio entre compra y venta", rule)
        extra = {"cer_real_source": i.get("cer_real_source"), "spread_ref": rnd(spread, 5), "spread_market": rnd(spread_mkt, 5), "hurdle_monthly": rnd(hurdle, 5), "fx_ok": fx_ok,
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
    jdump({"engine_version": ENGINE_VERSION, "rule_version": "carry_v5" if v5 else "carry_v4" if v4 else "carry_v3" if v3 else "carry_v2", "rule": rule, **extra,
           "spread_monthly": rnd(spread, 5), "spread_usd_fija": rnd(spread_fija, 5), "spread_usd_cer": rnd(spread_cer, 5),
           "real_rate_monthly": rnd(real, 5), "real_ok": real_ok, "breakeven_infl_monthly": rnd(be, 5), "exp_infl_monthly": infl,
           "choice": choice, "rp_ok": rp_ok, "on": on, "weights": w, "cash_weight": 0.0 if on else 1.0, "meta": meta, "warnings": warn}, a.out)


# ---------------- régimen (charter sección 4; definiciones fijas en params.regime_score) ----------------
RANK = {"CRISIS": 0, "RISK-OFF": 1, "NEUTRAL": 2, "RISK-ON": 3}


def _csv_series(path, col="c", scale=1.0):
    """[(fecha, valor)] ordenada de un CSV de la capa de datos (col c para precios, v para FRED)."""
    out = []
    try:
        with open(path) as f:
            for r in csv.DictReader(f):
                v = r.get(col)
                if v not in (None, "", "."):
                    out.append((r["date"], float(v) * scale))
    except FileNotFoundError:
        return []
    return sorted(out)


def _on_or_before(ser, day):
    xs = [x for x in ser if x[0] <= day]
    return xs[-1] if xs else (None, None)


def _weekly(ser):
    out, last = [], None
    for d, v in ser:
        k = D(d).isocalendar()[:2]
        if out and k == last:
            out[-1] = (d, v)
        else:
            out.append((d, v))
        last = k
    return out


def regime_score(data, asof, cfg):
    """Score de régimen con datos de la capa de datos hasta asof. Cada componente informa su dato y su fecha."""
    comps, notes = [], []
    lb = cfg["lookback_days"]

    def trend(sym):
        ser = [x for x in _csv_series(os.path.join(data, "hist/us/%s.csv" % sym)) if x[0] <= asof]
        wk = _weekly(ser)
        if len(wk) < cfg["sma_long_weeks"]:
            return {"name": "tendencia_" + sym.lower(), "value": 0, "data": {"error": "historia corta"}}
        px = ser[-1][1]
        mid = sum(v for _, v in wk[-cfg["sma_mid_weeks"]:]) / cfg["sma_mid_weeks"]
        lng = sum(v for _, v in wk[-cfg["sma_long_weeks"]:]) / cfg["sma_long_weeks"]
        val = 1 if (px > lng and mid > lng) else -1 if (px < lng and mid < lng) else 0
        return {"name": "tendencia_" + sym.lower(), "value": val, "data": {"px": rnd(px, 2), "sma_mid": rnd(mid, 2), "sma_long": rnd(lng, 2), "date": ser[-1][0]},
                "umbral": "precio y media de %d semanas contra la de %d (%.2f)" % (cfg["sma_mid_weeks"], cfg["sma_long_weeks"], lng)}
    comps += [trend("SPY"), trend("EEM")]
    hy = [x for x in _csv_series(os.path.join(data, "hist/fred/BAMLH0A0HYM2.csv"), "v", 100.0) if x[0] <= asof]
    if hy:
        d0, h0 = hy[-1]
        _, hb = _on_or_before(hy, str(D(d0) - dt.timedelta(days=lb)))
        chg = h0 - hb if hb is not None else None
        val = -1 if (h0 > cfg["hy_off"] or (chg is not None and chg >= cfg["hy_chg_off"])) else 1 if (h0 < cfg["hy_on"] and (chg is None or chg <= cfg["hy_chg_on"])) else 0
        comps.append({"name": "credito", "value": val, "data": {"hy_oas_pb": rnd(h0, 1), "chg_pb": rnd(chg, 1) if chg is not None else None, "date": d0},
                      "umbral": "+1 si < %d pb y sube ≤ %d en %d días; −1 si > %d o sube ≥ %d" % (cfg["hy_on"], cfg["hy_chg_on"], lb, cfg["hy_off"], cfg["hy_chg_off"])})
    vx = [x for x in _csv_series(os.path.join(data, "hist/vix.csv")) if x[0] <= asof]
    vf = [x for x in _csv_series(os.path.join(data, "hist/fred/VIXCLS.csv"), "v") if x[0] <= asof]
    vlast = max([s_[-1] for s_ in (vx, vf) if s_], default=(None, None))
    if vlast[0]:
        v = vlast[1]
        comps.append({"name": "volatilidad", "value": 1 if v < cfg["vix_on"] else -1 if v > cfg["vix_off"] else 0,
                      "data": {"vix": rnd(v, 2), "date": vlast[0]}, "umbral": "+1 si < %s; −1 si > %s" % (cfg["vix_on"], cfg["vix_off"])})
    rr = [x for x in _csv_series(os.path.join(data, "hist/ust_real_curve.csv"), "10 YR") if x[0] <= asof] or \
        [x for x in _csv_series(os.path.join(data, "hist/fred/DFII10.csv"), "v") if x[0] <= asof]
    if rr:
        d0, r0 = rr[-1]
        _, rb = _on_or_before(rr, str(D(d0) - dt.timedelta(days=lb)))
        chg = (r0 - rb) * 100 if rb is not None else None
        comps.append({"name": "tasas", "value": -1 if (chg is not None and chg >= cfg["real_chg_off_bp"]) else 0,
                      "data": {"real10y": rnd(r0, 3), "chg_bp": rnd(chg, 1) if chg is not None else None, "date": d0},
                      "umbral": "−1 si la tasa real 10 años sube ≥ %d pb en %d días; %s" % (cfg["real_chg_off_bp"], lb, cfg["tasas_pendiente"])})
    usd = [x for x in _csv_series(os.path.join(data, "hist/fred/DTWEXBGS.csv"), "v") if x[0] <= asof]
    if usd:
        d0, u0 = usd[-1]
        _, ub = _on_or_before(usd, str(D(d0) - dt.timedelta(days=cfg["dollar_lookback_days"])))
        chg = (u0 / ub - 1) * 100 if ub else None
        comps.append({"name": "dolar", "value": 1 if (chg is not None and chg < 0) else -1 if (chg is not None and chg > cfg["usd_off_pct"]) else 0,
                      "data": {"usd_broad": rnd(u0, 3), "chg_pct": rnd(chg, 2) if chg is not None else None, "date": d0},
                      "umbral": "+1 si cae en %d días; −1 si sube > %s%%" % (cfg["dollar_lookback_days"], cfg["usd_off_pct"])})
    score = sum(c["value"] for c in comps)
    raw = "RISK-ON" if score >= cfg["on_score"] else "RISK-OFF" if score <= cfg["off_score"] else "NEUTRAL"
    cr = cfg["crisis"]
    spy = [x for x in _csv_series(os.path.join(data, "hist/us/SPY.csv")) if x[0] <= asof]
    win = spy[-cr["spy_dd_window"]:]
    spy_dd = (win[-1][1] / max(v for _, v in win) - 1) * 100 if win else None
    checks = {"vix": vlast[1] is not None and vlast[1] > cr["vix"], "hy": bool(hy) and hy[-1][1] > cr["hy"],
              "spy_caida": spy_dd is not None and spy_dd < -cr["spy_dd_pct"]}
    if any(checks.values()):
        raw = "CRISIS"
    stale_days = int(cfg.get("stale_days", 3))
    for c in comps:  # edad del dato (MAC_20261221_1): informa, no cambia valores, umbrales ni el score
        dd = (c.get("data") or {}).get("date")
        if dd:
            c["age_days"] = (D(asof) - D(dd)).days
            c["stale"] = c["age_days"] > stale_days
            if c["stale"]:
                notes.append("dato viejo en %s: %s (%d días, más de %d)" % (c["name"], dd, c["age_days"], stale_days))
    for c in comps:  # control cruzado del dólar con UUP (MAC_20261223_1): informa, no cambia el valor ni el score
        if c["name"] == "dolar" and c.get("stale"):
            uu = [x for x in _csv_series(os.path.join(data, "hist/us/UUP.csv")) if x[0] <= asof]
            if uu:
                d1, v1 = uu[-1]
                _, vb = _on_or_before(uu, str(D(d1) - dt.timedelta(days=cfg["dollar_lookback_days"])))
                if vb:
                    ch = (v1 / vb - 1) * 100
                    vu = 1 if ch < 0 else -1 if ch > cfg["usd_off_pct"] else 0
                    c["control_uup"] = {"chg_pct": rnd(ch, 2), "date": d1, "valor_con_los_mismos_umbrales": vu,
                                        "nota": "UUP.US (índice DXY, otra canasta que DTWEXBGS): sólo control; el score usa DTWEXBGS"}
                    if vu != c["value"]:
                        notes.append("dólar: DTWEXBGS del %s da %+d y UUP al %s daría %+d (%.2f%% en %d días); el score sigue con DTWEXBGS" % (
                            c["data"].get("date"), c["value"], d1, vu, ch, cfg["dollar_lookback_days"]))
    if len(comps) < 6:
        notes.append("faltan componentes: %s" % ", ".join(sorted({"tendencia_spy", "tendencia_eem", "credito", "volatilidad", "tasas", "dolar"} - {c["name"] for c in comps})))
    return {"score": score, "raw": raw, "components": comps,
            "crisis": {"checks": checks, "spy_caida_desde_max_pct": rnd(spy_dd, 2) if spy_dd is not None else None,
                       "umbral": "VIX > %s, HY > %s pb o SPY −%s%% desde su máximo de %d ruedas" % (cr["vix"], cr["hy"], cr["spy_dd_pct"], cr["spy_dd_window"])}, "notes": notes}


def regime_effective(raw, score, history):
    """Histéresis del charter (sección 4) con la lectura anterior: subir requiere dos lecturas seguidas que lo indiquen;
    bajar es inmediato si el score cae 2 o más o hay CRISIS; si cae 1 punto, también dos lecturas."""
    if not history:
        return raw, "sin historia: efectivo = crudo"
    prev = history[-1]
    prev_eff = prev.get("effective") or prev.get("regime")
    prev_raw = prev.get("raw") or prev.get("regime")
    prev_score = prev.get("score")
    if raw == "CRISIS":
        return raw, "CRISIS: inmediato"
    r, pe, pr = RANK[raw], RANK.get(prev_eff, 2), RANK.get(prev_raw, 2)
    if r > pe:
        if pr > pe:
            eff = min(r, pr)
            return [k for k, v in RANK.items() if v == eff][0], "sube: segunda lectura seguida por encima del efectivo anterior"
        return prev_eff, "sube sólo con dos lecturas seguidas: queda %s" % prev_eff
    if r < pe:
        if prev_score is not None and prev_score - score >= 2:
            return raw, "baja inmediata: el score cayó %s puntos" % (prev_score - score)
        if pr < pe:
            eff = max(r, pr)
            return [k for k, v in RANK.items() if v == eff][0], "baja: segunda lectura seguida por debajo del efectivo anterior"
        return prev_eff, "baja de 1 punto: necesita dos lecturas; queda %s" % prev_eff
    return raw, "sin cambio"


def cmd_regime(a):
    p = Params(jload(a.params))
    cfg = p.d["regime_score"]
    asof = str(a.asof or dt.date.today())
    # una relectura del mismo día (o una historia con fechas posteriores) no cuenta como lectura anterior
    hist = [h for h in (jload(a.history, []) or []) if str(h.get("date", ""))[:10] < asof]
    res = regime_score(a.data, asof, cfg)
    eff, why = regime_effective(res["raw"], res["score"], hist)
    jdump({"engine_version": ENGINE_VERSION, "asof": asof, **res, "effective": eff, "histeresis": why,
           "history_next": (hist + [{"date": asof, "score": res["score"], "raw": res["raw"], "effective": eff}])[-6:],
           "definiciones": {k: v for k, v in cfg.items()}}, a.out)


# ---------------- riesgo de mercado (RSK_20261211_2; supuestos en params.risk) ----------------
def _es_cripto(data, key):
    return os.path.exists(os.path.join(data, "hist/crypto/%s.csv" % key))


def _price_series(data, key, ccy=None):
    """Serie de cierres en USD de una clave del motor: .US -> hist/us, BTC/ETH/SOL -> hist/crypto, resto -> hist/ar
    (en pesos se convierte con hist/mep.csv)."""
    if key.endswith(".US"):
        ser = _csv_series(os.path.join(data, "hist/us/%s.csv" % key[:-3]))
    elif _es_cripto(data, key):
        ser = _csv_series(os.path.join(data, "hist/crypto/%s.csv" % key))
    else:
        ser = _csv_series(os.path.join(data, "hist/ar/%s.csv" % key))
        if ccy == "ARS":
            mep = dict(_csv_series(os.path.join(data, "hist/mep.csv"), "mep"))
            ser = [(d, v / mep[d]) for d, v in ser if mep.get(d)]
    return dict(ser)


def _returns(series_by_key, keys, window):
    common = sorted(set.intersection(*[set(series_by_key[k]) for k in keys])) if keys else []
    rets = {k: [series_by_key[k][common[i]] / series_by_key[k][common[i - 1]] - 1 for i in range(1, len(common))] for k in keys}
    return common[1:][-window:], {k: v[-window:] for k, v in rets.items()}


def _qlin(xs, p):
    s_ = sorted(xs)
    k = (len(s_) - 1) * p
    f = math.floor(k)
    c = min(f + 1, len(s_) - 1)
    return s_[f] + (s_[c] - s_[f]) * (k - f)


def _beta(y, x):
    my, mx = sum(y) / len(y), sum(x) / len(x)
    vx = sum((a - mx) ** 2 for a in x)
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / vx if vx else None


def risk_metrics(ws, sers, cfg):
    """Métricas de una cartera ws [(clave, peso)] con el calendario común de sus propias claves; betas con el calendario
    común de la cartera y cada factor."""
    keys = sorted({k for k, _ in ws})
    dates, rets = _returns(sers, keys, cfg["window"])
    pnl = [sum(w * rets[k][i] for k, w in ws) for i in range(len(dates))]
    n = len(pnl)
    if n < 30:
        return {"n_obs": n, "nota": "historia insuficiente"}
    lam = cfg["ewma_lambda"]
    sig = math.sqrt(sum(lam ** k * x * x for k, x in enumerate(reversed(pnl))) / sum(lam ** k for k in range(n)))
    q975 = _qlin(pnl, 1 - cfg["cvar_conf"])
    tail = [x for x in pnl if x <= q975]
    w60 = pnl[-cfg["param_window"]:]
    m60 = sum(w60) / len(w60)
    sd60 = math.sqrt(sum((x - m60) ** 2 for x in w60) / (len(w60) - 1))
    out = {"n_obs": n, "var95_hist_pct": rnd(-_qlin(pnl, 1 - cfg["var_conf"]) * 100, 3), "cvar975_hist_pct": rnd(-sum(tail) / len(tail) * 100, 3),
           "var95_param_ewma_pct": rnd(cfg["z95"] * sig * 100, 3), "var95_param_%dd_pct" % cfg["param_window"]: rnd(cfg["z95"] * sd60 * 100, 3),
           "vol_ann_pct": rnd(sig * math.sqrt(252) * 100, 2), "peor_dia_pct": rnd(min(pnl) * 100, 3), "desde": dates[0], "hasta": dates[-1]}
    # betas: calendario común de todas las series del cálculo (EE.UU., BYMA y cripto), como Market Risk
    d2, r2 = _returns(sers, sorted(sers), cfg["window"])
    p2 = [sum(w * r2[k][i] for k, w in ws) for i in range(len(d2))]
    for name, fk in cfg["factors"].items():
        out["beta_" + name] = rnd(_beta(p2, r2[fk]), 3) if fk in r2 and len(d2) > 30 else None
    return out


def cmd_risk(a):
    """VaR, CVaR, volatilidad, betas, stress, liquidez y calidad de stops del libro (y de carteras pro forma) con la historia
    de la capa de datos. Reproduce el método de Market Risk; no decide qué número manda para el límite."""
    p = Params(jload(a.params))
    cfg = p.d["risk"]
    st = jload(a.state)
    nav = float(st["nav_usd"])
    pro = jload(a.proforma, {}) or {}
    asof = str(a.asof or st.get("asof") or dt.date.today())
    warns = []
    expo = []  # (clave de serie, peso firmado, posición o None)
    for pos in st.get("positions", []):
        if pos.get("closed"):
            continue
        key = pos.get("proxy") or pos["instrument"]
        w = sgn(pos.get("direction")) * float(pos.get("notional_usd") or abs(pos.get("mv_usd") or 0)) / nav
        expo.append((key, w, pos))
    # pro forma (RSK_20261225_1): cada ítem puede traer asset_class, ccy y country; si no los trae, se toman de la orden pendiente
    # o la posición del estado con la misma clave. Con eso la serie en pesos se convierte con el MEP y el stress aplica el shock del país.
    ref = {}
    for o in st.get("pending_orders", []) + [x for x in st.get("positions", []) if not x.get("closed")]:
        ref.setdefault(o.get("proxy") or o.get("instrument"), o)
    pro_pos = {}
    for v in pro.values():
        for x in v:
            r0 = ref.get(x["key"]) or {}
            q = {f: x.get(f) if x.get(f) is not None else r0.get(f) for f in ("asset_class", "ccy", "country")}
            q["instrument"] = r0.get("instrument") or x["key"]
            if not (x.get("asset_class") or r0) and not str(x["key"]).endswith(".US") and not _es_cripto(a.data, x["key"]):
                warns.append("pro forma: %s sin asset_class, ccy ni country (ni orden o posición con esa clave): serie tal cual y sin shock de país" % x["key"])
            pro_pos[x["key"]] = {k: v_ for k, v_ in q.items() if v_ is not None}
    unders = {pos["instrument"][:-1] + ".US" for _, _, pos in expo if pos.get("asset_class") == "cedear" and str(pos["instrument"]).endswith("D")}
    keys = sorted({k for k, _, _ in expo} | set(cfg["factors"].values()) | {x["key"] for v in pro.values() for x in v} |
                  {"SPY.US", "QQQ.US", "GLD.US", "BTC"} | unders)
    ccy = {k: q.get("ccy") for k, q in pro_pos.items()}
    ccy.update({k: (pos.get("ccy") if pos else None) for k, _, pos in expo})
    sers = {k: {d: v for d, v in _price_series(a.data, k, ccy.get(k)).items() if d <= asof} for k in keys}
    miss = [k for k in keys if len(sers[k]) < 30]
    if miss:
        warns.append("sin historia suficiente: %s" % ", ".join(miss))
    keys = [k for k in keys if k not in miss]
    sers = {k: v for k, v in sers.items() if k in keys}
    spy_k = cfg["factors"]["spy"]

    _, r_all = _returns(sers, sorted(sers), cfg["window"])  # betas con el calendario común de todas las series

    def beta_spy(k):
        if k not in r_all or spy_k not in r_all:
            return None
        return _beta(r_all[k], r_all[spy_k]) if k != spy_k else 1.0
    res = {"engine_version": ENGINE_VERSION, "asof": asof, "nav_usd": nav, "metodo": cfg["metodo"], "warnings": warns}
    ws = [(k, w) for k, w, _ in expo if k in sers]
    res["libro"] = risk_metrics(ws, sers, cfg) if ws else {"n_obs": 0, "nota": "libro sin posiciones con historia: riesgo 0"}

    def ventana(m, ws_, nombre):  # historia común corta (RSK_20261225_1): avisa y dice qué claves la acortan
        n_ = m.get("n_obs") or 0
        if ws_ and n_ < 0.8 * cfg["window"]:
            lim = str(D(asof) - dt.timedelta(days=int(cfg["window"] * 1.45)))  # inicio aproximado de una ventana completa
            ini = {k: min(sers[k]) for k, _ in ws_ if sers.get(k)}
            culpa = sorted([k for k, d0 in ini.items() if d0 > lim], key=lambda k: (ini[k], k), reverse=True)
            warns.append("%s: %d observaciones comunes de %d pedidas (menos del 80%%); acortan la ventana: %s" % (nombre, n_, cfg["window"], ", ".join(culpa[:12]) or "s/d"))
            m["ventana_corta_por"] = culpa
    ventana(res["libro"], ws, "libro")
    res["pro_forma"] = {}
    for name, items in pro.items():
        ws2 = ws + [(x["key"], float(x["weight"])) for x in items if x["key"] in sers]
        res["pro_forma"][name] = risk_metrics(ws2, sers, cfg)
        ventana(res["pro_forma"][name], ws2, "pro forma '%s'" % name)
    # capacidad del núcleo: nocional compatible con el VaR del límite para la canasta SPY/QQQ 50/50
    core = [x for x in (cfg.get("nucleo") or []) if x in sers]
    if core:
        dates, rets = _returns(sers, core, cfg["window"])
        bk = [sum(rets[k][i] for k in core) / len(core) for i in range(len(dates))]
        sig = math.sqrt(sum(cfg["ewma_lambda"] ** k * x * x for k, x in enumerate(reversed(bk))) / sum(cfg["ewma_lambda"] ** k for k in range(len(bk))))
        res["capacidad_nucleo"] = {"sigma_d_pct": rnd(sig * 100, 4), "nocional_compatible_pct": rnd(p.d["limits"].get("max_var95", 0.035) / (cfg["z95"] * sig) * 100, 1)}

    def shock_of(key, pos, sc):
        ac = (pos or {}).get("asset_class")
        def val(k):
            v = sc.get(k)
            if v == "beta":
                b = beta_spy(k)
                return b * sc.get(cfg["factors"]["spy"], 0) if b is not None else None
            return v
        if key in sc:
            return val(key)
        if ac == "crypto" or _es_cripto(a.data, key):
            return val("BTC")
        if ac == "cedear" and str((pos or {}).get("instrument", "")).endswith("D"):
            und = pos["instrument"][:-1] + ".US"
            base = val(und) if und in sc else sc.get("us_stock") if "us_stock" in sc else (beta_spy(und) or 0) * sc.get(cfg["factors"]["spy"], 0) if und in sers else None
            return None if base is None else base + sc.get("canje_cedear_d", 0)
        if country_of(pos or {}) == "AR":
            return sc.get("ar_equity") if ac == "stock_ar" else val(cfg["factors"]["ar"])
        if key.endswith(".US"):
            return sc["us_stock"] if "us_stock" in sc else (beta_spy(key) or 0) * sc.get(cfg["factors"]["spy"], 0)
        return None
    res["stress"] = []
    for sc in cfg["stress"]:
        if sc["shocks"].get("canje_cedear_d") == "observado":  # canje CCL/MEP observado (RSK_20261225_2)
            f_l = os.path.join(a.data, "latest.json")
            cj = (((jload(f_l, {}) if os.path.exists(f_l) else {}) or {}).get("items") or {}).get("CANJE_PCT") or {}
            if cj.get("px") is None:
                warns.append("stress '%s': sin CANJE_PCT en latest.json; no se calcula" % sc["name"])
                continue
            c_ = float(cj["px"]) / 100.0
            sc = {**sc, "shocks": {**sc["shocks"], "canje_cedear_d": -c_ / (1 + c_) * 100}, "supuesto": "%s. Canje %.2f%% (%s)" % (sc.get("supuesto") or "", c_ * 100, cj.get("date") or "latest.json de la corrida")}
        rows = []
        for k, w, pos in expo:
            sh = shock_of(k, pos, sc["shocks"])
            if sh is None:
                warns.append("stress '%s': sin shock para %s (0)" % (sc["name"], k))
                sh = 0.0
            rows.append({"instrument": (pos or {}).get("instrument", k), "peso_pct": rnd(w * 100, 2), "shock_pct": rnd(sh, 2)})
        pf = {name: rnd(sum(float(x["weight"]) * (shock_of(x["key"], pro_pos.get(x["key"]), sc["shocks"]) or 0) for x in items) +
                        sum(r_["peso_pct"] * r_["shock_pct"] for r_ in rows) / 100, 3) for name, items in pro.items()}
        res["stress"].append({"scenario": sc["name"], "pnl_pct": rnd(sum(r_["peso_pct"] * r_["shock_pct"] for r_ in rows) / 100, 3),
                              "pro_forma_pnl_pct": pf, "posiciones": rows, "supuesto": sc.get("supuesto"), **({"informativo": True} if sc.get("informativo") else {})})
    res["liquidity"], res["stop_quality"] = [], []
    for k, w, pos in expo:
        if pos.get("asset_class") in DERIV:
            res["liquidity"].append({"instrument": pos["instrument"], "status": "ok", "nota": "CFD: liquidez del subyacente"})
        else:
            path = os.path.join(a.data, "hist/us/%s.csv" % k[:-3]) if k.endswith(".US") else os.path.join(a.data, "hist/crypto/%s.csv" % k) if _es_cripto(a.data, k) else os.path.join(a.data, "hist/ar/%s.csv" % k)
            vols = [v for _, v in _csv_series(path, "v")][-20:]
            adv = sorted(vols)[len(vols) // 2] if vols else None
            days = float(pos["qty"]) / (cfg["liquidity_frac"] * adv) if adv else None
            res["liquidity"].append({"instrument": pos["instrument"], "qty": pos["qty"], "adv20_mediana_un": adv, "dias_salida": rnd(days, 4) if days is not None else None,
                                     "status": "sin dato" if days is None else "ok" if days <= 1 else "warn"})
        if pos.get("stop") is not None and pos.get("atr"):
            dist = abs(float(pos.get("last_px") or pos["entry_px"]) - float(pos["stop"])) / float(pos["atr"])
            res["stop_quality"].append({"instrument": pos["instrument"], "dist_atr": rnd(dist, 2),
                                        "status": "ruido (< 1 ATR)" if dist < 1 else "cola (> 4 ATR)" if dist > 4 else "ok"})
    jdump(res, a.out)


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


def replay_core(p, idea, path, policy=None, mep=None, mep_by_date=None, stop_basis=None, sin_regla_entrada=False):
    """Simula una idea sobre un path de barras diarias con las mismas reglas que el libro. stop_basis 'cierre': el stop se mira al cierre.
    Exploración e hipótesis desde el charter 1.15 entran con la orden de orden_cp14; sin_regla_entrada la ignora (para medir la regla)."""
    entry = idea.get("entry") or {}
    created = str(idea.get("decision_date") or idea.get("created_at") or path[0]["date"])[:10]
    hd = int(idea.get("horizon_days") or 30)
    cd = idea.get("cio_decision") if isinstance(idea.get("cio_decision"), dict) else {}
    rige = max(created, str(cd.get("valid_from") or cd.get("ts") or created)[:10]) if cd.get("decision") == "approved" else created  # con orden del CIO, como en el libro
    o = {"idea_id": idea.get("id"), "instrument": idea["instrument"], "asset_class": idea.get("asset_class") or "cfd",
         "ccy": idea.get("ccy") or "USD", "direction": idea.get("direction", "long"), "qty": float(idea.get("qty") or 1),
         "multiplier": idea.get("multiplier") or 1, "type": entry.get("type", "MKT"), "price": entry.get("price"),
         "valid_from": rige, "decided_at": created, "valid_until": str(entry.get("valid_until") or D(rige) + dt.timedelta(days=5))[:10],
         "stop": idea.get("stop"), "targets": idea.get("targets"), "atr": idea.get("atr"), "lot": idea.get("lot") or 1,
         "horizon_until": idea.get("horizon_until") or str(D(created) + dt.timedelta(days=hd)),
         "strategy_tag": idea.get("strategy_tag"), "exit_policy": policy or idea.get("exit_policy"), "liquid": idea.get("liquid"),
         "venue": idea.get("venue"), "margin_class": idea.get("margin_class")}  # sin venue, los costos eran los genéricos y no los del libro
    if stop_basis == "cierre":
        o["stop_basis_sim"] = "cierre"
    r14 = None if sin_regla_entrada else orden_cp14(p, idea)
    if r14:
        o.update({k: v for k, v in r14.items() if k != "valid_until"})
    st = {"cash_usd": 1e12, "positions": [], "pending_orders": [o], "engine": {}}
    out = {"ledger": [], "idea_updates": [], "closed": [], "expired_orders": [], "warnings": [], "audit": []}
    px = Prices({"items": {idea["instrument"]: {"closes": path, "ccy": o["ccy"], "source": "replay"}}, "mep": {"value": mep}, "mep_by_date": mep_by_date or {}})
    asof = D(path[-1]["date"])
    bk = Book(st, p, px, out)
    bk.run([], asof)
    bk.accrue(asof)
    res = {"engine_version": ENGINE_VERSION, "idea_id": idea.get("id"), "policy": p.policy_for(idea.get("strategy_tag"), o["exit_policy"]),
           "family": p.family(idea.get("strategy_tag"))}
    if out["ledger"]:
        res["entry_date"] = str(out["ledger"][0]["date"])
    if out["closed"]:
        res.update(status="closed", **{k: v for k, v in out["closed"][0].items() if k not in ("pos_id", "instrument")})
    elif st["positions"]:
        pos = st["positions"][0]
        c = path[-1]["c"]
        s = sgn(pos["direction"])
        unreal = s * pos["qty"] * (float(c) - pos["entry_px"]) * pos["multiplier"] * fxu(pos["ccy"], px.mep_for(asof))
        tot = pos["realized_usd"] + unreal - pos["financing_usd"]
        res.update(status="open_at_end", mark_px=c, pnl_usd=rnd(tot, 4), r_multiple=rnd(tot / pos["risk_init_usd"], 3) if pos["risk_init_usd"] else None)
    elif out.get("anuladas"):
        res.update(status="annulled", motivo=out["anuladas"][0]["motivo"], fecha=out["anuladas"][0]["fecha"], px=out["anuladas"][0]["px"])
    else:
        res.update(status="not_filled", vencida=bool(out["expired_orders"]))
    return res


def cmd_replay(a):
    """Simula una idea sobre un path de cierres con las mismas reglas que el libro real."""
    jdump(replay_core(Params(jload(a.params)), jload(a.idea), jload(a.path), a.policy, float(a.mep) if a.mep else None, None, a.stop_basis), a.out)


# ---------------- gemelos al azar y puntaje en lote (CLAUDE_20261223_2, EXT_20261213_5, CIOW_20261219_3) ----------------
def _barras(data, key):
    """Barras diarias [{date, o, h, l, c}] de una clave de la capa de datos (.US, cripto o BYMA)."""
    sub = ("us", key[:-3]) if key.endswith(".US") else ("crypto", key) if _es_cripto(data, key) else ("ar", key)
    out = []
    try:
        with open(os.path.join(data, "hist", sub[0], sub[1] + ".csv")) as f:
            for r in csv.DictReader(f):
                try:
                    c = float(r["c"])
                except (TypeError, ValueError, KeyError):
                    continue
                v = lambda k: float(r[k]) if r.get(k) not in (None, "") else c
                out.append({"date": r["date"], "o": v("o"), "h": max(v("h"), v("o"), c), "l": min(v("l"), v("o"), c), "c": c})
    except FileNotFoundError:
        return []
    return sorted(out, key=lambda x: x["date"])


def _atr_sma(b):
    """ATR de Wilder de 14 ruedas y media de 200, alineados con las barras."""
    n, atr, sma = len(b), [None] * len(b), [None] * len(b)
    tr = [b[0]["h"] - b[0]["l"]] + [max(b[i]["h"], b[i - 1]["c"]) - min(b[i]["l"], b[i - 1]["c"]) for i in range(1, n)] if n else []
    run = 0.0
    for i in range(n):
        if i == 13:
            atr[i] = sum(tr[:14]) / 14
        elif i > 13:
            atr[i] = (atr[i - 1] * 13 + tr[i]) / 14
        run += b[i]["c"] - (b[i - 200]["c"] if i >= 200 else 0)
        if i >= 199:
            sma[i] = run / 200
    return atr, sma


def _dias(idea):
    c = D(str(idea.get("decision_date") or idea.get("created_at"))[:10])
    return (D(idea["horizon_until"]) - c).days if idea.get("horizon_until") else int(idea.get("horizon_days") or 30)


def twins_core(p, idea, b, r_idea, n=200, mbd=None, anios=5):
    """Gemelos: n entradas a mercado del mismo instrumento en fechas al azar de los 5 años previos al registro, del mismo lado de la SMA200,
    con stop y targets a la misma distancia en ATR y el mismo horizonte, salida y costos. La semilla sale del id: siempre da lo mismo."""
    import random
    f0 = str(idea.get("decision_date") or idea.get("created_at"))[:10]
    atr, sma = _atr_sma(b)
    k0 = max((i for i, x in enumerate(b) if x["date"] < f0), default=None)
    px = float((idea.get("entry") or {}).get("price") or idea.get("ref_px") or (b[k0]["c"] if k0 is not None else 0))
    a0 = float(idea.get("atr") or 0) or (atr[k0] if k0 is not None else None)
    if k0 is None or not a0 or idea.get("stop") is None:
        return {"n": 0, "nota": "sin historia, ATR o stop"}
    dias = _dias(idea)
    desde = str(D(f0) - dt.timedelta(days=365 * anios))
    tope = str(D(f0) - dt.timedelta(days=dias))  # el gemelo tiene que haber terminado antes del registro
    lado = None if sma[k0] is None else b[k0]["c"] > sma[k0]
    ok = [i for i in range(14, k0) if desde <= b[i]["date"] <= tope and atr[i] and (lado is None or (sma[i] is not None and (b[i]["c"] > sma[i]) == lado))]
    if len(ok) < 60:
        return {"n": 0, "nota": "historia insuficiente para gemelos (%d fechas)" % len(ok)}
    dist = lambda x: (float(x) - px) / a0
    ds, dT = dist(idea["stop"]), [dist(x) for x in idea.get("targets") or []]
    rg, rs = random.Random(str(idea.get("id"))), []
    for i in (rg.choice(ok) for _ in range(n)):
        c, A = b[i]["c"], atr[i]
        if c + ds * A <= 0:
            continue
        fin = str(D(b[i + 1]["date"]) + dt.timedelta(days=dias + 10))
        path = []
        for x in b[i + 1:]:
            path.append(x)
            if x["date"] > fin:
                break
        g = {**idea, "cio_decision": None, "entry": {"type": "MKT", "price": c, "valid_until": str(D(path[0]["date"]) + dt.timedelta(days=5))}, "decision_date": path[0]["date"] if idea.get("asset_class") != "crypto" else b[i]["date"],
             "horizon_until": str(D(path[0]["date"]) + dt.timedelta(days=dias)), "stop": c + ds * A, "targets": [c + z * A for z in dT], "atr": A, "qty": 1, "lot": 1e-9}
        r = replay_core(p, g, path, None, (mbd or {}).get(path[0]["date"]) or (1.0 if idea.get("ccy") == "ARS" else None), mbd)
        if r.get("r_multiple") is not None:
            rs.append(r["r_multiple"])
    if len(rs) < 30:
        return {"n": len(rs), "nota": "pocos gemelos válidos"}
    out = {"n": len(rs), "r_medio": rnd(sum(rs) / len(rs), 3), "desde": desde, "hasta": tope, "lado_sma200": None if lado is None else "arriba" if lado else "abajo"}
    if r_idea is not None:
        out.update(percentil=rnd((sum(1 for x in rs if x < r_idea) + 0.5 * sum(1 for x in rs if x == r_idea)) / len(rs) * 100, 1), exceso_r=rnd(r_idea - sum(rs) / len(rs), 3))
    return out


def toco_t1(idea, path, entrada):
    """1 si tocó T1 antes que el stop inicial dentro del horizonte (mismo día: cuenta el stop), 0 si no, None si todavía no se sabe."""
    s, stop, t1 = sgn(idea.get("direction", "long")), float(idea["stop"]), float(idea["targets"][0])
    fin = D(idea.get("horizon_until") or D(entrada) + dt.timedelta(days=int(idea.get("horizon_days") or 30)))
    for x in path:
        if x["date"] < entrada:
            continue
        if (s > 0 and x["l"] <= stop) or (s < 0 and x["h"] >= stop):
            return 0
        if (s > 0 and x["h"] >= t1) or (s < 0 and x["l"] <= t1):
            return 1
        if D(x["date"]) >= fin:
            return 0
    return None


def _cortes(data, cache):
    if "__cortes__" not in cache:
        f = os.path.join(data, "hist/ar_cortes.json")
        cache["__cortes__"] = ((jload(f, {}) or {}).get("items") or {}) if os.path.exists(f) else {}
    return cache["__cortes__"]


def score_idea(p, idea, data, asof, n=200, cache=None, mbd=None):
    cache = cache if cache is not None else {}
    out = _score_idea(p, idea, data, asof, n, cache, mbd)
    lst = _cortes(data, cache).get(idea.get("instrument")) or []
    if lst:  # AR_20261225_1: marca las que cruzan un corte de cupón; no cambia el R (la revisión decide si las separa)
        f0 = str(idea.get("decision_date") or idea.get("created_at"))[:10]
        fin = out.get("salida") or (idea.get("horizon_until") or str(D(f0) + dt.timedelta(days=int(idea.get("horizon_days") or 30))))[:10]
        hits = [x["ex"] for x in lst if f0 < x["ex"] <= min(fin, asof)]
        if hits:
            out["cruza_corte"] = hits
    return out


def _mercados(data, cache):
    """{clave: us | us_corta | etf | ar | hd | cripto} de hist/mercados.json (capa de datos, universo del generador de candidatas)."""
    if "__mercados__" not in cache:
        f = os.path.join(data, "hist/mercados.json")
        cache["__mercados__"] = ((jload(f, {}) or {}).get("items") or {}) if os.path.exists(f) else {}
    return cache["__mercados__"]


def _lado(b, k0):
    """True si el cierre está sobre su media de 200 ruedas (de 100 si todavía no las tiene, como el generador), None sin historia."""
    n = 200 if k0 + 1 >= 200 else 100
    return None if k0 + 1 < n else b[k0]["c"] > sum(x["c"] for x in b[k0 + 1 - n:k0 + 1]) / n


def twins_fecha(p, idea, data, asof, b, r_idea, n=200, cache=None, mbd=None):
    """Gemelos de la misma fecha (CIOW_20261226_1): la misma entrada, el mismo día, en los otros instrumentos del mismo mercado y del mismo lado
    de su media de 200, con los niveles a la misma distancia en ATR y el mismo horizonte, salida, costos y regla de entrada. Mide la elección del
    papel sin el movimiento del mercado. Los que no terminaron valen a la última barra (abiertos): con completo = false se vuelve a puntuar."""
    import random
    cache = cache if cache is not None else {}
    mk = _mercados(data, cache)
    key = str(idea.get("proxy") or idea["instrument"])
    base = key[:-1] + ".US" if key.endswith("D") and key[:-1] + ".US" in mk else key  # MSFTD se compara con las acciones de EE.UU., sin MSFT
    m = mk.get(base)
    if not m:
        return {"n": 0, "nota": "sin hist/mercados.json" if not mk else "%s no está en un mercado del generador" % key}
    f0 = str(idea.get("decision_date") or idea.get("created_at"))[:10]
    atr, _ = _atr_sma(b)
    k0 = max((i for i, x in enumerate(b) if x["date"] < f0), default=None)
    px = float((idea.get("entry") or {}).get("price") or idea.get("ref_px") or (b[k0]["c"] if k0 is not None else 0))
    a0 = float(idea.get("atr") or 0) or (atr[k0] if k0 is not None else None)
    if k0 is None or not a0 or not px or idea.get("stop") is None:
        return {"n": 0, "mercado": m, "nota": "sin historia, ATR o stop"}
    m = "us" if m == "us_corta" else m  # us_corta son las acciones de EE.UU. que se sumaron el 23-dic: el mismo mercado
    lado, dias = _lado(b, k0), _dias(idea)
    ds, dT = (float(idea["stop"]) - px) / a0, [(float(x) - px) / a0 for x in idea.get("targets") or []]
    otros = sorted(k for k, v in mk.items() if ("us" if v == "us_corta" else v) == m and k not in (key, base) and k.replace(".US", "") != str(idea.get("issuer") or ""))
    rg = random.Random("fecha:" + str(idea.get("id")))
    if len(otros) > n:
        otros = rg.sample(otros, n)
    rs, abiertos, sin_entrar = [], 0, 0
    for k in otros:
        if ("b", k) not in cache:
            bb = _barras(data, k)
            cache[("b", k)] = (bb, _atr_sma(bb)[0])
        bb, aa = cache[("b", k)]
        i = max((j for j, x in enumerate(bb) if x["date"] < f0), default=None)
        if i is None or i < 14 or not aa[i] or (D(f0) - D(bb[i]["date"])).days > 7:
            continue
        if lado is not None and _lado(bb, i) != lado:
            continue
        path = [x for x in bb[i + 1:] if x["date"] <= asof]
        c, A = bb[i]["c"], aa[i]
        if not path or c + ds * A <= 0:
            continue
        g = {**idea, "instrument": k, "proxy": None, "entry": {"type": "MKT", "price": c, "valid_until": str(D(f0) + dt.timedelta(days=5))}, "decision_date": f0,
             "horizon_until": str(D(f0) + dt.timedelta(days=dias)), "stop": c + ds * A, "targets": [c + z * A for z in dT], "atr": A, "qty": 1, "lot": 1e-9, "multiplier": 1}
        r = replay_core(p, g, path, None, (mbd or {}).get(path[0]["date"]) or (1.0 if idea.get("ccy") == "ARS" else None), mbd)
        if r.get("r_multiple") is None:
            sin_entrar += 1
            continue
        rs.append(r["r_multiple"])
        abiertos += r["status"] == "open_at_end"
    base = {"n": len(rs), "mercado": m, "lado_sma": None if lado is None else "arriba" if lado else "abajo", "abiertos": abiertos, "sin_entrar": sin_entrar, "completo": bool(rs) and abiertos == 0}
    if len(rs) < 10:
        return {**base, "nota": "pocos gemelos de la misma fecha"}
    out = {**base, "r_medio": rnd(sum(rs) / len(rs), 3)}
    if r_idea is not None:
        out.update(percentil=rnd((sum(1 for x in rs if x < r_idea) + 0.5 * sum(1 for x in rs if x == r_idea)) / len(rs) * 100, 1), exceso_r=rnd(r_idea - sum(rs) / len(rs), 3))
    return out


def _score_idea(p, idea, data, asof, n=200, cache=None, mbd=None):
    key = idea.get("proxy") or idea["instrument"]
    cache = cache if cache is not None else {}
    if key not in cache:
        k = float(idea.get("proxy_ratio") or 1) if idea.get("proxy") else 1.0
        cache[key] = [{**x, **{z: x[z] * k for z in "ohlc"}} for x in _barras(data, key)]
    b = [x for x in cache[key] if x["date"] <= asof]
    f0 = str(idea.get("decision_date") or idea.get("created_at"))[:10]
    res = {"idea_id": idea.get("id"), "head": idea.get("head"), "strategy_tag": idea.get("strategy_tag"), "clase": "hipotesis" if idea.get("status") == "hypothesis" else "idea",
           "status_idea": idea.get("status"), "sleeve": idea.get("sleeve"), "origen": idea.get("origen"), "stop_basis": idea.get("stop_basis"), "prob_t1": idea.get("prob_t1"), "prob_t1_fuente": idea.get("prob_t1_fuente"), "asof": asof, "engine_version": ENGINE_VERSION}
    path = [x for x in b if x["date"] >= f0]
    if len(b) < 30 or not path:
        return {**res, "estado": "sin_datos" if len(b) < 30 else "pendiente"}
    idea = {**idea, "qty": 1, "lot": 1e-9, "asset_class": idea.get("asset_class") or "cfd", "venue": idea.get("venue") or "Exness", "margin_class": idea.get("margin_class") or "stock"}
    mep = (mbd or {}).get(path[-1]["date"]) or (max((mbd or {}).items())[1] if mbd else None)
    corre = lambda pol=None, sb=None: replay_core(p, idea, path, pol, mep, mbd, sb)
    r = corre()
    r14 = orden_cp14(p, idea)
    if r14:
        res["regla_entrada"] = {k: r14[k] for k in ("type", "price", "valid_sessions") if r14.get(k) is not None}

    def sin_regla():  # qué habría pasado a mercado, sin límite ni anulación: es la vara de la regla de entrada (EQ_20261225_1)
        q = replay_core(p, idea, path, None, mep, mbd, None, True)
        return {"estado": {"closed": "cerrada", "open_at_end": "pendiente"}.get(q["status"], q["status"]), "r": q.get("r_multiple")}
    if r["status"] == "annulled":
        return {**res, "estado": "anulada", "motivo": r["motivo"], "salida": r["fecha"], "sin_regla": sin_regla()}
    if r["status"] == "not_filled":
        if r14 and r14.get("valid_sessions"):
            return {**res, "estado": "sin_llenar", "sin_regla": sin_regla()} if r.get("vencida") else {**res, "estado": "pendiente"}
        vu = str((idea.get("entry") or {}).get("valid_until") or D(f0) + dt.timedelta(days=5))[:10]
        return {**res, "estado": "sin_llenar" if path[-1]["date"] >= vu else "pendiente"}
    if r["status"] != "closed":
        return {**res, "estado": "pendiente", "r_a_la_fecha": r.get("r_multiple")}
    rc = corre(None, "cierre")
    out = {**res, "estado": "cerrada", "r": r["r_multiple"], "motivo": r.get("reason"), "salida": r.get("exit_date"), "politica": r["policy"],
           "r_stop_cierre": rc.get("r_multiple") if rc["status"] == "closed" else None, "path_source": "hist " + key,
           "otras_politicas": {pol: (lambda q: q.get("r_multiple") if q["status"] == "closed" else None)(corre(pol)) for pol in ("t1_be", "target_full", "trailing_atr", "time") if pol != r["policy"]}}
    t1 = toco_t1(idea, path, r.get("entry_date") or f0)  # desde que entró: antes del llenado no cuenta
    out["toco_t1"] = t1
    if t1 is not None and idea.get("prob_t1") is not None:
        out["brier"] = rnd((float(idea["prob_t1"]) - t1) ** 2, 4)
        px = float((idea.get("entry") or {}).get("price") or idea.get("ref_px") or 0)
        if px:
            q = abs(px - float(idea["stop"])) / (abs(px - float(idea["stop"])) + abs(float(idea["targets"][0]) - px))
            out["brier_neutral"] = rnd((q - t1) ** 2, 4)  # la vara: la probabilidad que sale sólo de la distancia a los niveles
    out["gemelos"] = twins_core(p, idea, b, r["r_multiple"], n, mbd)
    out["gemelos_fecha"] = twins_fecha(p, idea, data, asof, b, r["r_multiple"], n, cache, mbd)
    return out


def resumen_scores(rows):
    """Tabla por grupo: n, R medio, acierto, percentil contra gemelos, Brier y la ventaja mínima que esa muestra puede detectar."""
    out = {}
    for x in rows:
        if x["estado"] != "cerrada":
            continue
        for g in ("todas", "clase:" + x["clase"], "head:" + str(x["head"]), "sleeve:" + str(x["sleeve"] or "sin capital"), "tag:" + str(x["strategy_tag"]), "prob_t1:" + str(x.get("prob_t1_fuente") or "sin declarar")):
            out.setdefault(g, []).append(x)
    res = {}
    for g, xs in out.items():
        r = [x["r"] for x in xs if x["r"] is not None]
        m = sum(r) / len(r) if r else None
        sd = math.sqrt(sum((v - m) ** 2 for v in r) / (len(r) - 1)) if len(r) > 1 else None
        med = lambda ks: (lambda v: rnd(sum(v) / len(v), 3) if v else None)([y for y in ks if y is not None])
        br, bn = med([x.get("brier") for x in xs]), med([x.get("brier_neutral") for x in xs])
        res[g] = {"n": len(xs), "r_medio": rnd(m, 3) if m is not None else None, "aciertos_pct": rnd(sum(1 for v in r if v > 0) / len(r) * 100, 1) if r else None,
                  "peor_r": min(r) if r else None, "r_stop_cierre": med([x.get("r_stop_cierre") for x in xs]), "exceso_r_vs_gemelos": med([(x.get("gemelos") or {}).get("exceso_r") for x in xs]),
                  "percentil_gemelos": med([(x.get("gemelos") or {}).get("percentil") for x in xs]), "brier": br, "brier_neutral": bn,
                  "brier_skill": rnd(1 - br / bn, 3) if br is not None and bn else None,
                  "exceso_r_vs_gemelos_fecha": med([(x.get("gemelos_fecha") or {}).get("exceso_r") for x in xs]), "percentil_gemelos_fecha": med([(x.get("gemelos_fecha") or {}).get("percentil") for x in xs]),
                  "n_gemelos_fecha": sum(1 for x in xs if (x.get("gemelos_fecha") or {}).get("percentil") is not None), "n_gemelos_fecha_completos": sum(1 for x in xs if (x.get("gemelos_fecha") or {}).get("completo")),
                  "n_cruza_corte": sum(1 for x in xs if x.get("cruza_corte")), "ventaja_minima_detectable_r": rnd(2.49 * (sd or 1.5) / math.sqrt(len(r)), 2) if r else None}
    return res


def _mep_hist(data):
    return dict(_csv_series(os.path.join(data, "hist/mep.csv"), "mep"))


def cmd_twins(a):
    p, idea, asof = Params(jload(a.params)), jload(a.idea), str(a.asof or dt.date.today())
    jdump({"engine_version": ENGINE_VERSION, **score_idea(p, idea, a.data, asof, int(a.n or 200), None, _mep_hist(a.data))}, a.out)


def cmd_score(a):
    """Puntúa una lista de ideas e hipótesis con la historia de la capa de datos. Las que no terminaron salen como pendiente."""
    p, asof, cache, mbd = Params(jload(a.params)), str(a.asof or dt.date.today()), {}, _mep_hist(a.data)
    rows = []
    for idea in jload(a.ideas, []) or []:
        try:
            rows.append(score_idea(p, idea, a.data, asof, int(a.n or 200), cache, mbd))
        except Exception as e:  # noqa: BLE001  una idea mal formada no frena al resto
            rows.append({"idea_id": idea.get("id"), "head": idea.get("head"), "clase": "?", "estado": "error", "error": repr(e)[:200]})
    jdump({"engine_version": ENGINE_VERSION, "asof": asof, "conteo": {e: sum(1 for x in rows if x["estado"] == e) for e in sorted({x["estado"] for x in rows})}, "resumen": resumen_scores(rows), "scores": rows}, a.out)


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
    add("size", cmd_size, "state", "idea", "params", "regime", "vetoes", "mep", "prices", "asof", "out")
    add("validate", cmd_validate, "idea", "params", "prices", "out")
    add("check", cmd_check, "state", "params", "regime", "out")
    add("cost", cmd_cost, "idea", "params", "out")
    add("indicators", cmd_indicators, "closes", "freq", "out")
    add("trend", cmd_trend, "hist", "params", "freq", "out")
    add("carry", cmd_carry, "inputs", "params", "out")
    add("shadow", cmd_shadow, "book", "prices", "targets", "params", "asof", "name", "out")
    add("replay", cmd_replay, "idea", "path", "params", "policy", "mep", "stop_basis", "out")
    add("twins", cmd_twins, "idea", "data", "params", "asof", "n", "out")
    add("score", cmd_score, "ideas", "data", "params", "asof", "n", "out")
    add("regime", cmd_regime, "data", "params", "asof", "history", "out")
    add("risk", cmd_risk, "state", "data", "params", "asof", "proforma", "out")
    a = ap.parse_args()
    if getattr(a, "freq", None) is None and a.cmd in ("indicators", "trend"):
        a.freq = "daily"
    a.fn(a)


if __name__ == "__main__":
    main()
