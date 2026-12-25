# VM 無頭路線（路線 B）完整實作架構設計

> 對應專案：`class-capture`（線上課程／研討會錄製與回看系統）
> 設計角色：架構規劃者（Neon）｜預定實作：Claude CLI Sonnet｜預定審核：Hydrogen QA
> 適用路線：`README.md` 路線 B（VM 無頭瀏覽器，不佔個人電腦、深夜場適用）

---

## 0. 既定環境事實與資源預算

### 0.1 已查證 VM 現況
- **OS**：Ubuntu（無 `sudo` 假設，所有新增套件安裝於使用者空間）
- **已安裝**：`ffmpeg`、`Xvfb`
- **未安裝**：`Chromium`、`PulseAudio`
- **硬體**：4 CPU、約 8 GB RAM、磁碟剩餘 139 GB
- **穩定性特徵**：VM 可能因部署重啟導致所有行程中斷

### 0.2 資源預算（4 CPU / 8 GB RAM / 139 GB Disk）

| 元件 | 預估 CPU | 預估 RAM | 備註 |
|---|---|---|---|
| `Xvfb`（1600×900×24） | < 0.05 核 | 40–60 MB | 虛擬 framebuffer |
| `PulseAudio`（user daemon + null sink） | < 0.05 核 | 20–30 MB | 純軟體音訊匯流排 |
| `Chromium`（1 個會議分頁，WebRTC 軟解） | 1.0–1.8 核 | 0.8–1.5 GB | **在 Xvfb 內以一般有頭模式執行**（非 `--headless`），降低反自動化風險 |
| `ffmpeg`（`x11grab` 15fps + `libx264 veryfast crf 26` + `aac 96k`） | 0.8–1.5 核 | 150–300 MB | 建議加 `-threads 2`，避免搶光 WebRTC CPU |
| `slide_watch.py`（每 3 秒截圖 diff） | < 0.1 核 | 40–60 MB | 零 token |
| Playwright 控制器 + Watchdog | < 0.05 核 | 80–150 MB | 僅事件驅動與 DOM 輪詢 |
| **合計峰值** | **約 2.0–3.5 核** | **約 1.5–2.2 GB** | 8 GB RAM 餘裕充足；若 CPU 吃緊可降 `1280×720@10fps` 或切 `linux-audio` |

- **磁碟估算**：1600×900 15fps（簡報為主低動態畫面）`crf 26` + `aac 96k` 約 150–400 MB/小時；3 小時課程約 0.5–1.2 GB。139 GB 可存 100+ 小時，仍需設低空間保護門檻。

---

## 1. Chromium + PulseAudio 使用者空間安裝方式（無 `sudo`）

所有工具統一安裝在 `$HOME/.local/` 下，不碰 `/usr` 與 `/etc`。

### 1.1 Chromium 安裝（優先方案：Playwright 內建 Chromium）

專案原本就需要瀏覽器自動化（進場、保持登入、waiting room 偵測、聊天室存檔），直接用 Python venv + Playwright 內建 Chromium 最省事且完全不需要 `sudo`。

```bash
# 1. 建立獨立 Python 虛擬環境
mkdir -p "$HOME/.local/opt" "$HOME/.local/bin"
python3 -m venv "$HOME/.local/opt/class-capture-venv"
source "$HOME/.local/opt/class-capture-venv/bin/activate"

# 2. 安裝 Playwright 與既有腳本依賴（slide_watch.py 需 Pillow）
pip install --upgrade pip
pip install playwright pillow

# 3. 下載 Playwright 內建 Chromium（寫入 ~/.cache/ms-playwright/）
playwright install chromium

# 4. 找出 Chromium 執行檔路徑並檢查動態連結庫缺口
CHROME_BIN="$(python3 -c 'from playwright.sync_api import sync_playwright; p=sync_playwright().start(); print(p.chromium.executable_path); p.stop()')"
echo "Chromium binary: $CHROME_BIN"
ldd "$CHROME_BIN" | grep "not found" || echo "所有 .so 相依已滿足"
```

#### 若 `ldd` 顯示缺少 `.so`（無 `sudo` 不能跑 `playwright install-deps`）
利用 Ubuntu 的 `apt-get download`（不需 root，只讀既有 apt cache/lists）＋ `dpkg-deb -x` 解壓到使用者目錄：

```bash
mkdir -p "$HOME/.local/usr-debs/debs" "$HOME/.local/usr-debs/root"
cd "$HOME/.local/usr-debs/debs"

# 依 ldd 實際缺的套件名稱下載（以下為無頭 Ubuntu 常見缺口範例，按需增減）
apt-get download \
  libnss3 libnspr4 libatk1.0-0 libatk-bridge2.0-0 libcups2 \
  libdrm2 libxkbcommon0 libxcomposite1 libxdamage1 libxfixes3 \
  libxrandr2 libgbm1 libasound2 libpango-1.0-0 libcairo2 libatspi2.0-0 \
  2>&1 || true

for deb in *.deb; do
  [ -f "$deb" ] && dpkg-deb -x "$deb" "$HOME/.local/usr-debs/root"
done
```

