from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer


HOST = "127.0.0.1"
PORT = 8766
ROOT = os.path.dirname(os.path.abspath(__file__))
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Hengzhou/1.1"


def fetch_json(url: str, headers: dict[str, str] | None = None) -> dict:
    request_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        request_headers.update(headers)
    request = urllib.request.Request(url, headers=request_headers)
    with urllib.request.urlopen(request, timeout=12) as response:
        return json.loads(response.read().decode("utf-8"))


def yahoo_series(symbol: str) -> dict:
    encoded = urllib.parse.quote(symbol.strip().upper(), safe="=.-^")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range=10d&interval=1d"
    payload = fetch_json(url)
    result = payload["chart"]["result"][0]
    meta = result.get("meta", {})
    timestamps = result.get("timestamp", [])
    quote = result.get("indicators", {}).get("quote", [{}])[0]
    closes = quote.get("close", [])
    valid = [(ts, float(value)) for ts, value in zip(timestamps, closes) if value is not None]
    if not valid:
        raise ValueError(f"没有找到 {symbol} 的有效行情")
    current = float(meta.get("regularMarketPrice") or valid[-1][1])
    previous = float(valid[-2][1] if len(valid) > 1 else meta.get("chartPreviousClose") or current)
    market_time = int(meta.get("regularMarketTime") or valid[-1][0])
    return {
        "symbol": symbol.strip().upper(),
        "price": current,
        "previous": previous,
        "currency": meta.get("currency") or "USD",
        "time": time.strftime("%Y-%m-%d %H:%M", time.localtime(market_time)),
        "source": "Yahoo Finance",
    }


def eastmoney_fund(code: str) -> dict:
    clean = "".join(ch for ch in code if ch.isdigit())
    if len(clean) != 6:
        raise ValueError("境内基金代码应为6位数字")
    params = urllib.parse.urlencode(
        {"fundCode": clean, "pageIndex": 1, "pageSize": 3, "startDate": "", "endDate": ""}
    )
    payload = fetch_json(
        f"https://api.fund.eastmoney.com/f10/lsjz?{params}",
        {"Referer": f"https://fundf10.eastmoney.com/jjjz_{clean}.html"},
    )
    rows = payload.get("Data", {}).get("LSJZList", [])
    if not rows:
        raise ValueError(f"没有找到基金 {clean} 的净值")
    current = float(rows[0]["DWJZ"])
    previous = float(rows[1]["DWJZ"]) if len(rows) > 1 and rows[1].get("DWJZ") else current
    return {
        "symbol": clean,
        "price": current,
        "previous": previous,
        "currency": "CNY",
        "time": rows[0].get("FSRQ", ""),
        "source": "天天基金净值",
    }


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def log_message(self, fmt: str, *args) -> None:
        return

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        if self.path != "/api/quotes":
            self.send_json(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            items = data.get("items", [])
            fx = yahoo_series("CNY=X")
            results = []
            for item in items:
                symbol = str(item.get("symbol", "")).strip()
                provider = str(item.get("provider", "auto"))
                try:
                    quote = eastmoney_fund(symbol) if provider == "fund" or (provider == "auto" and symbol.isdigit()) else yahoo_series(symbol)
                    if quote["currency"] == "USD":
                        quote["fx"] = fx["price"]
                        quote["previousFx"] = fx["previous"]
                    else:
                        quote["fx"] = quote["previousFx"] = 1
                    results.append({"id": item.get("id"), "ok": True, **quote})
                except Exception as exc:
                    results.append({"id": item.get("id"), "ok": False, "error": str(exc)})
            self.send_json(200, {"ok": True, "results": results, "fetchedAt": time.strftime("%Y-%m-%d %H:%M:%S")})
        except (ValueError, urllib.error.URLError, KeyError, json.JSONDecodeError) as exc:
            self.send_json(502, {"ok": False, "error": str(exc)})


def open_browser() -> None:
    time.sleep(0.7)
    webbrowser.open(f"http://{HOST}:{PORT}")


if __name__ == "__main__":
    os.chdir(ROOT)
    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError:
        webbrowser.open(f"http://{HOST}:{PORT}")
        raise SystemExit(0)
    threading.Thread(target=open_browser, daemon=True).start()
    server.serve_forever()
