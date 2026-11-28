// 冒烟检查：用内置 Python 真正启动 core，确认 /api/health 和前端页面可访问。
// 用法：
//   node scripts/check-core.mjs                                        开发目录（python-runtime + ../core + ../web/dist）
//   node scripts/check-core.mjs --packaged src-tauri/target/release    tauri build 产物（ruojing.exe 旁的资源目录）
import { spawn, spawnSync } from 'node:child_process'
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync } from 'node:fs'
import net from 'node:net'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { randomBytes } from 'node:crypto'
import { fileURLToPath } from 'node:url'

const desktop = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const expectedVersion = JSON.parse(readFileSync(path.join(desktop, 'package.json'), 'utf8')).version
const index = process.argv.indexOf('--packaged')
const resources = index >= 0 ? path.resolve(process.argv[index + 1] ?? '') : null
const python = resources ? path.join(resources, 'python', 'python.exe') : path.join(desktop, 'python-runtime', 'python.exe')
const core = resources ? path.join(resources, 'core') : path.join(desktop, '..', 'core')
const web = resources ? path.join(resources, 'web', 'dist') : path.join(desktop, '..', 'web', 'dist')
const blenderPlugin = resources ? path.join(resources, 'dsh-blender-plugin') : path.join(desktop, '..', 'integrations', 'dsh-blender-plugin')
const blenderMcp = resources ? path.join(resources, 'mcp-for-blender') : path.join(desktop, '..', 'integrations', 'mcp-for-blender')
const bundledNode = resources ? path.join(resources, 'node', 'node.exe') : null

function fail(message) {
  console.error('✗ ' + message)
  process.exit(1)
}

for (const [label, file] of [['内置 Python', python], ['core', path.join(core, 'ruojing', 'app.py')], ['前端', path.join(web, 'index.html')]]) {
  if (!existsSync(file)) fail(`${label}不存在：${file}`)
}
for (const name of ['tool-guides.json', 'lifecycle.json']) {
  if (!existsSync(path.join(core, 'ruojing', name))) fail(`Harness 默认配置缺失：${name}`)
}
for (const name of ['blender_backend.py', 'blender_gui.py', 'blender_gui_bootstrap.py']) {
  if (!existsSync(path.join(core, 'ruojing', 'modeling', name))) fail(`Blender GUI 启动模块缺失：${name}`)
}
for (const name of ['toolchain.py', 'wechat.py', 'android.py', 'guides/wechat.md',
  'guides/android.md', 'scripts/wechat_probe.cjs']) {
  if (!existsSync(path.join(core, 'ruojing', 'engines', name))) fail(`本机工具链资源缺失：${name}`)
}
if (!existsSync(path.join(blenderPlugin, 'runtime', 'server.mjs')) ||
    !existsSync(path.join(blenderPlugin, 'start-server.mjs')) ||
    !existsSync(path.join(blenderPlugin, 'addon', 'dsh_blender_bridge.py'))) {
  fail(`Blender 实时插件不完整：${blenderPlugin}`)
}
for (const name of ['mcp_server.py', 'LICENSE', 'blender_mcp/server.py', 'blender_mcp/config.py',
  'blender_mcp/bundled/addon.py']) {
  if (!existsSync(path.join(blenderMcp, name))) fail(`Blender MCP 扩展不完整：缺少 ${name}`)
}
for (const name of ['skillhub.py', 'skill_market.py', 'skill_market_api.py', 'skill_market_login.py']) {
  if (!existsSync(path.join(core, 'ruojing', name))) fail('在线技能市场模块缺失：' + name)
}
if (spawnSync(python, ['-c', 'import yaml'], { windowsHide: true }).status !== 0) {
  fail('内置 Python 缺少 PyYAML，请重新运行 npm run prepare:python')
}
const mcpSdk = spawnSync(python, ['-c', 'import mcp'], { windowsHide: true })  // 扩展的服务端依赖
if (mcpSdk.status !== 0) fail('内置 Python 缺少 mcp SDK，请重新运行 npm run prepare:python')
if (resources) {
  if (!existsSync(bundledNode)) fail(`内置 Node.js 不存在：${bundledNode}`)
  for (const entry of ['@coding-solo/godot-mcp/build/index.js', 'mcp-remote/dist/proxy.js']) {
    if (!existsSync(path.join(resources, 'node', 'node_modules', entry))) fail(`内置 MCP 启动文件缺失：${entry}`)
  }
  if (!existsSync(path.join(core, 'ruojing', 'pinoc-browser.mjs'))) fail('PINOC 浏览器启动模块缺失')
  const dslCompiler = path.join(resources, 'dsl', 'dist', 'rjc.mjs')
  if (!existsSync(dslCompiler)) fail(`内置 DSL 编译器不存在：${dslCompiler}`)
  const dslVersion = spawnSync(bundledNode, [dslCompiler, 'version'], { encoding: 'utf8', windowsHide: true })
  if (dslVersion.status !== 0 || !dslVersion.stdout.startsWith('rjc ')) fail('内置 DSL 编译器无法运行')
  for (const name of ['LICENSE', 'runtime.json']) {
    if (!existsSync(path.join(resources, 'node', name))) fail(`内置 Node.js 缺少 ${name}`)
  }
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
  RUOJING_BLENDER_PLUGIN: blenderPlugin,
  RUOJING_BASE_URL: `http://127.0.0.1:${port}`, PYTHONNOUSERSITE: '1', PYTHONUNBUFFERED: '1', PYTHONUTF8: '1' }
