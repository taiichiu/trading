"""Fetch monthly closes and daily K-line data for TAIEX (^TWII) and NASDAQ Composite (^IXIC).

For TAIEX daily data, uses Taiwan Stock Exchange official API or yfinance as fallback.
For monthly data and NASDAQ, uses yfinance + Stooq backfill.

Every index also gets "weekly": the close of the last trading day of each week,
which drives the yearly overlay in pages/pattern-analyzer.html.

This script can run in two modes:
- Full mode (default): Fetches all historical data (10 years for daily, all available for monthly)
- Incremental mode (--incremental): Updates only the latest trading day
"""

import csv
import io
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from urllib.error import URLError
from urllib.request import Request, urlopen

try:
    import yfinance as yf
    HAS_YFINANCE = True
except ImportError:
    HAS_YFINANCE = False


YAHOO_INDICES = {
    "TAIEX": "^TWII",
    "NASDAQ": "^IXIC",
    "SOX": "^SOX",   # PHLX Semiconductor Sector Index (費城半導體指數)
}

TAIEX_HISTORY_FILE = "data/taiex_history.json"

# Stooq CSV symbols tried in order. Whichever returns the most monthly rows wins.
STOOQ_CANDIDATES = {
    "TAIEX": ["^twse"],
    "NASDAQ": ["^ndq", "^ixic"],
    "SOX": ["^sox"],
}


def fetch_yahoo_daily(ticker, full_history=True):
    """Fetch daily OHLCV data from Yahoo Finance.

    Args:
        full_history: If True, fetch maximum available history (back to
            ~1997 for ^TWII). If False, fetch only last 5 days.
    """
    if not HAS_YFINANCE:
        print(f"  yfinance not available for {ticker}")
        return []

    try:
        period = "max" if full_history else "5d"
        hist = yf.Ticker(ticker).history(period=period, interval="1d")
        out = []
        for date, row in hist.iterrows():
            close = row.get("Close")
            if close is None or str(close) == "nan":
                continue

            def safe_round(val):
                if val is None or str(val) == "nan":
                    return None
                return round(float(val), 2)

            def safe_int(val):
                if val is None or str(val) == "nan":
                    return None
                return int(float(val))

            out.append({
                "date": date.strftime("%Y-%m-%d"),
                "open": safe_round(row.get("Open")),
                "high": safe_round(row.get("High")),
                "low": safe_round(row.get("Low")),
                "close": safe_round(close),
                "volume": safe_int(row.get("Volume")),
            })
        return out
    except Exception as e:
        print(f"  Yahoo daily {ticker}: {e}")
        return []


def fetch_twse_daily(full_history=True):
    """Fetch TAIEX daily data from Taiwan Stock Exchange official API.

    Uses MI_5MINS_HIST endpoint which returns daily OHLC for the TAIEX index.

    Args:
        full_history: If True, fetch from 1990 onwards. If False, fetch only current month.
    """
    out = []

    if full_history:
        start_date = datetime(1990, 1, 1)
    else:
        # For incremental update, only fetch current month
        start_date = datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    today = datetime.now()
    current_date = start_date

    while current_date <= today:
        year_month = current_date.strftime("%Y%m")
        url = f"https://www.twse.com.tw/rwd/zh/indices/MI_5MINS_HIST?date={year_month}01&response=json"

        try:
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Referer": "https://www.twse.com.tw/",
            }
            req = Request(url, headers=headers)
            with urlopen(req, timeout=15) as resp:
                text = resp.read().decode("utf-8")
                data = json.loads(text)

                # MI_5MINS_HIST format:
                # {"data": [[date, open, high, low, close], ...]}
                # Date is in ROC format like "114/01/02" (民國年/月/日)
                for row in data.get("data", []):
                    if len(row) >= 5:
                        date_str = row[0]
                        try:
                            # Parse ROC date "114/01/02" → 2025-01-02
                            parts = date_str.split("/")
                            if len(parts) == 3:
                                roc_year = int(parts[0])
                                month = int(parts[1])
                                day = int(parts[2])
                                # ROC year + 1911 = AD year
                                year = roc_year + 1911
                                date_obj = datetime(year, month, day)

                                def parse_num(s):
                                    if not s or s == "--":
                                        return None
                                    return float(s.replace(",", ""))

                                open_v = parse_num(row[1])
                                high_v = parse_num(row[2])
                                low_v = parse_num(row[3])
                                close_v = parse_num(row[4])

                                if close_v is None:
                                    continue

                                out.append({
                                    "date": date_obj.strftime("%Y-%m-%d"),
                                    "open": round(open_v, 2) if open_v else None,
                                    "high": round(high_v, 2) if high_v else None,
                                    "low": round(low_v, 2) if low_v else None,
                                    "close": round(close_v, 2),
                                    "volume": None,  # MI_5MINS_HIST doesn't include volume
                                })
                        except (ValueError, IndexError, TypeError):
                            continue

        except Exception as e:
            print(f"  TWSE {year_month}: {e}")

        # Move to next month
        if current_date.month == 12:
            current_date = datetime(current_date.year + 1, 1, 1)
        else:
            current_date = datetime(current_date.year, current_date.month + 1, 1)

        time.sleep(0.3)  # Rate limit

    return out


