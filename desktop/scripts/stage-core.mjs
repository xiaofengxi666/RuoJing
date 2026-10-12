// 把 core 运行所需的文件复制到 desktop/.stage/core，供 electron-builder 打包。
// 开发目录里有测试临时目录、浏览器验收的 Chrome 配置等，不能进入安装包；
// electron-builder 打包前会遍历整个来源目录，所以先复制白名单内容再打包。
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
    // 跳过字节码缓存与隐藏文件；内置 Python 会在首次导入时按需编译 core。
    filter: (source) => {
      const base = path.basename(source)
      return !SKIP.has(base) && !base.endsWith('.pyc') && !(base.startsWith('.') && source !== from)
    },
  })
}
console.log(`core 已暂存到 ${path.relative(desktop, stage)}`)
