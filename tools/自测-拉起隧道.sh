#!/bin/bash
# 自测「上膛时把 Tailscale 一起打开」这条：三种"关掉"要分别救得回来。
#
#   ./tools/自测-拉起隧道.sh
#
# 为什么专门测这个：原来上膛时只做了一句 `tailscale up`。如果 Tailscale 是
# **整个 App 退出**的状态，up 根本没处下手，脚本小声一句"跳过"就继续上膛了 ——
# 窗口开着、手机却连不进来。所以要覆盖：
#   情形 A：本来就在线              → 什么都不碰
#   情形 B：App 整个退出了          → 先拉起 App，再 up，最后确认在线
#   情形 C：up 也救不回来           → 明确失败（不能假装上膛成功）
#   情形 D：要重新登录（NeedsLogin）→ 失败，并说清楚"这一步脚本替不了"
#
# 全程用假的 tailscale / open，不碰真实隧道。

set -uo pipefail

PROJECT="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d -t awayts)"
trap 'rm -rf "$TMP"' EXIT

pass=0
fail=0
ok() { printf '  \033[32m✓\033[0m %s\n' "$*"; pass=$((pass + 1)); }
bad() { printf '  \033[31m✗\033[0m %s\n' "$*"; fail=$((fail + 1)); }

D="$TMP/t"
mkdir -p "$D/bin" "$D/fakebin" "$D/Fake.app"
cp "$PROJECT/bin/预启动" "$D/bin/预启动"
cp "$PROJECT/bin/_state.py" "$D/bin/_state.py"
cp "$PROJECT/config.json" "$D/config.json"
chmod +x "$D/bin/预启动"
# 只留函数定义，砍掉末尾那个按 $1 分发的 case —— 否则 source 进来会直接跑 TUI
awk '/^case "\$\{1:-tui\}" in/{exit} {print}' "$D/bin/预启动" >"$D/bin/lib.sh"

# 假 pmset（source lib 时不会用到，但有些函数会顺手调，给个空实现免得报错）
printf '#!/bin/bash\nexit 0\n' >"$D/fake-pmset"
chmod +x "$D/fake-pmset"
sed -i '' "s|^PMSET=/usr/bin/pmset$|PMSET=$D/fake-pmset|" "$D/bin/lib.sh"
sed -i '' "s|^GUARD_PLIST=.*$|GUARD_PLIST=\"$D/no-guard.plist\"|" "$D/bin/lib.sh"
# 把 tailscaleBin 指到假实现
/usr/bin/python3 - "$D/config.json" "$D/fake-tailscale" <<'PY'
import json, sys
path, binpath = sys.argv[1], sys.argv[2]
data = json.load(open(path))
data["tailscaleBin"] = binpath
json.dump(data, open(path, "w"), ensure_ascii=False, indent=2)
PY

# ---- 假 tailscale：一个只有三种状态的状态机
#      dead      = 后台进程都没了（status --json 直接失败）
#      offline   = 进程在，没连上
#      online    = 连上了
#      needslogin= 要重新登录
cat >"$D/fake-tailscale" <<'FAKE'
#!/bin/bash
D="${0%/*}"
state="$(cat "$D/fake-state" 2>/dev/null || echo dead)"
case "$*" in
  "status --json")
    case "$state" in
      online)    printf '{"BackendState":"Running","Self":{"Online":true},"Peer":{}}\n' ;;
      offline)   printf '{"BackendState":"Running","Self":{"Online":false},"Peer":{}}\n' ;;
      needslogin) printf '{"BackendState":"NeedsLogin","Self":{"Online":false},"Peer":{}}\n' ;;
      *) echo "failed to connect to local tailscaled" >&2; exit 1 ;;
    esac
    ;;
  *up*)
    echo "up $*" >>"$D/fake-calls"
    if [[ -f $D/up-works ]]; then
      echo online >"$D/fake-state"
    fi
    exit 0
    ;;
  *) exit 0 ;;
esac
FAKE
chmod +x "$D/fake-tailscale"

