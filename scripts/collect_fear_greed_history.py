"""Collect CNN Fear & Greed readings from before CNN's own endpoint (which only
serves real data from 2021-01-22) into data/fear_greed_history.json.
fetch_fear_greed.py merges this file into data/fear_greed.json on every run.

CNN never published this history as a file. What survives are community
archives of the old CNN page, so every row from here is flagged "archive":
  - main: whit3rabbit/fear-greed-data, datasets/archive/fear-greed-pre-2021.csv
    (hackingthemarkets 2011-2015 + openstockalert 2015-2021, frozen by its author)
  - gap fill: hackingthemarkets/sentiment-fear-and-greed, datasets/fear-greed.csv,
    only for weekdays the main file lacks (e.g. 2020-06-05..07-09)
  - check: archive.org snapshots of CNN's page (whit3rabbit's scrape, ~1 a week),
    used only to measure how closely the archive tracks what CNN showed.

Needs network access to raw.githubusercontent.com.
"""

import csv
import hashlib
import io
import json
import os
import statistics
from datetime import date, datetime, timedelta, timezone
from urllib.request import Request, urlopen

OUT_PATH = "data/fear_greed_history.json"
CUTOFF = "2021-01-22"   # first date fetch_fear_greed.py takes from CNN itself
RAW = "https://raw.githubusercontent.com/"
MAIN_URL = RAW + "whit3rabbit/fear-greed-data/main/datasets/archive/fear-greed-pre-2021.csv"
GAP_URL = RAW + "hackingthemarkets/sentiment-fear-and-greed/master/datasets/fear-greed.csv"
CHECK_URL = RAW + "whit3rabbit/fear-greed-data/main/datasets/archive_org_fear_greed_data.csv"
UA = "fear-greed-history-collector/1.0 (https://github.com/taiichiu/trading)"


def get(url):
    with urlopen(Request(url, headers={"User-Agent": UA}), timeout=30) as resp:
        body = resp.read()
    return body.decode("utf-8-sig"), hashlib.sha256(body).hexdigest()


def parse(text, value_col):
    out = {}
    for row in csv.DictReader(io.StringIO(text)):
        d, v = (row.get("Date") or "").strip(), (row.get(value_col) or "").strip()
        if not d or not v:
            continue
        if "/" in d:
            m, dd, y = d.split("/")
            d = f"{int(y):04d}-{int(m):02d}-{int(dd):02d}"
        if date.fromisoformat(d).weekday() >= 5:
            continue
        out[d] = float(v)
    return out


def rating(v):
    # CNN's own bands, as its labels on the live series show.
    if v < 25:
        return "extreme fear"
    if v < 45:
        return "fear"
    if v < 55:
        return "neutral"
    if v < 75:
        return "greed"
    return "extreme greed"


def main():
    main_text, main_sha = get(MAIN_URL)
    gap_text, gap_sha = get(GAP_URL)
    check_text, check_sha = get(CHECK_URL)

    series = {d: v for d, v in parse(main_text, "Fear Greed").items() if d < CUTOFF}
    if len(series) < 2000:
        raise SystemExit(f"main archive looks wrong: only {len(series)} rows")
    first, last = min(series), max(series)

    filled = 0
    for d, v in parse(gap_text, "Fear Greed").items():
        if first <= d < CUTOFF and d not in series:
            series[d] = v
            filled += 1

    check = {d: v for d, v in parse(check_text, "Fear Greed").items() if d < CUTOFF}
    pairs = [(check[d], series[d]) for d in check if d in series]
    corr = statistics.correlation([a for a, _ in pairs], [b for _, b in pairs])
    mad = statistics.mean(abs(a - b) for a, b in pairs)
    print(f"archive: {len(series)} days {first}..{max(series)}, gap-filled {filled}; "
          f"vs archive.org snapshots: n={len(pairs)} r={corr:.3f} mean|diff|={mad:.1f}")

    rows = [{"date": d, "value": round(series[d], 1), "rating": rating(series[d])}
            for d in sorted(series)]
    out = {
        "meta": {
            "description": "CNN Fear & Greed 2011-2021/01 社群存檔（CNN 官方端點只提供 2021-01-22 之後的資料）",
            "sources": [
                {"role": "main", "url": MAIN_URL, "sha256": main_sha},
                {"role": "gap_fill", "url": GAP_URL, "sha256": gap_sha, "rows_used": filled},
                {"role": "check", "url": CHECK_URL, "sha256": check_sha},
            ],
            "check_vs_archive_org": {
                "n": len(pairs), "correlation": round(corr, 3), "mean_abs_diff": round(mad, 1),
            },
            "first_date": rows[0]["date"],
            "last_date": rows[-1]["date"],
            "count": len(rows),
            "collected": datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d"),
        },
        "data": rows,
    }
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    print(f"Wrote {OUT_PATH}")


if __name__ == "__main__":
    main()
