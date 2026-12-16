// 把 core 和 Blender 实时插件复制到 desktop/.stage，供 tauri build 作为资源打包。
// 开发目录里有测试临时目录、浏览器验收的 Chrome 配置等，不能进入安装包，所以只复制白名单内容。
import { spawnSync } from 'node:child_process'
import { cpSync, copyFileSync, existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const desktop = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const core = path.join(desktop, '..', 'core')
const starters = path.join(core, 'ruojing', 'game_starters')
const stage = path.join(desktop, '.stage', 'core')
const blenderPlugin = path.join(desktop, '..', 'integrations', 'dsh-blender-plugin')
const blenderStage = path.join(desktop, '.stage', 'dsh-blender-plugin')
const blenderMcp = path.join(desktop, '..', 'integrations', 'mcp-for-blender')
const blenderMcpStage = path.join(desktop, '.stage', 'mcp-for-blender')
const nodeStage = path.join(desktop, '.stage', 'node', 'node.exe')
const python = path.join(desktop, 'python-runtime', 'python.exe')
const INCLUDE = ['ruojing', 'benchmarks', 'requirements.txt', 'pyproject.toml']
const SKIP = new Set(['__pycache__', '.pytest_cache', 'tmp'])

if (!existsSync(python)) throw Error('缺少内置 Python，请先运行 npm run prepare:python')

// Bundled projects cannot fall back to the developer's web/node_modules.
const threeBundle = path.join(core, 'ruojing', 'engines', 'vendor', 'three')
for (const file of ['avatar-baker.mjs', 'THREE_LICENSE.txt', 'PIXIV_LICENSE.txt']) {
  if (!existsSync(path.join(core, 'ruojing', 'modeling', 'vendor', file))) throw Error(`缺少离线动作组件 ${file}，请先运行 web 的 build:motions`)
}
for (const relative of ['three.module.js', 'three.core.js', 'LICENSE', 'addons/loaders/GLTFLoader.js',
  'addons/controls/OrbitControls.js', 'addons/utils/BufferGeometryUtils.js',
  'addons/postprocessing/EffectComposer.js', 'addons/postprocessing/RenderPass.js',
  'addons/postprocessing/ShaderPass.js', 'addons/postprocessing/Pass.js', 'addons/postprocessing/MaskPass.js',
  'addons/postprocessing/UnrealBloomPass.js', 'addons/postprocessing/OutputPass.js',
  'addons/postprocessing/FXAAPass.js', 'addons/postprocessing/FilmPass.js', 'addons/shaders/CopyShader.js',
  'addons/shaders/LuminosityHighPassShader.js', 'addons/shaders/OutputShader.js', 'addons/shaders/FXAAShader.js',
  'addons/shaders/VignetteShader.js', 'addons/shaders/FilmShader.js', 'addons/utils/SkeletonUtils.js',
  'addons/environments/RoomEnvironment.js']) {
  if (!existsSync(path.join(threeBundle, relative))) throw Error(`离线 Three.js 不完整：${relative}`)
}

if (process.platform !== 'win32') throw Error('桌面安装包当前只支持在 Windows 上准备 Node.js 运行时')
if (Number(process.versions.node.split('.')[0]) < 20) throw Error('Blender 实时后端需要 Node.js 20+')
// 将对应版本的完整许可文本一起打包（包含 Node 内置依赖）。下载只发生在构建时，并按版本缓存。
const nodeLicense = path.join(desktop, '.cache', `node-${process.version}-LICENSE`)
if (!existsSync(nodeLicense)) {
  const localLicense = path.join(path.dirname(process.execPath), 'LICENSE')
  let text
  if (existsSync(localLicense)) {
    text = readFileSync(localLicense, 'utf8')
  } else {
    const response = await fetch(`https://raw.githubusercontent.com/nodejs/node/${process.version}/LICENSE`, { signal: AbortSignal.timeout(30_000) })
      .catch(error => { throw Error(`无法下载 Node.js ${process.version} 许可文件；请使用自带 LICENSE 的官方 Node 分发包运行暂存脚本。原因：${error.message}`) })
    if (!response.ok) throw Error(`下载 Node.js ${process.version} 许可文件失败：HTTP ${response.status}`)
    text = await response.text()
  }
  if (!text.startsWith('Node.js is licensed for use as follows:')) throw Error('Node.js 许可文件内容不完整')
  mkdirSync(path.dirname(nodeLicense), { recursive: true })
  writeFileSync(nodeLicense, text)
}
if (!readFileSync(nodeLicense, 'utf8').startsWith('Node.js is licensed for use as follows:')) throw Error('Node.js 许可缓存无效')

rmSync(stage, { recursive: true, force: true })
for (const name of INCLUDE) {
  const from = path.join(core, name)
  if (!existsSync(from)) throw Error(`缺少 core/${name}`)
  cpSync(from, path.join(stage, name), {
    recursive: true,
    // 跳过开发机上的字节码缓存与隐藏文件，下面用内置 Python 重新编译。
    filter: (source) => {
      const base = path.basename(source)
      return source !== starters && !SKIP.has(base) && !base.endsWith('.pyc') && !(base.startsWith('.') && source !== from)
    },
  })
}

// 内置模板按清单复制，保留工程所需的点文件，并在文件缺失或内容不符时终止打包。
for (const entry of readdirSync(starters, { withFileTypes: true })) {
  if (!entry.isDirectory() || !/^tpl_[a-f0-9]{12}$/.test(entry.name)) continue
  const source = path.join(starters, entry.name)
  const target = path.join(stage, 'ruojing', 'game_starters', entry.name)
  const { files, playtests } = JSON.parse(readFileSync(path.join(source, 'template.json'), 'utf8'))
  const packageFiles = ['template.json', 'cover.webp', ...Object.keys(playtests).map(device => `playtests/${device}.json`),
    ...Object.keys(files).map(name => `game/${name}`)]
  for (const name of packageFiles) {
    if (/[:\\]/.test(name) || name.split('/').some(part => !part || part === '.' || part === '..')) {
      throw Error(`模板文件路径无效：${entry.name}/${name}`)
    }
    const from = path.join(source, name)
    // 共享运行库已随 engines/vendor 暂存，由清单校验器核对实际使用的文件。
    if (name.startsWith('game/') && !existsSync(from)) continue
    const destination = path.join(target, name)
    mkdirSync(path.dirname(destination), { recursive: true })
    copyFileSync(from, destination)
  }
}

const catalog = spawnSync(python, ['-B', '-c',
  'import sys; sys.path.insert(0, "."); from ruojing.template_catalog import main; raise SystemExit(main(["check"]))',
], { cwd: stage, encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit'], windowsHide: true })
if (catalog.status !== 0) throw Error(`随包游戏清单校验失败：${catalog.error ?? catalog.status}`)
console.log(`已校验 ${JSON.parse(catalog.stdout).templates.length} 份随包游戏清单`)

if (!existsSync(blenderPlugin)) throw Error('缺少 integrations/dsh-blender-plugin')
rmSync(blenderStage, { recursive: true, force: true })
cpSync(blenderPlugin, blenderStage, {
  recursive: true,
  filter: (source) => {
    const base = path.basename(source)
    return !SKIP.has(base) && base !== 'dsh-blender.config.json' && !base.startsWith('.') && !base.endsWith('.pyc') && !base.endsWith('.bak')
      && !base.endsWith('.tmp') && !base.includes('node_modules')
  },
})

// 随包的 Blender MCP 扩展：安装后在“扩展 → MCP”中直接可见，无需联网安装。
if (!existsSync(path.join(blenderMcp, 'mcp_server.py'))) throw Error('缺少 integrations/mcp-for-blender/mcp_server.py')
rmSync(blenderMcpStage, { recursive: true, force: true })
cpSync(blenderMcp, blenderMcpStage, {
  recursive: true,
  filter: (source) => {
    const base = path.basename(source)
    return !SKIP.has(base) && !base.startsWith('.') && !base.endsWith('.pyc')
  },
})

// 桌面壳没有 Node 运行时，安装包直接携带构建机使用的 node.exe，启动后端不再要求用户手动运行 node。
rmSync(path.dirname(nodeStage), { recursive: true, force: true })
mkdirSync(path.dirname(nodeStage), { recursive: true })
copyFileSync(process.execPath, nodeStage)
copyFileSync(nodeLicense, path.join(path.dirname(nodeStage), 'LICENSE'))
writeFileSync(path.join(path.dirname(nodeStage), 'runtime.json'), JSON.stringify({ version: process.version, arch: process.arch }, null, 2) + '\n')

// 单文件 HTML 由本地编译器生成；运行时不安装依赖，也不依赖开发机的 node_modules。
// 逐项复制安装包的 Node 依赖。嵌套依赖按 lockfile 中的位置复制。
function copyNodePackage(source, destination) {
  mkdirSync(destination, { recursive: true })
  for (const entry of readdirSync(source, { withFileTypes: true })) {
    if (entry.name === 'node_modules') continue
    const from = path.join(source, entry.name)
    const to = path.join(destination, entry.name)
    if (entry.isDirectory()) copyNodePackage(from, to)
    else if (entry.isFile()) copyFileSync(from, to)
    else throw Error(`打包组件包含非普通文件，请安装标准依赖包：${from}`)
  }
}
const webModules = path.join(desktop, '..', 'web', 'node_modules')
for (const name of ['esbuild', `@esbuild/${process.platform}-${process.arch}`, '@babel/parser']) {
  const source = path.join(webModules, name)
  if (!existsSync(source)) throw Error(`缺少打包组件 ${name}，请先安装 web 依赖`)
  copyNodePackage(source, path.join(path.dirname(nodeStage), 'node_modules', name))
}

// 只读源码定位使用内存工程，不加载标准库、tsserver、编译命令或项目插件。
for (const file of ['lib/typescript.js', 'LICENSE.txt', 'ThirdPartyNoticeText.txt']) {
  const target = path.join(path.dirname(nodeStage), 'node_modules', 'typescript', file)
  mkdirSync(path.dirname(target), { recursive: true })
  copyFileSync(path.join(webModules, 'typescript', file), target)
}

const desktopPackages = JSON.parse(readFileSync(path.join(desktop, 'package-lock.json'), 'utf8')).packages
for (const [relative, info] of Object.entries(desktopPackages)) {
  if (!relative || info.dev) continue
  const source = path.join(desktop, relative)
  if (!existsSync(source)) throw Error(`缺少打包组件 ${relative}，请先安装 desktop 依赖`)
  copyNodePackage(source, path.join(path.dirname(nodeStage), relative))
}

// DSL 编译器：先用暂存的 esbuild 打单文件 dist/rjc.mjs，再随包携带——用户机上无 dsl/node_modules。
const dslDir = path.join(desktop, '..', 'dsl')
const dslBundle = path.join(dslDir, 'dist', 'rjc.mjs')
const dslBuild = spawnSync(process.execPath, [path.join(dslDir, 'scripts', 'build.mjs')], { stdio: ['ignore', 'ignore', 'inherit'], windowsHide: true })
if (dslBuild.status !== 0 || !existsSync(dslBundle)) throw Error('DSL 编译器打包失败，请确认 dsl/scripts/build.mjs 可运行')
const dslStage = path.join(path.dirname(nodeStage), '..', 'dsl', 'dist')
mkdirSync(dslStage, { recursive: true })
copyFileSync(dslBundle, path.join(dslStage, 'rjc.mjs'))

// 用内置解释器预编译字节码（版本一致），省去用户首次启动时的编译时间。
const compiled = spawnSync(python, ['-m', 'compileall', '-q', '-j', '0', stage], { stdio: ['ignore', 'ignore', 'inherit'], windowsHide: true })
if (compiled.status !== 0) throw Error(`预编译 core 失败，退出码 ${compiled.status}`)
console.log(`core 已暂存并预编译到 ${path.relative(desktop, stage)}`)
console.log(`Blender 实时插件已暂存到 ${path.relative(desktop, blenderStage)}`)
console.log(`Blender MCP 扩展已暂存到 ${path.relative(desktop, blenderMcpStage)}`)
console.log(`Node.js 运行时已暂存到 ${path.relative(desktop, nodeStage)}`)
