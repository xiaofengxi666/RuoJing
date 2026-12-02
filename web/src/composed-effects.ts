import * as THREE from 'three'
import { ALL_EFFECTS, type GameEffect } from './pixel-effects.ts'
import type { CanvasEffectRecipe } from './types.ts'
import { ramp, type Effect2DModule, type RGB } from './effects-2d.ts'
import { Glows, type Effect3DModule } from './effects-3d.ts'
import {
  CUSTOM_EFFECT_ID, layerAlpha, layerProgress, layerSeed, sampleEffectParticle, type EffectComposition, type EffectLayer,
} from './effect-composition.ts'

const TAU = Math.PI * 2, LIGHTNING_POINTS = 13
const mixRgb = (a: RGB, b: RGB, t: number): RGB => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t]
function colorAt(a: string, b: string, t: number) {
  const ca = parseInt(a.slice(1), 16), cb = parseInt(b.slice(1), 16)
  const values = [16, 8, 0].map(shift => Math.round((ca >> shift & 255) * (1 - t) + (cb >> shift & 255) * t))
  return `rgb(${values.join(',')})`
}
function lightningPoints(layer: EffectLayer, progress: number, seed: number, time: number) {
  const angle = layer.direction * Math.PI / 180, length = layer.size + (layer.end_size - layer.size) * progress
  return Array.from({ length: LIGHTNING_POINTS }, (_, i) => {
    const p = i / (LIGHTNING_POINTS - 1), jitter = i === 0 || i === LIGHTNING_POINTS - 1 ? 0 : Math.sin(seed + i * 127.1 + Math.floor(time * 20) * 13.7) * 9
    return [layer.x + Math.cos(angle) * length * p - Math.sin(angle) * jitter,
      layer.y + Math.sin(angle) * length * p + Math.cos(angle) * jitter] as const
  })
}

function composition2D(composition: EffectComposition): Effect2DModule {
  const pixel = composition.style === 'pixel', size = pixel ? 64 : 256
  const palette = composition.layers.flatMap(layer => [layer.color, layer.end_color])
  return { meta: { size: [size, size], origin: [size / 2, size / 2], duration: composition.duration,
    loop: composition.loop, fps: 30, palette },
    draw(ctx, time, options) {
      ctx.save()
      if (pixel) ctx.scale(.25, .25)
      for (const [index, layer] of composition.layers.entries()) {
        const progress = layerProgress(layer, time)
        if (progress === null) continue
        const seed = layerSeed(options.seed, layer.id)
        const color = options.palette[index * 2 % options.palette.length] ?? layer.color
        const endColor = options.palette[(index * 2 + 1) % options.palette.length] ?? layer.end_color
        ctx.save(); ctx.globalCompositeOperation = layer.blend === 'add' ? 'lighter' : 'source-over'
        if (layer.type === 'particles') {
          // shadowBlur 每次填充都要做一遍高斯模糊，粒子多时拖慢预览和烘焙；叠加发光的粒子改为先画一圈淡光晕再画实心。
          const halo = !pixel && layer.blend === 'add'
          for (let i = 0; i < layer.count; i++) {
            const particle = sampleEffectParticle(layer, i, time, seed)
            if (!particle || particle.size < .05) continue
            ctx.fillStyle = colorAt(color, endColor, particle.progress)
            if (pixel) {
              ctx.globalAlpha = particle.alpha
              const side = Math.max(4, Math.round(particle.size / 4) * 4)
              ctx.fillRect(Math.round(particle.x / 4) * 4, Math.round(particle.y / 4) * 4, side, side)
              continue
            }
            if (halo) {
              ctx.globalAlpha = particle.alpha * .28
              ctx.beginPath(); ctx.arc(particle.x, particle.y, particle.size * 2.2, 0, TAU); ctx.fill()
            }
            ctx.globalAlpha = particle.alpha
            ctx.beginPath(); ctx.arc(particle.x, particle.y, particle.size, 0, TAU); ctx.fill()
          }
        } else {
          const radius = Math.max(.01, layer.size + (layer.end_size - layer.size) * progress)
          const alpha = layer.opacity * layerAlpha(progress), width = Math.max(1, layer.size * .18 * (1 - progress) + 1)
          ctx.strokeStyle = ctx.fillStyle = colorAt(color, endColor, progress)
          // 线条先用三倍线宽、低透明度描一遍作光晕，再描实线，代替 shadowBlur
          const stroke = () => {
            if (!pixel) { ctx.globalAlpha = alpha * .3; ctx.lineWidth = width * 3; ctx.stroke() }
            ctx.globalAlpha = alpha; ctx.lineWidth = width; ctx.stroke()
          }
          ctx.globalAlpha = alpha
          if (layer.type === 'lightning') {
            ctx.lineJoin = 'round'; ctx.beginPath()
            lightningPoints(layer, progress, seed, time).forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y))
            stroke()
          } else {
            ctx.translate(layer.x, layer.y); ctx.rotate(layer.rotation * (time - layer.start) * Math.PI / 180)
            if (layer.type === 'glow') {
              if (!pixel) {
                const fill = ctx.createRadialGradient(0, 0, 0, 0, 0, radius)
                fill.addColorStop(0, '#ffffff'); fill.addColorStop(.18, colorAt(color, endColor, progress)); fill.addColorStop(1, 'transparent')
                ctx.fillStyle = fill
              }
              ctx.beginPath(); ctx.arc(0, 0, radius, 0, TAU); ctx.fill()
            } else {
              ctx.lineCap = 'round'; ctx.beginPath(); ctx.arc(0, 0, radius, 0, Math.PI * (layer.type === 'arc' ? 1.35 : 2)); stroke()
            }
          }
        }
        ctx.restore()
      }
      ctx.restore()
    } }
}

