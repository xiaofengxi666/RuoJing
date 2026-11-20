// DSL → Cocos 构建产物的真实浏览器验收：
//   node core/scripts/verify_dsl_cocos.mjs --project <dir|file.rj> --build <web-desktop目录> [--out <目录>]
// 1) rjc trace 生成 Web 逻辑轨迹与输入脚本；2) 静态服务器 + 无头 Edge 启动 Cocos 构建产物；
// 3) 等待 __ruojingReady，读取 __ruojingInspect；4) 同一脚本驱动 __ruojingTrace 并 rjc compare 逐帧比对；
// 5) 截图与 console 错误一并报告。Cocos 引擎需要 new Function（JIT），所以这里用无 CSP 的静态服务器，
// 不走 game_server。需要本机安装 Edge/Chrome；未安装 Cocos Creator 时本脚本无用（构建产物由 Creator 生成）。
import { createServer } from 'node:http'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { spawnSync } from 'node:child_process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openBrowser, sleep } from './browser_probe.mjs'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const MIME = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json',
  '.png': 'image/png', '.jpg': 'image/jpeg', '.webp': 'image/webp', '.wasm': 'application/wasm',
  '.mp3': 'audio/mpeg', '.wav': 'audio/wav', '.bin': 'application/octet-stream' }

function arg(name, fallback = '') {
  const i = process.argv.indexOf('--' + name)
  return i >= 0 ? process.argv[i + 1] ?? fallback : fallback
}

function serve(root) {
  const server = createServer(async (req, res) => {
    try {
      const url = new URL(req.url, 'http://x')
      const file = path.join(root, url.pathname === '/' ? 'index.html' : decodeURIComponent(url.pathname))
      if (!file.startsWith(path.resolve(root))) { res.writeHead(403); res.end(); return }
      const data = await readFile(file)
      res.writeHead(200, { 'content-type': MIME[path.extname(file)] ?? 'application/octet-stream' })
      res.end(data)
    } catch { res.writeHead(404); res.end('not found') }
  })
  return new Promise(resolve => server.listen(0, '127.0.0.1', () => resolve({ server, port: server.address().port })))
}

function rjc(args) {
  const cli = path.join(ROOT, 'dsl', 'src', 'cli.ts')
  const result = spawnSync(process.execPath, [cli, ...args], { encoding: 'utf8', cwd: ROOT, maxBuffer: 64 * 1024 * 1024 })
  if (result.status !== 0) throw Error(`rjc ${args[0]} failed: ${result.stdout?.slice(0, 2000)} ${result.stderr?.slice(0, 2000)}`)
  return JSON.parse(result.stdout)
}

const project = arg('project')
const build = arg('build')
if (!project || !build) {
  console.error('用法: node core/scripts/verify_dsl_cocos.mjs --project <dir|file.rj> --build <web-desktop目录> [--out <目录>]')
  process.exit(2)
}
const out = arg('out', path.join(ROOT, 'core', 'out', 'dsl-cocos'))
await mkdir(out, { recursive: true })

const { server, port } = await serve(path.resolve(build))
let browser
const report = { project: path.resolve(project), build: path.resolve(build), passed: false }
let exitCode = 0
try {
  browser = await openBrowser({
    executable: process.env.EDGE_PATH ?? 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    profile: path.join(out, 'edge-profile'), width: 1280, height: 960,
  })
  const trace = rjc(['trace', path.resolve(project), '--out', path.join(out, 'web.json'), '--script-out', path.join(out, 'script.json')])
  console.log(`web trace: ${trace.frames} frames`)
  await browser.send('Page.navigate', { url: `http://127.0.0.1:${port}/` })
  await browser.waitFor('window.__ruojingReady === true', 'Cocos dsl-ready', 60000)
  const inspect = await browser.evaluate('window.__ruojingInspect()')
  report.inspect = inspect
  console.log('inspect:', JSON.stringify(inspect).slice(0, 600))
  const script = await readFile(path.join(out, 'script.json'), 'utf8')
  const cocosTrace = await browser.evaluate(`window.__ruojingTrace(${script})`)
  await writeFile(path.join(out, 'cocos.json'), JSON.stringify(cocosTrace))
  const comparison = rjc(['compare', path.join(out, 'web.json'), path.join(out, 'cocos.json')])
  report.comparison = comparison
  console.log('compare:', JSON.stringify(comparison).slice(0, 800))
  // 截图前重开一局：结算面板不再遮挡场景，能看到实体的真实渲染
  await browser.evaluate('window.__ruojingTrace({ seed: 1, steps: [{ frames: 1 }] })')
  await sleep(300)
  await browser.screenshot(path.join(out, 'cocos.png'))
  const errors = [...browser.errors.map(e => JSON.stringify(e).slice(0, 400)), ...browser.consoleErrors]
  report.errors = errors
  if (errors.length) {
    exitCode = 1
    console.log('console errors:', errors.slice(0, 10).join('\n'))
  }
  if (!comparison.ok) exitCode = 1
  report.passed = exitCode === 0
  console.log(exitCode === 0 ? 'PASS: Cocos 构建产物启动成功，且与 Web 逻辑轨迹逐帧一致' : 'FAIL')
} catch (error) {
  exitCode = 1
  report.error = error.message
  console.error('FAIL:', error.message)
  try {
    console.error('console errors:', browser.consoleErrors.slice(0, 10).join('\n'))
    console.error('exceptions:', browser.errors.slice(0, 5).map(e => JSON.stringify(e).slice(0, 500)).join('\n'))
    await browser.screenshot(path.join(out, 'cocos-fail.png'))
  } catch { /* browser may be gone */ }
} finally {
  await writeFile(path.join(out, 'report.json'), JSON.stringify(report, null, 2))
  await browser?.close()
  server.close()
}
process.exit(exitCode)
