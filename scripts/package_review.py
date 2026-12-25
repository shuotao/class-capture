#!/usr/bin/env python3
"""課後打包：分段錄音/錄影合併 + 簡報截圖 + 逐字稿 → 一份可回看的時間軸。

輸入（同一個 run 資料夾）：
  segments/av_*.mp4 或 segments/audio_*.m4a   record.sh 產出
  slides.jsonl + slides/*.png                  slide_watch.py 產出
  transcript.json（可選）[{"start":秒,"end":秒,"text":"..."}] 轉錄產出

輸出：
  audio.m4a（合併後單一音檔；有錄影時另出 video.mp4）
  review.md（時間軸：每張截圖 + 該頁停留期間講的話）
"""
import argparse, glob, json, os, re, shutil, subprocess, sys

FF = ["ffmpeg", "-nostdin", "-nostats", "-loglevel", "warning", "-y"]

def seg_key(p):
    m = re.search(r"_(\d+)\.[^.]+$", os.path.basename(p))
    return (int(m.group(1)) if m else 0, p)

def probe_ok(path):
    """用 ffprobe 驗證分段可讀（0-byte / 缺 moov / 無時長視為損毀）。"""
    if os.path.getsize(path) == 0:
        return False
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", path], capture_output=True, text=True)
    if r.returncode != 0:
        return False
    try:
        return float(r.stdout.strip().splitlines()[0]) > 0
    except (ValueError, IndexError):
        return False

def concat(segs, out, audio_only):
    """合併分段：先 copy，失敗改重編碼；輸出先寫暫存檔，成功才 os.replace。"""
    base, ext = os.path.splitext(out)
    tmp_out = f"{base}.tmp{ext}"
    lst = out + ".list.txt"
    with open(lst, "w", encoding="utf-8") as f:
        for s in segs:
            p = os.path.abspath(s).replace("'", "'\\''")
            f.write(f"file '{p}'\n")
    err = ""
    try:
        attempts = [
            ["-vn", "-c:a", "copy"] if audio_only else ["-c", "copy"],
            ["-vn", "-c:a", "aac", "-b:a", "96k"] if audio_only
            else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
                  "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k"],
        ]
        for n, codec in enumerate(attempts):
            cmd = FF + ["-f", "concat", "-safe", "0", "-i", lst] + codec + [tmp_out]
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode == 0 and os.path.exists(tmp_out) and probe_ok(tmp_out):
                os.replace(tmp_out, out)
                if n:
                    print("  copy 合併失敗，已改用重編碼", file=sys.stderr)
                return
            err = r.stderr[-800:]
            if os.path.exists(tmp_out):
                os.remove(tmp_out)
    finally:
        if os.path.exists(lst):
            os.remove(lst)
    raise RuntimeError(f"合併失敗（copy 與重編碼皆失敗）:\n{err}")