# ---- 假 open：模拟"把 App 拉起来"= 后台进程起来了（变成 offline，还没连上）
cat >"$D/fakebin/open" <<FAKE
#!/bin/bash
echo "open \$*" >>"$D/fake-calls"
echo offline >"$D/fake-state"
exit 0
FAKE
chmod +x "$D/fakebin/open"

# 跑一次 ensure_tailscale_up，输出存到 $OUT，返回码存到 $CODE
run_case() {
  rm -f "$D/fake-calls"
  echo "$1" >"$D/fake-state"
  OUT="$(
    cd "$D" && PATH="$D/fakebin:$PATH" TAILSCALE_APP="$D/Fake.app" /bin/bash -c '
      source ./bin/lib.sh
      run_privileged() { "$@"; }      # 测试里不许弹系统密码框
      ensure_tailscale_up; echo "RC=$?"
    ' 2>&1
  )"
  CODE="$(printf '%s' "$OUT" | sed -n 's/^RC=//p' | tail -1)"
}

# ---------------- 情形 A：本来就在线
echo
echo "情形 A：Tailscale 本来就在线 —— 不该多动"
run_case online
[[ $CODE == 0 ]] && ok "判成在线（返回 0）" || bad "应当返回 0，实际 $CODE"
[[ -f "$D/fake-calls" ]] && bad "不该调用 open/up：$(cat "$D/fake-calls")" || ok "没有多余动作"

# ---------------- 情形 B：App 整个退出了
echo
echo "情形 B：App 整个退出了（status --json 都失败）—— 先拉起 App 再 up"
touch "$D/up-works"
run_case dead
[[ $CODE == 0 ]] && ok "最后救回来了（返回 0）" || bad "应当返回 0，实际 $CODE：$OUT"
grep -q '^open ' "$D/fake-calls" 2>/dev/null && ok "确实先把 App 拉起来了" || bad "没有调用 open 拉起 App"
grep -q 'up .*--accept-dns=false' "$D/fake-calls" 2>/dev/null \
  && ok "拉起之后才 up（且带 --accept-dns=false，不接管 DNS）" \
  || bad "没有带 --accept-dns=false 的 up：$(cat "$D/fake-calls" 2>/dev/null)"
[[ "$(cat "$D/fake-state")" == online ]] && ok "最终状态是在线" || bad "最终状态不是在线"

# ---------------- 情形 C：up 也救不回来
echo
echo "情形 C：进程在，但 up 也连不上 —— 必须明确失败，不能假装成功"
rm -f "$D/up-works"
run_case offline
[[ $CODE == 1 ]] && ok "判成失败（返回 1）" || bad "应当返回 1，实际 $CODE"
printf '%s' "$OUT" | grep -q "拉不起来" && ok "说清楚了是拉不起来" || bad "没有说明失败原因：$OUT"

# ---------------- 情形 D：要重新登录
echo
echo "情形 D：NeedsLogin —— 脚本替不了这一步，得让人去点登录"
run_case needslogin
[[ $CODE == 1 ]] && ok "判成失败（返回 1）" || bad "应当返回 1，实际 $CODE"
printf '%s' "$OUT" | grep -q "重新登录" && ok "提示了「要重新登录」" || bad "没有提示重新登录：$OUT"

# ---------------- 情形 E：上膛里真的接上了（不是死代码）
echo
echo "情形 E：cmd_on 里确实调用 ensure_tailscale_up（不是只写了没接）"
if grep -q 'ensure_tailscale_up' "$PROJECT/bin/预启动" \
   && awk '/^cmd_on\(\)/,/^}/' "$PROJECT/bin/预启动" | grep -q 'ensure_tailscale_up'; then
  ok "cmd_on 里接上了"
else
  bad "cmd_on 里没有调用 ensure_tailscale_up"
fi

echo
if (( fail == 0 )); then
  printf '\033[32m全过：%d 项\033[0m\n' "$pass"
  exit 0
fi
printf '\033[31m失败 %d 项（通过 %d 项）\033[0m\n' "$fail" "$pass"
exit 1
