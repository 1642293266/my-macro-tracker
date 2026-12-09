import csv
import datetime
import io
import json
import os
import re
import time
import urllib.request

DATA_FILE = "data.json"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "text/csv,application/json,text/plain,*/*",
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
        "dxy": 106.0,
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
    wd = now_bjt.weekday()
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


def fetch_text(url, timeout=20, retries=2):
    last_exc = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="ignore")
        except Exception as exc:
            last_exc = exc
            if attempt + 1 < retries:
                time.sleep(1.5)
    raise last_exc


def fetch_eastmoney_snapshot():
    """Fetch A-share turnover, ETF daily changes, and DXY (100.UDI) from Eastmoney."""
    secids = "1.000001,0.399001,1.000300,1.000688,1.518880,1.513040,100.UDI"
    url = (
        "https://push2.eastmoney.com/api/qt/ulist.np/get"
        f"?fltt=2&invt=2&fields=f12,f14,f2,f3,f6&secids={secids}"
    )
    data = json.loads(fetch_text(url, timeout=15))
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

    udi = by_code.get("UDI", {}).get("f2")
    if udi not in (None, "-"):
        out["dxy"] = round(float(udi), 2)
    return out


def _pick_col(row, candidates):
    lower_map = {k.strip().lower(): v for k, v in row.items() if k}
    for cand in candidates:
        v = lower_map.get(cand.lower())
        if v not in (None, "", "N/A"):
            return float(v)
    return None


def fetch_us_treasury(year):
    """Primary source for US 3M/2Y/10Y & 10Y TIPS via US Treasury official CSV."""
    out = {}
    dates = []

    nom_url = (
        "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
        f"daily-treasury-rates.csv/{year}/all?type=daily_treasury_yield_curve"
        f"&field_tdr_date_value={year}&page&_format=csv"
    )
    nom_rows = list(csv.DictReader(io.StringIO(fetch_text(nom_url, timeout=20))))
    if nom_rows:
        latest = nom_rows[0]
        if latest.get("Date"):
            dates.append(latest["Date"].strip())
        for key, cols in [
            ("us10y", ["10 Yr", "10 Yr (%)"]),
            ("us2y", ["2 Yr", "2 Yr (%)"]),
            ("us3m", ["3 Mo", "3 Mo (%)"]),
        ]:
            val = _pick_col(latest, cols)
            if val is not None:
                out[key] = round(val, 2)

    real_url = (
        "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
        f"daily-treasury-rates.csv/{year}/all?type=daily_treasury_real_yield_curve"
        f"&field_tdr_date_value={year}&page&_format=csv"
    )
    real_rows = list(csv.DictReader(io.StringIO(fetch_text(real_url, timeout=20))))
    if real_rows:
        latest_r = real_rows[0]
        if latest_r.get("Date"):
            dates.append(latest_r["Date"].strip())
        val = _pick_col(latest_r, ["10 YR", "10 Yr", "10 Yr (%)"])
        if val is not None:
            out["tips10y"] = round(val, 2)

    return out, (dates[0] if dates else "")


def fetch_cboe_vix():
    """Primary source for VIX via CBOE official CDN CSV."""
    url = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
    rows = list(csv.DictReader(io.StringIO(fetch_text(url, timeout=20))))
    for row in reversed(rows):
        close = row.get("CLOSE")
        if close not in (None, ""):
            return row.get("DATE", "").strip(), round(float(close), 2)
    return "", None


def fetch_fred_recent(series_id, days=60):
    """Lightweight FRED CSV fetch restricted to recent N days via cosd parameter."""
    start = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}&cosd={start}"
    text = fetch_text(url, timeout=25, retries=2)
    rows = list(csv.reader(io.StringIO(text)))
    for row in reversed(rows[1:]):
        if len(row) >= 2 and row[1] not in ("", "."):
            return row[0].strip(), round(float(row[1]), 2)
    return None, None


