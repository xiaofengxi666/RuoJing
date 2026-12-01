export const rules = {
  startingTickets: 2, baseFare: 3, expandedFare: 5, upgradeQuotes: [5, 4],
  voyages: 4, inspectAfter: 3, target: 11,
}

export const fare = ship => ship.expanded ? rules.expandedFare : rules.baseFare

export function createState() {
  const ship = () => ({ balance: rules.startingTickets, opening: rules.startingTickets, spent: 0, expanded: false })
  return { price: rules.upgradeQuotes[0], phase: 'dock', saving: ship(), freight: ship(), rows: [], checkpoint: null }
}

function settlement(ship) {
  const income = fare(ship)
  return { opening: ship.opening, spent: ship.spent, income, closing: ship.balance + income }
}

export function step(book, action) {
  if (action?.type === 'restart' && rules.upgradeQuotes.includes(action.price))
    return { ...createState(), price: action.price }
  if (action === 'purchase') {
    const ship = book.freight
    if (book.phase !== 'dock' || ship.expanded || ship.balance < book.price) return book
    return { ...book, freight: { ...ship, balance: ship.balance - book.price, spent: ship.spent + book.price, expanded: true } }
  }
  if (action !== 'sail') return book
  if (book.phase === 'complete') return { ...createState(), price: book.price }
  if (book.phase === 'dock') return { ...book, phase: 'sea' }
  const row = { saving: settlement(book.saving), freight: settlement(book.freight) }
  const rows = [...book.rows, row]
  const paid = (ship, entry) => ({ ...ship, balance: entry.closing, opening: entry.closing, spent: 0 })
  return { ...book, rows, saving: paid(book.saving, row.saving), freight: paid(book.freight, row.freight),
    checkpoint: rows.length === rules.inspectAfter ? { saving: row.saving.closing, freight: row.freight.closing } : book.checkpoint,
    phase: rows.length === rules.voyages ? 'complete' : 'dock' }
}
