import sys, os, json, datetime as dt, time
sys.path.insert(0, "pipeline")
import fundamentales as FU
def escribir(o, rel, d):
    p = os.path.join(o, rel); os.makedirs(os.path.dirname(p), exist_ok=True); json.dump(d, open(p, "w"), ensure_ascii=False)
ah = dt.datetime.now(dt.timezone.utc); uni = json.load(open("pipeline/universe.json")); o = "out"; os.makedirs(o, exist_ok=True)
for n, fn in (("pe", lambda: FU.sp500_pe(o, ah)), ("ar", lambda: FU.argentina(o, uni, ah, escribir)), ("us", lambda: FU.eeuu(o, uni, ah, escribir))):
    t = time.time()
    try: r = fn()
    except Exception as e: r = repr(e)
    print("==", n, r, round(time.time() - t, 1), "s")
print(open("out/hist/sp500_fwd_pe.csv").read()); print(open("out/hist/sp500_fwd_pe_meta.json").read())
print(open("out/quotes/fundamentals_ar.json").read())
e = json.load(open("out/quotes/us_earnings.json")); f = json.load(open("out/quotes/us_fundamentals.json"))
print(json.dumps(e["proximas"])); print("sin fecha", [s for s, x in e["items"].items() if not x["fecha"]]); print("sin dato", f["sin_dato"])
for s in ("MSFT", "GE", "REGN", "JPM", "V", "BRK-B", "NKE"): print(s, e["items"].get(s), f["items"].get(s))
print({s: x["consenso"] or x.get("consenso_error") for s, x in e["items"].items() if x["dias"] is not None and x["dias"] <= 21})
print(FU.sp500_pe(o, ah)); print(open("out/hist/sp500_fwd_pe.csv").read())
