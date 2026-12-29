#!/usr/bin/env python3
"""Capa de datos de la Mesa de Trading (corre en GitHub Actions; sin IA).

Modos:
  live  cotizaciones en vivo (BYMA, EE.UU., cripto, FX), latest.json, noticias y manifest. Cada 30 min en horario de mercado.
  full  todo lo de live + historias OHLC, FRED, curva del Tesoro, VIX, riesgo país, inflación, archivo diario de cierres
        y engine/prices_universe.json (formato del motor). Después del cierre y antes de la apertura.

Escribe en --out (la rama `data`). Cada fuente queda en manifest.json con ok, timestamp y error; una fuente caída no
frena al resto. Los precios llevan fuente y fetched_at (UTC).
"""
import argparse, csv, datetime as dt, email.utils, html, io, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

UA_BROWSER = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
              "Accept": "application/json, text/plain, */*", "Accept-Language": "en-US,en;q=0.9"}
UA_PLAIN = {"User-Agent": "curl/8.5.0", "Accept": "*/*"}
UA_NASDAQ = dict(UA_BROWSER, Origin="https://www.nasdaq.com", Referer="https://www.nasdaq.com/")
D912 = "https://data912.com"
NOW = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
TODAY = NOW.date()
STAMP = NOW.isoformat().replace("+00:00", "Z")
MANIFEST = {}
EMPTY_OK = ("calendar:", "news", "nasdaq_bar:")  # fuentes que pueden venir vacías sin que sea una falla


def log(*a):
    print(*a, file=sys.stderr, flush=True)


class HostDown(Exception):
    """El servidor no respondió HOST_MAX veces seguidas en esta corrida: no se le pide más."""


HOST_MAX = 3
HOST_FAILS = {}    # servidor -> pedidos seguidos sin respuesta (timeout o conexión caída)
HOST_SKIPPED = {}  # servidor -> pedidos omitidos por el corte


def _no_answer(e):
    """Sin respuesta del servidor. Un error HTTP (403, 404, 500) es una respuesta: no cuenta para el corte."""
    return isinstance(e, OSError) and not isinstance(e, urllib.error.HTTPError)


def get(url, headers=UA_BROWSER, timeout=45, tries=2):
    """Corte por servidor: uno caído no puede comerse el tiempo del job (el 17 y 18-dic-2026 Nasdaq dejó de responder,
    cada símbolo esperaba 1 a 2 minutos y GitHub canceló tres completas a los 40 sin publicar nada)."""
    host = urllib.parse.urlsplit(url).netloc
    if HOST_FAILS.get(host, 0) >= HOST_MAX:
        HOST_SKIPPED[host] = HOST_SKIPPED.get(host, 0) + 1
        raise HostDown("omitida: %s no responde (%d fallas seguidas)" % (host, HOST_MAX))
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read()
            HOST_FAILS[host] = 0
            return body
        except Exception as e:  # noqa: BLE001
            last = e
            if i + 1 < tries:
                time.sleep(1.5 * (i + 1))
    HOST_FAILS[host] = HOST_FAILS.get(host, 0) + 1 if _no_answer(last) else 0
    raise last


def get_json(url, **kw):
    return json.loads(get(url, **kw))


def source(name, fn, *a, **kw):
    """Corre una fuente y registra el resultado en el manifest."""
    t = time.time()
    try:
        res = fn(*a, **kw)
        n = len(res) if hasattr(res, "__len__") else None
        empty = n == 0 and not name.startswith(EMPTY_OK)
        MANIFEST[name] = {"ok": not empty, "ts": STAMP, "ms": int((time.time() - t) * 1000), "n": n}
        if empty:
            MANIFEST[name]["error"] = "respuesta vacía"
        return res
    except HostDown as e:
        if not name.startswith("nasdaq_"):  # las de Nasdaq se resumen en la fuente "nasdaq" (tienen respaldo)
            MANIFEST[name] = {"ok": False, "ts": STAMP, "error": str(e)}
        return None
    except Exception as e:  # noqa: BLE001
        MANIFEST[name] = {"ok": False, "ts": STAMP, "ms": int((time.time() - t) * 1000), "error": repr(e)[:240]}
        log("FALLÓ", name, repr(e)[:240])
        return None


