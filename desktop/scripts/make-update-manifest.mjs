import { readFile, stat, mkdir, writeFile, rename } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { parseArgs } from 'node:util'
import channel from '../update-channel.json' with { type: 'json' }

const desktop = fileURLToPath(new URL('../', import.meta.url))

export function atomgitDownloadUrl(version, filename, tag = `v${version}`) {
  const [owner, repo] = new URL(channel.release_page).pathname.split('/').filter(Boolean)
  if (!tag.trim()) throw new Error('Release 标签不能为空。')
  return `https://api.atomgit.com/api/v5/repos/${owner}/${repo}/releases/${encodeURIComponent(tag)}/attach_files/${encodeURIComponent(filename)}/download`
}

function downloadFilename(url) {
  const parts = url.pathname.split('/').filter(Boolean)
  if (url.hostname === 'api.atomgit.com' && parts.length === 10
      && parts[0] === 'api' && parts[1] === 'v5' && parts[2] === 'repos'
      && parts[5] === 'releases' && parts[7] === 'attach_files' && parts[9] === 'download') {
    return decodeURIComponent(parts[8])
  }
  return decodeURIComponent(parts.at(-1) || '')
}

/** 组合已由 Tauri 签名的安装包发布信息；实际签名验证由客户端负责。 */
export async function makeManifest({ installer, downloadUrl, version, notes = '', publishedAt = new Date().toISOString() }) {
  const name = path.basename(installer)
  if (!/^\d+\.\d+\.\d+(?:-[\w.-]+)?(?:\+[\w.-]+)?$/.test(version)) throw new Error('版本必须是语义化版本号。')
  if (!name.endsWith(`_${version}_x64-setup.exe`)) throw new Error('安装包文件名必须与发布版本及 Windows x64 平台一致。')
  if (!(await stat(installer)).isFile() || (await stat(installer)).size === 0) throw new Error('安装包不存在或为空。')
  const url = new URL(downloadUrl)
  if (url.protocol !== 'https:' || url.username || url.password || url.hash) throw new Error('安装包下载地址必须是 HTTPS。')
  if (downloadFilename(url) !== name) throw new Error('下载地址必须指向同名安装包文件，不能使用 Release 页面地址。')
  const signature = (await readFile(`${installer}.sig`, 'utf8')).trim()
  if (!signature || !Buffer.from(signature, 'base64').toString('utf8').startsWith('untrusted comment:')) {
    throw new Error('缺少 Tauri 生成的有效格式 .sig 文件，请使用 npm run dist:update 构建。')
  }
  const date = new Date(publishedAt)
  if (Number.isNaN(date.getTime())) throw new Error('发布时间无效。')
  return {
    version, notes, pub_date: date.toISOString(),
    platforms: { 'windows-x86_64': { signature, url: url.href } },
  }
}

async function main() {
  const { values } = parseArgs({ options: {
    installer: { type: 'string' }, url: { type: 'string' }, notes: { type: 'string' },
    output: { type: 'string' }, 'pub-date': { type: 'string' }, tag: { type: 'string' },
  } })
  const { version } = JSON.parse(await readFile(path.join(desktop, 'package.json'), 'utf8'))
  const installer = path.resolve(values.installer || path.join(desktop, `src-tauri/target/release/bundle/nsis/若境_${version}_x64-setup.exe`))
  const manifest = await makeManifest({
    installer, downloadUrl: values.url || atomgitDownloadUrl(version, path.basename(installer), values.tag), version,
    notes: values.notes ? await readFile(values.notes, 'utf8') : '', publishedAt: values['pub-date'],
  })
  const output = path.resolve(values.output || path.join(path.dirname(installer), 'latest.json'))
  await mkdir(path.dirname(output), { recursive: true })
  await writeFile(`${output}.tmp`, JSON.stringify(manifest, null, 2) + '\n', 'utf8')
  await rename(`${output}.tmp`, output)
  console.log(`已生成 ${output}。请先上传安装包与 .sig，再发布 latest.json；此命令未上传任何文件。`)
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch(error => { console.error(error.message); process.exitCode = 1 })
}
