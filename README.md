# 预启动 · away mode

**合上盖子也不睡、随时能从外面连回自己的 Mac；到一个你自己定的时限后，自动熄屏、上锁、睡下去 —— 和真合盖一模一样。**

Keep your MacBook awake with the lid closed, reachable from anywhere for a time-boxed
window, then let it fall back to a real lid-close sleep (screen off → locked → asleep)
when the window runs out. macOS only.

```
出门前                        在外面                      到点（或手动收工）
双击「预启动」→ 上膛    →   手机/别的电脑连回来用   →   熄屏 → 上锁 → 整机睡眠
```

![窗口](截图/armed.png)

<p align="center"><img src="截图/icon.png" width="96" alt="icon"></p>

---

## 它解决什么

| 痛点 | 现实 |
| --- | --- |
| 想在外面用自己那台 Mac | 一合盖就睡，睡了远程就断 |
| 想让它一直醒着 | 忘了关就是通宵耗电，第二天电量见底 |
| 醒着的时候屏幕还亮着 | 旁边的人能直接动你的电脑 |
| 合盖不睡之后 | macOS 不会顺带锁屏了 —— 掀开盖子直接是桌面 |

对应四件事：**合盖不睡 / 限时自动收工 / 上膛即熄屏上锁 / 合盖仍然锁屏**。

## 装上

要求：macOS 13+，需要一次管理员密码（`pmset` 必须 root 才能改睡眠策略）。不装任何第三方依赖。

```sh
git clone <this-repo> away-mode && cd away-mode

./安装守护.command        # 装一个 root 守护，负责"到点收工"，装一次就行
./构建.command            # 可选：打包出窗口程序 预启动.app（也会顺手画好图标）
```

## 用上

```sh
./bin/预启动 on 4h        # 出门前上膛，窗口 4 小时（30m / 90m / 8h / 1d 都行）
./bin/预启动 status        # 现在什么状态、还剩多久、谁在拦着
./bin/预启动 renew        # 人在外面续一下，顺延到「现在 + 窗口时长」
./bin/预启动 off          # 提前收工（只放开睡眠，人不一定走开）
./bin/预启动 off --sleep  # 收工并立刻睡下去（等同合盖）
```

有窗口程序就双击 `预启动.app`：一圈倒数环 + 体检八条 + 三颗按钮（上膛 / 收工 / 收工并睡）。

**「收工」不会睡，「收工并睡」才睡**——前者是你还坐在机器前用的。

窗口到点（或电量掉到地板）时不需要你做什么：root 守护每 60 秒跳一次，命中就熄屏、上锁、
`pmset sleepnow` 强制睡下去，并且**事后确认自己真的睡下了**（靠"本进程是否被一起冻结"来判断，
因为 `sleepnow` 是异步的，拿调用耗时当判据会永远读到 0 秒）。

## 上膛期间到底动了你机器的什么

只有三样，全部**只撤销自己设过的**（`.away/we-set-sleep` 记号），不碰你手动改的任何设置：

| 动了什么 | 怎么撤 | 什么时候撤 |
| --- | --- | --- |
| `pmset -a disablesleep 1` | 复位为 `0` | 到点 / 手动收工 / 电量地板 |
| `caffeinate -i -s`（双保险，允许熄屏） | kill 掉 | 同上 |
| 一个合盖看守进程（每 2 秒看一次盖子） | 自己退出 | 同上 |

顺带两件不做的事：**不关你的 Wi-Fi、不改 DNS、不装任何开机常驻的东西**（除了你自己装的那个守护）。

## 合盖看守：为什么需要它

上膛打开 `disablesleep` 之后，"合盖就睡"整条链没了 —— 而 macOS 正是**靠睡眠顺带锁屏**的。
结果是盖子合上、屏幕物理熄灭，会话却还开着：掀开盖子直接就是桌面。

所以上膛时会起一个看守进程，每 2 秒读一次盖子传感器（`ioreg` 的 `AppleClamshellState`）：
合上就立刻锁，掀开重新上弦，下次再合再锁。锁屏分三层，每层之后都回头确认
`CGSSessionScreenIsLocked` 真的变成了 Yes：

1. `login.framework` 的 `SACLockScreenImmediate`（真正设锁屏标志；私有 API，用 `ctypes` 调）
2. `pmset displaysleepnow`（显示器还醒着时会连带触发锁屏）
3. 起 `ScreenSaverEngine` 兜底

## 手机上的倒计时（可选）

