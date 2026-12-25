#!/usr/bin/env bash
# 線上課程錄製腳本（錄影+聲音 / 只錄聲音），分段存檔防中斷。
#
# 原則：
# - 每 5 分鐘切一段（segment），VM 重啟/當機/斷線最多損失最後一段，不會整堂全毀。
# - 全程 ffmpeg 本機執行，零 token；agent 只在開始、結束、失敗時處理。
# - 錄完用 package_review.py 把分段合併成單一音檔 + 對齊截圖做回看頁。
#
# 用法：
#   record.sh mac   <out_dir> [duration_sec]   # macOS：螢幕+系統音（需 BlackHole 或 OBS 虛擬音訊）
#   record.sh mac-audio <out_dir> [duration]   # macOS：只錄聲音（BlackHole 輸入）
#   record.sh linux <out_dir> [duration_sec]   # Linux VM：Xvfb 畫面 + PulseAudio monitor
#   record.sh linux-audio <out_dir> [duration] # Linux VM：只錄聲音
#   record.sh list-mac                         # 列 macOS avfoundation 裝置編號
#
# 環境變數：
#   DISPLAY_NUM   Linux Xvfb display（預設 :99）
#   PULSE_SOURCE  Linux 音源（預設預設 sink 的 monitor）
#   MAC_VIDEO     macOS 螢幕裝置編號（預設 1，先用 list-mac 確認）
#   MAC_AUDIO     macOS 音訊裝置編號（BlackHole，預設 0，先用 list-mac 確認）
#   SEGMENT_SEC   分段秒數（預設 300）
set -u
MODE="${1:-}"; OUT="${2:-}"; DUR="${3:-0}"
SEG="${SEGMENT_SEC:-300}"

if [ "$MODE" = "list-mac" ]; then
  ffmpeg -nostats -loglevel warning -f avfoundation -list_devices true -i "" 2>&1 | sed -n '/AVFoundation/,/^$/p'
  exit 0
fi
[ -n "$MODE" ] && [ -n "$OUT" ] || { echo "用法見檔頭註解" >&2; exit 2; }
case "$MODE" in
  mac|mac-audio|linux|linux-audio) ;;
  *) echo "未知模式: $MODE" >&2; exit 2 ;;
esac
case "$DUR" in ''|*[!0-9.]*) echo "duration 必須是數字秒" >&2; exit 2 ;; esac
case "$SEG" in ''|*[!0-9]*) echo "SEGMENT_SEC 必須是正整數" >&2; exit 2 ;; esac
mkdir -p "$OUT/segments" || exit 1

# record.json：單一合法 JSON 物件（python3 讀寫；同資料夾重啟會保留首次 started 並追加 sessions）
rj() {
  python3 - "$OUT/record.json" "$@" <<'PY'
import json, sys, time
from datetime import datetime, timezone
path, action = sys.argv[1], sys.argv[2]
def iso(t): return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
d = {}
try:
    txt = open(path, encoding="utf-8").read()
    try: d = json.loads(txt)
    except ValueError: d = json.loads(txt.splitlines()[0])   # 舊版兩行 JSONL
    if not isinstance(d, dict): d = {}
except Exception:
    d = {}
now = time.time()
if action == "start":
    mode, seg, first = sys.argv[3], int(sys.argv[4]), int(sys.argv[5])
    d.setdefault("started", iso(now)); d.setdefault("started_epoch", round(now, 3))
    d["mode"], d["segment_sec"] = mode, seg
    d.pop("finished", None)
    d.setdefault("sessions", []).append({"started": iso(now), "started_epoch": round(now, 3),
                                          "first_segment": first})
else:
    rc, nseg = int(sys.argv[3]), int(sys.argv[4])
    d["finished"], d["finished_epoch"] = iso(now), round(now, 3)
    d["rc"], d["segments"] = rc, nseg
    if d.get("sessions"):
        d["sessions"][-1].update(finished=iso(now), rc=rc)
tmp = path + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(d, f, ensure_ascii=False)
import os; os.replace(tmp, path)
PY
}

case "$MODE" in
  mac|linux) PFX=av; EXT=mp4 ;;
  *)         PFX=audio; EXT=m4a ;;
esac

