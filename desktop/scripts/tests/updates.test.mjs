import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, writeFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { atomgitDownloadUrl, makeManifest } from '../make-update-manifest.mjs'
import { validateUpdateBuild, updateBuildConfig } from '../prepare-update-config.mjs'

test('发布清单保留中文说明、版本、时间和对应平台签名', async () => {
  const directory = await mkdtemp(path.join(tmpdir(), 'ruojing-manifest-test-'))
  try {
    const installer = path.join(directory, '若境_0.4.1_x64-setup.exe')
    // 隔离的合成文件，仅检查发布清单组装，不代表真实安装包或签名验证。
    await writeFile(installer, 'synthetic manifest test fixture; not an executable')
    const signature = Buffer.from('untrusted comment: synthetic manifest test signature\nfixture').toString('base64')
    await writeFile(`${installer}.sig`, `${signature}\n`)
    const args = { installer, version: '0.4.1', notes: '新增应用更新\n保留现有项目', downloadUrl: 'https://releases.example.com/若境_0.4.1_x64-setup.exe', publishedAt: '2026-11-04T12:00:00+08:00' }
    const manifest = await makeManifest(args)
    assert.equal(manifest.version, '0.4.1')
    assert.equal(manifest.notes, args.notes)
    assert.equal(manifest.pub_date, '2026-11-04T04:00:00.000Z')
    assert.equal(manifest.platforms['windows-x86_64'].signature, signature)
    assert.equal(decodeURI(manifest.platforms['windows-x86_64'].url), args.downloadUrl)
    const atomgitUrl = atomgitDownloadUrl('0.4.1', path.basename(installer))
    assert.equal(atomgitUrl, 'https://api.atomgit.com/api/v5/repos/xiaofengxi/RuoJing/releases/v0.4.1/attach_files/' + encodeURIComponent(path.basename(installer)) + '/download')
    assert.equal((await makeManifest({ ...args, downloadUrl: atomgitUrl })).platforms['windows-x86_64'].url, atomgitUrl)
    assert.ok(atomgitDownloadUrl('0.4.1', path.basename(installer), '0.4.1').includes('/releases/0.4.1/'))
    await assert.rejects(makeManifest({ ...args, version: '0.4.2' }), /文件名/)
    await assert.rejects(makeManifest({ ...args, downloadUrl: 'https://releases.example.com/tag/v0.4.1' }), /同名安装包/)
    await rm(`${installer}.sig`)
    await assert.rejects(makeManifest(args), /ENOENT/)
  } finally { await rm(directory, { recursive: true, force: true }) }
})

test('签名构建需要配置公钥和私钥，默认使用 AtomGit 发布源', () => {
  assert.throws(() => validateUpdateBuild({}), /缺少配置/)
  assert.doesNotThrow(() => validateUpdateBuild({
    RUOJING_UPDATE_ENDPOINT: 'https://releases.example.com/latest.json',
    RUOJING_UPDATE_PUBLIC_KEY: 'synthetic-config-test-public-key',
    TAURI_SIGNING_PRIVATE_KEY: 'synthetic-config-test-private-key',
  }))
  const defaults = updateBuildConfig({
    RUOJING_UPDATE_PUBLIC_KEY: 'synthetic-public-key',
    TAURI_SIGNING_PRIVATE_KEY: 'synthetic-private-key',
  })
  assert.deepEqual(defaults.plugins.updater.endpoints, ['https://atomgit.com/xiaofengxi/RuoJing/releases'])
})

test('Tauri 合并配置使用同一发布公钥，但不写入私钥或密码', () => {
  const config = updateBuildConfig({
    RUOJING_UPDATE_ENDPOINT: 'https://releases.example.com/latest.json',
    RUOJING_UPDATE_PUBLIC_KEY: ' synthetic-public-key ',
    TAURI_SIGNING_PRIVATE_KEY: 'synthetic-private-key',
    TAURI_SIGNING_PRIVATE_KEY_PASSWORD: 'synthetic-password',
  })
  assert.equal(config.bundle.createUpdaterArtifacts, true)
  assert.equal(config.plugins.updater.pubkey, 'synthetic-public-key')
  assert.deepEqual(config.plugins.updater.endpoints, ['https://releases.example.com/latest.json'])
  assert.ok(!JSON.stringify(config).includes('synthetic-private-key'))
  assert.ok(!JSON.stringify(config).includes('synthetic-password'))
})
