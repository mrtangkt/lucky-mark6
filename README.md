# 幸運六合彩（GitHub Pages PWA ＋ 自動更新 ＋ ntfy 中獎通知）

呢套檔案已經將 Demo 模擬數據抽走，改為讀取真實 `history.json`，並接好 GitHub Actions 定時更新、私人 GitHub Gist 同步 `tickets.json`，以及 **ntfy 僅限中獎先推送手機彈窗**。

## 檔案結構

- `index.html` — 主網頁 PWA（4 個分頁、5 級字體、6–49 字對獎、連續買幾期 EV／蒙地卡羅、已儲存跟進日期期數、Gist 雲端同步）
- `manifest.json` / `sw.js` / `icon-192.png` / `icon-512.png` — PWA 安裝設定與圖示
- `history.json` — 歷史開獎資料庫（暫放最新確認期數 `26/135`，跑一次 `seed_history.yml` 就會自動抓齊）
- `tickets.example.json` — 私人 Gist `tickets.json` 起始範本
- `update.py` — 抓數（主來源樂透彩幸運發財網、後備樂透雲）＋ 組合數學對獎 ＋ Gist 同步 ＋ ntfy 推送
- `requirements.txt` — Python 依賴（`requests`、`beautifulsoup4`）
- `.github/workflows/seed_history.yml` — 手動建庫（抓齊歷史開獎）
- `.github/workflows/update.yml` — 每晚香港時間 **22:30** 及翌日 **08:00** 自動更新與對獎通知

---

## 快速部署步驟

### 步驟 1：建立 GitHub Repository 並上載檔案
1. 登入 GitHub → 建立新 Public Repo（例如 `lucky-mark6`）。
2. 上載根目錄所有檔案：`index.html`、`manifest.json`、`sw.js`、`icon-192.png`、`icon-512.png`、`history.json`、`tickets.example.json`、`update.py`、`requirements.txt`、`README.md`。
3. **特別注意隱藏資料夾 `.github`**：喺 Windows 用網頁版拖曳上載有時會漏咗 `.github`。最穩陣係喺 GitHub Repo 撳 **`Add file → Create new file`**：
   - 檔名輸入 `.github/workflows/seed_history.yml`，貼上對應內容並 Commit。
   - 再輸入 `.github/workflows/update.yml`，貼上對應內容並 Commit。

### 步驟 2：開啟 GitHub Pages
1. Repo → **`Settings → Pages`**
2. `Source` 揀 **`Deploy from a branch`**，`Branch` 揀 **`main` / `/ (root)`** → **Save**。
3. 等約 1–2 分鐘就會有專屬網址：`https://<你嘅用戶名>.github.io/lucky-mark6/`。

### 步驟 3：建立私人 Gist 同步你嘅飛（選用，但開背景通知必備）
1. 打開 `https://gist.github.com/` → 建立 **Create secret gist**。
2. 檔名必須係 **`tickets.json`**，內容貼上：
   ```json
   {
     "updated_at": "",
     "notifiedKeys": [],
     "tickets": []
   }
   ```
3. 複製網址最尾段英數字串，就係你嘅 **`GIST_ID`**。
4. 前往 GitHub 右上頭像 → **`Settings → Developer settings → Personal access tokens → Tokens (classic)`** → 產生新 Token，只勾選 **`gist`** 權限即可。

### 步驟 4：安裝 ntfy App 並自訂頻道名
1. 手機安裝免費 **`ntfy`** App（Android / iPhone 均免開帳號）。
2. 撳 **`+`** 訂閱一條夠長、唔易撞名嘅專屬頻道名（例：`tang-mark6-9k4p7x2q`）。
3. **Android 小貼士**：去系統設定將 ntfy 嘅電池用量改為「不受限制／容許背景活動」，確保鎖機都即時收到通知。

### 步驟 5：填入 GitHub Repository Secrets
Repo → **`Settings → Secrets and variables → Actions → New repository secret`**，新增 3 個：
- `GIST_TOKEN`：步驟 3 產生嘅 Token
- `GIST_ID`：步驟 3 嘅 Gist ID
- `NTFY_TOPIC`：步驟 4 嘅專屬頻道名

### 步驟 6：先手動跑一次歷史建庫
1. Repo → **`Actions`** → 左邊揀 **`Seed Mark Six History`** → **`Run workflow`**。
2. 跑完之後，`history.json` 就會自動寫入 2002 年 7 月改為 49 個號碼時期以來網站收錄嘅歷史紀錄。
   *(若某網站改版導致日誌顯示 `returned 0 usable draws`，只需貼上該段 Action log，我哋即刻可以幫你微調解析器。)*
3. 之後喺手機打開你嘅 GitHub Pages 網址 → 撳右上角 **`⚙️`** 貼入 **`GIST_ID`** 同 **`GIST_TOKEN`**（只儲喺你部手機本機瀏覽器，唔會公開）→ 買飛後撳 **「💾 儲存跟進」** 即自動同步，並可加入主畫面做 PWA！

---

## 注意事項
- **僅限中獎先通知**：每晚 22:30 同翌日 08:00 自動執行；平時唔中保持安靜，已通知嘅期數會記喺 `notifiedKeys` 防止重複彈窗。
- 頭、二、三獎屬浮動獎金，通知同 App 均只報注數；四至七獎報固定獎金。
- 本工具作數據分析與跟進對獎輔助，六合彩每期結果均為獨立隨機事件，請理性投注。
