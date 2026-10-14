// 把 core 运行所需的文件复制到 desktop/.stage/core，供 tauri build 作为资源打包。
// 开发目录里有测试临时目录、浏览器验收的 Chrome 配置等，不能进入安装包，所以只复制白名单内容。
import { spawnSync } from 'node:child_process'
import { cpSync, existsSync, rmSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const desktop = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const core = path.join(desktop, '..', 'core')
const stage = path.join(desktop, '.stage', 'core')
const INCLUDE = ['ruojing', 'benchmarks', 'requirements.txt', 'pyproject.toml']
const SKIP = new Set(['__pycache__', '.pytest_cache'])

rmSync(stage, { recursive: true, force: true })
for (const name of INCLUDE) {
  const from = path.join(core, name)
  if (!existsSync(from)) throw Error(`缺少 core/${name}`)
  cpSync(from, path.join(stage, name), {
    recursive: true,
    // 跳过开发机上的字节码缓存与隐藏文件，下面用内置 Python 重新编译。
    filter: (source) => {
      const base = path.basename(source)
      return !SKIP.has(base) && !base.endsWith('.pyc') && !(base.startsWith('.') && source !== from)
    },
  })
}

// 用内置解释器预编译字节码（版本一致），省去用户首次启动时的编译时间。
const python = path.join(desktop, 'python-runtime', 'python.exe')
if (!existsSync(python)) throw Error('缺少内置 Python，请先运行 npm run prepare:python')
const compiled = spawnSync(python, ['-m', 'compileall', '-q', '-j', '0', stage], { stdio: ['ignore', 'ignore', 'inherit'], windowsHide: true })
if (compiled.status !== 0) throw Error(`预编译 core 失败，退出码 ${compiled.status}`)
console.log(`core 已暂存并预编译到 ${path.relative(desktop, stage)}`)
