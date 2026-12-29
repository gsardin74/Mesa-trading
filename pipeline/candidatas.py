"""Generador diario de candidatas (sin IA): recorre todos los instrumentos con historia, detecta una lista CERRADA de setups y
publica cada caso con entrada, stop, target, horizonte, vehículo, costo y tasa base histórica. Además lleva el registro forward
de cada candidata, simulado con el mismo motor que el libro.

Para qué sirve (y para qué no): es materia prima y grupo de control. Un setup técnico no es una ventaja por sí solo (el 23-dic-2026
los cuatro primeros no les ganaron a entradas al azar del mismo papel). La ventaja, si existe, está en la elección: los heads y el
CIO eligen de esta lista y lo que NO eligieron queda como comparación, con los mismos niveles y las mismas reglas de salida.

Lista cerrada y parámetros fijados el 2026-12-23, antes de medir. Cambiar un setup es crear uno nuevo con otro nombre: el registro
forward no se reescribe. ATR = Wilder de 14 ruedas; niveles medidos desde el cierre de la señal; entrada a la apertura siguiente.

  ruptura_55            compra   cierre sobre el máximo de cierres de 55 ruedas y sobre la SMA200              stop 3 ATR, trailing 3 ATR, 60 días
  sobreventa_rsi2       compra   RSI(2) cruza debajo de 10 con precio sobre la SMA200                          stop 2 ATR, T1 2 ATR, 10 días
  retroceso_ema50       compra   toca la EMA50 en suba y cierra arriba, sobre la SMA200                        stop 1,5 ATR, T1 3 ATR, 45 días
  salida_compresion     compra   5 ruedas de Bollinger dentro de Keltner y cierre sobre la banda superior      stop 3 ATR, trailing 3 ATR, 60 días
  deriva_alza           compra   suba de un día de 3 ATR o más con volumen de 2 veces el normal (noticia)      stop 3 ATR, sale a los 30 días
  ruptura_55_baja       venta    espejo de ruptura_55, debajo de la SMA200                                     ídem
  rebote_ema50_baja     venta    espejo de retroceso_ema50, debajo de la SMA200                                ídem
  deriva_baja           venta    espejo de deriva_alza                                                         ídem
  fuerza_rel_sector     compra   un ETF sectorial entra entre los 2 mejores de 11 por retorno de 63 ruedas     stop 3 ATR, sale a los 30 días
  debilidad_rel_sector  venta    un ETF sectorial entra entre los 2 peores                                     ídem

Historia corta (us_corta): los papeles del universo ampliado arrancan con 6 meses de barras; hasta juntar 200 ruedas la media de 200 se
reemplaza por la de 100. Su tasa base se mide aparte, con ese mismo filtro, sobre los papeles que sí tienen historia larga.

Criterio de "apta para el cupo de exploración", fijado antes de medir: R medio neto > 0 en toda la historia y ninguna mitad debajo de
-0,10 R, en su mercado, con 30 casos o más (tasas base en research/setups_base.json). Las que no lo cumplen se publican igual y se
siguen en el registro, sin capital. Ventas: sólo CFD de acciones de EE.UU. Rupturas alcistas de EE.UU. con ATR/precio sobre el
percentil 80 de un año: frenadas (CLAUDE_20261223_1), quedan como hipótesis.
"""
import argparse
import csv
import datetime as dt
import importlib.util
import json
import math
import os

