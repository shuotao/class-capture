# 修復紀錄（2026-12-25，對應 qa-hydrogen-1225.md）

外部介面、run 資料夾格式不變（`record.json` 改為合法 JSON 除外）。`bash tests/run_test.sh` → ALL TESTS PASS。
另以假 ffmpeg（pulse 換成 lavfi 正弦波）手動驗證 record.sh 的續錄、SIGTERM、失敗退出碼；以暫存資料夾驗證 slide_watch 重啟/單張/全黑/--crop/截圖失敗與 package_review 壞段情境。

## 已修

### Critical
- **record.sh 吞錯誤碼**：ffmpeg 退出碼被捕捉，非 0 時寫入 `record.json`（`rc`）並以同碼退出；ffmpeg 正常結束卻沒產生任何新分段也視為失敗（exit 1）。人為 INT/TERM 停止視為正常（0）。
- **同 run_dir 重啟覆蓋**：
  - record.sh 掃描既有最大編號，用 `-segment_start_number` 續編，並以 `-n` 取代 `-y` 禁止覆寫。
  - slide_watch.py 讀既有 `slides.jsonl` 續 `n`、續時間軸（以首次啟動的牆鐘為 t=0）、以上一張已存圖為比較基準，存檔前若檔名已存在則拒絕覆蓋。
- **package_review 重編碼 fallback**：實作 copy 失敗 → libx264/aac（影片）或 aac（音檔）重編碼；兩者皆失敗才報錯、exit 1。

### High
- **record.json 非合法 JSON**：改由 python3 寫成單一 JSON 物件（原子寫入）；欄位 `mode, started, segment_sec, finished, segments` 保留，新增 `started_epoch, finished_epoch, rc, sessions`。時間改 UTC `Z` 格式，不再用 `date -Iseconds`。舊版兩行 JSONL 可被讀入並升級。
- **最後分段損毀**：分段加 `movflags=+frag_keyframe+empty_moov+default_base_moof`（fragmented MP4/M4A，被 kill 仍可播）。package_review 合併前以 ffprobe 逐段驗證，跳過 0-byte/損毀段並在 `review.md` 頂端與 stderr 標註；全部壞掉則 exit 1。
- **時間軸對齊**：slide_watch 計時改 `time.monotonic()`，`slides.jsonl` 每列新增 `epoch0`（t=0 的牆鐘）；package_review 讀 `record.json` 的 `started_epoch`，把截圖 `t_sec` 平移到音檔時間軸。缺任一邊資料時不校準並在 review.md 警告。
- **第一張簡報前的逐字稿**：輸出「## 開場／簡報前」區塊。
- **ffmpeg 進度刷屏**：錄製、合併、抽音軌、list-mac 全部加 `-nostats -loglevel warning`（另加 `-nostdin`）。

### Medium
- record.sh：`trap` INT/TERM 轉發 SIGINT 給 ffmpeg 並仍寫入 `finished`；錄前剩餘空間 < 2GB 警告。
- package_review：輸出先寫 `.tmp` 再 `os.replace`，不留殘檔；合併前檢查剩餘空間（不足 exit 1）；`review.md` 也原子寫入。
- slide_watch：結束時 flush 尚在等穩定的最後一張（單張離線圖現在會存）；開場全黑/純色畫面略過並警告；新增 `--max-pending`（預設 30 秒，純新增選項）避免影片/捲動畫面卡住 pending；`--crop` 啟動時驗證（格式、0..1、w/h>0、不越界），不合法 `ap.error` exit 2；截圖前刪舊暫存檔、捕捉 `TimeoutExpired`，連續失敗 3 次 exit 1；SIGTERM 收尾後正常退出。

### Low（順手修）
- concat list 跳脫單引號；開檔改 `with` 並指定 utf-8；`audio.m4a` 改從 `video.mp4` 抽取；`diff_ratio` 不再重複計算；package_review 分段依數字排序。

## 未修／限制
- **靜音與全黑錄影偵測**（record.sh 側）：需額外跑 ffmpeg 分析，成本與誤報風險高，且不在清單的 Critical/High；仍靠開課前人工 10 秒測試。
- **VM 重啟空窗的時間軸**：slide_watch 續錄用牆鐘，截圖時間含停機時間；但音檔是分段直接串接（不含空窗），重啟後截圖與音檔仍會偏移，需另設計空窗補償。目前僅在 sessions 記錄各段起訖供日後處理。
- **持續動畫的 t_sec**：強制存檔時 t_sec 為該次換頁首次偵測時刻（符合設計），未再細分影片開始時刻。
- **全程只有全黑畫面**：slide_watch 警告後以 exit 0 結束（存 0 頁），未視為失敗。
- record.sh 的 ffmpeg 失敗路徑只在無 PulseAudio 環境實測（rc=253 且非 0）；mac avfoundation 路徑未能實機測試。
- `chat.txt`、transcript 的 `end` 欄位仍未使用（非本次清單修復項）。
