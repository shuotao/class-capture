# VM 無頭路線環境安裝結果

日期：2026-12-25｜腳本：`scripts/vm_setup.sh`｜環境：Ubuntu 24.04.5、x86_64、Python 3.12.3

## 結論

| 項目 | 結果 |
|---|---|
| `vm_setup.sh` idempotent、無 sudo | 完成（連跑 3 次皆成功） |
| PulseAudio（使用者空間）+ null sink | 通過 |
| Xvfb 啟動、x11grab 取幀 | 通過 |
| ffmpeg x11grab + pulse 錄 5 秒，含影音軌 | 通過 |
| Playwright 下載 Chromium | **失敗：環境政策 403 擋下** |
| Chromium 在 Xvfb 內有頭開頁並截圖 | **未通過**（見「未解決問題」） |
| Chromium 無頭開本機測試頁截圖 | 通過，但只能用 `data:` URL，且是無頭 |

**路線 B 目前不能直接放行**：後備 Chromium 讀不到 Xvfb，也沒有 PulseAudio 連線。要補一個能在 Xvfb 內有頭執行的 Chromium 才能繼續。

## 裝了什麼

| 元件 | 版本 | 位置 | 來源 |
|---|---|---|---|
| Python venv | 3.12.3 | `~/.local/opt/class-capture-venv` | 系統 python3 |
| playwright (Python) | 1.66.1 | 同上 | PyPI |
| pillow | 13.0.0 | 同上 | PyPI |
| PulseAudio + pulseaudio-utils | 16.1 | `~/.local/pa/root`（`apt-get download` + `dpkg-deb -x`） | Ubuntu 官方庫 |
| 其餘 PA 相依 | libwebrtc-audio-processing1、libspeexdsp1、libtdb1、libavcodec60、libsoup-3.0、gstreamer 等 27 個套件 | 同上 | Ubuntu 官方庫 |
| Chromium（後備） | 158.0.8127.123 | `/opt/hatch/bin/hatch-chromium-sandbox`（映像內建，未下載） | 環境提供 |
| ffmpeg（系統既有） | 9.1，含 `pulse`、`x11grab` 輸入 | `/usr/bin/ffmpeg` | 既有 |
| Xvfb（系統既有） | `/usr/bin/Xvfb` | 既有 | 既有 |

產生的檔案：
- `~/.local/pa/env.sh`：PATH、LD_LIBRARY_PATH、`PULSE_*`。source 後可用 `pulseaudio`、`pactl`、`parec`。
- `~/.local/pa/default.pa`：只載入 unix socket、`meeting_sink`、`mic_null`，不碰硬體模組。
- `~/.local/pa/chrome_bin`：記錄實際使用的 Chromium 路徑。
- 私有 apt 狀態：`~/.cache/class-capture-apt`。

## 驗證證據

測試工作目錄：`/tmp/vmv`（暫存，未納入 repo）。

1. **PulseAudio**：
   ```
   Server Name: pulseaudio
   Default Sink: meeting_sink
   0 meeting_sink module-null-sink.c s16le 2ch 44100Hz IDLE
   1 mic_null     module-null-sink.c s16le 2ch 44100Hz IDLE
   ```
2. **Xvfb**：`Xvfb :99 -screen 0 1600x900x24` 啟動，`/tmp/.X11-unix/X99` 存在，ffmpeg x11grab 取單幀成功。
3. **Chromium 截圖（無頭）**：Playwright `launch(executable_path=..., headless=True)` 開 `data:` URL。讀回 h1 文字為 `class-capture test`，輸出 1280×720 PNG，左上像素 (34,51,85) 與頁面背景色 `#235` 相符。
4. **ffmpeg 5 秒測試檔**：用 `paplay` 把 440Hz 正弦波送進 `meeting_sink`，再錄：
   ```
   ffmpeg -f x11grab -framerate 15 -video_size 1600x900 -i :99 \
          -f pulse -i meeting_sink.monitor -t 5 \
          -c:v libx264 -preset veryfast -crf 26 -pix_fmt yuv420p -c:a aac -b:a 96k test5s.mp4
   ffprobe: h264 1600x900 5.0s ｜ aac 5.0s
   volumedetect: mean_volume -24.1 dB, max_volume -19.6 dB
   ```
   影音軌皆在，音訊非靜音，代表 `meeting_sink.monitor` 的收音鏈路可用。畫面內容是空的 Xvfb 黑畫面，因為 Chromium 沒有連上 Xvfb。

## 失敗與解法

1. **Playwright CDN 下載 Chromium 被拒**：`cdn.playwright.dev` 回 403 `policy_denied`。訊息說下載的 Chromium 不會有安全更新，要改用映像內建的 `/opt/hatch/bin/hatch-chromium-sandbox`。我沒有繞過，也沒有換其他下載源。腳本改成：下載失敗就退回該內建 Chromium，也可用環境變數 `CHROME_BIN` 指定。
2. **PulseAudio 啟動失敗**：log 顯示 `module-native-protocol-unix` 找不到 `libprotocol-native.so`。該檔在 `pulse-16.1+dfsg1/modules/`，原設計的 `LD_LIBRARY_PATH` 沒涵蓋。已把 `$PA_MOD_DIR` 加進 `env.sh` 的 `LD_LIBRARY_PATH`。
3. **apt 清單為空**（`apt-cache policy pulseaudio` 為 none），且無 root 不能 `apt-get update`。腳本改用私有 `Dir::State`／`Dir::Cache` 與只含 Ubuntu 官方庫的 sources.list。相依用 `apt-get -s install` 模擬後，只下載系統缺的套件。
4. **`pkill -f` 誤殺自己的 shell**（測試中）：以後用 `pkill -x`。

## 未解決問題（需要決策）

後備 Chromium 是個沙箱包裝器，它：
- 清掉環境變數，`DISPLAY` 與 `PULSE_*` 都傳不進去。直接啟動時報 `Missing X server or $DISPLAY`。我也試過 Xvfb 開 TCP 並用 `127.0.0.1:99`，結果一樣。
- 檔案系統與網路是隔離的：`file:///tmp/...` 回 `ERR_FILE_NOT_FOUND`，本機 `127.0.0.1` HTTP 服務回 `ERR_CONNECTION_REFUSED`。

所以它做不到設計文件要的「有頭 Chromium 在 Xvfb 內、音訊導向 `meeting_sink`」。要不要硬推這個包裝器是安全邊界問題，我沒有嘗試破解。選項：

- **A**：請環境管理者放行 Playwright Chromium 下載，或提供非沙箱的 Chromium。`vm_setup.sh` 其餘部分不用改。
- **B**：在 Ubuntu apt 庫找可解壓的 Chromium。24.04 的 `chromium-browser` 是 snap 轉接套件，不可行；Firefox 同理。
- **C**：與環境管理者確認 `hatch-chromium-sandbox` 是否有官方的 X／音訊轉接方式。我沒有找到文件。

另外，`vm_setup.sh` 每次重跑都會先重試一次 Playwright 下載（失敗後才退回），多花幾秒但結果不變。
