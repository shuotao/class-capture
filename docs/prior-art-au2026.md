# 前例參考：au2026rec（AU2026 自動開課 + OBS 錄影）

來源：https://github.com/shuotao/au2026/releases/tag/recorder-v0.1.5
（同作者先前專案，MIT；Windows + Chrome + OBS，課表 CSV 驅動）

## 可直接借用的設計

1. **OBS WebSocket 控制**（`obs.py`）：腳本叫 OBS 開錄/停錄/切場景/設檔名，
   錄的是整個螢幕不是瀏覽器內部——自動化壞掉、播放鍵沒點到，畫面照樣錄下來。
   → 本專案 Mac 路線改走 OBS：macOS 版 OBS 可擷取螢幕＋App 音訊，
   不必裝 BlackHole 虛擬音訊。VM 路線維持 ffmpeg（無 OBS）。
2. **瀏覽器三模式**（`browser.py`）：launch（程式開的 persistent profile，
   登入一次保持）、attach（接管使用者自己開的瀏覽器，CDP 9222）、
   open（只開網址、零自動化）。→ VM 路線用 launch，Mac 路線用 attach/launch。
3. **排程時間軸**（`schedule.py`/`plan.py`）：課表→避開重疊→到點開課錄影→
   停錄存檔換下一場，整晚不用守。→ 本專案場次排程比照，來源改 Luma/行事曆。
4. **錄影期間監看、卡住自己救**（`runner.py`）：每 30 秒確認影片真的在動，
   連續卡住分級處理（記一筆→降畫質→重載頁），監看永遠不停止錄影。
   → 本專案加「靜音/黑畫面/卡住」監看，失敗才喚醒 agent。
5. **每堂課一個資料夾**（`bundle.py`）：錄影、字幕、簡報、講義、session.json
   收在一起，直播與事後補抓共用命名不分家。→ 本專案 run 資料夾比照。
6. **抓「不會報錯」的失敗**：存檔前驗音軌存在（無聲檔刪掉報錯）、
   等網址定下來再判斷附件、認得已撤場空頁。→ 打包前逐段 ffprobe 驗證、
   靜音偵測、缺段警告，寫進 package 流程。
7. **設定與引導**：config.toml + 引導設定 + obs-doctor 自動填 WebSocket 密碼 +
   試錄確認有畫面有聲音。→ 本專案 preflight 比照做。

## 不沿用的部分

- 直接下載平台影片（HLS）：條款風險高於螢幕錄影，本專案只做錄製取樣。
- AU2026 專屬的 catalog/課表格式：本專案場次來源是 Luma/行事曆/手動連結。
- Windows exe 打包：本專案 Mac + Linux VM，git pull/push 共通程式碼。
