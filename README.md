# class-capture

線上課程／研討會／線上會議的錄製與回看工具組。
不論本人能否參加，都能把內容取樣下來供個人回看：
能錄影就錄影，錄不了就錄音＋簡報切換截圖，課後打包成時間軸回看頁。

設計原則：**腳本跑、人（或 AI agent）不盯**。錄製與截圖監看全程本機腳本執行，
只在開課前準備、開課確認、結束打包、失敗處理時才需要介入。

## 三支腳本

| 腳本 | 做什麼 |
|---|---|
| `scripts/record.sh` | 錄影+聲音或只錄聲音，每 5 分鐘分段存檔（中斷最多損失最後一段）。支援 macOS（avfoundation）與 Linux（x11grab + PulseAudio） |
| `scripts/slide_watch.py` | 每 3 秒截圖做畫面 diff，簡報實質換頁才存一張（游標移動不觸發），等畫面穩定才存正式圖，時間索引寫 `slides.jsonl` |
| `scripts/package_review.py` | 課後合併分段成 `audio.m4a`（有錄影另出 `video.mp4`），把截圖＋逐字稿依時間軸組 `review.md` |

## 快速開始

```bash
# 1) 錄製（四種模式：mac / mac-audio / linux / linux-audio）
scripts/record.sh mac runs/2027-01-18 10800        # macOS 螢幕+聲音，錄 3 小時
scripts/record.sh linux-audio runs/2027-01-18      # Linux 只錄聲音，錄到手動停止

# macOS 錄系統聲音需要虛擬音訊裝置（如 BlackHole），先列裝置編號：
scripts/record.sh list-mac

# 2) 簡報截圖監看（與錄製同時跑，共用同一 run 資料夾）
python3 scripts/slide_watch.py --out runs/2027-01-18 \
    --capture-cmd 'screencapture -x {out}' --interval 3 --duration 10800

# 3) 課後打包（transcript.json 可選，格式 [{"start":秒,"end":秒,"text":"..."}]）
python3 scripts/package_review.py runs/2027-01-18 --title "課程名稱"
```

## Run 資料夾格式

```
runs/<日期>-<課程名>/
  record.json        錄製模式與起訖
  segments/          分段錄影/錄音
  slides/            簡報截圖
  slides.jsonl       截圖時間索引（t_sec 對齊音檔）
  transcript.json    逐字稿（可選）
  audio.m4a / video.mp4
  review.md          回看時間軸（每頁截圖＋該頁逐字稿）
```

## 兩條執行路線，同一套程式碼

- **Mac 本機**：帳號已登入、畫面真實；錄系統聲音需 BlackHole 或 OBS 音訊擷取，
  電腦要整堂開著。適合白天本人也在場的場次。
- **Linux VM 無頭**：Xvfb 虛擬螢幕跑 Meet/Zoom 網頁版，不佔個人電腦，
  適合深夜場；要注意 VM 重啟中斷（靠分段存檔＋重啟後重進場續錄）。

兩邊用 git pull/push 同步同一份程式碼，在哪邊改都共通。

## 測試

```bash
bash tests/run_test.sh   # 合成簡報畫面驗證換頁偵測 + 音檔合併 + 打包對齊
```

需求：ffmpeg、Python 3 + Pillow。

## 注意

取樣只供個人回看；主辦方明示禁止錄製時請尊重規定。
聊天室/Q&A 這類會消失的內容，下課先存再停錄製。

## License

MIT
