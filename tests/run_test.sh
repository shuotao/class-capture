#!/usr/bin/env bash
# 合成測試：換頁偵測（8 畫面應只存 3 頁）+ 音檔分段合併 + 打包對齊
set -euo pipefail
cd "$(dirname "$0")/.."
rm -rf tests/run1 tests/frames
python3 tests/make_frames.py
python3 scripts/slide_watch.py --out tests/run1 --frames-dir tests/frames --interval 3
test "$(ls tests/run1/slides | wc -l)" -eq 3 || { echo "FAIL: 應存 3 頁"; exit 1; }
mkdir -p tests/run1/segments
ffmpeg -y -v error -f lavfi -i sine=frequency=440:duration=4 -c:a aac tests/run1/segments/audio_000.m4a
ffmpeg -y -v error -f lavfi -i sine=frequency=660:duration=4 -c:a aac tests/run1/segments/audio_001.m4a
cat > tests/run1/transcript.json <<'JSON'
[{"start":1,"end":4,"text":"第一頁講介紹。"},{"start":10,"end":13,"text":"第二頁講方法。"},{"start":19,"end":22,"text":"第三頁講結果。"}]
JSON
python3 scripts/package_review.py tests/run1 --title "測試課程回看"
grep -q "第一頁講介紹" tests/run1/review.md
grep -q "第三頁講結果" tests/run1/review.md
echo "ALL TESTS PASS"
