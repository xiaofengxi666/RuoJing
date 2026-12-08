/* Runs only on the trusted release landing page. The game receives scoped results. */
(() => {
  const match = /^\/community\/play\/(post_[a-f0-9]{12})\/releases\/rel_[a-f0-9]{12}\/index\.html$/.exec(location.pathname)
  if (!match || window !== window.top) return
  const base = '/community/play/' + match[1] + '/player'
  const sessionKey = 'ruojing.player.' + match[1]
  let returningOrder = new URLSearchParams(location.search).get('shop_return')
  if (!/^RJ[0-9a-f]{30}$/.test(returningOrder || '')) returningOrder = null
  if (returningOrder) history.replaceState(history.state, '', location.pathname + location.hash)
  const consentKey = 'ruojing.telemetry.consent.' + match[1]
  const telemetryNotice = '同意后，此作品可上报阶段到达与退出、分格的死亡位置、单局时长和结局，用于匿名汇总。保留期默认 30 天，最多可配置为 90 天。可在玩家中心撤回同意。'
  const telemetryFields = new Set(['consent', 'event_type', 'stage', 'x', 'y', 'duration_seconds', 'outcome'])
  const telemetryTypes = new Set(['stage_reach', 'stage_exit', 'death', 'session_end'])
  let localConsent = null
  let cancelConsentPrompt = null
  let token = ''
  try { token = sessionStorage.getItem(sessionKey) || '' } catch { /* Private browser storage may be unavailable. */ }
  let account = null
  let panel
  let view
  let room = null
  let viewVersion = 0
  let shopVersion = 0
  let shopState = null
  let shopBusy = false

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

  function requestTelemetryConsent() {
    if (cancelConsentPrompt) return false
    const dialog = document.createElement('dialog')
    dialog.className = 'player-consent-dialog'
    dialog.setAttribute('aria-labelledby', 'player-consent-title')
    dialog.setAttribute('aria-describedby', 'player-consent-message')
    dialog.innerHTML = `<h2 id="player-consent-title">同意发送匿名统计？</h2>
      <p id="player-consent-message">${telemetryNotice}</p>
      <div><button type="button" autofocus>取消</button><button type="button">同意</button></div>`
    const [cancel, accept] = dialog.querySelectorAll('button')
    document.body.append(dialog)
    return new Promise(resolve => {
      const finish = accepted => {
        clearTimeout(timeout)
        cancelConsentPrompt = null
        dialog.close()
        dialog.remove()
        resolve(accepted && setTelemetryConsent(true))
      }
      const timeout = setTimeout(() => finish(false), 120000)
      cancelConsentPrompt = () => finish(false)
      cancel.onclick = cancelConsentPrompt
      accept.onclick = event => { if (event.isTrusted) finish(true) }
      dialog.oncancel = event => { event.preventDefault(); finish(false) }
      dialog.showModal()
    })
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

  async function request(path, method = 'GET', body, { anonymous = false, download = false } = {}) {
    const headers = {}
    const current = anonymous ? '' : token
    if (current) headers.Authorization = 'Bearer ' + current
    if (body !== undefined) headers['Content-Type'] = 'application/json'
    const response = await fetch(base + path, {
      method, headers, credentials: download ? 'same-origin' : 'omit', redirect: 'error', cache: 'no-store',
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
        if (args.granted === false) {
          cancelConsentPrompt?.()
          return setTelemetryConsent(false)
        }
        if (args.granted !== true) throw new TypeError('统计同意状态须为布尔值')
        if (getTelemetryConsent()) return true
        return requestTelemetryConsent()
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
    ++shopVersion
    if (shopState) renderShop({ ...shopState, orders: [] })
  }

  function shopButton(label, handler) {
    const button = document.createElement('button')
    button.type = 'button'
    button.textContent = label
    button.disabled = shopBusy
    button.onclick = handler
    return button
  }

  function showLogin() {
    panel.open = true
    view.login.elements.name.focus()
  }

  function renderShop(state) {
    shopState = state
    const { product, orders } = state
    const available = product?.state === 'selling' && state.ready
    const alreadyOwned = orders.some(order => order.product_id === product?.id && order.status === 'paid')
    const pending = orders.find(order => order.product_id === product?.id && order.status === 'pending')
    view.shop.hidden = !product && !orders.length && !returningOrder
    view.shopMode.textContent = state.mode === 'sandbox' ? '支付宝沙箱' : ''
    view.shopOffer.textContent = product
      ? `${product.version} · ${available ? '¥' + (product.price_cents / 100).toFixed(2) : product.state === 'stopped' ? '已停售' : '暂停售卖'}` : ''
    view.shopAction.replaceChildren()
    if (available && !alreadyOwned) {
      view.shopAction.append(account
        ? shopButton(pending ? '继续支付' : '支付宝购买',
          () => void shopAction(() => checkout(product.id, pending?.price_cents ?? product.price_cents)))
        : shopButton('登录后购买', showLogin))
    } else if (!account && product) {
      view.shopAction.append(shopButton('登录查看已购', showLogin))
    }
    view.shopOrders.replaceChildren(...orders.map(order => {
      const row = document.createElement('li')
      const label = document.createElement('span')
      const status = order.status === 'paid' ? '已购' : order.status === 'pending' ? '待付款' : order.refunded ? '已退款' : '已关闭'
      label.textContent = `${order.version} · ${order.filename} · ¥${(order.price_cents / 100).toFixed(2)} · ${status}`
      row.append(label)
      if (order.status === 'paid') row.append(shopButton('下载完整版', () => void shopAction(() => downloadOrder(order.id))))
      if (order.status === 'pending' && order.managed) row.append(shopButton('查询付款结果', () => void shopAction(() => queryOrder(order.id))))
      return row
    }))
  }

  async function shopAction(operation) {
    if (shopBusy) return
    shopBusy = true
    view.shopStatus.textContent = ''
    renderShop(shopState)
    try { await operation() }
    catch (error) { view.shopStatus.textContent = error.message }
    finally { shopBusy = false; renderShop(shopState) }
  }

  async function checkout(productId, expectedPrice) {
    let result
    try {
      result = await request('/shop/checkout', 'POST', { product_id: productId, expected_price_cents: expectedPrice })
    } catch (error) {
      if (error.status === 409) await refreshShop()
      throw error
    }
    const { form } = result
    if (!form) { await refreshShop(); return }
    const payment = document.createElement('form')
    payment.method = 'post'
    payment.action = form.action
    payment.hidden = true
    const input = document.createElement('input')
    input.type = 'hidden'
    input.name = 'biz_content'
    input.value = form.biz_content
    payment.append(input)
    document.body.append(payment)
    payment.submit()
  }

  async function queryOrder(id) {
    const order = await request('/shop/orders/' + id + '/query', 'POST')
    await refreshShop()
    view.shopStatus.textContent = order.status === 'paid' ? '付款已确认，可以下载完整版。'
      : order.status === 'closed' ? '该订单已关闭。' : '订单仍待付款。已付款的玩家可稍后再次查询。'
  }

  async function downloadOrder(id) {
    const path = '/shop/orders/' + id + '/download'
    await request(path, 'POST', undefined, { download: true })
    const link = document.createElement('a')
    link.href = base + path
    link.download = ''
    document.body.append(link)
    link.click()
    link.remove()
  }

  async function refreshShop() {
    const version = ++shopVersion
    try {
      const state = await request('/shop')
      if (version !== shopVersion) return
      renderShop(state)
      if (!returningOrder) return
      if (!account) {
        view.shopStatus.textContent = '登录购买时使用的玩家账号后查看付款结果。'
        return
      }
      const order = state.orders.find(order => order.id === returningOrder)
      returningOrder = null
      if (order) await shopAction(() => queryOrder(order.id))
      else view.shopStatus.textContent = '当前账号没有这笔订单。'
    } catch (error) {
      if (shopState || returningOrder) view.shopStatus.textContent = error.message
    }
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
    const shop = document.createElement('section')
    shop.className = 'player-shop'
    shop.setAttribute('aria-label', 'Windows 完整版')
    shop.hidden = !returningOrder
    shop.innerHTML = `<div class="player-shop-title"><div><strong>Windows 完整版</strong>
      <small data-ui="shopMode"></small><p data-ui="shopOffer"></p></div><div data-ui="shopAction"></div></div>
      <ul data-ui="shopOrders"></ul><p role="status" data-ui="shopStatus"></p>`
    panel.before(shop)
    Object.assign(view, { shop }, Object.fromEntries([...shop.querySelectorAll('[data-ui]')].map(el => [el.dataset.ui, el])))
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
        await refreshShop()
      })
    }
    view.logout.onclick = () => action(async () => {
      await request('/session', 'DELETE')
      setToken('')
      setAccount(null)
      view.shopStatus.textContent = ''
      await refreshShop()
    })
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
    await refreshShop()
    window.addEventListener('pageshow', event => { if (event.persisted) void refreshShop() })
  })
})()