AQUI = os.path.dirname(os.path.abspath(__file__))
SECTORES = ["XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "XLC", "XLRE"]
SIN_VEHICULO = {"TLT", "IEF", "SHY", "HYG", "LQD", "EMB", "UUP"}  # tasas, crédito y dólar: sólo hipótesis (no hay CEDEAR ni CFD confirmado)
NUCLEO = {"SPY", "QQQ"}  # los cubre el núcleo: sólo hipótesis
PROXY_CFD = {"GLD": ("XAUUSD", "metal"), "SLV": ("XAGUSD", "metal"), "USO": ("USOIL", "energy"), "DIA": ("US30", "index_us")}
BONOS_HD = ["AL29D", "AL30D", "AL35D", "AE38D", "AL41D", "GD29D", "GD30D", "GD35D", "GD38D", "GD41D", "GD46D"]
VOL_MAX = 0.80
RUEDAS_VIGENTES = 3
MIN_RUEDAS, MIN_CORTA = 260, 110
# nombre: (dirección, stop en ATR, T1 en ATR, política de salida del motor, horizonte en días corridos)
SETUPS = {
    "ruptura_55": ("long", 3.0, 4.5, "trailing_atr", 60),
    "sobreventa_rsi2": ("long", 2.0, 2.0, "target_full", 10),
    "retroceso_ema50": ("long", 1.5, 3.0, "target_full", 45),
    "salida_compresion": ("long", 3.0, 4.5, "trailing_atr", 60),
    "deriva_alza": ("long", 3.0, 4.5, "time", 30),
    "ruptura_55_baja": ("short", 3.0, 4.5, "trailing_atr", 60),
    "rebote_ema50_baja": ("short", 1.5, 3.0, "target_full", 45),
    "deriva_baja": ("short", 3.0, 4.5, "time", 30),
    "fuerza_rel_sector": ("long", 3.0, 4.5, "time", 30),
    "debilidad_rel_sector": ("short", 3.0, 4.5, "time", 30),
}
TAGS = {  # strategy_tag del charter por setup y mercado
    "ruptura_55": {"us": "us_technical_breakout", "etf": "us_technical_breakout", "ar": "ar_equity_momentum", "hd": "ar_hd_duration", "cripto": "crypto_trend"},
    "sobreventa_rsi2": {"us": "us_mean_reversion", "etf": "us_mean_reversion", "ar": "ar_equity_momentum", "hd": "ar_hd_duration", "cripto": "crypto_mean_reversion"},
    "retroceso_ema50": {"us": "us_technical_breakout", "etf": "us_technical_breakout", "ar": "ar_equity_momentum", "hd": "ar_hd_duration", "cripto": "crypto_trend"},
    "salida_compresion": {"us": "us_technical_breakout", "etf": "us_technical_breakout", "ar": "ar_equity_momentum", "hd": "ar_hd_duration", "cripto": "crypto_trend"},
    "deriva_alza": {"us": "us_earnings_momentum", "etf": "macro_trend", "ar": "ar_equity_momentum", "hd": "ar_hd_duration", "cripto": "crypto_trend"},
    "ruptura_55_baja": {"us": "us_technical_breakout"}, "rebote_ema50_baja": {"us": "us_technical_breakout"}, "deriva_baja": {"us": "us_earnings_momentum"},
    "fuerza_rel_sector": {"etf": "us_sector_rotation"}, "debilidad_rel_sector": {"etf": "us_sector_rotation"},
}


def modulo(nombre, ruta):
    s = importlib.util.spec_from_file_location(nombre, ruta)
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


T = modulo("technicals", os.path.join(AQUI, "technicals.py"))


# ---------------- señales (las usan el generador y la medición de tasas base) ----------------
def rsi_series(c, n):
    out = [None] * len(c)
    if len(c) <= n:
        return out
    g = l = 0.0
    for i in range(1, n + 1):
        d = c[i] - c[i - 1]
        g, l = g + max(d, 0), l + max(-d, 0)
    g, l = g / n, l / n
    out[n] = 100.0 if l == 0 else 100 - 100 / (1 + g / l)
    for i in range(n + 1, len(c)):
        d = c[i] - c[i - 1]
        g, l = (g * (n - 1) + max(d, 0)) / n, (l * (n - 1) + max(-d, 0)) / n
        out[i] = 100.0 if l == 0 else 100 - 100 / (1 + g / l)
    return out


def indicadores(b):
    """Series alineadas con las barras (None donde falta historia)."""
    c = [x["c"] for x in b]
    n = len(c)
    pad = lambda s: (s if s else [None] * n)
    I = {"c": c, "atr": pad(T.wilder(T.true_range(b), 14)), "e50": pad(T.ema_series(c, 50)), "e20": pad(T.ema_series(c, 20)), "rsi2": rsi_series(c, 2)}
    s200, run = [None] * n, 0.0
    for i in range(n):
        run += c[i] - (c[i - 200] if i >= 200 else 0)
        s200[i] = run / 200 if i >= 199 else None
    I["s200"] = s200
    I["s100"] = [sum(c[i - 99:i + 1]) / 100 if i >= 99 else None for i in range(n)]
    up, sq = [None] * n, [False] * n
    for i in range(19, n):
        w = c[i - 19:i + 1]
        m = sum(w) / 20
        sd = math.sqrt(sum((x - m) ** 2 for x in w) / 20)
        up[i] = m + 2 * sd
        if I["e20"][i] and I["atr"][i]:
            sq[i] = up[i] < I["e20"][i] + 1.5 * I["atr"][i] and m - 2 * sd > I["e20"][i] - 1.5 * I["atr"][i]
    I["bb_up"], I["sq"] = up, sq
    return I


def atr_pctl(I, i, n=252, minimo=100):
    """Percentil de ATR/cierre en la ventana de un año (incluye la rueda i)."""
    if not I["atr"][i]:
        return None
    w = [I["atr"][j] / I["c"][j] for j in range(max(0, i - n + 1), i + 1) if I["atr"][j]]
    if len(w) < minimo:
        return None
    v = w[-1]
    return (sum(1 for x in w if x < v) + sum(1 for x in w if x == v)) / len(w)


def detectar(b, I, i, corto=False, corta=False):
    """Setups que se disparan al cierre de la rueda i. corta: filtro de tendencia con la media de 100 (historia corta)."""
    if i < 60 or not I["atr"][i] or not I["atr"][i - 1]:
        return []
    c, a, s2, e5 = I["c"], I["atr"], I["s100" if corta else "s200"], I["e50"]
    out = []
    sobre = s2[i] is not None and c[i] > s2[i]
    bajo = s2[i] is not None and c[i] < s2[i]
    if sobre:
        if c[i] > max(c[i - 55:i]) and not c[i - 1] > max(c[i - 56:i - 1]):
            out.append("ruptura_55")
        if I["rsi2"][i] < 10 <= I["rsi2"][i - 1]:
            out.append("sobreventa_rsi2")
        if e5[i - 10] and e5[i] > e5[i - 10] and b[i]["l"] <= e5[i] < c[i] and c[i - 1] > e5[i - 1]:
            out.append("retroceso_ema50")
        if all(I["sq"][i - 5:i]) and c[i] > I["bb_up"][i]:
            out.append("salida_compresion")
    if bajo and corto:
        if c[i] < min(c[i - 55:i]) and not c[i - 1] < min(c[i - 56:i - 1]):
            out.append("ruptura_55_baja")
        if e5[i - 10] and e5[i] < e5[i - 10] and b[i]["h"] >= e5[i] > c[i] and c[i - 1] < e5[i - 1]:
            out.append("rebote_ema50_baja")
    vb = [x["v"] for x in b[i - 20:i]]
    if sum(vb) > 0 and b[i]["v"] >= 2 * sum(vb) / 20:
        d = c[i] - c[i - 1]
        if d >= 3 * a[i - 1]:
            out.append("deriva_alza")
        elif d <= -3 * a[i - 1] and corto:
            out.append("deriva_baja")
    return out


def rank_sectores(series, n=63):
    """{fecha: (mejores 2, peores 2)} por retorno de n ruedas, con las fechas que tienen los 11 sectores. series: {ticker: barras}."""
    px = {t: {x["d"]: x["c"] for x in b} for t, b in series.items()}
    if len(px) < len(SECTORES):
        return [], {}
    fechas = sorted(set.intersection(*[set(p) for p in px.values()]))
    out = {}
    for k in range(n, len(fechas)):
        o = sorted(px, key=lambda t: px[t][fechas[k]] / px[t][fechas[k - n]], reverse=True)
        out[fechas[k]] = (o[:2], o[-2:])
    return fechas, out


def entra_sector(fechas, rk, t, d):
    """Setups sectoriales que se disparan en la fecha d para el ETF t (entra al grupo: el día anterior no estaba)."""
    k = {f: i for i, f in enumerate(fechas)}.get(d)
    if not k or d not in rk or fechas[k - 1] not in rk:
        return []
    hoy, ayer = rk[d], rk[fechas[k - 1]]
    return (["fuerza_rel_sector"] if t in hoy[0] and t not in ayer[0] else []) + (["debilidad_rel_sector"] if t in hoy[1] and t not in ayer[1] else [])


# ---------------- universo ----------------
def en_usd(b, mep):
    """Barras en pesos pasadas a USD con el MEP del día (o el último anterior)."""
    out, m, fechas, j = [], None, sorted(mep), 0
    for x in b:
        while j < len(fechas) and fechas[j] <= x["d"]:
            m = mep[fechas[j]]
            j += 1
        if m:
            out.append({**x, "o": x["o"] / m, "h": x["h"] / m, "l": x["l"] / m, "c": x["c"] / m})
    return out


def universo(data, uni, prov=None, sospechosas=()):
    """[(clave, mercado, barras en USD)] de lo que recorre el generador. mercado: us, etf, ar, hd, cripto."""
    pv = prov or {}
    ps, pd_ = set(pv.get("symbols") or []), pv.get("date")
    etf, out = set(uni.get("us_etfs") or []), []
    d = os.path.join(data, "hist/us")
    for fn in sorted(os.listdir(d)):
        s = fn[:-4]
        b = T.load(os.path.join(d, fn))
        if s in ps and b and b[-1]["d"] == pd_:
            b = b[:-1]  # la barra provisoria no tiene rango confiable
        out.append((s + ".US", "etf" if s in etf else "us" if len(b) >= MIN_RUEDAS else "us_corta", b))
    mep = {}
    try:
        with open(os.path.join(data, "hist/mep.csv")) as fh:
            for x in csv.DictReader(fh):
                if x.get("mep"):
                    mep[x["date"]] = float(x["mep"])
    except (OSError, ValueError):
        pass
    for s in uni.get("ar_stocks") or []:
        b = T.load(os.path.join(data, "hist/ar", s + ".csv"))
        if b and mep and s not in sospechosas:
            out.append((s, "ar", en_usd(b, mep)))
    for s in BONOS_HD:
        b = T.load(os.path.join(data, "hist/ar", s + ".csv"))
        if b and s not in sospechosas:
            out.append((s, "hd", b))
    for s in sorted(f[:-4] for f in os.listdir(os.path.join(data, "hist/crypto")) if f.endswith(".csv")):
        b = T.load(os.path.join(data, "hist/crypto", s + ".csv"))
        if b:
            out.append((s, "cripto", b))
    return [(k, m, b) for k, m, b in out if len(b) >= (MIN_CORTA if m == "us_corta" else MIN_RUEDAS) and k not in sospechosas]


def vehiculo(clave, mercado, direccion, cedears=None):
    """Cómo se operaría en el libro: campos de implementación para el motor. None = no hay vehículo (sólo hipótesis).
    cedears: especies D con volumen en la última rueda (None = no se controla)."""
    t = clave[:-3] if clave.endswith(".US") else clave
    if mercado in ("us", "us_corta"):
        return {"instrument": clave, "venue": "Exness", "asset_class": "cfd", "margin_class": "stock", "ccy": "USD", "multiplier": 1, "lot": 0.01, "issuer": t, "country": "US"}
    if mercado == "etf":
        if t in PROXY_CFD:
            s, mc = PROXY_CFD[t]
            return {"instrument": clave, "venue": "Exness", "asset_class": "cfd", "margin_class": mc, "ccy": "USD", "multiplier": 1, "lot": 0.01, "issuer": t, "country": "US",
                    "broad_etf": t == "DIA", "simbolo_broker": s, "nota": "se sigue con el ETF %s; en el broker es %s" % (t, s)}
        if direccion == "long" and t not in SIN_VEHICULO | NUCLEO and (cedears is None or t + "D" in cedears):
            return {"instrument": t + "D", "venue": "Cocos", "asset_class": "cedear", "ccy": "USD", "multiplier": 1, "lot": 1, "issuer": t, "country": "US", "convertir": True,
                    "nota": "CEDEAR en especie D: pasar entrada, stop y target a precio D con d_factor y ratio (charter sección 9)"}
        return None
    if direccion == "short":
        return None
    if mercado == "ar":
        return {"instrument": clave, "venue": "Cocos", "asset_class": "stock_ar", "ccy": "ARS", "multiplier": 1, "lot": 1, "issuer": t, "country": "AR"}
    if mercado == "hd":
        return {"instrument": clave, "venue": "Cocos", "asset_class": "bond", "ccy": "USD", "multiplier": 0.01, "lot": 1, "issuer": "Tesoro AR", "country": "AR"}
    if mercado == "cripto":
        return {"instrument": clave, "venue": "Binance", "asset_class": "crypto", "ccy": "USD", "multiplier": 1, "lot": 0.0001, "issuer": t, "country": "global"}
    return None


def candidata(clave, mercado, b, I, i, setup, base, E, p, cedears=None):
    d, ks, kt, pol, hd = SETUPS[setup]
    s = 1 if d == "long" else -1
    c, a = I["c"][i], I["atr"][i]
    f = lambda x: round(x, 6 if x < 10 else 4)
    vh = vehiculo(clave, mercado, d, cedears)
    t = clave[:-3] if clave.endswith(".US") else clave
    motivos = []
    if vh is None:
        motivos.append("sin vehículo confirmado")
    if t in NUCLEO:
        motivos.append("lo cubre el núcleo")
    vp = atr_pctl(I, i)
    if setup in ("ruptura_55", "salida_compresion") and mercado in ("us", "us_corta", "etf") and (vp is None or vp > VOL_MAX):
        motivos.append("ruptura con volatilidad alta (percentil %.2f)" % vp if vp is not None else "ruptura sin historia para medir la volatilidad")
    tb = (base or {}).get("%s|%s" % (setup, mercado)) or {}
    if not tb.get("apta"):
        motivos.append("la tasa base no pasa el criterio" if tb else "sin tasa base")
    v = vh or {"venue": "Exness", "asset_class": "cfd", "ccy": "USD", "margin_class": "stock"}
    rt = E.round_trip_cost(p, v["asset_class"], v.get("ccy", "USD"), False, hd, d, v.get("venue"), v.get("margin_class"), clave)
    mov = kt * a / c
    if mov < 2 * rt:
        motivos.append("el costo se come el movimiento (%.1f%% contra %.1f%%)" % (mov * 100, rt * 100))
    ult = b[-20:]
    adv = sum(x["v"] * x["c"] for x in ult) / len(ult) * (0.01 if mercado == "hd" else 1)  # del subyacente; en CEDEAR D, verificar el volumen de la especie
    return {"id": "%s-%s-%s" % (b[i]["d"].replace("-", ""), setup, t), "fecha": b[i]["d"], "setup": setup, "mercado": mercado, "instrument": clave, "direction": d,
            "cierre": f(c), "atr": f(a), "atr_pctl_1y": round(vp, 2) if vp is not None else None, "stop": f(c - s * ks * a), "target": f(c + s * kt * a),
            "exit_policy": pol, "horizon_days": hd, "strategy_tag": TAGS[setup].get(mercado.replace("_corta", "")), "rr": round(kt / ks, 2),
            "costo_rt_pct": round(rt * 100, 2), "movimiento_t1_pct": round(mov * 100, 2), "adv_usd": round(adv),
            "tasa_base": {k: tb.get(k) for k in ("n", "prob_t1", "r_medio", "r_gemelos", "p") if k in tb} or None,
            "apta_exploracion": not motivos, "motivos": motivos, "vehiculo": vh}


# ---------------- registro forward (motor) ----------------
def simular(E, p, cand, barras, hoy):
    """Resultado de la candidata con las reglas del motor: entrada a la apertura siguiente, stop, target y horizonte."""
    path = [{"date": x["d"], "o": x["o"], "h": x["h"], "l": x["l"], "c": x["c"]} for x in barras if x["d"] > cand["fecha"]]
    if not path:
        return None
    v = cand.get("vehiculo") or {"venue": "Exness", "asset_class": "cfd", "margin_class": "stock"}
    idea = {"id": cand["id"], "instrument": cand["instrument"], "asset_class": v["asset_class"], "ccy": "USD", "venue": v.get("venue"), "margin_class": v.get("margin_class"),
            "multiplier": v.get("multiplier", 1), "direction": cand["direction"], "entry": {"type": "MKT", "valid_until": str(E.D(cand["fecha"]) + dt.timedelta(days=10))},
            "decision_date": path[0]["date"] if v["asset_class"] != "crypto" else cand["fecha"], "stop": cand["stop"], "targets": [cand["target"]], "atr": cand["atr"], "lot": 1e-9,
            "horizon_until": str(E.D(path[0]["date"]) + dt.timedelta(days=cand["horizon_days"])), "exit_policy": cand["exit_policy"], "strategy_tag": cand["strategy_tag"]}
    r = E.replay_core(p, idea, path)
    out = {"estado": {"closed": "cerrada", "open_at_end": "abierta"}.get(r["status"], "sin_llenar"), "r": r.get("r_multiple"), "motivo": r.get("reason"), "salida": r.get("exit_date"), "al": path[-1]["date"]}
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--engine", default=os.path.join(AQUI, "..", "engine.py"))
    ap.add_argument("--params", default=os.path.join(AQUI, "..", "params.json"))
    ap.add_argument("--base", default=os.path.join(AQUI, "..", "research", "setups_base.json"))
    a = ap.parse_args()
    E = modulo("engine", a.engine)
    p = E.Params(json.load(open(a.params)))
    man = json.load(open(os.path.join(a.data, "manifest.json")))
    base = json.load(open(a.base))["tasas"] if os.path.exists(a.base) else {}
    uni = json.load(open(os.path.join(AQUI, "universe.json")))
    sosp = {str(x.get("symbol") if isinstance(x, dict) else x).split("/")[-1] for x in man.get("suspect_splits") or []}
    U = universo(a.data, uni, man.get("us_provisional_bars"), sosp)
    sec = {k[:-3]: b for k, m, b in U if k[:-3] in SECTORES and k.endswith(".US")}
    fechas, rk = rank_sectores(sec)
    barras = {k: b for k, m, b in U}
    out_dir = os.path.join(a.data, "candidatas")
    os.makedirs(out_dir, exist_ok=True)
    logf = os.path.join(out_dir, "registro.json")
    log = json.load(open(logf)) if os.path.exists(logf) else {"desde": None, "casos": {}}
    viejas = {c["instrument"] + "|" + c["setup"] for c in log["casos"].values() if (c.get("resultado") or {}).get("estado") in (None, "abierta")}
    ult_us = max((b[-1]["d"] for k, m, b in U if m in ("us", "us_corta", "etf")), default=None)
    try:
        ced = {x["symbol"] for x in json.load(open(os.path.join(a.data, "quotes/ar_cedears.json")))["rows"] if x["symbol"].endswith("D") and (x.get("v") or 0) > 0}
    except (OSError, ValueError, KeyError, AttributeError):
        ced = None
    nuevas = []
    for k, m, b in U:
        i = len(b) - 1
        if (dt.date.fromisoformat(max(ult_us, b[i]["d"])) - dt.date.fromisoformat(b[i]["d"])).days > 4:
            continue  # serie atrasada
        if m == "cripto" and b[i]["d"] >= str(dt.datetime.now(dt.timezone.utc).date()):
            i -= 1  # el día UTC en curso no cerró
        I = indicadores(b)
        for j in range(i, i - RUEDAS_VIGENTES, -1):  # las señales de las últimas ruedas siguen sirviendo mientras el precio no se haya ido
            st = detectar(b, I, j, corto=m in ("us", "us_corta"), corta=(m == "us_corta"))
            if m == "etf" and k[:-3] in SECTORES:
                st += entra_sector(fechas, rk, k[:-3], b[j]["d"])
            for s in st:
                c = candidata(k, m, b, I, j, s, base, E, p, ced)
                sg = 1 if c["direction"] == "long" else -1
                ex = [x for x in b[j + 1:i + 1]]
                mov = sg * (b[i]["c"] - c["cierre"]) / c["atr"]
                tocado = any((x["l"] <= c["stop"] or x["h"] >= c["target"]) if sg > 0 else (x["h"] >= c["stop"] or x["l"] <= c["target"]) for x in ex)
                c.update(ruedas=i - j, ultimo=b[i]["c"], mov_desde_senal_atr=round(mov, 2), vigente=bool(not tocado and -1.0 <= mov <= 0.75))
                if not c["vigente"]:
                    c["apta_exploracion"] = False
                    c["motivos"] = c["motivos"] + ["la señal ya corrió (%.1f ATR en %d ruedas)" % (mov, i - j)]
                nuevas.append(c)
    unicas = {}
    for c in sorted(nuevas, key=lambda x: x["fecha"]):  # mismo papel y setup en ruedas seguidas: queda la señal más nueva
        unicas[c["instrument"] + "|" + c["setup"]] = c
    nuevas = list(unicas.values())
    if log["desde"] is None and nuevas:  # el registro forward arranca con la última rueda: las señales viejas no se cargan para atrás
        log["desde"] = max(c["fecha"] for c in nuevas if c["mercado"] != "cripto") if any(c["mercado"] != "cripto" for c in nuevas) else max(c["fecha"] for c in nuevas)
    agregadas = 0
    for c in sorted(nuevas, key=lambda x: x["fecha"]):
        if c["fecha"] >= (log["desde"] or "") and c["id"] not in log["casos"] and c["instrument"] + "|" + c["setup"] not in viejas:  # una abierta por papel y setup
            log["casos"][c["id"]] = {k2: c[k2] for k2 in ("fecha", "setup", "mercado", "instrument", "direction", "cierre", "atr", "stop", "target", "exit_policy", "horizon_days",
                                                          "strategy_tag", "apta_exploracion", "vehiculo")} | {"prob_t1_base": (c["tasa_base"] or {}).get("prob_t1"), "resultado": None}
            viejas.add(c["instrument"] + "|" + c["setup"])
            agregadas += 1
    for cid, c in log["casos"].items():
        if (c.get("resultado") or {}).get("estado") in ("cerrada", "sin_llenar") or c["instrument"] not in barras:
            continue
        r = simular(E, p, {**c, "id": cid}, barras[c["instrument"]], None)
        if r:
            c["resultado"] = r
    res = {}
    for c in log["casos"].values():
        r = c.get("resultado") or {}
        for g in (c["setup"], "todas", "aptas" if c["apta_exploracion"] else "no_aptas"):
            x = res.setdefault(g, {"n": 0, "cerradas": 0, "abiertas": 0, "r": []})
            x["n"] += 1
            if r.get("estado") == "cerrada":
                x["cerradas"] += 1
                x["r"].append(r["r"] or 0.0)
            else:
                x["abiertas"] += 1
    for x in res.values():
        rr = x.pop("r")
        x["r_medio"] = round(sum(rr) / len(rr), 3) if rr else None
        x["aciertos_pct"] = round(sum(1 for v in rr if v > 0) / len(rr) * 100, 1) if rr else None
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    # mercado de cada clave del universo: con esto score arma los gemelos de la misma fecha (CIOW_20261226_1)
    with open(os.path.join(a.data, "hist", "mercados.json"), "w") as fh:
        json.dump({"asof": stamp, "nota": "mercado de cada instrumento del generador de candidatas; us_corta: menos de 200 ruedas de historia", "items": {k: m for k, m, _ in U}}, fh, ensure_ascii=False, separators=(",", ":"))
    orden = sorted(nuevas, key=lambda c: (not c["apta_exploracion"], c["ruedas"], c["mercado"], c["setup"], c["instrument"]))
    dump = lambda ruta, o: json.dump(o, open(ruta, "w"), ensure_ascii=False, separators=(",", ":"))
    dump(os.path.join(a.data, "quotes", "candidatas.json"), {"asof": stamp, "ultima_rueda_us": ult_us, "total": len(nuevas), "aptas": sum(c["apta_exploracion"] for c in nuevas),
         "setups": {k: {"direccion": v[0], "stop_atr": v[1], "t1_atr": v[2], "salida": v[3], "horizonte_dias": v[4]} for k, v in SETUPS.items()},
         "candidatas": orden, "registro": {"desde": log["desde"], "resumen": res}})
    log["actualizado"] = stamp
    dump(logf, log)
    print(json.dumps({"candidatas": len(nuevas), "aptas": sum(c["apta_exploracion"] for c in nuevas), "nuevas_en_registro": agregadas, "registro": len(log["casos"])}))


if __name__ == "__main__":
    main()
