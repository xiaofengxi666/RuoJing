import { useLayoutEffect, useMemo, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, Monitor, RotateCcw, Smartphone } from 'lucide-react'
import { coreUrl } from '../../api'
import { hasSeriesTag } from '../../game-components'
import type { GameComponent } from '../../types'
import Modal from '../shared/Modal'
import navigatorImage from './demo-navigator.svg?inline'
import DemoEffect, { effectForAction } from './DemoEffect'
import './game-components.css'

// Only original catalog entries are passed here. The fixed sandbox relay hosts a single
// self-contained module without access to project files, network requests or creator state.
function demoDocument(component: GameComponent) {
  const preview = component.preview!
  const files = new Map(component.files.map(file => [file.path, file.content]))
  const styles = (preview.stylesheets ?? []).map(key => files.get(key)).join('\n')
  const events = [...new Set(component.interfaces.flatMap(line => line.match(/\bon[A-Z]\w{0,36}\b/g) ?? []))]
  // Match the canvas's nested defaults, e.g. player.name in the mini-game lobby.
  const initial: Record<string, unknown> = {}
  for (const param of preview.params ?? []) {
    if (param.default == null) continue
    const path = param.key.split('.')
    const key = path.pop()!
    let parent = initial
    for (const part of path) parent = (parent[part] ??= {}) as Record<string, unknown>
    parent[key] = param.default
  }
  if (component.id === 'rpg-lobby-ui') initial.characterImage = navigatorImage
  if (component.id === 'mini-game-lobby') initial.sceneImage = navigatorImage
  const script = `
    ${files.get(preview.entry)}
    {
      const notify = (method, params) => parent.postMessage({ jsonrpc: '2.0', method: 'demo/' + method, params }, '*');
      document.addEventListener('keydown', e => {
        if (e.key === 'Escape') notify('close');
      });
      try {
        const options = ${JSON.stringify(initial)};
        const demo = ${JSON.stringify(component.id)};
        const callbacks = Object.fromEntries(${JSON.stringify(events)}.map(key => [key, (...args) => {
          // Give the sample game its own ephemeral resource and inventory state.
          if (demo === 'battle-hud' && (key === 'onCast' || key === 'onReady')) {
            const delta = key === 'onCast' ? -args[1] : options.skills.find(s => s.id === args[0])?.cost ?? 0;
            options.energy = Math.min(options.maxEnergy, options.energy + delta);
            instance.update({ energy: options.energy });
          }
          if (demo === 'travel-pack' && key === 'onUse') {
            const item = options.items.find(i => i.id === args[0]);
            if (!item?.usable || item.count < 1) return false;
            item.count--;
            instance.update({items: options.items});
          }
          notify('event', { key, args });
        }]));
        const root = document.getElementById('sample');
        const instance = ${preview.mount}(root, { ...options, ...callbacks });
        window.addEventListener('pagehide', () => typeof instance === 'function' ? instance() : instance?.destroy?.(), { once:true });
        requestAnimationFrame(() => requestAnimationFrame(() => {
          const bounds = root.firstElementChild?.getBoundingClientRect();
          notify(bounds?.width && bounds.height ? 'ready' : 'error');
        }));
      } catch { notify('error'); }
    }`
  return `<html lang="zh-CN"><head><meta charset="utf-8">
    <style>
      html,body,#sample{margin:0;height:100%;overflow:auto}
      #sample > *{box-sizing:border-box;min-height:0!important;height:100%!important;max-height:100%}
      ${styles.replace(/<\/style/gi, '<\\/style')}
    </style></head><body><div id="sample"></div>
    <script type="module">${script.replace(/<\/script/gi, '<\\/script')}</script></body></html>`
}

type Props = {
  component: GameComponent
  choices: GameComponent[]
  onSelect: (next: GameComponent) => void
  onClose: () => void
}

