/* Runs only on the trusted release landing page. The game receives scoped results. */
(() => {
  const match = /^\/community\/play\/(post_[a-f0-9]{12})\/releases\/rel_[a-f0-9]{12}\/index\.html$/.exec(location.pathname)
  if (!match || window !== window.top) return
  const base = '/community/play/' + match[1] + '/player'
  const sessionKey = 'ruojing.player.' + match[1]
  const consentKey = 'ruojing.telemetry.consent.' + match[1]
  const telemetryNotice = '同意后，此作品可上报阶段到达与退出、分格的死亡位置、单局时长和结局，用于匿名汇总。保留期默认 30 天，最多可配置为 90 天。可在玩家中心撤回同意。'
  const telemetryFields = new Set(['consent', 'event_type', 'stage', 'x', 'y', 'duration_seconds', 'outcome'])
  const telemetryTypes = new Set(['stage_reach', 'stage_exit', 'death', 'session_end'])
  let localConsent = null
  let token = ''
  try { token = sessionStorage.getItem(sessionKey) || '' } catch { /* Private browser storage may be unavailable. */ }
  let account = null
  let panel
  let view
  let room = null
  let viewVersion = 0

  function setToken(value) {
    token = value
    try {
      if (value) sessionStorage.setItem(sessionKey, value)
      else sessionStorage.removeItem(sessionKey)
    } catch { /* The open page can still keep its session in memory. */ }
  }

  function getTelemetryConsent() {
    if (localConsent !== null) return localConsent
    try { return localStorage.getItem(consentKey) === 'true' } catch { return false }
  }

  function setTelemetryConsent(granted) {
    try {
      if (granted) localStorage.setItem(consentKey, 'true')
      else localStorage.removeItem(consentKey)
      localConsent = null
    } catch { localConsent = granted }
    if (view) view.telemetryConsent.checked = granted
    return granted
  }

  function recordTelemetry(event) {
    if (event.consent !== true || !getTelemetryConsent()) {
      throw Object.assign(new Error('请先同意匿名统计'), { status: 403 })
    }
    const stage = event.stage
    if (Object.keys(event).some(key => !telemetryFields.has(key)) || !telemetryTypes.has(event.event_type) ||
        (stage != null && (typeof stage !== 'string' || !/^[A-Za-z0-9_\u4e00-\u9fff-]{1,48}$/.test(stage))) ||
        [event.x, event.y, event.duration_seconds].some(value => value != null && !Number.isFinite(value)) ||
        (event.outcome != null && !['win', 'lose', 'quit'].includes(event.outcome))) {
      throw Object.assign(new Error('匿名统计事件包含不受支持的字段或值'), { status: 422 })
    }
    return request('/telemetry', 'POST', event, { anonymous: true })
  }

  async function request(path, method = 'GET', body, { anonymous = false } = {}) {
    const headers = {}
    const current = anonymous ? '' : token
    if (current) headers.Authorization = 'Bearer ' + current
    if (body !== undefined) headers['Content-Type'] = 'application/json'
    const response = await fetch(base + path, {
      method, headers, credentials: 'omit', redirect: 'error', cache: 'no-store',
      referrerPolicy: anonymous ? 'no-referrer' : undefined,
      body: body === undefined ? undefined : JSON.stringify(body),
    })
    if (response.status === 204) return null
    const result = await response.json()
    if (!response.ok) {
      if (response.status === 401 && current && current === token && path !== '/login') {
        setToken('')
        setAccount(null)
      }
      const fallback = anonymous ? '请检查匿名统计事件和同意状态' : '请检查输入的名称、密码或游戏数据'
      const message = typeof result.detail === 'string' ? result.detail : fallback
      throw Object.assign(new Error(message), { status: response.status })
    }
    return result
  }

  function key(value, roomCode = false) {
    const pattern = roomCode ? /^[a-f0-9]{10}$/ : /^[A-Za-z0-9_-]{1,40}$/
    if (typeof value !== 'string' || !pattern.test(value)) throw new Error(roomCode ? '房间码无效' : '存档槽或榜单名称无效')
    return value
  }

  function invoke(method, args) {
    switch (method) {
      case 'me': return token ? request('/me') : null
      case 'saves.list': return request('/saves')
      case 'saves.get': return request('/saves/' + key(args.slot))
      case 'saves.put': return request('/saves/' + key(args.slot), 'PUT', { data: args.data, expected_revision: args.expectedRevision })
      case 'scores.list': return request('/boards/' + key(args.board))
      case 'scores.submit': return request('/boards/' + key(args.board), 'POST', { score: args.score })
      case 'rooms.current': return request('/room')
      case 'rooms.create': return request('/rooms', 'POST', { capacity: args.capacity })
      case 'rooms.join': return request('/rooms/' + key(args.code, true) + '/join', 'POST')
      case 'rooms.update': return request('/rooms/' + key(args.code, true), 'PUT', { data: args.data, expected_revision: args.expectedRevision })
      case 'rooms.leave': return request('/rooms/' + key(args.code, true) + '/membership', 'DELETE')
      case 'telemetry.getConsent': return getTelemetryConsent()
      case 'telemetry.setConsent':
        if (args.granted === false) return setTelemetryConsent(false)
        if (args.granted !== true) throw new TypeError('统计同意状态须为布尔值')
        if (getTelemetryConsent()) return true
        return window.confirm(telemetryNotice + '\n\n同意发送匿名统计？') && setTelemetryConsent(true)
      case 'telemetry.record': return recordTelemetry(args)
      default: throw new Error('未知的玩家操作')
    }
  }

  window.addEventListener('message', async event => {
    const game = document.querySelector('.game iframe')?.contentWindow
    const call = event.data
    if (!game || event.source !== game || event.origin !== 'null' ||
        call?.type !== 'ruojing.player.call' || !Number.isSafeInteger(call.id)) return
    const reply = { type: 'ruojing.player.result', id: call.id }
    try { reply.value = await invoke(call.method, call.args || {}) }
    catch (error) { reply.error = error.message; reply.status = error.status || 0 }
    game.postMessage(reply, '*')
  })

  function setAccount(value) {
    account = value
    if (!panel) return
    view.summary.textContent = value ? '玩家中心 · ' + value.name : '玩家中心'
    view.login.hidden = !!value
    view.member.hidden = !value
    view.saves.textContent = ''
    showRoom(null)
    ++viewVersion
  }

  function showRoom(value) {
    room = value
    view.join.hidden = !!value
    view.leave.hidden = !value
    view.room.textContent = value
      ? '房间 ' + value.code + ' · ' + value.members.length + '/' + value.capacity + ' 人 · ' + value.members.map(p => p.name).join('、')
      : '尚未加入房间'
  }

  async function refresh() {
    const version = ++viewVersion
    const board = view.board.value.trim() || 'main'
    try {
      const [scores, slots, currentRoom] = await Promise.all([
        invoke('scores.list', { board }), account ? invoke('saves.list', {}) : [], account ? invoke('rooms.current', {}) : null,
      ])
      if (version !== viewVersion) return
      view.scores.replaceChildren(...scores.map(row => {
        const item = document.createElement('li')
        item.textContent = row.name + ' · ' + row.score
        return item
      }))
      view.empty.hidden = scores.length > 0
      view.saves.textContent = slots.length ? slots.map(s => s.slot + '（v' + s.revision + '）').join('、') : '尚无云存档'
      showRoom(currentRoom)
    } catch (error) {
      if (version === viewVersion || !token) view.status.textContent = error.message
    }
  }

  document.addEventListener('DOMContentLoaded', async () => {
    const game = document.querySelector('.game')
    if (!game) return
    panel = document.createElement('details')
    panel.className = 'player-center'
    panel.innerHTML = `<summary data-ui="summary">玩家中心</summary>
      <div class="player-content">
        <form data-ui="login" method="post">
          <label>玩家名<input name="name" required minlength="2" maxlength="32" autocomplete="username"></label>
          <label>密码<input name="password" type="password" required minlength="8" maxlength="128" autocomplete="current-password"></label>
          <button value="login">登录</button><button value="register">注册</button>
        </form>
        <section hidden data-ui="member">
          <button type="button" data-ui="logout">退出登录</button>
          <h2>云存档</h2><p data-ui="saves"></p>
          <h2>多人房间</h2><p data-ui="room"></p>
          <form data-ui="join" method="post">
            <label>房间码<input name="code" maxlength="10" autocomplete="off"></label>
            <button value="join">加入房间</button><button value="create">创建房间</button>
          </form>
          <button type="button" data-ui="leave" hidden>离开房间</button>
        </section>
        <section><h2>排行榜</h2><form data-ui="boards" method="post">
          <label>榜单<input data-ui="board" value="main" maxlength="40" autocomplete="off"></label>
          <button>查看</button></form><ol data-ui="scores"></ol><p data-ui="empty">暂无成绩</p></section>
        <section>
          <label class="telemetry-opt-in"><input type="checkbox" data-ui="telemetryConsent" aria-describedby="player-telemetry-notice">同意发送匿名统计</label>
          <p id="player-telemetry-notice">${telemetryNotice}</p>
        </section>
        <p role="status" aria-live="polite" data-ui="status"></p>
      </div>`
    game.before(panel)
    view = Object.fromEntries([...panel.querySelectorAll('[data-ui]')].map(el => [el.dataset.ui, el]))
    setAccount(null)
    view.telemetryConsent.checked = getTelemetryConsent()
    view.telemetryConsent.onchange = event => {
      if (event.isTrusted) setTelemetryConsent(view.telemetryConsent.checked)
    }
    window.addEventListener('storage', event => {
      if (event.key === consentKey || event.key === null) view.telemetryConsent.checked = getTelemetryConsent()
    })
    async function action(fn) {
      const buttons = [...panel.querySelectorAll('button')]
      buttons.forEach(button => { button.disabled = true })
      view.status.textContent = ''
      try { await fn(); await refresh() } catch (error) { view.status.textContent = error.message }
      finally { buttons.forEach(button => { button.disabled = false }) }
    }
    view.login.onsubmit = event => {
      event.preventDefault()
      void action(async () => {
        const command = event.submitter?.value === 'register' ? 'register' : 'login'
        const result = await request('/' + command, 'POST', Object.fromEntries(new FormData(view.login)))
        setToken(result.token)
        setAccount(result.player)
        view.login.reset()
      })
    }
    view.logout.onclick = () => action(async () => { await request('/session', 'DELETE'); setToken(''); setAccount(null) })
    view.join.onsubmit = event => {
      event.preventDefault()
      void action(() => event.submitter?.value === 'create' ? invoke('rooms.create', { capacity: 4 })
        : invoke('rooms.join', { code: view.join.elements.code.value.trim().toLowerCase() }))
    }
    view.leave.onclick = () => action(() => invoke('rooms.leave', { code: room.code }))
    view.boards.onsubmit = event => { event.preventDefault(); void action(() => {}) }
    panel.addEventListener('toggle', () => { if (panel.open) void refresh() })
    window.setInterval(() => { if (panel.open && !document.hidden) void refresh() }, 5000)
    const fullscreen = document.getElementById('player-fullscreen')
    fullscreen?.addEventListener('click', async () => {
      if (game.requestFullscreen) {
        try { await game.requestFullscreen(); return } catch { /* Use the in-page view. */ }
      }
      game.classList.add('player-expanded')
      const exit = document.createElement('button')
      exit.className = 'player-exit'; exit.textContent = '退出全屏'
      exit.onclick = () => { game.classList.remove('player-expanded'); exit.remove() }
      game.append(exit)
    })
    if (token) {
      const initial = token
      try { const player = await request('/me'); if (token === initial) setAccount(player) }
      catch (error) { view.status.textContent = error.message }
      if (panel.open) void refresh()
    }
  })
})()
