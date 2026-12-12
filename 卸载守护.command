#!/bin/bash
# 卸载预启动的 root 守护。卸掉之后「上膛」照样能用，只是到期不会自动销毁，
# 需要你自己跑 `./bin/预启动 off`。

set -uo pipefail

LABEL="com.ree.away-guard"
DST="/Library/LaunchDaemons/$LABEL.plist"
HERE="$(cd "$(dirname "$0")" && pwd)"

say() { printf '%s\n' "$*"; }

if [[ ! -f $DST ]]; then
  say "本来就没装，不用卸。"
  exit 0
fi

say "下面要动 /Library/LaunchDaemons/，需要一次管理员密码："
sudo launchctl bootout "system/$LABEL" >/dev/null 2>&1 || sudo launchctl unload -w "$DST" >/dev/null 2>&1 || true
sudo rm -f "$DST" || { say "✗ 删除失败"; exit 1; }

say "✓ 已卸载：$LABEL"
say ""
say "提醒：如果这台机器现在还在上膛状态（系统睡眠是关的），建议顺手跑一次"
say "      $HERE/bin/预启动 off"