> **重要限制**：切勿將 `libc6`（glibc）解壓放進 `LD_LIBRARY_PATH`，否則會與系統 loader 衝突。只解壓缺失的非核心 `.so`。

### 1.2 PulseAudio 使用者空間安裝（`apt-get download` + `dpkg-deb -x`）

Ubuntu 套件庫中的 `pulseaudio` 與 `pulseaudio-utils`（含 `pactl`、`parec`）可完整解壓至 `$HOME/.local/pa/root` 執行，不需 `sudo`、不需系統 systemd。

```bash
mkdir -p "$HOME/.local/pa/debs" "$HOME/.local/pa/root" "$HOME/.local/run/pulse"
cd "$HOME/.local/pa/debs"

# 下載 PulseAudio 主程式、工具與常見執行期相依
apt-get download \
  pulseaudio pulseaudio-utils libpulse0 libpulsedsp \
  libspeexdsp1 libtdb1 libltdl7 liborc-0.4-0 \
  libsndfile1 libsoxr0 libwebrtc-audio-processing1 \
  libasyncns0 libflac8 libogg0 libvorbis0a libvorbisenc2 libopus0 \
  2>&1 || true

for deb in *.deb; do
  [ -f "$deb" ] && dpkg-deb -x "$deb" "$HOME/.local/pa/root"
done

# 驗證 pulseaudio / pactl / parec 是否還缺 .so（若有缺，依名稱補 apt-get download）
PA_ROOT="$HOME/.local/pa/root"
export LD_LIBRARY_PATH="$PA_ROOT/usr/lib/x86_64-linux-gnu:$PA_ROOT/usr/lib/x86_64-linux-gnu/pulseaudio:$PA_ROOT/usr/lib/pulseaudio:$HOME/.local/usr-debs/root/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"
ldd "$PA_ROOT/usr/bin/pulseaudio" | grep "not found" || echo "pulseaudio OK"
ldd "$PA_ROOT/usr/bin/pactl" | grep "not found" || echo "pactl OK"
```

#### 建立使用者空間環境檔 `~/.local/pa/env.sh`

```bash
cat <<'EOF' > "$HOME/.local/pa/env.sh"
export PA_ROOT="$HOME/.local/pa/root"
export EXTRA_ROOT="$HOME/.local/usr-debs/root"

# 自動偵測解壓後的 pulse 模組路徑（例如 /usr/lib/pulse-15.99.1/modules）
export PA_MOD_DIR="$(find "$PA_ROOT/usr/lib" -maxdepth 3 -type d -name modules 2>/dev/null | head -n 1)"

export PATH="$PA_ROOT/usr/bin:$HOME/.local/opt/class-capture-venv/bin:$HOME/.local/bin:$PATH"
export LD_LIBRARY_PATH="$PA_ROOT/usr/lib/x86_64-linux-gnu:$PA_ROOT/usr/lib/x86_64-linux-gnu/pulseaudio:$PA_ROOT/usr/lib/pulseaudio:$EXTRA_ROOT/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"

# 獨立 runtime socket，不依賴 /run/user/$UID
export PULSE_RUNTIME_PATH="$HOME/.local/run/pulse"
export PULSE_STATE_PATH="$HOME/.local/run/pulse/state"
export PULSE_SERVER="unix:$PULSE_RUNTIME_PATH/native"
export PULSE_COOKIE="$HOME/.local/run/pulse/cookie"
export PULSE_SINK="meeting_sink"
EOF
```

#### 建立最小化自訂 `~/.local/pa/default.pa`
避免 PulseAudio 讀取 `/etc/pulse/default.pa`（內含 udev/藍牙/ALSA 硬體模組，在無頭 VM 會報錯）：

```text
# ~/.local/pa/default.pa
# 僅載入 Unix socket 協定與虛擬裝置，零硬體依賴
load-module module-native-protocol-unix auth-anonymous=1 socket=/home/<USER>/.local/run/pulse/native
load-module module-null-sink sink_name=meeting_sink sink_properties=device.description=MeetingSink
load-module module-null-sink sink_name=mic_null sink_properties=device.description=MutedMic
set-default-sink meeting_sink
set-default-source mic_null.monitor
```

> 實作時由初始化腳本將 `<USER>` 替換成實際 `$HOME` 絕對路徑（PulseAudio `default.pa` 不展開 `$HOME`）。

#### 必做檢查：確認既裝 `ffmpeg` 是否支援 `pulse` 輸入

```bash
source "$HOME/.local/pa/env.sh"
ffmpeg -hide_banner -devices 2>/dev/null | grep -i pulse
```

