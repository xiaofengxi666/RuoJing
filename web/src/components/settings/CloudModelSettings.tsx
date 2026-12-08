import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { api, ApiError, errMsg, type CloudModelStatus, type CloudWallet } from '../../api'
import { useMeta } from '../../meta'
import { Field, Group } from './controls'
import './cloud-model.css'

export function CloudLoginForm({ onSignedIn }: { onSignedIn: (status: CloudModelStatus) => void | Promise<void> }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const login = async (event: FormEvent) => {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError('')
    try {
      const status = await api.cloudLogin(username.trim(), password)
      setPassword('')
      await onSignedIn(status)
    } catch (cause) {
      setError(errMsg(cause))
    } finally {
      setBusy(false)
    }
  }

  return <form className="cloud-login" onSubmit={event => void login(event)}>
    <div className="pref-form-grid">
      <Field label="若境账号"><input value={username} autoComplete="username" maxLength={40} required
        disabled={busy} onChange={event => setUsername(event.target.value)}/></Field>
      <Field label="密码"><input type="password" autoComplete="current-password" value={password}
        minLength={8} maxLength={128} required disabled={busy} onChange={event => setPassword(event.target.value)}/></Field>
    </div>
    <p className="pref-hint">使用云模型时，创作内容、参考图片和工具上下文会发送到华为云。</p>
    <button type="submit" className="primary" disabled={busy}>{busy ? '正在登录…' : '登录并使用云模型'}</button>
    {error && <p className="cloud-model-error" role="alert">{error}</p>}
  </form>
}

function CheckoutLink({ url }: { url: string }) {
  return <a className="btn small" href={url} target="_blank" rel="noopener noreferrer" onClick={event => {
    const open = window.ruojing?.openUrl
    if (!open) return
    event.preventDefault()
    void open(url).catch(() => window.open(url, '_blank', 'noopener,noreferrer'))
  }}>前往支付宝</a>
}

const points = (amount: number) => amount.toLocaleString('zh-CN')
const date = (time: number) => new Date(time * 1000).toLocaleString('zh-CN')
const price = (cents: number) => `¥${(cents / 100).toFixed(2)}`

