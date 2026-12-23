#!/bin/sh
# One-step install for pronunciation-coach (macOS, Apple Silicon).
#
#   curl -fsSL https://raw.githubusercontent.com/NowOrNeverDG/pronunciation-coach/main/install.sh | sh
#   # or, from a checkout:
#   ./install.sh
#
# What it does (nothing needs sudo, nothing outside your home folder):
#   1. installs uv (Python package manager) to ~/.local/bin if missing
#   2. installs the `coach` command with its own Python 3.12, isolated from the system
#   3. downloads the speech models (~1.7 GB, resumable) to ~/.pronunciation-coach/models
#   4. adds ~/.local/bin to your shell PATH (uv tool update-shell) and runs
#      `coach doctor` to check microphone / screen permissions
#
# Uninstall:  uv tool uninstall pronunciation-coach && rm -rf ~/.pronunciation-coach
set -eu

REPO="${COACH_REPO:-https://github.com/NowOrNeverDG/pronunciation-coach}"
BRANCH="${COACH_BRANCH:-main}"
DATA="$HOME/.pronunciation-coach"

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
info() { printf '  %s\n' "$*"; }
fail() { printf '\033[91m✗ %s\033[0m\n' "$*" >&2; exit 1; }

bold "安装 pronunciation-coach（读屏纠音教练）"

# ---------------------------------------------------------------- 1. machine
[ "$(uname -s)" = "Darwin" ] || fail "目前只支持 macOS"
[ "$(uname -m)" = "arm64" ] || fail "目前只支持 Apple 芯片（M1 及以后）的 Mac"

# ---------------------------------------------------------------- 2. uv
ORIG_PATH="$PATH"     # the PATH new terminals will have, before we add to it
export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
    bold "[1/4] 安装 uv"
    curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh >/dev/null \
        || fail "uv 安装失败，请检查网络后重试"
else
    bold "[1/4] uv 已安装"
fi

# ---------------------------------------------------------------- 3. source
SCRIPT_DIR=""
case "$0" in
    */install.sh) SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd) ;;
esac
if [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/pyproject.toml" ] && grep -q 'name = "pronunciation-coach"' "$SCRIPT_DIR/pyproject.toml"; then
    SRC="$SCRIPT_DIR"
    info "使用本地代码：$SRC"
else
    case "$REPO" in *OWNER*) fail "还没有设置下载地址（COACH_REPO）。请从代码目录运行 ./install.sh" ;; esac
    SRC="$DATA/src"
    info "下载代码：$REPO"
    rm -rf "$SRC.tmp" && mkdir -p "$SRC.tmp"
    curl -fsSL "$REPO/archive/refs/heads/$BRANCH.tar.gz" | tar -xz -C "$SRC.tmp" --strip-components 1 \
        || fail "代码下载失败，请检查网络后重试"
    rm -rf "$SRC" && mv "$SRC.tmp" "$SRC"
fi

# ---------------------------------------------------------------- 4. python packages
bold "[2/4] 安装程序（首次约需下载 500 MB 依赖，视网速需要几分钟）"
export UV_HTTP_TIMEOUT="${UV_HTTP_TIMEOUT:-600}"
# PyPI is often slow or blocked from mainland China: fall back to a mirror.
if [ -z "${UV_DEFAULT_INDEX:-}" ] && [ -z "${UV_INDEX_URL:-}" ]; then
    if ! curl -sSfI -m 8 -o /dev/null https://pypi.org/simple/pip/ 2>/dev/null; then
        export UV_DEFAULT_INDEX="https://pypi.tuna.tsinghua.edu.cn/simple"
        info "pypi.org 连接不畅，改用清华镜像"
    fi
fi
ok=0
for i in 1 2 3; do
    if uv tool install --quiet --force --python 3.12 "$SRC"; then ok=1; break; fi
    info "网络中断，重试（$i/3）……"; sleep 3
done
[ "$ok" = 1 ] || fail "依赖安装失败。可以重新运行本脚本，已下载的部分会复用"
COACH="$(uv tool dir --bin)/coach"
[ -x "$COACH" ] || fail "没有找到 coach 命令（$COACH）"

# ---------------------------------------------------------------- 5. models
bold "[3/4] 准备语音模型"
mkdir -p "$DATA/models"
# A development checkout may already have them: clone instead of downloading
# again (APFS clones are instant and take no extra space).
if [ -d "$SRC/models" ]; then
    for m in "$SRC"/models/*/; do
        name=$(basename "$m")
        [ -e "$DATA/models/$name" ] || cp -cR "$m" "$DATA/models/$name" 2>/dev/null || cp -R "$m" "$DATA/models/$name"
    done
fi
"$COACH" download || fail "模型下载未完成。重新运行 coach download 会从断点继续"

# ---------------------------------------------------------------- 6. PATH + check
bold "[4/4] 检查运行环境"
# Make `coach` available in new terminals (adds ~/.local/bin to the shell's PATH
# in ~/.zshrc if it isn't there yet).
# (Run with the original PATH: otherwise uv sees the directory already on PATH
# and skips writing it to the shell config.)
UV_BIN=$(command -v uv)
PATH="$ORIG_PATH" "$UV_BIN" tool update-shell >/dev/null 2>&1 || true
"$COACH" doctor || true

echo
bold "✓ 安装完成"
info "打开一个新的终端窗口，然后运行："
info "  coach listen     开始朗读（第一次会问 3 个小问题）"
info "  coach profile    查看你的发音画像"
info "  coach doctor     检查权限和模型"
info "第一次运行时，macOS 会请求麦克风和屏幕录制权限，请允许。"