- **若有輸出 `D pulse`**：直接沿用 `scripts/record.sh linux`（走 `-f pulse -i meeting_sink.monitor`）。
- **若無輸出（系統 `ffmpeg` 編譯時未啟用 `--enable-libpulse`）**：改用 `parec` 管線輸入給 `ffmpeg`（不需重編 ffmpeg）：
  ```bash
  parec --format=s16le --rate=48000 --channels=2 -d meeting_sink.monitor \
    | ffmpeg -y -f x11grab -framerate 15 -video_size 1600x900 -i :99 \
             -f s16le -ar 48000 -ac 2 -i pipe:0 \
             -c:v libx264 -preset veryfast -crf 26 -pix_fmt yuv420p -threads 2 \
             -c:a aac -b:a 96k ...
  ```

---

## 2. Xvfb + PulseAudio Null Sink + ffmpeg 錄製啟動順序與指令

### 2.1 嚴格依賴鏈（Startup Order）

```
[1] 載入 env.sh & 清理殘留鎖檔
        │
        ▼
[2] PulseAudio daemon（載入 meeting_sink + mic_null）
        │  ── Gate: pactl info && pactl list short sinks | grep meeting_sink
        ▼
[3] Xvfb :99（1600x900x24）
        │  ── Gate: /tmp/.X11-unix/X99 存在且單幀 x11grab 成功
        ▼
[4] Chromium（Playwright persistent context，綁 DISPLAY=:99 與 PULSE_SERVER）
        │  ── Gate: 進入會議室（或確認 waiting room 狀態）
        ▼
[5] 並行啟動：record.sh linux（5 分鐘分段）＋ slide_watch.py（每 3 秒 diff）
        │  ── Gate: pactl list sink-inputs 有 Chromium 音訊流 + 首段檔案持續成長
```

### 2.2 各階段具體指令

```bash
# === Step 1: 載入環境與清殘留鎖 ===
source "$HOME/.local/pa/env.sh"
mkdir -p "$PULSE_RUNTIME_PATH" "$RUN_DIR/logs"

# 僅在無對應活行程時清 Xvfb 殘留鎖
if [ -f /tmp/.X99-lock ]; then
  OLD_PID=$(cat /tmp/.X99-lock 2>/dev/null | tr -d ' ')
  [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null || rm -f /tmp/.X99-lock /tmp/.X11-unix/X99
fi

# === Step 2: 啟動 PulseAudio（前景/背景 daemon，不自動閒置退出）===
pulseaudio \
  --daemonize=yes \
  --exit-idle-time=-1 \
  --disallow-exit \
  --disallow-module-loading=no \
  -n -F "$HOME/.local/pa/default.pa" \
  --dl-search-path="$PA_MOD_DIR" \
  --log-target="file:$RUN_DIR/logs/pulseaudio.log"

# Gate 2
for _ in $(seq 1 10); do
  pactl list short sinks 2>/dev/null | grep -q meeting_sink && break
  sleep 0.5
done
pactl list short sinks | grep -q meeting_sink || { echo "PulseAudio 啟動失敗" >&2; exit 1; }

# === Step 3: 啟動 Xvfb ===
export DISPLAY=":99"
Xvfb :99 -screen 0 1600x900x24 -ac -nolisten tcp +extension RANDR \
  >"$RUN_DIR/logs/xvfb.log" 2>&1 &
XVFB_PID=$!

# Gate 3（用既裝 ffmpeg 抓 1 幀驗證 X11 可讀，不額外依賴 xdpyinfo）
for _ in $(seq 1 10); do
  ffmpeg -loglevel error -f x11grab -video_size 1600x900 -i :99 -frames:v 1 -f null - 2>/dev/null && break
  sleep 0.5
done

# === Step 4: 啟動會議控制器（Playwright 帶起 Chromium）===
# 由 vm_join.py 內部以 launch_persistent_context 啟動，繼承 DISPLAY=:99 與 PULSE_SERVER
python3 scripts/vm_join.py --session "$RUN_DIR/session.json" \
  >"$RUN_DIR/logs/join.log" 2>&1 &
JOIN_PID=$!

# === Step 5: 啟動錄製與簡報截圖監看（等 join 狀態進入 recording 後觸發）===
DISPLAY_NUM=:99 \
PULSE_SOURCE="meeting_sink.monitor" \
VIDEO_SIZE="1600x900" \
SEGMENT_SEC=300 \
  scripts/record.sh linux "$RUN_DIR" "$DURATION_SEC" \
  >"$RUN_DIR/logs/record.log" 2>&1 &
REC_PID=$!

python3 scripts/slide_watch.py \
  --out "$RUN_DIR" \
  --capture-cmd "ffmpeg -y -loglevel error -f x11grab -video_size 1600x900 -i :99 -frames:v 1 {out}" \
  --interval 3 \
  --duration "$DURATION_SEC" \
  >"$RUN_DIR/logs/slide_watch.log" 2>&1 &
SLIDE_PID=$!
```

