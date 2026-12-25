# Mac 端 OBS 一次性設定指南

本專案 Mac 路線採用 **OBS Studio（內建 obs-websocket v5）** 搭配 `scripts/obs_control.py` 進行螢幕與會議音訊錄製。
macOS 版 OBS 原生支援 **ScreenCaptureKit（macOS 螢幕擷取 + 應用程式音訊擷取）**，**不需安裝 BlackHole 虛擬音訊裝置**。

---

## 前置需求

- macOS 13（Ventura）或以上（應用程式音訊擷取需 macOS 13+）
- OBS Studio 28 以上（建議 30+，已內建 obs-websocket v5）
- Python 3 + `websocket-client`：
  ```bash
  pip3 install websocket-client
  ```

---

## 步驟一：授予 macOS 系統權限

1. 開啟 **系統設定 → 隱私權與安全性 → 螢幕與系統音訊錄製（Screen & System Audio Recording）**。
2. 勾選 **OBS.app**（若尚未出現，先啟動一次 OBS 後再回來勾選並重開 OBS）。
3. 若需要錄製自己的麥克風，一併於 **麥克風** 權限中勾選 **OBS.app**。

---

## 步驟二：建立場景與來源（螢幕擷取 + App 音訊擷取）

1. 開啟 OBS Studio，在左下角「場景（Scenes）」新增或重新命名一個場景，例如 `ClassCapture`。
2. 在「來源（Sources）」點擊 `+`，新增 **macOS 螢幕擷取（macOS Screen Capture）**：
   - 擷取方法選 **顯示器擷取（Display Capture）** 或 **視窗擷取（Window Capture）**（指定 Google Chrome / Zoom）。
   - 若希望自動切畫面時也穩穩錄到全螢幕簡報，建議選「顯示器擷取」；若只錄單一瀏覽器視窗且不想露出其他桌面通知，選「視窗擷取」。
   - **重要**：若不希望錄到其他系統通知聲，可在該螢幕擷取來源內容中關閉音訊（或依 OBS 版本將「音訊混音器」中重複的音軌靜音），改由下方專用 App 音訊來源收音。
3. 在「來源（Sources）」點擊 `+`，新增 **應用程式音訊擷取（Application Audio Capture）**：
   - 選取開課使用的應用程式（例如 **Google Chrome** 或 **zoom.us**）。
   - 這樣只會錄進會議／課程 App 的聲音，不會錄到 LINE/Slack 提示音。
4. 檢查右下角「音訊混音器（Audio Mixer）」：
   - 若不需錄環境麥克風，將「麥克風/輔助音訊（Mic/Aux）」靜音，避免收到鍵盤或環境雜音。
   - 播放一段影片測試音訊表條是否有跳動。

---

## 步驟三：設定錄影輸出格式

1. 開啟 OBS **設定 → 輸出（Output）**：
   - **錄影格式**：建議選 `Fragmented MP4 (.mp4)` 或 `Matroska Video (.mkv)`（若選 `.mkv`，建議於「進階」勾選「自動重新封裝為 MP4」），即使中途當機或強制結束也較不易損毀整支影片。
   - **音訊編碼器**：`FFmpeg AAC`（128 kbps 或 160 kbps 即可）。
   - **錄影路徑**：可先設一個預設資料夾；執行 `obs_control.py start -o <路徑/檔名>` 時腳本會依需求自動切換目錄與檔名樣板。

---

## 步驟四：啟用 OBS WebSocket 伺服器

1. 在 OBS 上方選單開啟 **工具（Tools）→ WebSocket 伺服器設定（WebSocket Server Settings）**。
2. 勾選 **啟用 WebSocket 伺服器（Enable WebSocket server）**。
3. 確認 **伺服器連接埠（Server Port）** 為 `4455`。
4. 勾選 **啟用驗證（Enable Authentication）**，設定一組 **伺服器密碼（Server Password）**（可按「產生密碼」），點「套用」並「確定」。

---

## 步驟五：設定環境變數與測試驗證

1. 在終端機設定密碼環境變數（**切勿將密碼寫進腳本或 git**）：
   ```bash
   export OBS_WS_PASSWORD="你的OBS_WebSocket密碼"
   ```
   （可寫入 `~/.zshrc` 或本機專用 env 檔，注意勿 commit。）

2. 確認連線與場景狀態：
   ```bash
   python3 scripts/obs_control.py status
   python3 scripts/obs_control.py scene
   ```

3. 試錄 5 秒驗證畫面與聲音：
   ```bash
   python3 scripts/obs_control.py start --scene "ClassCapture" --output /tmp/obs_test
   sleep 5
   python3 scripts/obs_control.py stop
   ```

4. 打開 `stop` 印出的檔案路徑，確認 **畫面正常** 且 **有會議 App 音訊**，即完成 Mac 端一次性設定。