def wjson(out, rel, obj):
    p = os.path.join(out, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def rjson(out, rel, default=None):
    try:
        with open(os.path.join(out, rel)) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return default


def wcsv(out, rel, rows, cols):
    p = os.path.join(out, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            w.writerow([r.get(c, "") for c in cols])


def rcsv(out, rel):
    try:
        with open(os.path.join(out, rel)) as f:
            return list(csv.DictReader(f))
    except Exception:  # noqa: BLE001
        return []


def num(x):
    if x is None:
        return None
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).replace("$", "").replace(",", "").replace("%", "").strip()
    if s in ("", "N/A", "--", "."):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def merge_hist(old, new, keep=900):
    """Une filas {date,...} priorizando las nuevas; ordena y recorta."""
    m = {r["date"]: r for r in old}
    m.update({r["date"]: r for r in new})
    return [m[k] for k in sorted(m)][-keep:]


# ---------------- eventos corporativos (splits) ----------------
SUSPECT = []
PROV_INFO = None  # barras provisorias de EE.UU. de esta corrida
AR_PROV_INFO = None  # barras provisorias de BYMA en engine/prices_universe.json de esta corrida


def adjust_splits(rows, events):
    """Ajusta OHLC y volumen antes de cada split de la tabla. Idempotente: sólo ajusta si el salto sigue en la serie."""
    rows = [dict(r) for r in rows]
    for date, ratio in events:
        prev = [r for r in rows if r["date"] < date and r.get("c") not in (None, "")]
        post = [r for r in rows if r["date"] >= date and r.get("c") not in (None, "")]
        if not prev or not post:
            continue
        jump = float(prev[-1]["c"]) / float(post[0]["c"])
        if abs(jump / ratio - 1) > 0.35:  # ya ajustada (salto ≈ 1) o el dato no coincide con la tabla
            continue
        for r in rows:
            if r["date"] < date:
                for k in ("o", "h", "l", "c"):
                    if r.get(k) not in (None, ""):
                        r[k] = round(float(r[k]) / ratio, 6)
                if r.get("v") not in (None, ""):
                    r["v"] = round(float(r["v"]) * ratio, 2)
    return rows


def flag_jumps(sym, rows, lo=0.25, hi=4.0, ref=None):
    """Saltos de un día fuera de [lo, hi] que no revierten en 3 ruedas: posible split o cambio de ratio sin ajustar.
    No cuenta la vuelta de un error de un día (el precio vuelve al de dos ruedas antes). Con ref (cierres del subyacente
    en USD por fecha), sólo si el subyacente no hizo el mismo salto: así se detectan cambios de ratio de CEDEARs (3:1)."""
    c = [(r["date"], float(r["c"])) for r in rows if r.get("c") not in (None, "")]
    for i in range(1, len(c)):
        x = c[i][1] / c[i - 1][1] if c[i - 1][1] else 1
        if x < lo or x > hi:
            nxt = [v for _, v in c[i + 1:i + 4]]
            if any(lo <= v / c[i - 1][1] <= hi for v in nxt):
                continue
            if any(c[i - k][1] and lo <= c[i][1] / c[i - k][1] <= hi for k in range(2, min(5, i + 1))):
                continue  # deshace un error de 1 a 3 ruedas (vuelve al nivel previo)
            if ref:
                a, b = ref.get(c[i - 1][0]), ref.get(c[i][0])
                if a and b and abs((b / a) / x - 1) < 0.3:
                    continue  # el subyacente hizo el mismo movimiento (split del subyacente sin ajustar en ambos)
            SUSPECT.append({"symbol": sym, "date": c[i][0], "factor": round(1 / x, 3)} |
                           ({"tipo": "salto del CEDEAR sin el mismo salto en el subyacente .US (split del subyacente sin ajustar en BYMA o cambio de ratio)"} if ref is not None else {}))


# ---------------- BYMA y EE.UU. en vivo (data912) ----------------
LIVE_EP = {"ar_bonds": "arg_bonds", "ar_notes": "arg_notes", "ar_corp": "arg_corp", "ar_stocks": "arg_stocks",
           "ar_cedears": "arg_cedears", "ar_options": "arg_options", "usa_stocks": "usa_stocks", "usa_adrs": "usa_adrs"}


def modulo(nombre):
    import importlib.util
    s = importlib.util.spec_from_file_location(nombre, os.path.join(os.path.dirname(os.path.abspath(__file__)), nombre + ".py"))
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def fetch_live(out):
    q = {}
    for key, ep in LIVE_EP.items():
        rows = source("d912_" + ep, get_json, "%s/live/%s" % (D912, ep))
        if rows:
            extra = {}
            if key.startswith("ar_") and not any((r.get("v") or 0) > 0 for r in rows):
                rows, extra = carry_last_session(rjson(out, "quotes/%s.json" % key, {}) or {}, rows, rjson(out, "hist/feriados_ar.json", []) or [])
            q[key] = {r["symbol"]: r for r in rows if r.get("symbol")}
            if key == "ar_options":  # subyacente, tipo, strike y vencimiento leídos del símbolo (AR_20261218_1)
                try:
                    rows = modulo("extras").opciones(rows, q.get("ar_stocks") or {}, TODAY, set(rjson(out, "hist/feriados_ar.json", []) or []))
                except Exception as e:  # noqa: BLE001
                    log("opciones", repr(e)[:160])
            wjson(out, "quotes/%s.json" % key, {"fetched_at": STAMP, "source": "data912.com /live/" + ep, **extra, "rows": rows})
    return q


def carry_last_session(prev, rows, feriados=()):
    """BYMA sin rueda (feriado o día sin operaciones: todas las filas con v = 0 y sin puntas): se conserva el último
    precio de hoy y se arrastran puntas, volumen y operaciones de la última rueda con operaciones, con su fecha
    (asof_rueda) y la marca sin_rueda. Así la regla de liquidez y de spread no se queda sin datos."""
    pf = prev.get("fetched_at") or ""
    try:  # rueda de la consulta anterior: hora argentina; antes de las 11 es la rueda previa; sin fines de semana ni feriados
        art = dt.datetime.fromisoformat(pf.replace("Z", "+00:00")) - dt.timedelta(hours=3)
        d = art.date() - dt.timedelta(days=1 if art.hour < 11 else 0)
        while d.weekday() >= 5 or d.isoformat() in set(feriados if isinstance(feriados, list) else []):
            d -= dt.timedelta(days=1)
        prev_day = d.isoformat()
    except ValueError:
        prev_day = None
    old = {r.get("symbol"): r for r in prev.get("rows") or []}
    out, n = [], 0
    for r in rows:
        o = old.get(r.get("symbol")) or {}
        if (o.get("v") or 0) > 0:
            r = dict(r)
            for k in ("px_bid", "px_ask", "q_bid", "q_ask", "v", "q_op"):
                if k in o:
                    r[k] = o[k]
            r["sin_rueda"] = True
            r["asof_rueda"] = o.get("asof_rueda") or prev_day
            n += 1
        out.append(r)
    return out, {"sin_rueda": True, "nota": "BYMA sin operaciones en esta consulta: puntas, v y q_op son de la última rueda con operaciones (asof_rueda); c es el último publicado", "filas_arrastradas": n}


def usd_species(sym, symbols):
    """Especie en dólares (D = MEP, C = cable) si existe otra especie del mismo instrumento (AL30 / AL30D, YMCJO / YMCJD)."""
    if len(sym) < 4 or sym[-1] not in "DC":
        return False
    pre = sym[:-1]
    return any(o != sym and o.startswith(pre) and len(o) in (len(sym) - 1, len(sym)) for o in symbols)


def sumar_provisorias(base, amp):
    """Suma las barras provisorias del universo ampliado a las del base cuando son de la misma rueda."""
    if not amp or not amp.get("symbols") or (base and base.get("date") != amp.get("date")):
        return base
    s = sorted(set((base or {}).get("symbols") or []) | set(amp["symbols"]))
    return {**(base or {"date": amp["date"], "nota": "barra de la rueda del día del respaldo stockanalysis; la completa siguiente la reemplaza por la oficial"}), "n": len(s), "symbols": s}


def vol_ultima_rueda(out):
    """{especie: volumen} de la última rueda de BYMA cerrada y archivada antes de hoy."""
    d = os.path.join(out, "closes")
    fs = [f for f in sorted(os.listdir(d)) if f[:-5] < TODAY.isoformat()] if os.path.isdir(d) else []
    return {s: r[1] for s, r in ((rjson(out, "closes/" + fs[-1], {}) or {}).get("px") or {}).items() if len(r) > 1} if fs else {}


def es_especie_d(sym, ced, mep):
    """La especie terminada en D es la de dólares de su base sólo si su precio cierra con el MEP (BBD es Bradesco en pesos, no la D de BB).
    Sin precios para comprobarlo, se acepta."""
    d, b = (ced.get(sym) or {}).get("c"), (ced.get(sym[:-1]) or {}).get("c")
    return not (d and b and mep) or 0.5 < d * mep / b < 2


def mep_ccl(q):
    b = (q or {}).get("ar_bonds") or {}
    res = {}
    for k, sfx in (("MEP", "D"), ("CCL", "C")):
        for base in ("AL30", "GD30"):
            a, d = b.get(base), b.get(base + sfx)
            if a and d and a.get("c") and d.get("c"):
                res[k] = {"px": round(a["c"] / d["c"], 2), "src": "data912 %s/%s%s" % (base, base, sfx)}
                break
    return res


# ---------------- EE.UU. (Nasdaq) ----------------
def nasdaq_hist(sym, assetclass, years=6):
    frm = (TODAY - dt.timedelta(days=int(365 * years))).isoformat()
    u = "https://api.nasdaq.com/api/quote/%s/historical?assetclass=%s&fromdate=%s&todate=%s&limit=9999" % (
        urllib.parse.quote(sym), assetclass, frm, TODAY.isoformat())
    j = get_json(u, headers=UA_NASDAQ, timeout=60 if years > 1 else 25)
    rows = (((j or {}).get("data") or {}).get("tradesTable") or {}).get("rows") or []
    outr = []
    for r in rows:
        try:
            d = dt.datetime.strptime(r["date"], "%m/%d/%Y").date().isoformat()
        except (KeyError, ValueError):
            continue
        c = num(r.get("close"))
        if c is None:
            continue
        outr.append({"date": d, "o": num(r.get("open")), "h": num(r.get("high")), "l": num(r.get("low")), "c": c, "v": num(r.get("volume"))})
    if not outr:
        raise ValueError("sin filas")
    return sorted(outr, key=lambda r: r["date"])


_TSD = re.compile(r"([A-Z][a-z]{2}) (\d{1,2}), (\d{4})")


def _ts_date(ts):
    m = _TSD.search(str(ts or ""))
    if not m:
        return None
    try:
        return dt.datetime.strptime("%s %s %s" % m.groups(), "%b %d %Y").date().isoformat()
    except ValueError:
        return None


def _closed_like(r):
    t = str((r or {}).get("lastTradeTimestamp") or "").lower()
    return "closed" in t or "4:00 pm" in t


def nasdaq_quote(sym, assetclass):
    """Precio de la rueda regular. Fuera de horario Nasdaq pone el after-hours o pre-market en primaryData y el
    cierre ("Closed at ... 4:00 PM ET") en secondaryData: se toma el cierre y el precio extendido va aparte."""
    u = "https://api.nasdaq.com/api/quote/%s/info?assetclass=%s" % (urllib.parse.quote(sym), assetclass)
    j = get_json(u, headers=UA_NASDAQ, timeout=15)
    d = (j or {}).get("data") or {}
    recs = [r for r in (d.get("primaryData") or {}, d.get("secondaryData") or {}) if num(r.get("lastSalePrice")) is not None]
    if not recs:
        raise ValueError("sin precio")
    st = str(d.get("marketStatus") or "")
    is_open = st.strip().lower() == "market open"
    reg = recs[0] if is_open else next((r for r in recs if _closed_like(r)), recs[0])
    out = {"px": num(reg["lastSalePrice"]), "chg_pct": num(reg.get("percentageChange")), "ts_src": reg.get("lastTradeTimestamp"),
           "status": st or None, "session_closed": (not is_open) and _closed_like(reg), "session_date": _ts_date(reg.get("lastTradeTimestamp"))}
    ext = next((r for r in recs if r is not reg), None)
    if ext and not is_open:
        out.update(ext_px=num(ext.get("lastSalePrice")), ext_chg_pct=num(ext.get("percentageChange")), ext_ts=ext.get("lastTradeTimestamp"))
    return out


def nasdaq_bar(sym, assetclass, prev_close=None):
    """Barra diaria provisoria de la rueda que acaba de cerrar (el histórico de Nasdaq la publica recién al día siguiente).
    Sólo el cierre de la rueda regular y el volumen son confiables a esa hora: el máximo/mínimo del resumen de Nasdaq
    incluye operaciones fuera de la rueda regular (rangos de ±7% en SPY el 7-dic-2026), así que no se usa.
    Apertura = cierre anterior; máximo y mínimo = el mayor y el menor de apertura y cierre."""
    qd = nasdaq_quote(sym, assetclass)
    if not qd.get("session_closed") or not qd.get("session_date"):
        return None
    c = qd["px"]
    v = None
    try:
        u = "https://api.nasdaq.com/api/quote/%s/summary?assetclass=%s" % (urllib.parse.quote(sym), assetclass)
        sd = (((get_json(u, headers=UA_NASDAQ, timeout=15) or {}).get("data") or {}).get("summaryData")) or {}
        v = num((sd.get("ShareVolume") or {}).get("value"))
    except Exception as e:  # noqa: BLE001
        log("nasdaq summary", sym, repr(e)[:120])
    o = float(prev_close) if prev_close else c
    return {"date": qd["session_date"], "o": o, "h": max(o, c), "l": min(o, c), "c": c, "v": round(v) if v else None}


# ---------------- EE.UU., respaldo (stockanalysis) ----------------
# Comparado el 18-dic-2026 contra hist/us (Nasdaq) en las 62 especies y 250 ruedas: mismo OHLC sin ajustar por dividendos
# (diferencia máxima 0,002%), salvo el 20-abr-2026, que en Nasdaq es una barra de relleno, y barras provisorias.
SA = "https://stockanalysis.com/api"
SA_CLS = {"etf": "e", "stocks": "s"}


def et_today():
    return NOW.astimezone(ZoneInfo("America/New_York")).date().isoformat()


def sa_quote(sym, assetclass):
    """Misma forma que nasdaq_quote: precio de la rueda regular y, fuera de horario, el extendido aparte."""
    d = (get_json("%s/quotes/%s/%s" % (SA, SA_CLS[assetclass], urllib.parse.quote(sym)), headers=UA_PLAIN, timeout=15) or {}).get("data") or {}
    if num(d.get("p")) is None:
        raise ValueError("sin precio")
    closed = d.get("ms") == "closed"
    out = {"px": num(d["p"]), "chg_pct": num(d.get("cp")), "ts_src": d.get("u"), "status": d.get("ms"),
           "session_closed": closed, "session_date": d.get("td"), "src": "stockanalysis.com"}
    if closed and num(d.get("ep")) is not None:
        out.update(ext_px=num(d["ep"]), ext_chg_pct=num(d.get("ecp")), ext_ts=d.get("eu"))
    return out


def sa_hist(sym, assetclass, closed_day=None):
    """OHLC diario. La barra de hoy (hora de Nueva York) sólo entra si la rueda ya cerró (closed_day)."""
    j = get_json("%s/symbol/%s/%s/history?range=6M&period=Daily" % (SA, SA_CLS[assetclass], urllib.parse.quote(sym)), headers=UA_PLAIN, timeout=20)
    hoy, rows = et_today(), []
    for r in (j or {}).get("data") or []:
        d, c = r.get("t"), num(r.get("c"))
        if not d or c is None or d > hoy or (d == hoy and closed_day != hoy):
            continue
        v = num(r.get("v"))
        rows.append({"date": d, "o": num(r.get("o")), "h": num(r.get("h")), "l": num(r.get("l")), "c": c, "v": round(v) if v else None})
    if not rows:
        raise ValueError("sin filas")
    return sorted(rows, key=lambda r: r["date"])


def recent_only(old, new, days=10):
    """Del respaldo sólo entran las ruedas que faltan y las de los últimos días (pisa barras provisorias). El resto de la
    historia no se toca: las reglas registradas se re-simulan sobre ella."""
    if not old:
        return new
    frm = (dt.date.fromisoformat(old[-1]["date"]) - dt.timedelta(days=days)).isoformat()
    return [r for r in new if r["date"] >= frm]


# ---------------- BYMA histórico (data912) ----------------
def d912_hist(kind, sym):
    rows = get_json("%s/historical/%s/%s" % (D912, kind, urllib.parse.quote(sym)), timeout=60)
    if not isinstance(rows, list) or not rows:
        raise ValueError("sin historia")
    return [{"date": r["date"][:10], "o": r.get("o"), "h": r.get("h"), "l": r.get("l"), "c": r.get("c"), "v": r.get("v")}
            for r in rows if r.get("c") is not None][-900:]


# ---------------- tasas, crédito, volatilidad ----------------
FRED_START = "1990-01-01"  # historia larga para percentiles de 5 y 10 años y cash histórico de los backtests (RAT_20261215_1)


def fred_api(sid, desde, key):
    """API oficial de FRED (clave gratuita, secreto FRED_API_KEY del repo). Los errores no llevan la URL: la clave no puede quedar en
    el manifest ni en los logs."""
    u = "https://api.stlouisfed.org/fred/series/observations?series_id=%s&observation_start=%s&file_type=json&api_key=%s" % (sid, desde, key)
    try:
        obs = get_json(u, headers=UA_PLAIN, timeout=40).get("observations") or []
    except HostDown:
        raise
    except Exception as e:  # noqa: BLE001
        raise RuntimeError("API de FRED: %s %s" % (type(e).__name__, getattr(e, "code", ""))) from None
    return [{"date": r["date"], "v": num(r.get("value"))} for r in obs if num(r.get("value")) is not None]


def fred(sid, deep=False):
    """Con FRED_API_KEY, la API oficial; sin la clave, el CSV público, que desde el 19-dic-2026 responde 403 a GitHub (ENG_20261220_1)."""
    cosd = FRED_START if deep else (TODAY - dt.timedelta(days=500)).isoformat()
    key = os.environ.get("FRED_API_KEY", "").strip()
    if key:
        rows = fred_api(sid, cosd, key)
        if not rows:
            raise ValueError("sin datos")
        return rows
    b = get("https://fred.stlouisfed.org/graph/fredgraph.csv?id=%s&cosd=%s" % (sid, cosd), headers=UA_PLAIN, timeout=60 if deep else 25, tries=2)
    rows = []
    for r in csv.DictReader(io.StringIO(b.decode())):
        v = num(r.get(sid))
        if v is not None:
            rows.append({"date": r.get("observation_date") or r.get("DATE"), "v": v})
    if not rows:
        raise ValueError("sin datos")
    return rows


def treasury_curve(years=None, kind="daily_treasury_yield_curve"):
    """Curva del Tesoro (nominal o real par: kind daily_treasury_real_yield_curve), por año calendario."""
    rows = []
    for y in years or (TODAY.year - 1, TODAY.year):
        u = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/%d/all?"
             "type=%s&field_tdr_date_value=%d&page&_format=csv") % (y, kind, y)
        for r in csv.DictReader(io.StringIO(get(u, headers=UA_BROWSER).decode())):
            d = dt.datetime.strptime(r["Date"], "%m/%d/%Y").date().isoformat()
            rows.append({"date": d, **{k: num(v) for k, v in r.items() if k != "Date"}})
    if not rows:
        raise ValueError("sin curva")
    return sorted(rows, key=lambda r: r["date"])