export default function CloudModelSettings() {
  const { cloudModel, setCloudModel } = useMeta()
  const [wallet, setWallet] = useState<CloudWallet | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const readWallet = useCallback(async (signal?: AbortSignal) => {
    setLoading(true)
    try {
      const result = await api.cloudWallet(signal)
      if (signal?.aborted) return
      setWallet(result)
      const status = await api.cloudModel()
      if (!signal?.aborted) setCloudModel(status)
    } catch (cause) {
      if (signal?.aborted) return
      if (cause instanceof ApiError && cause.status === 409) {
        const status = await api.cloudModel().catch(() => null)
        if (status && !signal?.aborted) setCloudModel(status)
      }
      if (!signal?.aborted) setError(errMsg(cause))
    } finally {
      if (!signal?.aborted) setLoading(false)
    }
  }, [setCloudModel])

  const user = cloudModel?.signed_in ? cloudModel.username : undefined
  useEffect(() => {
    setWallet(null)
    if (!user) return
    const controller = new AbortController()
    void readWallet(controller.signal)
    return () => controller.abort()
  }, [user, readWallet])

  const perform = async (action: () => Promise<void>) => {
    if (busy) return
    setBusy(true)
    setError('')
    try { await action() } catch (cause) { setError(errMsg(cause)) } finally { setBusy(false) }
  }

  if (!cloudModel?.enabled) return null
  const offers = cloudModel.offers ?? []
  const selected = offers.find(offer => offer.model === cloudModel.model)
  const vision = offers.find(offer => offer.model === cloudModel.vision_model)
  const tariff = selected ?? wallet
  return <Group title="若境云模型" description={cloudModel.signed_in ? cloudModel.username : '登录即可使用华为云模型，按用量扣除若境积分。'}>
    {!cloudModel.signed_in ? <CloudLoginForm onSignedIn={status => { setError(''); setCloudModel(status) }}/>
      : <>
        <Field label="云模型">
          <select value={cloudModel.model} disabled={busy || loading} onChange={event => {
            const model = event.target.value
            void perform(async () => { setCloudModel(await api.selectCloudModel(model)) })
          }}>
            {offers.map(offer => <option key={offer.model} value={offer.model}>{offer.label || offer.model} · {offer.vision ? '文本和图片' : '仅文本'}</option>)}
            {!offers.length && <option value={cloudModel.model}>{cloudModel.model}</option>}
          </select>
        </Field>
        {selected && !selected.vision && vision && <p className="pref-hint">含图请求使用 {vision.label || vision.model} 及其积分单价。</p>}
        {tariff && <p className="pref-hint">每千 Token · 输入 {points(tariff.input_points_per_1k)} 积分 · 缓存命中 {points(tariff.cached_points_per_1k)} 积分 · 输出 {points(tariff.output_points_per_1k)} 积分。单任务上限 {points(tariff.run_limit_points)} 积分。</p>}
        <div className="cloud-model-actions">
          <button type="button" className="btn small" disabled={busy || loading} onClick={() => void perform(() => readWallet())}>刷新余额</button>
          <button type="button" className="btn small" disabled={busy} onClick={() => void perform(async () => {
            setCloudModel(await api.cloudModelActive(!cloudModel.active))
          })}>{cloudModel.active ? '切换到自带模型' : '启用若境云模型'}</button>
          <button type="button" className="btn small" disabled={busy} onClick={() => void perform(async () => {
            setCloudModel(await api.cloudLogout())
          })}>退出云模型账号</button>
        </div>
        {loading && !wallet && <p className="pref-hint" role="status">正在读取积分余额…</p>}
        {wallet && <>
          <div className="cloud-balance" aria-live="polite">
            <span>可用积分 <strong>{points(wallet.available)}</strong></span>
            <span>调用中预留 <b>{points(wallet.reserved)}</b></span>
          </div>
          {!!wallet.packages?.length && <section className="cloud-model-list" aria-label="积分充值">
            <h4>{wallet.payment_mode === 'sandbox' ? '积分充值 · 支付宝沙箱' : '积分充值'}</h4>
            <div className="cloud-model-actions">
              {wallet.packages.map(pack => <button type="button" key={pack.id} className="btn" disabled={busy} onClick={() => void perform(async () => {
                await api.cloudRecharge(pack.id)
                await readWallet()
              })}>{points(pack.points)} 积分 · {price(pack.price_cents)}</button>)}
            </div>
            {wallet.recharges?.map(order => <div className="cloud-model-row" key={order.id}>
              <span>{points(order.points)} 积分 · {price(order.price_cents)}<small>{order.id}</small></span>
              <span>{order.status === 'paid' ? '已到账' : order.status === 'closed' ? '已关闭' : '待支付'}</span>
              {order.status === 'pending' && <div className="cloud-model-actions">
                {order.checkout_url && <CheckoutLink url={order.checkout_url}/>}
                <button type="button" className="btn small" disabled={busy} onClick={() => void perform(async () => {
                  await api.refreshCloudRecharge(order.id)
                  await readWallet()
                })}>刷新订单</button>
              </div>}
            </div>)}
          </section>}
          {!!wallet.runs.length && <section className="cloud-model-list" aria-label="任务扣费">
            <h4>最近任务扣费</h4>
            {wallet.runs.map(run => <div className="cloud-model-row" key={run.run}>
              <span>{run.run}<small>{date(run.at)} · {run.calls} 次调用</small></span>
              <b>{points(run.spent)} 积分</b>
            </div>)}
          </section>}
          <section className="cloud-model-list" aria-label="积分明细">
            <h4>最近 30 笔积分明细</h4>
            {!wallet.entries.length && <p className="pref-hint">暂无积分记录</p>}
            {wallet.entries.map(entry => <div className="cloud-model-row" key={`${entry.kind}-${entry.reference}`}>
              <span>{entry.kind === 'credit' ? (entry.points > 0 ? '积分入账' : '充值退回') : entry.model}
                <small>{date(entry.at)} · {entry.run && entry.run !== entry.reference ? entry.run : entry.reference}</small>
                {entry.kind === 'model' && <small>{entry.prompt_tokens == null ? '本次未取得用量，预留已释放' :
                  `输入 ${points(entry.prompt_tokens)} · 缓存命中 ${points(entry.cached_tokens ?? 0)} · 输出 ${points(entry.completion_tokens ?? 0)} Token`}</small>}
              </span>
              <b>{entry.points > 0 ? '+' : ''}{points(entry.points)} 积分</b>
            </div>)}
          </section>
        </>}
      </>}
    {error && <p className="cloud-model-error" role="alert">{error}</p>}
  </Group>
}
