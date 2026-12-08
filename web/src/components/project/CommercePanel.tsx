import { useEffect, useState, type FormEvent } from 'react'
import { Download, ExternalLink, Store } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { CommerceState, Project } from '../../types'
import { useToast } from '../../ui'
import './commerce.css'

export default function CommercePanel({ project, active }: { project: Project; active: boolean }) {
  const [data, setData] = useState<CommerceState | null>(null)
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [price, setPrice] = useState('9.90')
  const [support, setSupport] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const toast = useToast()
  useEffect(() => {
    let stopped = false
    setError('')
    api.commerce(project.id).then(result => {
      if (stopped) return
      setData(result); setTitle(result.product?.title ?? result.default_title)
      setDescription(result.product?.description ?? project.description)
      setPrice(((result.product?.price_cents ?? 990) / 100).toFixed(2)); setSupport(result.product?.support ?? '')
    }).catch(e => { if (!stopped) setError(errMsg(e)) })
    return () => { stopped = true }
  }, [project.id, attempt])

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (busy) return
    const exporting = (event.nativeEvent as SubmitEvent).submitter?.getAttribute('data-export') === 'true'
    const amount = Number(price)
    if (!/^\d+(\.\d{1,2})?$/.test(price) || amount < 0.01 || amount > 10000) {
      setError('请输入 0.01～10000 元的价格，最多两位小数'); return
    }
    setBusy(true); setError('')
    try {
      const saved = await api.saveCommerce(project.id, { title: title.trim(), description: description.trim(), price_cents: Math.round(amount * 100), support: support.trim() })
      setData(saved)
      if (exporting) {
        const blob = await api.downloadStorefront(project.id)
        const url = URL.createObjectURL(blob), link = document.createElement('a')
        link.href = url; link.download = `${project.id}-storefront.zip`; link.click()
        window.setTimeout(() => URL.revokeObjectURL(url), 1000)
        toast('独立商店已导出，解压后按 README 验证与部署')
      } else toast('商品信息已保存')
    } catch(e) { setError(errMsg(e)) }
    finally { setBusy(false) }
  }

  if (!data) return <div className="commerce-loading" role="status">
    {error ? <><p className="job-error">{error}</p><button className="secondary" onClick={() => setAttempt(n => n + 1)}>重试</button></> : '正在读取商品信息…'}
  </div>

  return <div className="commerce-panel">
    <div className="commerce-heading"><span className="commerce-icon"><Store size={26}/></span><div><h2>让你的游戏获得第一笔收入</h2><p>设置一次性解锁价格，导出独立游戏商店，使用自己的支付宝账户收款。</p></div><span className="version-tag">Vibe Pay</span></div>
    <div className="commerce-layout">
      <form className="commerce-card form" onSubmit={submit}>
        <h3>完整游戏 · 付费解锁</h3>
        <label className="field"><span>商品名称</span><input name="product-title" required maxLength={80} value={title} onChange={e => setTitle(e.target.value)} disabled={busy}/></label>
        <label className="field"><span>价格（元）</span><input name="product-price" required inputMode="decimal" type="number" min="0.01" max="10000" step="0.01" value={price} onChange={e => setPrice(e.target.value)} disabled={busy}/><small>玩家单次购买后解锁完整游戏，无订阅扣费。</small></label>
        <label className="field"><span>游戏介绍</span><textarea name="product-description" rows={5} maxLength={4000} value={description} onChange={e => setDescription(e.target.value)} placeholder="介绍玩法、包含的关卡，以及完整版本的体验" disabled={busy}/></label>
        <label className="field"><span>售后联系方式</span><input name="product-support" required maxLength={200} value={support} onChange={e => setSupport(e.target.value)} placeholder="公开客服邮箱或其他联系方式" disabled={busy}/><small>显示在玩家商店中，用于购买与游戏问题反馈。</small></label>
        {error && <p className="job-error" role="alert">{error}</p>}
        <div className="commerce-actions"><button className="secondary" type="submit" disabled={busy}>保存商品</button><button className="primary" type="submit" data-export="true" disabled={busy || active || !!data.issues.length}><Download size={15}/>{busy ? '处理中…' : '保存并导出商店'}</button></div>
        {active && <p className="commerce-note">项目正在制作，完成或取消运行后可以导出最新版本。</p>}
      </form>
      <aside>
        <section className="commerce-card"><h3>发布准备</h3>
          {data.issues.length > 0 ? data.issues.map(issue => <p className="job-error" key={issue}>{issue}</p>) : <p className="commerce-ready">已找到 Web 游戏入口，可以导出</p>}
          <p>{data.trial ? '已找到独立试玩：trial/index.html' : '暂未设置免费试玩，可直接售卖完整游戏。'}</p>
          <p className="commerce-note">需要试玩时，让专家团在工程的 trial/ 目录制作独立试玩，只放公开关卡与资源。商店会将完整游戏保存在付费访问区域。</p>
          <p className="commerce-note">游戏资源请使用相对路径。导出的是当前版本快照；修改游戏后需重新导出和部署。</p>
        </section>
        <section className="commerce-card"><h3>从创作到收款</h3><ol><li>导出商店，按包内 README 本地演示。</li><li>开通支付宝网页收款，在商店服务器配置凭证。</li><li>完成沙箱验证，配置正式环境后上线。</li></ol><p className="commerce-note">尚未配置收款时不会真实扣费。演示订单与真实购买相互隔离，私钥只保存在商店服务器。</p><a href="https://aipay.alipay.com/products/vibe-pay" target="_blank" rel="noreferrer">Vibe Pay 官方指引 <ExternalLink size={13}/></a></section>
      </aside>
    </div>
  </div>
}