def fetch_yahoo_monthly(ticker):
    """Fetch monthly closes from Yahoo Finance."""
    if not HAS_YFINANCE:
        print(f"  yfinance not available for {ticker}")
        return []

    try:
        hist = yf.Ticker(ticker).history(period="max", interval="1mo")
        out = []
        for date, row in hist.iterrows():
            close = row.get("Close")
            if close is None or str(close) == "nan":
                continue
            out.append({
                "year": int(date.year),
                "month": int(date.month),
                "close": round(float(close), 2),
            })
        return out
    except Exception as e:
        print(f"  Yahoo {ticker}: {e}")
        return []


def fetch_stooq_monthly(symbol):
    url = f"https://stooq.com/q/d/l/?s={symbol}&i=m"
    req = Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; trading-dashboard)"})
    try:
        with urlopen(req, timeout=30) as resp:
            text = resp.read().decode("utf-8", errors="ignore")
    except (URLError, TimeoutError) as exc:
        print(f"  stooq {symbol}: {exc}")
        return []
    out = []
    reader = csv.DictReader(io.StringIO(text))
    for row in reader:
        date = row.get("Date") or ""
        close_s = row.get("Close") or ""
        if not date or not close_s:
            continue
        try:
            y, m, _ = date.split("-")
            out.append({
                "year": int(y),
                "month": int(m),
                "close": round(float(close_s), 2),
            })
        except ValueError:
            continue
    return out


def backfill(primary, secondary):
    """Primary takes precedence; secondary only fills year-month slots primary lacks."""
    have = {(p["year"], p["month"]) for p in primary}
    merged = list(primary)
    added = 0
    for s in secondary:
        if (s["year"], s["month"]) not in have:
            merged.append(s)
            added += 1
    merged.sort(key=lambda x: (x["year"], x["month"]))
    return merged, added


def build_annual(monthly):
    annual = {}
    for item in monthly:
        if item["month"] == 12:
            annual[item["year"]] = item["close"]
    if monthly:
        last = monthly[-1]
        annual.setdefault(last["year"], last["close"])
    return [{"year": y, "close": c} for y, c in sorted(annual.items())]


def load_existing_data(filepath):
    """Load existing indices.json if it exists."""
    if os.path.exists(filepath):
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"Warning: Could not load existing {filepath}: {e}")
    return {}


def update_daily_incremental(existing_daily, new_daily):
    """Merge new daily data with existing, removing duplicates."""
    if not new_daily:
        return existing_daily

    # Create a dict of existing data by date for easy lookup
    existing_dict = {d["date"]: d for d in existing_daily}

    # Add or update with new data
    for item in new_daily:
        existing_dict[item["date"]] = item

    # Return sorted by date
    return sorted(existing_dict.values(), key=lambda x: x["date"])


def weekly_closes(daily):
    """Last close of each Mon-Sun week. A week spanning New Year is split so
    every calendar year keeps its own first and last weekly point."""
    weeks = {}
    for row in daily:
        d = datetime.strptime(row["date"], "%Y-%m-%d").date()
        key = (d.year, d - timedelta(days=d.weekday()))
        weeks[key] = {"date": row["date"], "close": row["close"]}  # rows are sorted: last day wins
    return [weeks[k] for k in sorted(weeks)]


def merge_taiex_history(index_data, history):
    """Extend TAIEX back before Yahoo's daily series with data/taiex_history.json
    (see scripts/collect_taiex_history.py): close-only daily bars from 1990,
    month-end closes derived from them, year-end closes from 1967 and the
    1984-1989 monthly averages. Rows already present always win."""
    daily = index_data.get("daily", [])
    have_days = {r["date"] for r in daily}
    daily += [{"date": r["date"], "open": None, "high": None, "low": None,
               "close": r["close"], "volume": None}
              for r in history["daily"] if r["date"] not in have_days]
    daily.sort(key=lambda r: r["date"])
    index_data["daily"] = daily

    month_end = {}
    for r in history["daily"]:  # sorted by date, so the last day of each month wins
        month_end[(int(r["date"][:4]), int(r["date"][5:7]))] = r["close"]
    monthly = index_data.get("monthly", [])
    have_months = {(m["year"], m["month"]) for m in monthly}
    monthly += [{"year": y, "month": m, "close": c}
                for (y, m), c in month_end.items() if (y, m) not in have_months]
    monthly.sort(key=lambda m: (m["year"], m["month"]))
    index_data["monthly"] = monthly

    annual = build_annual(monthly)
    have_years = {a["year"] for a in annual}
    annual += [{"year": a["year"], "close": a["close"]}
               for a in history["annual"] if a["year"] not in have_years]
    index_data["annual"] = sorted(annual, key=lambda a: a["year"])

    index_data["monthly_avg"] = history["monthly_avg"]
    index_data["weekly"] = weekly_closes(daily)


