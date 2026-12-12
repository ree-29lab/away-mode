#!/bin/bash
# 自测「上膛期间合盖要锁屏」这条：合盖看守认不认盖子、会不会重复锁、收工会不会退。
#
#   ./tools/自测-合盖锁屏.sh
#
# 为什么专门测：上膛会把 `disablesleep` 打开，而 macOS 是"睡下去的时候顺带锁屏"的 ——
# 合盖不再睡了，也就不会锁。于是盖子合上、屏幕物理熄灭，会话却还是开着的，
# 掀开盖子直接就是桌面。这是安全问题，不能靠"看起来对"。
#
# 全程用假的 ioreg / pmset，锁屏动作换成打印（AWAY_LOCK_MODE=fake），不会真锁你的屏幕。

set -uo pipefail

PROJECT="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d -t awaylid)"
trap 'rm -rf "$TMP"' EXIT

pass=0
fail=0
ok() { printf '  \033[32m✓\033[0m %s\n' "$*"; pass=$((pass + 1)); }
bad() { printf '  \033[31m✗\033[0m %s\n' "$*"; fail=$((fail + 1)); }

D="$TMP/w"
mkdir -p "$D/bin" "$D/fakebin" "$D/.away"
cp "$PROJECT/bin/预启动" "$D/bin/预启动"
cp "$PROJECT/bin/_state.py" "$D/bin/_state.py"
cp "$PROJECT/config.json" "$D/config.json"
chmod +x "$D/bin/预启动"
sed -i '' "s|^PMSET=/usr/bin/pmset$|PMSET=$D/fake-pmset|" "$D/bin/预启动"
sed -i '' "s|^GUARD_PLIST=.*$|GUARD_PLIST=\"$D/no-guard.plist\"|" "$D/bin/预启动"

printf '#!/bin/bash\nexit 0\n' >"$D/fake-pmset"
chmod +x "$D/fake-pmset"

# 假的盖子传感器：读 $D/lid 里的 Yes/No
printf '#!/bin/bash\nprintf "  |   \\"AppleClamshellState\\" = %%s\\n" "$(cat %s/lid 2>/dev/null || echo No)"\n' "$D" \
  >"$D/fakebin/ioreg"
chmod +x "$D/fakebin/ioreg"

echo "No" >"$D/lid"

# source 用的纯净副本（砍掉末尾分发，免得一 source 就跑 TUI）
awk '/^case "\$\{1:-tui\}" in/{exit} {print}' "$D/bin/预启动" >"$D/bin/lib.sh"

# ---------------- 1) 盖子判定本身
echo
echo "1) 盖子判定（ioreg 的 AppleClamshellState）"
closed="$(
  cd "$D" && PATH="$D/fakebin:$PATH" /bin/bash -c '
    set -uo pipefail
    source ./bin/lib.sh 2>/dev/null
    lid_closed && echo closed || echo open
  ' 2>/dev/null
)"
[[ $closed == open ]] && ok "盖子开着时判成 open" || bad "盖子开着却判成 $closed"

echo "Yes" >"$D/lid"
closed="$(
  cd "$D" && PATH="$D/fakebin:$PATH" /bin/bash -c '
    set -uo pipefail
    source ./bin/lib.sh 2>/dev/null
    lid_closed && echo closed || echo open
  ' 2>/dev/null
)"
[[ $closed == closed ]] && ok "盖子合上时判成 closed" || bad "盖子合上却判成 $closed"

# ---------------- 2) 看守真的会锁：合上一次锁一次，掀开再合再锁
echo
echo "2) 合盖看守：合一次锁一次，掀开后再合要再锁一次"
echo "No" >"$D/lid"
python3 "$D/bin/_state.py" init "$D/.away/armed.json" 600 false >/dev/null
PATH="$D/fakebin:$PATH" AWAY_LOCK_MODE=fake /bin/bash "$D/bin/预启动" lidwatch >"$D/watch.log" 2>&1 &
WPID=$!
sleep 3

if grep -q "合盖看守启动" "$D/.away/guard.log" 2>/dev/null; then
  ok "看守起来了"
else
  bad "看守没起来：$(tail -3 "$D/watch.log" 2>/dev/null)"
fi
grep -q "检测到合盖" "$D/.away/guard.log" 2>/dev/null \
  && bad "盖子开着就锁了（不该）" || ok "盖子开着时不锁"