# 重啟同 run_dir：從既有最大編號 +1 續編，不覆蓋舊分段（-n 也禁止覆寫）
START_N=0
for f in "$OUT"/segments/${PFX}_*."$EXT"; do
  [ -e "$f" ] || continue
  b="${f##*/${PFX}_}"; b="${b%.$EXT}"
  case "$b" in ''|*[!0-9]*) continue ;; esac
  n=$((10#$b + 1)); [ "$n" -gt "$START_N" ] && START_N=$n
done

# 磁碟空間預警（< 2GB 只警告不中止）
avail_kb=$(df -Pk "$OUT" 2>/dev/null | awk 'NR==2{print $4}')
if [ -n "${avail_kb:-}" ] && [ "$avail_kb" -lt 2097152 ]; then
  echo "警告：$OUT 剩餘空間不足 2GB" >&2
fi

# duration 0 = 錄到被停止（Ctrl-C / SIGTERM，ffmpeg 會把當前段收尾）
DUR_ARGS=(); [ "$DUR" != "0" ] && DUR_ARGS=(-t "$DUR")
# 分段友善 fragmented MP4：被 kill/斷電時最後一段仍可播放
SEG_ARGS=(-f segment -segment_time "$SEG" -reset_timestamps 1 -segment_start_number "$START_N"
          -segment_format_options movflags=+frag_keyframe+empty_moov+default_base_moof)
FF=(ffmpeg -nostdin -nostats -loglevel warning -n)

case "$MODE" in
  mac)
    CMD=("${FF[@]}" -f avfoundation -framerate 15 -capture_cursor 1
      -i "${MAC_VIDEO:-1}:${MAC_AUDIO:-0}"
      -c:v libx264 -preset veryfast -crf 26 -pix_fmt yuv420p
      -c:a aac -b:a 96k "${DUR_ARGS[@]}" "${SEG_ARGS[@]}"
      "$OUT/segments/av_%03d.mp4") ;;
  mac-audio)
    CMD=("${FF[@]}" -f avfoundation -i ":${MAC_AUDIO:-0}"
      -c:a aac -b:a 96k "${DUR_ARGS[@]}" "${SEG_ARGS[@]}"
      "$OUT/segments/audio_%03d.m4a") ;;
  linux)
    CMD=("${FF[@]}" -f x11grab -framerate 15 -video_size "${VIDEO_SIZE:-1600x900}"
      -i "${DISPLAY_NUM:-:99}"
      -f pulse -i "${PULSE_SOURCE:-default}"
      -c:v libx264 -preset veryfast -crf 26 -pix_fmt yuv420p
      -c:a aac -b:a 96k "${DUR_ARGS[@]}" "${SEG_ARGS[@]}"
      "$OUT/segments/av_%03d.mp4") ;;
  linux-audio)
    CMD=("${FF[@]}" -f pulse -i "${PULSE_SOURCE:-default}"
      -c:a aac -b:a 96k "${DUR_ARGS[@]}" "${SEG_ARGS[@]}"
      "$OUT/segments/audio_%03d.m4a") ;;
esac

rj start "$MODE" "$SEG" "$START_N" || { echo "無法寫入 record.json" >&2; exit 1; }

# ffmpeg 放背景，收到 INT/TERM 時轉發 SIGINT 讓它正常收尾，之後仍寫入 finished
STOPPED=0; PID=""
on_stop() { STOPPED=1; [ -n "$PID" ] && kill -INT "$PID" 2>/dev/null; }
trap on_stop INT TERM
"${CMD[@]}" &
PID=$!
wait "$PID"; RC=$?
while kill -0 "$PID" 2>/dev/null; do wait "$PID"; RC=$?; done   # trap 中斷 wait 後等收尾
trap - INT TERM
# 被人為停止時 ffmpeg 可能回 255/130/143，視為正常結束
if [ "$STOPPED" = 1 ] && { [ "$RC" -eq 255 ] || [ "$RC" -ge 128 ]; }; then RC=0; fi

NSEG=$(find "$OUT/segments" -maxdepth 1 -type f 2>/dev/null | wc -l)
NEW=$(find "$OUT/segments" -maxdepth 1 -type f -name "${PFX}_*.$EXT" 2>/dev/null | wc -l)
if [ "$RC" -eq 0 ] && [ "$NEW" -eq 0 ]; then
  echo "錯誤：ffmpeg 結束但沒有產生任何分段" >&2; RC=1
fi
rj finish "$RC" "$NSEG"
[ "$RC" -ne 0 ] && echo "錄製失敗：ffmpeg 退出碼 $RC" >&2
ls -lh "$OUT/segments/"
exit "$RC"
