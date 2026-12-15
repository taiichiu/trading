"""五線趨勢波段策略 (5-MA Ensemble Trend Swing) — TAIEX daily.

規則（每日收盤後判斷）:
  - 五條均線: 20/30/40/50/60 日收盤均線。
  - 每條線各自一個開關，帶 0.5% 緩衝避免來回洗:
      收盤 > MA x 1.005 → 開 ; 收盤 < MA x 0.995 → 關 ; 介於中間 → 維持前一天狀態
  - 目標部位 = 開著的線數 / 5  →  0/20/40/60/80/100%，分批進出。
  - 下一次執行（收盤附近或隔日開盤）調整到目標部位。

研究方法（結論見 data/backtests/swing_strategy.json -> research）:
  - 樣本內 1991–2012 選規則，樣本外 2013–至今驗證，不在樣本外調參數。
  - 跨市場驗證：同邏輯套在 NASDAQ 週線（4/6/8/10/12 週）。

輸出: data/backtests/swing_strategy.json
"""

import json
import os
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDICES = os.path.join(ROOT, "data", "indices.json")
OUT = os.path.join(ROOT, "data", "backtests", "swing_strategy.json")

MAS = [20, 30, 40, 50, 60]
BAND = 0.005
COST_FUT = 0.0015   # 來回成本：台指期/小台/微台（含滑價，偏保守）
COST_ETF = 0.004    # 來回成本：0050 等 ETF（手續費 + 0.1% 證交稅 + 滑價）
IS_END = "2013-01-01"
START = "1991-01-01"


def load_taiex():
    d = json.load(open(INDICES, encoding="utf-8"))
    df = pd.DataFrame(d["TAIEX"]["daily"])
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index()
    df["close"] = df["close"].astype(float)
    df["open"] = df["open"].astype(float)
    return df, d


def line_states(c):
    states = {}
    for n in MAS:
        ma = c.rolling(n).mean().values
        cc = c.values
        s, out = 0, np.zeros(len(cc))
        for i in range(len(cc)):
            if np.isnan(ma[i]):
                continue
            if s == 0 and cc[i] > ma[i] * (1 + BAND):
                s = 1
            elif s == 1 and cc[i] < ma[i] * (1 - BAND):
                s = 0
            out[i] = s
        states[n] = pd.Series(out, index=c.index)
    return states


def strat_returns(pos, ret, cost):
    """pos decided at close t, applied to return t -> t+1."""
    p = pos.shift(1).fillna(0)
    return p * ret - p.diff().abs().fillna(0) * cost / 2


def stats(r, pos):
    r = r.dropna()
    if len(r) < 20:
        return None
    eq = (1 + r).cumprod()
    yrs = len(r) / 250
    cagr = eq.iloc[-1] ** (1 / yrs) - 1
    dd = (eq / eq.cummax() - 1).min()
    sharpe = r.mean() / r.std() * np.sqrt(250) if r.std() > 0 else 0
    p = pos.shift(1).fillna(0).reindex(r.index)
    turnover = p.diff().abs().sum() / yrs
    return {
        "cagr": round(cagr * 100, 1),
        "mdd": round(dd * 100, 1),
        "sharpe": round(float(sharpe), 2),
        "mar": round(cagr / -dd, 2) if dd < 0 else None,
        "exposure": round(float(p.mean()) * 100),
        "turnover_per_year": round(float(turnover), 1),
        "years": round(yrs, 1),
    }


def segment(r, pos, a, b=None):
    m = r.index >= a
    if b:
        m &= r.index < b
    return stats(r[m], pos[m])


def nasdaq_check(d):
    w = pd.DataFrame(d["NASDAQ"]["weekly"])
    w["date"] = pd.to_datetime(w["date"])
    w = w.set_index("date")["close"].astype(float)
    wr = w.pct_change().fillna(0)
    e = sum((w > w.rolling(n).mean()).astype(float) for n in [4, 6, 8, 10, 12]) / 5
    p = e.shift(1).fillna(0)
    rr = p * wr - p.diff().abs().fillna(0) * COST_FUT / 2

    def st(x):
        eq = (1 + x).cumprod()
        y = len(x) / 52
        dd = (eq / eq.cummax() - 1).min()
        return {"cagr": round((eq.iloc[-1] ** (1 / y) - 1) * 100, 1), "mdd": round(dd * 100, 1),
                "sharpe": round(float(x.mean() / x.std() * np.sqrt(52)), 2)}

    out = []
    for a, b, label in [("1972-01-01", IS_END, "1972–2012"), (IS_END, "2100-01-01", "2013–至今")]:
        m = (w.index >= a) & (w.index < b)
        out.append({"period": label, "strategy": st(rr[m]), "buy_hold": st(wr[m])})
    return out


