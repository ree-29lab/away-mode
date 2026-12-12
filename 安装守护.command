#!/bin/bash
# 安装预启动的 root 守护（一次性，需要管理员密码）。
#
# 装完之后：到点自动销毁不需要你记得，也不需要密码。
# 不想装了：双击「卸载守护.command」，一条命令撤干净。

set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$HERE/daemons/com.ree.away-guard.plist"
LABEL="com.ree.away-guard"
DST="/Library/LaunchDaemons/$LABEL.plist"

say() { printf '%s\n' "$*"; }
die() { printf '✗ %s\n' "$*" >&2; exit 1; }

[[ -f $SRC ]] || die "找不到模板：$SRC"
[[ -x "$HERE/bin/预启动" ]] || die "找不到主程序：$HERE/bin/预启动"

TMP="$(mktemp -t away-guard)"
trap 'rm -f "$TMP"' EXIT

# 把占位符换成真实路径
sed -e "s|__PROJECT_DIR__|$HERE|g" -e "s|__HOME__|$HOME|g" "$SRC" >"$TMP"

say "检查 plist 语法："
plutil -lint "$TMP" || die "plist 语法不对"

mkdir -p "$HERE/.away"

say ""
say "下面要写进 /Library/LaunchDaemons/，需要一次管理员密码："
sudo cp "$TMP" "$DST" || die "复制失败"
sudo chown root:wheel "$DST"
sudo chmod 644 "$DST"

# 已经装过就先卸掉再装，避免 bootstrap 报 already loaded
sudo launchctl bootout "system/$LABEL" >/dev/null 2>&1 || true
if sudo launchctl bootstrap system "$DST" 2>/dev/null; then
  say "已加载：$LABEL"
else
  # 老系统回退
  sudo launchctl load -w "$DST" && say "已加载（load -w）：$LABEL"
fi

say ""
say "✓ 守护装好了。现在它每 60 秒看一次，到点会自动收工。"
say "  看它干了什么：tail -f $HERE/.away/guard.log"
say "  卸掉它     ：双击「卸载守护.command」"