function composition3D(composition: EffectComposition): Effect3DModule {
  const unit = 50, palette = composition.layers.flatMap(layer => [layer.color, layer.end_color])
  return { meta: { size: [256, 256], origin: [128, 128], duration: composition.duration, loop: composition.loop, fps: 30, palette, unit },
    build(options) {
      const root = new THREE.Group()
      const layers = composition.layers.map((layer, index) => {
        const group = new THREE.Group(); root.add(group)
        const start = options.palette[index * 2 % options.palette.length] ?? layer.color
        const end = options.palette[(index * 2 + 1) % options.palette.length] ?? layer.end_color
        // 光点直接吃 sRGB 数值；网格材质用 THREE.Color，由渲染器做色彩空间转换
        const [rgb, endRgb] = ramp([start, end]), color = new THREE.Color(start), endColor = new THREE.Color(end)
        const blend = layer.blend === 'add' ? THREE.AdditiveBlending : THREE.NormalBlending
        let mesh: THREE.Mesh<THREE.BufferGeometry, THREE.MeshBasicMaterial> | undefined
        let line: THREE.Line<THREE.BufferGeometry, THREE.LineBasicMaterial> | undefined
        let glows: Glows | undefined
        // 粒子、辉光与闪电节点都画成同一组朝向相机的光点：每层一次绘制调用，不再为每颗粒子建网格和材质
        if (layer.type === 'particles' || layer.type === 'glow' || layer.type === 'lightning') {
          glows = new Glows(layer.type === 'particles' ? layer.count : layer.type === 'glow' ? 2 : LIGHTNING_POINTS,
            { blend: layer.blend === 'add' ? 'add' : 'alpha', shape: layer.blend === 'add' ? 'soft' : 'puff' })
          group.add(glows.points)
        }
        if (layer.type === 'lightning') {
          const geometry = new THREE.BufferGeometry().setAttribute('position', new THREE.BufferAttribute(new Float32Array(LIGHTNING_POINTS * 3), 3))
          line = new THREE.Line(geometry, new THREE.LineBasicMaterial({ color, transparent: true, depthWrite: false, blending: blend, toneMapped: false }))
          line.frustumCulled = false
          group.add(line)
        } else if (layer.type === 'ring' || layer.type === 'arc') {
          mesh = new THREE.Mesh(new THREE.TorusGeometry(1, .045, 8, 64, layer.type === 'arc' ? Math.PI * 1.35 : Math.PI * 2),
            new THREE.MeshBasicMaterial({ color, transparent: true, depthWrite: false, blending: blend, side: THREE.DoubleSide, toneMapped: false }))
          group.add(mesh)
        }
        return { layer, group, rgb, endRgb, color, endColor, mesh, line, glows, seed: layerSeed(options.seed, layer.id) }
      })
      return { root, update(time) {
        for (const { layer, group, rgb, endRgb, color, endColor, mesh, line, glows, seed } of layers) {
          const progress = layerProgress(layer, time)
          group.visible = progress !== null
          if (progress === null) continue
          glows?.begin()
          const alpha = layer.opacity * layerAlpha(progress)
          if (layer.type === 'particles') {
            for (let i = 0; i < layer.count; i++) {
              const p = sampleEffectParticle(layer, i, time, seed)
              if (!p || p.size <= .05) continue
              glows!.add(p.x / unit, -p.y / unit, p.z / unit, p.size * 2.6 / unit, mixRgb(rgb, endRgb, p.progress), p.alpha)
            }
          } else if (layer.type === 'glow') {
            const radius = Math.max(.001, (layer.size + (layer.end_size - layer.size) * progress) / unit), tone = mixRgb(rgb, endRgb, progress)
            glows!.add(layer.x / unit, -layer.y / unit, layer.z / unit, radius * 2.4, tone, alpha * .8)
            glows!.add(layer.x / unit, -layer.y / unit, layer.z / unit, radius * .7, [255, 255, 255], alpha * .7)
          } else if (line) {
            const positions = line.geometry.getAttribute('position') as THREE.BufferAttribute, tone = mixRgb(rgb, endRgb, progress)
            lightningPoints(layer, progress, seed, time).forEach(([x, y], i) => {
              const z = (layer.z + Math.sin(i * 2.1) * 5) / unit
              positions.setXYZ(i, x / unit, -y / unit, z)
              glows!.add(x / unit, -y / unit, z, (layer.size * .5 + 6) / unit, tone, alpha * .45)
            })
            positions.needsUpdate = true
            line.material.opacity = alpha; line.material.color.copy(color).lerp(endColor, progress)
          } else if (mesh) {
            const radius = Math.max(.001, (layer.size + (layer.end_size - layer.size) * progress) / unit)
            mesh.position.set(layer.x / unit, -layer.y / unit, layer.z / unit)
            mesh.scale.setScalar(radius)
            mesh.rotation.set(layer.type === 'ring' ? Math.PI / 2 : .25, .2, layer.rotation * (time - layer.start) * Math.PI / 180)
            mesh.material.opacity = alpha; mesh.material.color.copy(color).lerp(endColor, progress)
          }
          glows?.end()
        }
      } }
    } }
}

export function composedEffect(composition: EffectComposition): GameEffect {
  const info = { id: CUSTOM_EFFECT_ID, name: composition.name, category: '我的制作', composition,
    description: `${composition.layers.length} 个可编辑图层 · ${composition.duration} 秒 · ${composition.loop ? '循环' : '单次'}` }
  return composition.dimension === '3d' ? { ...info, kind: '3d', module: composition3D(composition) }
    : { ...info, kind: '2d', module: composition2D(composition) }
}
export function resolveCanvasEffect(recipe: CanvasEffectRecipe): GameEffect | undefined {
  if (recipe.effect_id === CUSTOM_EFFECT_ID) return recipe.composition ? composedEffect(recipe.composition) : undefined
  return ALL_EFFECTS.find(effect => effect.id === recipe.effect_id)
}
