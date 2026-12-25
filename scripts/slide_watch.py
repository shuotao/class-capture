#!/usr/bin/env python3
"""簡報切換監看：定期截圖，只在畫面實質改變時存一張新頁。

設計原則（省 token）：
- 全程本機腳本執行，不呼叫 LLM；agent 只在開始/結束/失敗時被喚醒。
- 每 N 秒截一張小圖做 diff；游標移動、講者小視窗、計時器這類小變化不觸發。
- 觸發後等畫面穩定（連續兩張幾乎相同）才存正式截圖，避免存到轉場半成品。
- 每張存下的截圖寫一列到 slides.jsonl：相對秒數、牆鐘時間、檔名、diff 比例。

截圖來源三選一：
  --capture-cmd 'screencapture -x {out}'      macOS（{out} 會被換成暫存檔路徑）
  --capture-cmd 'ffmpeg -y -f x11grab ...'    Linux VM（自行組指令，{out} 同上）
  --frames-dir DIR                            離線模式：依序讀資料夾內的圖（測試/回放用）

用法：
  slide_watch.py --out runs/2027-01-18 --capture-cmd 'screencapture -x {out}' \
      --interval 3 --duration 10800
"""
import argparse, json, os, shlex, signal, subprocess, sys, time
from datetime import datetime, timezone
from PIL import Image, ImageStat

def load_small(path, w=320):
    with Image.open(path) as im:
        im = im.convert("RGB")
        h = max(1, int(im.height * w / im.width))
        return im.resize((w, h))

def diff_ratio(a, b, thresh=25):
    """回傳像素差異比例 0..1（任一色版差 > thresh 視為改變；彩色比灰階敏感）。"""
    if a.size != b.size:
        b = b.resize(a.size)
    pa, pb = list(a.getdata()), list(b.getdata())
    if not pa:
        return 0.0
    changed = sum(1 for x, y in zip(pa, pb)
                  if max(abs(x[0]-y[0]), abs(x[1]-y[1]), abs(x[2]-y[2])) > thresh)
    return changed / len(pa)

def is_blank(im):
    """全黑/純色畫面（Xvfb 剛啟動、螢幕鎖定）：各色版標準差極小且很暗。"""
    st = ImageStat.Stat(im)
    return max(st.stddev) < 2 and max(st.mean) < 12

def parse_crop(text):
    try:
        v = [float(x) for x in text.split(",")]
    except ValueError:
        raise ValueError("--crop 需為 4 個數字 x,y,w,h")
    if len(v) != 4:
        raise ValueError("--crop 需為 4 個數字 x,y,w,h")
    x, y, w, h = v
    if not all(0 <= t <= 1 for t in v) or w <= 0 or h <= 0 or x + w > 1 + 1e-9 or y + h > 1 + 1e-9:
        raise ValueError("--crop 各值需在 0..1、w/h>0 且 x+w、y+h<=1")
    return v

def load_index(index_path):
    """讀既有 slides.jsonl（重啟續錄用）；忽略損毀的尾行。"""
    rows = []
    if os.path.exists(index_path):
        with open(index_path, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict) and "n" in r:
                    rows.append(r)
    return rows

class Stop(Exception):
    pass

