"""Collect TAIEX history before Yahoo's ^TWII daily series (which starts 1997-07)
into data/taiex_history.json. fetch_data.py merges this file into TAIEX on
every run, so the history survives the daily refresh.

Sources, most to least authoritative:
  - daily close 1990-01-04 onward: TWSE FMTQIK (每日市場成交資訊). TWSE publishes
    no open/high/low for these years there, and refuses dates before 1990-01-04.
  - yearly open/high/low/close and monthly averages 1984-1989: TWSE Fact Book
    2004, table "TAIEX (Monthly Average)" (pages 66-67).
  - year-end close 1967-1983: Wikipedia's TAIEX annual table, which cites CEIC.
    It matches the Fact Book exactly for 1984-1990.

Network access is needed (run it in GitHub Actions). Pass --local DIR to parse
already-downloaded Fact Book / Wikipedia files instead of fetching them.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from urllib.request import Request, urlopen

OUT_PATH = "data/taiex_history.json"
YAHOO_DAILY_START = "1997-07-02"
FMTQIK_URL = "https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK?date={ym}01&response=json"
FACTBOOK_URL = "https://www.twse.com.tw/downloads/zh/about/company/factbook/2004/066-067.pdf"
WIKI_URL = "https://en.wikipedia.org/w/index.php?title=TAIEX&action=raw"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
# Wikimedia's robot policy rejects browser-like agents from automated clients
# (HTTP 429); it wants an agent that names the tool and a contact URL.
WIKI_UA = "taiex-history-collector/1.0 (https://github.com/taiichiu/trading)"


def get(url, retries=3, ua=UA):
    for attempt in range(retries):
        try:
            with urlopen(Request(url, headers={"User-Agent": ua}), timeout=40) as r:
                return r.read()
        except Exception as exc:  # TWSE throttles bursts; back off and retry
            print(f"  {url}: {exc} (attempt {attempt + 1})")
            time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"giving up on {url}")


def num(s):
    return float(s.replace(",", ""))


def parse_fmtqik(payload):
    """FMTQIK month -> [{date, close, shares, value}]; dates are ROC (79/01/04)."""
    rows = []
    for r in payload.get("data", []):
        y, m, d = (int(x) for x in r[0].strip().split("/"))
        rows.append({
            "date": date(y + 1911, m, d).isoformat(),
            "close": num(r[4]),
            "shares": int(num(r[1])),
            "value": int(num(r[2])),
        })
    return rows


def fetch_fmtqik(first_month, last_month):
    rows, y, m = [], *first_month
    while (y, m) <= last_month:
        payload = json.loads(get(FMTQIK_URL.format(ym=f"{y}{m:02d}")))
        month_rows = parse_fmtqik(payload)
        if not month_rows:
            raise RuntimeError(f"FMTQIK {y}-{m:02d}: no rows ({payload.get('stat')})")
        rows += month_rows
        print(f"  FMTQIK {y}-{m:02d}: {len(month_rows)} days")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        time.sleep(3)
    return rows


def parse_factbook(pdf_bytes):
    """Fact Book 2004 pp.66-67 -> ({year: {open, high, low, close}}, {year: [12 monthly avgs]}).
    Page 66 holds Jan-Aug averages per year, page 67 Sep-Dec plus High/Low/Open/Close/Average."""
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(pdf_bytes)
        f.flush()
        text = subprocess.run(["pdftotext", "-layout", f.name, "-"],
                              capture_output=True, text=True, check=True).stdout
    left, right = text.split("\f")[:2]  # pdftotext separates pages with a form feed
    years = [int(y) for y in re.findall(r"^\s*(19[89]\d|200\d)\s", left, re.M)]
    nums = lambda line: [num(s) for s in re.findall(r"[\d,]+\.\d\d", line)]
    left_rows = [nums(l) for l in left.splitlines() if re.match(r"^\s*(19[89]\d|200\d)\s", l)]
    right_rows = [r for r in (nums(l) for l in right.splitlines()) if len(r) == 9]
    if not (len(years) == len(left_rows) == len(right_rows) == 20) or any(len(r) != 8 for r in left_rows):
        raise ValueError(f"unexpected Fact Book layout: {len(years)} years, {len(left_rows)}/{len(right_rows)} rows")
    yearly, monthly_avg = {}, {}
    for y, l, r in zip(years, left_rows, right_rows):
        monthly_avg[y] = l + r[:4]
        high, low, op, close, _avg = r[4:]
        yearly[y] = {"open": op, "high": high, "low": low, "close": close}
    return yearly, monthly_avg


def parse_wiki(text):
    """Wikipedia TAIEX annual table -> {year: year-end close}."""
    return {int(y): num(c) for y, c in re.findall(r"^\| (\d{4}) \|\| ([\d,]+\.\d+)", text, re.M)}


def main():
    local = sys.argv[sys.argv.index("--local") + 1] if "--local" in sys.argv else None
    read = lambda name, url, ua=UA: open(os.path.join(local, name), "rb").read() if local else get(url, ua=ua)

    print("Fact Book 2004 (1984-2003 yearly OHLC + monthly averages)...")
    fb_yearly, fb_monthly_avg = parse_factbook(read("factbook_2004_066-067.pdf", FACTBOOK_URL))
    print("Wikipedia annual table (1966-)...")
    wiki = parse_wiki(read("wiki_en_TAIEX.txt", WIKI_URL, WIKI_UA).decode("utf-8"))

    mismatch = [y for y in range(1984, 1990) if wiki.get(y) != fb_yearly[y]["close"]]
    print(f"  Wikipedia vs Fact Book year-end closes 1984-1989 mismatches: {mismatch or 'none'}")

    if local:
        daily = parse_fmtqik(json.load(open(os.path.join(local, "fmtqik_19900101.json"))))
    else:
        print("TWSE FMTQIK daily closes 1990-01 .. 1997-12 (1997-07+ only to cross-check Yahoo)...")
        daily = fetch_fmtqik((1990, 1), (1997, 12))

    # Cross-check FMTQIK year-end closes against the Fact Book.
    last_close = {}
    for r in daily:
        last_close[int(r["date"][:4])] = r["close"]
    for y in sorted(last_close):
        if y in fb_yearly:
            fb = fb_yearly[y]["close"]
            print(f"  {y} year-end: FMTQIK {last_close[y]} vs Fact Book {fb} ({'ok' if last_close[y] == fb else 'DIFF'})")
    if not local:
        overlap = [r for r in daily if r["date"] >= YAHOO_DAILY_START][:5]
        print("  FMTQIK rows overlapping Yahoo (compare close/volume units):", overlap)

    annual = []
    for y in range(1967, 1990):
        if y in fb_yearly:
            annual.append({"year": y, **fb_yearly[y], "source": "TWSE Fact Book 2004"})
        elif y in wiki:
            annual.append({"year": y, "close": wiki[y], "source": "Wikipedia (CEIC)"})
        else:
            raise ValueError(f"no year-end close for {y}")

    out = {
        "meta": {
            "description": "TAIEX before Yahoo's ^TWII daily series (1997-07-02); merged into "
                           "data/indices.json by scripts/fetch_data.py",
            "sources": {
                "daily": "TWSE FMTQIK 每日市場成交資訊: official daily close from 1990-01-04 "
                         "(no open/high/low published); shares/value = 成交股數/成交金額",
                "annual_1984_1989": "TWSE Fact Book 2004, TAIEX (Monthly Average), pp.66-67: "
                                    "yearly open/high/low/close",
                "monthly_avg_1984_1989": "TWSE Fact Book 2004: monthly average index",
                "annual_1967_1983": "Wikipedia TAIEX annual table (cites CEIC), year-end close; "
                                    "matches the Fact Book exactly for 1984-1990",
            },
            "generated": datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M (TWT)"),
        },
        "daily": [r for r in daily if r["date"] < YAHOO_DAILY_START],
        "annual": annual,
        "monthly_avg": [{"year": y, "month": m + 1, "avg": v}
                        for y in range(1984, 1990) for m, v in enumerate(fb_monthly_avg[y])],
    }
    if local:
        print(json.dumps({k: (v if k == "meta" else f"{len(v)} rows") for k, v in out.items()},
                         ensure_ascii=False, indent=1))
        return
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"Wrote {OUT_PATH}: {len(out['daily'])} daily ({out['daily'][0]['date']}..{out['daily'][-1]['date']}), "
          f"{len(annual)} annual, {len(out['monthly_avg'])} monthly averages")


if __name__ == "__main__":
    main()
