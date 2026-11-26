import assert from 'node:assert/strict'
import { test } from 'node:test'
import { installedMarketAsset, marketStatus, marketVersion, marketVersions } from '../src/skill-market.ts'
import type { Skill } from '../src/types.ts'

test('the approved version is preferred over a newer pending version', () => {
  const asset = { asset_id: 'isolated-synthetic-asset', latest_version: '2.0.0', public_latest_version: '1.0.0', all_versions: ['1.0.0', '2.0.0'] }
  assert.equal(marketVersion(asset), '1.0.0')
  assert.deepEqual(marketVersions(asset), ['1.0.0', '2.0.0'])
  assert.equal(marketStatus({ ...asset, version_moderation_status: 'PENDING', moderation_status: 'APPROVED' }), '审核中')
})

test('assets with identical IDs from different markets stay distinct', () => {
  const skills = [{ id: 'local-synthetic-skill', marketplace: { market_url: 'https://isolated-a.example', asset_id: 'same-id' } }] as Skill[]
  assert.equal(installedMarketAsset(skills, 'https://isolated-a.example', 'same-id')?.id, 'local-synthetic-skill')
  assert.equal(installedMarketAsset(skills, 'https://isolated-b.example', 'same-id'), undefined)
})

test('Git revisions remain valid versions and acceptance is not publication', () => {
  assert.equal(marketVersion({ asset_id: 'synthetic', latest_version: 'abcd123' }), 'abcd123')
  assert.equal(marketStatus({ asset_id: 'synthetic', publish_result: 'pending_moderation' }), '等待审核')
  assert.equal(marketStatus({ asset_id: 'synthetic', publish_result: 'reviewing' }), '检查中')
})
