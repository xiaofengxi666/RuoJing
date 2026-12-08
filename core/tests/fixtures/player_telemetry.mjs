import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import vm from 'node:vm'

const root = new URL('../../ruojing/player_web/', import.meta.url)
const hostScript = readFileSync(new URL('host.js', root), 'utf8')
const playerScript = readFileSync(new URL('player.js', root), 'utf8')
const origin = 'https://work.example'
const post = '/community/play/post_0123456789ab'
const release = post + '/releases/rel_0123456789ab'
const calls = []
const requests = []
const local = new Map()
let confirmed = false

function loadGame() {
  const hostListeners = {}, playerListeners = {}
  const hostWindow = {
    addEventListener(type, handler) { hostListeners[type] = handler },
  }
  hostWindow.top = hostWindow
  const parent = {
    postMessage(message, target) {
      assert.equal(target, origin)
      calls.push(message)
      queueMicrotask(() => hostListeners.message({ data: message, source: game, origin: 'null' }))
    },
  }
  const game = {
    postMessage(message, target) {
      assert.equal(target, '*')
      queueMicrotask(() => playerListeners.message({ data: message, source: parent, origin }))
    },
  }
  vm.runInNewContext(hostScript, {
    window: hostWindow,
    document: {
      addEventListener() {}, querySelector: () => ({ contentWindow: game }),
      body: { append() {} },
      createElement(tag) {
        assert.equal(tag, 'dialog')
        const buttons = [{}, {}]
        return {
          setAttribute() {}, close() {}, remove() {}, querySelectorAll: () => buttons,
          showModal() {
            assert.match(this.innerHTML, /匿名/)
            queueMicrotask(() => buttons[confirmed ? 1 : 0].onclick({ isTrusted: true }))
          },
        }
      },
    },
    URLSearchParams, setTimeout, clearTimeout,
    location: { pathname: release + '/index.html' },
    sessionStorage: { getItem: () => 'fixture-signed-in-player' },
    localStorage: {
      getItem: key => local.get(key) ?? null,
      setItem: (key, value) => local.set(key, value),
      removeItem: key => local.delete(key),
    },
    fetch: async (path, options) => {
      requests.push({ path, ...options })
      return { ok: true, status: 202, json: async () => ({ accepted: true }) }
    },
  })
  const playerWindow = { addEventListener(type, handler) { playerListeners[type] = handler } }
  vm.runInNewContext(playerScript, {
    window: playerWindow, parent, location: new URL(origin + release + '/play/index.html'), URL, setTimeout, clearTimeout,
  })
  return {
    player: playerWindow.RuoJingPlayer,
    rawCall: async (args) => {
      let reply
      await hostListeners.message({
        data: { type: 'ruojing.player.call', id: 1000, method: 'telemetry.record', args },
        source: { postMessage() { assert.fail('an unrelated frame must not get a reply') } }, origin: 'null',
      })
      const send = game.postMessage
      try {
        game.postMessage = message => { reply = message }
        await hostListeners.message({
          data: { type: 'ruojing.player.call', id: 1000, method: 'telemetry.record', args }, source: game, origin: 'null',
        })
      } finally { game.postMessage = send }
      return reply
    },
  }
}

const { player, rawCall } = loadGame()
const { telemetry } = player
const death = { event_type: 'death', stage: '关卡_2', x: 93.75, y: -2.5 }
assert.equal(await telemetry.getConsent(), false)
assert.equal(await telemetry.setConsent(true), false)
await assert.rejects(() => telemetry.record(death), { status: 403 })
assert.equal(calls.some(call => call.method === 'telemetry.record'), false)
assert.equal((await rawCall({ ...death, consent: true })).status, 403)
assert.equal(requests.length, 0)

confirmed = true
assert.equal(await telemetry.setConsent(true), true)
assert.equal(await loadGame().player.telemetry.getConsent(), true)
assert.equal((await rawCall({ ...death, consent: 1 })).status, 403)
await assert.rejects(() => telemetry.record({ ...death, player_id: 'fixture-id' }), { status: 422 })
assert.equal(requests.length, 0)
assert.equal((await telemetry.record(death)).accepted, true)
assert.equal(requests[0].path, post + '/player/telemetry')
assert.equal(requests[0].method, 'POST')
assert.equal(requests[0].credentials, 'omit')
assert.equal(requests[0].headers.Authorization, undefined)
assert.equal(requests[0].referrerPolicy, 'no-referrer')
assert.deepEqual(JSON.parse(requests[0].body), { ...death, consent: true })

assert.equal(await loadGame().player.telemetry.setConsent(false), false)
assert.equal(await telemetry.getConsent(), false)
await assert.rejects(() => telemetry.record(death), { status: 403 })
assert.equal(requests.length, 1)
await player.me()
assert.equal(requests[1].headers.Authorization, 'Bearer fixture-signed-in-player')