### 2.3 開課前 10 秒音畫自檢指令（必跑）
1. 確認 Chromium 音訊有掛到 `meeting_sink`：`pactl list short sink-inputs` 應有項目。
2. 錄 10 秒測試檔後檢查是否全靜音：
   ```bash
   ffmpeg -hide_banner -i "$RUN_DIR/test_10s.mp4" -af volumedetect -f null - 2>&1 \
     | grep -E "mean_volume|max_volume"
   ```
   若 `max_volume` 為 `-91.0 dB` 或無音軌，代表會議尚未出聲或瀏覽器音訊未導向 `meeting_sink`。

### 2.4 正常下課關閉順序（反序收尾，防資料遺失）
1. **先存聊天室／Q&A**（透過 Playwright 擷取 DOM 寫入 `$RUN_DIR/chat.txt`，符合原則 4「先存再驗證」）。
2. 送 `SIGINT` 給 `ffmpeg` / `record.sh`，等待最多 10 秒讓最後一個 5 分鐘分段正常收尾寫入封裝檔尾。
3. 送 `SIGTERM` 給 `slide_watch.py`。
4. **正常關閉 Chromium**（透過 Playwright `context.close()`，確保 cookies / IndexedDB 寫回磁碟；嚴禁先 `kill -9`）。
5. 停止 `Xvfb`（`kill $XVFB_PID`）與 `pulseaudio --kill`。

---

## 3. Google Meet 與 Zoom 網頁版進場流程、登入保持與 Waiting Room 處理

### 3.1 登入保持（Persistent Profile 設計）

- **Profile 路徑**：`$HOME/.local/share/class-capture/profiles/<account_slug>/`（權限 `chmod 700`，嚴禁進 git）。
- **Chromium 關鍵啟動參數**（由 Playwright `launch_persistent_context` 傳入，`headless=False` 跑在 Xvfb 內）：
  - `--no-sandbox`、`--disable-dev-shm-usage`、`--disable-gpu`
  - `--password-store=basic`（**關鍵**：無頭 VM 沒有 GNOME Keyring，不加此項重啟後可能讀不到已存 cookies）
  - `--autoplay-policy=no-user-gesture-required`（避免會議聲音被靜音阻擋）
  - `--use-fake-device-for-media-stream`、`--use-fake-ui-for-media-stream`（自動通過麥克風/鏡頭權限彈窗，進場前再由 UI 關閉）
  - `--window-size=1600,900`、`--window-position=0,0`
  - `--disable-blink-features=AutomationControlled`
- **首次登入方式（一次性人工輔助，絕不自動破解 2FA/CAPTCHA）**：
  1. 在 VM 上用上述 persistent profile 啟動 Chromium 並加 `--remote-debugging-port=9222`。
  2. 使用者本機建立 SSH port forwarding（`ssh -L 9222:127.0.0.1:9222 <vm>`），於本機 Chrome 開啟 `chrome://inspect` 連入遠端分頁（或透過 DevTools Screencast / 臨時 VNC），由使用者親自完成一次 Google / Zoom 登入與 2FA，勾選「記住此裝置」。
  3. 正常關閉 Chromium，完成持久化。
- **開課前 30 分鐘登入預檢**：
  - Google：開 `https://accounts.google.com`，若被導向 `ServiceLogin` / `signin` → 發出 `AUTH_REQUIRED` 通知總控 agent喊使用者補登入。
  - Zoom：開 `https://zoom.us/profile`，若被導向 `/signin` → 發出 `AUTH_REQUIRED`。

### 3.2 Google Meet 網頁版進場流程

1. 開啟會議網址 `https://meet.google.com/xxx-yyyy-zzz`。
2. **Pre-join Lobby 預檢**：
   - 等待進場按鈕出現（`Join now` / `立即加入` / `Ask to join` / `要求加入`）。
   - 關閉麥克風與鏡頭：檢查對應按鈕屬性（`[data-is-muted="false"]` 或 `aria-label` 含 `Turn off microphone` / `關閉麥克風`、`Turn off camera` / `關閉攝影機`），未關閉則點擊（或送 `Control+d` / `Control+e` 後再驗證狀態）。
   - 若未登入而出現姓名輸入欄，依場次設定填入 `display_name`。
3. 點擊進場按鈕。
4. **進場後狀態判斷**：
   - 偵測到掛斷鈕（`aria-label` 含 `Leave call` / `退出通話`）→ 進入 `RECORDING`。
   - 偵測到 `Asking to be let in` / `正在要求加入` → 進入 `WAITING_ROOM`。
   - 偵測到 `You can't join` / `removed` / `ended` → 進入 `FAILED` 或 `ENDED`。
5. **畫面整理**：若有「Got it / 知道了」提示就關閉；若偵測到簡報共用區塊（presentation），優先釘選或切 Spotlight，避免講者頭像佔版面。

