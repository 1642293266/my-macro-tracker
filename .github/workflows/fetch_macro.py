import csv
import datetime
import io
import json
import os
import urllib.request

DATA_FILE = "data.json"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; MacroTrackerBot/1.0)"}


def load_existing():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "updated_at": "2026-12-08 21:00 (BJT)",
        "erp": 55,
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


def main():
    state = load_existing()
    bjt = datetime.timezone(datetime.timedelta(hours=8))
    now_str = datetime.datetime.now(bjt).strftime("%Y-%m-%d %H:%M (BJT)")

    tasks = {
        "turnover": fetch_ashare_turnover,
        "us10y": lambda: fetch_fred_latest("DGS10"),
        "tips10y": lambda: fetch_fred_latest("DFII10"),
        "us3m": lambda: fetch_fred_latest("DGS3MO"),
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

    state["updated_at"] = now_str
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    print("Saved", DATA_FILE)


if __name__ == "__main__":
    main()
