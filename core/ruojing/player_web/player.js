/* Browser SDK for the game iframe on a hosted RuoJing release. */
(() => {
  const endpoint = new URL(location.href).origin
  const hosted = parent !== window && /^\/community\/play\/post_[a-f0-9]{12}\/releases\/rel_[a-f0-9]{12}\/play\//.test(location.pathname)
  const pending = new Map()
  let sequence = 0

  window.addEventListener('message', event => {
    const reply = event.data
    if (event.source !== parent || event.origin !== endpoint || reply?.type !== 'ruojing.player.result') return
    const entry = pending.get(reply.id)
    if (!entry) return
    pending.delete(reply.id)
    clearTimeout(entry.timer)
    if (reply.error) entry.reject(Object.assign(new Error(reply.error), { status: reply.status }))
    else entry.resolve(reply.value)
  })

  function call(method, args = {}) {
    if (!hosted) return Promise.reject(new Error('请在若境作品分享页中使用玩家服务'))
    return new Promise((resolve, reject) => {
      const id = ++sequence
      const timer = setTimeout(() => {
        pending.delete(id)
        reject(new Error('玩家服务响应超时，请检查连接'))
      }, method === 'telemetry.setConsent' && args.granted === true ? 125000 : 15000)
      pending.set(id, { resolve, reject, timer })
      try {
        parent.postMessage({ type: 'ruojing.player.call', id, method, args }, endpoint)
      } catch (error) {
        clearTimeout(timer)
        pending.delete(id)
        reject(error)
      }
    })
  }

  const getConsent = () => hosted ? call('telemetry.getConsent') : Promise.resolve(false)

  window.RuoJingPlayer = Object.freeze({
    hosted,
    me: () => call('me'),
    saves: {
      list: () => call('saves.list'),
      get: slot => call('saves.get', { slot }),
      put: (slot, data, expectedRevision) => call('saves.put', { slot, data, expectedRevision }),
    },
    scores: {
      list: (board = 'main') => call('scores.list', { board }),
      submit: (score, board = 'main') => call('scores.submit', { score, board }),
    },
    rooms: {
      current: () => call('rooms.current'),
      create: (capacity = 4) => call('rooms.create', { capacity }),
      join: code => call('rooms.join', { code }),
      update: (code, data, expectedRevision) => call('rooms.update', { code, data, expectedRevision }),
      leave: code => call('rooms.leave', { code }),
    },
    telemetry: Object.freeze({
      getConsent,
      setConsent(granted) {
        if (typeof granted !== 'boolean') return Promise.reject(new TypeError('统计同意状态须为布尔值'))
        return hosted ? call('telemetry.setConsent', { granted }) : Promise.resolve(false)
      },
      async record(event) {
        if (await getConsent() !== true) throw Object.assign(new Error('请先同意匿名统计'), { status: 403 })
        return call('telemetry.record', { ...event, consent: true })
      },
    }),
  })
})()
