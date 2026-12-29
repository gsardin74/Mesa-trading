#!/usr/bin/env python3
"""Pruebas de la capa de datos sin red: un servidor caído no frena la completa y el respaldo de EE.UU. entra bien."""
import csv, datetime as dt, importlib.util, json, os, sys, tempfile, time, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
DAYS = [(dt.date(2026, 12, 17) - dt.timedelta(days=i)).isoformat() for i in range(420) if (dt.date(2026, 12, 17) - dt.timedelta(days=i)).weekday() < 5][::-1]


def run(now, nasdaq, sa=True, last_old="2026-12-16", mode="full"):
    """Corre main() con la red simulada. nasdaq: 'mudo' | 'ok'. Devuelve (módulo, carpeta, pedidos por servidor)."""
    spec = importlib.util.spec_from_file_location("fetch_t", os.path.join(HERE, "pipeline", "fetch.py"))
    F = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(F)
    F.NOW = now
    F.TODAY = now.date()
    F.STAMP = now.isoformat().replace("+00:00", "Z")
    out, calls = tempfile.mkdtemp(), {}
    uni = {"us_etfs": ["SPY", "QQQ", "IBIT"], "us_stocks": ["LLY", "MSFT"], "ar_stocks": ["GGAL"], "ar_bonds": ["AL30", "AL30D"],
           "ar_dynamic": {}, "fred": ["DGS10"], "crypto": {"BTC": "XBTUSD"}, "news": []}
    json.dump(uni, open(out + "/uni.json", "w"))
    os.makedirs(out + "/hist/us")
    for s in uni["us_etfs"] + uni["us_stocks"]:
        F.wcsv(out, "hist/us/%s.csv" % s, [dict(date=d, o=99, h=101, l=98, c=99.5, v=1) for d in DAYS if d <= last_old], ["date", "o", "h", "l", "c", "v"])
    F.wjson(out, "hist/us_meta.json", {s: {"deep": "2026-12-06"} for s in uni["us_etfs"] + uni["us_stocks"]})
    et = now - dt.timedelta(hours=5)
    hoy = et.date().isoformat()
    cerrada = not (9.5 <= et.hour + et.minute / 60 < 16)
    rueda = hoy if et.hour >= 9 else DAYS[-1]

    class R:
        def __init__(self, b): self.b = b
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return self.b

    def urlopen(req, timeout=None):
        u = req.full_url
        host = urllib.parse.urlsplit(u).netloc
        calls[host] = calls.get(host, 0) + 1
        if host == "stockanalysis.com" and sa:
            if "/quotes/" in u:
                d = {"p": 110.0, "cp": 1.5, "u": "Dec, 4:00 PM EST", "ms": "closed" if cerrada else "open", "td": rueda, "ep": 111.0, "ecp": 0.9, "eu": "x"}
                return R(json.dumps({"data": d}).encode())
            ds = sorted(set(DAYS[-128:] + [hoy]), reverse=True)
            return R(json.dumps({"data": [{"t": d, "o": 100, "h": 112, "l": 97, "c": 110, "v": 5.4} for d in ds]}).encode())
        if host == "api.nasdaq.com" and nasdaq == "ok":
            if "/info" in u:
                d = {"marketStatus": "Closed", "primaryData": {"lastSalePrice": "$105", "percentageChange": "1%", "lastTradeTimestamp": "Closed at Dec 17, 2026 4:00 PM ET"}}
            else:
                d = {"tradesTable": {"rows": [{"date": "12/17/2026", "open": "1", "high": "106", "low": "1", "close": "105", "volume": "9"}]}}
            return R(json.dumps({"data": d}).encode())
        raise TimeoutError("The read operation timed out")

    F.urllib.request.urlopen = urlopen
    real_sleep, time.sleep = time.sleep, lambda *_: None
    argv, sys.argv = sys.argv, ["fetch.py", "--mode", mode, "--out", out, "--universe", out + "/uni.json"]
    try:
        F.main()
    finally:
        time.sleep, sys.argv = real_sleep, argv
    return F, out, calls


def bars(out, s):
    return list(csv.DictReader(open("%s/hist/us/%s.csv" % (out, s))))


U = dt.timezone.utc
# 1. antes de la apertura, Nasdaq mudo: corte a los 3 símbolos, entra la rueda del 17 y no la de hoy; la historia vieja no se toca
F, o, c = run(dt.datetime(2026, 12, 18, 11, 0, tzinfo=U), "mudo")
m = json.load(open(o + "/manifest.json"))
assert c["api.nasdaq.com"] == 6, c
for s in ("SPY", "IBIT", "LLY"):
    b = bars(o, s)
    assert b[-1]["date"] == "2026-12-17" and float(b[-1]["c"]) == 110, b[-1]
    assert float(b[-30]["c"]) == 99.5
