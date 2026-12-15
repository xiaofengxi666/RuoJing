import { useEffect, useRef } from 'react'

// Only built-in demo actions can trigger a catalog effect. Data never leaves the preview.
export function effectForAction(id: string, key: string, args: unknown[]) {
  const [item] = args
  switch (id + '/' + key) {
    case 'battle-hud/onCast':
      switch (item) {
        case 'dash': return 'prism-dash'
        case 'bell': return 'echo-bell'
        case 'tide': return 'star-whale'
        case 'ward': return 'tide-gate'
      }
      break
    case 'hero-profile/onLevelUp':
    case 'daily-signin/onClaim':
    case 'quest-board/onClaim':
    case 'voyage-map/onArrive':
      return 'festival-sky'
    case 'scene-dialogue/onChoice': return item === 'whale' ? 'star-whale' : 'echo-bell'
    case 'relic-draft/onChoose': return item === 'leaf' ? 'heart-mend' : item === 'moon' ? 'koi-circle' : 'echo-bell'
    case 'travel-pack/onUse': return 'heart-mend'
    case 'save-slots/onLoad': return 'wind-chime'
  }
}

type Props = { cue: { effect: string }; width: number; height: number }

/** Draw one pass over the sandbox without intercepting pointer input or loading project data. */
export default function DemoEffect({ cue, width, height }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const target = canvas.current!
    const context = target.getContext('2d')
    if (!context) return
    let closed = false, frame = 0
    let dispose: (() => void) | undefined
    const clear = () => {
      cancelAnimationFrame(frame)
      dispose?.()
      dispose = undefined
      context.clearRect(0, 0, target.width, target.height)
    }
    void import('../../pixel-effects').then(({ ALL_EFFECTS, canRender3D, makePlayer }) => {
      if (closed) return
      let effect = ALL_EFFECTS.find(fx => fx.id === 'ruojing/' + cue.effect)
      if (effect?.kind === '3d' && !canRender3D()) effect = ALL_EFFECTS.find(fx => fx.id === 'ruojing/festival-sky')
      if (!effect) return
      const player = makePlayer(effect)
      dispose = player.dispose
      const { size, duration } = effect.module.meta
      target.width = size[0]
      target.height = size[1]
      target.style.imageRendering = effect.kind ? 'auto' : 'pixelated'
      target.style.objectFit = 'contain'
      let last = performance.now(), elapsed = 0
      const tick = (now: number) => {
        const dt = Math.max(0, Math.min(.08, (now - last) / 1000))
        last = now
        elapsed += dt
        if (elapsed >= duration) { clear(); return }
        target.style.opacity = String(Math.min(1, (duration - elapsed) / .24))
        player.fx.update(dt)
        player.draw(context)
        frame = requestAnimationFrame(tick)
      }
      frame = requestAnimationFrame(tick)
    }).catch(clear)
    return () => { closed = true; clear() }
  }, [cue])
  return <canvas ref={canvas} aria-hidden="true" style={{ width: width * .76, height: height * .75 }} />
}
