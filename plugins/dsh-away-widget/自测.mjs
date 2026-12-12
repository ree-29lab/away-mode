// 离线自测：不启动 DSH，用一个假的 ctx 把插件跑一遍。
//   node plugins/dsh-away-widget/自测.mjs
//
// 验证三件事：
//   1. /away/status.json 能读真实的 .away/armed.json 并换算成剩余秒数
//   2. tapIndex 确实往 HTML 里插了 <script>
//   3. 客户端那段 JS 语法是合法的（能被 new Function 解析）

import { apply, name, inject } from './lib/index.js'

const routes = new Map()
let tap = null
let effectRan = false

const ctx = {
  webServer: {
    register(cfg) {
      routes.set(cfg.path, cfg.handler)
      return () => {}
    },
    tapIndex(fn) {
      tap = fn
      return () => {}
    },
  },
  effect(fn) {
    effectRan = true
    fn()
  },
}

apply(ctx)

console.log('插件 name =', name, '| inject =', JSON.stringify(inject))
console.log('注册的路由 =', [...routes.keys()].join(', '))
console.log('effect 注册 =', effectRan)

function call(pathname, headers = {}) {
  const handler = routes.get(pathname)
  if (!handler) throw new Error(`没有这个路由：${pathname}`)
  const chunks = []
  const headersOut = {}
  const res = {
    writeHead(code, h) { this.code = code; Object.assign(headersOut, h) },
    end(body) { if (body !== undefined) chunks.push(Buffer.isBuffer(body) ? body.toString() : String(body)) },
  }
  handler({ url: pathname, headers, on() {}, destroy() {} }, res)
  return { code: res.code, headers: headersOut, body: chunks.join('') }
}

const status = call('/away/status.json')
console.log('\n/away/status.json →', status.code, status.headers['Content-Type'])
const parsed = JSON.parse(status.body)
console.log(JSON.stringify(parsed, null, 2))

if (parsed.armed) {
  const left = parsed.remainingSeconds
  console.log(`\n换算：还剩 ${Math.floor(left / 60)} 分 ${left % 60} 秒`)
} else {
  console.log('\n换算：当前没上膛（或读不到状态）→', parsed.reason)
}

const js = call('/away/widget.js')
console.log('\n/away/widget.js →', js.code, `${js.body.length} 字节`)
try {
  new Function(js.body)
  console.log('客户端 JS 语法：OK')
} catch (err) {
  console.log('客户端 JS 语法：FAIL —', err.message)
  process.exitCode = 1
}

const html = tap('<html><body><div>hi</div></body></html>')
const injected = html.includes('/away/widget.js')
console.log('tapIndex 注入：', injected ? 'OK' : 'FAIL')
console.log('注入后的尾部：', html.slice(-70))
if (!injected) process.exitCode = 1

const htmlNoBody = tap('<html><div>x</div></html>')
console.log('没有 </body> 时的兜底：', htmlNoBody.includes('/away/widget.js') ? 'OK' : 'FAIL')
