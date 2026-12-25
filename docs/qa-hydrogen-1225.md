# QA/QC 審查報告（2026-12-25）

審查對象（唯讀審查，未修改任何腳本）：
- `scripts/record.sh`
- `scripts/slide_watch.py`
- `scripts/package_review.py`
- `README.md`

---

## 一、問題清單

| 嚴重度 | 檔案:行 | 問題 | 建議修法 |
|---|---|---|---|
| **Critical** | `scripts/record.sh:22,38-66` | **錯誤碼被吞掉，失敗時仍回傳 0**：腳本只有 `set -u`，沒有 `set -e` 或檢查 `ffmpeg` 退出碼。若 `ffmpeg` 因裝置不存在、PulseAudio 未啟動、權限不足或磁碟滿而失敗，腳本仍會寫入 `finished` 到 `record.json`、執行 `ls` 並以 exit code `0` 結束，導致 agent 誤判錄製成功。 | 加上 `set -eo pipefail`（或捕捉 `ffmpeg` 回傳碼 `rc=$?`），`rc != 0` 時寫入錯誤狀態到 `record.json` 並以非 0 退出，讓背景任務失敗能正確喚醒 agent。 |
| **Critical** | `scripts/record.sh:44,49,57,62` & `scripts/slide_watch.py:85,87,109` | **同資料夾重啟會覆蓋既有檔案（命名衝突）**：`README.md:41` 提到 VM 重啟後可重進場續錄，但若在同一個 `run_dir` 重跑：<br>1. `record.sh` 使用 `-y` 且檔名固定從 `av_000.mp4` / `audio_000.m4a` 開始，會直接覆蓋先前分段與 `record.json`。<br>2. `slide_watch.py` 的 `count` 從 `0` 重算、`start` 重設為 `0`，`slide_001_t00000s.png` 會覆蓋舊圖，且 `slides.jsonl` 以 `"a"` 附加導致 `n` 與 `t_sec` 重複、時間軸錯亂。 | 1. `record.sh` 啟動前檢查 `segments/` 既有最大編號或改用 timestamp/session 前綴（如 `av_<ts>_%03d.mp4`），並將 `package_review.py` 的 glob 改為支援多 session 排序。<br>2. `slide_watch.py` 啟動時若 `slides.jsonl` 已存在，應讀取最後一筆的 `n` 與時間基準（或改寫新 session 檔），避免 `count` 與 `t_sec` 歸零覆蓋。 |
| **Critical** | `scripts/package_review.py:25-29` | **重編碼 fallback 為未完成之 placeholder 程式碼**：`concat()` 在 `r.returncode != 0` 時註解寫著「copy 合併失敗就重編碼」，但實際上只放了 `"/dev/null"]  # placeholder, replaced below` 後就直接 `raise RuntimeError`，沒有任何重編碼邏輯。 | 實作真正的重編碼 fallback（例如 `-c:v libx264 -c:a aac` 或 `-c:a aac`），或移除 dead code 並提供明確的錯誤訊息與壞段偵測。 |
| **High** | `scripts/record.sh:32,65` & `README.md:65` | **`record.json` 格式非合法 JSON，且 `date -Iseconds` 在 macOS 有相容性風險**：第 32 行 `>` 寫入第一行 JSON，第 65 行 `>>` 附加第二行 JSON，變成兩行 JSONL 而非單一 JSON 物件（與 `.json` 副檔名不符，`json.load` 會報 `Extra data`）。此外 `date -Iseconds` 為 GNU date 語法，部分 BSD/macOS 環境不支援。 | 改用 Python 或可攜格式 `date -u +"%Y-%m-%dT%H:%M:%SZ"`，並在結束時更新同一個 JSON 物件（或明確改名為 `record.jsonl`）。 |
| **High** | `scripts/record.sh:39-64` & `scripts/package_review.py:44-50` | **中斷或磁碟滿時，MP4/M4A 最後分段可能損毀且導致合併全失敗**：`record.sh` 直接寫標準 `.mp4` / `.m4a` 而未加 `-movflags +frag_keyframe+empty_moov`（或改用 `.ts`/`.mkv`）。若遇斷電、VM 強制重啟、`SIGKILL` 或磁碟滿，最後一個分段會缺少 `moov` atom 而無法播放；`package_review.py` 合併時只要有一段損毀就會整批失敗。 | 錄影改用分段友善格式（如 `.mkv` / `.ts` 或 fragmented MP4）；`package_review.py` 合併前應逐段用 `ffprobe` 驗證，跳過 0-byte 或損毀分段並於 `review.md` 標註缺段警告。 |
| **High** | `scripts/record.sh:32` & `scripts/slide_watch.py:81,113` & `scripts/package_review.py:70-76` | **跨腳本時間軸未真正對齊**：`README.md:54` 要求兩支腳本共用起始時間，但實作上 `record.sh` 與 `slide_watch.py` 各自獨立計時（`record.sh` 含 `ffmpeg` 裝置初始化延遲；`slide_watch.py` 用 `time.time() - start`），且 `package_review.py` 完全未讀取 `record.json` 或 `slides.jsonl` 的 `wall` 時間來校準偏移。若兩者啟動差數秒，或錄影曾中斷重啟，截圖 `t_sec` 與音檔/逐字稿時間軸會產生永久偏移。 | 在 `record.json` 與 `slides.jsonl` 統一紀錄精確 UTC wall-clock 時間，由 `package_review.py` 計算 `slide_start - record_start` 偏移量校正 `t_sec`；`slide_watch.py` 內部計算經過時間應改用 `time.monotonic()` 避免 NTP 跳時。 |
| **High** | `scripts/package_review.py:75-76` | **第一張簡報之前的逐字稿會被靜默丟棄**：`spoken` 過濾條件為 `t["start"] >= s["t_sec"]`。若 `slide_001` 的 `t_sec > 0`（例如 `slide_watch.py` 晚於錄音啟動，或開場畫面延遲出現），所有早於 `slides[0]["t_sec"]` 的逐字稿都不會出現在 `review.md` 中。 | 在 `slides` 迴圈前先檢查是否有 `t["start"] < slides[0]["t_sec"]` 的逐字稿，若有則輸出為「## 開場／簡報前」區塊。 |
| **High** | `scripts/record.sh:39-64` | **省 token 原則破口：`ffmpeg` 預設輸出大量進度條到 stderr**：未加 `-nostats -loglevel warning`，`ffmpeg` 每 0.5 秒會印出一次狀態列，一堂 2–3 小時課程會累積上萬筆輸出。若背景任務失敗或 agent 檢查 log，大量冗餘統計資訊會灌爆 context、浪費 token。 | 在所有 `ffmpeg` 錄製與合併指令加上 `-nostats -loglevel warning`（或 `-loglevel error`）。 |
| **Medium** | `scripts/record.sh:34-65` | **無 `trap` 處理訊號，收到 `SIGTERM`/`SIGINT` 時 `record.json` 缺少結束紀錄**：若外部以 `kill` 停止 `record.sh`，bash 可能在 `ffmpeg` 結束後直接終止而未執行第 65 行寫入 `finished`。 | 加上 `trap`（如 `EXIT` / `INT` / `TERM`）確保收尾寫入 `finished` 狀態，並將訊號轉發給 `ffmpeg` 子行程。 |
| **Medium** | `scripts/record.sh` & `scripts/package_review.py` | **缺少磁碟空間預檢與寫入失敗清理**：長時間錄影（尤其 `mac` / `linux` 含影像）與 `package_review.py` 合併輸出（會暫時佔用雙倍空間）均未檢查 `df` 剩餘空間。若合併中途磁碟滿，`package_review.py` 會留下殘缺的 `video.mp4` / `audio.m4a`，而第 64–67 行僅檢查 `os.path.exists` 仍會將殘檔連結進 `review.md`。 | 開錄與打包前檢查可用空間（例如錄影前預警低於門檻）；`package_review.py` 應先輸出到暫存檔，確認 `ffmpeg` 成功後再 `os.replace` 為正式檔名。 |
| **Medium** | `scripts/slide_watch.py:98-125` | **離線單張圖不存檔、起始全黑畫面會被存成第 1 頁、持續動畫永遠不存檔**：<br>1. `frames-dir` 若只有 1 張圖，因需連續兩張穩定才存，結果會存 0 頁。<br>2. 開場若畫面全黑（Xvfb 剛啟動/螢幕鎖定），連續兩張全黑會通過 `stable_thresh` 而存下全黑的 `slide_001`。<br>3. 若畫面持續播放影片或連續捲動（`diff > stable_thresh`），`pending` 會不斷被覆蓋、直到影片結束才存檔，且 `t_sec` 會誤記為影片「開始」時刻。 | 1. 迴圈結束（`duration` 到或 `frames-dir` 讀完）時，若仍有 `pending` 應視情況 flush 最後一張。<br>2. 增加全黑/純色畫面偵測（例如像素標準差或最大亮度過低時跳過或發警告）。<br>3. 為 `pending` 加上最長等待上限（max wait），超過上限強制存檔避免卡死。 |
| **Medium** | `scripts/slide_watch.py:75-78,35` | **`--crop` 參數缺乏驗證，可能引發 `ZeroDivisionError` 或 `ValueError`**：未檢查格式是否為 4 個浮點數、`0 <= x,y,w,h <= 1`、`w > 0, h > 0`。若裁切後寬或高為 0，`diff_ratio` 第 35 行 `changed / len(pa)` 會除以零崩潰。 | 解析 `--crop` 時驗證長度為 4、範圍合法且裁切後尺寸 `> 0`，不合法則於啟動時 `ap.error(...)` 失敗。 |
| **Medium** | `scripts/slide_watch.py:67-71` | **截圖失敗時可能殘留舊 `.frame_tmp.png` 與 timeout 未捕捉**：`tmp` 跨輪重複使用，若指令異常退出碼為 0 卻未寫新檔會讀到上一輪舊圖；且 `subprocess.run(..., timeout=30)` 超時會拋出未捕捉的 `TimeoutExpired` 直接中止監看。 | 每次 `grab()` 前先刪除舊 `tmp`（或先確認 mtime 更新）；捕捉 `TimeoutExpired` 並記錄錯誤重試或優雅結束。 |
| **Low** | `scripts/slide_watch.py:109` & `scripts/package_review.py:19,57,61,89` | **雜項穩健性**：<br>1. `package_review.py:19` 的 `file '...'` 未跳脫路徑中的單引號 `'`，若課程名稱含單引號會導致 `ffmpeg` concat 失敗。<br>2. `package_review.py:17,57,61,89` 開檔未使用 `with`（且第 17 行未指定 `encoding="utf-8"`）。<br>3. `package_review.py:45-46` 對 `av_*.mp4` 重複執行兩次 `concat` 讀取全部影像檔來抽取 `audio.m4a`，可改為從已產出的 `video.mp4` 抽取音軌。<br>4. `slide_watch.py:116` 重複計算了一次 `diff_ratio(saved, cur)`。 | 1. 跳脫單引號 `'\\''`。<br>2. 改用 `with open(..., encoding="utf-8")`。<br>3. `audio.m4a` 直接從 `video.mp4` 抽取（`-i video.mp4 -vn -c:a copy`）。<br>4. 快取第 100 行的 `diff_ratio` 結果。 |

