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

BOUNDS = {
    "turnover": (0.10, 10.0),
    "us10y": (0.50, 15.0),
    "tips10y": (-3.0, 10.0),
    "us2y": (0.10, 15.0),
    "us3m": (0.0, 15.0),
    "hy_oas": (1.0, 25.0),
    "vix": (5.0, 120.0),
    "dxy": (70.0, 160.0),
    "danjuan_raw": (1.0, 99.0),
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
        "updated_iso": "",
        "session_type": "close",
        "session_label": "全天收盘数据",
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
        "source_status": {},
        "anomalies": [],
    }


def detect_session(now_bjt):
    wd = now_bjt.weekday()  # 0=Mon ... 6=Sun
    hm = now_bjt.hour * 60 + now_bjt.minute
    if wd >= 5:
        return "weekend", "周末复盘数据"
    if 9 * 60 + 25 <= hm < 14 * 60 + 55:
        return "midday", "午盘半日数据"
    return "close", "全天收盘数据"


def in_bounds(key, val):
    if key not in BOUNDS:
        return True
    lo, hi = BOUNDS[key]
    return lo <= val <= hi


def fetch_text(url, timeout=15):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def fetch_fred_latest(series_id):
    """Fetch latest valid (date, value) from St. Louis Fed (FRED) official CSV."""
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    text = fetch_text(url)
    rows = list(csv.reader(io.StringIO(text)))
    for row in reversed(rows[1:]):
        if len(row) >= 2 and row[1] not in ("", "."):
            return row[0].strip(), round(float(row[1]), 2)
    return None, None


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
    now_bjt = datetime.datetime.now(bjt)
    now_str = now_bjt.strftime("%Y-%m-%d %H:%M (BJT)")
    now_iso = now_bjt.isoformat(timespec="seconds")
    session_type, session_label = detect_session(now_bjt)

    anomalies = []
    source_status = {}

    # 1. Eastmoney A-share turnover & index/ETF daily changes
    try:
        em = fetch_eastmoney_snapshot()
        if not em or "turnover" not in em:
            raise ValueError("未返回有效两市成交额")
        for k, v in em.items():
            if in_bounds(k, v):
                state[k] = v
                print(f"[OK] {k} = {v}")
            else:
                anomalies.append(f"东方财富 {k}={v} 超出合理区间，已保留旧值")
        source_status["eastmoney"] = {"ok": True, "msg": f"正常（{session_label}）"}
    except Exception as exc:
        print(f"[WARN] Eastmoney fetch failed ({exc}), keeping previous values")
        source_status["eastmoney"] = {"ok": False, "msg": f"抓取失败：{str(exc)[:60]}"}
        anomalies.append("东方财富行情本次抓取失败，暂沿用上次有效值")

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
    fred_ok = 0
    fred_failed = []
    fred_dates = []
    for key, sid in fred_tasks.items():
        try:
            dt, val = fetch_fred_latest(sid)
            if val is not None and in_bounds(key, val):
                state[key] = val
                fred_ok += 1
                if dt:
                    fred_dates.append(dt)
                print(f"[OK] {key} ({sid}) = {val} ({dt})")
            else:
                fred_failed.append(sid)
                anomalies.append(f"FRED {sid} 返回异常值({val})，已保留旧值")
        except Exception as exc:
            fred_failed.append(sid)
            print(f"[WARN] {key} ({sid}) failed ({exc}), keeping {state.get(key)}")

    latest_fred_date = max(fred_dates) if fred_dates else ""
    source_status["fred"] = {
        "ok": fred_ok == len(fred_tasks),
        "ok_count": fred_ok,
        "total": len(fred_tasks),
        "latest_date": latest_fred_date,
        "failed": fred_failed,
        "msg": (
            f"正常（{fred_ok}/{len(fred_tasks)}，数据日期 {latest_fred_date or '未知'}）"
            if fred_ok == len(fred_tasks)
            else f"部分失败（{fred_ok}/{len(fred_tasks)}，失败：{','.join(fred_failed)}）"
        ),
    }

    # 3. Danjuan StocksBonds raw index
    try:
        dj = fetch_danjuan_raw()
        if dj is not None and in_bounds("danjuan_raw", dj):
            state["danjuan_raw"] = dj
            state["erp"] = round(100.0 - dj, 1)
            source_status["danjuan"] = {"ok": True, "msg": f"自动抓取成功（原始值 {dj}）"}
            print(f"[OK] danjuan_raw = {dj} -> erp = {state['erp']}")
        else:
            source_status["danjuan"] = {"ok": False, "msg": "页面为动态渲染，已沿用上次有效值（可在周日页手填）"}
    except Exception as exc:
        print(f"[WARN] danjuan_raw failed ({exc}), keeping {state.get('danjuan_raw')}")
        source_status["danjuan"] = {"ok": False, "msg": "访问受限，已沿用上次有效值（可在周日页手填）"}

    if state.get("danjuan_raw") is not None:
        state["erp"] = round(100.0 - float(state["danjuan_raw"]), 1)

    state["updated_at"] = now_str
    state["updated_iso"] = now_iso
    state["session_type"] = session_type
    state["session_label"] = session_label
    state["source_status"] = source_status
    state["anomalies"] = anomalies

    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    print("Saved", DATA_FILE)


if __name__ == "__main__":
    main()
