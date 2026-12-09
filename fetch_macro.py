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
        "hyg_20d_chg": 0.0,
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
        "history": [],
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


def safe_float(val, default=0.0):
    try:
        if val in (None, "", "-", "N/A", "N/D"):
            return default
        return float(val)
    except Exception:
        return default


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def compute_temp_score(s):
    """Compute sensitive 0-100 market temperature score (0=extreme panic cheap, 100=extreme bubble)."""
    eff_vol = s["turnover"] / 0.58 if s.get("session_type") == "midday" else s["turnover"]
    val_score = clamp(100.0 - float(s.get("erp", 50.0)), 0.0, 100.0)
    vol_score = clamp((eff_vol - 0.85) / (2.85 - 0.85) * 100.0, 0.0, 100.0)
    vix = float(s.get("vix", 18.0))
    hyg = float(s.get("hyg_20d_chg", 0.0))
    oas = float(s.get("hy_oas", 3.2))
    vix_score = clamp((36.0 - vix) / (36.0 - 11.0) * 100.0, 0.0, 100.0)
    credit_penalty = 0.0
    if oas >= 4.5:
        credit_penalty += (oas - 4.5) * 12.0
    if hyg <= -1.5:
        credit_penalty += (-1.5 - hyg) * 8.0
    risk_score = clamp(vix_score - credit_penalty, 0.0, 100.0)
    pulse_avg = (float(s.get("hs300_chg", 0.0)) + float(s.get("kc50_chg", 0.0))) / 2.0
    pulse_score = clamp(50.0 + pulse_avg * 10.0, 0.0, 100.0)
    score = val_score * 0.35 + vol_score * 0.30 + risk_score * 0.25 + pulse_score * 0.10
    return round(clamp(score, 0.0, 100.0), 1)


def fetch_bytes(url, timeout=18, retries=2):
    last_exc = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as exc:
            last_exc = exc
            if attempt + 1 < retries:
                time.sleep(1.5)
    raise last_exc


def fetch_text(url, timeout=18, retries=2, encoding="utf-8"):
    return fetch_bytes(url, timeout=timeout, retries=retries).decode(encoding, errors="ignore")


def fetch_eastmoney_snapshot():
    secids = "1.000001,0.399001,1.000300,1.000688,1.518880,1.513040,100.UDI"
    hosts = [
        "https://push2.eastmoney.com",
        "https://82.push2.eastmoney.com",
        "https://push2delay.eastmoney.com",
    ]
    last_exc = None
    for host in hosts:
        try:
            url = f"{host}/api/qt/ulist.np/get?fltt=2&invt=2&fields=f12,f14,f2,f3,f6&secids={secids}"
            data = json.loads(fetch_text(url, timeout=12, retries=1))
            diff = data.get("data", {}).get("diff", [])
            if not diff:
                raise ValueError("empty diff")
            by_code = {str(item.get("f12", "")): item for item in diff}
            out = {}
            sh_amt = safe_float(by_code.get("000001", {}).get("f6"), 0.0)
            sz_amt = safe_float(by_code.get("399001", {}).get("f6"), 0.0)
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
                    out[field] = round(safe_float(val), 2)
            udi = by_code.get("UDI", {}).get("f2")
            if udi not in (None, "-"):
                out["dxy"] = round(safe_float(udi), 2)
            if "turnover" in out:
                return out, "东方财富"
        except Exception as exc:
            last_exc = exc
    raise last_exc or RuntimeError("Eastmoney all hosts failed")