def main():
    df, raw = load_taiex()
    c = df["close"]
    ret = c.pct_change().fillna(0)
    states = line_states(c)
    pos = sum(states.values()) / len(MAS)
    bh = pd.Series(1.0, index=c.index)

    r_fut = strat_returns(pos, ret, COST_FUT)
    r_etf = strat_returns(pos, ret, COST_ETF)
    r_bh = ret.copy()

    # 隔日開盤執行版（1998 起才有開盤價）
    o = df["open"]
    has_open = o.notna() & (df.index >= "1998-01-01")
    p_prev = pos.shift(1).fillna(0)
    p_prev2 = pos.shift(2).fillna(0)
    # 前一日收盤 -> 今日開盤 用舊部位；今日開盤 -> 今日收盤 用新部位
    gap = (o / c.shift(1) - 1).fillna(0)
    intra = (c / o - 1).fillna(0)
    r_open = p_prev2 * gap + p_prev * intra
    r_open = r_open - (p_prev - p_prev2).abs() * COST_FUT / 2
    r_open = r_open[has_open]

    periods = [("全期 1991–至今", START, None), ("樣本內 1991–2012", START, IS_END), ("樣本外 2013–至今", IS_END, None)]
    table = []
    for label, a, b in periods:
        table.append({
            "period": label,
            "strategy_futures_cost": segment(r_fut, pos, a, b),
            "strategy_etf_cost": segment(r_etf, pos, a, b),
            "buy_hold": segment(r_bh, bh, a, b),
        })
    open_exec = {
        "close_exec": segment(r_fut, pos, "1998-01-01"),
        "next_open_exec": stats(r_open, pos),
    }

    m = r_fut.index >= START
    yearly = []
    for y, grp in r_fut[m].groupby(r_fut[m].index.year):
        b = r_bh[m][r_bh[m].index.year == y]
        yearly.append({"year": int(y), "strategy": round(((1 + grp).prod() - 1) * 100, 1),
                       "buy_hold": round(((1 + b).prod() - 1) * 100, 1),
                       "avg_exposure": round(float(pos.shift(1)[grp.index].mean()) * 100)})

    eq_s = (1 + r_fut[m]).cumprod()
    eq_b = (1 + r_bh[m]).cumprod()
    wk = pd.DataFrame({"s": eq_s, "b": eq_b, "p": pos[m]}).resample("W-FRI").last().dropna()
    curve = [{"date": i.strftime("%Y-%m-%d"), "strategy": round(float(r.s), 4),
              "buy_hold": round(float(r.b), 4), "position": round(float(r.p), 2)} for i, r in wk.iterrows()]

    # 部位變動紀錄（最近 40 筆）
    chg = pos[pos.diff().fillna(0) != 0]
    changes = [{"date": i.strftime("%Y-%m-%d"), "close": round(float(c[i]), 2),
                "from": round(float(pos.shift(1)[i]) * 100), "to": round(float(v) * 100)}
               for i, v in chg.tail(40).items()]

    last = c.index[-1]
    lines = []
    for n in MAS:
        ma = float(c.rolling(n).mean().iloc[-1])
        on = bool(states[n].iloc[-1])
        lines.append({"ma": n, "value": round(ma, 2), "on": on,
                      "flip_price": round(ma * (1 - BAND) if on else ma * (1 + BAND), 2),
                      "flip_rule": "收盤跌破此價 → 關" if on else "收盤站上此價 → 開",
                      "distance_pct": round((float(c.iloc[-1]) / ma - 1) * 100, 2)})

    out = {
        "meta": {
            "name": "五線趨勢波段 (5-MA Ensemble Trend Swing)",
            "market": "TAIEX 加權指數（可用台指期/小台/微台或 0050 執行）",
            "generated": datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M (TWT)"),
            "data_last_date": last.strftime("%Y-%m-%d"),
            "params": {"mas": MAS, "band": BAND, "cost_futures_roundtrip": COST_FUT,
                       "cost_etf_roundtrip": COST_ETF, "in_sample_end": IS_END},
            "caveats": [
                "TAIEX 為價格指數不含股息；持有 0050 現股時可領股息（約 3%/年），空手時拿不到，實際與 B&H 的差距會比表上再大一些。",
                "空手時現金報酬以 0 計（實際可放定存/貨幣基金）。",
                "回測以收盤價執行。台指期日盤 13:45 收、比現貨 13:30 晚 15 分鐘，可看到現貨收盤後再下單；若改隔日開盤執行，Sharpe 與回撤明顯變差（見 open_exec）。",
                "過去績效不代表未來；趨勢策略在盤整年會連續小虧（如 2015、2018）。",
            ],
        },
        "signal": {
            "date": last.strftime("%Y-%m-%d"),
            "close": round(float(c.iloc[-1]), 2),
            "position_pct": round(float(pos.iloc[-1]) * 100),
            "prev_position_pct": round(float(pos.iloc[-2]) * 100),
            "lines": lines,
        },
        "performance": table,
        "open_exec": open_exec,
        "research": {
            "summary": [
                "台股日線偏「動能/趨勢」而非「均值回歸」：RSI 超賣拉回買進類策略在 1991–2012 全數負報酬。",
                "單一均線最佳參數不穩定（樣本內 MA50 最佳、樣本外 MA20 最佳），故採 20–60 日五線平均，不押單一參數。",
                "加上 NASDAQ/SOX 週線濾網在樣本外沒有改善，未採用。",
                "0.5% 緩衝帶讓換手率降約 35%，在 ETF 成本下樣本外 Sharpe 由 0.59 升到 0.71。",
                "核心價值是砍掉大空頭（" + "、".join(
                    f"{y['year']} {y['buy_hold']:+.0f}%→{y['strategy']:+.0f}%" for y in yearly if y["year"] in (2000, 2008, 2022)
                ) + "），代價是多頭年少賺；盤整急殺年也可能比買進持有更差（" + "、".join(
                    f"{y['year']} {y['strategy']:+.0f}% vs {y['buy_hold']:+.0f}%" for y in yearly
                    if y["strategy"] < y["buy_hold"] and y["strategy"] < -5) + "）。",
            ],
            "nasdaq_cross_check": nasdaq_check(raw),
        },
        "yearly": yearly,
        "changes": changes,
        "curve": curve,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"signal {out['signal']['date']}: {out['signal']['position_pct']}%  -> {OUT}")
    for row in table:
        print(row["period"], row["strategy_futures_cost"], "| B&H", row["buy_hold"])
    print("open exec:", open_exec)


if __name__ == "__main__":
    main()