def _on_term(signum, frame):
    raise Stop()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="輸出資料夾（slides/ 與 slides.jsonl 放這裡）")
    ap.add_argument("--capture-cmd", help="截圖指令，{out} 換成輸出路徑")
    ap.add_argument("--frames-dir", help="離線模式：讀此資料夾的圖依序當截圖")
    ap.add_argument("--interval", type=float, default=3.0, help="截圖間隔秒（預設 3）")
    ap.add_argument("--duration", type=float, default=0, help="總監看秒數，0=直到 Ctrl-C/來源結束")
    ap.add_argument("--change-thresh", type=float, default=0.04,
                    help="diff 比例超過此值視為換頁（預設 0.04；游標/小視窗通常 <0.01）")
    ap.add_argument("--stable-thresh", type=float, default=0.005,
                    help="連續兩張 diff 低於此值視為畫面穩定（預設 0.005）")
    ap.add_argument("--max-pending", type=float, default=30.0,
                    help="換頁後等穩定的上限秒數，超過就強制存檔（預設 30；影片/捲動畫面用）")
    ap.add_argument("--crop", help="只看畫面區域 x,y,w,h（比例 0..1），例如只看簡報區避開講者視窗")
    args = ap.parse_args()

    if not args.capture_cmd and not args.frames_dir:
        ap.error("需要 --capture-cmd 或 --frames-dir")
    crop = None
    if args.crop:
        try:
            crop = parse_crop(args.crop)
        except ValueError as e:
            ap.error(str(e))
    if args.interval < 0 or args.max_pending <= 0:
        ap.error("--interval 不可為負、--max-pending 必須 > 0")

    slides_dir = os.path.join(args.out, "slides")
    os.makedirs(slides_dir, exist_ok=True)
    index_path = os.path.join(args.out, "slides.jsonl")
    tmp = os.path.join(args.out, ".frame_tmp.png")

    frames = []
    if args.frames_dir:
        if not os.path.isdir(args.frames_dir):
            print(f"錯誤：找不到 --frames-dir {args.frames_dir}", file=sys.stderr)
            return 1
        frames = sorted(os.path.join(args.frames_dir, f) for f in os.listdir(args.frames_dir)
                        if f.lower().endswith((".png", ".jpg", ".jpeg")))
        if not frames:
            print(f"錯誤：{args.frames_dir} 內沒有圖片", file=sys.stderr)
            return 1

    def grab(i):
        if args.frames_dir:
            return frames[i] if i < len(frames) else None
        if os.path.exists(tmp):
            os.remove(tmp)   # 避免指令回 0 卻沒寫新檔時讀到上一輪舊圖
        cmd = args.capture_cmd.replace("{out}", shlex.quote(tmp))
        try:
            r = subprocess.run(cmd, shell=True, capture_output=True, timeout=30)
        except subprocess.TimeoutExpired:
            raise RuntimeError("截圖指令逾時（30 秒）")
        if r.returncode != 0 or not os.path.exists(tmp):
            raise RuntimeError(f"截圖失敗: {r.stderr.decode(errors='replace')[:300]}")
        return tmp

    def prep(path):
        im = load_small(path)
        if crop:
            x, y, w, h = crop
            box = (int(x*im.width), int(y*im.height),
                   max(int(x*im.width) + 1, int((x+w)*im.width)),
                   max(int(y*im.height) + 1, int((y+h)*im.height)))
            im = im.crop(box)
        return im

    # 重啟同 run_dir：續編號、續時間軸，不覆蓋舊截圖
    rows = load_index(index_path)
    count = max((r["n"] for r in rows), default=0)
    base = 0.0            # 已過去的牆鐘秒數（相對首次啟動）
    epoch0 = time.time()  # t_sec=0 的牆鐘時刻
    if rows:
        e0 = rows[0].get("epoch0")
        if isinstance(e0, (int, float)):
            epoch0 = e0
            base = max(0.0, time.time() - e0)
        else:
            base = max((r.get("t_sec", 0) for r in rows), default=0) + args.interval
            epoch0 = time.time() - base
    mono0 = time.monotonic()
    saved = None          # 上一張已存截圖的小圖
    if rows:
        last = os.path.join(args.out, rows[-1].get("file", ""))
        if os.path.isfile(last):
            try:
                saved = prep(last)
            except Exception:
                saved = None
    pending = None        # 疑似換頁、等穩定中的候選小圖
    pending_path = None   # 候選對應的原圖路徑（離線為來源檔；截圖為每輪覆蓋的暫存檔，需另存副本）
    pending_since = None  # 換頁首次被偵測的時刻（存檔時間會晚一輪，索引要用這個對齊音檔）
    pending_diff = None
    pending_reason = None
    warned_blank = False
    fails = 0
    off = 0.0             # 離線模式模擬時間
    i = 0
    rc = 0

    def now_t():
        return base + (time.monotonic() - mono0) + off

    signal.signal(signal.SIGTERM, _on_term)
    with open(index_path, "a", encoding="utf-8") as idx:
        def save(img_path, cur, t_since, reason, d):
            nonlocal count, saved
            count += 1
            name = f"slide_{count:03d}_t{int(t_since):05d}s.png"
            dest = os.path.join(slides_dir, name)
            if os.path.exists(dest):   # 理論上不會發生；絕不覆蓋
                raise RuntimeError(f"拒絕覆蓋既有截圖 {name}")
            with Image.open(img_path) as im:
                im.save(dest)
            idx.write(json.dumps({
                "n": count, "t_sec": round(t_since, 1),
                "wall": datetime.now(timezone.utc).astimezone().isoformat(),
                "epoch0": round(epoch0, 3),
                "file": f"slides/{name}",
                "diff_vs_prev": round(d, 4) if d is not None else None,
                "reason": reason,
            }, ensure_ascii=False) + "\n")
            idx.flush()
            print(f"[{t_since:7.1f}s] 存第 {count} 頁 {name}", flush=True)
            saved = cur

        pending_copy = os.path.join(args.out, ".pending.png")
        try:
            while True:
                elapsed = now_t()
                if args.duration and elapsed - base > args.duration:
                    break
                try:
                    path = grab(i)
                    fails = 0
                except RuntimeError as e:
                    fails += 1
                    print(f"警告：{e}（連續第 {fails} 次）", file=sys.stderr, flush=True)
                    if fails >= 3:
                        print("錯誤：截圖連續失敗 3 次，中止監看", file=sys.stderr)
                        rc = 1
                        break
                    time.sleep(args.interval)
                    continue
                if path is None:
                    break
                i += 1
                try:
                    cur = prep(path)
                except Exception as e:
                    print(f"警告：讀圖失敗 {e}", file=sys.stderr, flush=True)
                    continue

                if saved is None and is_blank(cur):
                    if not warned_blank:
                        print("警告：畫面全黑/純色，等待有內容的畫面（略過）", file=sys.stderr, flush=True)
                        warned_blank = True
                    pending, pending_since = None, None
                    reason = None
                    d_saved = None
                elif saved is None:
                    reason, d_saved = "first", None
                else:
                    d_saved = diff_ratio(saved, cur)
                    reason = "change" if d_saved > args.change_thresh else None

                if reason:
                    # 等畫面穩定：候選與上一輪候選幾乎相同才存；超過 max-pending 強制存
                    forced = pending is not None and elapsed - pending_since >= args.max_pending
                    if pending is not None and (diff_ratio(pending, cur) <= args.stable_thresh or forced):
                        save(path, cur, pending_since, reason, d_saved)
                        pending, pending_since = None, None
                    else:
                        if pending is None:
                            pending_since = elapsed
                        pending, pending_reason, pending_diff = cur, reason, d_saved
                        if not args.frames_dir:
                            Image.open(path).save(pending_copy)
                        pending_path = path if args.frames_dir else pending_copy
                else:
                    pending, pending_since = None, None

                if not args.frames_dir:
                    time.sleep(args.interval)
                elif args.interval:
                    # 離線模式不真的等，但保留相對時間語意給測試
                    off += args.interval
        except (KeyboardInterrupt, Stop):
            print("收到停止訊號，收尾", file=sys.stderr, flush=True)
        # 結束時若還有等穩定的候選（例如離線只有 1 張、或結束前剛換頁），存最後一張
        if pending is not None:
            try:
                save(pending_path, pending, pending_since, pending_reason, pending_diff)
            except Exception as e:
                print(f"警告：收尾存檔失敗 {e}", file=sys.stderr)
    for f in (tmp, pending_copy):
        if os.path.exists(f):
            os.remove(f)
    print(f"完成：本次共存 {count - max((r['n'] for r in rows), default=0)} 頁（累計 {count}），索引 {index_path}")
    return rc

if __name__ == "__main__":
    sys.exit(main())
