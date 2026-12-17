"""Build TAIEX 60-minute bars from TWSE MI_5MINS_INDEX (5-second snapshots; 1-minute before ~2010).
Earliest available date: 2004-10-15.

Bars per day (Taiwan time): 09:00-10:00, 10:00-11:00, 11:00-12:00, 12:00-13:00, 13:00-13:30.
The 09:00:00 snapshot (pre-open reference) is ignored; 13:30:00 (close) is included.

Usage:
  python scripts/fetch_taiex_60m.py --year 2010          # fetch one year (resumable)
  python scripts/fetch_taiex_60m.py --probe 20241216     # print raw response for one date

Output: data/intraday/taiex_60m_<year>.json
  {"meta": {...}, "bars": [["YYYY-MM-DD HH:MM", open, high, low, close], ...], "nodata": ["YYYY-MM-DD", ...]}
"""

import argparse
import json
import os
import sys
import time
from urllib.request import Request, urlopen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "data", "intraday")
URLS = [
    "https://www.twse.com.tw/rwd/zh/TAIEX/MI_5MINS_INDEX?date={d}&response=json",
    "https://www.twse.com.tw/exchangeReport/MI_5MINS_INDEX?response=json&date={d}",
]
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://www.twse.com.tw/",
}
SLEEP = 2.5
BUCKETS = ["09:00", "10:00", "11:00", "12:00", "13:00"]


def get_json(date8):
    last = None
    for url in URLS:
        for attempt in range(4):
            try:
                with urlopen(Request(url.format(d=date8), headers=HEADERS), timeout=20) as r:
                    return json.loads(r.read().decode("utf-8"))
            except Exception as e:  # network / rate limit / bad json
                last = e
                time.sleep(SLEEP * (2 ** attempt))
    raise RuntimeError(f"{date8}: {last}")


def to_num(s):
    try:
        return float(str(s).replace(",", ""))
    except ValueError:
        return None


def parse_bars(js, date_iso):
    rows = js.get("data") or []
    fields = js.get("fields") or []
    if not rows:
        return None
    ti = next((i for i, f in enumerate(fields) if "時間" in f), 0)
    vi = next((i for i, f in enumerate(fields) if "發行量加權股價指數" in f or f.strip() == "加權股價"), 1)
    bars = {}
    for row in rows:
        t = str(row[ti]).strip()[:8]
        if len(t) == 5:  # 2004-10 ~ ~2010: one row per minute, "HH:MM"
            t += ":00"
        v = to_num(row[vi])
        if v is None or len(t) < 8 or t == "09:00:00":
            continue
        hh = int(t[:2])
        if hh < 9 or (hh >= 13 and t > "13:30:00"):
            continue
        key = BUCKETS[min(hh - 9, 4)]
        b = bars.get(key)
        if b is None:
            bars[key] = [v, v, v, v]
        else:
            b[1] = max(b[1], v)
            b[2] = min(b[2], v)
            b[3] = v
    return [[f"{date_iso} {k}", *[round(x, 2) for x in bars[k]]] for k in BUCKETS if k in bars]


def trading_days(year):
    d = json.load(open(os.path.join(ROOT, "data", "indices.json"), encoding="utf-8"))
    return [r["date"] for r in d["TAIEX"]["daily"] if r["date"].startswith(str(year))]


def run_year(year, budget_sec):
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, f"taiex_60m_{year}.json")
    store = {"bars": [], "nodata": []}
    if os.path.exists(path):
        store = json.load(open(path, encoding="utf-8"))
    done = {b[0][:10] for b in store["bars"]} | set(store["nodata"])
    todo = [d for d in trading_days(year) if d not in done]
    print(f"{year}: {len(todo)} days to fetch ({len(done)} done)")
    t0 = time.time()
    errors = 0
    for i, day in enumerate(todo):
        if time.time() - t0 > budget_sec:
            print("time budget reached")
            break
        try:
            js = get_json(day.replace("-", ""))
        except RuntimeError as e:
            print("  ERR", e)
            errors += 1
            if errors >= 10:
                print("too many errors, stopping")
                break
            continue
        bars = parse_bars(js, day)
        if bars:
            store["bars"].extend(bars)
        else:
            store["nodata"].append(day)
        if i % 20 == 0:
            print(f"  {day}: {len(bars) if bars else 0} bars  stat={js.get('stat')}")
        time.sleep(SLEEP)
    store["bars"].sort(key=lambda b: b[0])
    store["nodata"] = sorted(set(store["nodata"]))
    store["meta"] = {
        "source": "TWSE MI_5MINS_INDEX（每5秒指數統計）聚合為 60 分 K",
        "buckets": "09-10, 10-11, 11-12, 12-13, 13-13:30（09:00:00 開盤前參考值不計）",
        "year": year,
        "days_with_data": len({b[0][:10] for b in store["bars"]}),
        "days_nodata": len(store["nodata"]),
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(store, f, ensure_ascii=False, separators=(",", ":"))
    print(f"{year}: saved {store['meta']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int)
    ap.add_argument("--probe")
    ap.add_argument("--budget", type=int, default=5 * 3600)
    a = ap.parse_args()
    if a.probe:
        js = get_json(a.probe)
        print(json.dumps({k: v for k, v in js.items() if k != "data"}, ensure_ascii=False))
        rows = js.get("data") or []
        print("rows:", len(rows), rows[:3], rows[-2:])
        print("bars:", parse_bars(js, a.probe))
        return
    if not a.year:
        sys.exit("--year or --probe required")
    run_year(a.year, a.budget)


if __name__ == "__main__":
    main()