def fetch_tencent_ashare():
    codes = "sh000001,sz399001,sh000300,sh000688,sh518880,sh513040"
    url = f"https://qt.gtimg.cn/q={codes}"
    text = fetch_text(url, timeout=15, retries=2, encoding="gbk")
    parsed = {}
    for line in text.splitlines():
        m = re.match(r'v_([a-z0-9]+)="([^"]+)"', line.strip())
        if m:
            parsed[m.group(1)] = m.group(2).split("~")

    out = {}
    sh_parts = parsed.get("sh000001", [])
    sz_parts = parsed.get("sz399001", [])
    sh_wan = safe_float(sh_parts[37] if len(sh_parts) > 37 else 0)
    sz_wan = safe_float(sz_parts[37] if len(sz_parts) > 37 else 0)
    if sh_wan + sz_wan > 0:
        out["turnover"] = round((sh_wan + sz_wan) / 1e8, 2)

    mapping = {
        "sh000001": "sse_chg",
        "sh000300": "hs300_chg",
        "sh000688": "kc50_chg",
        "sh518880": "etf_gold_chg",
        "sh513040": "etf_hk_chg",
    }
    for code, field in mapping.items():
        parts = parsed.get(code, [])
        if len(parts) > 32 and parts[32] not in ("", "-"):
            out[field] = round(safe_float(parts[32]), 2)
    if "turnover" not in out:
        raise ValueError("腾讯财经未返回有效成交额")
    return out, "腾讯财经（自动容灾）"


def _pick_col(row, candidates):
    lower_map = {k.strip().lower(): v for k, v in row.items() if k}
    for cand in candidates:
        v = lower_map.get(cand.lower())
        if v not in (None, "", "N/A"):
            return safe_float(v, None)
    return None


def fetch_us_treasury(year):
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
    url = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
    rows = list(csv.DictReader(io.StringIO(fetch_text(url, timeout=20))))
    for row in reversed(rows):
        close = row.get("CLOSE")
        if close not in (None, ""):
            return row.get("DATE", "").strip(), round(safe_float(close), 2)
    return "", None


def fetch_yahoo_series(symbol, range_str="1mo"):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range={range_str}&interval=1d"
    data = json.loads(fetch_text(url, timeout=15, retries=2))
    res = data.get("chart", {}).get("result", [])
    if not res:
        return []
    closes = res[0].get("indicators", {}).get("quote", [{}])[0].get("close", [])
    return [float(c) for c in closes if c is not None]


def fetch_stooq_close(symbol):
    url = f"https://stooq.com/q/l/?s={symbol}&f=sd2t2ohlcv&h&e=csv"
    rows = list(csv.DictReader(io.StringIO(fetch_text(url, timeout=15, retries=1))))
    if rows and rows[0].get("Close") not in (None, "", "N/D"):
        return round(safe_float(rows[0]["Close"]), 2)
    return None


def fetch_fred_recent(series_id, days=60):
    start = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}&cosd={start}"
    text = fetch_text(url, timeout=20, retries=1)
    rows = list(csv.reader(io.StringIO(text)))
    for row in reversed(rows[1:]):
        if len(row) >= 2 and row[1] not in ("", "."):
            return row[0].strip(), round(safe_float(row[1]), 2)
    return None, None


