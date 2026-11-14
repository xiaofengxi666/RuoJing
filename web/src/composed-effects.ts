import * as THREE from 'three'
import { EFFECT_FAMILIES, type GameEffect } from './pixel-effects.ts'
import type { CanvasEffectRecipe } from './types.ts'
import type { Effect2DModule } from './effects-2d.ts'
import type { Effect3DModule } from './effects-3d.ts'
import {
  CUSTOM_EFFECT_ID, layerAlpha, layerProgress, layerSeed, sampleEffectParticle, type EffectComposition, type EffectLayer,
} from './effect-composition.ts'

function colorAt(a: string, b: string, t: number) {
  const ca = parseInt(a.slice(1), 16), cb = parseInt(b.slice(1), 16)
  const values = [16, 8, 0].map(shift => Math.round((ca >> shift & 255) * (1 - t) + (cb >> shift & 255) * t))
  return `rgb(${values.join(',')})`
}
function lightningPoints(layer: EffectLayer, progress: number, seed: number, time: number) {
  const angle = layer.direction * Math.PI / 180, length = layer.size + (layer.end_size - layer.size) * progress
  return Array.from({ length: 13 }, (_, i) => {
    const p = i / 12, jitter = i === 0 || i === 12 ? 0 : Math.sin(seed + i * 127.1 + Math.floor(time * 20) * 13.7) * 9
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
          for (let i = 0; i < layer.count; i++) {
            const particle = sampleEffectParticle(layer, i, time, seed)
            if (!particle || particle.size < .05) continue
            ctx.globalAlpha = particle.alpha; ctx.fillStyle = colorAt(color, endColor, particle.progress)
            if (pixel) ctx.fillRect(Math.round(particle.x / 4) * 4, Math.round(particle.y / 4) * 4, Math.max(4, Math.round(particle.size / 4) * 4), Math.max(4, Math.round(particle.size / 4) * 4))
            else {
              ctx.shadowColor = color; ctx.shadowBlur = particle.size * 2
              ctx.beginPath(); ctx.arc(particle.x, particle.y, particle.size, 0, Math.PI * 2); ctx.fill()
            }
          }
        } else {
          const radius = Math.max(.01, layer.size + (layer.end_size - layer.size) * progress)
          ctx.globalAlpha = layer.opacity * layerAlpha(progress)
          ctx.strokeStyle = ctx.fillStyle = colorAt(color, endColor, progress)
          ctx.lineWidth = Math.max(1, layer.size * .18 * (1 - progress) + 1)
          if (!pixel) { ctx.shadowColor = color; ctx.shadowBlur = 12 }
          if (layer.type === 'lightning') {
            ctx.beginPath()
            lightningPoints(layer, progress, seed, time).forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y))
            ctx.stroke()
          } else {
            ctx.translate(layer.x, layer.y); ctx.rotate(layer.rotation * (time - layer.start) * Math.PI / 180)
            if (layer.type === 'glow') {
              if (!pixel) {
                const fill = ctx.createRadialGradient(0, 0, 0, 0, 0, radius)
                fill.addColorStop(0, '#ffffff'); fill.addColorStop(.18, colorAt(color, endColor, progress)); fill.addColorStop(1, 'transparent')
                ctx.fillStyle = fill
              }
              ctx.beginPath(); ctx.arc(0, 0, radius, 0, Math.PI * 2); ctx.fill()
            } else {
              ctx.beginPath(); ctx.arc(0, 0, radius, 0, Math.PI * (layer.type === 'arc' ? 1.35 : 2)); ctx.stroke()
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
        const color = new THREE.Color(options.palette[index * 2 % options.palette.length] ?? layer.color)
        const endColor = new THREE.Color(options.palette[(index * 2 + 1) % options.palette.length] ?? layer.end_color)
        const blend = layer.blend === 'add' ? THREE.AdditiveBlending : THREE.NormalBlending
        const material = () => new THREE.MeshBasicMaterial({ color, transparent: true, depthWrite: false,
          blending: blend, side: THREE.DoubleSide, toneMapped: false })
        const objects: THREE.Mesh<THREE.BufferGeometry, THREE.MeshBasicMaterial>[] = []
        let line: THREE.Line<THREE.BufferGeometry, THREE.LineBasicMaterial> | undefined
        if (layer.type === 'lightning') {
          const geometry = new THREE.BufferGeometry().setAttribute('position', new THREE.BufferAttribute(new Float32Array(39), 3))
          line = new THREE.Line(geometry, new THREE.LineBasicMaterial({ color, transparent: true, depthWrite: false, blending: blend, toneMapped: false }))
          group.add(line)
        } else {
          const geometry = layer.type === 'ring' || layer.type === 'arc'
            ? new THREE.TorusGeometry(1, .045, 8, 64, layer.type === 'arc' ? Math.PI * 1.35 : Math.PI * 2)
            : new THREE.IcosahedronGeometry(1, layer.type === 'glow' ? 3 : 1)
          for (let i = 0; i < (layer.type === 'particles' ? layer.count : 1); i++) {
            const object = new THREE.Mesh(geometry, material()); objects.push(object); group.add(object)
          }
        }
        return { layer, group, color, endColor, objects, line, seed: layerSeed(options.seed, layer.id) }
      })
      return { root, update(time) {
        for (const { layer, group, color, endColor, objects, line, seed } of layers) {
          const progress = layerProgress(layer, time)
          group.visible = progress !== null
          if (progress === null) continue
          if (layer.type === 'particles') {
            for (const [i, object] of objects.entries()) {
              const p = sampleEffectParticle(layer, i, time, seed)
              object.visible = !!p && p.size > .05
              if (!p) continue
              object.position.set(p.x / unit, -p.y / unit, p.z / unit)
              object.scale.setScalar(Math.max(.001, p.size / unit))
              object.rotation.set(time + i, time * .7, time * .5)
              object.material.opacity = p.alpha; object.material.color.copy(color).lerp(endColor, p.progress)
            }
          } else if (line) {
            const positions = line.geometry.getAttribute('position') as THREE.BufferAttribute
            lightningPoints(layer, progress, seed, time).forEach(([x, y], i) => positions.setXYZ(i, x / unit, -y / unit, (layer.z + Math.sin(i * 2.1) * 5) / unit))
            positions.needsUpdate = true; line.geometry.computeBoundingSphere()
            line.material.opacity = layer.opacity * layerAlpha(progress); line.material.color.copy(color).lerp(endColor, progress)
          } else {
            const object = objects[0], radius = Math.max(.001, (layer.size + (layer.end_size - layer.size) * progress) / unit)
            object.position.set(layer.x / unit, -layer.y / unit, layer.z / unit)
            object.scale.setScalar(radius)
            object.rotation.set(layer.type === 'ring' ? Math.PI / 2 : .25, .2, layer.rotation * (time - layer.start) * Math.PI / 180)
            object.material.opacity = layer.opacity * layerAlpha(progress) * (layer.type === 'glow' ? .45 : 1)
            object.material.color.copy(color).lerp(endColor, progress)
          }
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
  return Object.values(EFFECT_FAMILIES).flatMap(family => family.effects).find(effect => effect.id === recipe.effect_id)
}
