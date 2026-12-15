# 市場韻腳資料庫 (Market Rhyme Database)

> 歷史不會重複，但是會押韻

純靜態網站，透過 GitHub Pages 部署。

## 內容

### 週期圖表（自動更新）
- **十年週期疊加圖** — 各十年標準化為起始=100，支援線性/對數切換，可切換 TAIEX / NASDAQ
- **尾數年月度比較圖** — 選擇年份尾數 0–9，比較該尾數所有年份 1–12 月的表現

### 規律與心法（手動編輯 `data/rhymes.json`）
- **韻腳規則** — 空頭年週期、Q4 低點慣性、四巫日策略、9 月慣性、早盤籌碼訊號等
- **風險管理** — 亞當理論 / K5 / 王醫師 三套停損與部位管理框架
- **操盤哲學** — 核心信念、心法六階段、金句

### K 線頁疊加層
- **巴菲特指標** — 年度近似值，於 K 線右側多畫一條 % 軸（資料：`data/buffett.json`）
- **天體層** — 2020–2030 水/金/火/木/土 + 北交點轉星座事件，可選行星 + 切換箭頭/標籤/順逆行
  - 重新生成：`python scripts/gen_celestial.py` → 輸出 `data/celestial.json`
  - 演算法：NASA JPL `approx_pos` 軌道元素 + Kepler 解，地心黃經
  - 精度：水–火 ±1 天、木/土 ±3 天、北交點（mean node）<1 天

## 指數資料

- **TAIEX** `^TWII`（台股加權指數）
- **NASDAQ** `^IXIC`（納斯達克綜合指數）

資料源：Yahoo Finance（近期）＋ stooq.com（早期回推）。每個交易日（週二–六）台灣時間 16:30 自動更新。

## 檔案結構

```
index.html                         首頁
pages/kline.html                    K線走勢頁（日/週/月K，含天體、節日、四巫日標記）
pages/pattern-analyzer.html        規律分析儀表板（事件窗口／全年月度／十年週期三種模式）
pages/witching-analysis.html       四巫日區間分析頁
pages/swing.html                   五線趨勢波段策略（今日部位、翻轉價、回測）
scripts/swing_strategy.py          波段策略計算＋回測 → data/backtests/swing_strategy.json（每日 workflow 自動執行）
pages/celestial.html               天體位置頁
pages/rhymes.html                  韻腳規則頁
pages/risk.html                    風險管理頁
pages/philosophy.html              操盤哲學頁
js/charts.js                       共用資料載入與正規化函式
data/indices.json                  指數資料（由 GitHub Actions 產生）
data/fear_greed.json               CNN 恐懼貪婪指數（由 GitHub Actions 產生，K線頁面板用；2021/1/22 以前併入社群存檔）
data/fear_greed_history.json       CNN 恐懼貪婪 2011–2021/1 社群存檔（標註來源與 archive.org 比對結果）
data/taiex_history.json            台股 1997 年中以前的歷史（1990 起每日收盤、1967 起年收盤，標註來源；每日更新時併入 indices.json）
data/rhymes.json                   韻腳/風管/哲學資料（手動編輯）
scripts/fetch_data.py              yfinance + stooq 抓取腳本
scripts/fetch_fear_greed.py        CNN 恐懼貪婪指數抓取腳本（首次執行回補全部歷史）
scripts/collect_fear_greed_history.py  一次性收集 data/fear_greed_history.json（GitHub 上的社群存檔）
scripts/collect_taiex_history.py   一次性收集 data/taiex_history.json（證交所 FMTQIK、Fact Book、Wikipedia/CEIC）
.github/workflows/update_data.yml  每交易日台灣 16:30 自動更新（抓取腳本變更時也會執行）
requirements.txt                   Python 相依套件
```

## 部署到 GitHub Pages

1. 進入 repo → **Settings** → **Pages**
2. 在「Build and deployment」，Source 選 **Deploy from a branch**
3. Branch 選擇部署用分支（如 `main`）、資料夾選 `/ (root)`
4. 按 **Save**
5. 幾分鐘後網站上線：`https://<帳號>.github.io/trading/`

## 首次初始化資料

`data/indices.json` 初始為空。手動觸發 workflow 以抓取完整歷史：

1. 進入 repo → **Actions**
2. 左側選 **Update TAIEX Data** → **Run workflow**
3. 約 1 分鐘後完成，網頁重新整理即可看到圖表

## 編輯韻腳/風管/哲學

直接修改 `data/rhymes.json`，前端會自動載入新內容。Schema 細節見檔案頂端 `meta` 區塊。

## 本地測試

```bash
pip install -r requirements.txt
python scripts/fetch_data.py   # 會產生 data/indices.json
python -m http.server 8000     # 然後開 http://localhost:8000
```

## 自動更新排程

`.github/workflows/update_data.yml` 使用 cron `30 8 * * 2-6`（UTC 08:30 = 台灣時間 16:30，週二–六對應台灣週一–五收盤後）。
