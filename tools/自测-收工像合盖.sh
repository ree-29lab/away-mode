#!/bin/bash
# 自测「到期销毁 = 真正合盖」这条逻辑的两条分支，不用真把机器睡掉。
#
#   ./tools/自测-收工像合盖.sh
#
# 做法：拷一份主程序到临时目录，把 PMSET 换成一个假的 pmset：
#   分支 A：假 pmset 执行 sleepnow 时 sleep 6 秒 —— 模拟「系统挂起、脚本被一起冻结」
#           → 应当判成"已进入睡眠"
#   分支 B：假 pmset 立刻返回，并且伪造一个按住机器的进程
#           → 应当判成"没能睡下"并点名告警
#
# 两条都过才返回 0。

set -uo pipefail

PROJECT="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d -t awaylid)"
trap 'rm -rf "$TMP"' EXIT

pass=0
fail=0
ok() { printf '  \033[32m✓\033[0m %s\n' "$*"; pass=$((pass + 1)); }
bad() { printf '  \033[31m✗\033[0m %s\n' "$*"; fail=$((fail + 1)); }

# 造一份可独立运行的副本
build_copy() {
  local dir="$1"
  mkdir -p "$dir/bin"
  cp "$PROJECT/bin/预启动" "$dir/bin/预启动"
  cp "$PROJECT/bin/_state.py" "$dir/bin/_state.py"
  cp "$PROJECT/config.json" "$dir/config.json"
  chmod +x "$dir/bin/预启动"
  # 把 PMSET 指到假实现
  sed -i '' "s|^PMSET=/usr/bin/pmset$|PMSET=$dir/fake-pmset|" "$dir/bin/预启动"
  # 真实机器上守护是装了的，不复位就会被"交给守护"那条分支提前 return，
  # 测不到真正的销毁逻辑。这里指向一个不存在的路径。
  sed -i '' "s|^GUARD_PLIST=.*$|GUARD_PLIST=\"$dir/no-guard.plist\"|" "$dir/bin/预启动"
}

# ---------------- 分支 A：真的睡下去了 ----------------
echo
echo "分支 A：sleepnow 时系统挂起 6 秒（模拟真的睡了）"
A="$TMP/a"
build_copy "$A"
cat >"$A/fake-pmset" <<'FAKE'
#!/bin/bash
case "$*" in
  *sleepnow*) sleep 6; exit 0 ;;            # 模拟被冻结 6 秒
  *displaysleepnow*) exit 0 ;;
  -g*) echo " SleepDisabled		0" ;;
  *assertions*) echo "Assertion status system-wide:
   PreventUserIdleSystemSleep    0
Listed by owning process:" ;;
  *) exit 0 ;;
esac
FAKE
chmod +x "$A/fake-pmset"
mkdir -p "$A/.away"
python3 "$A/bin/_state.py" init "$A/.away/armed.json" 60 true >/dev/null
touch "$A/.away/we-set-sleep"

"$A/bin/预启动" off --sleep >"$A/out.txt" 2>&1
if grep -q "已进入睡眠" "$A/.away/guard.log" 2>/dev/null; then
  ok "判成「已进入睡眠」，日志：$(grep -o '已进入睡眠.*' "$A/.away/guard.log" | tail -1)"
else
  bad "没有判成已进入睡眠"; sed 's/^/      /' "$A/.away/guard.log" 2>/dev/null | tail -5
fi
[[ -f "$A/.away/armed.json" ]] && bad "armed.json 没被清掉" || ok "状态文件已清理"

# ---------------- 分支 B：被按住了，没睡成 ----------------
echo
echo "分支 B：有程序按住机器，sleepnow 立刻返回（没睡成）"
B="$TMP/b"
build_copy "$B"
cat >"$B/fake-pmset" <<'FAKE'
#!/bin/bash
case "$*" in
  *sleepnow*) exit 0 ;;                     # 立刻返回 = 没睡成
  *displaysleepnow*) exit 0 ;;
  -g*)
    if [ "$2" = "assertions" ]; then
      cat <<OUT
Assertion status system-wide:
   PreventUserIdleSystemSleep    1
Listed by owning process:
   pid 410(coreaudiod): [0x1] 09:04:01 PreventUserIdleSystemSleep named: "built-in speaker playing"
   pid 63133(caffeinate): [0x2] 00:01:00 PreventUserIdleSystemSleep named: "caffeinate"
OUT
    else
      echo " SleepDisabled		0"
    fi
    ;;
  *) exit 0 ;;
esac
FAKE
chmod +x "$B/fake-pmset"
mkdir -p "$B/.away"
python3 "$B/bin/_state.py" init "$B/.away/armed.json" 60 true >/dev/null
touch "$B/.away/we-set-sleep"

"$B/bin/预启动" off --sleep >"$B/out.txt" 2>&1
if grep -q "没能睡下" "$B/.away/guard.log" 2>/dev/null; then
  ok "判成「没能睡下」"
else
  bad "没有判成没能睡下"; sed 's/^/      /' "$B/.away/guard.log" 2>/dev/null | tail -5
fi
if grep -q "coreaudiod" "$B/.away/guard.log" 2>/dev/null; then
  ok "点名了按住机器的进程，且排除了自己的 caffeinate"
else
  bad "没有点名 coreaudiod"; sed 's/^/      /' "$B/.away/guard.log" 2>/dev/null | tail -5
fi
grep -q "caffeinate$" "$B/.away/guard.log" 2>/dev/null && bad "把自己 caffeinate 也点名了" || ok "没有误报 caffeinate"

# ---------------- 分支 C：手动 off 不该把屏幕睡掉 ----------------
echo
echo "分支 C：手动 off（不带 --sleep）不应主动睡"
C="$TMP/c"
build_copy "$C"
cat >"$C/fake-pmset" <<'FAKE'
#!/bin/bash
echo "$*" >> "${0%/*}/calls.txt"
case "$*" in
  -g*) echo " SleepDisabled		0" ;;
  *assertions*) echo "Listed by owning process:" ;;
  *) exit 0 ;;
esac
FAKE
chmod +x "$C/fake-pmset"
mkdir -p "$C/.away"
python3 "$C/bin/_state.py" init "$C/.away/armed.json" 60 true >/dev/null
touch "$C/.away/we-set-sleep"
"$C/bin/预启动" off >/dev/null 2>&1
if grep -q "sleepnow" "$C/calls.txt" 2>/dev/null; then
  bad "手动 off 竟然发出了 sleepnow"
else
  ok "手动 off 没有发 sleepnow（人还在机器前，不该突然黑屏）"
fi
[[ -f "$C/.away/armed.json" ]] && bad "armed.json 没清掉" || ok "状态已清理"

echo
if (( fail == 0 )); then
  printf '\033[32m✓ 全部通过（%d 项）\033[0m\n' "$pass"
  exit 0
fi
printf '\033[31m✗ %d 项不通过\033[0m\n' "$fail"
exit 1
