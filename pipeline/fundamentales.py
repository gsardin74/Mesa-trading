#!/usr/bin/env python3
"""Fundamentals para la capa de datos (sin IA). Lo llama extras.py en cada completa; cada archivo se renueva una vez por día como mucho.

quotes/us_fundamentals.json  múltiplos y márgenes de las acciones de EE.UU. del universo (EQ_20261209_2)
quotes/us_earnings.json      próxima fecha de resultados (estimada o confirmada), horario y consenso del trimestre para las que reportan en 21 días
quotes/fundamentals_ar.json  lo mismo para las acciones argentinas con ADR (AR_20261228_3); las que no tienen ADR quedan listadas sin dato
hist/sp500_fwd_pe.csv        P/E forward 12 meses del S&P 500 de cada FactSet Earnings Insight semanal (RAT_20261222_1)

Fuentes: stockanalysis.com (datos de S&P Global) y el PDF público de FactSet. Un dato que no está queda en null: no se estima ninguno."""
import csv, datetime as dt, io, json, os, re, subprocess, sys, time, urllib.request

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36", "Accept": "*/*"}
SA = "https://stockanalysis.com/stocks/%s/%s__data.json"
FS = "https://advantage.factset.com/hubfs/Website/Resources%%20Section/Research%%20Desk/Earnings%%20Insight/EarningsInsight_%s.pdf"
ADR = {"GGAL": "ggal", "BMA": "bma", "BBAR": "bbar", "SUPV": "supv", "YPFD": "ypf", "PAMP": "pam", "TGSU2": "tgs", "CEPU": "cepu", "EDN": "edn", "VIST": "vist",
       "LOMA": "loma", "TECO2": "teo", "IRSA": "irs", "CRES": "cresy"}
CAMPOS = {"pe": "pe", "peForward": "pe_forward", "ps": "ps", "pb": "p_vl", "pfcf": "p_fcf", "pegRatio": "peg", "evEbitda": "ev_ebitda", "evFcf": "ev_fcf", "evSales": "ev_ventas",
          "debtEquity": "deuda_patrimonio", "debtEbitda": "deuda_ebitda", "interestCoverage": "cobertura_intereses", "currentRatio": "liquidez_corriente", "roe": "roe_pct", "roic": "roic_pct",
          "grossMargin": "margen_bruto_pct", "operatingMargin": "margen_operativo_pct", "profitMargin": "margen_neto_pct", "fcfMargin": "margen_fcf_pct", "fcfYield": "fcf_yield_pct",
          "marketcap": "cap_usd", "enterpriseValue": "ev_usd", "shortFloat": "short_float_pct"}
MESES = {m: i + 1 for i, m in enumerate("January February March April May June July August September October November December".split())}


def bajar(u, timeout=20):
    with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=timeout) as r:
        return r.read()


def plano(a, i=0, d=0):
    """Desarma el formato de __data.json: una lista plana donde cada valor es un índice a la misma lista."""
    if not isinstance(i, int) or isinstance(i, bool) or i < 0 or i >= len(a) or d > 12:
        return None
    v = a[i]
    if isinstance(v, dict):
        return {k: plano(a, x, d + 1) for k, x in v.items()}
    if isinstance(v, list):
        return [plano(a, x, d + 1) for x in v] if all(isinstance(x, int) and not isinstance(x, bool) for x in v) else v
    return v


def nodos(j):
    return [plano(n["data"]) for n in (j or {}).get("nodes") or [] if isinstance(n, dict) and n.get("data")]


def num(s):
    """'3.44T', '34.22%', '1,553,565', '-0.21%', 'n/a' -> número o None."""
    m = re.fullmatch(r"([+\-−]?)\$?([\d,]*\.?\d+)([KMBT]?)%?", str(s or "").strip())
    if not m:
        return None
    x = float(m.group(2).replace(",", "")) * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12}[m.group(3)]
    return -x if m.group(1) in ("-", "−") else x


def fecha_en(s):
    m = re.search(r"(%s) (\d{1,2}), (\d{4})" % "|".join(MESES), s or "")
    return dt.date(int(m.group(3)), MESES[m.group(1)], int(m.group(2))).isoformat() if m else None


def estadisticas(j):
    """(campos, resultados) de la página de estadísticas ya bajada."""
    est = next((r for r in nodos(j) if isinstance(r, dict) and r.get("ratios")), None)
    if not est:
        raise ValueError("sin estadísticas")
    c = {}
    for sec in est.values():
        for x in (sec.get("data") if isinstance(sec, dict) else None) or []:
            if isinstance(x, dict) and x.get("id") in CAMPOS:
                v = num(x.get("hover") if num(x.get("hover")) is not None else x.get("value"))
                c[CAMPOS[x["id"]]] = v
    t = ((est.get("dates") or {}).get("text")) or ""
    r = {"proxima": None, "ultima": None, "horario": None, "confirmada": None}
    m = re.search(r"next (estimated|confirmed) earnings date is ([^.]*)", t)
    if m:
        r.update(proxima=fecha_en(m.group(2)), confirmada=m.group(1) == "confirmed",
                 horario="antes de la apertura" if "before market open" in m.group(2) else "después del cierre" if "after market close" in m.group(2) else None)
    m = re.search(r"last earnings date was ([^.]*)", t)
    if m:
        r["ultima"] = fecha_en(m.group(1))
    return c, r


def consenso(j):
    """Consenso del trimestre que viene (BPA ajustado e ingresos), con su período y cantidad de analistas."""
    ns = [r for r in nodos(j) if isinstance(r, dict)]
    e = next((r["estimates"] for r in ns if r.get("estimates")), None)
    inf = next((r["info"] for r in ns if isinstance(r.get("info"), dict)), None)
    q = (((e or {}).get("stats") or {}).get("quarterly")) or {}
    tb = (((e or {}).get("table") or {}).get("quarterly")) or {}
    n = lambda v: v if isinstance(v, (int, float)) else None
    i = tb.get("lastDate")
    i = i + 1 if isinstance(i, int) else None
    g = lambda k: (tb.get(k) or [])[i] if i is not None and i < len(tb.get(k) or []) else None
    return {"bpa": n((q.get("epsThis") or {}).get("this")), "bpa_hace_un_anio": n((q.get("epsThis") or {}).get("last")), "ingresos": n((q.get("revenueThis") or {}).get("this")),
            "ingresos_hace_un_anio": n((q.get("revenueThis") or {}).get("last")), "periodo_cierre": g("dates") if isinstance(g("dates"), str) else None, "analistas": n(g("analysts")),
            "moneda": ((inf.get("curr") or {}).get("financial") or "USD") if inf else None}


def leer(out, rel, default=None):
    try:
        with open(os.path.join(out, rel)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def fresco(out, rel, ahora, horas=20):
    a = (leer(out, rel, {}) or {}).get("asof")
    return bool(a) and (ahora - dt.datetime.fromisoformat(a.replace("Z", "+00:00"))).total_seconds() < horas * 3600


def recorrer(tickers, pausa=0.25, tope_s=240):
    """{clave: (campos, resultados)} y fallas. Corta si el sitio deja de responder (5 fallas seguidas) o se pasa de tiempo."""
    ok, mal, seguidas, t0 = {}, {}, 0, time.time()
    for clave, sym in tickers:
        if seguidas >= 5 or time.time() - t0 > tope_s:
            mal[clave] = "omitido"
            continue
        try:
            ok[clave] = estadisticas(json.loads(bajar(SA % (sym, "statistics/"))))
            seguidas = 0
        except Exception as e:  # noqa: BLE001  una acción sin página no frena al resto
            mal[clave] = repr(e)[:100]
            seguidas += 1
        time.sleep(pausa)
    return ok, mal


def eeuu(out, uni, ahora, escribir):
    hoy = ahora.date()
    syms = [(s, s.lower()) for s in list(uni.get("us_stocks") or []) + list(uni.get("us_ampliado") or [])]
    ok, mal = recorrer(syms)
    if len(ok) < len(syms) * 0.5:
        raise RuntimeError("sólo %d de %d: %s" % (len(ok), len(syms), list(mal.items())[:2]))
    ant = (leer(out, "quotes/us_earnings.json", {}) or {}).get("items") or {}
    er = {}
    for s, (_, r) in ok.items():
        p = r["proxima"] if r["proxima"] and r["proxima"] >= hoy.isoformat() else None
        er[s] = {"fecha": p, "horario": r["horario"] if p else None, "confirmada": r["confirmada"] if p else None,
                 "dias": (dt.date.fromisoformat(p) - hoy).days if p else None, "ultima": r["ultima"] or (ant.get(s) or {}).get("ultima"), "consenso": None}
    seguidas, t0 = 0, time.time()
    for s in sorted((s for s, x in er.items() if x["dias"] is not None and x["dias"] <= 21), key=lambda s: er[s]["dias"])[:70]:
        if seguidas >= 5 or time.time() - t0 > 120:
            er[s]["consenso_error"] = "omitido"
            continue
        try:
            er[s]["consenso"] = consenso(json.loads(bajar(SA % (s.lower(), "forecast/"))))
            seguidas = 0
        except Exception as e:  # noqa: BLE001
            er[s]["consenso_error"] = repr(e)[:80]
            seguidas += 1
        time.sleep(0.25)
    fuente = "stockanalysis.com (S&P Global)"
    escribir(out, "quotes/us_fundamentals.json", {"asof": sello(ahora), "fuente": fuente, "nota": "porcentajes en %; cap_usd y ev_usd en USD; pe_forward sobre el consenso a 12 meses; null = sin dato", "items": {s: c for s, (c, _) in sorted(ok.items())}, "sin_dato": mal})
    escribir(out, "quotes/us_earnings.json", {"asof": sello(ahora), "fuente": fuente,
             "nota": "confirmada = false: fecha estimada por la fuente, verificarla antes de decidir; consenso (BPA ajustado e ingresos del trimestre, en la moneda en que reporta la empresa: campo moneda) sólo para las que reportan en 21 días",
             "proximas": sorted(([x["fecha"], s] for s, x in er.items() if x["fecha"]))[:60], "items": dict(sorted(er.items()))})
    return len(ok)


def argentina(out, uni, ahora, escribir):
    panel = list(uni.get("ar_stocks") or [])
    ok, mal = recorrer(list(ADR.items()))  # VIST no está en el panel (es CEDEAR y ADR) y también interesa
    if not ok:
        raise RuntimeError("sin datos: %s" % list(mal.items())[:2])
    escribir(out, "quotes/fundamentals_ar.json", {"asof": sello(ahora), "fuente": "stockanalysis.com (S&P Global), sobre el ADR",
             "nota": "múltiplos del ADR (precio de Nueva York, a CCL; ganancias y balance en pesos pasados a dólares por la fuente, con ajuste por inflación contable: comparar entre papeles argentinos, no contra EE.UU.); en bancos usar p_vl y roe_pct (sin EV); ultimo_balance: última fecha de resultados que informa la fuente, puede venir atrasada; las acciones sin ADR no tienen dato",
             "items": {k: {"adr": ADR[k].upper(), **c, "ultimo_balance": r["ultima"], "proximo_balance": r["proxima"], "proximo_confirmado": r["confirmada"]} for k, (c, r) in sorted(ok.items())},
             "sin_dato": sorted(set(panel) - set(ok))})
    return len(ok)


def pe_factset(texto):
    """P/E forward 12 meses del S&P 500 y promedios de 5 y 10 años en el texto de Earnings Insight; None si no está."""
    t = re.sub(r"\s+", " ", texto)
    m = re.search(r"forward 12-month P/E ratio (?:for the S&P 500 )?is (\d+\.\d)", t)
    if not m:
        return None
    c = t[m.end():m.end() + 260]
    p5, p10 = re.search(r"5-year average \(?(?:of )?(\d+\.\d)", c), re.search(r"10-year average \(?(?:of )?(\d+\.\d)", c)
    return {"fwd_pe": float(m.group(1)), "pe_prom_5a": float(p5.group(1)) if p5 else None, "pe_prom_10a": float(p10.group(1)) if p10 else None}


def texto_pdf(b):
    try:
        import pypdf
    except ImportError:
        import site
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--break-system-packages", "pypdf"], check=True)
        sys.path.append(site.getusersitepackages())
        import pypdf
    return "\n".join((p.extract_text() or "") for p in pypdf.PdfReader(io.BytesIO(b)).pages[:14])


def sp500_pe(out, ahora, tope=12, semanas=60, bajar_=None, texto_=None):
    """Una fila por informe semanal. Va hacia atrás hasta un año y pico, de a pocos por corrida. date = viernes del informe; base = jueves anterior."""
    f, meta_f = os.path.join(out, "hist/sp500_fwd_pe.csv"), "hist/sp500_fwd_pe_meta.json"
    cols = ["date", "fwd_pe", "pe_prom_5a", "pe_prom_10a", "base"]
    rows = {}
    if os.path.exists(f):
        with open(f) as fh:
            rows = {r["date"]: r for r in csv.DictReader(fh)}
    no = set((leer(out, meta_f, {}) or {}).get("sin_informe") or [])
    hoy = ahora.date()
    v = hoy - dt.timedelta(days=(hoy.weekday() - 4) % 7)
    pend = [d for d in (v - dt.timedelta(days=7 * i) for i in range(semanas)) if d.isoformat() not in rows and d.isoformat() not in no]
    nuevos, falla, t0 = 0, None, time.time()
    for d in pend[:tope]:
        if time.time() - t0 > 120:
            break
        try:
            b = (bajar_ or bajar)(FS % d.strftime("%m%d%y"))
            if b[:4] != b"%PDF":
                raise ValueError("la respuesta no es un PDF")
            x = pe_factset((texto_ or texto_pdf)(b))
        except Exception as e:  # noqa: BLE001  sólo un 404 dice que esa semana no hubo informe; con otra falla se guarda lo bajado y se corta
            if getattr(e, "code", None) != 404:
                falla = e
                break
            x = None
        if x:
            rows[d.isoformat()] = {"date": d.isoformat(), **x, "base": (d - dt.timedelta(days=1)).isoformat()}
            nuevos += 1
        elif (hoy - d).days >= 5:
            no.add(d.isoformat())  # semana sin informe (feriados y fin de año): no se vuelve a pedir
    if not rows:
        raise falla or RuntimeError("sin informes de FactSet")
    os.makedirs(os.path.dirname(f), exist_ok=True)
    with open(f, "w", newline="") as fh:
        w = csv.DictWriter(fh, cols)
        w.writeheader()
        for k in sorted(rows):
            w.writerow({c: rows[k].get(c) if rows[k].get(c) is not None else "" for c in cols})
    with open(os.path.join(out, meta_f), "w") as fh:
        json.dump({"asof": sello(ahora), "fuente": "FactSet Earnings Insight (PDF público semanal)", "sin_informe": sorted(no),
                   "nota": "P/E sobre el BPA forward a 12 meses; base: precio del jueves anterior al informe (inferido del calendario de publicación); el informe no trae el BPA forward en dólares"}, fh, ensure_ascii=False)
    if falla:
        raise falla
    return nuevos


def sello(ahora):
    return ahora.strftime("%Y-%m-%dT%H:%M:%SZ")
