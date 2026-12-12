// dsh-away-widget —— 在 DSH Web 界面挂一个「预启动」倒计时角标。
//
// 为什么做成插件而不是另开一个网页：手机打开的就是电脑上这个 DSH 页面
// （经 dsh-pocket 代理），插件一挂，手机端天然同步，不用多记一个地址、多输一次密码。
//
// 只做三件事，全部读本机状态文件、不联网、不写任何东西：
//   1. 注册 /away/status.json  —— 把 .away/armed.json 换算成「还剩多少秒」
//   2. 注册 /away/widget.js    —— 一小段原生 JS，画那个角标
//   3. tapIndex 往页面里插一行 <script>
//
// 全部包在 try/catch 里：这个插件出任何问题都不该影响 DSH 本体。

import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const name = 'away-widget'
const inject = ['webServer']

const HOME = os.homedir()

// 状态文件在哪。优先环境变量，其次「预启动」项目的默认位置。
function stateCandidates() {
  return [
    process.env.AWAY_STATE,
    path.join(HOME, 'projects', 'dsh-phone-access', '.away', 'armed.json'),
    path.join(process.env.DSH_HOME || path.join(HOME, '.dsh'), 'away', 'armed.json'),
  ].filter(Boolean)
}

function readStatus() {
  const now = Math.floor(Date.now() / 1000)
  let seen = null
  for (const file of stateCandidates()) {
    if (!fs.existsSync(file)) continue
    seen = file
    try {
      const data = JSON.parse(fs.readFileSync(file, 'utf8'))
      const expiresAt = Number(data.expiresAt) || 0
      const ttlSeconds = Number(data.ttlSeconds) || 0
      const lastSeenAt = Number(data.lastSeenAt) || 0
      return {
        ok: true,
        armed: expiresAt > 0,
        expiresAt,
        ttlSeconds,
        lastSeenAt,
        renewOnUse: data.renewOnUse === true,
        remainingSeconds: Math.max(0, expiresAt - now),
        now,
        statePath: file,
      }
    } catch (err) {
      // 文件在但读不动（权限）或者 JSON 坏了：如实上报，别假装"没上膛"
      return {
        ok: false,
        armed: false,
        reason: String((err && err.message) || err),
        statePath: file,
        now,
      }
    }
  }
  return { ok: true, armed: false, reason: 'not-armed', statePath: seen, now }
}

// 客户端脚本。刻意写成一段朴素的原生 JS：不依赖任何构建产物、不碰 React，
// 挂不上最多是这个角标不出现，绝不会把 DSH 页面搞白。
const WIDGET_JS = String.raw`
(function () {
  if (window.__dshAwayWidgetLoaded) return;
  window.__dshAwayWidgetLoaded = true;

  var el = null;
  var state = null;
  var fetchedAt = 0;

  function ensureEl() {
    if (el && el.isConnected) return el;
    el = document.createElement('div');
    el.id = 'dsh-away-widget';
    el.style.cssText = [
      'position:fixed', 'left:12px', 'bottom:12px', 'z-index:2147483000',
      'font:600 12px/1.4 -apple-system,BlinkMacSystemFont,"PingFang SC",system-ui,sans-serif',
      'padding:6px 10px', 'border-radius:999px', 'letter-spacing:.02em',
      'background:rgba(20,22,28,.86)', 'color:#fff', 'border:1px solid rgba(255,255,255,.16)',
      'box-shadow:0 4px 14px rgba(0,0,0,.35)', 'pointer-events:auto',
      'display:none', 'user-select:none', 'backdrop-filter:blur(8px)',
      '-webkit-backdrop-filter:blur(8px)'
    ].join(';');
    document.body.appendChild(el);
    return el;
  }

  // 一定要带秒：只显示到"分"的话，一小时窗口里它一分钟才跳一次，
  // 手机上看着就像卡住了 / 没在更新。带秒才是"滚动"的倒数。
  function pad2(n) { return (n < 10 ? '0' : '') + n; }
  function fmt(sec) {
    sec = Math.max(0, Math.floor(sec));
    var h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    if (h > 0) return h + ':' + pad2(m) + ':' + pad2(s);
    return pad2(m) + ':' + pad2(s);
  }

  function paint() {
    var node = ensureEl();
    if (!state || !state.armed) {
      if (state && state.ok === false) {
        node.textContent = '预启动 · 状态读不到';
        node.style.background = 'rgba(150,30,30,.9)';
        node.style.display = 'block';
      } else {
        node.style.display = 'none';
      }
      return;
    }
    var elapsed = Math.floor((Date.now() - fetchedAt) / 1000);
    var left = state.remainingSeconds - elapsed;
    node.style.display = 'block';
    if (left > 0) {
      node.textContent = '预启动 · 还剩 ' + fmt(left);
      node.style.background = left < 600 ? 'rgba(150,90,10,.9)' : 'rgba(14,90,60,.9)';
    } else {
      node.textContent = '预启动 · 已到期，等守护收工';
      node.style.background = 'rgba(150,90,10,.9)';
    }
    node.title = '到期 ' + new Date(state.expiresAt * 1000).toLocaleString()
      + (state.renewOnUse ? '（有使用会顺延）' : '（硬上限，不会顺延）');
  }

  function fetchStatus() {
    fetch('/away/status.json', { cache: 'no-store' })
      .then(function (r) { return r.json(); })
      .then(function (data) { state = data; fetchedAt = Date.now(); paint(); })
      .catch(function () { /* 拉不到就不显示，绝不弹错 */ });
  }

  fetchStatus();
  setInterval(fetchStatus, 10000);
  setInterval(paint, 1000);
})();
`

const ROUTES = {
  '/away/status.json': (req, res) => {
    let payload
    try {
      payload = readStatus()
    } catch (err) {
      payload = { ok: false, armed: false, reason: String((err && err.message) || err) }
    }
    const body = JSON.stringify(payload)
    res.writeHead(200, {
      'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': 'no-store',
      'Content-Length': String(Buffer.byteLength(body)),
    })
    res.end(body)
  },
  '/away/widget.js': (req, res) => {
    res.writeHead(200, {
      'Content-Type': 'application/javascript; charset=utf-8',
      'Cache-Control': 'no-store',
    })
    res.end(WIDGET_JS)
  },
}

function apply(ctx) {
  const disposers = []
  try {
    for (const [routePath, handler] of Object.entries(ROUTES)) {
      disposers.push(ctx.webServer.register({ kind: 'exact', path: routePath, handler }))
    }
    disposers.push(ctx.webServer.tapIndex((html) => {
      if (typeof html !== 'string') return html
      if (html.indexOf('/away/widget.js') !== -1) return html
      const tag = '<script defer src="/away/widget.js"></script>'
      if (html.indexOf('</body>') !== -1) return html.replace('</body>', tag + '</body>')
      return html + tag
    }))
  } catch (err) {
    // 挂不上就安静退场：DSH 本体照常工作
    console.error('[dsh-away-widget] 挂载失败：', err)
  }

  ctx.effect(() => () => {
    for (const d of disposers) {
      try { d() } catch (err) { /* ignore */ }
    }
  })
}

export { name, inject, apply }