assert m["us_provisional_bars"] is None and m["last_full"] and "nasdaq" in m["failed_sources"], m
lt = json.load(open(o + "/latest.json"))["items"]["SPY"]
assert lt["src"] == "stockanalysis.com (cierre)" and lt["ext_px"] == 111
pu = json.load(open(o + "/engine/prices_universe.json"))["items"]["LLY.US"]
assert pu["source"].startswith("stockanalysis") and "provisional" not in pu["closes"][-1]
# 2. después del cierre: la barra de hoy entra marcada como provisoria (marca el NAV, no ejecuta)
F, o, c = run(dt.datetime(2026, 12, 18, 21, 45, tzinfo=U), "mudo")
m = json.load(open(o + "/manifest.json"))
assert bars(o, "LLY")[-1]["date"] == "2026-12-18" and m["us_provisional_bars"]["n"] == 5 and m["us_provisional_bars"]["date"] == "2026-12-18"
assert json.load(open(o + "/engine/prices_universe.json"))["items"]["LLY.US"]["closes"][-1]["provisional"] is True
# 3. con la rueda abierta, la barra parcial de hoy no entra a la historia
F, o, c = run(dt.datetime(2026, 12, 18, 16, 0, tzinfo=U), "mudo")
assert bars(o, "SPY")[-1]["date"] == "2026-12-17"
# 4. Nasdaq responde: manda Nasdaq y el respaldo no se usa
F, o, c = run(dt.datetime(2026, 12, 18, 11, 0, tzinfo=U), "ok")
assert "stockanalysis.com" not in c and float(bars(o, "SPY")[-1]["c"]) == 105 and json.load(open(o + "/manifest.json"))["sources"]["nasdaq"]["ok"]
# 5. todo caído: termina igual, no rompe la historia y lo informa
F, o, c = run(dt.datetime(2026, 12, 18, 11, 0, tzinfo=U), "mudo", sa=False)
assert bars(o, "SPY")[-1]["date"] == "2026-12-16" and max(c.values()) <= 6, c
assert "sa_hist:SPY" in json.load(open(o + "/manifest.json"))["failed_sources"]
# 6. en vivo: sin Nasdaq hay precio de EE.UU.
F, o, c = run(dt.datetime(2026, 12, 18, 16, 0, tzinfo=U), "mudo", mode="live")
assert json.load(open(o + "/latest.json"))["items"]["QQQ"]["src"] == "stockanalysis.com"
# 7. freno cambiario del carry: 20 ruedas hábiles sin feriados ni no laborables, último valor publicado si falta el día base
#    (AR_20261211_2; la prueba aprobada en la tarjeta: con datos al 11-dic, +5,42% con base 5-nov)
A35 = {"2026-11-04": 1548.4941, "2026-11-05": 1545.3974, "2026-11-11": 1547.9128, "2026-11-12": 1544.432, "2026-11-13": 1547.0336,
       "2026-12-04": 1619.0835, "2026-12-09": 1624.4364, "2026-12-10": 1628.0915, "2026-12-11": 1629.1393}
FER, NL = ["2026-11-09", "2026-11-23", "2026-12-08"], ["2026-12-07"]
r = F.a3500_20r([{"date": d, "v": str(v)} for d, v in A35.items()], FER, NL)
assert r["base_objetivo"] == "2026-11-10" and r["base_date"] == "2026-11-05" and abs(r["chg_pct"] - 5.42) < 0.005, r
assert F.a3500_20r([], FER, NL) is None
# 8. variación de un ETF el día que corta dividendo: se publica la de los cierres y queda anotada (BO_20261218_2)
B = [{"date": "2026-12-16", "c": "696.15"}, {"date": "2026-12-17", "c": "719.14"}, {"date": "2026-12-18", "c": "727.37"}]
F.CHG_MISMATCH.clear()
assert F.own_chg("SPY", 727.37, 1.47, "2026-12-18", B) == (1.144, 1.47) and abs(F.CHG_MISMATCH[0]["diferencia_usd"] - 2.31) < 0.05, F.CHG_MISMATCH
assert F.own_chg("QQQ", 677.80, 1.56, "2026-12-18", [{"date": "2026-12-17", "c": "667.39"}]) == (1.56, None) and len(F.CHG_MISMATCH) == 1
assert F.own_chg("SPY", 727.37, 1.47, "2026-12-18", B[:1]) == (1.47, None) and "días hábiles" in F.CHG_MISMATCH[1]["nota"]  # falta una rueda: no se pisa
# 9. split 2:1 de los SPDR sectoriales en BYMA (BO_20261216_1)
UNI = json.load(open(os.path.join(HERE, "pipeline", "universe.json")))["corporate_actions"]["splits"]
X = [dict(date=d, o=c, h=c, l=c, c=c, v=10) for d, c in (("2025-12-03", 69325.0), ("2025-12-04", 69450.0), ("2025-12-05", 34920.0), ("2025-12-09", 34420.0))]
y = F.adjust_splits(X, UNI["XLE"])
assert [r["c"] for r in y] == [34662.5, 34725.0, 34920.0, 34420.0] and F.adjust_splits(y, UNI["XLE"]) == y
# 10. curvas en pesos: la tasa en doceavos de año es (1 + TEA)^(1/12) − 1 y la de 30 días no cambia (AR_20261209_1)
spec = importlib.util.spec_from_file_location("ar_curves_t", os.path.join(HERE, "pipeline", "ar_curves.py"))
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)
cv = C.build({"ar_notes": {"T30A7": {"symbol": "T30A7", "c": 143.42, "v": 1}}, "ar_bonds": {"TZXA7": {"symbol": "TZXA7", "c": 132.3, "v": 1}}},
             [{"date": "2026-12-03", "v": "882.13642360883"}], dt.date(2026, 12, 20), tuple(FER + NL))
