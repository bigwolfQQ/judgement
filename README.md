# 大法庭裁定監控（daici-monitor）

自動監控最高法院「民事大法庭裁定統一見解」與「刑事大法庭裁定統一見解」頁面，
一有新裁定就透過 LINE Messaging API 推播通知。架構比照原本的招考公告監控系統：
GitHub Actions 排程 + Python 爬蟲 + 狀態比對 + LINE 推播。

## 監控目標

- 民事：https://tps.judicial.gov.tw/tw/lp-1110-011.html
- 刑事：https://tps.judicial.gov.tw/tw/lp-1111-011.html

## 部署步驟

1. **建立 GitHub repo**
   在 GitHub 上新建一個獨立 repo（例如 `daici-monitor`），把這個資料夾的內容全部推上去：

   ```bash
   cd daici-monitor
   git init
   git add .
   git commit -m "init: 大法庭裁定監控"
   git branch -M main
   git remote add origin https://github.com/<你的帳號>/daici-monitor.git
   git push -u origin main
   ```

2. **設定 GitHub Secrets**
   到 repo 的 `Settings > Secrets and variables > Actions`，新增以下兩個 secrets
   （沿用你原本招考公告監控系統的同一組 LINE 設定即可）：

   - `LINE_CHANNEL_ACCESS_TOKEN`：LINE 官方帳號 Messaging API 的 Channel Access Token
   - `LINE_USER_ID`：要接收通知的 User ID

3. **手動觸發測試一次**
   到 repo 的 `Actions` 分頁，選擇「大法庭裁定監控」workflow，點選 `Run workflow` 手動執行一次，
   確認：
   - 有沒有紅色錯誤（例如抓取失敗、驗證碼攔截）
   - `data/seen.json` 有沒有正常被寫入資料並提交

   **第一次執行不會發送 LINE 通知**（因為所有裁定都會被視為「基準資料」），
   從第二次執行開始，只要偵測到新裁定才會推播。

4. **確認排程**
   預設每天台灣時間 09:00 與 18:00 各跑一次（見 `.github/workflows/monitor.yml` 的 cron 設定），
   可依需求自行調整頻率。

## ⚠️ 已知風險與限制

1. **反機器人驗證碼**：司法院/最高法院網站部分頁面設有「流量異常」圖形驗證碼機制。
   若自動化請求被判定為機器人流量，該次執行會抓取失敗（`monitor.py` 會印出警告訊息，
   不會發假通知，但也不會抓到新資料）。建議：
   - 先用預設頻率（一天兩次）觀察一陣子
   - 若持續被攔截，降低頻率（例如改成一天一次）
   - 或改抓取司法院「法學資料檢索系統」（law.judicial.gov.tw）的結構化清單頁作為替代來源

2. **網頁結構未完整驗證**：由於建置當下無法直接以瀏覽器檢視該網站實際渲染後的 HTML 結構
   （受 robots.txt 限制），`monitor.py` 採用「全文字掃描 + 案號正則比對」的保守策略，
   刻意不依賴特定 CSS class/id，以提高存活率。**強烈建議第一次手動執行後，
   打開 Actions 的執行紀錄（log），確認有正常解析到裁定項目、且案號格式正確**。
   若發現漏抓、誤抓，或完全沒抓到，請對照網頁原始碼調整 `monitor.py` 裡的
   `CASE_NO_PATTERN` 正則或 `extract_items()` 函式。

3. **案號正則可能不夠全面**：目前涵蓋 `台上大字`、`台抗大字`、`台簡上大字`、`台再大字`、
   `台非常上訴大字` 等常見格式，若日後出現新格式的大法庭裁定案號，需要更新正則。

## 檔案結構

```
daici-monitor/
├── .github/workflows/monitor.yml   # GitHub Actions 排程設定
├── monitor.py                      # 主程式：抓取、比對、通知
├── requirements.txt                # Python 相依套件
├── data/seen.json                  # 狀態檔（已見過的裁定清單，程式自動維護）
└── README.md                       # 本說明文件
```