def vix_hist():
    b = get("https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv", headers=UA_BROWSER)
    rows = []
    for r in csv.DictReader(io.StringIO(b.decode())):
        d = dt.datetime.strptime(r["DATE"], "%m/%d/%Y").date().isoformat()
        rows.append({"date": d, "o": num(r["OPEN"]), "h": num(r["HIGH"]), "l": num(r["LOW"]), "c": num(r["CLOSE"])})
    return rows[-900:]


def vix_live():
    return nasdaq_quote("VIX", "index")


# ---------------- Argentina (argentinadatos) ----------------
AD = "https://api.argentinadatos.com/v1"


def ad_dolares():
    rows = get_json(AD + "/cotizaciones/dolares", timeout=60)
    by = {}
    for r in rows:
        by.setdefault(r["casa"], []).append({"date": r["fecha"][:10], "compra": r.get("compra"), "venta": r.get("venta")})
    return {k: sorted(v, key=lambda r: r["date"])[-600:] for k, v in by.items()}


def ad_series(path):
    rows = get_json(AD + path, timeout=60)
    return [{"date": r["fecha"][:10], "v": r["valor"]} for r in rows if r.get("valor") is not None][-800:]


# ---------------- BCRA (API de estadísticas) ----------------
BCRA = "https://api.bcra.gob.ar/estadisticas"
# clave -> regex sobre la descripción normalizada (minúsculas, sin acentos); se elige el id más bajo que coincide
BCRA_WANT = [
    ("reservas", r"reservas internacionales"),
    ("a3500", r"tipo de cambio mayorista|a ?3500"),
    ("tasa_politica", r"tasas? de (interes de )?politica monetaria"),
    ("badlar", r"badlar.*privad"),
    ("tamar", r"tamar.*privad"),
    ("cer", r"coeficiente de estabilizacion|\bcer\b"),
    ("uva", r"unidad de valor adquisitivo|\buva\b"),
    ("infl_mensual", r"inflacion mensual"),
    ("infl_esperada_12m", r"mediana.*proximos 12 meses.*precios|inflacion esperada|expectativas? de inflacion"),
    ("base_monetaria", r"^base monetaria"),
    ("banda_inferior", r"bandas cambiarias\. limite inferior"),
    ("banda_superior", r"bandas cambiarias\. limite superior"),
    ("pases_1d", r"tasa de interes por operaciones de pases entre terceros a 1 dia"),
]


def _norm(t):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", (t or "").lower()) if unicodedata.category(c) != "Mn")


def bcra_vars():
    """Lista de variables de cada versión de la API que responda: {versión: filas}."""
    out, last = {}, None
    for ver in ("v4.0", "v3.0"):
        try:
            rows, off = [], 0
            while off < 20000:  # la lista viene paginada (1000 por página)
                j = get_json("%s/%s/monetarias?limit=1000&offset=%d" % (BCRA, ver, off), headers=UA_PLAIN, timeout=40)
                page = j.get("results") or []
                rows += page
                if len(page) < 1000:
                    break
                off += len(page)
            if rows:
                out[ver] = rows
        except Exception as e:  # noqa: BLE001
            last = e
    if not out:
        raise last or RuntimeError("sin variables")
    return out


BCRA_SKIP = ("variacion", "margen", "promedio movil")


def bcra_pick(by_ver):
    """Por clave, la primera versión (v4 antes que v3) con una variable que coincida; id más bajo."""
    out = {}
    for key, rx in BCRA_WANT:
        for ver, rows in by_ver.items():
            skip = ("margen",) if key == "infl_esperada_12m" else BCRA_SKIP  # la del REM es una "variación interanual"
            cand = [r for r in rows if re.search(rx, _norm(r.get("descripcion"))) and not any(w in _norm(r.get("descripcion")) for w in skip)]
            if cand:
                r = min(cand, key=lambda r: int(r.get("idVariable", 9999)))
                out[key] = {"id": r["idVariable"], "ver": ver, "descripcion": r.get("descripcion"), "categoria": r.get("categoria")}
                break
    return out


def bcra_series(ver, vid, days=900):
    d0 = (TODAY - dt.timedelta(days=days)).isoformat()
    j = get_json("%s/%s/monetarias/%s?desde=%s&hasta=%s&limit=3000" % (BCRA, ver, vid, d0, TODAY.isoformat()), headers=UA_PLAIN, timeout=40)
    res = j.get("results") or []
    if res and isinstance(res[0], dict) and "detalle" in res[0]:  # v4: [{idVariable, detalle: [{fecha, valor}]}]
        res = res[0]["detalle"]
    rows = [{"date": str(r["fecha"])[:10], "v": r["valor"]} for r in res if r.get("valor") is not None]
    rows.sort(key=lambda r: r["date"])
    if not rows:
        raise RuntimeError("serie vacía")
    return rows


def ad_feriados():
    """Feriados de Argentina (año actual y siguiente). Separa los feriados (sin rueda) de los días no laborables
    con fines turísticos ("puente"): en esos BYMA suele operar con negociación y liquidación diferida."""
    hard, puente = set(), set()
    for y in (TODAY.year, TODAY.year + 1):
        for r in get_json(AD + "/feriados/%d" % y, timeout=40):
            f = str(r.get("fecha", ""))
            if len(f) >= 10 and f[:4].isdigit():
                d = f[:10]
            elif len(f) == 5:  # "MM-DD"
                d = "%d-%s" % (y, f)
            else:
                continue
            tipo = str(r.get("tipo", "")).lower()
            (puente if ("puente" in tipo or "no laborable" in tipo) else hard).add(d)
    if not hard:
        raise RuntimeError("sin feriados")
    return {"feriados": sorted(hard), "no_laborables": sorted(puente)}


# ---------------- calendario económico de EE.UU. (BLS y BEA, archivos ICS públicos) ----------------
CAL_ICS = {}  # BLS bloquea pedidos automáticos (403 desde GitHub Actions, 7-dic-2026); falta una fuente: ver feedback/MAC_20261207_1


def ics_events(url, days=45):
    raw = get(url, headers={"User-Agent": "Mozilla/5.0 (compatible; mesa-trading-data/1.0; +https://github.com/gsardin74/Mesa-trading)", "Accept": "text/calendar,*/*"}, timeout=40).decode("utf-8", "replace")
    raw = re.sub(r"\r?\n[ \t]", "", raw)  # líneas continuadas
    out = []
    for ev in raw.split("BEGIN:VEVENT")[1:]:
        f = {}
        for line in ev.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                f[k.split(";")[0]] = v.strip()
        ds = f.get("DTSTART", "")
        try:
            d = dt.datetime.strptime(ds[:15], "%Y%m%dT%H%M%S") if "T" in ds else dt.datetime.strptime(ds[:8], "%Y%m%d")
        except ValueError:
            continue
        if TODAY - dt.timedelta(days=1) <= d.date() <= TODAY + dt.timedelta(days=days):
            out.append({"date": d.date().isoformat(), "time_et": d.strftime("%H:%M") if "T" in ds else None,
                        "event": html.unescape(f.get("SUMMARY", "")).replace("\\,", ",")})
    if not out:
        raise RuntimeError("sin eventos en la ventana")
    return sorted(out, key=lambda e: (e["date"], e["time_et"] or ""))


# ---------------- cripto (Binance, datos públicos de mercado) ----------------
def binance_daily(symbol, start="2017-08-17"):
    """Velas diarias de Binance spot desde start (data-api.binance.vision, sólo datos de mercado)."""
    t = int(dt.datetime.fromisoformat(start).replace(tzinfo=dt.timezone.utc).timestamp() * 1000)
    out = []
    while True:
        j = get_json("https://data-api.binance.vision/api/v3/klines?symbol=%s&interval=1d&startTime=%d&limit=1000" % (symbol, t), headers=UA_PLAIN, timeout=40)
        if not j:
            break
        for k in j:
            d = dt.datetime.fromtimestamp(k[0] / 1000, dt.timezone.utc).date()
            if d < TODAY:  # sólo velas cerradas
                out.append({"date": d.isoformat(), "o": float(k[1]), "h": float(k[2]), "l": float(k[3]), "c": float(k[4]), "v": float(k[5]),
                            "tb": float(k[9]), "n": int(k[8])})  # tb = volumen comprador agresor (taker buy), n = cantidad de operaciones
        if len(j) < 1000:
            break
        t = j[-1][0] + 86400000
        time.sleep(0.2)
    if len(out) < 300:
        raise RuntimeError("historia corta: %d velas" % len(out))
    return out


# ---------------- cripto (Kraken) ----------------
def kraken_ohlc(pair):
    since = int((NOW - dt.timedelta(days=715)).timestamp())
    j = get_json("https://api.kraken.com/0/public/OHLC?pair=%s&interval=1440&since=%d" % (pair, since))
    if j.get("error"):
        raise ValueError(j["error"])
    res = [v for k, v in j["result"].items() if k != "last"][0]
    return [{"date": dt.datetime.fromtimestamp(int(r[0]), dt.timezone.utc).date().isoformat(), "o": float(r[1]), "h": float(r[2]),
             "l": float(r[3]), "c": float(r[4]), "v": float(r[6])} for r in res]


def kraken_ticker(pairs):
    j = get_json("https://api.kraken.com/0/public/Ticker?pair=" + ",".join(pairs))
    if j.get("error"):
        raise ValueError(j["error"])
    return j["result"]


# ---------------- noticias (RSS) ----------------
NOISE = re.compile(r"/make-it/|/select/|prediction market|robinhood|motley fool|horóscopo|horoscopo|a cuánto cotiza|cotizan hoy en|price on dec|price at dec|"
                   r"dogecoin|shiba|meme coin|stocks? to buy|millionaire|retire|social security|moneyist|"
                   r"\b(husband|wife|girlfriend|boyfriend|grandmother|grandfather|in-laws?|stepson|stepdaughter|inheritance|divorce)\b", re.I)
