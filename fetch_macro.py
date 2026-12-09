import csv
import datetime
import io
import json
import os
import re
import urllib.request

DATA_FILE = "data.json"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
}


def load_existing():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "updated_at": "等待首次同步",
        "danjuan_raw": 31.91,
        "erp": 68.1,
        "turnover": 1.50,
        "us10y": 4.98,
        "tips10y": 2.85,
        "us2y": 4.80,
        "us3m": 4.36,
        "hy_oas": 3.20,
        "vix": 17.5,
        "dxy": 124.5,
        "sse_chg": 0.0,
        "hs300_chg": 0.0,
        "kc50_chg": 0.0,
        "etf_gold_chg": 0.0,
        "etf_hk_chg": 0.0,
        "macroEvent": False,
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


def fetch_eastmoney_snapshot():
    """Fetch A-share turnover and major index/ETF daily changes from Eastmoney."""
    secids = "1.000001,0.399001,1.000300,1.000688,1.518880,1.513040"
    url = (
        "https://push2.eastmoney.com/api/qt/ulist.np/get"
        f"?fltt=2&invt=2&fields=f12,f14,f2,f3,f6&secids={secids}"
    )
    data = json.loads(fetch_text(url))
    diff = data.get("data", {}).get("diff", [])
    by_code = {str(item.get("f12", "")): item for item in diff}

    out = {}
    sh_amt = float(by_code.get("000001", {}).get("f6", 0) or 0)
    sz_amt = float(by_code.get("399001", {}).get("f6", 0) or 0)
    if sh_amt + sz_amt > 0:
        out["turnover"] = round((sh_amt + sz_amt) / 1e12, 2)

    mapping = {
        "000001": "sse_chg",
        "000300": "hs300_chg",
        "000688": "kc50_chg",
        "518880": "etf_gold_chg",
        "513040": "etf_hk_chg",
    }
    for code, field in mapping.items():
        val = by_code.get(code, {}).get("f3")
        if val not in (None, "-"):
            out[field] = round(float(val), 2)
    return out


def fetch_danjuan_raw():
    """Attempt fetching Danjuan StocksBonds index (lower = stocks cheaper)."""
    url = "https://danjuanfunds.com/rn/StocksBonds"
    text = fetch_text(url)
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

    # 1. Eastmoney A-share turnover & index/ETF daily changes
    try:
        em = fetch_eastmoney_snapshot()
        for k, v in em.items():
            state[k] = v
            print(f"[OK] {k} = {v}")
    except Exception as exc:
        print(f"[WARN] Eastmoney fetch failed ({exc}), keeping previous values")

    # 2. FRED official macro series
    fred_tasks = {
        "us10y": "DGS10",
        "tips10y": "DFII10",
        "us2y": "DGS2",
        "us3m": "DGS3MO",
        "hy_oas": "BAMLH0A0HYM2",
        "vix": "VIXCLS",
        "dxy": "DTWEXBGS",
    }
    for key, sid in fred_tasks.items():
        try:
            val = fetch_fred_latest(sid)
            if val is not None:
                state[key] = val
                print(f"[OK] {key} ({sid}) = {val}")
        except Exception as exc:
            print(f"[WARN] {key} ({sid}) failed ({exc}), keeping {state.get(key)}")

    # 3. Danjuan StocksBonds raw index
    try:
        dj = fetch_danjuan_raw()
        if dj is not None:
            state["danjuan_raw"] = dj
            state["erp"] = round(100.0 - dj, 1)
            print(f"[OK] danjuan_raw = {dj} -> erp = {state['erp']}")
    except Exception as exc:
        print(f"[WARN] danjuan_raw failed ({exc}), keeping {state.get('danjuan_raw')}")

    if state.get("danjuan_raw") is not None:
        state["erp"] = round(100.0 - float(state["danjuan_raw"]), 1)

    state["updated_at"] = now_str
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    print("Saved", DATA_FILE)


if __name__ == "__main__":
    main()