带了 `plugins/dsh-away-widget`：如果你也在用 [DSH](https://github.com/anywhere-labs/deepseek-harness)（DeepSeek Harness）的
Web 界面，它会在左下角挂一个秒级倒数的角标 —— 手机打开同一个页面就能看到还剩多久。
不用 DSH 的话整个 `plugins/` 目录可以删掉，不影响任何功能。

## 配置（`config.json`）

| 键 | 默认 | 说明 |
| --- | --- | --- |
| `ttlSeconds` | `14400` | 默认窗口长度（4 小时） |
| `renewOnUse` | `false` | 有使用就顺延。默认关：滑动续期很容易被保活包骗到，用 `renew` 手动续更可控 |
| `batteryFloorPercent` | `20` | 没插电且低于这个电量 → 立刻收工并睡 |
| `keepDisplayOn` | `false` | 上膛后是否留着屏幕 |
| `forceDisplayOff` | `true` | 上膛后强制熄屏并锁定 |
| `forceSleepOnDestroy` | `true` | 到期收工是否真的睡下去（等同合盖） |
| `activitySources` | `["tailscale"]` | 「有没有人用过」的信号源；没有 Tailscale 就换成 `["sessions"]` |
| `tailscaleBin` | `/usr/local/bin/tailscale` | Tailscale 命令行路径；没装可留空 |

## 卸载

```sh
./bin/预启动 off          # 先还回去：睡眠恢复、caffeinate 停掉、看守退出
./卸载守护.command         # 卸掉 root 守护
rm -rf 预启动.app .away/   # 删掉窗口程序与运行期状态（可选）
```

没有安装器、没有开机项、不写系统目录（除了你自己装的 `/Library/LaunchDaemons/com.ree.away-guard.plist`）。

## 已知限制（不美化）

- **只支持 macOS**。换平台要重写 `pmset` / `ioreg` 那几处。
- **锁屏状态下 GUI 类操作不行**：能跑命令、改文件、写代码，截图和点界面不行。
- **全隧道企业 VPN 会掐掉 Tailscale**（它接管默认路由 + DNS）。两者二选一，排查顺序见 `docs/踩坑记录.md`。
- **FileVault 开着的话，重启后必须有人在场输密码**：任何"远程开机"都不成立，别在外面关机。
- **私有 API**：`SACLockScreenImmediate` 不在公开文档里，未来 macOS 可能挪走；三层手段里它失效能降级到第 2、3 层（会告警，不会静默）。
- 上膛需要一次管理员密码 —— 这是 `pmset` 的硬要求，绕不过去。

## 自测

不上真机也能跑，全部用假的 `pmset` / `ioreg`：

```sh
./tools/自测-收工像合盖.sh        # 到期收工 = 真睡（3 分支，7 项）
./tools/自测-合盖锁屏.sh          # 合盖看守：合一次锁一次、守护会补（14 项）
./tools/自测-睡眠阻塞识别.sh       # 谁在拦着睡眠：真按住 vs 屏幕亮着的噪音（12 项）
./tools/自测-拉起隧道.sh          # 上膛时把 Tailscale 一起打开（11 项）
python3 tools/自测-时间读数.py     # 五路读数交叉校验、格式化边界、走秒不漂
```

## 目录

```
bin/预启动                主程序（bash）：on / off / renew / status / check / ts / screen / sleep / lidwatch / guard / tui
bin/_state.py             状态文件 .away/armed.json 的原子读写
app/main.py               窗口程序（PyObjC，不需要 Xcode）
app/图标生成.py            用 AppKit 现画图标 → .icns
daemons/                  root 守护的 LaunchDaemon 模板
tools/                    五个自测脚本
plugins/dsh-away-widget/  可选：DSH Web 界面的倒计时角标
docs/踩坑记录.md           事故复盘、实测证据、排查顺序（维护者向）
```

## 为什么这么设计（三句）

1. **上膛要密码，收工不要。** 关睡眠必须 root；而"销毁"只是删一个标记文件 —— 人在外面也能替你关。
2. **守护只负责收工，绝不负责开工。** 否则一个 root 进程出 bug 的最坏结果是"电脑再也不睡"；现在最坏只是"睡眠被恢复"。
3. **能自己证明的就不靠猜。** 睡没睡、锁没锁，都要事后查一遍并记账，不拿"命令返回 0"当成功。

## License

MIT。用坏了不负责 —— 这东西会改你的睡眠策略，请先读懂上面的「上膛期间到底动了你机器的什么」。
