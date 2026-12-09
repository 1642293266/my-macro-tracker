import csv
import datetime
import io
import json
import os
import re
import urllib.request

DATA_FILE = "data.json"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"}


def load_existing():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "updated_at": "2026-12-09 21:20 (BJT)",
        "danjuan_raw": 31.91,
        "erp": 68.1,
        "turnover": 1.56,
        "us10y": 5.02,
        "tips10y": 2.89,
        "us3m": 4.36,
        "premGold": 0.0,
        "premHk": 0.0,
        "macroEvent": True,
    }


def fetch_text(url, timeout=15):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def fetch_fred_latest(series_id):
    """Fetch latest valid numeric value from St. Louis Fed (FRED) official CSV."""
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    text = fetch_text(url)
    rows = list(csv.reader(io.StringIO(text)))
    for row in reversed(rows[1:]):
        if len(row) >= 2 and row[1] not in ("", "."):
            return round(float(row[1]), 2)
    return None


def fetch_ashare_turnover():
    """Fetch Shanghai + Shenzhen daily turnover (in Trillion RMB) from Eastmoney."""
    url = (
        "https://push2.eastmoney.com/api/qt/ulist.np/get"
        "?fltt=2&invt=2&fields=f12,f14,f6&secids=1.000001,0.399001"
    )
    data = json.loads(fetch_text(url))
    diff = data.get("data", {}).get("diff", [])
    total_rmb = sum(float(item.get("f6", 0) or 0) for item in diff)
    if total_rmb > 0:
        return round(total_rmb / 1e12, 2)
    return None


def fetch_danjuan_raw():
    """Try fetching Danjuan StocksBonds index (lower = stocks cheaper) from SSR/HTML."""
    url = "https://danjuanfunds.com/rn/StocksBonds"
    text = fetch_text(url)
    # Look for embedded JSON or text near 股债性价比指数
    patterns = [
        r'"(?:ratio|value|index_value|stocks_bonds)"\s*:\s*([0-9]{1,2}(?:\.[0-9]{1,2})?)',
        r'股债性价比指数[^0-9]{0,80}([0-9]{1,2}\.[0-9]{1,2})',
    ]
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            val = float(m.group(1))
            if 1.0 <= val <= 99.0:
                return round(val, 2)
    return None


def main():
    state = load_existing()
    bjt = datetime.timezone(datetime.timedelta(hours=8))
    now_str = datetime.datetime.now(bjt).strftime("%Y-%m-%d %H:%M (BJT)")

    tasks = {
        "turnover": fetch_ashare_turnover,
        "us10y": lambda: fetch_fred_latest("DGS10"),
        "tips10y": lambda: fetch_fred_latest("DFII10"),
        "us3m": lambda: fetch_fred_latest("DGS3MO"),
        "danjuan_raw": fetch_danjuan_raw,
    }

    for key, fn in tasks.items():
        try:
            val = fn()
            if val is not None:
                state[key] = val
                print(f"[OK] {key} = {val}")
            else:
                print(f"[SKIP] {key} returned None, keeping {state.get(key)}")
        except Exception as exc:
            print(f"[WARN] {key} fetch failed ({exc}), keeping {state.get(key)}")

    if "danjuan_raw" in state and state["danjuan_raw"] is not None:
        state["erp"] = round(100.0 - float(state["danjuan_raw"]), 1)

    state["updated_at"] = now_str
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    print("Saved", DATA_FILE)


if __name__ == "__main__":
    main()
