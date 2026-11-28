// 准备安装包内置的 Python 运行时：官方 Windows embeddable Python + core 依赖。
// 产物在 desktop/python-runtime/，由 tauri build 作为资源 python/ 打包。
// 用法：node scripts/prepare-python.mjs [--lock]
//   --lock  升级 Core 运行时与 CI 依赖锁，再用新锁准备内置 Python。
import { spawnSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { copyFileSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

// 版本与哈希一起锁定。哈希来源：下载后先与 python.org 发布接口公布的 MD5
// （1e86b04bc7d27c5c06edf8f617e1184a，11094114 字节）核对一致，再计算 SHA-256。
const PYTHON = {
  version: '3.12.8',
  tag: 'python312',
  url: 'https://www.python.org/ftp/python/3.12.8/python-3.12.8-embed-amd64.zip',
  sha256: '8d3f33be9eb810f23c102f08475af2854e50484b8e4e06275e937be61ce3d2fb',
}
const IMPORTS = ['fastapi', 'uvicorn', 'httpx', 'pydantic', 'cryptography', 'websockets', 'mcp', 'yaml']

const desktop = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const requirements = path.join(desktop, '..', 'core', 'requirements.txt')
const runtimeLock = path.join(desktop, '..', 'core', 'requirements.lock')
const cache = path.join(desktop, '.cache')
const runtime = path.join(desktop, 'python-runtime')
const sitePackages = path.join(runtime, 'Lib', 'site-packages')
const lock = process.argv.includes('--lock')

function run(cmd, args, options = {}) {
  const result = spawnSync(cmd, args, { stdio: 'inherit', windowsHide: true, ...options })
  if (result.error) throw result.error
  if (result.status !== 0) throw Error(`${cmd} ${args.join(' ')} 退出码 ${result.status}`)
  return result
}

/** 构建机上用于运行 pip 的 Python（只负责下载 wheel，不进入安装包）。 */
function hostPython() {
  const candidates = process.env.RUOJING_BUILD_PYTHON ? [[process.env.RUOJING_BUILD_PYTHON]]
    : process.platform === 'win32' ? [['python'], ['py', '-3']] : [['python3'], ['python']]
  for (const [cmd, ...args] of candidates) {
    const r = spawnSync(cmd, [...args, '-m', 'pip', '--version'], { windowsHide: true })
    if (r.status === 0) return [cmd, ...args]
  }
  throw Error('构建需要带 pip 的 Python（任意 3.x），或设置 RUOJING_BUILD_PYTHON')
}

async function download() {
  mkdirSync(cache, { recursive: true })
  const file = path.join(cache, path.basename(PYTHON.url))
  if (!existsSync(file)) {
    console.log(`下载 ${PYTHON.url}`)
    const response = await fetch(PYTHON.url)
    if (!response.ok) throw Error(`下载失败：HTTP ${response.status}`)
    writeFileSync(file, Buffer.from(await response.arrayBuffer()))
  }
  const digest = createHash('sha256').update(readFileSync(file)).digest('hex')
  if (digest !== PYTHON.sha256) {
    rmSync(file, { force: true })
    throw Error(`Python 安装包校验失败：期望 ${PYTHON.sha256}，实际 ${digest}。已删除缓存，请重试。`)
  }
  return file
}

async function main() {
  if (process.platform !== 'win32') throw Error('内置 Python 目前只为 Windows x64 安装包准备')
  const [cmd, ...prefix] = hostPython()
  if (lock) {
    run(cmd, [...prefix, path.join(desktop, '..', 'core', 'scripts', 'lock_requirements.py'), '--upgrade'])
  }
  if (!existsSync(runtimeLock)) throw Error('缺少 core/requirements.lock，请恢复该文件或使用 --lock 生成依赖锁')
  const archive = await download()
  rmSync(runtime, { recursive: true, force: true })
  mkdirSync(runtime, { recursive: true })
  // 用 Windows 10+ 自带的 bsdtar 解压 zip；不用 PATH 里的 tar，Git 自带的 GNU tar 会把 "D:" 当成远程主机。
  const tar = path.join(process.env.SystemRoot || 'C:\\Windows', 'System32', 'tar.exe')
  run(tar, ['-xf', archive, '-C', runtime])

  // embeddable 版的 sys.path 完全由 ._pth 决定（忽略 PYTHONPATH 与用户目录），
  // 在这里加入 site-packages；core 源码由 uvicorn --app-dir 加入。
  writeFileSync(path.join(runtime, `${PYTHON.tag}._pth`),
    [`${PYTHON.tag}.zip`, '.', 'Lib\\site-packages', 'import site', ''].join('\r\n'))

  const target = ['--target', sitePackages, '--platform', 'win_amd64', '--python-version', '3.12',
    '--implementation', 'cp', '--only-binary=:all:', '--no-compile', '--disable-pip-version-check']
  run(cmd, [...prefix, '-m', 'pip', 'install', ...target, '--require-hashes', '-r', runtimeLock, '-r', requirements])
  copyFileSync(new URL('./embedded-sitecustomize.py', import.meta.url), path.join(runtime, 'sitecustomize.py'))

  // 用内置解释器预编译，避免首次启动时在安装目录里写字节码，同时确认依赖可导入。
  const python = path.join(runtime, 'python.exe')
  run(python, ['-m', 'compileall', '-q', '-j', '0', sitePackages], { stdio: ['ignore', 'ignore', 'inherit'] })
  run(python, ['-c', `import ${IMPORTS.join(', ')}; import sys; print('内置 Python 就绪：', sys.version.split()[0])`])
  writeFileSync(path.join(runtime, 'ruojing-runtime.json'), JSON.stringify({
    python: PYTHON.version, sha256: PYTHON.sha256, prepared_at: new Date().toISOString(),
  }, null, 2))
}

main().catch((error) => {
  console.error(error.message)
  process.exit(1)
})