f, c_, b_ = cv["pesos_fixed"][0], cv["pesos_cer"][0], cv["breakevens"][0]
assert f["tem"] == 0.021607 and abs((1 + f["tea"]) ** (1 / 12) - 1 - f["tem_365_12"]) < 2e-6 and f["tem_365_12"] > f["tem"], f
assert abs((1 + c_["tir_real"]) ** (1 / 12) - 1 - c_["tem_real_365_12"]) < 2e-6, c_
assert abs((1 + f["tem_365_12"]) / (1 + c_["tem_real_365_12"]) - 1 - b_["infl_breakeven_mensual_365_12"]) < 2e-6, b_


# 11. estrategias: estado de las reglas para CP-1 y núcleo con financiación real, sin tocar la curva registrada
def estrategias(drift):
    import random
    random.seed(3)
    out = tempfile.mkdtemp()
    os.makedirs(out + "/hist/us")
    os.makedirs(out + "/engine")
    dias = [(dt.date(2026, 12, 18) - dt.timedelta(days=i)).isoformat() for i in range(1200) if (dt.date(2026, 12, 18) - dt.timedelta(days=i)).weekday() < 5][::-1]
    for s in ("SPY", "QQQ"):
        px = 100.0
        with open(out + "/hist/us/%s.csv" % s, "w") as fh:
            fh.write("date,o,h,l,c,v\n")
            for d in dias:
                px *= 1 + drift + random.gauss(0, 0.006)
                fh.write("%s,%.4f,%.4f,%.4f,%.4f,1\n" % (d, px, px, px, px))
    json.dump({"items": {}}, open(out + "/engine/prices_universe.json", "w"))
    cfg = json.load(open(os.path.join(HERE, "pipeline", "strategies.json")))
    cfg["strategies"] = [x for x in cfg["strategies"] if x["id"] in ("lrs_v1", "lrs_v2", "trend_multi_v1")]
    json.dump(cfg, open(out + "/cfg.json", "w"))
    import subprocess
    r = subprocess.run([sys.executable, os.path.join(HERE, "pipeline", "strategies.py"), "--data", out, "--engine", os.path.join(HERE, "engine.py"),
                        "--params", os.path.join(HERE, "params.json"), "--config", out + "/cfg.json"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.load(open(out + "/engine/prices_universe.json"))["rules"], json.load(open(out + "/strategies/lrs_v1.json"))


ru, l1 = estrategias(0.0012)

assert ru["en_cash"] is False and ru["reglas"]["lrs_v1"]["en_cash"] is False, ru
fl = l1["neto_realista"]["filas"]
assert fl[0]["cagr_pct"] == l1["backtest"]["cagr_pct"] and fl[0]["financiacion_usd"] == 0, fl[0]  # sin financiación reproduce la regla registrada
assert fl[0]["cagr_pct"] > fl[1]["cagr_pct"] > fl[2]["cagr_pct"] > fl[3]["cagr_pct"] and any(x["financiacion"].startswith("swap") for x in fl), fl
assert l1["neto_realista"]["forward"]["financiacion_usd"] > 0
ru, _ = estrategias(-0.0012)
assert ru["en_cash"] is True, ru
# 12. FRED: con la clave se usa la API oficial; los faltantes (".") se saltean y un error no muestra la clave (ENG_20261220_1)
os.environ["FRED_API_KEY"] = "clave-de-prueba"
vistas = []


def get_json_falso(u, **kw):
    vistas.append(u)
    return {"observations": [{"date": "2026-12-16", "value": "3.89"}, {"date": "2026-12-17", "value": "3.71"}, {"date": "2026-12-18", "value": "."}]}


F.get_json = get_json_falso
assert F.fred("BAMLH0A0HYM2") == [{"date": "2026-12-16", "v": 3.89}, {"date": "2026-12-17", "v": 3.71}] and vistas[0].startswith("https://api.stlouisfed.org/")


def get_json_caido(u, **kw):
    raise F.urllib.error.HTTPError(u, 400, "Bad Request clave-de-prueba", {}, None)


F.get_json = get_json_caido
F.MANIFEST.clear()
assert F.source("fred:X", F.fred, "X") is None and "clave-de-prueba" not in json.dumps(F.MANIFEST) and "400" in F.MANIFEST["fred:X"]["error"], F.MANIFEST
del os.environ["FRED_API_KEY"]


# 13. registro forward: un precio revisado se informa como dato revisado (no es error); con los mismos precios, una diferencia
#     sigue marcando error (BO_20261222_1). rsi2_us_v1 publica el neto con la financiación de la cuenta (CLAUDE_20261223_5)
def estrategias_en(out, ids):
    import subprocess
    cfg = json.load(open(os.path.join(HERE, "pipeline", "strategies.json")))
    cfg["strategies"] = [x for x in cfg["strategies"] if x["id"] in ids]
    json.dump(cfg, open(out + "/cfg.json", "w"))
    r = subprocess.run([sys.executable, os.path.join(HERE, "pipeline", "strategies.py"), "--data", out, "--engine", os.path.join(HERE, "engine.py"),
                        "--params", os.path.join(HERE, "params.json"), "--config", out + "/cfg.json"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return {i: json.load(open(out + "/strategies/%s.json" % i)) for i in ids}


import random
random.seed(5)
o13 = tempfile.mkdtemp()
os.makedirs(o13 + "/hist/us")
os.makedirs(o13 + "/engine")
d13 = [(dt.date(2026, 12, 22) - dt.timedelta(days=i)).isoformat() for i in range(1200) if (dt.date(2026, 12, 22) - dt.timedelta(days=i)).weekday() < 5][::-1]
for s in ("SPY", "QQQ"):
    px = 100.0
    with open(o13 + "/hist/us/%s.csv" % s, "w") as fh:
        fh.write("date,o,h,l,c,v\n")
        for d in d13:
            px *= 1 + 0.0008 + random.gauss(0, 0.006)
            fh.write("%s,%.4f,%.4f,%.4f,%.4f,1\n" % (d, px, px, px, px))
json.dump({"items": {}}, open(o13 + "/engine/prices_universe.json", "w"))
ids13 = ("nucleo_bh_v1", "rsi2_us_v1")
r13 = estrategias_en(o13, ids13)
lg = o13 + "/strategies/forward_log/nucleo_bh_v1.jsonl"
lin = [json.loads(x) for x in open(lg)]
assert lin and lin[-1].get("bars_sha") and lin[-1].get("closes_sha"), lin
assert "neto_realista" in r13["rsi2_us_v1"] and r13["rsi2_us_v1"]["neto_realista"]["filas"][0]["financiacion_usd"] == 0, r13["rsi2_us_v1"].keys()
assert any(f["financiacion"].startswith("swap") for f in r13["rsi2_us_v1"]["neto_realista"]["filas"])
# el cierre de SPY del último día se revisa: la diferencia queda como dato revisado y el chequeo sigue en ok
rows = open(o13 + "/hist/us/SPY.csv").read().splitlines()
d_, o_, h_, l_, c_, v_ = rows[-1].split(",")
rows[-1] = ",".join([d_, o_, h_, l_, "%.4f" % (float(c_) * 1.01), v_])
open(o13 + "/hist/us/SPY.csv", "w").write("\n".join(rows) + "\n")
fc = estrategias_en(o13, ids13)["nucleo_bh_v1"]["forward_check"]
assert fc["ok"] and fc["datos_revisados"] == 1 and fc["diferencias"][0]["dato_revisado"], fc
assert len([json.loads(x) for x in open(lg)]) == len(lin)  # el registro no se reescribe
# mismos precios que el registro pero otro NAV: es un error
open(lg, "w").write("")
estrategias_en(o13, ids13)  # vuelve a registrar el día con los precios vigentes
vig = [json.loads(x) for x in open(lg)][-1]
vig["nav"] = round(vig["nav"] + 5, 2)
open(lg, "w").write(json.dumps(vig) + "\n")
fc2 = estrategias_en(o13, ids13)["nucleo_bh_v1"]["forward_check"]
assert not fc2["ok"] and fc2["datos_revisados"] == 0 and fc2["diferencias"], fc2
# complementos del 23-dic (cola técnica): opciones, ADR, especie D, LELINK, calendario, control de calidad, puerta de reglas
import datetime as _dt, importlib.util as _iu, os as _os, tempfile as _tf
_R = _os.path.dirname(_os.path.abspath(__file__))


def _mod(n, d="pipeline"):
    s = _iu.spec_from_file_location(n, _os.path.join(_R, d, n + ".py")); m = _iu.module_from_spec(s); s.loader.exec_module(m); return m


X, C, F2, G = _mod("extras"), _mod("ar_curves"), _mod("fetch"), _mod("puerta_reglas", "research")
_h = _dt.date(2026, 12, 23)
o = X.opcion("GFGC5400FE", _h); assert (o["underlying"], o["type"], o["strike"], o["expiry"], o["lectura"]) == ("GGAL", "call", 5400.0, "2027-02-19", "segura")
o = X.opcion("ALUV700.AB", _h); assert (o["type"], o["strike"], o["expiry"]) == ("put", 700.0, "2027-04-16")
assert X.opcion("BMAV10000A", _h)["lectura"] == "dudosa" and X.opcion("YPFC10000F", _h)["expiry"] == "2027-02-19" and X.opcion("ZZZC10FE", _h) is None and X.opcion("GFG", _h) is None
assert X.tercer_viernes(2027, 2, {"2027-02-19"}).isoformat() == "2027-02-18"
_c = {"BBD": {"c": 4350.0}, "BB": {"c": 7605.0}, "MSFTD": {"c": 16.11}, "MSFT": {"c": 26800.0}}
assert not F2.es_especie_d("BBD", _c, 1664.0) and F2.es_especie_d("MSFTD", _c, 1664.0) and F2.es_especie_d("SPYD", {}, None)
_f = [{"meses_365_12": m, "tem_medio_365_12": 0.022, "punta_ancha": False} for m in (1.0, 4.0)]
d = C.dollar_linked({"D31M7": {"px_bid": 160000.0, "px_ask": 160150.0, "q_op": 361}, "D10Y7": {"px_bid": 158500.0, "px_ask": 162750.0, "q_op": 8}, "DICP": {"px_bid": 1, "px_ask": 1}},
                    _f, [{"date": "2026-12-22", "v": "1627.707"}], _dt.date(2026, 12, 24), {"ticker": "T30A7", "meses_365_12": 4.175})
assert [x["ticker"] for x in d["items"]] == ["D31M7", "D10Y7"] and d["deval_ref"]["con"] == ["D31M7"] and 0.016 < d["items"][0]["deval_implicita_365_12"] < 0.0175 and d["items"][1]["punta_ancha"]
assert C.interp([(1, 10), (3, 30)], 2) == (20, False) and C.interp([(1, 10), (3, 30)], 9) == (30, True)
_z = [dict(ticker=a_, maturity="x", days=int(m_ * C.MES), meses_365_12=m_, v=v_, punta_pct=0.1, tem_medio_365_12=0.02, tem_365_12=0.02) for a_, m_, v_ in (("A", 2.1, 5e9), ("B", 4.2, 1e8), ("C", 5.2, 2e8))]
assert C.ref_carry(_z, [])["fija"] is None and C.ref_carry(_z, [], {"B": 1.2e10, "C": 8e9})["fija"]["ticker"] == "B"  # rueda recién abierta: manda el volumen de la anterior
assert F2.sumar_provisorias({"date": "2026-12-23", "n": 1, "symbols": ["SPY"]}, {"date": "2026-12-23", "symbols": ["RTX"]})["symbols"] == ["RTX", "SPY"]
assert F2.sumar_provisorias({"date": "2026-12-23", "n": 1, "symbols": ["SPY"]}, {"date": "2026-12-22", "symbols": ["RTX"]})["n"] == 1 and F2.sumar_provisorias(None, None) is None
assert F2.sumar_provisorias(None, {"date": "2026-12-23", "symbols": ["RTX"]})["date"] == "2026-12-23"
k = X.calendario(_h); assert k["events"][0]["date"] == "2026-12-23" and not k["por_vencer"] and all(_dt.date.fromisoformat(e["date"]).weekday() < 5 for e in k["events"])
assert X.calendario(_dt.date(2027, 11, 25))["por_vencer"]
with _tf.TemporaryDirectory() as t_:
    for p_, v_ in (("hist/us_dividends.json", {"SPY": [{"ex": "2026-12-18"}], "QQQ": []}), ("hist/ar_meta.json", {"XD": {"kind": "cedears_d_derivado"}}), ("closes/2026-12-22.json", {"px": {"XD": [10.0, 100, "USD"]}})):
        X.escribir(t_, p_, v_)
    _os.makedirs(t_ + "/hist/ar", exist_ok=True); open(t_ + "/hist/ar/XD.csv", "w").write("date,o,h,l,c,v\n2026-12-22,9,9,9,9.8,900\n")
    _os.makedirs(t_ + "/hist/us", exist_ok=True); open(t_ + "/hist/us/SPY.csv", "w").write("date,o,h,l,c,v\n2026-12-21,7,7,7,7,0\n2026-12-22,7,8,6,7,50\n")
    q_ = X.qc(t_, _h); assert {(a["check"], a["symbol"]) for a in q_["avisos"]} == {("cedear_d_precio_pct", "XD"), ("cedear_d_volumen_veces", "XD"), ("barra_relleno_us", "SPY.US"), ("dividendo_referencias", "QQQ")}
    assert X.cedears_d(t_)["items"]["XD"]["adv_usd"] == 1000
import numpy as _np
_g = _np.random.default_rng(3); _r = _g.normal(0.0004, 0.01, (1500, 1))
assert G.ruido((_r > 0).astype(float), _r, [0.0])["pasa"] and not G.ruido(_np.ones((1500, 1)), _r, [0.0])["pasa"]
assert G.cortar(["2024-12-22", "2024-12-23", "2026-12-22"]) == (["2024-12-22"], ["2024-12-23", "2026-12-22"])
# cortes de cupón de los hard-dollar (AR_20261225_1): las caídas de AL35D y AL30D del 8-ene y del 8-jul-2026
_ct = C.cortes(("2026-07-09", "2026-07-10"))
assert [x["ex"] for x in _ct["AL35D"] if "2026" <= x["ex"] < "2027-02"] == ["2026-01-08", "2026-07-08", "2027-01-08"] and _ct["AL35"] == _ct["AL35D"], _ct["AL35D"][:4]
assert [x["amort"] for x in _ct["AL30D"] if x["ex"] == "2026-01-08"] == [8.0]
# cierre de EE.UU. contra data912 (BO_20261224_1): el cierre anterior implícito de data912 contra la barra de la rueda anterior
with _tf.TemporaryDirectory() as t2:
    _os.makedirs(t2 + "/hist/us", exist_ok=True)
    open(t2 + "/hist/us/SPY.csv", "w").write("date,o,h,l,c,v\n2026-12-21,700,701,699,700,9\n2026-12-22,707,708,706,707,9\n")
    open(t2 + "/hist/us/MSFT.csv", "w").write("date,o,h,l,c,v\n2026-12-21,100,101,99,100,9\n2026-12-22,103,104,102,103,9\n")
    X.escribir(t2, "quotes/usa_stocks.json", {"rows": [{"symbol": "SPY", "c": 707.0, "pct_change": 1.0}, {"symbol": "MSFT", "c": 103.0, "pct_change": 1.0}]})
    q2 = X.qc(t2, _h)
    assert [(a["symbol"], a["value"]) for a in q2["avisos"] if a["check"] == "cierre_us_segunda_fuente_pct"] == [("MSFT.US", -1.94)] and q2["resumen"]["cierre_us_segunda_fuente_pct"]["revisados"] == 2, q2
# Nasdaq caído con respaldo hace más de 72 h: sale de failed_sources y pasa a fuentes_degradadas_conocidas (BO_20261224_1)
F, o, c = run(dt.datetime(2026, 12, 22, 21, 45, tzinfo=U), "mudo")
m = json.load(open(o + "/manifest.json"))
assert "nasdaq" in m["fuentes_degradadas_conocidas"] and "nasdaq" not in m["failed_sources"] and m["fallando_desde"]["nasdaq"] == "2026-12-18T23:09:00Z", (m["failed_sources"], m.get("fuentes_degradadas_conocidas"))
# semana con viernes feriado: la semana cierra el jueves (MAC_20261228_1); sin calendario, como antes
sys.argv = ["strategies.py", "--data", o13, "--engine", os.path.join(HERE, "engine.py"), "--params", os.path.join(HERE, "params.json"), "--config", os.path.join(HERE, "pipeline", "strategies.json")]
_S = _mod("strategies"); _nyse = lambda d: d in _S.E.feriados_nyse(d.year)
for _j, _esp in (("2026-12-24", True), ("2026-12-31", True), ("2026-12-23", False), ("2027-01-07", False), ("2027-01-08", True)):
    assert _S.is_period_end([_j], 0, "weekly", _nyse) == _esp, _j
assert not _S.is_period_end(["2026-12-24"], 0, "weekly") and _S.is_period_end(["2026-12-31"], 0, "monthly", _nyse) and _S.is_period_end(["2026-12-24", "2026-12-28"], 0, "weekly")
# liquidez de la especie D en candidatas y technicals (EQ_20261225_2)
with _tf.TemporaryDirectory() as t3:
    X.escribir(t3, "quotes/cedears_d.json", {"items": {"MSFTD": {"adv_usd": 341214, "punta_pct": 0.55}, "CRMD": {"adv_usd": 7219, "punta_pct": 3.78}}})
    X.escribir(t3, "quotes/candidatas.json", {"candidatas": [{"instrument": "MSFT.US"}, {"instrument": "CRM.US"}, {"instrument": "GE.US"}, {"instrument": "ADA"}]})
    X.escribir(t3, "quotes/technicals.json", {"instruments": {"MSFT.US": {"close": 1}, "GGAL": {"close": 1}}})
    assert X.sumar_cedear_d(t3) == 4
    _q = [c.get("cedear_d") for c in X.leer(t3, "quotes/candidatas.json")["candidatas"]]
    assert _q[0]["apto_core"] and _q[0]["max_pos_usd"] == 34121 and not _q[1]["apto_core"] and _q[2] == {"existe": False} and _q[3] is None, _q
    assert "cedear_d" not in X.leer(t3, "quotes/technicals.json")["instruments"]["GGAL"]
# hard-dollar: puntas, volumen y TIR al punto medio (AR_20261228_1); devaluación por plazo sin letra de referencia (AR_20261225_2)
_hd = C.build({"ar_bonds": {"AL35D": {"c": 69.38, "px_bid": 61.5, "px_ask": 73.0, "v": 900000.0, "q_op": 40}, "GD30D": {"c": 60.0, "px_bid": 59.9, "px_ask": 60.1, "v": 13600.0, "q_op": 5}, "GD35D": {"c": 72.0, "px_bid": 71.9, "px_ask": 72.1, "v": 900000.0, "q_op": 90}}, "ar_notes": {}}, [], _dt.date(2026, 12, 28))["hard_dollar"]
_hd = {x["ticker"]: x for x in _hd}
_ho = C.build({"ar_bonds": {"GD30D": {"c": 60.0, "px_bid": 59.9, "px_ask": 60.1, "v": 13600.0, "q_op": 5}}, "ar_notes": {}}, [], _dt.date(2026, 12, 28), (), (), {"GD30D": 900000})["hard_dollar"][0]
assert _ho["operable"] and _ho["v_usd"] == 540000, _ho  # rueda recién abierta: manda el volumen de la anterior
assert _hd["AL35D"]["punta_ancha"] and _hd["AL35D"]["punta_pct"] > 17 and _hd["AL35D"]["tir_medio"] > _hd["AL35D"]["tir"] and _hd["GD30D"]["iliquida"] and not _hd["GD30D"]["operable"] and _hd["GD35D"]["operable"], _hd
_dl = C.dollar_linked({"D29E7": {"px_bid": 162000, "px_ask": 162050, "v": 1, "q_op": 50}, "D31M7": {"px_bid": 160000, "px_ask": 160100, "v": 1, "q_op": 50}}, [{"meses_365_12": 1.0, "tem_medio_365_12": 0.021}, {"meses_365_12": 5.0, "tem_medio_365_12": 0.022}], [{"date": "2026-12-28", "v": 1630.0}], _dt.date(2026, 12, 29))
assert _dl["deval_ref"] is None and [x["extrapolada"] for x in _dl["deval_plazos"]] == [False, True, True, True], _dl["deval_plazos"]
# fundamentals (RAT_20261222_1, EQ_20261209_2, AR_20261228_3): lectura de la página, fecha pasada descartada, P/E de FactSet y su historia
FU = _mod("fundamentales")
def _arma(v):  # el formato de __data.json: lista plana con índices
    a_ = []
    def pone(x):
        i = len(a_); a_.append(None)
        a_[i] = {k: pone(y) for k, y in x.items()} if isinstance(x, dict) else [pone(y) for y in x] if isinstance(x, list) else x
        return i
    pone(v); return {"nodes": [{"type": "data", "data": a_}]}
_pg = lambda txt: _arma({"valuation": {"data": [{"id": "marketcap", "title": "Market Cap", "value": "3.44T", "hover": "3,440,000,000,000"}, {"id": "enterpriseValue", "value": "n/a", "hover": "n/a"}]},
                         "ratios": {"data": [{"id": "pe", "value": "24.10", "hover": "24.103"}, {"id": "peForward", "value": "n/a"}]}, "dates": {"text": txt}})
_c, _r = FU.estadisticas(_pg("The next confirmed earnings date is Thursday, January 28, 2027, after market close."))
assert (_c["cap_usd"], _c["ev_usd"], _c["pe"], _c["pe_forward"]) == (3.44e12, None, 24.103, None) and _r == {"proxima": "2027-01-28", "ultima": None, "horario": "después del cierre", "confirmada": True}, (_c, _r)
assert FU.estadisticas(_pg("The last earnings date was Wednesday, March 8, 2023."))[1] == {"proxima": None, "ultima": "2023-03-08", "horario": None, "confirmada": None}
assert [FU.num(x) for x in ("-0.21%", "1,553,565", "n/a", "2.5B", None, "Jan 2")] == [-0.21, 1553565.0, None, 2.5e9, None, None]
_k = FU.consenso(_arma({"info": {"curr": {"price": "USD", "financial": "TWD"}}, "estimates": {"stats": {"quarterly": {"epsThis": {"last": 1.5, "this": 2.5}, "revenueThis": {"last": 10, "this": "[PRO]"}}},
                 "table": {"quarterly": {"lastDate": 0, "dates": ["2026-09-30", "2026-12-31"], "analysts": [9, 26]}}}}))
assert _k == {"bpa": 2.5, "bpa_hace_un_anio": 1.5, "ingresos": None, "ingresos_hace_un_anio": 10, "periodo_cierre": "2026-12-31", "analistas": 26, "moneda": "TWD"}, _k
with _tf.TemporaryDirectory() as t6:
    FU.bajar, _b0 = (lambda u: json.dumps(_pg("The last earnings date was Wednesday, November 11, 2026.")).encode()), FU.bajar
    FU.time.sleep, _s0 = (lambda s_: None), FU.time.sleep
    assert FU.argentina(t6, {"ar_stocks": ["GGAL", "ALUA"]}, _dt.datetime(2026, 12, 28, 22, tzinfo=U), X.escribir) == 14
    FU.bajar, FU.time.sleep = _b0, _s0
    _fa = X.leer(t6, "quotes/fundamentals_ar.json"); assert "VIST" in _fa["items"] and _fa["sin_dato"] == ["ALUA"] and _fa["items"]["YPFD"]["adr"] == "YPF" and _fa["items"]["GGAL"]["ultimo_balance"] == "2026-11-11"
_t = "The forward 12-month P/E ratio for the S&P 500 is 16.9. This P/E ratio is below the 5-year average (19.7) and below the 10-year average (18.8)."
assert FU.pe_factset("Valuation: " + _t.replace(" ratio", "\nratio")) == {"fwd_pe": 16.9, "pe_prom_5a": 19.7, "pe_prom_10a": 18.8} and FU.pe_factset("nada") is None
with _tf.TemporaryDirectory() as t4:
    def _baja(u):
        if "122526" in u or "121126" in u:
            raise FU.urllib.request.HTTPError(u, 404, "no", None, None)
        return b"%PDF" + u.encode()
    _n = _dt.datetime(2026, 12, 28, 22, tzinfo=U)
    assert FU.sp500_pe(t4, _n, tope=4, semanas=6, bajar_=_baja, texto_=lambda b: _t) == 2 and FU.sp500_pe(t4, _n, tope=4, semanas=6, bajar_=_baja, texto_=lambda b: _t) == 2
    _f = F2.rcsv(t4, "hist/sp500_fwd_pe.csv"); assert [r["date"] for r in _f] == ["2026-11-20", "2026-11-27", "2026-12-04", "2026-12-18"] and _f[-1]["base"] == "2026-12-17", _f
    assert X.leer(t4, "hist/sp500_fwd_pe_meta.json")["sin_informe"] == ["2026-12-11"]  # el del 25-dic todavía puede salir: se vuelve a pedir
    for _mala in (lambda u: b"<html>" if "120426" not in u else b"%PDF", lambda u: (_ for _ in ()).throw(FU.urllib.request.HTTPError(u, 403, "no", None, None)) if "120426" not in u else b"%PDF"):
        with _tf.TemporaryDirectory() as t5:  # una falla que no es 404 no marca la semana como sin informe ni borra lo que ya estaba
            FU.sp500_pe(t5, _n, tope=1, semanas=2, bajar_=lambda u: b"%PDF", texto_=lambda b: _t)
            try:
                FU.sp500_pe(t5, _n, tope=4, semanas=6, bajar_=_mala, texto_=lambda b: _t)
                raise SystemExit("tenía que fallar")
            except (ValueError, OSError):
                pass
            assert len(F2.rcsv(t5, "hist/sp500_fwd_pe.csv")) == 1 and X.leer(t5, "hist/sp500_fwd_pe_meta.json")["sin_informe"] == []
    X.escribir(t4, "x.json", {"asof": "2026-12-28T10:00:00Z"}); assert FU.fresco(t4, "x.json", _n) and not FU.fresco(t4, "x.json", _n + _dt.timedelta(hours=9)) and not FU.fresco(t4, "no.json", _n)
print("complementos ok: %d avisos de calidad en el caso armado; opciones, ADR, LELINK, calendario, puerta de reglas, cortes de cupón, cruce con data912 y fuentes degradadas" % len(q_["avisos"]))
print("capa de datos: 20 escenarios ok")
