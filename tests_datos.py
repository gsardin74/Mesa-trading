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
print("capa de datos: 6 escenarios ok")