### 3.3 Zoom 網頁版進場流程

1. **繞過桌面 App 喚起**：
   - 將一般邀請連結 `https://zoom.us/j/<ID>?pwd=<PWD>` 轉換為網頁版直連：
     `https://app.zoom.us/wc/<ID>/join?pwd=<PWD>`（若主網域為自訂子域 `<org>.zoom.us`，保留子域改路徑為 `/wc/<ID>/join`）。
   - 若頁面仍跳出「Launch Meeting」，點取消後尋找並點擊 `Join from Your Browser` / `從瀏覽器加入`。
2. **Pre-join 填寫**：
   - 填入 `display_name`（若有姓名欄）與 `passcode`（若有密碼欄）。
   - 關閉預設開啟的鏡頭與麥克風，點擊 `Join`。
3. **關鍵步驟 — 連接電腦音訊**：
   - Zoom 網頁版進場後常不會自動啟用播放音訊，必須偵測並點擊 `Join Audio by Computer` / `使用電腦音訊加入`（可同步點 `Audio` 控制鈕確認已連線），再確認麥克風處於靜音。
   - **若 30 秒內找不到音訊連線成功狀態，視為異常並重試／告警**（否則整堂課會錄到無聲檔）。
4. **進場後狀態判斷**：
   - 底部控制列出現 `Leave` / `離開` → 進入 `RECORDING`。
   - 出現 `Please wait, the meeting host will let you in soon` / `請稍候，會議主持人很快就會讓您加入` → 進入 `WAITING_ROOM`。
   - 出現 `has been ended by host` / `removed` → 進入 `ENDED` 或 `FAILED`。

### 3.4 Waiting Room 處理策略

| 等待時間 | 動作 | 是否喚醒總控 agent |
|---|---|---|
| 0 – 3 分鐘 | 每 10 秒輪詢 DOM，靜默等待主持人放行 | 否（零 token） |
| 滿 3 分鐘 | 擷取當前畫面存入 `runs/<id>/debug_waiting.png`，送出 `WAITING_ROOM_TIMEOUT` 事件（註明場次、帳號、已等時間） | **是（1 次）**，總控 agent 視情況喊使用者聯繫主辦方或本人進場 |
| 3 – 30 分鐘 | 持續每 10 秒輪詢；每 10 分鐘最多提醒 1 次（冷卻去重） | 依冷卻規則 |
| 一旦放行 | 立即轉入 `RECORDING`、啟動 `record.sh` + `slide_watch.py`、發一則 `JOINED_FROM_WAITING_ROOM` 狀態更新 | 僅狀態回報 |
| 超過 30 分鐘或已過下課時間 | 停止等待並記錄 `WAITING_ROOM_EXPIRED`，通知總控 agent | **是** |

---

## 4. VM 重啟後 Watchdog 自動重進場續錄設計

### 4.1 狀態持久化（Single Source of Truth）

所有狀態放在持久化工作區／`$HOME`，不放 `/tmp`：

- `~/.local/state/class-capture/active_session.json`：指向當前進行中場次的 `session.json` 路徑（無場次時為空或移除）。
- `runs/<run_id>/session.json`：
  ```json
  {
    "run_id": "2027-01-18-claude-workshop",
    "run_dir": "/home/<user>/workspace/class-capture/runs/2027-01-18-claude-workshop",
    "platform": "meet",
    "meeting_url": "https://meet.google.com/xxx-yyyy-zzz",
    "passcode": "",
    "display_name": "Shuo-Tao",
    "profile_dir": "/home/<user>/.local/share/class-capture/profiles/google-main",
    "mode": "linux",
    "scheduled_start": 1800259200,
    "scheduled_end": 1800270000,
    "origin_ts": 1800259212,
    "epoch": 1,
    "status": "recording"
  }
  ```
- `runs/<run_id>/events.jsonl`：append-only 生命週期紀錄（重啟、進場、斷線、告警、下課）。
- `runs/<run_id>/heartbeat.json`：由 `vm_join.py` 每 15 秒原子覆寫（寫 `.tmp` 再 `mv`），包含 `ts`、`state`、`pid`。

### 4.2 無 `sudo` 的開機自動拉起機制

在無 `sudo` 且無法 `loginctl enable-linger` 的 VM 上，最可靠的是 **User Crontab 雙保險 + `flock` 單實例鎖**：

```cron
@reboot /home/<user>/workspace/class-capture/scripts/vm_watchdog.sh --boot >> /home/<user>/.local/state/class-capture/watchdog.log 2>&1
* * * * * /home/<user>/workspace/class-capture/scripts/vm_watchdog.sh --tick >> /home/<user>/.local/state/class-capture/watchdog.log 2>&1
```

