import urllib.request, json, time
def t(n,u,h):
    try:
        r=urllib.request.urlopen(urllib.request.Request(u,headers=h),timeout=20); b=r.read(); print(n,r.status,len(b),b[:160].replace(b'\n',b' | ')); return b
    except Exception as e: print(n,repr(e)[:140])
M={"User-Agent":"Mozilla/5.0"}; C={"User-Agent":"curl/8.5.0","Accept":"*/*"}
for n,h in (("moz",M),("curl",C),("none",{})):
    t("yahoo "+n,"https://query2.finance.yahoo.com/v8/finance/chart/INTC?range=10y&interval=1d",h); time.sleep(1)
S="https://stockanalysis.com/api/symbol/s/INTC/history?range=%s&period=Daily"
for g in ("1Y","3Y","5Y","10Y","MAX","Max","ALL"):
    b=t("sa "+g,S%g,M)
    if b:
        try: d=json.loads(b)["data"]; print("   filas",len(d),d[-1].get("t"),d[0].get("t"))
        except Exception as e: print("   ",repr(e)[:100])
    time.sleep(.5)
b=t("sa chart","https://stockanalysis.com/api/charts/s/INTC/MAX/l",M)
b=t("sa chart c","https://stockanalysis.com/api/charts/s/INTC/10Y/c",M)
t("stooq","https://stooq.com/q/d/l/?s=intc.us&i=d",M)
t("tiingo-free","https://api.tiingo.com/api/test",M)
t("nasdaq","https://api.nasdaq.com/api/quote/INTC/historical?assetclass=stocks&fromdate=2016-12-23&todate=2026-12-22&limit=9999",{"User-Agent":"Mozilla/5.0","Accept":"application/json, text/plain, */*"})
t("cboe","https://cdn.cboe.com/api/global/delayed_quotes/charts/historical/INTC.json",M)
t("macrotrends","https://www.macrotrends.net/assets/php/stock_data_download.php?t=INTC",M)
t("binance","https://data-api.binance.vision/api/v3/klines?symbol=XRPUSDT&interval=1d&limit=3",M)
