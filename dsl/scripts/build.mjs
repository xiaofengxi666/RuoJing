// 用 esbuild 把编译器打成单文件 dist/rjc.mjs —— 打包版若境不带 TypeScript，Node 直接运行。
// esbuild 优先取 dsl/node_modules，开发机未装 dsl 依赖时退回 web/node_modules（桌面打包同样用它）。
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const dsl = path.dirname(path.dirname(fileURLToPath(import.meta.url)))
const require = createRequire(import.meta.url)
let esbuildPath
for (const base of [dsl, path.join(dsl, '..', 'web')]) {
  try { esbuildPath = require.resolve('esbuild', { paths: [base] }); break } catch { /* 继续找下一个 */ }
}
if (!esbuildPath) throw Error('缺少 esbuild：请先在 dsl/ 或 web/ 安装依赖')
const esbuild = await import(pathToFileURL(esbuildPath).href)

await esbuild.build({
  entryPoints: [path.join(dsl, 'src', 'cli.ts')],
  outfile: path.join(dsl, 'dist', 'rjc.mjs'),
  bundle: true,
  format: 'esm',
  platform: 'node',
  target: 'node18',
  nodePaths: [path.join(dsl, '..', 'web', 'node_modules')],
  // TypeScript is CommonJS and needs createRequire when bundled into an ES module.
  banner: { js: '// @ruojing/dsl compiled output\nimport { createRequire as __rjcRequire } from "node:module"; import { fileURLToPath as __rjcFileURLToPath } from "node:url"; import { dirname as __rjcDirname } from "node:path"; const require = __rjcRequire(import.meta.url); const __filename = __rjcFileURLToPath(import.meta.url); const __dirname = __rjcDirname(__filename);' },
  // cli.ts 顶层不含副作用执行（仅参数解析时运行 main），打包后可 import 也可执行。
  logLevel: 'info',
})
console.log('DSL 编译器已打包到 dsl/dist/rjc.mjs')