def build_index(name, incremental=False):
    print(f"Fetching {name}...")

    if name == "TAIEX":
        # Try yfinance first (more stable), fall back to TWSE official API
        daily = fetch_yahoo_daily(YAHOO_INDICES[name], full_history=not incremental)
        print(f"  yahoo daily: {len(daily)} days")

        if not daily:
            print(f"  yahoo daily failed, trying TWSE API...")
            daily = fetch_twse_daily(full_history=not incremental)
            print(f"  TWSE daily: {len(daily)} days")

        if daily:
            print(f"  daily range: {daily[0]['date']} – {daily[-1]['date']}")
    else:
        daily = []

    # Fetch monthly data
    yahoo = fetch_yahoo_monthly(YAHOO_INDICES[name])
    print(f"  yahoo: {len(yahoo)} months")

    best_stooq = []
    for sym in STOOQ_CANDIDATES.get(name, []):
        candidate = fetch_stooq_monthly(sym)
        print(f"  stooq {sym}: {len(candidate)} months")
        if len(candidate) > len(best_stooq):
            best_stooq = candidate

    merged, added = backfill(yahoo, best_stooq)
    print(f"  merged: {len(merged)} months (+{added} from stooq)")
    if merged:
        print(f"  range: {merged[0]['year']}/{merged[0]['month']:02d} – "
              f"{merged[-1]['year']}/{merged[-1]['month']:02d}")

    result = {
        "monthly": merged,
        "annual": build_annual(merged),
    }

    if daily:
        result["daily"] = daily

    # Only TAIEX keeps daily bars in the file (size), so the US indices get
    # their weekly closes from a full daily download that isn't stored.
    if name == "TAIEX":
        weekly_src = daily
    else:
        weekly_src = fetch_yahoo_daily(YAHOO_INDICES[name], full_history=True)
        print(f"  yahoo daily for weekly: {len(weekly_src)} days")
    if weekly_src:
        result["weekly"] = weekly_closes(weekly_src)

    return result


def main():
    incremental = "--incremental" in sys.argv

    data_file = "data/indices.json"
    existing_data = load_existing_data(data_file) if incremental else {}

    data = {}
    any_fetch_succeeded = False

    for name in YAHOO_INDICES:
        new_index_data = build_index(name, incremental=incremental)

        # Track whether fetch produced any data (any of daily/monthly has rows)
        fetched_any = bool(
            new_index_data.get("daily")
            or new_index_data.get("monthly")
        )
        if fetched_any:
            any_fetch_succeeded = True

        if incremental and name in existing_data:
            existing = existing_data[name]

            # Daily: merge new into existing (keeps history, updates/appends latest)
            if new_index_data.get("daily") and existing.get("daily"):
                new_index_data["daily"] = update_daily_incremental(
                    existing["daily"], new_index_data["daily"]
                )
            elif not new_index_data.get("daily") and existing.get("daily"):
                # No new daily fetched — preserve existing daily history
                new_index_data["daily"] = existing["daily"]

            # Weekly: rebuild from the merged daily history when there is one
            # (the incremental daily fetch only covers a few days)
            if new_index_data.get("daily"):
                new_index_data["weekly"] = weekly_closes(new_index_data["daily"])
            elif not new_index_data.get("weekly") and existing.get("weekly"):
                new_index_data["weekly"] = existing["weekly"]

            # Monthly: preserve existing if new fetch returned empty
            if not new_index_data.get("monthly") and existing.get("monthly"):
                new_index_data["monthly"] = existing["monthly"]

            # Annual: preserve existing if new fetch returned empty
            if not new_index_data.get("annual") and existing.get("annual"):
                new_index_data["annual"] = existing["annual"]

        if name == "TAIEX" and os.path.exists(TAIEX_HISTORY_FILE):
            with open(TAIEX_HISTORY_FILE, encoding="utf-8") as f:
                merge_taiex_history(new_index_data, json.load(f))

        data[name] = new_index_data

    # Safety: if incremental fetch failed completely (network down, etc.),
    # don't overwrite the existing file with empty data.
    if incremental and not any_fetch_succeeded and existing_data:
        print("WARNING: No new data fetched in incremental mode. "
              "Keeping existing file unchanged to avoid data loss.")
        return

    tw = timezone(timedelta(hours=8))
    data["lastUpdated"] = datetime.now(tw).strftime("%Y-%m-%d %H:%M (TWT)")

    os.makedirs("data", exist_ok=True)
    with open(data_file, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"Wrote {data_file}")


if __name__ == "__main__":
    main()