- 為什麼要同時配 `@reboot` 和 `* * * * *`？
  - 一般 VM 重啟：`@reboot` 立即拉起，幾秒內開始復原。
  - 容器式 VM 若重啟不觸發 `@reboot`：`* * * * *` 最多 60 秒內自動拉起。
- `vm_watchdog.sh` 入口第一行用 `exec 9>"$HOME/.local/state/class-capture/watchdog.lock"; flock -n 9 || exit 0`，確保任何時候最多只有一個 watchdog 在做事，幾乎零資源消耗。

### 4.3 Watchdog 復原決策流程

```
vm_watchdog.sh (--boot / --tick)
  │
  ├─ 無 active_session.json ──▶ 立即退出（零開銷）
  ├─ now > scheduled_end + 300s ──▶ 觸發正常收尾（存聊天室 → 停錄 → 清 active_session → 通知總控 agent打包）
  ├─ now < scheduled_start - 1800s ──▶ 尚未到準備時間，退出
  │
  └─ 課堂期間：逐層檢查（PulseAudio → Xvfb → Chromium/heartbeat → ffmpeg → slide_watch）
       │
       ├─ 全部健康 ──▶ 執行 L2 產出物檢查（靜音/停寫/磁碟）──▶ 退出
       │
       ├─ 僅 ffmpeg 或 slide_watch 死亡（瀏覽器仍在會議中）
       │    └──▶ epoch += 1，僅重啟掛掉的錄製/截圖行程（不踢瀏覽器）
       │
       └─ PulseAudio / Xvfb / Chromium 死亡（例如 VM 部署重啟後）
            ├──▶ 1. epoch += 1，寫入 events.jsonl（vm_restart_recovery）
            ├──▶ 2. 清理殘留鎖檔：
            │       - /tmp/.X99-lock、/tmp/.X11-unix/X99
            │       - "$profile_dir"/SingletonLock / SingletonSocket / SingletonCookie
            │       （⚠️ 極關鍵：VM 突斷後 Chromium profile 會殘留 SingletonLock 導致無法啟動）
            ├──▶ 3. 依第 2 節順序重建 PulseAudio → Xvfb → Chromium 重進原 meeting_url
            ├──▶ 4. 以新 epoch 啟動續錄與 slide_watch.py（續接編號與時間軸）
            └──▶ 5. 發送 RECOVERED 狀態事件給總控 agent
```

- **防無限重啟風暴**：若 10 分鐘內連續重啟超過 3 次，停止自動重試，發出 `RECOVERY_LOOP_ABORT` 緊急告警給總控 agent。

### 4.4 與既有腳本銜接的必改重點（給實作者 Claude CLI Sonnet）

檢視現有 `scripts/record.sh`、`scripts/slide_watch.py`、`scripts/package_review.py` 後，**續錄場景有 4 個必須補齊的接口**（本文件只定規格，實作階段由 Claude CLI 修改、Hydrogen QA 審核）：

1. **分段檔名不覆蓋（`record.sh`）**：
   - 現況：`record.sh` 固定寫 `segments/av_%03d.mp4` 且帶 `-y`，重啟後會從 `av_000.mp4` **直接覆蓋**先前錄的段！
   - 規格：新增環境變數 `EPOCH`（預設 `01`，由 watchdog 遞增為 `02`、`03`…），檔名改為 `segments/av_e${EPOCH}_%03d.mp4`（`linux-audio` 為 `audio_e${EPOCH}_%03d.m4a`）。此命名維持字典序遞增，與 `package_review.py` 的 `sorted(glob.glob("segments/av_*.mp4"))` **直接相容**。
2. **斷電不毀整段（`record.sh` + `package_review.py`）**：
   - 現況：標準 MP4 在正常結束時才寫 `moov` atom，VM 突然重啟會讓正在寫的 5 分鐘分段整段無法開啟，並導致 `package_review.py` 的 `ffmpeg concat` 整體報錯。
   - 規格：
     - `record.sh` 對 MP4 分段加上 `-segment_format_options movflags=+frag_keyframe+empty_moov`（fragmented MP4，突然中斷最多損失最後幾秒而非整整 5 分鐘）。
     - `package_review.py` 在 `concat()` 前對每個分段跑 `ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 <seg>`，自動剔除 0 秒或損毀分段，並於 `review.md` 頂部註記「跳過損毀分段：...」。
3. **`record.json` 不被覆蓋（`record.sh`）**：
   - 現況：第 32 行 `echo ... > "$OUT/record.json"` 每次執行會清空覆寫。
   - 規格：改為 append 到 `record_runs.jsonl`（若 `record.json` 不存在時才建立首次紀錄）。
4. **`slide_watch.py` 續錄時間軸與頁碼續接**：
   - 現況：每次重啟 `count=0`、`start=time.time()`，重啟後會覆蓋 `slide_001_t00000s.png` 且 `t_sec` 重新從 0 起算。
   - 規格：新增 `--origin-ts <unix_epoch>`（預設當前時間）與 `--start-count <N>`（或自動掃描既有 `slides.jsonl` 最後一筆 `n` 續接），使重啟後的 `t_sec = now - origin_ts` 與頁碼 `n` 連續不衝突。

