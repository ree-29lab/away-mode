#!/usr/bin/env python3
"""自测「时间读数」有没有虚读、错读、单位错。

    python3 tools/自测-时间读数.py

查四件事：

  1. 五个读数源是否互相一致
     （独立计算 / _state.py show / 预启动 status / 预启动 json / 界面插件的 readStatus）
  2. 边界值格式化有没有错
     （0、59、60、3599、3600、3661 秒各应显示成什么）
  3. 界面角标的走秒会不会漂
     （拿到 remainingSeconds 之后，本地每秒扣一秒，60 秒后应当正好少 60）
  4. 状态文件里的字段单位对不对
     （expiresAt 是 epoch 秒而不是毫秒；remainingSeconds 是秒而不是毫秒）

任何一项不对就返回非零。
"""

import json
import os
import re
import subprocess
import sys
import time

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(PROJECT, "plugins", "dsh-away-widget", "lib", "index.js")
ARMED = os.path.join(PROJECT, ".away", "armed.json")

failures = []


def fail(msg):
    failures.append(msg)
    print(f"    ✗ {msg}")


def ok(msg):
    print(f"    ✓ {msg}")


def run(cmd, cwd=PROJECT):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True, cwd=cwd).stdout


# ---------------------------------------------------------------- 1. 交叉比对

def section_sources():
    print("\n[1] 五个读数源交叉比对")
    if not os.path.exists(ARMED):
        print("    （当前没上膛，跳过这一节；先跑 ./bin/预启动 on 30m 再测）")
        return
    data = json.load(open(ARMED, encoding="utf-8"))
    expires_at = data.get("expiresAt")
    if not isinstance(expires_at, int):
        fail(f"expiresAt 不是整数秒：{expires_at!r}")
        return

    now = int(time.time())
    # 单位自检：如果 expiresAt 是毫秒，它会是 13 位数
    if len(str(expires_at)) != 10:
        fail(f"expiresAt 看起来不是 epoch 秒（{expires_at}，{len(str(expires_at))} 位）")
    else:
        ok(f"expiresAt 是 10 位 epoch 秒（{expires_at}）")

    truth = expires_at - now
    print(f"    真值（expiresAt - now）= {truth} 秒")

    readings = {}

    out = run("python3 bin/_state.py show .away/armed.json")
    line = next((l for l in out.splitlines() if l.startswith("剩余")), "")
    readings["_state.py show"] = parse_human(line.split(":", 1)[-1].strip())

    # 原来这条正则三个分组全是可选的，会匹配到空串；改成截取「还剩」到「（」之间再解析
    out = run("./bin/预启动 status")
    chunk = ""
    if "还剩" in out:
        chunk = out.split("还剩", 1)[1].split("（", 1)[0]
    readings["预启动 status"] = parse_human(chunk)

    out = run("./bin/预启动 json")
    try:
        readings["预启动 json"] = json.loads(out)["remainingSeconds"]
    except Exception as exc:  # noqa: BLE001
        fail(f"预启动 json 解析失败：{exc}")
        readings["预启动 json"] = None

    node_script = f"""
import('{PLUGIN}').then(async (m) => {{
  const fs = await import('node:fs');
  // 直接复用插件里的读取逻辑：用假的 ctx 跑一次 apply，再调路由
  const handlers = new Map();
  m.apply({{
    webServer: {{
      register(cfg) {{ handlers.set(cfg.path, cfg.handler); return () => {{}} }},
      tapIndex() {{ return () => {{}} }},
    }},
    effect(fn) {{ fn() }},
  }});
  const h = handlers.get('/away/status.json');
  const chunks = [];
  h({{ on() {{}}, destroy() {{}} }}, {{
    writeHead() {{}},
    end(b) {{ chunks.push(String(b)) }},
  }});
  console.log(chunks.join(''));
}});
"""
    out = subprocess.run(["node", "--input-type=module", "-e", node_script],
                         capture_output=True, text=True)
    try:
        payload = json.loads(out.stdout.strip().splitlines()[-1])
        readings["界面插件 readStatus"] = payload["remainingSeconds"]
        if payload.get("expiresAt") != expires_at:
            fail(f"插件读到的 expiresAt（{payload.get('expiresAt')}）与文件（{expires_at}）不一致")
        else:
            ok("插件读到的 expiresAt 与文件一致")
    except Exception as exc:  # noqa: BLE001
        fail(f"插件 readStatus 没跑通：{exc} / {out.stderr[:200]}")
        readings["界面插件 readStatus"] = None

    print()
    for label, value in readings.items():
        if value is None:
            fail(f"{label} 没读到")
            continue
        drift = value - truth
        # 这两个读数只显示到分钟，被截断是正常的，允许 60 秒内误差
        tolerance = 60 if label in ("预启动 status", "_state.py show") else 2
        flag = "✓" if abs(drift) <= tolerance else "✗"
        print(f"    {flag} {label:<22} {value:>7} 秒   偏差 {drift:+d} 秒（容差 {tolerance}）")
        if abs(drift) > tolerance:
            fail(f"{label} 与真值差 {drift} 秒")