echo "Yes" >"$D/lid"
sleep 3
n1="$(grep -c '\[fake\] 锁屏' "$D/.away/guard.log" 2>/dev/null || echo 0)"
[[ ${n1:-0} -ge 1 ]] && ok "合盖后锁了一次（${n1} 次）" || bad "合盖后没有锁"

sleep 3
n2="$(grep -c '\[fake\] 锁屏' "$D/.away/guard.log" 2>/dev/null || echo 0)"
[[ ${n1:-0} -eq ${n2:-0} ]] && ok "一直合着不会反复锁（还是 ${n2} 次）" || bad "重复锁了：$n1 → $n2"

echo "No" >"$D/lid"
sleep 3
echo "Yes" >"$D/lid"
sleep 3
n3="$(grep -c '\[fake\] 锁屏' "$D/.away/guard.log" 2>/dev/null || echo 0)"
[[ ${n3:-0} -gt ${n2:-0} ]] && ok "掀开再合会再锁一次（${n2} → ${n3}）" || bad "第二次合盖没再锁（仍是 $n3）"

# ---------------- 3) 收工后看守要自己退
echo
echo "3) 状态文件一删，看守要自己退出（不能留一个常驻进程）"
rm -f "$D/.away/armed.json"
sleep 3
if kill -0 "$WPID" 2>/dev/null; then
  bad "看守还在跑（pid $WPID）"
  kill "$WPID" 2>/dev/null
else
  ok "看守已退出"
fi
grep -q "合盖看守退出" "$D/.away/guard.log" 2>/dev/null && ok "日志留了退出记录" || bad "没有退出记录"

# ---------------- 3.5) 看守掉了，守护要自己补起来
echo
echo "3.5) 看守掉了怎么办：守护要把它拉回来"
G="$TMP/g"
mkdir -p "$G/bin" "$G/.away"
cp "$D/bin/预启动" "$G/bin/预启动"
cp "$D/bin/_state.py" "$G/bin/_state.py"
cp "$D/config.json" "$G/config.json"
chmod +x "$G/bin/预启动"
sed -i '' "s|^PMSET=/usr/bin/pmset$|PMSET=$D/fake-pmset|" "$G/bin/预启动"
sed -i '' "s|^GUARD_PLIST=.*$|GUARD_PLIST=\"$G/no-guard.plist\"|" "$G/bin/预启动"
# 去掉"必须是 root"那道门（自测当然不是 root 跑的），其余逻辑原样
sed -i '' 's|if \[\[ \$EUID -ne 0 \]\]; then|if false; then|' "$G/bin/预启动"

python3 "$G/bin/_state.py" init "$G/.away/armed.json" 600 false >/dev/null
echo "No" >"$D/lid"
PATH="$D/fakebin:$PATH" AWAY_LOCK_MODE=fake /bin/bash "$G/bin/预启动" guard >>"$G/guard.out" 2>&1
sleep 2
if [[ -f "$G/.away/lid-watch.pid" ]] && kill -0 "$(cat "$G/.away/lid-watch.pid" 2>/dev/null)" 2>/dev/null; then
  ok "守护把看守拉起来了（pid $(cat "$G/.away/lid-watch.pid")）"
  kill "$(cat "$G/.away/lid-watch.pid")" 2>/dev/null
else
  bad "守护没把看守拉起来：$(tail -3 "$G/guard.out" 2>/dev/null)"
fi
grep -q "重新拉起" "$G/.away/guard.log" 2>/dev/null && ok "日志记下了这次重拉" || bad "日志没记"

# ---------------- 4) 上膛里真的会起看守、收工真的会停
echo
echo "4) 接线检查"
awk '/^cmd_on\(\)/,/^}/' "$PROJECT/bin/预启动" | grep -q "lidwatch" \
  && ok "上膛（cmd_on）里会起看守" || bad "cmd_on 里没起看守"
awk '/^destroy\(\)/,/^}/' "$PROJECT/bin/预启动" | grep -q "stop_lidwatch" \
  && ok "收工（destroy）里会停看守" || bad "destroy 里没停看守"
grep -q "SACLockScreenImmediate" "$PROJECT/bin/预启动" \
  && ok "锁屏用的是真锁（login.framework）而不是只熄屏" || bad "没有真锁手段"

echo
if (( fail == 0 )); then
  printf '\033[32m全过：%d 项\033[0m\n' "$pass"
  exit 0
fi
printf '\033[31m失败 %d 项（通过 %d 项）\033[0m\n' "$fail" "$pass"
exit 1
