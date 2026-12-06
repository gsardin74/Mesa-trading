"""Prueba de alcance: qué fuentes responden desde los runners de GitHub Actions."""
import json, time, urllib.request, ssl

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
      "Accept": "*/*"}
URLS = {
    "d912_mep": "https://data912.com/live/mep",
    "d912_ccl": "https://data912.com/live/ccl",
    "d912_bonds": "https://data912.com/live/arg_bonds",
    "d912_notes": "https://data912.com/live/arg_notes",
    "d912_corp": "https://data912.com/live/arg_corp",
    "d912_stocks": "https://data912.com/live/arg_stocks",
    "d912_cedears": "https://data912.com/live/arg_cedears",
    "d912_options": "https://data912.com/live/arg_options",
    "d912_usa": "https://data912.com/live/usa_stocks",
    "d912_adrs": "https://data912.com/live/usa_adrs",
    "d912_hist_ggal": "https://data912.com/historical/stocks/GGAL",
    "d912_hist_spy_cedear": "https://data912.com/historical/cedears/SPY",
    "d912_hist_al30": "https://data912.com/historical/bonds/AL30",
    "d912_vol_spy": "https://data912.com/eod/volatilities/SPY",
    "ad_rp": "https://api.argentinadatos.com/v1/finanzas/indices/riesgo-pais/ultimo",
    "ad_dolares": "https://api.argentinadatos.com/v1/cotizaciones/dolares",
    "ad_infl": "https://api.argentinadatos.com/v1/finanzas/indices/inflacion",
    "fred_dgs10": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10&cosd=2026-10-01",
    "kraken": "https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=1440",
    "yahoo_chart": "https://query1.finance.yahoo.com/v8/finance/chart/SPY?range=1mo&interval=1d",
    "stooq": "https://stooq.com/q/d/l/?s=spy.us&i=d",
    "cboe_vix": "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv",
    "bcra_api": "https://api.bcra.gob.ar/estadisticas/v3.0/monetarias",
    "gnews_ar": "https://news.google.com/rss/search?q=BCRA+OR+Merval+OR+%22riesgo+pa%C3%ADs%22&hl=es-419&gl=AR&ceid=AR:es-419",
    "gnews_us": "https://news.google.com/rss/search?q=Fed+OR+%22S%26P+500%22+when:1d&hl=en-US&gl=US&ceid=US:en",
    "ambito_rss": "https://www.ambito.com/rss/pages/economia.xml",
    "cnbc_rss": "https://www.cnbc.com/id/100003114/device/rss/rss.html",
    "mw_rss": "https://feeds.content.dowjones.io/public/rss/mw_topstories",
}
out = {}
for k, u in URLS.items():
    t = time.time()
    try:
        req = urllib.request.Request(u, headers=UA)
        with urllib.request.urlopen(req, timeout=30) as r:
            b = r.read()
            out[k] = {"status": r.status, "bytes": len(b), "ms": int((time.time() - t) * 1000), "head": b[:220].decode("utf-8", "replace")}
    except Exception as e:
        out[k] = {"error": repr(e)[:300], "ms": int((time.time() - t) * 1000)}
print("PROBE_JSON_START")
print(json.dumps(out, ensure_ascii=False, indent=1))
print("PROBE_JSON_END")
