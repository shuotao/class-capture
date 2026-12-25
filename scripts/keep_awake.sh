#!/usr/bin/env bash
# keep_awake.sh — 課程期間暫時防睡眠（macOS caffeinate），不改系統設定。
# 用法：
#   keep_awake.sh start <分鐘>   啟動防睡眠，指定分鐘後自動結束
#   keep_awake.sh stop           提前結束
#   keep_awake.sh status         查看狀態
# 設計：平常不開；課程排程到時由總控先詢問使用者，同意才啟動，
#       課程結束自動失效，不影響日常省電。
set -euo pipefail
PID_FILE="${TMPDIR:-/tmp}/class-capture-caffeinate.pid"

case "${1:-}" in
  start)
    minutes="${2:?用法: keep_awake.sh start <分鐘>}"
    seconds=$(( minutes * 60 ))
    if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
      echo "防睡眠已在執行（PID $(cat "$PID_FILE")），先 stop 再重新啟動"
      exit 1
    fi
    # -d 防顯示器睡眠 -i 防系統閒置睡眠 -m 防磁碟睡眠 -s 接電源時防睡眠 -u 宣告使用者活動
    nohup caffeinate -dimsu -t "$seconds" >/dev/null 2>&1 &
    echo $! > "$PID_FILE"
    echo "防睡眠啟動：${minutes} 分鐘後自動結束（PID $!）"
    ;;
  stop)
    if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
      kill "$(cat "$PID_FILE")"
      rm -f "$PID_FILE"
      echo "防睡眠已停止"
    else
      rm -f "$PID_FILE"
      echo "防睡眠未在執行"
    fi
    ;;
  status)
    if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
      echo "防睡眠執行中（PID $(cat "$PID_FILE")）"
    else
      echo "防睡眠未啟動"
    fi
    ;;
  *)
    echo "用法: keep_awake.sh start <分鐘> | stop | status" >&2
    exit 2
    ;;
esac