---

## 5. 失敗偵測與通知總控 agent機制（零 Token 原則）

### 5.1 設計原則
- **偵測 100% 本機確定性腳本**（Shell / Python / `ffprobe` / `ffmpeg volumedetect` / DOM selector），**零 LLM 呼叫、agent 不輪詢**。
- **事件驅動喚醒**：只在「需要人工決策」或「自動復原失敗」時通知總控 agent。
- **冷卻去重**：相同錯誤碼在冷卻期內（預設 10 分鐘）不重複通知；附帶精簡上下文（錯誤碼、最近 10 行 log、1 張截圖路徑），讓總控 agent一次看懂，不反覆讀檔耗 token。

### 5.2 分級偵測矩陣

| 層級 | 偵測項目 | 偵測方式（零 token） | 門檻與處置 |
|---|---|---|---|
| **L1 行程** | PulseAudio / Xvfb / Chromium / ffmpeg / slide_watch 存活 | `kill -0` + `pactl info` + `heartbeat.json` 時間差 | 死亡立即自動復原；10 分鐘內復原 > 3 次 → **緊急通知總控 agent** |
| **L1 資源** | 磁碟剩餘空間 | `df -BG "$RUN_DIR"` | < 5 GB 告警；< 2 GB 自動降級 `linux-audio` 模式 |
| **L1 資源** | 可用記憶體 | `/proc/meminfo` (`MemAvailable`) | < 500 MB 告警 |
| **L2 產出** | 錄製停寫／卡死 | `segments/` 最新檔 `mtime` 距今 > `SEGMENT_SEC + 90s`，或連續 2 段 < 100 KB | 重啟 `record.sh`；若連 2 次無效 → **通知總控 agent** |
| **L2 聲音** | **全靜音偵測（抓 Zoom 沒連音訊／路由錯誤）** | 每產出一個新 5 分鐘分段，對上一完整段跑 `ffmpeg -i <seg> -af volumedetect -f null -` | 連續 2 段 `max_volume < -60 dB` → **通知總控 agent**（`AUDIO_SILENT`） |
| **L2 畫面** | 黑畫面／渲染凍結 | `slide_watch.py` 計算截圖像素標準差 | 連續 2 分鐘近似純黑（stddev < 2）→ 重啟瀏覽器，失敗則 **通知總控 agent** |
| **L3 會議** | 登入失效／2FA／CAPTCHA | Playwright 偵測登入頁 URL 或驗證頁 DOM | 無法自動解 → **立刻通知總控 agent喊使用者**（`AUTH_REQUIRED`） |
| **L3 會議** | Waiting Room 卡住 | DOM 狀態持續 `WAITING_ROOM` | 滿 3 分鐘 **通知總控 agent**，之後每 10 分鐘最多提醒 1 次 |
| **L3 會議** | 被踢出／斷線 | DOM 出現 removed / disconnected | 指數退避（10s / 30s / 60s）重進最多 3 次；失敗 → **通知總控 agent** |
| **L3 會議** | 會議結束 | DOM 出現 call ended / ended by host | 自動先存 `chat.txt` → 停錄 → **通知總控 agent收尾打包**（`MEETING_ENDED`） |

### 5.3 統一通知介面（`scripts/notify_datou.sh`）

所有告警與狀態事件先寫入 `$RUN_DIR/alerts.jsonl`（本機留痕），再交由 `notify_datou.sh` 依環境設定派發，避免把架構綁死在單一通訊通道：

```bash
# 呼叫規格
scripts/notify_datou.sh <severity: INFO|WARN|ERROR> <code: e.g. AUDIO_SILENT> "<摘要>" [附帶截圖路徑]
```

- **去重檔**：`$HOME/.local/state/class-capture/cooldown_<run_id>_<code>.ts`，距離上次發送 < 600 秒則只寫 `alerts.jsonl` 不外推（`ERROR` 級別可設較短如 300 秒）。
- **可插拔派發後端**（透過環境變數 `NOTIFY_MODE` 切換）：
  1. `webhook`（推薦）：`curl -fsS -X POST "$NOTIFY_WEBHOOK_URL"` 送 JSON 到使用者或 agent 的既有通知通道（如聊天室 Bot Webhook），直接喚醒對應流程。
  2. `command`：呼叫自訂本機喚醒指令（`NOTIFY_CMD`），把 JSON 透過 stdin 傳入。
  3. `file`（無外網／測試模式）：僅寫入 `alerts.jsonl` 與 `$HOME/.local/state/class-capture/pending_alerts.jsonl`。

---

## 6. 風險與備案

