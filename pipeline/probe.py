"""Prueba de alcance 2: FRED, historia de EE.UU. y estructura de data912."""
import json, time, urllib.request, subprocess, sys

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
      "Accept": "application/json, text/plain, */*", "Accept-Language": "en-US,en;q=0.9"}
def get(u, timeout=60, headers=UA):
    req = urllib.request.Request(u, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read()
out = {}
def probe(k, u, timeout=60, headers=UA):
    t = time.time()
    try:
        s, b = get(u, timeout, headers)
        out[k] = {"status": s, "bytes": len(b), "ms": int((time.time()-t)*1000), "head": b[:200].decode("utf-8","replace"), "tail": b[-160:].decode("utf-8","replace")}
    except Exception as e:
        out[k] = {"error": repr(e)[:200], "ms": int((time.time()-t)*1000)}
for sid in ["DGS10", "BAMLH0A0HYM2"]:
    probe("fred_"+sid, f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}&cosd=2026-11-01", timeout=90)
probe("fred_plain_ua", "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS2&cosd=2026-11-01", timeout=90, headers={"User-Agent": "curl/8.0"})
probe("treasury_csv", "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/2026/all?type=daily_treasury_yield_curve&field_tdr_date_value=2026&page&_format=csv")
nas = dict(UA); nas.update({"Origin": "https://www.nasdaq.com", "Referer": "https://www.nasdaq.com/"})
probe("nasdaq_hist_spy", "https://api.nasdaq.com/api/quote/SPY/historical?assetclass=etf&fromdate=2025-11-01&todate=2026-12-05&limit=400", headers=nas)
probe("nasdaq_hist_msft", "https://api.nasdaq.com/api/quote/MSFT/historical?assetclass=stocks&fromdate=2026-11-01&todate=2026-12-05&limit=50", headers=nas)
# yfinance
try:
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "yfinance"], check=True, timeout=180)
    import yfinance as yf
    df = yf.download("SPY QQQ", period="1mo", interval="1d", progress=False, auto_adjust=False, threads=False)
    out["yfinance"] = {"rows": int(len(df)), "last": str(df.tail(1).to_dict())[:300]}
except Exception as e:
    out["yfinance"] = {"error": repr(e)[:300]}
# estructura data912
try:
    _, b = get("https://data912.com/live/usa_stocks")
    us = json.loads(b); spy = [x for x in us if x.get("symbol") in ("SPY","QQQ","TLT","GLD","IWM","EEM","MSFT","^VIX","VIX")]
    out["d912_usa_fields"] = {"n": len(us), "keys": list(us[0].keys()), "sample": spy[:4], "has": sorted(x["symbol"] for x in spy)}
    _, b = get("https://data912.com/live/arg_cedears")
    ce = json.loads(b); syms = {x["symbol"] for x in ce}
    want = ["TLT","IEF","SHY","TIP","LQD","HYG","EMB","GLD","SPY","QQQ","IWM","EEM","XLE","XLK","XLF","XLV","DIA","ARKK","SLV","USO","IBIT","ETHA","BITO","VIST","MSFT"]
    out["d912_cedears"] = {"n": len(ce), "keys": list(ce[0].keys()), "found": {w: [s for s in (w, w+"D", w+"C") if s in syms] for w in want}}
    _, b = get("https://data912.com/live/arg_options")
    op = json.loads(b)
    out["d912_options"] = {"n": len(op), "keys": list(op[0].keys()), "sample": [x for x in op if x["symbol"].startswith("GFGC")][:2]}
    _, b = get("https://data912.com/live/arg_bonds")
    bo = json.loads(b)
    out["d912_bonds"] = {"n": len(bo), "keys": list(bo[0].keys()), "al30": [x for x in bo if x["symbol"] in ("AL30","AL30D","AL30C")]}
    _, b = get("https://data912.com/historical/cedears/SPYD")
    h = json.loads(b); out["d912_hist_spyd"] = {"n": len(h), "last": h[-2:]}
except Exception as e:
    out["d912_struct_error"] = repr(e)[:300]
print("PROBE_JSON_START"); print(json.dumps(out, ensure_ascii=False)); print("PROBE_JSON_END")