def extract_audio(video, out):
    tmp_out = os.path.splitext(out)[0] + ".tmp.m4a"
    r = subprocess.run(FF + ["-i", video, "-vn", "-c:a", "copy", tmp_out],
                       capture_output=True, text=True)
    if r.returncode != 0:   # 音軌非 AAC 等情況：改轉 aac
        r = subprocess.run(FF + ["-i", video, "-vn", "-c:a", "aac", "-b:a", "96k", tmp_out],
                           capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(tmp_out):
        if os.path.exists(tmp_out):
            os.remove(tmp_out)
        raise RuntimeError(f"抽取音軌失敗:\n{r.stderr[-800:]}")
    os.replace(tmp_out, out)

def fmt(sec):
    sec = int(sec)
    return f"{sec//3600:02d}:{sec%3600//60:02d}:{sec%60:02d}"

def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            txt = f.read()
        try:
            return json.loads(txt)
        except ValueError:
            return json.loads(txt.splitlines()[0])   # 舊版兩行 JSONL
    except Exception:
        return None

def good_segments(segs, warnings):
    ok = []
    for s in segs:
        if probe_ok(s):
            ok.append(s)
        else:
            msg = f"分段損毀或為空，已跳過：{os.path.basename(s)}"
            print("警告：" + msg, file=sys.stderr)
            warnings.append(msg)
    return ok

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--title", default="線上課程回看")
    args = ap.parse_args()
    d = args.run_dir
    if not os.path.isdir(d):
        print(f"錯誤：找不到資料夾 {d}", file=sys.stderr)
        return 1
    warnings = []

    av = sorted(glob.glob(os.path.join(d, "segments", "av_*.mp4")), key=seg_key)
    au = sorted(glob.glob(os.path.join(d, "segments", "audio_*.m4a")), key=seg_key)
    try:
        for group in (av, au):
            if group:
                need = sum(os.path.getsize(s) for s in group) * 2.2   # 影片 + 重編碼暫存的保守估計
                free = shutil.disk_usage(d).free
                if free < need:
                    print(f"錯誤：磁碟空間不足（需約 {need/1e6:.0f}MB，剩 {free/1e6:.0f}MB）", file=sys.stderr)
                    return 1
        if av:
            good = good_segments(av, warnings)
            if not good:
                raise RuntimeError("所有錄影分段皆損毀或為空")
            concat(good, os.path.join(d, "video.mp4"), audio_only=False)
            extract_audio(os.path.join(d, "video.mp4"), os.path.join(d, "audio.m4a"))
            print(f"錄影 {len(good)}/{len(av)} 段 → video.mp4 / audio.m4a")
        elif au:
            good = good_segments(au, warnings)
            if not good:
                raise RuntimeError("所有錄音分段皆損毀或為空")
            concat(good, os.path.join(d, "audio.m4a"), audio_only=True)
            print(f"錄音 {len(good)}/{len(au)} 段 → audio.m4a")
        else:
            print("警告：找不到錄製分段，只打包截圖/逐字稿", file=sys.stderr)
    except RuntimeError as e:
        print(f"錯誤：{e}", file=sys.stderr)
        return 1

    slides = []
    sp = os.path.join(d, "slides.jsonl")
    if os.path.exists(sp):
        with open(sp, encoding="utf-8") as f:
            for l in f:
                if not l.strip():
                    continue
                try:
                    slides.append(json.loads(l))
                except ValueError:
                    warnings.append("slides.jsonl 有無法解析的行，已略過")
    transcript = []
    tp = os.path.join(d, "transcript.json")
    if os.path.exists(tp):
        with open(tp, encoding="utf-8") as f:
            transcript = json.load(f)

    # 時間軸校準：截圖 t_sec 以 slide_watch 啟動為 0，音檔以 record.sh 啟動為 0；
    # 兩邊都有牆鐘紀錄時，把截圖時間平移到音檔時間軸。
    rec = read_json(os.path.join(d, "record.json"))
    rec_start = rec.get("started_epoch") if isinstance(rec, dict) else None
    offset = 0.0
    if isinstance(rec_start, (int, float)) and slides and isinstance(slides[0].get("epoch0"), (int, float)):
        offset = slides[0]["epoch0"] - rec_start
        if abs(offset) > 0.5:
            print(f"時間軸校準：截圖相對錄音偏移 {offset:+.1f}s")
        for s in slides:
            s["t_sec"] = max(0.0, s["t_sec"] + offset)
    elif rec_start is not None and slides:
        warnings.append("slides.jsonl 缺少 epoch0，無法校準截圖與錄音的時間偏移")

    def exists_nonempty(p):
        return os.path.exists(p) and os.path.getsize(p) > 0

    lines = [f"# {args.title}", ""]
    if warnings:
        lines += [f"> ⚠ {w}" for w in dict.fromkeys(warnings)] + [""]
    if exists_nonempty(os.path.join(d, "video.mp4")):
        lines += ["- 錄影：`video.mp4`", "- 音檔：`audio.m4a`", ""]
    elif exists_nonempty(os.path.join(d, "audio.m4a")):
        lines += ["- 音檔：`audio.m4a`（跳到對應時間點即可回聽）", ""]

    if slides:
        pre = [t["text"].strip() for t in transcript if t["start"] < slides[0]["t_sec"]]
        if pre:
            lines += ["## 開場／簡報前", " ".join(pre), ""]
        for idx, s in enumerate(slides):
            end = slides[idx+1]["t_sec"] if idx+1 < len(slides) else None
            lines.append(f"## 第 {s['n']} 頁 · {fmt(s['t_sec'])}"
                         + (f"–{fmt(end)}" if end is not None else "–結束"))
            lines.append(f"![第{s['n']}頁]({s['file']})")
            spoken = [t["text"].strip() for t in transcript
                      if t["start"] >= s["t_sec"] and (end is None or t["start"] < end)]
            if spoken:
                lines.append("")
                lines.append(" ".join(spoken))
            lines.append("")
    elif transcript:
        lines.append("## 逐字稿")
        for t in transcript:
            lines.append(f"- [{fmt(t['start'])}] {t['text'].strip()}")
    else:
        lines.append("（尚無截圖與逐字稿）")

    out = os.path.join(d, "review.md")
    with open(out + ".tmp", "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    os.replace(out + ".tmp", out)
    print(f"回看頁：{out}（截圖 {len(slides)} 張、逐字稿 {len(transcript)} 段）")
    return 0

if __name__ == "__main__":
    sys.exit(main())