def main():
    state = load_existing()
    bjt = datetime.timezone(datetime.timedelta(hours=8))
    now_bjt = datetime.datetime.now(bjt)
    date_key = now_bjt.strftime("%Y-%m-%d")
    now_str = now_bjt.strftime("%Y-%m-%d %H:%M (BJT)")
    now_iso = now_bjt.isoformat(timespec="seconds")
    session_type, session_label = detect_session(now_bjt)

    anomalies = []
    source_status = {}
    macro_ok = set()
    macro_dates = []

    # 1. A-share turnover & ETFs
    try:
        try:
            cn_data, cn_src = fetch_eastmoney_snapshot()
        except Exception as em_exc:
            print(f"[WARN] Eastmoney failed ({em_exc}), switching to Tencent Finance...")
            cn_data, cn_src = fetch_tencent_ashare()

        for k, v in cn_data.items():
            if in_bounds(k, v):
                state[k] = v
                if k == "dxy":
                    macro_ok.add("dxy")
                print(f"[OK] {cn_src} {k} = {v}")
            else:
                anomalies.append(f"{cn_src} {k}={v} 超出合理区间，已保留旧值")
        source_status["cn_market"] = {"ok": True, "msg": f"正常 · {cn_src}（{session_label}）"}
    except Exception as exc:
        print(f"[WARN] Both Eastmoney & Tencent failed ({exc})")
        source_status["cn_market"] = {"ok": False, "msg": "A股行情双源暂不可用，已沿用上次有效值"}

    # 2. US Treasury official CSV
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

    # 3. CBOE VIX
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

    # 4. DXY fallback
    if "dxy" not in macro_ok:
        try:
            closes = fetch_yahoo_series("DX-Y.NYB", "5d")
            if closes and in_bounds("dxy", closes[-1]):
                state["dxy"] = round(closes[-1], 2)
                macro_ok.add("dxy")
                print(f"[OK] Yahoo DXY = {state['dxy']}")
        except Exception as exc:
            print(f"[WARN] Yahoo DXY failed ({exc})")
    if "dxy" not in macro_ok:
        try:
            val = fetch_stooq_close("dx.f")
            if val is not None and in_bounds("dxy", val):
                state["dxy"] = val
                macro_ok.add("dxy")
                print(f"[OK] Stooq DXY = {val}")
        except Exception as exc:
            print(f"[WARN] Stooq DXY failed ({exc})")

    # 5. Credit Stress: Yahoo HYG 20d change + FRED HY OAS
    hyg_ok = False
    try:
        hyg_closes = fetch_yahoo_series("HYG", "1mo")
        if len(hyg_closes) >= 2:
            chg_20d = round((hyg_closes[-1] / hyg_closes[0] - 1.0) * 100.0, 2)
            state["hyg_20d_chg"] = chg_20d
            hyg_ok = True
            print(f"[OK] Yahoo HYG 20d = {chg_20d}%")
    except Exception as exc:
        print(f"[WARN] Yahoo HYG failed ({exc})")

    try:
        dt, val = fetch_fred_recent("BAMLH0A0HYM2", days=60)
        if val is not None and in_bounds("hy_oas", val):
            state["hy_oas"] = val
            macro_ok.add("hy_oas")
            if dt:
                macro_dates.append(dt)
            print(f"[OK] FRED hy_oas = {val} ({dt})")
    except Exception as exc:
        print(f"[WARN] FRED hy_oas throttled ({exc})")
        if hyg_ok:
            macro_ok.add("hy_oas")

    total_macro = 7
    ok_count = len(macro_ok)
    latest_date = macro_dates[0] if macro_dates else "最新"
    hyg_note = f" · HYG近20日 {state.get('hyg_20d_chg', 0):+.2f}%" if hyg_ok else ""
    source_status["us_macro"] = {
        "ok": ok_count >= 6,
        "ok_count": ok_count,
        "total": total_macro,
        "latest_date": latest_date,
        "msg": f"正常（{ok_count}/{total_macro}，美财政部+CBOE+Yahoo多源直连，日期 {latest_date}{hyg_note}）"
        if ok_count >= 6
        else f"部分海外指标未更新（{ok_count}/{total_macro}），已沿用上次有效值",
    }

    if state.get("danjuan_raw") is not None:
        state["erp"] = round(100.0 - float(state["danjuan_raw"]), 1)
    source_status["danjuan"] = {
        "ok": True,
        "msg": f"慢变量周更（云端基线 {state.get('danjuan_raw')} → 股分位 {state.get('erp')}%，周日可手动校准并自动保存在本机）",
    }

    state["updated_at"] = now_str
    state["updated_iso"] = now_iso
    state["session_type"] = session_type
    state["session_label"] = session_label
    state["source_status"] = source_status
    state["anomalies"] = anomalies

    # Append/update compact 30-day rolling history for Past-trend analytics
    history = state.get("history")
    if not isinstance(history, list):
        history = []
    snap = {
        "date": date_key,
        "score": compute_temp_score(state),
        "turnover": state["turnover"],
        "us10y": state["us10y"],
        "tips10y": state["tips10y"],
        "vix": state["vix"],
        "dxy": state["dxy"],
        "erp": state["erp"],
    }
    history = [h for h in history if h.get("date") != date_key]
    history.append(snap)
    state["history"] = history[-30:]

    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    print("Saved", DATA_FILE)


if __name__ == "__main__":
    main()
