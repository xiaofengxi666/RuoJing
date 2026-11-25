(() => {
  'use strict'

  const rules = {
    startingTickets: 2,
    baseFare: 3,
    expandedFare: 5,
    upgradeQuotes: [5, 4],
    voyages: 4,
    inspectAfter: 3,
    target: 11,
  }
  const byId = id => document.getElementById(id)
  const newShip = () => ({ balance: rules.startingTickets, opening: rules.startingTickets, spent: 0, expanded: false })
  const fare = ship => ship.expanded ? rules.expandedFare : rules.baseFare
  let book

  function startBook(price) {
    book = { price, phase: 'dock', saving: newShip(), freight: newShip(), rows: [], checkpoint: null }
    render(`两船各领 ${rules.startingTickets} 枚工票。出港运货，回港才收运费。`)
  }

  function purchase() {
    if (book.phase !== 'dock') return
    const ship = book.freight
    if (ship.expanded) {
      render('已办理过扩容，本次没有扣款。')
      return
    }
    if (ship.balance < book.price) {
      render(`还差 ${book.price - ship.balance} 枚工票。可以先完成一趟免费运输。`)
      return
    }
    ship.balance -= book.price
    ship.spent += book.price
    ship.expanded = true
    render(`已付 ${book.price} 枚，本趟返港起领取 ${fare(ship)} 枚运费。`)
  }

  function settle(ship) {
    const income = fare(ship)
    ship.balance += income
    const entry = { opening: ship.opening, spent: ship.spent, income, closing: ship.balance }
    ship.opening = ship.balance
    ship.spent = 0
    return entry
  }

  function sail() {
    if (book.phase === 'complete') {
      startBook(book.price)
      return
    }
    if (book.phase === 'dock') {
      book.phase = 'sea'
      render('两船在途，工票还未到账。')
      return
    }
    const row = { saving: settle(book.saving), freight: settle(book.freight) }
    book.rows.push(row)
    const completed = book.rows.length
    if (completed === rules.inspectAfter) {
      book.checkpoint = { saving: row.saving.closing, freight: row.freight.closing }
    }
    book.phase = completed === rules.voyages ? 'complete' : 'dock'
    render(`第 ${completed} 趟返港。存钱船到账 ${row.saving.income} 枚，扩容船到账 ${row.freight.income} 枚。`)
  }

  function ledgerCell(entry) {
    const cell = document.createElement('td')
    if (!entry) {
      cell.textContent = '—'
      return cell
    }
    const total = document.createElement('strong')
    total.textContent = entry.closing
    const sum = document.createElement('small')
    sum.textContent = `${entry.opening} − ${entry.spent} + ${entry.income}`
    cell.append(total, sum)
    return cell
  }

  function render(notice) {
    const completed = book.rows.length
    const atSea = book.phase === 'sea'
    const finished = book.phase === 'complete'
    const voyage = Math.min(completed + 1, rules.voyages)
    byId('voyage-title').textContent = finished ? '航程结清' : `第 ${voyage} 趟 · ${atSea ? '两船在途' : '码头待发'}`
    byId('voyage').textContent = finished ? '以本价再跑一局' : atSea ? '返港结算' : '两船出港'
    byId('upgrade').textContent = `办理扩容 · ${book.price} 枚`
    byId('upgrade').disabled = book.phase !== 'dock'
    byId('hold').textContent = book.freight.expanded ? '已扩容' : '标准货舱'
    for (const name of ['saving', 'freight']) {
      byId(name + '-balance').textContent = book[name].balance
      byId(name + '-rate').textContent = `每趟运费 +${fare(book[name])} 枚`
    }
    for (const button of byId('prices').children) {
      button.setAttribute('aria-pressed', String(Number(button.value) === book.price))
    }
    const rows = []
    for (let i = 0; i < rules.voyages; i++) {
      const marker = byId('route').children[i]
      marker.className = i < completed ? 'done' : i === completed ? 'current' : ''
      marker.setAttribute('aria-label', `第 ${i + 1} 趟，${i < completed ? '已返港' : i === completed ? '本趟' : '待发'}`)
      const row = document.createElement('tr')
      const label = document.createElement('th')
      label.scope = 'row'
      label.textContent = `第 ${i + 1} 趟`
      row.append(label, ledgerCell(book.rows[i]?.saving), ledgerCell(book.rows[i]?.freight))
      rows.push(row)
    }
    byId('ledger').replaceChildren(...rows)
    const verdict = value => `${value} 枚${value >= rules.target ? '达标' : '未达标'}`
    byId('inspection').textContent = book.checkpoint
      ? `封存验票结果　存钱船 ${verdict(book.checkpoint.saving)}，扩容船 ${verdict(book.checkpoint.freight)}。`
      : `第 ${rules.inspectAfter} 趟返港验票，目标 ${rules.target} 枚。`
    byId('notice').textContent = notice
  }

  byId('mission').textContent = `两船各跑 ${rules.voyages} 趟。第 ${rules.inspectAfter} 趟返港时，各自能否攒够 ${rules.target} 枚工票？你来决定第二艘船何时扩容。`
  for (const price of rules.upgradeQuotes) {
    const button = document.createElement('button')
    button.type = 'button'
    button.id = 'price-' + price
    button.value = price
    button.textContent = price + ' 枚'
    button.addEventListener('click', () => { if (book.price !== price) startBook(price) })
    byId('prices').append(button)
  }
  for (let i = 0; i < rules.voyages; i++) byId('route').append(document.createElement('li'))
  byId('voyage').addEventListener('click', sail)
  byId('upgrade').addEventListener('click', purchase)
  byId('restart').addEventListener('click', () => startBook(book.price))
  startBook(rules.upgradeQuotes[0])

  window.__ruojingInspect = () => ({
    phase: book.phase, price: book.price, completed: book.rows.length,
    saving: book.saving.balance, freight: book.freight.balance, expanded: book.freight.expanded,
    checkpoint: book.checkpoint && { ...book.checkpoint },
  })
})()