---

## 二、逐項核對總表

### 1. 腳本 Bug 與邊界情況
| 檢查項目 | 狀態 | 說明 |
|---|---|---|
| **中斷處理（Ctrl-C / SIGTERM / 斷線重啟）** | **有問題** | 分段錄影（每 5 分鐘切段）與 `slides.jsonl` 逐筆 `flush()` 的核心設計**通過**；但 `record.sh` 無 `trap`、無 `set -e`、MP4 未用串流友善格式、重啟會覆蓋舊檔。 |
| **磁碟滿（ENOSPC）** | **有問題** | 三支腳本皆無預先空間檢查；`record.sh` 寫滿時不回傳錯誤碼；`package_review.py` 寫滿會留下殘缺 `video.mp4`/`audio.m4a` 並仍寫入 `review.md`。 |
| **無聲音（靜音 / 裝置錯誤）** | **有問題** | 裝置錯誤時 `record.sh` 會吞掉 `ffmpeg` 失敗碼並回傳 0；若 PulseAudio default sink 為靜音或 BlackHole 設錯，腳本不會偵測靜音或發出警告（`README.md:52` 依賴開課前 10 秒人工測試）。 |
| **畫面全黑** | **有問題** | `record.sh` 無檢測（若 `VIDEO_SIZE` 大於 Xvfb 解析度 `x11grab` 會失敗且被吞碼）；`slide_watch.py` 連續兩張全黑會被當作穩定畫面存成 `slide_001`。 |
| **講者視窗干擾** | **部分通過** | `change_thresh=0.04`（4%）可過濾游標與小型固定浮動視窗，且提供 `--crop` 避開固定側邊講者區（**通過**）；但若講者視窗位於簡報內角且佔比 >4%，或 `--crop` 參數格式錯誤，仍會誤觸發或崩潰。 |
| **轉場動畫** | **部分通過** | `pending` + `stable_thresh=0.005` 等兩輪穩定才存檔、並回溯 `pending_since` 的設計可處理一般跨輪漸變動畫（**通過**）；但持續性動畫/影片播放會卡住 `pending` 直到結束、且結束時 `t_sec` 歸因不準。 |
| **檔案命名衝突** | **有問題** | 單次執行內依序編號（`av_%03d`、`slide_%03d_t...s`）不會衝突（**通過**）；但同 `run_dir` 重啟時會從 `000`/`001` 覆蓋舊檔且 `slides.jsonl` 索引錯亂。 |

