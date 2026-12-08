import { useEffect, useState, type FormEvent } from 'react'
import { api, errMsg } from '../../api'
import type { CommunityPost, CommunitySale as Sale, CommunitySaleAction, CommunitySaleOrder } from '../../types'
import { fmtPrice } from '../../ui'
import { useConfirm } from '../shared/ConfirmDialog'

function orderStatus(order: CommunitySaleOrder) {
  if (order.refund_pending) return '退款待确认'
  if (order.status === 'paid') return '已付款'
  if (order.status === 'pending') return '待付款'
  return order.refunded ? '已退款' : '已关闭'
}

export default function CommunitySale({ post }: { post: CommunityPost }) {
  const trials = (post.releases ?? []).filter(release => release.scope === 'trial')
  const [sale, setSale] = useState<Sale | null>(null)
  const [releaseId, setReleaseId] = useState(trials.at(-1)?.id ?? '')
  const [price, setPrice] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const confirm = useConfirm()
  const postId = post.id

  useEffect(() => {
    const controller = new AbortController()
    void api.getCommunitySale(postId, 0, controller.signal).then(setSale).catch(error => {
      if (!controller.signal.aborted) setError(errMsg(error))
    })
    return () => controller.abort()
  }, [postId])

  const run = async (label: string, operation: () => Promise<void>) => {
    setBusy(label)
    setError('')
    setMessage('')
    try { await operation() }
    catch (error) { setError(errMsg(error)) }
    finally { setBusy('') }
  }

  const upload = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!file || !releaseId || busy) return
    const cents = Math.round(Number(price) * 100)
    if (!Number.isInteger(cents) || cents < 1 || cents > 999999) {
      setError('请输入 0.01 至 9999.99 元的售价')
      return
    }
    if (file.size > 512 * 1024 * 1024) {
      setError('完整版 ZIP 最大为 512 MiB')
      return
    }
    const form = event.currentTarget
    void run('正在上传完整版…', async () => {
      setSale(await api.publishCommunityBundle(postId, releaseId, cents, file))
      setFile(null)
      form.reset()
      setMessage('完整版已上架')
    })
  }

  const refresh = (more = false) => run('正在读取订单…', async () => {
    const next = await api.getCommunitySale(postId, more ? sale?.orders.length : 0)
    setSale({ ...next, orders: more ? [...(sale?.orders ?? []), ...next.orders] : next.orders })
  })

  const updateOrder = async (order: CommunitySaleOrder, action: CommunitySaleAction) => {
    if (action === 'refund' && !await confirm(`全额退款 ${fmtPrice(order.price_cents)}？退款确认后将撤销此订单的下载权限。`)) return
    if (action === 'close' && !await confirm('关单前会向支付宝核对状态。确认关闭未付款订单？')) return
    await run('正在向支付宝查询…', async () => {
      const { order: updated } = await api.manageCommunityOrder(postId, order.id, action)
      setSale(current => current && { ...current, orders: current.orders.map(row => row.id === order.id ? updated : row) })
      setMessage(action === 'close' && updated.status === 'pending' ? '订单仍待付款，可在收银台过期后再关单。' : orderStatus(updated))
    })
  }

  const product = sale?.product
  const active = product?.state === 'selling'
  return <section className="community-release-settings community-sale" aria-label="社区付费下载">
    <div className="community-sale-heading"><strong>社区付费下载</strong>{sale?.mode === 'sandbox' && <small>支付宝沙箱</small>}</div>
    {product && <div className="community-sale-current">
      <div><strong>{active ? '已上架' : '已停售'} · {fmtPrice(product.price_cents)}</strong><small>{product.version} · {product.filename}</small></div>
      <button className="btn" type="button" disabled={!!busy || (!active && !sale?.ready)} onClick={() => {
        void run('正在更新商品…', async () => {
          setSale(await api.setCommunitySale(postId, product.id, !active))
          setMessage(active ? '已停售，玩家仍可下载已购版本。' : '已恢复销售')
        })
      }}>{active ? '停售' : '恢复销售'}</button>
    </div>}
    {sale && !sale.ready && <p className="form-hint">{sale.issue}</p>}
    {sale?.ready && trials.length > 0 && <details open={!product || undefined}>
      <summary>{product ? '上架新版本' : '上传 Windows 完整版'}</summary>
      <form className="form-stack" onSubmit={upload}>
        <label>免费试玩版本<select required value={releaseId} onChange={event => setReleaseId(event.target.value)} disabled={!!busy}>
          {trials.slice().reverse().map(release => <option key={release.id} value={release.id}>{release.version} · {release.revision.slice(0, 12)}</option>)}
        </select></label>
        <label>售价（元）<input type="number" min="0.01" max="9999.99" step="0.01" inputMode="decimal" required
          value={price} onChange={event => setPrice(event.target.value)} disabled={!!busy} /></label>
        <label>完整版 ZIP<input type="file" accept=".zip,application/zip" required
          onChange={event => setFile(event.target.files?.[0] ?? null)} disabled={!!busy} /></label>
        {product && <p className="form-hint">上架后按新包销售，历史订单仍下载原版本。</p>}
        <button className="primary" type="submit" disabled={!!busy || !file}>上传并上架</button>
      </form>
    </details>}
    {sale?.ready && !trials.length && <p className="form-hint">先发布免费试玩版本，再上传付费包。</p>}
    {sale && (product || sale.orders.length > 0) && <details>
      <summary>订单管理</summary>
      <button className="btn" type="button" disabled={!!busy} onClick={() => void refresh()}>刷新订单</button>
      {sale.orders.length ? <ul className="community-sale-orders">{sale.orders.map(order => <li key={order.id}>
        <div><strong>{order.version} · {fmtPrice(order.price_cents)} · {orderStatus(order)}</strong>
          <small>{order.mode === 'sandbox' ? '沙箱 · ' : ''}{order.id}</small></div>
        {order.managed && <div className="detail-actions">
          {order.status === 'pending' && <>
            <button className="btn" type="button" disabled={!!busy} onClick={() => void updateOrder(order, 'query')}>查单</button>
            <button className="btn" type="button" disabled={!!busy} onClick={() => void updateOrder(order, 'close')}>关单</button>
          </>}
          {order.status === 'paid' && <button className="btn" type="button" disabled={!!busy}
            onClick={() => void updateOrder(order, 'refund')}>{order.refund_pending ? '重试退款' : '全额退款'}</button>}
          {order.refund_pending && <button className="btn" type="button" disabled={!!busy}
            onClick={() => void updateOrder(order, 'refund-query')}>查询退款</button>}
        </div>}
      </li>)}</ul> : <p className="form-hint">暂无订单</p>}
      {sale.has_more && <button className="btn" type="button" disabled={!!busy} onClick={() => void refresh(true)}>更多订单</button>}
    </details>}
    {(busy || message) && <p className="form-hint" role="status">{busy || message}</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
  </section>
}