PERSONAL = re.compile(r"^(?=.*(\b(?i:my|we|we're|we’re|our|me)\b|\bI\b|\bI[’']m\b)).*\?\s*$")  # consultorio de finanzas personales
def news(feeds):
    items, seen = [], set()
    for f in feeds:
        try:
            root = ET.fromstring(get(f["url"], headers=UA_BROWSER, timeout=30))
        except Exception as e:  # noqa: BLE001
            MANIFEST["news:" + urllib.parse.urlparse(f["url"]).netloc] = {"ok": False, "ts": STAMP, "error": repr(e)[:200]}
            continue
        host = urllib.parse.urlparse(f["url"]).netloc
        n = 0
        for it in root.iter("item"):
            title = html.unescape((it.findtext("title") or "").strip())
            link = (it.findtext("link") or "").strip()
            src = it.find("source")
            src_name = (src.text or "").strip() if src is not None and src.text else host.replace("www.", "").replace("feeds.content.dowjones.io", "marketwatch.com")
            if " - " in title and src is not None:  # Google News agrega " - Medio" al final
                title = title.rsplit(" - ", 1)[0].strip()
            pub = it.findtext("pubDate")
            try:
                ts = email.utils.parsedate_to_datetime(pub).astimezone(dt.timezone.utc)
            except Exception:  # noqa: BLE001
                ts = NOW
            key = re.sub(r"\W+", " ", title.lower())[:80]
            if not title or not link.startswith("https://") or key in seen or (NOW - ts).days > 3 or NOISE.search(title + " " + link + " " + src_name) or PERSONAL.search(title):
                continue
            seen.add(key)
            items.append({"ts": ts.replace(microsecond=0).isoformat().replace("+00:00", "Z"), "title": title[:220], "source": src_name[:60],
                          "url": link, "region": f["region"]})
            n += 1
        MANIFEST["news:" + host + ":" + f["region"]] = {"ok": True, "ts": STAMP, "n": n}
    items.sort(key=lambda x: x["ts"], reverse=True)
    out, per = [], {}
    for x in items:  # tope por región para que no domine una sola fuente
        if per.get(x["region"], 0) < 15:
            out.append(x)
            per[x["region"]] = per.get(x["region"], 0) + 1
    return out


# ---------------- armado ----------------
def last_two(rows, key="c"):
    v = [r for r in rows if r.get(key) not in (None, "")]
    if not v:
        return None, None, None
    a = float(v[-1][key])
    b = float(v[-2][key]) if len(v) > 1 else None
    return a, (round((a / b - 1) * 100, 3) if b else None), v[-1]["date"]


def a3500_20r(rows, feriados, no_laborables=(), n=20):
    """Freno (d) del carry: variación del A3500 en n ruedas (AR_20261211_2, aprobada por Gastón el 15-dic-2026). El día base es el
    n-ésimo día hábil hacia atrás desde el último dato (lunes a viernes, sin feriados ni días no laborables: esos días no hay
    rueda de cambios); si el A3500 de ese día no está publicado, se usa el último anterior."""
    v = {r["date"]: float(r["v"]) for r in rows if r.get("v") not in (None, "")}
    if not v:
        return None
    last, off = max(v), set(feriados or []) | set(no_laborables or [])
    d, k = dt.date.fromisoformat(last), 0
    while k < n:
        d -= dt.timedelta(days=1)
        if d.weekday() < 5 and d.isoformat() not in off:
            k += 1
    prev = [x for x in v if x <= d.isoformat()]
    if not prev:
        return None
    b = max(prev)
    return {"chg_pct": round((v[last] / v[b] - 1) * 100, 3), "date": last, "base_objetivo": d.isoformat(), "base_date": b, "base_px": v[b]}


CHG_MISMATCH = []  # variaciones del proveedor que no concilian con los cierres de la capa de datos (esta corrida)


def own_chg(sym, px, chg, session_date, bars, tol=0.1):
    """Variación contra el cierre anterior de hist/us. Si la del proveedor difiere en más de tol puntos (p. ej. porque ajusta el cierre
    previo por el dividendo del día), devuelve la propia y anota el caso; si no, deja la del proveedor (BO_20261218_2)."""
    prev = [r for r in bars if r.get("c") not in (None, "") and session_date and r["date"] < session_date]
    if not prev or chg is None or not px:
        return chg, None
    c0, d = float(prev[-1]["c"]), dt.date.fromisoformat(prev[-1]["date"])
    mine = round((float(px) / c0 - 1) * 100, 3)
    if abs(mine - float(chg)) <= tol:
        return chg, None
    impl = float(px) / (1 + float(chg) / 100)
    rec = {"symbol": sym, "date": session_date, "chg_cierres_pct": mine, "chg_proveedor_pct": float(chg), "cierre_previo": c0,
           "cierre_previo_proveedor": round(impl, 4), "diferencia_usd": round(c0 - impl, 4)}
    d += dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    if d.isoformat() != session_date:  # feriado o una rueda que falta en la historia: no se puede decir cuál es la correcta
        CHG_MISMATCH.append(dict(rec, nota="hay días hábiles entre el último cierre y la rueda: se publica la del proveedor"))
        return chg, None
    CHG_MISMATCH.append(dict(rec, nota="se publica la de los cierres (sólo precio); si la diferencia es positiva y chica, el proveedor descontó un dividendo del cierre previo"))
    return mine, float(chg)


def us_src(out, sym):
    """De dónde salió la última barra de hist/us."""
    return ((rjson(out, "hist/us_meta.json", {}) or {}).get(sym) or {}).get("src") or "nasdaq.com"