def fetch_danjuan_raw():
    """Attempt fetching Danjuan StocksBonds index (lower = stocks cheaper)."""
    url = "https://danjuanfunds.com/rn/StocksBonds"
    text = fetch_text(url, timeout=15, retries=1)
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
    macro_ok = set()
    macro_dates = []

    # 1. Eastmoney: A-share turnover, ETF daily changes, and DXY (100.UDI)
    try:
        em = fetch_eastmoney_snapshot()
        if not em or "turnover" not in em:
            raise ValueError("未返回有效两市成交额")
        for k, v in em.items():
            if in_bounds(k, v):
                state[k] = v
                if k == "dxy":
                    macro_ok.add("dxy")
                print(f"[OK] Eastmoney {k} = {v}")
            else:
                anomalies.append(f"东方财富 {k}={v} 超出合理区间，已保留旧值")
        source_status["eastmoney"] = {"ok": True, "msg": f"正常（{session_label}，含美元指数）"}
    except Exception as exc:
        print(f"[WARN] Eastmoney failed ({exc})")
        source_status["eastmoney"] = {"ok": False, "msg": f"抓取失败：{str(exc)[:60]}"}
        anomalies.append("东方财富行情本次抓取失败，暂沿用上次有效值")

    # 2. US Treasury official CSV: US 10Y / 2Y / 3M / 10Y TIPS
    try:
        tr_data, tr_date = fetch_us_treasury(now_bjt.year)
        if tr_date:
            macro_dates.append(tr_date)
        for k, v in tr_data.items():
            if in_bounds(k, v):
                state[k] = v
                macro_ok.add(k)
                print(f"[OK] Treasury {k} = {v} ({tr_date})")
    except Exception as exc:
        print(f"[WARN] US Treasury failed ({exc})")

    # 3. CBOE official CDN: VIX
    try:
        vix_date, vix_val = fetch_cboe_vix()
        if vix_val is not None and in_bounds("vix", vix_val):
            state["vix"] = vix_val
            macro_ok.add("vix")
            if vix_date:
                macro_dates.append(vix_date)
            print(f"[OK] CBOE VIX = {vix_val} ({vix_date})")
    except Exception as exc:
        print(f"[WARN] CBOE VIX failed ({exc})")

    # 4. FRED lightweight fallback (HY OAS + any missing macro field)
    fred_map = {
        "hy_oas": "BAMLH0A0HYM2",
        "us10y": "DGS10",
        "tips10y": "DFII10",
        "us2y": "DGS2",
        "us3m": "DGS3MO",
        "vix": "VIXCLS",
        "dxy": "DTWEXBGS",
    }
    macro_failed = []
    for key, sid in fred_map.items():
        if key in macro_ok:
            continue
        try:
            dt, val = fetch_fred_recent(sid, days=60)
            if val is not None and in_bounds(key, val):
                state[key] = val
                macro_ok.add(key)
                if dt:
                    macro_dates.append(dt)
                print(f"[OK] FRED {key} ({sid}) = {val} ({dt})")
            else:
                macro_failed.append(key)
        except Exception as exc:
            macro_failed.append(key)
            print(f"[WARN] FRED {key} ({sid}) failed ({exc})")

    total_macro = len(fred_map)
    ok_count = len(macro_ok)
    latest_date = macro_dates[0] if macro_dates else ""
    source_status["fred"] = {
        "ok": ok_count >= total_macro - 1,
        "ok_count": ok_count,
        "total": total_macro,
        "latest_date": latest_date,
        "failed": macro_failed,
        "msg": (
            f"正常（{ok_count}/{total_macro}，财政部+CBOE+东财多源直连，日期 {latest_date or '最新'}）"
            if not macro_failed
            else f"已同步 {ok_count}/{total_macro}（未更新：{','.join(macro_failed)}，已保留上次有效值）"
        ),
    }

    # 5. Danjuan StocksBonds (slow weekly indicator)
    try:
        dj = fetch_danjuan_raw()
        if dj is not None and in_bounds("danjuan_raw", dj):
            state["danjuan_raw"] = dj
            state["erp"] = round(100.0 - dj, 1)
            source_status["danjuan"] = {"ok": True, "msg": f"自动抓取成功（原始值 {dj}）"}
            print(f"[OK] danjuan_raw = {dj} -> erp = {state['erp']}")
        else:
            source_status["danjuan"] = {"ok": True, "msg": f"慢变量周更（当前沿用 {state.get('danjuan_raw')}，周日可核对微调）"}
    except Exception:
        source_status["danjuan"] = {"ok": True, "msg": f"慢变量周更（当前沿用 {state.get('danjuan_raw')}，周日可核对微调）"}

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
