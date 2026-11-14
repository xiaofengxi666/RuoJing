import assert from 'node:assert/strict'
import { test } from 'node:test'
import { productionRouteIssue, routeForEngine } from '../src/production-route.ts'

test('HTML selection only applies to Web; Blender remains explicit', () => {
  assert.equal(routeForEngine('html', 'web'), 'html')
  assert.equal(routeForEngine('html', 'godot'), 'auto')
  assert.equal(routeForEngine('blender', 'web'), 'blender')
  assert.equal(routeForEngine('blender', 'godot'), 'blender')
  assert.equal(routeForEngine('auto', 'web'), 'auto')
  assert.equal(routeForEngine('engine', 'unreal'), 'engine')
  assert.equal(routeForEngine('engine', 'web'), 'engine')
})

test('expert conflicts are visible before submitting a run', () => {
  assert.match(productionRouteIssue('html', 'expert', 'modeler'), /网页工程师/)
  assert.match(productionRouteIssue('blender', 'expert', 'web_engineer'), /3D 建模师/)
  assert.equal(productionRouteIssue('html', 'expert', 'web_engineer'), '')
  assert.equal(productionRouteIssue('blender', 'expert', 'modeler'), '')
  assert.equal(productionRouteIssue('blender', 'auto', 'web_engineer'), '')
  assert.equal(productionRouteIssue('blender', 'agent', ''), '')
  assert.equal(productionRouteIssue('engine', 'agent', ''), '')
})
