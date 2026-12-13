// 生成安装包随附的许可文件：desktop/.stage/legal/ 下的 LICENSE、NOTICE 与 THIRD_PARTY_NOTICES.txt。
// 第三方部分按实际打包的内容收集：web/dist 的生产依赖、内置 Python、Rust crate、Node.js 与 Blender 实时插件。
// MIT、BSD、ISC 等许可证要求随副本保留版权与许可文本，Apache-2.0 还要求附带上游 NOTICE。
import { spawnSync } from 'node:child_process'
import { copyFileSync, existsSync, mkdirSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const desktop = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const root = path.join(desktop, '..')
const target = path.join(desktop, '.stage', 'legal')
const blenderPlugin = path.join(root, 'integrations', 'dsh-blender-plugin')
const nodeInstall = path.join(desktop, '.stage', 'node')
const LEGAL_FILE = /^(licen[cs]e|copying|notice)(\.|-|$)/i

const read = file => readFileSync(file, 'utf8').replace(/^\uFEFF/, '').replace(/\r\n/g, '\n').trim()
const legalFiles = dir => existsSync(dir) ? readdirSync(dir).filter(name => LEGAL_FILE.test(name) && statSync(path.join(dir, name)).isFile()).sort().map(name => path.join(dir, name)) : []

// 每个软件包：名称、版本、许可证标识与许可文本；文本相同的合并列出，避免重复几百份 Apache-2.0 全文。
function section(title, packages) {
  const groups = new Map()
  for (const item of packages) {
    // 未随包附带许可文件的，列出作者与来源，并指向许可证的 SPDX 标准文本。
    const text = item.files.map(file => `--- ${path.basename(file)} ---\n${read(file)}`).join('\n\n')
      || [`（该软件包未随附许可证文本。许可证：${item.license || '未声明'}，标准文本见 https://spdx.org/licenses/）`,
        item.authors?.length ? `作者：${item.authors.join('，')}` : '', item.source ? `来源：${item.source}` : ''].filter(Boolean).join('\n')
    if (!groups.has(text)) groups.set(text, [])
    groups.get(text).push(`${item.name} ${item.version}（${item.license || '未声明'}）`)
  }
  const body = [...groups].map(([text, names]) => `适用于：\n${names.sort().map(name => `  - ${name}`).join('\n')}\n\n${text}`)
  return `${'='.repeat(79)}\n${title}（${packages.length} 个）\n${'='.repeat(79)}\n\n${body.join(`\n\n${'-'.repeat(79)}\n\n`)}`
}

function webPackages() {
  const lock = JSON.parse(readFileSync(path.join(root, 'web', 'package-lock.json'), 'utf8'))
  return Object.entries(lock.packages).filter(([key, info]) => key && !info.dev).map(([key, info]) => {
    const dir = path.join(root, 'web', key)
    if (!existsSync(dir)) throw Error(`缺少 web/${key}，请先在 web/ 运行 npm install`)
    return { name: key.replace(/^.*node_modules\//, ''), version: info.version, license: info.license, files: legalFiles(dir) }
  })
}

function desktopPackages() {
  const lock = JSON.parse(read(path.join(desktop, 'package-lock.json')))
  return Object.entries(lock.packages).filter(([key, info]) => key && !info.dev).map(([key, info]) => ({
    name: key.replace(/^.*node_modules\//, ''), version: info.version, license: info.license,
    files: legalFiles(path.join(nodeInstall, key)),
  }))
}

function dslCompilerPackages() {
  // TypeScript is a development dependency but its parser is bundled into rjc.mjs.
  const require = createRequire(import.meta.url)
  const manifest = require.resolve('typescript/package.json', { paths: [path.join(root, 'dsl'), path.join(root, 'web')] })
  const dir = path.dirname(manifest)
  const info = JSON.parse(readFileSync(manifest, 'utf8'))
  const notice = path.join(dir, 'ThirdPartyNoticeText.txt')
  return [{ name: info.name, version: info.version, license: info.license,
    files: [...legalFiles(dir), ...(existsSync(notice) ? [notice] : [])] }]
}

function pythonPackages() {
  const runtime = path.join(desktop, 'python-runtime')
  const sitePackages = path.join(runtime, 'Lib', 'site-packages')
  if (!existsSync(sitePackages)) throw Error('缺少内置 Python，请先运行 npm run prepare:python')
  const packages = [{ name: 'Python（Windows embeddable）', version: '3.12', license: 'PSF-2.0', files: [path.join(runtime, 'LICENSE.txt')] }]
  for (const name of readdirSync(sitePackages).filter(name => name.endsWith('.dist-info')).sort()) {
    const info = path.join(sitePackages, name)
    const metadata = read(path.join(info, 'METADATA'))
    const field = key => metadata.match(new RegExp(`^${key}: (.+)$`, 'm'))?.[1].trim()
    const classifiers = [...metadata.matchAll(/^Classifier: License :: (.+)$/gm)].map(match => match[1])
    // PEP 639 把许可文件放在 licenses/ 子目录（可能再按来源分层），旧格式放在 dist-info 根目录。
    const nested = dir => readdirSync(dir).flatMap(entry => {
      const full = path.join(dir, entry)
      return statSync(full).isDirectory() ? nested(full) : [full]
    })
    const files = [...legalFiles(info), ...(existsSync(path.join(info, 'licenses')) ? nested(path.join(info, 'licenses')) : [])]
    const license = field('License-Expression') || (field('License')?.length <= 60 ? field('License') : '') || classifiers.join('; ')
    packages.push({ name: field('Name'), version: field('Version'), license, files: [...new Set(files)] })
  }
  return packages
}

function rustPackages() {
  const result = spawnSync('cargo', ['metadata', '--format-version', '1', '--locked', '--filter-platform', 'x86_64-pc-windows-msvc',
    '--manifest-path', path.join(desktop, 'src-tauri', 'Cargo.toml')], { encoding: 'utf8', maxBuffer: 256 * 1024 * 1024, windowsHide: true })
  if (result.status !== 0) throw Error(`cargo metadata 失败：${result.stderr}`)
  const metadata = JSON.parse(result.stdout)
  const nodes = new Map(metadata.resolve.nodes.map(node => [node.id, node]))
  const packages = new Map(metadata.packages.map(item => [item.id, item]))
  // 只收集链接进程序的依赖：从桌面壳出发沿普通依赖遍历，构建脚本依赖不进入安装包。
  const linked = new Set(), queue = [metadata.resolve.root]
  while (queue.length) {
    for (const dep of nodes.get(queue.pop()).deps) {
      if (!linked.has(dep.pkg) && dep.dep_kinds.some(kind => kind.kind === null)) { linked.add(dep.pkg); queue.push(dep.pkg) }
    }
  }
  return [...linked].map(id => packages.get(id)).map(item => ({ name: item.name, version: item.version, license: item.license,
    authors: item.authors, source: item.repository, files: legalFiles(path.dirname(item.manifest_path)) }))
}

function skillPackages() {
  const directory = path.join(root, 'core', 'ruojing', 'skillpacks')
  return readdirSync(directory).sort().filter(name => existsSync(path.join(directory, name, 'pack.json'))).flatMap(name => {
    const folder = path.join(directory, name)
    const manifest = JSON.parse(readFileSync(path.join(folder, 'pack.json'), 'utf8'))
    // 若境原创的技能包随若境自身的 LICENSE 分发，不属于第三方软件。
    if (manifest.original) return []
    return [{ name: manifest.name, version: manifest.upstream_version ?? manifest.version, license: manifest.license,
      source: manifest.homepage, files: [path.join(folder, 'LICENSE'), path.join(folder, 'NOTICE')] }]
  })
}

const header = `若境 RuoJing — 第三方软件许可声明 / Third-party notices

本文件列出若境安装包中随附分发的第三方软件及其许可证文本，由 desktop/scripts/third-party-notices.mjs 在打包时生成。
若境自身的许可证见 LICENSE，借鉴与改编的开源作品见 NOTICE。

另外随附：
  - Microsoft Edge WebView2 Runtime 引导程序：依据 Microsoft 软件许可条款分发，缺少 WebView2 时由安装程序调用。
    https://developer.microsoft.com/microsoft-edge/webview2/
  - 安装程序由 NSIS（Nullsoft Scriptable Install System）生成，NSIS 采用 zlib/libpng 许可证。
    https://nsis.sourceforge.io/License
  - 生成的网页游戏会复制 three.js 的构建与扩展文件（MIT），并附带其许可证 vendor/three/LICENSE；
    three.js 的许可证也见下方前端部分。`

rmSync(target, { recursive: true, force: true })
mkdirSync(target, { recursive: true })
for (const name of ['LICENSE', 'NOTICE']) copyFileSync(path.join(root, name), path.join(target, name))
const sections = [section('前端界面（web/dist）', webPackages()),
  section('试玩画面标注', [{ name: 'modern-screenshot', version: '4.6.6', license: 'MIT',
    files: [path.join(root, 'core', 'ruojing', 'preview_assets', 'modern-screenshot-LICENSE.txt')] }]),
  section('游戏 DSL 编译器（dsl/dist/rjc.mjs）', dslCompilerPackages()),
  section('内置 Python 运行时与 core 依赖', pythonPackages()),
  section('内置游戏开发技能包', skillPackages()),
  section('桌面程序（Tauri / Rust）', rustPackages()),
  section('Node.js 运行时（桌面内置）', [{
    name: 'Node.js', version: JSON.parse(readFileSync(path.join(nodeInstall, 'runtime.json'), 'utf8')).version,
    license: 'MIT + bundled dependencies', files: [path.join(nodeInstall, 'LICENSE')]
  }]),
  section('Godot 与 PINOC MCP（随安装包）', desktopPackages()),
  section('Blender 实时通道（项目内置）', [
    { name: 'dsh-blender-plugin runtime', version: '2.1.0', license: 'BSD-3-Clause', files: [path.join(blenderPlugin, 'LICENSE')] },
    { name: 'DSH Blender Bridge addon', version: '1.7', license: 'MIT', files: [path.join(blenderPlugin, 'THIRD_PARTY_NOTICES.md')] },
  ]),
  section('Blender MCP 扩展（随安装包）', [{
    name: 'mcp-for-blender', version: '2.2.2', license: 'MIT', source: 'https://github.com/ahujasid/mcp-for-blender',
    files: [path.join(root, 'integrations', 'mcp-for-blender', 'LICENSE')],
  }])]
writeFileSync(path.join(target, 'THIRD_PARTY_NOTICES.txt'), `${header}\n\n${sections.join('\n\n\n')}\n`)
console.log(`许可文件已生成到 ${path.relative(desktop, target)}`)