delete env.PYTHONPATH
delete env.PYTHONHOME
const withoutToolchains = process.argv.includes('--without-toolchains')
if (withoutToolchains) {
  // Check a fresh user's missing-toolchain experience without modifying this machine.
  env.PATH = path.join(process.env.SystemRoot || 'C:\\Windows', 'System32')
  for (const key of ['RUOJING_CARGO', 'RUOJING_RUSTC', 'RUOJING_RUSTUP']) delete env[key]
}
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
  if (health.version !== expectedVersion) fail(`Core 版本不一致：期望 ${expectedVersion}，实际 ${health.version}`)
  console.log(`✓ core 已启动（${((Date.now() - started) / 1000).toFixed(1)} 秒）：${JSON.stringify(health)}`)
  const page = await fetch(base + '/')
  if (!page.ok || !(await page.text()).includes('<div id="root">')) fail(`前端页面不可用：HTTP ${page.status}`)
  console.log('✓ 前端页面可访问')
  const denied = await fetch(base + '/api/projects')
  if (denied.status !== 401) fail(`未带凭据的请求应返回 401，实际 ${denied.status}`)
  const launchDenied = await fetch(base + '/api/extensions/blender-rt/start', { method: 'POST' })
  if (launchDenied.status !== 401) fail(`Blender GUI 启动接口应要求鉴权，实际 ${launchDenied.status}`)
  const projects = await fetch(base + '/api/projects', { headers: { Authorization: 'Bearer ' + token } })
  if (!projects.ok) fail(`带凭据访问项目列表失败：HTTP ${projects.status}`)
  const marketConfig = await fetch(base + '/api/skill-market/config', { headers: { Authorization: 'Bearer ' + token } })
  if (!marketConfig.ok || (await marketConfig.json()).api_key !== '') fail('在线市场本地配置接口不可用或新安装带有凭据')
  console.log('✓ 在线市场模块与本地配置可用（不访问外网）')
  const examples = await fetch(base + '/api/examples', { headers: { Authorization: 'Bearer ' + token } })
  if (!examples.ok || !(await examples.json()).length) fail(`示例游戏列表不可用：HTTP ${examples.status}`)
  const mcpList = await fetch(base + '/api/extensions/mcp', { headers: { Authorization: 'Bearer ' + token } })
  if (!mcpList.ok) fail(`读取 MCP 扩展失败：HTTP ${mcpList.status}`)
  const mcps = await mcpList.json()
  const bundledMcp = mcps.find((item) => item.id === 'mcp-blender')
  if (!bundledMcp) fail('随包的 Blender MCP 未注册到扩展列表')
  if (bundledMcp.transport !== 'stdio' || bundledMcp.args[0] !== path.join(blenderMcp, 'mcp_server.py')) {
    fail(`Blender MCP 启动配置异常：${JSON.stringify({ transport: bundledMcp.transport, args: bundledMcp.args })}`)
  }
  for (const [id, transport] of Object.entries({
    'mcp-godot': 'stdio', 'mcp-cocos': 'http', 'mcp-unreal': 'http', 'mcp-unity': 'http', 'mcp-pinoc': 'stdio',
  })) {
    const item = mcps.find(entry => entry.id === id)
    if (item?.transport !== transport || item.enabled !== false || item.trusted !== false) {
      fail(`随包 MCP 配置不完整或默认状态有误：${id}`)
    }
  }
  console.log('✓ 随包 Blender、Godot、Cocos、Unreal、Unity 和 PINOC MCP 已注册')
  console.log('✓ 鉴权、项目与示例接口正常')
  const created = await fetch(base + '/api/projects', { method: 'POST',
    headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: '离线 3D 检查', engine: 'web', dimension: '3d' }) })
  if (!created.ok) fail(`创建离线 3D 工程失败：HTTP ${created.status}`)
  const project = await created.json()
  for (const file of ['index.html', 'vendor/three/three.module.js', 'vendor/three/three.core.js',
    'vendor/three/addons/loaders/GLTFLoader.js', 'vendor/three/addons/controls/OrbitControls.js',
    'vendor/three/addons/utils/BufferGeometryUtils.js',
    'vendor/three/addons/postprocessing/EffectComposer.js', 'vendor/three/addons/postprocessing/RenderPass.js',
    'vendor/three/addons/postprocessing/ShaderPass.js', 'vendor/three/addons/postprocessing/Pass.js',
    'vendor/three/addons/postprocessing/MaskPass.js', 'vendor/three/addons/postprocessing/UnrealBloomPass.js',
    'vendor/three/addons/postprocessing/OutputPass.js', 'vendor/three/addons/postprocessing/FXAAPass.js',
    'vendor/three/addons/postprocessing/FilmPass.js', 'vendor/three/addons/shaders/CopyShader.js',
    'vendor/three/addons/shaders/LuminosityHighPassShader.js', 'vendor/three/addons/shaders/OutputShader.js',
    'vendor/three/addons/shaders/FXAAShader.js', 'vendor/three/addons/shaders/VignetteShader.js',
    'vendor/three/addons/shaders/FilmShader.js', 'vendor/three/addons/utils/SkeletonUtils.js',
    'vendor/three/addons/environments/RoomEnvironment.js']) {
    const response = await fetch(base + `/api/projects/${project.id}/file?path=${encodeURIComponent(file)}`,
      { headers: { Authorization: 'Bearer ' + token } })
    if (!response.ok) fail(`离线 3D 工程缺少 ${file}：HTTP ${response.status}`)
    const { content } = await response.json()
    if (file === 'index.html' && !content.includes('./vendor/three/three.module.js')) fail('离线 3D 工程未使用本地 Three.js')
  }
  // LICENSE has no text-editor extension; verify it through the file tree instead.
  const treeResponse = await fetch(base + `/api/projects/${project.id}/files`, { headers: { Authorization: 'Bearer ' + token } })
  if (!treeResponse.ok) fail(`读取离线 3D 工程文件列表失败：HTTP ${treeResponse.status}`)
  const containsLicense = nodes => nodes.some(node => node.path === 'vendor/three/LICENSE' ||
    (Array.isArray(node.children) && containsLicense(node.children)))
  if (!containsLicense(await treeResponse.json())) fail('离线 3D 工程缺少 Three.js LICENSE')
  console.log('✓ 离线 3D 脚手架及 GLTFLoader / OrbitControls 完整')
  const auth = { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' }
  const harborId = 'tpl_00000000a11a'
  const remix = await fetch(base + `/api/templates/${harborId}/remix`, {
    method: 'POST', headers: auth,
    body: JSON.stringify({ name: '雨港模板安装检查', target_engine: 'web', target_dimension: '3d' }),
  })
  if (remix.status !== 201) throw Error(`从雨港模板创建网页项目失败：HTTP ${remix.status} ${await remix.text()}`)
  const { project: harbor } = await remix.json()
  if (harbor.engine !== 'web' || harbor.dimension !== '3d' || harbor.template_source?.id !== harborId ||
      harbor.template_source.reference_archive !== 'template-source.zip') throw Error('雨港网页项目的引擎、维度或模板来源错误')
  console.log('✓ 雨港模板已成功创建 HTML5 3D 独立项目（HTTP 201）')
  // Isolated fixture only: verify bundled APIs without a model call or a real-player verdict.
  const iterationRequest = async (url, method = 'GET', body) => {
    const response = await fetch(base + url, { method, headers: auth,
      ...(body ? { body: JSON.stringify(body) } : {}) })
    if (!response.ok) fail('创作迭代接口失败：' + method + ' ' + url + ' HTTP ' + response.status)
    return response.json()
  }
  const validationBrief = { question: '玩家是否理解资源选择', features: ['收集与消耗资源'],
    excluded: '商店与装备', keep_if: '愿意主动尝试不同选择', change_if: '无法理解操作提示', max_tokens: 12000 }
  const iterationProject = await iterationRequest('/api/projects', 'POST', {
    name: '创作迭代安装检查（合成夹具）', engine: 'web', dimension: '2d',
    creation_stage: 'prototype', validation_brief: validationBrief,
  })
  if (iterationProject.creation_stage !== 'prototype' ||
      JSON.stringify(iterationProject.validation_brief) !== JSON.stringify(validationBrief)) {
    fail('安装资源未保存创作阶段或验证卡')
  }
  const iterationPath = '/api/projects/' + iterationProject.id + '/iterations'
  const iterationDenied = await fetch(base + iterationPath)
  if (iterationDenied.status !== 401) fail('真人反馈接口未要求鉴权')
  const iterationBefore = await iterationRequest(iterationPath)
  const iterationBody = { request_id: 'packaged-iteration-smoke', expected_revision: iterationBefore.current_revision,
    reviewer: '安装检查合成夹具', player: 'self', understanding: 'unknown', replay: 'unknown',
    observations: '仅用于验证安装资源的持久化流程，不代表实际玩家观察', highlights: '',
    decision: 'adjust', reason: '检查反馈来源是否保留', next_change: '增加资源提示并重新验证', confirmed: true }
  const iterationSaved = await iterationRequest(iterationPath, 'POST', iterationBody)
  const iterationRetry = await iterationRequest(iterationPath, 'POST', iterationBody)
  const iterationList = await iterationRequest(iterationPath)
  const iterationDraft = await iterationRequest(iterationPath + '/' + iterationSaved.id + '/draft')
  const iterationRuns = await iterationRequest('/api/projects/' + iterationProject.id + '/runs')
  if (iterationSaved.revision !== iterationBefore.current_revision || !iterationSaved.version_id ||
      iterationRetry.id !== iterationSaved.id || iterationList.items.length !== 1 ||
      iterationDraft.feedback_id !== iterationSaved.id || !iterationDraft.text.includes(iterationBody.next_change) ||
      iterationRuns.length !== 0) fail('安装资源的反馈保存、幂等重试或任务草稿不符合预期')
  console.log('✓ 创作阶段、验证卡、版本绑定反馈与任务草稿完整（合成夹具，未调用模型）')
  const toolchainsDenied = await fetch(base + '/api/engines/toolchains')
  if (toolchainsDenied.status !== 401) fail(`工具链检测接口应要求鉴权：HTTP ${toolchainsDenied.status}`)
  const toolchainsResponse = await fetch(base + '/api/engines/toolchains', { headers: auth })
  if (!toolchainsResponse.ok) fail(`工具链检测失败：HTTP ${toolchainsResponse.status}`)
  const toolchains = await toolchainsResponse.json()
  for (const [engine, files] of Object.entries({
    wechat: ['project.config.json', 'app.js', 'app.json', 'pages/index/index.wxml'],
    android: ['settings.gradle', 'build.gradle', 'app/build.gradle', 'app/src/main/AndroidManifest.xml'],
  })) {
    if (toolchains[engine]?.platform !== engine || !toolchains[engine]?.ready?.source_export) {
      fail(`本机工具链未注册或缺少源码导出能力：${engine}`)
    }
    const response = await fetch(base + '/api/projects', { method: 'POST', headers: auth,
      body: JSON.stringify({ name: `${engine} 安装资源检查`, engine, dimension: '2d' }) })
    if (!response.ok) fail(`创建 ${engine} 工程失败：HTTP ${response.status}`)
    const project = await response.json()
    for (const file of files) {
      const fileResponse = await fetch(base + `/api/projects/${project.id}/file?path=${encodeURIComponent(file)}`, { headers: auth })
      if (!fileResponse.ok || !(await fileResponse.json()).content) fail(`${engine} 工程缺少 ${file}`)
    }
    const exported = await fetch(base + `/api/projects/${project.id}/build`, { method: 'POST', headers: auth,
      body: JSON.stringify({ action: 'export', target: 'source' }) })
    if (!exported.ok) fail(`${engine} 源码导出失败：HTTP ${exported.status}`)
    const result = await exported.json()
    if (!result.ok || result.details?.verification !== 'source_exported' || !result.artifacts?.length) {
      fail(`${engine} 源码导出结果异常：${JSON.stringify(result)}`)
    }
    console.log(`✓ ${engine} 工具链、工程模板与源码导出完整（未执行平台编译或运行）`)
  }
  const aotCreated = await fetch(base + '/api/projects', { method: 'POST', headers: auth,
    body: JSON.stringify({ name: 'AOT 桌面模板检查', engine: 'aot', dimension: '2d' }) })
  if (!aotCreated.ok) fail(`创建 AOT 工程失败：HTTP ${aotCreated.status}`)
  const aot = await aotCreated.json()
  for (const file of ['src/lib.rs', 'src/main.rs', 'src/windows.rs', '.cargo/config.toml', 'web/main.js']) {
    const response = await fetch(base + `/api/projects/${aot.id}/file?path=${encodeURIComponent(file)}`, { headers: auth })
    if (!response.ok) fail(`AOT 工程缺少 ${file}：HTTP ${response.status}`)
    const { content } = await response.json()
    if (file === 'src/windows.rs' && !content.includes('CreateWindowExW')) fail('AOT Windows 窗口模板缺失')
    if (file === 'src/main.rs' && !content.includes('--window-smoke')) fail('AOT 主入口仍为旧控制台模板')
  }
  console.log('✓ 安装资源中的 AOT 共享核心、Windows 窗口宿主与 Web 模板完整')
  if (withoutToolchains) {
    const response = await fetch(base + `/api/projects/${aot.id}/build`, { method: 'POST', headers: auth,
      body: JSON.stringify({ action: 'export', target: 'windows' }) })
    if (!response.ok) fail(`缺少工具链时未返回构建结果：HTTP ${response.status}`)
    const result = await response.json()
    if (result.ok || result.error_code !== 'AOT_TOOLCHAIN_UNAVAILABLE' || !result.log.includes('Cargo')) {
      fail(`缺少 Rust 时应明确报告先决条件不足：${JSON.stringify(result)}`)
    }
    console.log('✓ 隔离 PATH 后明确提示缺少 Rust 工具链，不会误报导出成功')
  }
} finally {
  child.kill()
  await new Promise((r) => (child.exitCode !== null ? r() : child.once('exit', r)))
  rmSync(home, { recursive: true, force: true })
}