def build_latest(out, q, extra):
    L = {}

    def put(key, px, chg=None, ccy=None, src=None, date=None, unit=None):
        if px is None:
            return
        L[key] = {k: v for k, v in {"px": round(float(px), 6), "chg_pct": chg, "ccy": ccy, "src": src, "date": date, "unit": unit}.items() if v is not None}
        if unit and str(unit).startswith("%") and chg not in (None, 0) and float(px):  # tasas: la variación en pb, no relativa
            prev = float(px) / (1 + chg / 100)
            L[key]["chg_bp"] = round((float(px) - prev) * 100, 1)
            del L[key]["chg_pct"]

    # EE.UU.: ETFs y acciones (cotización Nasdaq en vivo si hay; si no, último cierre)
    for sym, qd in (extra.get("us_quotes") or {}).items():
        src = qd.get("src") or "nasdaq.com"
        ch_, prov_ = own_chg(sym, qd["px"], qd.get("chg_pct"), qd.get("session_date"), rcsv(out, "hist/us/%s.csv" % sym)[-10:])
        put(sym, qd["px"], ch_, "USD", src + " (cierre)" if qd.get("session_closed") else src)
        if prov_ is not None:
            L[sym]["chg_proveedor_pct"] = prov_
        if qd.get("ts_src"):
            L[sym]["ts_src"] = str(qd["ts_src"])[:40]
        if qd.get("ext_px") is not None:
            L[sym]["ext_px"] = qd["ext_px"]
            if qd.get("ext_chg_pct") is not None:
                L[sym]["ext_chg_pct"] = qd["ext_chg_pct"]
            L[sym]["ext_ts"] = str(qd.get("ext_ts") or "")[:40]
    for sym in ("SPY", "QQQ", "IWM", "DIA", "EEM", "GLD", "SLV", "USO", "TLT", "HYG", "UUP", "IBIT"):
        if sym not in L:
            c, ch, d = last_two(rcsv(out, "hist/us/%s.csv" % sym))
            put(sym, c, ch, "USD", us_src(out, sym) + " (cierre)", d)
    us = (q or {}).get("usa_stocks") or {}
    for sym in ("MSFT", "AAPL", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "MELI"):
        r = us.get(sym)
        if r and r.get("c"):
            put(sym, r["c"], r.get("pct_change"), "USD", "data912 usa_stocks")
    # VIX: el dato más nuevo entre el histórico de CBOE (cierre) y FRED VIXCLS (respaldo); manifest.lagging avisa si queda atrás
    cands = []
    c, ch, d = last_two(rcsv(out, "hist/vix.csv"))
    if c is not None:
        cands.append((d, 2, c, ch, "cboe.com (cierre)"))
    fv = [r for r in rcsv(out, "hist/fred/VIXCLS.csv") if r.get("v") not in (None, "")]
    if fv:
        cands.append((fv[-1]["date"], 0, float(fv[-1]["v"]), round((float(fv[-1]["v"]) / float(fv[-2]["v"]) - 1) * 100, 3) if len(fv) > 1 else None, "FRED VIXCLS"))
    if cands:
        d, _, c, ch, src = max(cands)
        put("VIX", c, ch, "pts", src, d)
    fmap = {"UST3M": "DGS3MO", "UST2Y": "DGS2", "UST10Y": "DGS10", "UST30Y": "DGS30", "REAL10Y": "DFII10", "BE10Y": "T10YIE",
            "HY_OAS": "BAMLH0A0HYM2", "IG_OAS": "BAMLC0A0CM", "USD_BROAD": "DTWEXBGS", "WTI": "DCOILWTICO", "SOFR": "SOFR"}
    for k, sid in fmap.items():
        rows = rcsv(out, "hist/fred/%s.csv" % sid)
        if rows:
            a = float(rows[-1]["v"])
            b = float(rows[-2]["v"]) if len(rows) > 1 else None
            unit = "pb" if k.endswith("OAS") else ("%" if k.startswith(("UST", "REAL", "BE", "SOFR")) else None)
            chg_bp = round((a - b) * 100, 1) if b is not None and unit == "%" else (round((a - b) * 100, 1) if b is not None and unit == "pb" else None)
            put(k, a * 100 if unit == "pb" else a, None, None, "FRED " + sid, rows[-1]["date"], unit)
            if chg_bp is not None:
                L[k]["chg_bp"] = chg_bp
            elif b:
                L[k]["chg_pct"] = round((a / b - 1) * 100, 3)
    tc = rcsv(out, "hist/ust_curve.csv")
    if tc:  # la curva del Tesoro sale el mismo día; pisa a FRED si es más nueva
        last = tc[-1]
        prev = tc[-2] if len(tc) > 1 else None
        for k, col in (("UST3M", "3 Mo"), ("UST2Y", "2 Yr"), ("UST10Y", "10 Yr"), ("UST30Y", "30 Yr")):
            if last.get(col) and (k not in L or last["date"] >= L[k].get("date", "")):
                put(k, float(last[col]), None, None, "treasury.gov", last["date"], "%")
                if prev and prev.get(col):
                    L[k]["chg_bp"] = round((float(last[col]) - float(prev[col])) * 100, 1)
    # tasa real par del Tesoro (misma serie que FRED DFII10, sin el rezago) y breakeven = nominal − real de la misma fecha
    rc = rcsv(out, "hist/ust_real_curve.csv")
    c10 = next((k for k in (rc[-1] if rc else {}) if k and k.strip().upper() in ("10 YR", "10 YEAR", "10 YRS")), None)
    rc10 = [r for r in rc if c10 and r.get(c10) not in (None, "")]
    if rc10 and rc10[-1]["date"] >= (L.get("REAL10Y") or {}).get("date", ""):
        a, d = float(rc10[-1][c10]), rc10[-1]["date"]
        put("REAL10Y", a, None, None, "treasury.gov (real par)", d, "%")
        if len(rc10) > 1:
            L["REAL10Y"]["chg_bp"] = round((a - float(rc10[-2][c10])) * 100, 1)
        nom = {r["date"]: r.get("10 Yr") for r in tc if r.get("10 Yr")}
        if nom.get(d):
            put("BE10Y", float(nom[d]) - a, None, None, "calculado: nominal − real par del Tesoro, misma fecha", d, "%")
            prev = [r for r in rc10 if r["date"] < d and nom.get(r["date"])]
            if prev:
                L["BE10Y"]["chg_bp"] = round((float(nom[d]) - a - (float(nom[prev[-1]["date"]]) - float(prev[-1][c10]))) * 100, 1)
    # prima por plazo del 10 años (Kim-Wright, Fed Board vía FRED; sale con ~1 semana de rezago)
    tp = rcsv(out, "hist/fred/THREEFYTP10.csv")
    if tp:
        put("TERM_PREMIUM_10Y", float(tp[-1]["v"]), None, None, "FRED THREEFYTP10 (Kim-Wright)", tp[-1]["date"], "%")
        if len(tp) > 1:
            L["TERM_PREMIUM_10Y"]["chg_bp"] = round((float(tp[-1]["v"]) - float(tp[-2]["v"])) * 100, 1)
    # volatilidad realizada del 10 años en pb anualizados (referencia en lugar del MOVE, que no tiene fuente libre)
    if tc and len(tc) > 30:
        ys = [(r["date"], float(r["10 Yr"])) for r in tc if r.get("10 Yr")]
        d = [(ys[i][0], (ys[i][1] - ys[i - 1][1]) * 100) for i in range(1, len(ys))]

        def rv(xs):
            m = sum(xs) / len(xs)
            return (sum((x - m) ** 2 for x in xs) / (len(xs) - 1)) ** 0.5 * 252 ** 0.5
        roll = [rv([x for _, x in d[i - 20:i]]) for i in range(20, len(d) + 1)]
        if roll:
            last = roll[-1]
            yr = roll[-252:]
            put("UST10Y_RVOL20", round(last, 1), None, None, "calculado (treasury.gov, 20 ruedas)", d[-1][0], "pb anual")
            L["UST10Y_RVOL20"]["pctl_1y"] = round(100 * sum(1 for x in yr if x <= last) / len(yr))
            L["UST10Y_RVOL20"]["rvol60"] = round(rv([x for _, x in d[-60:]]), 1) if len(d) >= 60 else None
            if len(roll) > 1:
                L["UST10Y_RVOL20"]["chg_bp"] = round(last - roll[-2], 1)
    # percentiles y rangos de 5 y 10 años (con la historia larga de FRED y del Tesoro)
    def hist_of(key):
        if key == "UST10Y":
            return [(r["date"], float(r["10 Yr"])) for r in tc if r.get("10 Yr")] or [(r["date"], float(r["v"])) for r in rcsv(out, "hist/fred/DGS10.csv")]
        if key == "REAL10Y":
            return [(r["date"], float(r["v"])) for r in rcsv(out, "hist/fred/DFII10.csv")]
        sid = {"BE10Y": "T10YIE", "TERM_PREMIUM_10Y": "THREEFYTP10", "HY_OAS": "BAMLH0A0HYM2", "IG_OAS": "BAMLC0A0CM"}[key]
        return [(r["date"], float(r["v"]) * (100 if key.endswith("OAS") else 1)) for r in rcsv(out, "hist/fred/%s.csv" % sid)]
    for key in ("UST10Y", "REAL10Y", "BE10Y", "TERM_PREMIUM_10Y", "HY_OAS", "IG_OAS"):
        if key not in L:
            continue
        hs = hist_of(key)
        x = L[key]["px"]
        for yrs_, tag in ((5, "5y"), (10, "10y")):
            lim_ = (TODAY - dt.timedelta(days=int(365.25 * yrs_))).isoformat()
            w_ = [v for d_, v in hs if d_ >= lim_]
            if hs and hs[0][0] <= lim_ and len(w_) > 200:
                L[key]["pctl_" + tag] = round(100 * sum(1 for v in w_ if v <= x) / len(w_))
                L[key]["min_" + tag], L[key]["max_" + tag] = round(min(w_), 2), round(max(w_), 2)
            else:
                L[key]["pctl_" + tag] = None  # la serie no cubre la ventana (p. ej. ICE BofA en FRED trae ~3 años)
    # petróleo: proxy diario = último WTI de FRED × variación de USO desde esa fecha (FRED sale con 2 a 3 ruedas de rezago)
    wti = rcsv(out, "hist/fred/DCOILWTICO.csv")
    uso = {r["date"]: float(r["c"]) for r in rcsv(out, "hist/us/USO.csv") if r.get("c")}
    ud = sorted(uso)
    if wti and uso:
        d0, w0 = wti[-1]["date"], float(wti[-1]["v"])
        base = [d_ for d_ in ud if d_ <= d0]
        if base and ud[-1] > d0:
            px_ = w0 * uso[ud[-1]] / uso[base[-1]]
            put("WTI_PROXY", round(px_, 2), round((uso[ud[-1]] / uso[ud[-2]] - 1) * 100, 3) if len(ud) > 1 else None, "USD",
                "proxy: WTI de FRED del %s × variación de USO (nasdaq.com)" % d0, ud[-1])
    br = rcsv(out, "hist/fred/DCOILBRENTEU.csv")
    if br:
        put("BRENT", float(br[-1]["v"]), round((float(br[-1]["v"]) / float(br[-2]["v"]) - 1) * 100, 3) if len(br) > 1 else None, "USD", "FRED DCOILBRENTEU", br[-1]["date"])
        # FRED publica el Brent con una semana de rezago: proxy con la variación de USO, como WTI_PROXY (MAC_20261223_2)
        b_ = [d_ for d_ in ud if d_ <= br[-1]["date"]] if ud else []
        if b_ and ud[-1] > br[-1]["date"]:
            put("BRENT_PROXY", round(float(br[-1]["v"]) * uso[ud[-1]] / uso[b_[-1]], 2), round((uso[ud[-1]] / uso[ud[-2]] - 1) * 100, 3) if len(ud) > 1 else None, "USD",
                "proxy: Brent de FRED del %s × variación de USO (petróleo de EE.UU.: no capta cambios de la brecha Brent-WTI)" % br[-1]["date"], ud[-1])
    pe = rcsv(out, "hist/sp500_fwd_pe.csv")  # semanal: lo escribe pipeline/fundamentales.py (RAT_20261222_1)
    if pe:
        put("SP500_FWD_PE", float(pe[-1]["fwd_pe"]), None, None, "FactSet Earnings Insight: P/E sobre BPA forward 12 meses, precio del %s" % pe[-1]["base"], pe[-1]["date"], unit="x")
    # Argentina
    for k, v in mep_ccl(q).items():
        put(k, v["px"], None, "ARS", v["src"])
    dol = extra.get("dolares") or {}
    for k, casa in (("OFICIAL", "oficial"), ("MAYORISTA", "mayorista"), ("BLUE", "blue")):
        rows = dol.get(casa) or []
        if rows:
            c, ch, d = last_two([{"date": r["date"], "c": r["venta"]} for r in rows])
            put(k, c, ch, "ARS", "argentinadatos " + casa, d)
    if "MEP" not in L and dol.get("bolsa"):
        c, ch, d = last_two([{"date": r["date"], "c": r["venta"]} for r in dol["bolsa"]])
        put("MEP", c, ch, "ARS", "argentinadatos bolsa", d)
    if "MEP" in L and "OFICIAL" in L:
        put("BRECHA_MEP_PCT", (L["MEP"]["px"] / L["OFICIAL"]["px"] - 1) * 100, None, None, "calculado", unit="%")
    if "MEP" in L and "CCL" in L:
        put("CANJE_PCT", (L["CCL"]["px"] / L["MEP"]["px"] - 1) * 100, None, None, "calculado", unit="%")
    rp = rcsv(out, "hist/riesgo_pais.csv")
    if rp:
        a = float(rp[-1]["v"])
        b = float(rp[-2]["v"]) if len(rp) > 1 else None
        put("RIESGO_PAIS", a, None, None, "argentinadatos", rp[-1]["date"], "pb")
        if b is not None:
            L["RIESGO_PAIS"]["chg_bp"] = round(a - b, 1)
    inf = rcsv(out, "hist/inflacion_mensual.csv")
    if inf:
        put("INFLACION_MENSUAL", float(inf[-1]["v"]), None, None, "argentinadatos (INDEC)", inf[-1]["date"], "%")
    infa = rcsv(out, "hist/inflacion_interanual.csv")
    if infa:
        put("INFLACION_INTERANUAL", float(infa[-1]["v"]), None, None, "argentinadatos (INDEC)", infa[-1]["date"], "%")
    for key, name, unit in (("a3500", "A3500", None), ("tamar", "TAMAR", "% TNA"), ("badlar", "BADLAR", "% TNA"), ("tasa_politica", "TASA_POLITICA", "% TNA"),
                            ("reservas", "RESERVAS_BCRA", "USD mm"), ("cer", "CER", None), ("infl_esperada_12m", "INFL_ESPERADA_12M", "%"),
                            ("banda_inferior", "BANDA_INFERIOR", None), ("banda_superior", "BANDA_SUPERIOR", None), ("pases_1d", "PASES_1D", "% TNA")):
        ser = rcsv(out, "hist/bcra/%s.csv" % key)
        if ser and ser[-1]["date"] < (TODAY - dt.timedelta(days=62 if key == "infl_esperada_12m" else 45)).isoformat():
            ser = None  # serie discontinuada o vieja (p. ej. la tasa de política, sin datos desde jul-2025)
        if ser:
            a = float(ser[-1]["v"])
            ch = (a / float(ser[-2]["v"]) - 1) * 100 if len(ser) > 1 and float(ser[-2]["v"]) else None
            put(name, a, ch, "ARS" if name == "A3500" else None, "BCRA API", ser[-1]["date"], unit)
    nl = (rjson(out, "hist/no_laborables_ar.json", {}) or {}).get("dates") or []
    a20 = a3500_20r(rcsv(out, "hist/bcra/a3500.csv"), rjson(out, "hist/feriados_ar.json", []) or [], nl)
    if a20:
        put("A3500_CHG_20R", a20["chg_pct"], None, None, "calculado (BCRA A3500, 20 ruedas hábiles; charter sección 14)", a20["date"], "%")
        L["A3500_CHG_20R"].update({k: a20[k] for k in ("base_date", "base_objetivo", "base_px")})
    b = (q or {}).get("ar_bonds") or {}
    for sym in ("AL30D", "GD30D", "GD35D", "GD41D", "AE38D", "GD46D"):
        r = b.get(sym)
        if r and r.get("c"):
            put(sym, r["c"], r.get("pct_change"), "USD", "data912 arg_bonds")
    st = (q or {}).get("ar_stocks") or {}
    panel = [s for s in ("GGAL", "YPFD", "PAMP", "BMA", "TXAR", "ALUA", "CEPU", "TGSU2", "LOMA", "SUPV", "BBAR", "EDN", "CRES", "COME", "TECO2", "TRAN", "VALO", "IRSA", "METR", "TGNO4", "BYMA", "MIRG", "CVH", "HARG") if s in st]
    for sym in ("GGAL", "YPFD", "PAMP", "BMA", "TXAR", "VIST"):
        r = st.get(sym)
        if r and r.get("c"):
            put(sym, r["c"], r.get("pct_change"), "ARS", "data912 arg_stocks")
    chg = [st[s]["pct_change"] for s in panel if st[s].get("pct_change") is not None]
    if chg:
        put("PANEL_LIDER_CHG", sum(chg) / len(chg), None, None, "promedio simple panel líder", unit="%")
        L["PANEL_LIDER_CHG"]["breadth_up"] = sum(1 for x in chg if x > 0)
        L["PANEL_LIDER_CHG"]["n"] = len(chg)
    adr = (q or {}).get("usa_adrs") or {}
    for sym in ("GGAL", "YPF", "PAM", "BMA", "VIST"):
        r = adr.get(sym) or us.get(sym)
        if r and r.get("c"):
            put("ADR_" + sym, r["c"], r.get("pct_change"), "USD", "data912 usa_adrs")
    # cripto
    for k, t in (extra.get("crypto_ticker") or {}).items():
        put(k, t["px"], t.get("chg_pct"), "USD", "kraken.com")
    return {"asof": STAMP, "items": L}