export default function ComponentDemo({ component, choices, onSelect, onClose }: Props) {
  const [narrow, setNarrow] = useState(() => window.innerWidth < 620 && hasSeriesTag(component))
  const [revision, setRevision] = useState(0)
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading')
  const [notice, setNotice] = useState('')
  const [cue, setCue] = useState<{ effect: string } | null>(null)
  const [scale, setScale] = useState(1)
  const iframe = useRef<HTMLIFrameElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const html = useMemo(() => demoDocument(component), [component])
  const width = narrow ? 320 : component.preview!.width ?? 375
  const height = narrow ? 568 : component.preview!.height ?? 667
  const index = choices.indexOf(component)
  const close = useRef(onClose)
  close.current = onClose

  function restart(next?: GameComponent) {
    setStatus('loading')
    setNotice('')
    setCue(null)
    setRevision(n => n + 1)
    if (next) onSelect(next)
  }

  useLayoutEffect(() => {
    const box = stage.current!
    const fit = () => setScale(Math.min(1, box.clientWidth / width, box.clientHeight / height))
    const observer = new ResizeObserver(fit)
    observer.observe(box)
    fit()
    return () => observer.disconnect()
  }, [height, width])

  useLayoutEffect(() => {
    const timeout = window.setTimeout(() => setStatus('error'), 10000)
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)')
    const stopEffect = () => { if (motion.matches) setCue(null) }
    const receive = (event: MessageEvent) => {
      const target = iframe.current?.contentWindow
      if (!target || event.source !== target || event.origin !== 'null') return
      const message = event.data
      if (message?.type === 'ruojing.mcp.sandbox-ready') {
        target.postMessage({ type: 'ruojing.mcp.load', html }, '*')
        return
      }
      if (message?.jsonrpc !== '2.0') return
      switch (message.method) {
        case 'demo/close': close.current(); break
        case 'demo/event': {
          const { key, args } = message.params ?? {}
          if (typeof key !== 'string' || !Array.isArray(args)) return
          setNotice(key + '(' + args.map(arg => JSON.stringify(arg)).join(', ') + ')')
          const effect = effectForAction(component.id, key, args)
          if (effect && !motion.matches) setCue({ effect })
          break
        }
        case 'demo/ready':
        case 'demo/error':
          window.clearTimeout(timeout)
          setStatus(message.method === 'demo/ready' ? 'ready' : 'error')
      }
    }
    window.addEventListener('message', receive)
    motion.addEventListener('change', stopEffect)
    return () => {
      motion.removeEventListener('change', stopEffect)
      window.removeEventListener('message', receive)
      window.clearTimeout(timeout)
    }
  }, [html, revision, component.id])

  const previous = choices.at(index - 1)
  const next = choices[index + 1] ?? choices[0]
  const navigation = index >= 0 && choices.length > 1 && previous && next && (
    <div className="game-component-demo-nav" role="group" aria-label="切换试用组件">
      <button type="button" className="icon-btn" aria-label="上一个组件" title={previous.name}
        onClick={() => restart(previous)}><ChevronLeft size={17}/></button>
      <span>{index + 1} / {choices.length}</span>
      <button type="button" className="icon-btn" aria-label="下一个组件" title={next.name}
        onClick={() => restart(next)}><ChevronRight size={17}/></button>
    </div>
  )
  return <Modal wide className="game-component-demo" title={component.name} onClose={onClose} headerActions={navigation}>
    <div className="game-component-demo-tools">
      <button type="button" className="btn small" aria-pressed={!narrow} onClick={() => setNarrow(false)}><Monitor size={15}/>设计尺寸</button>
      <button type="button" className="btn small" aria-pressed={narrow} onClick={() => setNarrow(true)}><Smartphone size={15}/>窄屏</button>
      <span>{width} × {height}</span>
      <button type="button" className="btn small" onClick={() => restart()}><RotateCcw size={15}/>重置试用</button>
    </div>
    <div className="game-component-demo-stage" data-status={status}>
      <div ref={stage} style={{ height, width: Math.max(460, width) }}>
        <iframe key={revision} ref={iframe} src={coreUrl('/mcp-app-sandbox.html')} sandbox="allow-scripts" referrerPolicy="no-referrer"
          title={component.name + '交互试用'} tabIndex={0} width={width} height={height}
          style={{ transform: scale < 1 ? `scale(${scale})` : undefined }} />
        {cue && <DemoEffect cue={cue} width={width * scale} height={height * scale}/>}
      </div>
      <output data-event={!!notice}>{status === 'loading' ? '正在打开试用…' : status === 'error' ? '组件未能加载，请点击「重置试用」重试。'
        : notice || '使用示例数据，操作后可查看回调。'}</output>
    </div>
  </Modal>
}