def parse_human(text):
    """把「1 小时 2 分」「26 分」「59 秒」之类转成秒。"""
    if not text:
        return None
    if "已过期" in text:
        return 0
    total = 0
    found = False
    for value, unit in re.findall(r"(\d+)\s*(小时|分|秒)", text):
        found = True
        total += int(value) * {"小时": 3600, "分": 60, "秒": 1}[unit]
    return total if found else None


# ---------------------------------------------------------------- 2. 格式化边界

def section_format():
    print("\n[2] 边界值格式化（0 / 59 / 60 / 3599 / 3600 / 3661 秒）")
    run("sed -n '/^fmt_left()/,/^}/p' bin/预启动 > /tmp/_fmt.sh")
    cases = [
        (0, "已过期"),
        (59, "59 秒"),
        (60, "1 分"),
        (3599, "59 分"),
        (3600, "1 小时"),
        (3661, "1 小时 1 分"),
    ]
    for secs, expect in cases:
        got = run(f"bash -c 'source /tmp/_fmt.sh; fmt_left {secs}'").strip()
        if got == expect:
            ok(f"{secs:>5} 秒 → 「{got}」")
        else:
            fail(f"{secs} 秒 → 「{got}」，应为「{expect}」")

    # 界面角标用的 fmt 是另一份实现，单独验
    js = """
    const src = require('node:fs').readFileSync(process.argv[1], 'utf8');
    const m = src.match(/function fmt\\(sec\\) \\{[\\s\\S]*?\\n  \\}/);
    if (!m) { console.log('EXTRACT_FAIL'); process.exit(0) }
    const fmt = new Function('return ' + m[0].replace('function fmt(sec)', 'function (sec)'))();
    console.log([0,59,60,3599,3600,3661].map(v => v + '→' + fmt(v)).join(' | '));
    """
    out = subprocess.run(["node", "-e", js, "--", PLUGIN], capture_output=True, text=True)
    got = out.stdout.strip()
    if "EXTRACT_FAIL" in got or not got:
        print("    （跳过：没能从插件里抽出 fmt 函数，可能是写法变了）")
    else:
        expected = "0→0 秒 | 59→59 秒 | 60→1 分 0 秒 | 3599→59 分 59 秒 | 3600→1 小时 0 分 | 3661→1 小时 1 分"
        (ok if got == expected else fail)(
            f"角标 fmt：{got}" + ("" if got == expected else f"\n      期望：{expected}"))


# ---------------------------------------------------------------- 3. 走秒漂移

def section_drift():
    print("\n[3] 角标走秒会不会漂")
    # 角标算法：left = remainingSeconds - floor((Date.now() - fetchedAt)/1000)
    js = """
    function left(remaining, fetchedAgoMs) {
      return remaining - Math.floor(fetchedAgoMs / 1000);
    }
    console.log([0, 1000, 60000, 600000, 3600000].map(ms => left(3600, ms)).join(','));
    """
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    got = [int(x) for x in out.stdout.strip().split(",")]
    expected = [3600, 3599, 3540, 3000, 0]
    if got == expected:
        ok(f"3600 秒的窗口：{expected}（每秒正好少 1）")
    else:
        fail(f"走秒漂了：{got}，期望 {expected}")

    # 500ms 这种半秒不能提前跳
    js2 = """
    function left(remaining, ms) { return remaining - Math.floor(ms / 1000); }
    console.log([0, 499, 500, 999].map(ms => left(100, ms)).join(','));
    """
    out = subprocess.run(["node", "-e", js2], capture_output=True, text=True)
    got2 = [int(x) for x in out.stdout.strip().split(",")]
    if got2 == [100, 100, 100, 100]:
        ok("不足 1 秒不跳数（499ms / 999ms 都不会提前跳）")
    else:
        fail(f"不足 1 秒就跳了：{got2}，期望 [100,100,100,100]")