def engine_prices(out, q, latest, uni):
    """prices.json con el formato del motor: OHLC de las historias + cierres diarios archivados del resto de BYMA."""
    items = {}

    def add(key, rows, ccy, src, n=40):
        rr = [{k: (float(r[k]) if r.get(k) not in (None, "") else None) for k in ("o", "h", "l", "c")} | {"date": r["date"]} for r in rows[-n:]]
        rr = [{k: v for k, v in r.items() if v is not None} for r in rr if r.get("c")]
        if rr:
            items[key] = {"ccy": ccy, "source": src, "closes": rr}

    pv = PROV_INFO or {}
    fijos = uni["us_etfs"] + uni["us_stocks"]
    amp = {k: v for k, v in (rjson(out, "hist/ampliado_meta.json", {}) or {}).items() if not k.startswith("_")}  # universo ampliado (pipeline/ampliado.py)
    for sym in fijos + sorted(k for k in amp if k not in fijos and os.path.exists(os.path.join(out, "hist/us/%s.csv" % k))):
        add(sym + ".US", rcsv(out, "hist/us/%s.csv" % sym), "USD", ((amp[sym].get("src") or "ampliado") if sym in amp and sym not in fijos else us_src(out, sym)) + " OHLC")
        if sym in (pv.get("symbols") or []) and sym + ".US" in items:
            for r in items[sym + ".US"]["closes"]:
                if r["date"] == pv.get("date"):
                    r["provisional"] = True  # sólo marca el NAV: el motor no la usa para fills ni salidas
    for f in sorted(os.listdir(os.path.join(out, "hist/ar"))) if os.path.isdir(os.path.join(out, "hist/ar")) else []:
        sym = f[:-4]
        ccy = "USD" if (sym.endswith(("D", "C")) and sym[:-1] in (uni["ar_bonds"] + [x[:-1] for x in uni["ar_bonds"]])) else "ARS"
        meta = rjson(out, "hist/ar_meta.json", {}).get(sym, {})
        add(sym, rcsv(out, "hist/ar/" + f), meta.get("ccy", ccy), meta.get("src", "data912 OHLC"))
    for k in ["BTC", "ETH", "SOL"] + sorted(k for k in amp if os.path.exists(os.path.join(out, "hist/crypto/%s.csv" % k))):
        add(k, rcsv(out, "hist/crypto/%s.csv" % k), "USD", ((rjson(out, "hist/crypto_meta.json", {}) or {}).get(k) or {}).get("src", "Kraken OHLC"))
    # cierres diarios archivados (sin OHLC) para todo lo demás de BYMA
    arch_dir = os.path.join(out, "closes")
    files = sorted(os.listdir(arch_dir))[-15:] if os.path.isdir(arch_dir) else []
    for f in files:
        day = f[:-5]
        for sym, rec in (rjson(out, "closes/" + f, {}).get("px") or {}).items():
            if sym in items:
                continue
            items.setdefault("__tmp_" + sym, {"ccy": rec[2], "source": "data912 /live (cierre archivado)", "closes": []})["closes"].append({"date": day, "c": rec[0]})
    for k in [k for k in items if k.startswith("__tmp_")]:
        items[k[6:]] = items.pop(k)
    # BYMA: si la rueda de hoy terminó (archivo de cierres de hoy) y /historical todavía no trae la barra, se agrega una
    # barra provisoria con el cierre del día (sin apertura, máximo ni mínimo) que la completa siguiente reemplaza
    global AR_PROV_INFO
    archs = [(f[:-5], (rjson(out, "closes/" + f, {}) or {}).get("px") or {}) for f in files[-5:]]  # últimas ruedas archivadas
    ar_prov = {}
    for sym in sorted(f[:-4] for f in os.listdir(os.path.join(out, "hist/ar"))) if archs and os.path.isdir(os.path.join(out, "hist/ar")) else []:
        it = items.get(sym)
        if not it or not it["closes"]:
            continue
        for day, arch in archs:
            rec = arch.get(sym)
            if rec and rec[0] and (rec[1] or 0) > 0 and day > it["closes"][-1]["date"]:
                it["closes"].append({"date": day, "c": float(rec[0]), "provisional": True})
                ar_prov.setdefault(day, []).append(sym)
    AR_PROV_INFO = {"dates": {d: len(v) for d, v in sorted(ar_prov.items())}, "n": sum(len(v) for v in ar_prov.values()),
                    "symbols": sorted({s_ for v in ar_prov.values() for s_ in v}),
                    "nota": "cierre de data912 /live archivado (sin apertura, máximo ni mínimo) para ruedas que /historical todavía no publicaba; marca el NAV, sin fills ni salidas; la completa siguiente la reemplaza por la oficial cuando llega"} if ar_prov else None
    mep_hist = rcsv(out, "hist/mep.csv")
    mep_by = {r["date"]: float(r["mep"]) for r in mep_hist[-40:] if r.get("mep")}
    for day, arch in archs:  # MEP de las ruedas sin barra oficial de AL30/AL30D, con los cierres archivados
        if day not in mep_by and (arch.get("AL30") or [0])[0] and (arch.get("AL30D") or [0])[0]:
            mep_by[day] = round(float(arch["AL30"][0]) / float(arch["AL30D"][0]), 4)
    mep = (latest["items"].get("MEP") or {}).get("px")
    return {"asof": TODAY.isoformat(), "generated_at": STAMP, "mep": {"value": mep, "source": (latest["items"].get("MEP") or {}).get("src")},
            "mep_by_date": mep_by, "items": items,
            "dividends": {s_ + ".US": v for s_, v in (rjson(out, "hist/us_dividends.json", {}) or {}).items()},  # referencias con dividendos (motor 2.0)
            "cortes": {s_: [x for x in v if (TODAY - dt.timedelta(days=30)).isoformat() <= x["ex"] <= (TODAY + dt.timedelta(days=400)).isoformat()]
                       for s_, v in ((rjson(out, "hist/ar_cortes.json", {}) or {}).get("items") or {}).items() if s_ in items},  # validate avisa el corte (motor 2.1)
            "_doc": "Claves: BYMA con su símbolo (GGAL, AL30D, SPYD); EE.UU. con sufijo .US (SPY.US); cripto BTC/ETH/SOL. CEDEAR D derivado = ARS / MEP del día."}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["live", "full"], default="live")
    ap.add_argument("--out", required=True)
    ap.add_argument("--universe", default=os.path.join(os.path.dirname(__file__), "universe.json"))
    a = ap.parse_args()
    out = a.out
    uni = json.load(open(a.universe))
    prev_manifest = rjson(out, "manifest.json", {}) or {}
    extra = {}

    q = fetch_live(out)
    # FX y cripto en vivo
    kt = source("kraken_ticker", kraken_ticker, list(uni["crypto"].values()))
    if kt:
        cx = {}
        for k, pair in uni["crypto"].items():
            t = next((v for kk, v in kt.items() if pair[:3] in kk or kk.startswith(("X" + pair[:3], pair[:3]))), None)
            if t:
                last, opn = float(t["c"][0]), float(t["o"])
                cx[k] = {"px": last, "chg_pct": round((last / opn - 1) * 100, 3) if opn else None}
        extra["crypto_ticker"] = cx
    extra["vix_live"] = None  # Nasdaq no publica el índice VIX ('sin precio') y CBOE niega la cotización diferida desde GitHub (403)
    usq = {}
    for sym in ("SPY", "QQQ", "IWM", "DIA", "GLD", "TLT", "USO", "HYG", "EEM", "UUP", "IBIT", "SLV"):
        r = source("nasdaq_quote:" + sym, nasdaq_quote, sym, "etf") or source("sa_quote:" + sym, sa_quote, sym, "etf")
        if r:
            usq[sym] = r
    extra["us_quotes"] = usq
    dol = source("ad_dolares", ad_dolares) if a.mode == "full" else None
    if dol:
        wjson(out, "hist/dolares.json", dol)
    else:
        dol = rjson(out, "hist/dolares.json", {})
    extra["dolares"] = dol

    if a.mode == "full":
        # EE.UU. OHLC
        usmeta = rjson(out, "hist/us_meta.json", {}) or {}

        def yrs(s):  # una vez, historia larga (hasta 16 años); después, incremental
            if not (usmeta.get(s) or {}).get("deep"):
                usmeta[s] = {"deep": TODAY.isoformat()}
                return 16
            return 0.3 if len(rcsv(out, "hist/us/%s.csv" % s)) >= 250 else 16
        official = {}  # última fecha que trajo el histórico de Nasdaq en esta corrida
        spyq = usq.get("SPY") or {}
        closed_day = spyq.get("session_date") if spyq.get("session_closed") else None
        prov = {}  # barras de la rueda que acaba de cerrar: marcan el NAV; la completa siguiente las confirma
        us_list = [(s_, "etf") for s_ in uni["us_etfs"]] + [(s_, "stocks") for s_ in uni["us_stocks"]]
        for sym, cls_ in us_list:
            old_ = rcsv(out, "hist/us/%s.csv" % sym)
            rows, src_ = source("nasdaq_hist:" + sym, nasdaq_hist, sym, cls_, yrs(sym)), "nasdaq.com"
            if not rows:
                rows, src_ = source("sa_hist:" + sym, sa_hist, sym, cls_, closed_day), "stockanalysis.com"
                rows = recent_only(old_, rows) if rows else rows
                if rows and rows[-1]["date"] == et_today():
                    prov[sym] = rows[-1]["date"]
                time.sleep(0.15)
            if rows:
                official[sym] = rows[-1]["date"]
                usmeta[sym]["src"] = src_
                wcsv(out, "hist/us/%s.csv" % sym, merge_hist(old_, rows, 4200), ["date", "o", "h", "l", "c", "v"])
        wjson(out, "hist/us_meta.json", usmeta)
        # barra provisoria de la rueda que acaba de cerrar: el histórico de Nasdaq la publica al día siguiente
        sd_ = spyq.get("session_date")
        if spyq.get("session_closed") and sd_:
            for sym, cls_ in us_list:
                rows_ = rcsv(out, "hist/us/%s.csv" % sym)
                last = rows_[-1].get("date", "") if rows_ else ""
                if sym in official:
                    if official[sym] >= sd_:
                        continue  # el histórico ya trae la rueda: barra oficial
                    base = [r for r in rows_ if r.get("date", "") < sd_]  # descarta una provisoria anterior de la misma rueda
                elif last < sd_:
                    base = rows_  # el histórico falló hoy: sólo se agrega si falta la fecha
                else:
                    continue
                b = source("nasdaq_bar:" + sym, nasdaq_bar, sym, cls_, num((base or [{}])[-1].get("c")))
                time.sleep(0.15)
                if not b:  # Nasdaq no la dio: la de esa fecha en el respaldo
                    b = next((r for r in source("sa_hist:" + sym, sa_hist, sym, cls_, closed_day) or [] if r["date"] == sd_), None)
                if b and b["date"] == sd_ and (not base or b["date"] > base[-1]["date"]):
                    wcsv(out, "hist/us/%s.csv" % sym, merge_hist(base, [b], 4200), ["date", "o", "h", "l", "c", "v"])
                    prov[sym] = b["date"]
        global PROV_INFO
        PROV_INFO = {"date": spyq.get("session_date"), "n": len(prov), "symbols": sorted(prov),
                     "nota": "barra de la rueda del día con el cierre y el volumen; de Nasdaq: apertura = cierre anterior y máximo/mínimo = apertura/cierre (sin dato confiable); del respaldo stockanalysis: OHLC del día; la completa siguiente la reemplaza por la oficial"} if prov else None
        ap_ = ((rjson(out, "hist/ampliado_meta.json", {}) or {}).get("_estado") or {}).get("provisorias")
        PROV_INFO = sumar_provisorias(PROV_INFO, ap_)
        # BYMA OHLC (fijos + dinámicos por volumen)
        meta = {}
        ar_list = [("stocks", s) for s in uni["ar_stocks"]] + [("bonds", s) for s in uni["ar_bonds"]]
        dyn = uni["ar_dynamic"]
        if q.get("ar_notes") and dyn.get("notes_all"):
            ar_list += [("bonds", s) for s in q["ar_notes"]]
        if q.get("ar_corp"):
            top = sorted(q["ar_corp"].values(), key=lambda r: -(r.get("v") or 0))[: dyn.get("corp_top", 15)]
            ar_list += [("bonds", r["symbol"]) for r in top]
        if q.get("ar_bonds"):
            top = sorted(q["ar_bonds"].values(), key=lambda r: -(r.get("v") or 0))[: dyn.get("bonds_extra_top", 10)]
            ar_list += [("bonds", r["symbol"]) for r in top]
        ced_d = []
        if q.get("ar_cedears"):
            ds = [r for r in q["ar_cedears"].values() if r["symbol"].endswith("D") and r["symbol"][:-1] in q["ar_cedears"]]
            ced_d = [r["symbol"] for r in sorted(ds, key=lambda r: -((r.get("v") or 0) * (r.get("c") or 0)))[: dyn.get("cedears_top_d", 40)]]
            # una especie D que ya tiene historia se sigue actualizando aunque salga del top por volumen: si no, su OHLC se
            # congela (21 CEDEARs quedaron en el 7-dic) y una posición en ella se queda sin barras para fills y stops
            seguidas = sorted(s_ for s_, m_ in (rjson(out, "hist/ar_meta.json", {}) or {}).items()
                              if m_.get("kind") == "cedears_d_derivado" and s_ in q["ar_cedears"] and s_ not in ced_d)
            ced_d += seguidas
            ced_d = [s_ for s_ in ced_d if es_especie_d(s_, q["ar_cedears"], ((mep_ccl(q) or {}).get("MEP") or {}).get("px"))]
            ar_list += [("cedears", s[:-1]) for s in ced_d]
        seen = set()
        splits = (uni.get("corporate_actions") or {}).get("splits") or {}
        for kind, sym in ar_list:
            if (kind, sym) in seen:
                continue
            seen.add((kind, sym))
            rows = source("d912_hist:%s/%s" % (kind, sym), d912_hist, kind, sym)
            time.sleep(0.15)
            if rows:
                merged = adjust_splits(merge_hist(rcsv(out, "hist/ar/%s.csv" % sym), rows), splits.get(sym, []))
                if kind == "cedears":  # un cambio de ratio 3:1 no llega al umbral de 4x: umbral 1,8x y cruce con el subyacente
                    ref = {r["date"]: float(r["c"]) for r in rcsv(out, "hist/us/%s.csv" % sym) if r.get("c")}
                    flag_jumps(sym, merged, 1 / 1.8, 1.8, ref)
                else:
                    flag_jumps(sym, merged)
                wcsv(out, "hist/ar/%s.csv" % sym, merged, ["date", "o", "h", "l", "c", "v"])
                pool = set(q.get("ar_bonds") or {}) | set(q.get("ar_corp") or {}) | set(uni["ar_bonds"])
                meta[sym] = {"kind": kind, "ccy": "USD" if (kind == "bonds" and usd_species(sym, pool)) else "ARS",
                             "src": "data912 /historical/%s" % kind}
        # MEP diario (AL30 / AL30D) y CEDEAR D derivado = ARS / MEP
        a30, a30d = rcsv(out, "hist/ar/AL30.csv"), rcsv(out, "hist/ar/AL30D.csv")
        dmap = {r["date"]: float(r["c"]) for r in a30d if r.get("c")}
        mrows = [{"date": r["date"], "mep": round(float(r["c"]) / dmap[r["date"]], 4)} for r in a30 if r.get("c") and dmap.get(r["date"])]
        if not mrows and dol.get("bolsa"):
            mrows = [{"date": r["date"], "mep": r["venta"]} for r in dol["bolsa"] if r.get("venta")]
        if mrows:
            wcsv(out, "hist/mep.csv", mrows[-900:], ["date", "mep"])
            mby = {r["date"]: float(r["mep"]) for r in mrows}
            for dsym in ced_d:
                base = rcsv(out, "hist/ar/%s.csv" % dsym[:-1])
                drows = []
                for r in base:
                    m = mby.get(r["date"])
                    if m and r.get("c"):
                        drows.append({"date": r["date"], **{k: (round(float(r[k]) / m, 4) if r.get(k) not in (None, "") else "") for k in ("o", "h", "l", "c")}, "v": r.get("v")})
                live_d = ((q.get("ar_cedears") or {}).get(dsym) or {}).get("c")
                if drows and live_d and drows[-1]["date"] == TODAY.isoformat() and NOW.hour >= 20:
                    r = drows[-1]  # el cierre real de la especie D manda; máximo y mínimo se ajustan para contenerlo
                    r["c"] = float(live_d)
                    r["h"] = max(float(r["h"] or r["c"]), r["c"])
                    r["l"] = min(float(r["l"] or r["c"]), r["c"])
                if drows:
                    wcsv(out, "hist/ar/%s.csv" % dsym, drows[-900:], ["date", "o", "h", "l", "c", "v"])
                    meta[dsym] = {"kind": "cedears_d_derivado", "ccy": "USD", "src": "data912 %s (ARS) / MEP AL30-AL30D del día" % dsym[:-1]}
        old_meta = rjson(out, "hist/ar_meta.json", {}) or {}
        old_meta.update(meta)
        wjson(out, "hist/ar_meta.json", old_meta)
        # tasas, crédito, VIX
        fails = 0
        for sid in uni["fred"]:
            if fails >= 3:
                MANIFEST["fred:" + sid] = {"ok": False, "ts": STAMP, "error": "omitida: FRED no responde (3 fallas seguidas)"}
                continue
            old = rcsv(out, "hist/fred/%s.csv" % sid)
            # una vez por serie: historia completa desde 1990 (FRED sirve lo que tiene; ICE BofA trae ~3 años); después incremental
            deep = not old or old[0].get("date", "9") > "2000-12-31" and not (rjson(out, "hist/fred_meta.json", {}) or {}).get(sid, {}).get("deep")
            rows = source("fred:" + sid, fred, sid, deep)
            fails = 0 if rows else fails + 1
            if rows:
                wcsv(out, "hist/fred/%s.csv" % sid, merge_hist(old, rows, 12000), ["date", "v"])
                if deep:
                    fm = rjson(out, "hist/fred_meta.json", {}) or {}
                    fm[sid] = {"deep": TODAY.isoformat(), "from": rows[0]["date"]}
                    wjson(out, "hist/fred_meta.json", fm)
        old_tc = rcsv(out, "hist/ust_curve.csv")
        yrs = range(2010, TODAY.year + 1) if not old_tc or old_tc[0].get("date", "9") > "2010-12-31" else None  # historia desde 2010 una vez
        tc = source("treasury_curve", treasury_curve, yrs)
        if tc:
            cols = list(tc[-1].keys())
            for r in old_tc:
                for k in cols:
                    r.setdefault(k, "")
            merged_tc = merge_hist([{k: r.get(k) for k in cols} for r in old_tc], tc, 5000)
            wcsv(out, "hist/ust_curve.csv", merged_tc, cols)
        old_rc = rcsv(out, "hist/ust_real_curve.csv")
        yrs_r = range(2010, TODAY.year + 1) if not old_rc else None
        rc = source("treasury_real_curve", treasury_curve, yrs_r, "daily_treasury_real_yield_curve")
        if rc:
            cols_r = list(rc[-1].keys())
            wcsv(out, "hist/ust_real_curve.csv", merge_hist([{k: r.get(k) for k in cols_r} for r in old_rc], rc, 5000), cols_r)
        vh = source("cboe_vix_hist", vix_hist)
        if vh:
            wcsv(out, "hist/vix.csv", vh, ["date", "o", "h", "l", "c"])
        # Argentina macro
        rp = source("ad_riesgo_pais", ad_series, "/finanzas/indices/riesgo-pais")
        if rp:
            wcsv(out, "hist/riesgo_pais.csv", rp, ["date", "v"])
        for name, path in (("inflacion_mensual", "/finanzas/indices/inflacion"), ("inflacion_interanual", "/finanzas/indices/inflacionInteranual")):
            r = source("ad_" + name, ad_series, path)
            if r:
                wcsv(out, "hist/%s.csv" % name, r[-60:], ["date", "v"])
        # BCRA: reservas, A3500, tasas, CER, UVA, inflación esperada (REM)
        bv = source("bcra_vars", bcra_vars)
        if bv:
            picked = bcra_pick(bv)
            for key, info in picked.items():
                ser = source("bcra:" + key, bcra_series, info["ver"], info["id"])
                if ser:
                    wcsv(out, "hist/bcra/%s.csv" % key, ser, ["date", "v"])
                    info.update({"last_date": ser[-1]["date"], "last": ser[-1]["v"], "file": "hist/bcra/%s.csv" % key})
            wjson(out, "hist/bcra/_vars.json", {"api": BCRA, "versions": sorted(bv), "asof": STAMP, "vars": picked,
                                               "missing": [k for k, _ in BCRA_WANT if k not in picked],
                                               "all": {ver: [{"id": r.get("idVariable"), "descripcion": r.get("descripcion")} for r in rows] for ver, rows in bv.items()}})
        # calendario de publicaciones de EE.UU. (hora del Este)
        cal = []
        for name, url in CAL_ICS.items():
            ev = source("calendar:" + name, ics_events, url)
            cal += [dict(e, source=name) for e in ev or []]
        if cal:  # hoy vacío: calendar_us.json sale de pipeline/calendario_us.json (extras.py)
            wjson(out, "calendar_us.json", {"asof": STAMP, "tz": "America/New_York", "events": sorted(cal, key=lambda e: (e["date"], e["time_et"] or ""))})
        # curvas argentinas: TIR y duración hard-dollar, TEM de Lecaps/Boncaps, tasa real CER y breakevens
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location("ar_curves", os.path.join(os.path.dirname(os.path.abspath(__file__)), "ar_curves.py"))
            arc = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(arc)
            fer = source("ad_feriados", ad_feriados)
            if fer:
                wjson(out, "hist/feriados_ar.json", fer["feriados"])
                wjson(out, "hist/no_laborables_ar.json", {"asof": STAMP, "dates": fer["no_laborables"], "nota": (
                    "Días no laborables con fines turísticos: no son feriados. BYMA suele operar con negociación y "
                    "liquidación diferida al día hábil siguiente; confirmar en el calendario de BYMA. "
                    "Para plazos de liquidación se cuentan como no hábiles.")})
            hol = (rjson(out, "hist/feriados_ar.json", None) or [])
            hol = list(hol if isinstance(hol, list) else []) + list((rjson(out, "hist/no_laborables_ar.json", {}) or {}).get("dates") or [])
            curves = source("ar_curves", arc.build, q, rcsv(out, "hist/bcra/cer.csv"), TODAY, tuple(hol) if isinstance(hol, list) else (), rcsv(out, "hist/bcra/a3500.csv"), vol_ultima_rueda(out))
            ct = source("ar_cortes", arc.cortes, tuple(hol) if isinstance(hol, list) else ())
            if ct:  # cortes de cupón de los hard-dollar (AR_20261225_1): validate avisa y score marca las ideas que los cruzan
                wjson(out, "hist/ar_cortes.json", {"asof": STAMP, "items": ct, "nota": (
                    "ex = primera rueda sin el pago (hábil anterior al pago; liquidación T+1); pago = fecha del flujo o el hábil siguiente; "
                    "cupón y amortización en USD por 100 VN del maestro pipeline/ar_instruments.json. Estimado con hist/feriados_ar.json y "
                    "hist/no_laborables_ar.json (los feriados de años anteriores no se conocen).")})
            if curves:
                curves["asof"] = STAMP
                wjson(out, "quotes/ar_curves.json", curves)
        except Exception as e:  # noqa: BLE001
            MANIFEST["ar_curves"] = {"ok": False, "ts": STAMP, "error": repr(e)[:240]}
        # capa técnica (indicadores, VWAP anclado, perfil de volumen, estructura, flujo de órdenes)
        tech_ok = False
        try:
            import importlib.util
            spec_t = importlib.util.spec_from_file_location("technicals", os.path.join(os.path.dirname(os.path.abspath(__file__)), "technicals.py"))
            tmod = importlib.util.module_from_spec(spec_t)
            spec_t.loader.exec_module(tmod)
            tech_ok = True
        except Exception as e:  # noqa: BLE001
            MANIFEST["technicals"] = {"ok": False, "ts": STAMP, "error": repr(e)[:240]}
        # cripto OHLC: Binance (el venue que operamos, historia desde 2017); Kraken si Binance falla
        cmeta = rjson(out, "hist/crypto_meta.json", {}) or {}
        for k, pair in uni["crypto"].items():
            rows = source("binance_daily:" + k, binance_daily, k + "USDT")
            if rows:
                wcsv(out, "hist/crypto/%s.csv" % k, rows, ["date", "o", "h", "l", "c", "v", "tb", "n"])
                cmeta[k] = {"src": "Binance spot %sUSDT (data-api.binance.vision)" % k, "from": rows[0]["date"]}
                continue
            rows = source("kraken_ohlc:" + k, kraken_ohlc, pair)
            if rows:
                old_src = (cmeta.get(k) or {}).get("src", "")
                base = rcsv(out, "hist/crypto/%s.csv" % k) if "Kraken" in old_src or not old_src else []
                wcsv(out, "hist/crypto/%s.csv" % k, merge_hist(base, rows, 1500), ["date", "o", "h", "l", "c", "v"])
                cmeta[k] = {"src": "Kraken %s" % pair, "from": None}
        wjson(out, "hist/crypto_meta.json", cmeta)
        if tech_ok:
            tech = source("technicals", tmod.build, out, q, PROV_INFO)
            if tech:
                tech["asof"] = STAMP
                wjson(out, "quotes/technicals.json", tech)
                keys = ["SPY.US", "QQQ.US", "IWM.US", "DIA.US", "EEM.US", "GLD.US", "SLV.US", "TLT.US", "IEF.US", "HYG.US", "UUP.US", "USO.US", "SMH.US",
                        "XLK.US", "XLF.US", "XLE.US", "XLV.US", "XLI.US", "XLY.US", "XLP.US", "XLU.US", "XLB.US", "XLC.US", "XLRE.US",
                        "MSFT.US", "AAPL.US", "NVDA.US", "AMZN.US", "GOOGL.US", "META.US", "TSLA.US", "MELI.US",
                        "GGAL", "YPFD", "PAMP", "BMA", "TXAR", "ALUA", "CEPU", "TGSU2", "LOMA", "SUPV", "BBAR", "VIST",
                        "AL30D", "GD30D", "AL35D", "GD35D", "AE38D", "GD38D", "AL41D", "GD41D", "GD46D", "BTC", "ETH", "SOL"]
                fields = ("date", "close", "trend_score", "weekly_trend", "structure", "rsi14", "adx14", "vs_ema50_pct", "vs_ema200_pct", "atr14_pct",
                          "from_high_52w_pct", "rs_3m_pct", "rel_volume", "support", "resistance", "setups", "book_imbalance")
                summ = {}
                for k in keys:
                    ti = tech["instruments"].get(k)
                    if ti and "error" not in ti:
                        e = {f: ti.get(f) for f in fields if ti.get(f) not in (None, [], {})}
                        if (ti.get("avwap") or {}).get("ytd"):
                            e["avwap_ytd_vs_pct"] = ti["avwap"]["ytd"]["vs_pct"]
                        if ti.get("vprofile_60d"):
                            e["vprofile_pos"] = ti["vprofile_60d"]["pos"]
                        if ti.get("orderflow"):
                            e["taker_buy_ratio_7d"] = ti["orderflow"].get("taker_buy_ratio_7d")
                            e["orderflow_divergence"] = ti["orderflow"].get("divergence")
                        summ[k] = e
                wjson(out, "quotes/technicals_summary.json", {"asof": STAMP, "items": summ})
        # archivo diario de cierres de todo BYMA (sesión de hoy si es día hábil y no es feriado nacional;
        # los días no laborables sí tienen rueda, con liquidación diferida)
        feriado_hoy = TODAY.isoformat() in set(rjson(out, "hist/feriados_ar.json", []) or [])
        if feriado_hoy:
            log("BYMA: feriado nacional, no se archiva closes/%s.json" % TODAY.isoformat())
        if TODAY.weekday() < 5 and q and not feriado_hoy:
            px = {}
            for key, ccyf in (("ar_bonds", None), ("ar_notes", "ARS"), ("ar_corp", None), ("ar_stocks", "ARS"), ("ar_cedears", None)):
                syms = set(q.get(key) or {})
                for sym, r in (q.get(key) or {}).items():
                    if r.get("c"):
                        ccy = ccyf or ("USD" if usd_species(sym, syms) else "ARS")
                        px[sym] = [r["c"], r.get("v"), ccy]
            if NOW.hour >= 20:  # después del cierre de BYMA (17:00 ART = 20:00 UTC)
                wjson(out, "closes/%s.json" % TODAY.isoformat(), {"date": TODAY.isoformat(), "fetched_at": STAMP, "px": px})
                cd = os.path.join(out, "closes")
                for f in sorted(os.listdir(cd))[:-90]:
                    os.remove(os.path.join(cd, f))

    nw = source("news", news, uni["news"])
    if nw is not None:
        wjson(out, "news.json", {"fetched_at": STAMP, "items": nw})
    latest = build_latest(out, q, extra)
    wjson(out, "latest.json", latest)
    if a.mode == "full":
        wjson(out, "engine/prices_universe.json", engine_prices(out, q, latest, uni))
    nq = "api.nasdaq.com"  # resumen de Nasdaq: si se cortó, cuántos pedidos se omitieron (los cubre sa_quote / sa_hist)
    if HOST_FAILS.get(nq, 0) >= HOST_MAX:
        MANIFEST["nasdaq"] = {"ok": False, "ts": STAMP, "error": "no responde (%d fallas seguidas); %d pedidos omitidos; respaldo: stockanalysis.com" % (HOST_MAX, HOST_SKIPPED.get(nq, 0))}
    else:
        MANIFEST["nasdaq"] = {"ok": True, "ts": STAMP}
    # manifest: conserva el último estado de las fuentes que este modo no corrió
    # una completa corre todas las fuentes vigentes: lo que no corrió ya no se pide (símbolos que salieron de las listas
    # dinámicas, fuentes reemplazadas) y se descarta; en vivo se conserva el estado de la última completa
    srcs = {} if a.mode == "full" else {k: v for k, v in (prev_manifest.get("sources") or {}).items()
                                        if not k.startswith(("nasdaq_quote:", "sa_quote:"))}  # en vivo se piden todas de nuevo
    srcs.update(MANIFEST)
    srcs.pop("us_provisional_bars", None)
    nohist = sorted(k for k, v in MANIFEST.items() if not v.get("ok") and k.startswith("d912_hist") and "sin historia" in v.get("error", ""))
    for k in nohist:
        srcs.pop(k, None)
    real = {k: v for k, v in MANIFEST.items() if k not in nohist}
    ok = sum(1 for v in real.values() if v.get("ok"))
    lim = (NOW - dt.timedelta(hours=26)).isoformat().replace("+00:00", "Z")
    # datos de mercado que quedan atrás de la última rueda de SPY (el VIX del día sale en el histórico de CBOE recién a la noche)
    li = latest.get("items") or {}
    ref_day = (rcsv(out, "hist/us/SPY.csv") or [{}])[-1].get("date")
    lagging = [{"key": k, "date": li[k].get("date"), "ref": ref_day} for k in ("VIX",)
               if k in li and ref_day and li[k].get("date") and li[k]["date"] < ref_day]
    sq = (extra.get("us_quotes") or {}).get("SPY") or {}
    if sq.get("session_closed") and sq.get("session_date") and ref_day and ref_day < sq["session_date"]:
        lagging.append({"key": "SPY.US", "date": ref_day, "ref": sq["session_date"]})  # historia de EE.UU. atrás de la última rueda cerrada
    stale = sorted(k for k, v in srcs.items() if v.get("ok") and str(v.get("ts", "")) < lim)
    # fuentes con respaldo que fallan hace más de 72 h (BO_20261224_1): pasan a fuentes_degradadas_conocidas y salen de
    # failed_sources, para que ahí aparezca sólo lo nuevo; sources sigue mostrando cada falla
    caidas = sorted(set(k for k, v in srcs.items() if not v.get("ok")) | set(stale))
    # semilla de la primera corrida con este registro: Nasdaq falla en todas las completas desde la del BO del 18-dic (BO_20261224_1)
    desde_prev = prev_manifest.get("fallando_desde") or {k: "2026-12-18T23:09:00Z" for k in ("nasdaq", "nasdaq_quote:SPY", "nasdaq_quote:QQQ", "nasdaq_quote:IWM")}
    fallando = {k: desde_prev.get(k) or STAMP for k in caidas}
    lim72 = (NOW - dt.timedelta(hours=72)).isoformat().replace("+00:00", "Z")

    def respaldo(k):
        if k == "nasdaq":
            return "stockanalysis.com (sa_hist y sa_quote)" if any(x.startswith("sa_") and v.get("ok") for x, v in srcs.items()) else None
        if k.startswith("nasdaq_quote:"):
            return "sa_quote:" + k.split(":", 1)[1] if (srcs.get("sa_quote:" + k.split(":", 1)[1]) or {}).get("ok") else None
        return None
    degr = {k: {"desde": fallando[k], "respaldo": respaldo(k), "error": (srcs.get(k) or {}).get("error")}
            for k in caidas if respaldo(k) and fallando[k] <= lim72}
    wjson(out, "manifest.json", {"generated_at": STAMP, "mode": a.mode, "ok": ok, "failed": len(real) - ok,
                                 "failed_sources": [k for k in caidas if k not in degr],
                                 "fuentes_degradadas_conocidas": degr,
                                 "fallando_desde": fallando,
                                 "failed_this_run": sorted(k for k, v in real.items() if not v.get("ok")),
                                 "stale_sources": stale,
                                 "lagging": lagging,
                                 "chg_mismatch": CHG_MISMATCH,
                                 "no_history_in_source": [k.split(":", 1)[1] for k in nohist] if a.mode == "full" else prev_manifest.get("no_history_in_source", []),
                                 "suspect_splits": SUSPECT if a.mode == "full" else prev_manifest.get("suspect_splits", []),
                                 "last_full": STAMP if a.mode == "full" else prev_manifest.get("last_full"),
                                 "us_provisional_bars": PROV_INFO if a.mode == "full" else prev_manifest.get("us_provisional_bars"),
                                 "ar_provisional_bars": AR_PROV_INFO if a.mode == "full" else prev_manifest.get("ar_provisional_bars"),
                                 **({"qc": prev_manifest["qc"]} if prev_manifest.get("qc") else {}),  # lo rehace extras.py en cada completa
                                 "sources": srcs})
    log("modo %s: %d fuentes ok, %d fallidas" % (a.mode, ok, len(real) - ok))


if __name__ == "__main__":
    main()
