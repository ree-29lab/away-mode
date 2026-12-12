#!/bin/bash
# 自测「谁在按住整机睡眠」这条判定：哪些该报警，哪些只是看着吓人。
#
#   ./tools/自测-睡眠阻塞识别.sh
#
# 为什么专门测这个：2026-12-12 窗口里弹出一行红字「整机睡眠被 powerd 按住」，
# 用户看不懂 —— 其实 powerd 是因为屏幕亮着才持有那条断言，熄屏就放，属于正常。
# 同一台机器上同时还有 runningboardd、sharingd 那种几秒钟的临时断言。
# 真该报警的只有"按住很久的"（放音、下载、投屏），也就是上次把电量耗到 1% 的那一类。
#
# 做法：把 PMSET 指向假实现，喂几组典型的 pmset -g assertions 文本，看出口是什么。

set -uo pipefail

PROJECT="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d -t awaysb)"
trap 'rm -rf "$TMP"' EXIT

pass=0
fail=0
ok() { printf '  \033[32m✓\033[0m %s\n' "$*"; pass=$((pass + 1)); }
bad() { printf '  \033[31m✗\033[0m %s\n' "$*"; fail=$((fail + 1)); }

# 造一份副本，PMSET 换成"把喂进来的文本原样吐出去"的假实现
build_copy() {
  local dir="$1"
  mkdir -p "$dir/bin"
  cp "$PROJECT/bin/预启动" "$dir/bin/预启动"
  cp "$PROJECT/bin/_state.py" "$dir/bin/_state.py"
  cp "$PROJECT/config.json" "$dir/config.json"
  chmod +x "$dir/bin/预启动"
  sed -i '' "s|^PMSET=/usr/bin/pmset$|PMSET=$dir/fake-pmset|" "$dir/bin/预启动"
  sed -i '' "s|^GUARD_PLIST=.*$|GUARD_PLIST=\"$dir/no-guard.plist\"|" "$dir/bin/预启动"
  cat >"$dir/fake-pmset" <<'FAKE'
#!/bin/bash
# 只负责把 fixtures 里的文本吐出来
cat "${0%/*}/fixtures.txt"
FAKE
  chmod +x "$dir/fake-pmset"
  # 只留函数定义，砍掉末尾那个按 $1 分发的 case —— 否则 source 进来会直接跑 TUI
  awk '/^case "\$\{1:-tui\}" in/{exit} {print}' "$dir/bin/预启动" >"$dir/bin/lib.sh"
}

D="$TMP/m"
build_copy "$D"

# 在副本里取某个函数的输出
call() {
  ( cd "$D" && /bin/bash -c 'source ./bin/lib.sh 2>/dev/null; '"$1" ) 2>/dev/null
}

check() {  # check "说明" 期望 实际
  local label="$1" want="$2" got="$3"
  if [[ "$got" == "$want" ]]; then
    ok "${label} → ${got:-（空）}"
  else
    bad "${label}：期望「${want}」，实际「${got}」"
  fi
}

# ---------------- 情形 1：屏幕亮着（powerd）+ 几秒钟的临时断言
echo
echo "情形 1：powerd 因屏幕亮着 + runningboardd 刚动过（都是正常噪音）"
cat >"$D/fixtures.txt" <<'OUT'
Assertion status system-wide:
   PreventUserIdleSystemSleep     1
Listed by owning process:
   pid 411(WindowServer): [0x1] 00:00:01 UserIsActive named: "com.apple.iohideventsystem.queue.tickle"
   pid 659(sharingd): [0x2] 00:01:32 PreventUserIdleSystemSleep named: "Handoff"
   pid 344(powerd): [0x3] 00:07:59 PreventUserIdleSystemSleep named: "Powerd - Prevent sleep while display is on"
   pid 344(powerd): [0x4] 00:07:59 UserIsActive named: "com.apple.powermanagement.kernel.useractive"
OUT
check "真按住（报警用）" "" "$(call 'sleep_blockers')"
# powerd 与 sharingd（1 分 32 秒 < 5 分）都应落在 soft 里
check "解释项（soft）" "sharingd（1 分）、powerd（屏幕亮着）" "$(call 'sleep_blockers_soft')"

# ---------------- 情形 2：真有人按了 2 小时（上次耗干电量的那一类）
echo
echo "情形 2：coreaudiod 按了 2 小时 8 分（放音没停 —— 该报警的那一类）"
cat >"$D/fixtures.txt" <<'OUT'
Listed by owning process:
   pid 410(coreaudiod): [0x1] 02:08:31 PreventUserIdleSystemSleep named: "BuiltInSpeakerDevice.context.preventuseridlesleep"
   pid 344(powerd): [0x2] 00:07:59 PreventUserIdleSystemSleep named: "Powerd - Prevent sleep while display is on"
OUT
check "真按住" "coreaudiod（已按住 2 小时 8 分）" "$(call 'sleep_blockers')"
check "解释项不该再提 coreaudiod" "powerd（屏幕亮着）" "$(call 'sleep_blockers_soft')"

# ---------------- 情形 3：还没到 5 分钟的，先不报警
echo
echo "情形 3：只有按住 2 分钟的（还不到报警门槛）"
cat >"$D/fixtures.txt" <<'OUT'
Listed by owning process:
   pid 501(IINA): [0x1] 00:02:00 PreventUserIdleSystemSleep named: "playing video"
OUT
check "真按住（5 分钟门槛内不报）" "" "$(call 'sleep_blockers')"
check "门槛调到 60 秒就该报" "IINA（已按住 2 分）" "$(call 'sleep_blockers 60')"

# ---------------- 情形 4：caffeinate 与自己无关，永远不点名
echo
echo "情形 4：caffeinate 自己持有的不算（那是上膛时我们自己开的双保险）"
cat >"$D/fixtures.txt" <<'OUT'
Listed by owning process:
   pid 63133(caffeinate): [0x1] 03:00:00 PreventUserIdleSystemSleep named: "caffeinate"
OUT
check "真按住" "" "$(call 'sleep_blockers 0')"
check "解释项" "" "$(call 'sleep_blockers_soft')"

# ---------------- 情形 5：空输出、没有断言时不能报错
echo
echo "情形 5：没有任何断言"
printf 'Assertion status system-wide:\n   PreventUserIdleSystemSleep     0\n' >"$D/fixtures.txt"
check "真按住" "" "$(call 'sleep_blockers')"
check "解释项" "" "$(call 'sleep_blockers_soft')"

# ---------------- 情形 6：真机器上跑一次，确认不把 powerd 当凶手
echo
echo "情形 6：本机实况（不碰任何设置，只读）"
REAL="$("$PROJECT/bin/预启动" json | /usr/bin/python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["sleepBlockers"] + "|" + d["sleepBlockersSoft"])')"
real_hard="${REAL%%|*}"
real_soft="${REAL##*|}"
if [[ "$real_hard" == *powerd* ]]; then
  bad "本机的报障项里混进了 powerd：${real_hard}"
else
  ok "报障项里没有 powerd（当前：${real_hard:-空}）"
fi
ok "解释项：${real_soft:-空}"

echo
if (( fail == 0 )); then
  printf '\033[32m全过：%d 项\033[0m\n' "$pass"
  exit 0
fi
printf '\033[31m失败 %d 项（通过 %d 项）\033[0m\n' "$fail" "$pass"
exit 1