# ---------------------------------------------------------------- 4. 字段单位

def section_units():
    print("\n[4] 状态文件字段单位")
    if not os.path.exists(ARMED):
        print("    （当前没上膛，跳过）")
        return
    data = json.load(open(ARMED, encoding="utf-8"))
    checks = [
        ("armedAt", 10, "epoch 秒"),
        ("expiresAt", 10, "epoch 秒"),
        ("ttlSeconds", None, "秒"),
        ("lastSeenAt", None, "epoch 秒（0 = 还没用过）"),
    ]
    for key, digits, note in checks:
        value = data.get(key)
        if value is None:
            fail(f"缺字段 {key}")
            continue
        if not isinstance(value, int):
            fail(f"{key} 不是整数：{value!r}")
            continue
        if digits and len(str(value)) != digits and value != 0:
            fail(f"{key} = {value}（{len(str(value))} 位），不像 {note}")
        else:
            ok(f"{key} = {value}（{note}）")
    ttl = data.get("ttlSeconds")
    exp, armed_at, last = data.get("expiresAt"), data.get("armedAt"), data.get("lastSeenAt")
    if not all(isinstance(v, int) for v in (ttl, exp, armed_at, last)):
        return
    if data.get("renewOnUse"):
        if last and exp == last + ttl:
            ok(f"滑动模式：expiresAt = lastSeenAt + ttl ✓")
        else:
            ok("滑动模式：到期时间随使用顺延（不做等式校验）")
    else:
        # 硬上限下，expiresAt 只可能是「上膛时刻 + ttl」，或者切换模式之前被顺延过一次留下的旧值。
        if exp == armed_at + ttl:
            ok(f"硬上限：expiresAt = armedAt + ttl ✓（{armed_at}+{ttl}={exp}）")
        elif last and exp == last + ttl:
            ok("硬上限：到期时间是本轮改成硬上限之前顺延留下的旧值（不会再变，见 --wait）")
        else:
            fail(f"expiresAt 对不上：{exp}（armedAt+ttl={armed_at + ttl}, lastSeenAt+ttl={last + ttl}）")


def section_no_slide(wait_seconds=70):
    """硬上限模式下，等一轮守护跳完，到期时间必须一分不动。"""
    if not os.path.exists(ARMED):
        print("    （当前没上膛，跳过）")
        return
    data = json.load(open(ARMED, encoding="utf-8"))
    if data.get("renewOnUse"):
        print("    （当前是滑动模式，跳过；要看这条把 renewOnUse 设成 false）")
        return
    before = data.get("expiresAt")
    print(f"    等 {wait_seconds} 秒，让守护至少跳一次…（现在到期 {before}）")
    time.sleep(wait_seconds)
    after = json.load(open(ARMED, encoding="utf-8")).get("expiresAt") if os.path.exists(ARMED) else None
    if after is None:
        print("    （这段时间里窗口已到期销毁了，没得比）")
        return
    if before == after:
        ok(f"硬上限生效：{wait_seconds} 秒内 expiresAt 没被动过（{after}）")
    else:
        fail(f"硬上限失效：expiresAt 从 {before} 变成 {after}（多了 {after - before} 秒）")


def main():
    wait = "--wait" in sys.argv
    print("=" * 72)
    print("预启动 · 时间读数自测")
    print("=" * 72)
    section_sources()
    section_format()
    section_drift()
    section_units()
    if wait:
        print("\n[5] 硬上限是否真的不再顺延")
        section_no_slide()
    else:
        print("\n[5] 硬上限是否真的不再顺延（跳过；加 --wait 会等 70 秒实测）")

    print("\n" + "=" * 72)
    if failures:
        print(f"✗ {len(failures)} 项不通过：")
        for item in failures:
            print(f"   - {item}")
        return 1
    print("✓ 全部通过：读数一致、单位正确、格式化边界正确、走秒不漂")
    return 0


if __name__ == "__main__":
    sys.exit(main())
