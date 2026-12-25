#!/usr/bin/env bash
# vm_setup.sh — VM 無頭路線環境安裝（idempotent、不需 sudo、僅寫 ~/.local 與 ~/.cache）
#
# 安裝：Python venv + playwright + pillow、Playwright Chromium、PulseAudio（apt 套件解壓到使用者目錄）
# 產生：~/.local/pa/env.sh、~/.local/pa/default.pa
# 來源：PyPI、Playwright CDN、Ubuntu 官方 apt 套件庫（使用私有 apt 狀態目錄，不動 /var）
# 用法：scripts/vm_setup.sh            （重複執行安全）
set -euo pipefail

VENV="$HOME/.local/opt/class-capture-venv"
PA_DIR="$HOME/.local/pa"
PA_ROOT="$PA_DIR/root"
EXTRA_ROOT="$HOME/.local/usr-debs/root"
APT_DIR="$HOME/.cache/class-capture-apt"
PW_CACHE="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"
ARCH_DIR="x86_64-linux-gnu"

log() { printf '[vm_setup] %s\n' "$*"; }

# ---------- 私有 apt（免 root，只讀 Ubuntu 官方庫） ----------
apt_private_init() {
  mkdir -p "$APT_DIR"/{state/lists/partial,cache/archives/partial,etc}
  local codename; codename="$(. /etc/os-release && echo "${VERSION_CODENAME:-noble}")"
  cat >"$APT_DIR/etc/sources.list" <<EOF
deb [signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] http://archive.ubuntu.com/ubuntu $codename main universe
deb [signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] http://archive.ubuntu.com/ubuntu $codename-updates main universe
deb [signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] http://security.ubuntu.com/ubuntu $codename-security main universe
EOF
  APT_OPTS=(
    -o "Dir::State=$APT_DIR/state"
    -o "Dir::State::status=/var/lib/dpkg/status"
    -o "Dir::Cache=$APT_DIR/cache"
    -o "Dir::Etc::sourcelist=$APT_DIR/etc/sources.list"
    -o "Dir::Etc::sourceparts=/dev/null"
    -o "APT::Sandbox::User="
    -o "Debug::NoLocking=1"
  )
  if ! ls "$APT_DIR"/state/lists/*Packages* >/dev/null 2>&1; then
    log "apt update（私有目錄）"
    apt-get "${APT_OPTS[@]}" update -qq
  fi
}

# 下載並解壓「目前系統缺的」套件（含其缺少的相依）到指定 root
apt_fetch_extract() {
  local root="$1"; shift
  local debdir="$root/../debs"; mkdir -p "$root" "$debdir"
  local pkgs
  pkgs="$(apt-get "${APT_OPTS[@]}" -s install --no-install-recommends "$@" 2>/dev/null \
          | awk '/^Inst /{print $2}')"
  if [ -z "$pkgs" ]; then log "套件已齊全或已安裝：$*"; return 0; fi
  log "下載：$(echo $pkgs | tr '\n' ' ')"
  (cd "$debdir" && apt-get "${APT_OPTS[@]}" download $pkgs >/dev/null)
  for d in "$debdir"/*.deb; do dpkg-deb -x "$d" "$root"; done
}

# ---------- 1. Python venv + Playwright ----------
if [ ! -x "$VENV/bin/python" ]; then
  log "建立 venv：$VENV"
  mkdir -p "$(dirname "$VENV")" "$HOME/.local/bin"
  python3 -m venv "$VENV"
fi
"$VENV/bin/pip" install --quiet --upgrade pip
"$VENV/bin/pip" install --quiet playwright pillow

# ---------- 2. Chromium ----------
# 優先 Playwright CDN；若環境政策拒絕下載（403 policy_denied），退回映像內建 Chromium。
# 也可用環境變數 CHROME_BIN 指定。
FALLBACK_CHROME="/opt/hatch/bin/hatch-chromium-sandbox"
if [ -z "${CHROME_BIN:-}" ]; then
  if ! compgen -G "$PW_CACHE/chromium-*/chrome-linux*/chrome" >/dev/null; then
    log "playwright install chromium"
    if ! "$VENV/bin/playwright" install chromium >/tmp/pw_install.$$.log 2>&1; then
      log "Playwright 下載失敗（見下），改用映像內建 Chromium：$FALLBACK_CHROME"
      tail -3 /tmp/pw_install.$$.log | cut -c1-300 >&2
      [ -x "$FALLBACK_CHROME" ] || { log "找不到後備 Chromium"; exit 1; }
      CHROME_BIN="$FALLBACK_CHROME"
    fi
    rm -f /tmp/pw_install.$$.log
  fi
  if [ -z "${CHROME_BIN:-}" ]; then
    CHROME_BIN="$("$VENV/bin/python" -c 'from playwright.sync_api import sync_playwright as s
p=s().start(); print(p.chromium.executable_path); p.stop()')"
  fi
fi
[ -x "$CHROME_BIN" ] || { log "找不到 Chromium：$CHROME_BIN"; exit 1; }
mkdir -p "$HOME/.local/pa"
echo "$CHROME_BIN" >"$HOME/.local/pa/chrome_bin"   # 供其他腳本讀取

# ---------- 3. PulseAudio ----------
apt_private_init
if [ ! -x "$PA_ROOT/usr/bin/pulseaudio" ] && ! command -v pulseaudio >/dev/null; then
  apt_fetch_extract "$PA_ROOT" pulseaudio pulseaudio-utils
fi

# ---------- 4. 產生 default.pa 與 env.sh ----------
mkdir -p "$HOME/.local/run/pulse"
cat >"$PA_DIR/default.pa" <<EOF
# 無硬體依賴：只載入 unix socket 與兩個 null sink
load-module module-native-protocol-unix auth-anonymous=1 socket=$HOME/.local/run/pulse/native
load-module module-null-sink sink_name=meeting_sink sink_properties=device.description=MeetingSink
load-module module-null-sink sink_name=mic_null sink_properties=device.description=MutedMic
set-default-sink meeting_sink
set-default-source mic_null.monitor
EOF

cat >"$PA_DIR/env.sh" <<'EOF'
# 由 scripts/vm_setup.sh 產生；source 後可用 pulseaudio / pactl / parec / playwright
export PA_ROOT="$HOME/.local/pa/root"
export EXTRA_ROOT="$HOME/.local/usr-debs/root"
export PA_MOD_DIR="$(find "$PA_ROOT/usr/lib" -maxdepth 2 -type d -path '*/pulse-*/modules' 2>/dev/null | head -n 1)"
export PATH="$PA_ROOT/usr/bin:$HOME/.local/opt/class-capture-venv/bin:$HOME/.local/bin:$PATH"
_ldp=""
# 模組目錄也要進 LD_LIBRARY_PATH（內含 libprotocol-native.so 等私有庫）
for _d in "$PA_ROOT/usr/lib/x86_64-linux-gnu" "$PA_ROOT/usr/lib/x86_64-linux-gnu/pulseaudio" "$PA_MOD_DIR" \
          "$EXTRA_ROOT/usr/lib/x86_64-linux-gnu"; do
  [ -d "$_d" ] && _ldp="$_ldp:$_d"
done
export LD_LIBRARY_PATH="${_ldp#:}${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
unset _ldp _d
export PULSE_RUNTIME_PATH="$HOME/.local/run/pulse"
export PULSE_STATE_PATH="$HOME/.local/run/pulse/state"
export PULSE_SERVER="unix:$PULSE_RUNTIME_PATH/native"
export PULSE_COOKIE="$HOME/.local/run/pulse/cookie"
export PULSE_SINK="meeting_sink"
EOF

# 若系統自帶 pulseaudio，env.sh 的 PATH 仍可用（PA_ROOT 不存在則忽略）

# ---------- 5. 補 Chromium 缺的 .so（只在 ldd 報缺時） ----------
# shellcheck disable=SC1091
source "$PA_DIR/env.sh"
missing="$(ldd "$CHROME_BIN" 2>/dev/null | awk '/not found/{print $1}' | sort -u || true)"
if [ -n "$missing" ]; then
  log "Chromium 缺 .so：$(echo $missing | tr '\n' ' ')"
  # 以 libname → 套件名的常見對照（Ubuntu 24.04 noble）；其餘請手動補
  declare -A MAP=(
    [libnss3.so]=libnss3 [libnssutil3.so]=libnss3 [libsmime3.so]=libnss3 [libnspr4.so]=libnspr4
    [libatk-1.0.so.0]=libatk1.0-0t64 [libatk-bridge-2.0.so.0]=libatk-bridge2.0-0t64
    [libcups.so.2]=libcups2t64 [libdrm.so.2]=libdrm2 [libxkbcommon.so.0]=libxkbcommon0
    [libXcomposite.so.1]=libxcomposite1 [libXdamage.so.1]=libxdamage1 [libXfixes.so.3]=libxfixes3
    [libXrandr.so.2]=libxrandr2 [libgbm.so.1]=libgbm1 [libasound.so.2]=libasound2t64
    [libpango-1.0.so.0]=libpango-1.0-0 [libcairo.so.2]=libcairo2 [libatspi.so.0]=libatspi2.0-0t64
    [libX11.so.6]=libx11-6 [libXext.so.6]=libxext6 [libxcb.so.1]=libxcb1
  )
  want=""
  for l in $missing; do
    if [ -n "${MAP[$l]:-}" ]; then want="$want ${MAP[$l]}"; else log "未知缺口：$l（請手動補）"; fi
  done
  # shellcheck disable=SC2086
  [ -n "$want" ] && apt_fetch_extract "$EXTRA_ROOT" $want
  # 重新載入 env 讓 LD_LIBRARY_PATH 納入新目錄
  source "$PA_DIR/env.sh"
  still="$(ldd "$CHROME_BIN" 2>/dev/null | awk '/not found/{print $1}' | sort -u || true)"
  [ -z "$still" ] || { log "仍缺：$still"; exit 1; }
fi

# ---------- 6. 摘要 ----------
log "完成"
log "Chromium : $CHROME_BIN"
log "pulseaudio: $(command -v pulseaudio || echo 未找到)"
log "env 檔    : $PA_DIR/env.sh（使用前 source）"
