import { pathToFileURL } from 'node:url'
import { mkdir, writeFile } from 'node:fs/promises'
import channel from '../update-channel.json' with { type: 'json' }

export const defaultUpdateSource = channel.release_page
const updateSource = env => env.RUOJING_UPDATE_ENDPOINT?.trim() || defaultUpdateSource

export function validateUpdateBuild(env) {
  const required = ['RUOJING_UPDATE_PUBLIC_KEY', 'TAURI_SIGNING_PRIVATE_KEY']
  const missing = required.filter(name => !env[name]?.trim())
  if (missing.length) throw new Error(`签名更新构建缺少配置：${missing.join(', ')}。参见 docs/app-updates.md。`)
  const source = new URL(updateSource(env))
  if (source.protocol !== 'https:' || source.username || source.password || source.hash) {
    throw new Error('RUOJING_UPDATE_ENDPOINT 必须是无账号、密码或锚点的 HTTPS 更新地址。')
  }
}

export function updateBuildConfig(env) {
  validateUpdateBuild(env)
  return {
    bundle: { createUpdaterArtifacts: true },
    plugins: { updater: {
      pubkey: env.RUOJING_UPDATE_PUBLIC_KEY.trim(),
      endpoints: [updateSource(env)],
    } },
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    const config = updateBuildConfig(process.env)
    const stage = new URL('../.stage/', import.meta.url)
    await mkdir(stage, { recursive: true })
    await writeFile(new URL('updater-config.json', stage), JSON.stringify(config, null, 2) + '\n', 'utf8')
    console.log('更新构建配置已就绪；签名密钥不会写入日志或更新清单。')
  } catch (error) { console.error(error.message); process.exitCode = 1 }
}