### 2. 三支腳本介面一致性
| 檢查項目 | 狀態 | 說明 |
|---|---|---|
| **Run 資料夾格式** | **部分通過** | `segments/av_*.mp4`、`segments/audio_*.m4a`、`slides/`、`slides.jsonl` 欄位（`n`, `t_sec`, `file`）、`transcript.json`（`start`, `text`）、`audio.m4a` / `video.mp4` / `review.md` 三支腳本與 `README.md` 一致（**通過**）。但 `record.json` 實際產出為兩行 JSONL 而非合法 JSON，且三支腳本皆未讀取 `record.json`；`README.md` 列出的 `chat.txt` 與 `transcript.json` 的 `end` 欄位未被 `package_review.py` 使用。 |
| **時間軸對齊** | **有問題** | 單次無中斷執行且同時啟動時大致可用；但缺乏共用 `t=0` 校準機制（`record.sh` 啟動延遲、兩腳本啟動時間差、VM 重啟缺段皆會導致偏移），`package_review.py` 亦會漏掉早於第一張截圖的逐字稿。 |

### 3. 省 Token 原則檢查
| 檢查項目 | 狀態 | 說明 |
|---|---|---|
| **全程本機執行、不呼叫 LLM** | **通過** | 三支腳本皆為純本機 bash / Python / ffmpeg / Pillow 執行，無任何 LLM API 呼叫或主動輪詢迴圈；`README.md` 亦明確規範只在開始、結束、失敗與人工介入時喚醒 agent。 |
| **輸出與失敗通知（不浪費 context / 不隱匿錯誤）** | **有問題** | 1. `record.sh` 未設定 `-nostats -loglevel warning`，長時間錄影會累積上萬行 `ffmpeg` stderr 進度輸出，讀 log 時極耗 token。<br>2. `record.sh` 失敗時回傳 exit code `0`，破壞「失敗時才喚醒 agent」的機制，容易迫使 agent 改用輪詢檢查。 |
