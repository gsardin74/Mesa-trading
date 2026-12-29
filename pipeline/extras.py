"""Complementos de la capa de datos (sin IA). Cada función es independiente: si una falla, las demás siguen y el manifest lo dice.

  opciones     quotes/ar_options.json: subyacente, tipo, strike, vencimiento y días por serie, leídos del símbolo (AR_20261218_1)
  adr_ccl      quotes/adr_ccl.json: CCL implícito de cada acción argentina con ADR, con su ratio, contra el CCL de los bonos (AR_20261221_2)
  calendario   calendar_us.json: publicaciones de EE.UU. con fecha y hora oficiales, de pipeline/calendario_us.json (MAC_20261207_1)
  extendido    quotes/ext_us.json: precio fuera de la rueda de lo que se está siguiendo (CIO_20261210_1)
  cedears_d    quotes/cedears_d.json: volumen propio de cada especie D (promedio de 5 ruedas), punta y último real, para la regla de liquidez
  qc           manifest.qc: control de calidad de CEDEAR D, MEP, barras de EE.UU. y dividendos de las referencias (EXT_20261213_4)

qc no corrige ni cambia ningún precio: avisa. Reemplazar la especie D derivada por la real cambiaría la definición del charter (sección 10).

Uso (completa, después de las candidatas): python3 extras.py --out data
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import time

AQUI = os.path.dirname(os.path.abspath(__file__))

# prefijo del símbolo de la opción en BYMA -> subyacente
SUBY = {"GFG": "GGAL", "YPF": "YPFD", "COM": "COME", "MET": "METR", "PAM": "PAMP", "TRA": "TRAN", "BMA": "BMA", "EDN": "EDN", "TGN": "TGNO4", "ALU": "ALUA",
        "BBA": "BBAR", "BYM": "BYMA", "CEC": "CECO2", "BHI": "BHIP", "CEP": "CEPU", "LOM": "LOMA", "TEC": "TECO2", "TXA": "TXAR", "SUP": "SUPV", "TGS": "TGSU2",
        "CRE": "CRES", "MIR": "MIRG", "VAL": "VALO", "IRS": "IRSA"}
MES_OP = {"EN": 1, "FE": 2, "MZ": 3, "AB": 4, "MY": 5, "JU": 6, "JL": 7, "AG": 8, "SE": 9, "OC": 10, "NO": 11, "DI": 12}
_OP = re.compile(r"^([A-Z0-9]{3})([CV])(\d+(?:\.\d*)?)([A-Z]{1,2})$")

# acción local -> (ADR, acciones por ADR). Los 13 cierran contra el CCL de los bonos a menos de 2,5% (22-dic-2026). YPFD: 10 desde el split
# 10:1 del 4-ago-2026 (antes 1)
ADR = {"GGAL": ("GGAL", 10), "YPFD": ("YPF", 10), "PAMP": ("PAM", 25), "BMA": ("BMA", 10), "TGSU2": ("TGS", 5), "CEPU": ("CEPU", 10), "EDN": ("EDN", 20),
       "LOMA": ("LOMA", 5), "SUPV": ("SUPV", 5), "BBAR": ("BBAR", 3), "CRES": ("CRESY", 10), "IRSA": ("IRS", 10), "TECO2": ("TEO", 5)}


def leer(out, rel, default=None):
    try:
        with open(os.path.join(out, rel)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def filas(out, rel):
    try:
        with open(os.path.join(out, rel)) as f:
            return list(csv.DictReader(f))
    except OSError:
        return []


def escribir(out, rel, obj):
    p = os.path.join(out, rel)
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    with open(p, "w") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def tercer_viernes(anio, mes, feriados=()):
    d = dt.date(anio, mes, 15)
    d += dt.timedelta(days=(4 - d.weekday()) % 7)
    while d.isoformat() in feriados or d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d


def opcion(sym, hoy, feriados=()):
    """Campos de una serie a partir de su símbolo (GFGC5400FE, ALUC700.AB, YPFC10000F) o None si no se puede leer.
    El strike está en pesos por acción y el contrato es de 100. Con strike de 5 cifras el mes queda en una letra: si puede ser más de
    un mes (A = abril o agosto) se toma el vencimiento más cercano y se marca lectura 'dudosa'."""
    m = _OP.match(sym or "")
    if not m or m[1] not in SUBY:
        return None
    suf = m[4]
    meses = [v for k, v in MES_OP.items() if k == suf] if len(suf) == 2 else [v for k, v in MES_OP.items() if k[0] == suf and v % 2 == 0]
    if not meses:
        return None
    v = sorted(min(x for x in (tercer_viernes(hoy.year + k, mes, feriados) for k in (0, 1)) if x >= hoy) for mes in meses)
    return {"underlying": SUBY[m[1]], "type": "call" if m[2] == "C" else "put", "strike": float(m[3]), "expiry": v[0].isoformat(), "days": (v[0] - hoy).days,
            "contract_size": 100, "lectura": "segura" if len(v) == 1 else "dudosa"}


def opciones(rows, acciones, hoy, feriados=()):
    """Agrega los campos a cada fila; las que no se pueden leer quedan como venían, con lectura 'sin leer'."""
    out = []
    for r in rows:
        o = opcion(r.get("symbol"), hoy, feriados)
        s = (acciones.get(o["underlying"]) or {}).get("c") if o else None
        if o:
            o.update(underlying_px=s, por_vencer=o["days"] < 3)
            if s and not 0.2 < o["strike"] / s < 5:
                o["lectura"] = "dudosa"
        out.append({**r, **(o or {"lectura": "sin leer"})})
    return out


def adr_ccl(out):
    loc = {r["symbol"]: r for r in (leer(out, "quotes/ar_stocks.json", {}) or {}).get("rows") or []}
    usa = {r["symbol"]: r for r in (leer(out, "quotes/usa_adrs.json", {}) or {}).get("rows") or []}
    ref = (((leer(out, "latest.json", {}) or {}).get("items") or {}).get("CCL") or {}).get("px")
    items = {}
    for k, (a, n) in ADR.items():
        p, u = (loc.get(k) or {}).get("c"), (usa.get(a) or {}).get("c")
        if p and u:
            c = p * n / u
            d = round((c / ref - 1) * 100, 2) if ref else None
            items[k] = {"adr": a, "ratio": n, "px_ars": p, "px_adr_usd": u, "ccl_implicito": round(c, 2), "vs_ccl_bonos_pct": d, "revisar_ratio": bool(d is not None and abs(d) > 15)}
    if not items:
        raise ValueError("sin precios de ADR")
    return {"ccl_bonos": ref, "nota": "ccl_implicito = precio local × acciones por ADR / precio del ADR; sólo métrica (charter sección 9). Los dos mercados no cierran a la misma hora.", "items": items}


def calendario(hoy, atras=7, adelante=120):
    c = json.load(open(os.path.join(AQUI, "calendario_us.json")))
    ev = [e for e in c["events"] if hoy - dt.timedelta(days=atras) <= dt.date.fromisoformat(e["date"]) <= hoy + dt.timedelta(days=adelante)]
    ult = max(e["date"] for e in c["events"])
    return {"tz": "America/New_York", "verificado": c["verificado"], "fuentes": c["fuentes"], "faltan": c["faltan"], "hasta": ult,
            "por_vencer": (dt.date.fromisoformat(ult) - hoy).days < 60, "events": sorted(ev, key=lambda e: (e["date"], e["time_et"]))}


def seguidos(out, tope=30):
    """Papeles de EE.UU. a seguir fuera de la rueda: la lista fija, las candidatas aptas del día y las que siguen abiertas en el registro."""
    u = json.load(open(os.path.join(AQUI, "universe.json")))
    s = list(u.get("seguimiento_ext") or [])
    c = leer(out, "quotes/candidatas.json", {}) or {}
    s += [x["instrument"][:-3] for x in c.get("candidatas") or [] if x.get("apta_exploracion") and str(x.get("instrument", "")).endswith(".US")]
    casos = (leer(out, "candidatas/registro.json", {}) or {}).get("casos") or []
    for x in reversed(casos if isinstance(casos, list) else list(casos.values())):
        if x.get("apta_exploracion") and not x.get("resultado") and str(x.get("instrument", "")).endswith(".US"):
            s.append(x["instrument"][:-3])
    return list(dict.fromkeys(s))[:tope]


def extendido(out, cotizar, etfs=(), pausa=0.15):
    items, fallas = {}, 0
    for s in seguidos(out):
        try:
            r = cotizar(s, "etf" if s in etfs else "stocks")
            items[s + ".US"] = {k: r.get(k) for k in ("px", "chg_pct", "session_date", "status", "ext_px", "ext_chg_pct", "ext_ts") if r.get(k) is not None}
            fallas = 0
        except Exception:  # noqa: BLE001
            fallas += 1
            if fallas >= 3:
                break
        time.sleep(pausa)
    if not items:
        raise ValueError("sin cotizaciones")
    return {"source": "stockanalysis.com", "nota": "px: cierre de la rueda regular (o el último, si está abierta). ext_px: fuera de la rueda, con su hora. No se usa para marcar ni para fills.", "items": items}


def cedears_d(out, ruedas=5):
    """La serie de hist/ar de una especie D lleva el volumen de la especie en pesos; la liquidez de la D sale de acá (EXT_20261213_4, EQ_20261209_1)."""
    meta = leer(out, "hist/ar_meta.json", {}) or {}
    ced = {r["symbol"]: r for r in (leer(out, "quotes/ar_cedears.json", {}) or {}).get("rows") or []}
    d = os.path.join(out, "closes")
    dias = [(f[:-5], (leer(out, "closes/" + f, {}) or {}).get("px") or {}) for f in (sorted(os.listdir(d))[-ruedas:] if os.path.isdir(d) else [])]
    items = {}
    # además de las D con serie en hist/ar, todas las de los papeles de EE.UU. que sigue la capa (EQ_20261225_2: faltaban TMOD, UBERD, GED y otras 90);
    # si base y D no son el mismo papel en dos monedas (el caso BB y BBD), queda afuera
    deriv = {s for s, m in meta.items() if m.get("kind") == "cedears_d_derivado"}
    mep = (((leer(out, "latest.json", {}) or {}).get("items") or {}).get("MEP") or {}).get("px")
    dir_u = os.path.join(out, "hist/us")
    for t in (f[:-4] for f in os.listdir(dir_u)) if mep and os.path.isdir(dir_u) else []:
        cb, cd = (ced.get(t) or {}).get("c"), (ced.get(t + "D") or {}).get("c")
        if cb and cd and 0.8 < cd * mep / cb < 1.25:
            deriv.add(t + "D")
    for s in sorted(deriv):
        r = ced.get(s) or {}
        xs = [(p.get(s) or [0, 0])[:2] for _, p in dias]
        n = len(xs)
        b, a = r.get("px_bid") or 0, r.get("px_ask") or 0
        items[s] = {"ultimo_real": r.get("c"), "v_prom": round(sum(float(v or 0) for _, v in xs) / n) if n else None,
                    "adv_usd": round(sum(float(c or 0) * float(v or 0) for c, v in xs) / n) if n else None, "ruedas": n,
                    "ruedas_sin_operar": sum(1 for _, v in xs if not v), "punta_pct": round((a - b) / ((a + b) / 2) * 100, 2) if a >= b > 0 else None}
    if not items:
        raise ValueError("sin especies D")
    return {"nota": "adv_usd: volumen propio de la especie D por su cierre, promedio de las últimas ruedas archivadas (las sin operaciones cuentan 0). Usar este adv_usd para la regla de liquidez.", "items": items}


def bloque_cedear_d(items, t):
    """Liquidez de la especie D de un papel de EE.UU. para decidir el ruteo sin cruzar archivos (EQ_20261225_2). Informa, no cambia señales."""
    x = items.get(t + "D")
    if not x:
        return {"existe": False}
    mx = round(0.10 * x["adv_usd"]) if x.get("adv_usd") is not None else None
    return {"existe": True, "adv_usd": x.get("adv_usd"), "punta_pct": x.get("punta_pct"), "max_pos_usd": mx,
            "apto_core": bool(x.get("punta_pct") is not None and x["punta_pct"] <= 3 and (mx or 0) >= 300)}


def sumar_cedear_d(out):
    """Agrega cedear_d a quotes/candidatas.json y a los .US de quotes/technicals.json. Devuelve cuántos instrumentos tocó."""
    items = (leer(out, "quotes/cedears_d.json", {}) or {}).get("items") or {}
    if not items:
        raise ValueError("sin quotes/cedears_d.json")
    n = 0
    c = leer(out, "quotes/candidatas.json")
    if c:
        for x in c.get("candidatas") or []:
            if str(x.get("instrument", "")).endswith(".US"):
                x["cedear_d"] = bloque_cedear_d(items, x["instrument"][:-3])
                n += 1
        escribir(out, "quotes/candidatas.json", c)
    t = leer(out, "quotes/technicals.json")
    if t:
        for k, x in (t.get("instruments") or {}).items():
            if k.endswith(".US"):
                x["cedear_d"] = bloque_cedear_d(items, k[:-3])
                n += 1
        escribir(out, "quotes/technicals.json", t)
    return n


def qc(out, hoy):
    """[{check, symbol, value, threshold, status, detalle}]: sólo lo que no pasa, más un resumen por control."""
    res, resumen = [], {}

    def pone(check, n, malos, umbral):
        resumen[check] = {"revisados": n, "avisos": len(malos), "umbral": umbral}
        res.extend(dict(check=check, threshold=umbral, status="aviso", **m) for m in sorted(malos, key=lambda m: -abs(m.get("value") or 0))[:25])

    meta = leer(out, "hist/ar_meta.json", {}) or {}
    ced = {r["symbol"]: r for r in (leer(out, "quotes/ar_cedears.json", {}) or {}).get("rows") or []}
    ds = [s for s, m in meta.items() if m.get("kind") == "cedears_d_derivado"]
    # 1 y 2. especie D derivada (pesos / MEP) contra su propio cierre archivado y su propio volumen, en la última rueda con los dos
    cierres = {}
    dir_c = os.path.join(out, "closes")
    for f in (sorted(os.listdir(dir_c))[-3:] if os.path.isdir(dir_c) else []):
        cierres[f[:-5]] = (leer(out, "closes/" + f, {}) or {}).get("px") or {}
    n1, m1, n2, m2 = 0, [], 0, []
    for s in ds:
        h = {r["date"]: r for r in filas(out, "hist/ar/%s.csv" % s)[-5:]}
        dia = next((d for d in sorted(cierres, reverse=True) if d in h and (cierres[d].get(s) or [0])[0] and (cierres[d][s][1] or 0) > 0), None)
        if not dia:
            continue
        real, vol, sint = float(cierres[dia][s][0]), float(cierres[dia][s][1]), float(h[dia]["c"])
        n1 += 1
        dif = (sint / real - 1) * 100
        if abs(dif) > 0.5:
            m1.append({"symbol": s, "value": round(dif, 2), "detalle": "%s: derivada %.4f contra %.4f real" % (dia, sint, real)})
        vs = float(h[dia].get("v") or 0)
        n2 += 1
        if vol and vs > 1.5 * vol:
            m2.append({"symbol": s, "value": round(vs / vol, 1), "detalle": "%s: la serie usa %d (pesos) y la especie D operó %d" % (dia, vs, vol)})
    pone("cedear_d_precio_pct", n1, m1, 0.5)
    pone("cedear_d_volumen_veces", n2, m2, 1.5)
    # 3. especies D que no son la D de su base (el caso BBD: Bradesco en pesos, no la D de BB)
    malos = []
    for s in ds:
        b, d = (ced.get(s[:-1]) or {}).get("c"), (ced.get(s) or {}).get("c")
        mep = (((leer(out, "latest.json", {}) or {}).get("items") or {}).get("MEP") or {}).get("px")
        if b and d and mep and not 0.8 < d * mep / b < 1.25:
            malos.append({"symbol": s, "value": round(d * mep / b, 2), "detalle": "%s cotiza %s y %s %s: no son el mismo papel en dos monedas" % (s, d, s[:-1], b)})
    pone("cedear_d_mapa", len(ds), malos, "0,8 a 1,25")
    # 4. MEP propio contra argentinadatos
    bolsa = {r["date"]: (float(r["compra"]) + float(r["venta"])) / 2 for r in (leer(out, "hist/dolares.json", {}) or {}).get("bolsa") or [] if r.get("compra") and r.get("venta")}
    mp = [r for r in filas(out, "hist/mep.csv")[-10:] if r["date"] in bolsa]
    pone("mep_segunda_fuente_pct", len(mp), [{"symbol": "MEP " + r["date"], "value": round((float(r["mep"]) / bolsa[r["date"]] - 1) * 100, 2),
                                              "detalle": "AL30/AL30D %s contra argentinadatos %.2f" % (r["mep"], bolsa[r["date"]])}
                                             for r in mp if abs(float(r["mep"]) / bolsa[r["date"]] - 1) > 0.01], 1.0)
    # 5. barras de relleno en EE.UU. (último año; fuera de las provisorias)
    man = leer(out, "manifest.json", {}) or {}
    prov = man.get("us_provisional_bars") or {}
    n, malos = 0, []
    dir_u = os.path.join(out, "hist/us")
    desde = (hoy - dt.timedelta(days=365)).isoformat()
    for f in sorted(os.listdir(dir_u)) if os.path.isdir(dir_u) else []:
        s = f[:-4]
        n += 1
        for r in filas(out, "hist/us/" + f)[-260:]:
            if r["date"] < desde or (r["date"] == prov.get("date") and s in (prov.get("symbols") or [])):
                continue
            v = float(r.get("v") or 0)
            if v in (0.0, 9999999.0) or r["o"] == r["h"] == r["l"] == r["c"]:
                malos.append({"symbol": s + ".US", "value": v, "detalle": "%s: O=%s H=%s L=%s C=%s volumen %d" % (r["date"], r["o"], r["h"], r["l"], r["c"], v)})
    pone("barra_relleno_us", n, malos, "volumen 0 o 9.999.999, o rango nulo")
    # 6. cierre de EE.UU. contra data912 /live/usa_stocks (BO_20261224_1): el cierre anterior implícito de data912
    # (último / (1 + variación)) contra la barra de la rueda anterior a la última de SPY; la variación viene redondeada a 0,1%
    d912 = {r.get("symbol"): r for r in (leer(out, "quotes/usa_stocks.json", {}) or {}).get("rows") or []}
    spy = filas(out, "hist/us/SPY.csv")
    ref = spy[-2]["date"] if len(spy) >= 2 else None
    n, malos = 0, []
    for f in sorted(os.listdir(dir_u)) if (ref and os.path.isdir(dir_u)) else []:
        s, r9 = f[:-4], d912.get(f[:-4]) or {}
        if not r9.get("c") or r9.get("pct_change") is None:
            continue
        h = {r["date"]: r for r in filas(out, "hist/us/" + f)[-5:]}
        if ref not in h or not h[ref].get("c"):
            continue
        n += 1
        prev9 = float(r9["c"]) / (1 + float(r9["pct_change"]) / 100)
        dif = (float(h[ref]["c"]) / prev9 - 1) * 100
        if abs(dif) > 0.5:
            malos.append({"symbol": s + ".US", "value": round(dif, 2), "detalle": "%s: cierre %s contra %.4f implícito en data912 (último %s, variación %s%%)" % (ref, h[ref]["c"], prev9, r9["c"], r9["pct_change"])})
    if n and len(malos) > n / 2:  # fechas no alineadas (p. ej. data912 ya en la rueda siguiente): un solo aviso
        malos = [{"symbol": "todas", "value": len(malos), "detalle": "%d de %d difieren más de 0,5%%: data912 y hist/us no están en la misma rueda (%s); sin control hoy" % (len(malos), n, ref)}]
    pone("cierre_us_segunda_fuente_pct", n, malos, 0.5)
    # 7. dividendos de las referencias: uno por trimestre
    div = leer(out, "hist/us_dividends.json", {}) or {}
    malos = []
    for s in ("SPY", "QQQ"):
        ult = max([x["ex"] for x in div.get(s) or []] or ["2000-01-01"])
        if (hoy - dt.date.fromisoformat(ult)).days > 100:
            malos.append({"symbol": s, "value": None, "detalle": "último corte cargado: %s; falta el del trimestre" % ult})
    pone("dividendo_referencias", 2, malos, "100 días")
    return {"asof": hoy.isoformat(), "resumen": resumen, "avisos": res}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--sin-red", action="store_true", help="no pide cotizaciones (pruebas)")
    ap.add_argument("--solo", help="corre una sola tarea (en vivo antes de la apertura: ext_us)")
    a = ap.parse_args()
    ahora = dt.datetime.now(dt.timezone.utc)
    sello, hoy = ahora.strftime("%Y-%m-%dT%H:%M:%SZ"), ahora.date()
    man = leer(a.out, "manifest.json", {}) or {}
    fuentes = man.setdefault("sources", {})
    tareas = [("adr_ccl", "quotes/adr_ccl.json", lambda: adr_ccl(a.out)), ("calendar_us", "calendar_us.json", lambda: calendario(hoy)),
              ("cedears_d", "quotes/cedears_d.json", lambda: cedears_d(a.out))]
    if not a.sin_red:
        import importlib.util
        s = importlib.util.spec_from_file_location("fetch", os.path.join(AQUI, "fetch.py"))
        F = importlib.util.module_from_spec(s)
        s.loader.exec_module(F)
        etfs = set(json.load(open(os.path.join(AQUI, "universe.json")))["us_etfs"])
        tareas.append(("ext_us", "quotes/ext_us.json", lambda: extendido(a.out, F.sa_quote, etfs)))
    if not a.sin_red and not a.solo:  # fundamentals: una vez por día (pipeline/fundamentales.py)
        s2 = importlib.util.spec_from_file_location("fundamentales", os.path.join(AQUI, "fundamentales.py"))
        FU = importlib.util.module_from_spec(s2)
        s2.loader.exec_module(FU)
        uni = json.load(open(os.path.join(AQUI, "universe.json")))
        if not FU.fresco(a.out, "quotes/us_earnings.json", ahora):
            tareas.append(("us_fundamentals", None, lambda: FU.eeuu(a.out, uni, ahora, escribir)))
        if not FU.fresco(a.out, "quotes/fundamentals_ar.json", ahora):
            tareas.append(("fundamentals_ar", None, lambda: FU.argentina(a.out, uni, ahora, escribir)))
        tareas.append(("sp500_fwd_pe", None, lambda: FU.sp500_pe(a.out, ahora)))
    tareas.append(("cedear_d_bloque", None, lambda: sumar_cedear_d(a.out)))
    tareas.append(("qc", None, lambda: qc(a.out, hoy)))
    tareas = [t for t in tareas if not a.solo or t[0] == a.solo]
    for nombre, rel, fn in tareas:
        try:
            r = fn()
            if rel:
                escribir(a.out, rel, {"asof": sello, **r})
            elif nombre == "qc":
                man["qc"] = r
            fuentes[nombre] = {"ok": True, "ts": sello}
        except Exception as e:  # noqa: BLE001
            fuentes[nombre] = {"ok": False, "ts": sello, "error": repr(e)[:200]}
        print(nombre, fuentes[nombre])
    if man.get("generated_at"):
        man["failed_sources"] = sorted(set(man.get("failed_sources") or []) - {t[0] for t in tareas} | {t[0] for t in tareas if not fuentes[t[0]]["ok"]})
        with open(os.path.join(a.out, "manifest.json"), "w") as f:
            json.dump(man, f, ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":
    main()
