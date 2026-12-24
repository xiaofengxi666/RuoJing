import { ArrowLeft, ArrowUpRight, Braces, CodeXml, LoaderCircle } from 'lucide-react'
import type { WorldModel } from '../../types'
import { sourceDraft, type SourceRequest, type StepSource } from '../../world-model'
import type { SourceLocation } from '../canvas/RuntimeEntityTrace'
import Modal from '../shared/Modal'
import { ResourceImage, ResourceLink } from '../shared/Resource'
import './world-source.css'

export type SourceView = {
  request: SourceRequest
  route: WorldModel['routes'][number]
  result?: StepSource
  error?: string
}

type Props = {
  view: SourceView; intent: string; disabled: boolean; onClose: () => void; onBack: () => void
  onRetry: () => void; onOpenSource: (point: SourceLocation) => void; onAskFix?: (draft: string) => void
}

function Frames({ result }: { result: StepSource }) {
  if (!result.before_frame && !result.after_frame) return null
  return <section className="source-frames" aria-label="原试玩截图">
    {[result.before_frame, result.after_frame].map((url, i) => {
      const label = i ? '操作后' : '操作前'
      return <figure key={label}>
        {url ? <ResourceLink href={url} target="_blank" title="打开原始截图">
          <ResourceImage src={url} alt={`${label}的原试玩截图`}/></ResourceLink> : <span>此步未留截图</span>}
        <figcaption>{label} · 原试玩</figcaption>
      </figure>
    })}
  </section>
}

function Results({ result, disabled, onOpenSource }: Pick<Props, 'disabled' | 'onOpenSource'> & { result: StepSource }) {
  const point = (item: StepSource['candidates'][number]['references'][number], symbol: string | null) => {
    const source = result.dsl ? item.author : item
    return <>
      {result.dsl && <small>生成文件 {item.path}:{item.line}:{item.column}</small>}
      {source && <button type="button" className="text-button" disabled={disabled} title="在工程编辑器中打开"
        onClick={() => onOpenSource({ file: source.path, line: source.line, column: source.column, symbol: result.dsl ? '' : symbol ?? '' })}>
        {source.path}:{source.line}:{source.column}<ArrowUpRight size={13}/></button>}
    </>
  }
  return <>
    <div className="source-outcome">
      <strong>{result.field}</strong>
      <dl>{[['操作前', result.before], ['执行后', result.after], ['仅等待', result.idle]].map(([label, value]) =>
        <div key={String(label)}><dt>{label}</dt><dd>{JSON.stringify(value)}</dd></div>)}</dl>
      <small>{result.action} · {result.device === 'mobile' ? '手机' : '桌面'} · 诊断种子 {result.seed} · 等待 {result.duration_ms} ms</small>
    </div>
    <Frames result={result}/>
    {result.dsl && <p>仅可打开有源码映射的 DSL 位置。生成脚本用于核对本次运行。</p>}
    {result.status === 'also_idle' ? <p role="status">仅等待也得到了相同结果。可换一个步骤，或检查计时器和自动推进逻辑。</p>
      : result.status === 'no_match' ? <p role="status">已复现变化，未定位到能区分操作和等待的独立脚本函数。请检查内联脚本或持续运行的更新函数。</p>
        : <section className="source-candidates" aria-label="操作相关函数">
          <h3>操作相关函数 <small>显示 {result.candidates.length} / {result.matched} · 两次均调用 {result.shared} 个函数</small></h3>
          <p>这些函数或其中的分支只在操作时运行。相同字段名和执行记录只能提供排查线索，不能证明因果。</p>
          {result.candidates.map(item => <article key={`${item.path}:${item.line}:${item.column}`}>
            <header><CodeXml size={16}/><strong>{item.symbol || '匿名函数'}</strong>
              {item.write_site && <span>写入同名字段</span>}{item.displays_output && <span>更新画面</span>}
              {item.input_event && <span>输入线索 · {item.input_event}</span>}
              <small>调用次数 · 操作 {item.calls} / 等待 {item.idle_calls}</small>{point(item, item.symbol)}</header>
            <code>{item.text}</code>
            {item.write_site && item.write_site.line !== item.line && <div className="source-write">
              {point(item.write_site, result.field)}<code>{item.write_site.text}</code></div>}
            {!!item.references.length && <details>
              <summary>静态引用 · 最多显示 3 处</summary>
              {item.references.map(ref => <div key={`${ref.path}:${ref.line}:${ref.column}`}>
                {point(ref, item.symbol)}<code>{ref.text}</code>
              </div>)}
            </details>}
          </article>)}
        </section>}
    <small>两次诊断使用临时副本，结果不计入验收。分析草稿可编辑，不会自动发送。</small>
  </>
}

export default function WorldSourceDialog({ view, intent, disabled, onClose, onBack, onOpenSource, onAskFix, onRetry }: Props) {
  const { result, error, route, request } = view
  return <Modal wide className="world-source" title={<><Braces size={19}/> 从试玩定位源码</>} onClose={onClose}
    footer={<>
      <button type="button" className="secondary" onClick={onBack}><ArrowLeft size={14}/> 返回世界模型</button>
      {error && <button type="button" className="secondary" disabled={disabled} onClick={onRetry}>重新对照</button>}
      {result && onAskFix && <button type="button" className="primary" disabled={disabled}
        onClick={() => onAskFix(sourceDraft(result, intent))}>生成分析草稿</button>}
    </>}>
    <div className="source-trial"><strong>{route.name} · 第 {request.step} 步</strong>
      <small>工程 {request.expected_revision.slice(0, 10)}</small>
      <ResourceLink href={route.report_url} target="_blank">原报告 <ArrowUpRight size={12}/></ResourceLink></div>
    {disabled && <p role="alert">工程正在更新或版本已变化，请刷新世界模型后重新定位。</p>}
    {error ? <p role="alert">{error}</p> : result ? <Results result={result} disabled={disabled} onOpenSource={onOpenSource}/>
      : <div role="status" className="source-wait"><LoaderCircle className="spin" size={20}/>
        正在对照第 {request.step} 步的操作和等待，核对 {request.field} 的变化…</div>}
  </Modal>
}
