import { useEffect, useRef, type RefObject } from 'react'
import { DEFAULT_EFFECT_OPTIONS, makePlayer, type EffectOptions, type PixelEffect } from '../pixel-effects'

type Props = { effect: PixelEffect; active?: boolean; paused?: boolean; options?: EffectOptions; restart?: number;
  onTime?: (value: number) => void; canvasRef?: RefObject<HTMLCanvasElement | null>; thumbnail?: boolean }

export default function PixelEffectCanvas({ effect, active = true, paused = false, options = DEFAULT_EFFECT_OPTIONS, restart = 0, onTime, canvasRef, thumbnail = false }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const state = useRef({ paused, speed: options.speed, onTime }); state.current = { paused, speed: options.speed, onTime }
  useEffect(() => {
    const target = canvas.current!
    target.width = effect.module.meta.size[0]; target.height = effect.module.meta.size[1]
    if (canvasRef) canvasRef.current = target
    const context = target.getContext('2d')!
    let player = makePlayer(effect, options)
    const { duration, loop } = effect.module.meta
    player.fx.update(thumbnail ? Math.min(duration * .32, 1) : .08); player.draw(context)
    let frame = 0, last: number | undefined, updated = 0
    const tick = (time: number) => {
      frame = requestAnimationFrame(tick)
      if (last === undefined) { last = time; return }
      const dt = Math.min((time - last) / 1000, .05); last = time
      if (state.current.paused || document.hidden) return
      player.fx.update(dt * state.current.speed)
      if (!loop && player.fx.t > duration + .45) player = makePlayer(effect, options)
      player.draw(context)
      if (time - updated > 100) { state.current.onTime?.(loop ? player.fx.t % duration : Math.min(player.fx.t, duration)); updated = time }
    }
    if (active) frame = requestAnimationFrame(tick)
    return () => { cancelAnimationFrame(frame); if (canvasRef) canvasRef.current = null }
  }, [effect, options.palette, options.mirror, options.seed, active, restart, thumbnail, canvasRef])
  return <canvas ref={canvas} className="pfx-canvas" role="img" aria-label={`${effect.name}动态预览`} />
}