| 風險項目 | 可能性 | 影響 | 事前緩解 | 臨場備案 |
|---|---|---|---|---|
| **1. Meet / Zoom 觸發 2FA、CAPTCHA 或反自動化擋進場** | 中–高 | 高（進不去） | Xvfb 內以一般有頭模式跑 Chromium（非 `--headless`）+ persistent profile + 開課前 30 分鐘登入預檢 | 立即切 **路線 A（Mac 本機）**；若使用者不在電腦前，最後退 **路線 C（雲端瀏覽器 agent 截簡報+聊天室）** |
| **2. 無 `sudo` 解壓 PulseAudio / Chromium 缺深層 `.so` 或 `ffmpeg` 無 `pulse` 輸入** | 中 | 高（無聲或開不了） | 建置期用 `ldd` 逐一補齊 `.deb`；`ffmpeg` 無 `pulse` 時自動切 `parec \| ffmpeg` 管線 | 改用使用者空間 `micromamba` 安裝工具鏈，或申請系統層裝 `pulseaudio`；短期先走 **路線 A（Mac + BlackHole）** |
| **3. VM 部署重啟掉資料，或重啟後 cron 未自動啟動** | 中 | 中（掉 1–3 分鐘或整段中斷） | 5 分鐘分段 + fragmented MP4 防毀檔 + `@reboot` 與 `* * * * *` 雙 cron + 清 `SingletonLock` | 若 VM 屬於無持久化 cron 的短命容器，由外部既有機制每 5 分鐘巡檢拉起；重要不可漏場次採 **路線 A** 或雙機備援 |
| **4. 4 CPU / 8 GB RAM 在高動態畫面下過載導致爆音掉幀** | 中 | 中（音質差） | `ffmpeg` 限 `-threads 2`、`15fps`、`veryfast`；降級順序：`1600×900@15fps` → `1280×720@10fps` | 自動降級為 **`record.sh linux-audio` + `slide_watch.py`**（省 70% 以上 CPU，符合原則 2） |
| **5. Zoom 主辦方停用「瀏覽器加入」或強制 E2EE 桌面端** | 中 | 高（網頁版無法進） | 開課前 30 分鐘先測 `app.zoom.us/wc/<ID>/join` 是否可進 lobby | 直接切 **路線 A（Mac 本機 Zoom App）** |
| **6. Waiting Room 長時間不放行或主辦方點名互動** | 中 | 中 | 帳號顯示使用者本名；卡 3 分鐘即喚醒總控 agent通知使用者 | 使用者以手機／筆電接手進場 |
| **7. Profile 內含明文 Cookies（`--password-store=basic`）安全風險** | 低 | 高（帳號外洩） | profile 目錄嚴格 `chmod 700`、加入 `.gitignore`、絕不打包進 `runs/` 或外傳 | 定期檢查登入裝置清單，不再使用時清除 profile 目錄 |

---

## 7. 交付給實作與 QA 的最小工作清單

供下一階段 **Claude CLI Sonnet 實作** 與 **Hydrogen QA 審核** 逐項對照：

1. `scripts/vm_setup_userspace.sh`：使用者空間安裝 Playwright Chromium + `dpkg-deb -x` PulseAudio + 產生 `~/.local/pa/env.sh` 與 `default.pa` + `ldd` 與 `ffmpeg -devices` 自檢。
2. `scripts/vm_join.py`：Playwright persistent context 控制器（Meet / Zoom 網頁版進場、關麥關鏡、Zoom 自動按 Join Audio、waiting room 輪詢、下課前存 `chat.txt`、每 15 秒寫 `heartbeat.json`）。
3. `scripts/vm_watchdog.sh`：`flock` 單實例狀態機（含清 `SingletonLock`、依序重建 PulseAudio/Xvfb/Chromium/錄製/截圖、L1/L2 靜音與停寫偵測、重啟次數上限保護）。
4. `scripts/notify_datou.sh`：寫 `alerts.jsonl` + 冷卻去重 + 可插拔派發（`webhook` / `command` / `file`）。
5. 既有腳本續錄相容性補強（依第 4.4 節）：
   - `scripts/record.sh`：`EPOCH` 分段命名、`+frag_keyframe+empty_moov`、`record_runs.jsonl`、`parec` 備援模式、`-threads 2`。
   - `scripts/slide_watch.py`：`--origin-ts` 與 `--start-count` 續接參數。
   - `scripts/package_review.py`：合併前 `ffprobe` 濾除損毀分段並於 `review.md` 註明。
6. **端對端驗收測試**（用一場 10 分鐘測試 Meet 驗證）：
   - 正常進場 → 有畫有聲（`volumedetect` 非靜音）→ 模擬強制 `kill -9` 全部行程（模擬 VM 重啟）→ 確認 watchdog 60 秒內自動清鎖重進場續錄、不覆蓋舊段 → 正常下課存 `chat.txt` → `package_review.py` 產出完整 `audio.m4a` / `video.mp4` / `review.md`。
