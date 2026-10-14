// 冒烟检查：用内置 Python 真正启动 core，确认 /api/health 和前端页面可访问。
// 用法：
//   node scripts/check-core.mjs                                        开发目录（python-runtime + ../core + ../web/dist）
//   node scripts/check-core.mjs --packaged src-tauri/target/release    tauri build 产物（ruojing.exe 旁的资源目录）
import { spawn } from 'node:child_process'
import { existsSync, mkdtempSync, readdirSync, rmSync, statSync } from 'node:fs'
import net from 'node:net'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { randomBytes } from 'node:crypto'
import { fileURLToPath } from 'node:url'

const desktop = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const index = process.argv.indexOf('--packaged')
const resources = index >= 0 ? path.resolve(process.argv[index + 1] ?? '') : null
const python = resources ? path.join(resources, 'python', 'python.exe') : path.join(desktop, 'python-runtime', 'python.exe')
const core = resources ? path.join(resources, 'core') : path.join(desktop, '..', 'core')
const web = resources ? path.join(resources, 'web', 'dist') : path.join(desktop, '..', 'web', 'dist')

function fail(message) {
  console.error('✗ ' + message)
  process.exit(1)
}

for (const [label, file] of [['内置 Python', python], ['core', path.join(core, 'ruojing', 'app.py')], ['前端', path.join(web, 'index.html')]]) {
  if (!existsSync(file)) fail(`${label}不存在：${file}`)
}
if (resources) {
  if (!existsSync(path.join(resources, 'ruojing.exe'))) fail(`桌面壳不存在：${path.join(resources, 'ruojing.exe')}`)
  const nsis = path.join(resources, 'bundle', 'nsis')
  for (const name of existsSync(nsis) ? readdirSync(nsis).filter((n) => n.endsWith('.exe')) : []) {
    console.log(`安装包 ${name}：${(statSync(path.join(nsis, name)).size / 1024 / 1024).toFixed(1)} MB`)
  }
}

const port = await new Promise((resolve, reject) => {
  const server = net.createServer().on('error', reject)
  server.listen(0, '127.0.0.1', () => { const { port } = server.address(); server.close(() => resolve(port)) })
})
const home = mkdtempSync(path.join(tmpdir(), 'ruojing-check-'))
const token = randomBytes(32).toString('base64url')
const log = []
// 与桌面壳（src-tauri/src/core.rs）相同的启动方式；清空 PATH 中的 Python 相关变量，确保不会借用构建机环境。
const env = { ...process.env, RUOJING_HOME: home, RUOJING_AUTH_TOKEN: token, RUOJING_WEB_DIST: web,
  RUOJING_BASE_URL: `http://127.0.0.1:${port}`, PYTHONNOUSERSITE: '1', PYTHONUNBUFFERED: '1', PYTHONUTF8: '1' }
delete env.PYTHONPATH
delete env.PYTHONHOME
const child = spawn(python, ['-m', 'uvicorn', 'ruojing.app:app', '--app-dir', core, '--host', '127.0.0.1', '--port', String(port)],
  { cwd: core, env, windowsHide: true })
for (const stream of [child.stdout, child.stderr]) stream.on('data', (chunk) => log.push(chunk.toString('utf8')))

const base = `http://127.0.0.1:${port}`
const started = Date.now()
try {
  let health = null
  while (Date.now() - started < 60_000 && child.exitCode === null) {
    try {
      const response = await fetch(base + '/api/health', { signal: AbortSignal.timeout(2000) })
      if (response.ok) { health = await response.json(); break }
    } catch { /* 仍在启动 */ }
    await new Promise((r) => setTimeout(r, 300))
  }
  if (!health) fail(`core 未能在 60 秒内启动（退出码 ${child.exitCode}）\n${log.join('').slice(-3000)}`)
  console.log(`✓ core 已启动（${((Date.now() - started) / 1000).toFixed(1)} 秒）：${JSON.stringify(health)}`)
  const page = await fetch(base + '/')
  if (!page.ok || !(await page.text()).includes('<div id="root">')) fail(`前端页面不可用：HTTP ${page.status}`)
  console.log('✓ 前端页面可访问')
  const denied = await fetch(base + '/api/projects')
  if (denied.status !== 401) fail(`未带凭据的请求应返回 401，实际 ${denied.status}`)
  const projects = await fetch(base + '/api/projects', { headers: { Authorization: 'Bearer ' + token } })
  if (!projects.ok) fail(`带凭据访问项目列表失败：HTTP ${projects.status}`)
  const examples = await fetch(base + '/api/examples', { headers: { Authorization: 'Bearer ' + token } })
  if (!examples.ok || !(await examples.json()).length) fail(`示例游戏列表不可用：HTTP ${examples.status}`)
  console.log('✓ 鉴权、项目与示例接口正常')
} finally {
  child.kill()
  await new Promise((r) => (child.exitCode !== null ? r() : child.once('exit', r)))
  rmSync(home, { recursive: true, force: true })
}
