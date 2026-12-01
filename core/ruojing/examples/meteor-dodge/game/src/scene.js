import { clamp, RELAY_DEPTH, RELAY_MAX, RELAY_X, SECTORS, SHIP_DEPTH, TRACK_WIDTH } from './flight.js'

// ---------------------------------------------------------------------------
// 流星护航 · 场景渲染
// 只负责绘制：投影公式、坐标尺度与 view 字段与规则层严格一致。
// 所有装饰均为平面多边形 / 线性渐变 / 描边，不使用径向渐变球体，不加载网络素材。
// ---------------------------------------------------------------------------

const TAU = Math.PI * 2
const HALF_TRACK = TRACK_WIDTH / 2
const LOCK_RANGE = 152 // 与 flight.js 的锁定窗一致，仅用于可视化
const BEACON_RADIUS = 70
const CYAN = '#a2f5e1'
const AMBER = '#ffd098'
const FLARE = '#ff925b'
const PALE = '#edffe7'
const BLUE = '#8fc7ff'
const INK = 'rgba(3,10,16,.92)'
const FONT = 'ui-monospace, SFMono-Regular, Menlo, "Microsoft YaHei UI", system-ui, monospace'

const LOOK_KEYS = ['sky', 'haze', 'band', 'accent', 'rail', 'dust', 'flow']
const LOOKS = [
  { // 外环碎石带：冷青，尘埃下沉
    sky: [4, 17, 27], haze: [12, 52, 62], band: [26, 92, 100],
    accent: [140, 242, 223], rail: [110, 214, 205], dust: [176, 246, 234], flow: [4, 30],
  },
  { // 余烬风暴：赤橙，火星上飘
    sky: [22, 9, 12], haze: [74, 26, 20], band: [122, 48, 30],
    accent: [255, 182, 126], rail: [255, 150, 96], dust: [255, 205, 160], flow: [12, -40],
  },
  { // 裂隙出口：靛紫，横向裂流
    sky: [9, 10, 28], haze: [32, 36, 84], band: [52, 58, 124],
    accent: [172, 186, 255], rail: [142, 156, 255], dust: [200, 208, 255], flow: [-34, 12],
  },
]

const hash = value => {
  const s = Math.sin(value * 127.1 + 11.7) * 43758.5453
  return s - Math.floor(s)
}

function rgba(color, alpha) {
  return `rgba(${color[0] | 0},${color[1] | 0},${color[2] | 0},${alpha})`
}

function blendLook(a, b, t) {
  const out = {}
  for (const key of LOOK_KEYS) {
    const from = a[key]
    const to = b[key]
    const mixed = new Array(from.length)
    for (let i = 0; i < from.length; i++) mixed[i] = from[i] + (to[i] - from[i]) * t
    out[key] = mixed
  }
  return out
}

function polygon(ctx, fill, points) {
  ctx.beginPath()
  ctx.moveTo(points[0][0], points[0][1])
  for (let i = 1; i < points.length; i++) ctx.lineTo(points[i][0], points[i][1])
  ctx.closePath()
  ctx.fillStyle = fill
  ctx.fill()
}

function label(ctx, value, x, y, size, color, align = 'center', weight = 750) {
  ctx.font = `${weight} ${size}px ${FONT}`
  ctx.textAlign = align
  ctx.textBaseline = 'alphabetic'
  ctx.lineJoin = 'round'
  ctx.lineWidth = Math.max(3, size * .3)
  ctx.strokeStyle = INK
  ctx.strokeText(value, x, y)
  ctx.fillStyle = color
  ctx.fillText(value, x, y)
}

// 机库与飞行中共用同一朝向，玩家始终能读出机头方向。
function drawShip(ctx, sprite, x, y, scale, angle, power) {
  ctx.save()
  ctx.translate(x, y)
  ctx.rotate(angle)
  ctx.scale(scale, scale)
  const length = 42 + power * 40
  const exhaust = ctx.createLinearGradient(0, 26, 0, length + 24)
  exhaust.addColorStop(0, '#fffbcc')
  exhaust.addColorStop(.26, '#7dfbecd6')
  exhaust.addColorStop(.62, '#2ebfd459')
  exhaust.addColorStop(1, '#40b6df00')
  polygon(ctx, exhaust, [[-18, 24], [-9, 25], [-14, length + 26], [-22, 42]])
  polygon(ctx, exhaust, [[5, 27], [15, 29], [11, length + 31], [1, 45]])
  if (power > .9) {
    polygon(ctx, '#d9fff0a8', [[-6, 26], [4, 26], [1, length * .72], [-3, length * .72]])
  }
  if (sprite.naturalWidth) {
    ctx.drawImage(sprite, -56, -60, 122, 122)
  } else {
    polygon(ctx, '#dae7d3', [[0, -46], [12, -11], [41, 12], [41, 27], [20, 23], [0, 34], [-20, 23], [-41, 27], [-41, 12], [-12, -11]])
    polygon(ctx, '#35a99e', [[0, -24], [6, -10], [5, 4], [0, 9], [-5, 4], [-6, -10]])
  }
  ctx.restore()
}

export function createScene(canvas, art, motion, topControls) {
  const ctx = canvas.getContext('2d', { alpha: false })
  const view = { width: 1, height: 1, scale: 1, hudBottom: 0, horizonY: 88, shipY: 400, portrait: false }

  const stars = Array.from({ length: 108 }, (_, i) => ({
    x: hash(i + 1), y: hash(i + 71) * .94, layer: i % 3,
    size: i % 9 === 0 ? 1.9 : 1, phase: hash(i + 33) * TAU,
  }))
  const ambient = Array.from({ length: 30 }, (_, i) => ({
    x: hash(i + 200), y: hash(i + 310), speed: .5 + hash(i + 410) * 1.1,
    size: 1 + hash(i + 510) * 1.8,
  }))
  const motes = Array.from({ length: 72 }, (_, i) => ({
    x: (i * 241) % 719, depth: (i * 131) % 790, speed: 63 + (i % 7) * 16, warm: i % 8 === 0,
  }))

  const particles = []
  const labels = []
  const beams = []
  const rings = []
  const order = []
  let banner = null
  let impact = 0
  let relayImpact = 0
  let hitFlash = 0
  let healFlash = 0
  let boostFlash = 0

  function resize() {
    const { width, height } = canvas.getBoundingClientRect()
    if (!width || !height) return
    let dpr = Math.min(2, window.devicePixelRatio || 1)
    const budget = 2600000
    if (width * height * dpr * dpr > budget) dpr = Math.max(1, Math.sqrt(budget / (width * height)))
    const bufferWidth = Math.round(width * dpr)
    const bufferHeight = Math.round(height * dpr)
    const resized = width !== view.width || height !== view.height || bufferWidth !== canvas.width || bufferHeight !== canvas.height
    if (resized) {
      canvas.width = bufferWidth
      canvas.height = bufferHeight
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      reset()
    }
    view.width = width
    view.height = height
    view.scale = Math.min(width * .94, height * 1.15, 1040) / TRACK_WIDTH
    if (!topControls[0].hidden || resized) {
      view.hudBottom = Math.max(...topControls.map(control => control.getBoundingClientRect().bottom))
      // 远处最大的彗星需要容纳锁定框与装甲格。
      view.horizonY = Math.max(height * .13, view.hudBottom + 20 + 36 * view.scale * .57)
    }
    view.shipY = Math.min(height * .81, height - 66)
    view.portrait = width <= 640 && width < height
  }

  function project(x, depth) {
    const travel = depth / SHIP_DEPTH
    const scale = view.scale * (.57 + .43 * clamp(travel, 0, 1.28))
    return {
      x: view.width / 2 + (x - HALF_TRACK) * scale,
      y: view.horizonY + (view.shipY - view.horizonY) * travel,
      scale,
    }
  }

  function lookOf(flight) {
    const index = clamp(flight.sector, 0, LOOKS.length - 1)
    if (index === 0) return LOOKS[0]
    const t = clamp((flight.time - SECTORS[index].start) / 2.2, 0, 1)
    return t >= 1 ? LOOKS[index] : blendLook(LOOKS[index - 1], LOOKS[index], t)
  }

  // ---- 背景：底色 / 地平线原画 / 星层 /  sector 氛围 ----
  function background(menu, look, clock, shift) {
    const { width, height } = view
    const anim = !motion.matches
    ctx.fillStyle = rgba(look.sky, 1)
    ctx.fillRect(0, 0, width, height)

    if (art.horizon.naturalWidth) {
      const pan = menu || !anim ? 0 : Math.sin(clock * .08) * .1
      const zoom = Math.max(width / art.horizon.naturalWidth, height / art.horizon.naturalHeight) * (menu ? 1 : 1.05)
      const w = art.horizon.naturalWidth * zoom
      const h = art.horizon.naturalHeight * zoom
      ctx.globalAlpha = menu ? .92 : .6
      ctx.drawImage(art.horizon, (width - w) * ((view.portrait ? .78 : .63) + pan), (height - h) * .3, w, h)
      ctx.globalAlpha = 1
    }

    const haze = ctx.createLinearGradient(0, 0, 0, height)
    haze.addColorStop(0, rgba(look.sky, .55))
    haze.addColorStop(.34, rgba(look.haze, .3))
    haze.addColorStop(.72, rgba(look.sky, .5))
    haze.addColorStop(1, rgba(look.sky, .94))
    ctx.fillStyle = haze
    ctx.fillRect(0, 0, width, height)

    // 星云带：斜切平面多边形，制造纵深层次而非球状光斑。
    for (let i = 0; i < 3; i++) {
      const sway = anim ? Math.sin(clock * .06 + i * 1.7) * 7 : 0
      const y = height * (.1 + i * .14) + sway
      const thick = height * (.055 + i * .022)
      ctx.fillStyle = rgba(look.band, .17 - i * .035)
      polygon(ctx, rgba(look.band, .17 - i * .035), [
        [-20, y], [width + 20, y - thick * .55], [width + 20, y + thick * .6], [-20, y + thick * 1.15],
      ])
    }

    for (const star of stars) {
      const depth = star.layer + 1
      const drift = anim ? (clock * (2 + depth * 2)) % height : 0
      const x = star.x * width - shift * depth * 1.6
      const y = (star.y * height + drift) % height
      const twinkle = anim ? .55 + .45 * Math.sin(clock * (1.1 + star.layer * .5) + star.phase) : .8
      ctx.globalAlpha = (.16 + star.layer * .16) * twinkle
      ctx.fillStyle = star.layer === 2 ? rgba(look.dust, 1) : '#dff3ff'
      ctx.fillRect(x, y, star.size, star.size)
    }
    ctx.globalAlpha = 1

    // sector 氛围粒子：外环下沉尘埃 / 余烬上升火星 / 裂隙横流
    ctx.fillStyle = rgba(look.dust, .3)
    for (const mote of ambient) {
      const speed = mote.speed
      const x = ((mote.x * width + look.flow[0] * clock * speed) % width + width) % width
      const y = ((mote.y * height + look.flow[1] * clock * speed) % height + height) % height
      const stretch = Math.abs(look.flow[1]) > Math.abs(look.flow[0]) ? mote.size * 2.6 : mote.size
      const wide = Math.abs(look.flow[0]) > Math.abs(look.flow[1]) ? mote.size * 3.2 : mote.size
      ctx.fillRect(x, y, wide, stretch)
    }

    // 地平线闸门线
    const gate = view.horizonY
    ctx.strokeStyle = rgba(look.accent, .22)
    ctx.lineWidth = 1
    ctx.beginPath()
    ctx.moveTo(0, gate + .5)
    ctx.lineTo(width, gate + .5)
    ctx.stroke()
    ctx.strokeStyle = rgba(look.accent, .14)
    ctx.beginPath()
    for (let x = 12; x < width; x += 46) {
      ctx.moveTo(x + .5, gate - 4)
      ctx.lineTo(x + .5, gate + 4)
    }
    ctx.stroke()
  }

  // ---- 航道 ----
  function drawTrack(flight, look, clock, boost) {
    const { width, height, shipY } = view
    const anim = !motion.matches
    const nearLeft = project(0, SHIP_DEPTH + 170)
    const nearRight = project(TRACK_WIDTH, SHIP_DEPTH + 170)
    const farLeft = project(0, 0)
    const farRight = project(TRACK_WIDTH, 0)

    const wash = ctx.createLinearGradient(0, farLeft.y, 0, height)
    wash.addColorStop(0, rgba(look.haze, .1))
    wash.addColorStop(.55, 'rgba(4,12,20,.42)')
    wash.addColorStop(1, 'rgba(2,8,14,.82)')
    polygon(ctx, wash, [[farLeft.x, farLeft.y], [farRight.x, farRight.y], [nearRight.x, nearRight.y], [nearLeft.x, nearLeft.y]])

    // 车道分隔
    ctx.strokeStyle = rgba(look.accent, .09)
    ctx.lineWidth = 1
    ctx.beginPath()
    for (let lane = 1; lane < 8; lane++) {
      const x = TRACK_WIDTH * lane / 8
      const a = project(x, 0)
      const b = project(x, SHIP_DEPTH + 170)
      ctx.moveTo(a.x, a.y)
      ctx.lineTo(b.x, b.y)
    }
    ctx.stroke()

    // 深度横档，随航速滚动
    const scroll = (clock * (boost ? 430 : 268)) % 110
    ctx.lineWidth = 1
    for (let i = 0; i < 9; i++) {
      const depth = i * 110 + scroll
      if (depth > SHIP_DEPTH + 170) continue
      const a = project(0, depth)
      const b = project(TRACK_WIDTH, depth)
      ctx.strokeStyle = rgba(look.rail, .05 + .13 * clamp(depth / SHIP_DEPTH, 0, 1))
      ctx.beginPath()
      ctx.moveTo(a.x, a.y)
      ctx.lineTo(b.x, b.y)
      ctx.stroke()
    }

    // 边轨
    ctx.strokeStyle = rgba(look.rail, .55)
    ctx.lineWidth = 1.5
    ctx.beginPath()
    ctx.moveTo(farLeft.x, farLeft.y)
    ctx.lineTo(nearLeft.x, nearLeft.y)
    ctx.moveTo(farRight.x, farRight.y)
    ctx.lineTo(nearRight.x, nearRight.y)
    ctx.stroke()

    // 交汇线（飞船所在深度）
    const lineLeft = project(0, SHIP_DEPTH)
    const lineRight = project(TRACK_WIDTH, SHIP_DEPTH)
    ctx.strokeStyle = rgba(look.accent, .42)
    ctx.setLineDash([3, 7])
    ctx.lineWidth = 1.5
    ctx.beginPath()
    ctx.moveTo(lineLeft.x, shipY)
    ctx.lineTo(lineRight.x, shipY)
    ctx.stroke()
    ctx.setLineDash([])

    // 深度刻度（宽屏才显示，避免小屏拥挤）
    if (width > 560) {
      for (const depth of [180, 360, 540]) {
        const point = project(TRACK_WIDTH, depth)
        label(ctx, String(depth), point.x + 8, point.y + 4, 11, rgba(look.dust, .5), 'left', 600)
      }
    }

    // 航道内尘埃
    ctx.globalAlpha = .34
    for (const mote of motes) {
      const depth = anim ? (mote.depth + clock * mote.speed) % 790 : mote.depth
      const point = project(mote.x, depth)
      ctx.fillStyle = mote.warm ? rgba(look.dust, 1) : rgba(look.accent, 1)
      const length = anim ? 2 + depth * (boost ? .036 : .006) : 2
      ctx.fillRect(point.x, point.y - length, depth > 500 ? 1.6 : 1, length)
    }
    ctx.globalAlpha = 1

    if (boost && anim) {
      ctx.strokeStyle = rgba(look.accent, .3)
      ctx.lineWidth = 1.5
      ctx.beginPath()
      for (let i = 0; i < 14; i++) {
        const leftEdge = i % 2 === 0
        const offset = ((clock * 470 + i * 73) % height) / height
        const x = leftEdge ? width * .05 : width * .95
        ctx.moveTo(x, offset * height)
        ctx.lineTo(x + (leftEdge ? 16 : -16), offset * height - (34 + 28 * offset))
      }
      ctx.stroke()
    }
  }

  function drawRockSprite(x, y, radius, angle, variant) {
    ctx.save()
    ctx.translate(x, y)
    ctx.rotate(angle)
    if (art.rocks.naturalWidth) {
      const extent = radius * 1.24
      ctx.drawImage(art.rocks, variant * 128, 0, 128, 128, -extent, -extent, extent * 2, extent * 2)
    } else {
      polygon(ctx, '#92695d', [[0, -radius], [radius, -radius * .32], [radius * .8, radius * .61], [-radius * .13, radius], [-radius, 0]])
      polygon(ctx, '#5d4038', [[0, -radius * .3], [radius * .45, radius * .1], [0, radius * .5], [-radius * .4, radius * .05]])
    }
    ctx.restore()
  }

  function drawRock(rock, look, clock) {
    const point = project(rock.x, rock.depth)
    const radius = rock.radius * point.scale
    const anim = !motion.matches
    ctx.globalAlpha = clamp(.5 + rock.depth / 260, .5, 1)
    if (anim && rock.depth > 90) {
      const tail = radius * (rock.speed > 300 ? 2.4 : 1.6)
      const wake = ctx.createLinearGradient(point.x, point.y - tail - radius, point.x, point.y)
      wake.addColorStop(0, 'rgba(255,145,80,0)')
      wake.addColorStop(1, rgba(look.dust, .32))
      polygon(ctx, wake, [
        [point.x - radius * .18, point.y - tail - radius],
        [point.x + radius * .7, point.y],
        [point.x - radius * .72, point.y],
      ])
    }
    drawRockSprite(point.x, point.y, radius, rock.angle, rock.variant)
    if (radius > 9) {
      ctx.strokeStyle = rgba(look.dust, .22)
      ctx.lineWidth = Math.max(1, radius * .08)
      ctx.beginPath()
      ctx.arc(point.x, point.y, radius * .93, Math.PI * 1.04, Math.PI * 1.76)
      ctx.stroke()
    }
    // 临近交汇线的危险提示
    if (rock.depth > SHIP_DEPTH - 130) {
      const heat = clamp((rock.depth - (SHIP_DEPTH - 130)) / 130, 0, 1)
      ctx.strokeStyle = `rgba(255,146,91,${.14 + heat * .4})`
      ctx.lineWidth = 1.5
      ctx.beginPath()
      ctx.arc(point.x, point.y, radius + 3 + heat * 3, 0, TAU)
      ctx.stroke()
    }
    ctx.globalAlpha = 1
  }

  function drawRelay(x, y, scale, angle, shields, warning, clock, cover = false) {
    const anim = !motion.matches
    const damaged = relayImpact > 0
    ctx.save()
    ctx.translate(x, y)
    ctx.scale(scale, scale)

    // 平面光环（描边，不使用径向渐变）
    ctx.strokeStyle = damaged ? 'rgba(255,118,79,.5)' : 'rgba(87,223,251,.22)'
    ctx.lineWidth = 10
    ctx.beginPath()
    ctx.ellipse(0, 0, 62, 52, -.25, 0, TAU)
    ctx.stroke()

    ctx.save()
    ctx.rotate(angle)
    if (art.relay.naturalWidth) {
      ctx.drawImage(art.relay, -72, -75, 136, 136)
    } else {
      for (let arm = 0; arm < 3; arm++) {
        ctx.rotate(TAU / 3)
        ctx.fillStyle = '#6d9a9f'
        ctx.fillRect(-8, 0, 16, 46)
        ctx.fillRect(-17, 27, 34, 14)
      }
      ctx.fillStyle = '#263742'
      ctx.beginPath()
      ctx.arc(0, 0, 18, 0, TAU)
      ctx.fill()
      ctx.fillStyle = CYAN
      ctx.beginPath()
      ctx.arc(0, 0, 7, 0, TAU)
      ctx.fill()
    }
    ctx.restore()

    const stroke = damaged ? FLARE : warning ? AMBER : BLUE
    for (let index = 0; index < RELAY_MAX; index++) {
      ctx.strokeStyle = index < shields ? stroke : 'rgba(255,152,101,.28)'
      ctx.lineWidth = cover ? 1 : 2.4
      ctx.beginPath()
      ctx.ellipse(0, 0, 59, 49, -.25, index * TAU / RELAY_MAX + .12, (index + 1) * TAU / RELAY_MAX - .12)
      ctx.stroke()
    }

    if (warning && !cover) {
      const pulse = anim ? .5 + .5 * Math.sin(clock * 6) : .6
      ctx.strokeStyle = `rgba(255,146,91,${.2 + pulse * .45})`
      ctx.lineWidth = 1.6
      ctx.setLineDash([6, 8])
      ctx.beginPath()
      ctx.ellipse(0, 0, 74 + pulse * 5, 63 + pulse * 4, -.25, 0, TAU)
      ctx.stroke()
      ctx.setLineDash([])
    }
    ctx.restore()

    if (!cover) {
      const size = clamp(11 * scale + 5, 11, 13)
      label(ctx, '中继站', x, y + 62 * scale + size, size, damaged ? FLARE : warning ? AMBER : '#cfe6f5')
    }
  }

  function drawCometBody(comet, relay, clock) {
    const point = project(comet.x, comet.depth)
    const radius = Math.max(6, comet.radius * point.scale)
    const angle = Math.atan2(relay.y - point.y, relay.x - point.x)
    const anim = !motion.matches

    ctx.save()
    ctx.translate(point.x, point.y)
    ctx.rotate(angle - Math.PI / 2)
    const stream = radius * (anim ? 3.2 + .32 * Math.sin(clock * 16 + comet.variant) : 2.8)
    const trail = ctx.createLinearGradient(0, -stream, 0, radius)
    trail.addColorStop(0, 'rgba(233,54,40,0)')
    trail.addColorStop(.42, 'rgba(248,85,66,.44)')
    trail.addColorStop(.76, 'rgba(255,124,75,.9)')
    trail.addColorStop(1, 'rgba(255,226,161,.96)')
    ctx.beginPath()
    ctx.moveTo(-radius * .72, radius * .35)
    ctx.bezierCurveTo(-radius * 1.04, -radius * .75, -radius * .14, -stream * .42, -radius * .25, -stream)
    ctx.bezierCurveTo(radius * .03, -stream * .67, radius * .88, -radius * .92, radius * .79, radius * .19)
    ctx.closePath()
    ctx.fillStyle = trail
    ctx.fill()
    ctx.restore()

    drawRockSprite(point.x, point.y, radius, clock * .36 + comet.variant, comet.variant)

    ctx.strokeStyle = 'rgba(255,120,74,.75)'
    ctx.lineWidth = Math.max(1.4, radius * .16)
    ctx.beginPath()
    ctx.arc(point.x, point.y, radius * .92, .16, Math.PI - .16)
    ctx.stroke()
    ctx.strokeStyle = 'rgba(255,196,139,.5)'
    ctx.lineWidth = Math.max(1, radius * .07)
    ctx.beginPath()
    ctx.arc(point.x, point.y, radius * 1.22, 0, TAU)
    ctx.stroke()
  }

  function drawCometLock(comet, isTarget, flight, relay, clock) {
    const point = project(comet.x, comet.depth)
    const radius = Math.max(6, comet.radius * point.scale)
    const bracket = radius + 6
    const anim = !motion.matches
    const span = Math.max(.001, comet.deadline - comet.start)
    const remain = clamp((comet.deadline - flight.time) / span, 0, 1)
    const urgent = remain < .34

    // 通往中继站的威胁航线
    ctx.strokeStyle = isTarget ? 'rgba(201,255,243,.4)' : 'rgba(255,172,98,.45)'
    ctx.lineWidth = 1.5
    ctx.setLineDash([3, 6])
    ctx.lineDashOffset = anim ? -clock * 26 : 0
    ctx.beginPath()
    ctx.moveTo(point.x, point.y)
    ctx.lineTo(relay.x, relay.y)
    ctx.stroke()
    ctx.setLineDash([])
    ctx.lineDashOffset = 0

    // 未锁定：给出转向引导
    if (!isTarget) {
      const guide = project(comet.x, SHIP_DEPTH)
      ctx.strokeStyle = 'rgba(255,146,91,.24)'
      ctx.setLineDash([2, 8])
      ctx.lineWidth = 1
      ctx.beginPath()
      ctx.moveTo(point.x, point.y + bracket)
      ctx.lineTo(guide.x, view.shipY - 8)
      ctx.stroke()
      ctx.setLineDash([])
      polygon(ctx, 'rgba(255,146,91,.6)', [
        [guide.x, view.shipY - 4], [guide.x - 5, view.shipY - 13], [guide.x + 5, view.shipY - 13],
      ])
    }

    const color = isTarget ? '#c9fff3' : urgent ? '#ff7a52' : FLARE
    ctx.strokeStyle = color
    ctx.lineWidth = 2
    ctx.beginPath()
    for (const side of [-1, 1]) {
      ctx.moveTo(point.x + side * (bracket - 7), point.y - bracket)
      ctx.lineTo(point.x + side * bracket, point.y - bracket)
      ctx.lineTo(point.x + side * bracket, point.y - bracket + 7)
      ctx.moveTo(point.x + side * bracket, point.y + bracket - 7)
      ctx.lineTo(point.x + side * bracket, point.y + bracket)
      ctx.lineTo(point.x + side * (bracket - 7), point.y + bracket)
    }
    ctx.stroke()

    // 装甲格
    ctx.fillStyle = isTarget ? CYAN : AMBER
    for (let pip = 0; pip < comet.armor; pip++) {
      ctx.fillRect(point.x - comet.armor * 4.5 + pip * 9 + 1, point.y - bracket - 8, 7, 3)
    }

    // 倒计时条
    const barWidth = bracket * 2
    ctx.fillStyle = 'rgba(6,18,26,.8)'
    ctx.fillRect(point.x - bracket, point.y + bracket + 4, barWidth, 3.5)
    ctx.fillStyle = urgent ? '#ff7a52' : AMBER
    ctx.fillRect(point.x - bracket, point.y + bracket + 4, barWidth * remain, 3.5)

    if (isTarget) {
      const spin = anim ? clock * 1.6 : 0
      ctx.strokeStyle = 'rgba(162,245,225,.85)'
      ctx.lineWidth = 1.6
      for (let i = 0; i < 4; i++) {
        const a = spin + i * TAU / 4
        ctx.beginPath()
        ctx.arc(point.x, point.y, bracket + 7, a, a + .42)
        ctx.stroke()
      }
      const ship = project(flight.player.x, SHIP_DEPTH)
      ctx.strokeStyle = 'rgba(162,245,225,.55)'
      ctx.lineWidth = 1.4
      ctx.setLineDash([7, 6])
      ctx.lineDashOffset = anim ? -clock * 60 : 0
      ctx.beginPath()
      ctx.moveTo(ship.x, ship.y - 30 * ship.scale)
      ctx.lineTo(point.x, point.y + bracket)
      ctx.stroke()
      ctx.setLineDash([])
      ctx.lineDashOffset = 0
      const size = clamp(11 * point.scale + 5, 11, 13)
      label(ctx, `锁定 ${(remain * span).toFixed(1)}s`, point.x, point.y - bracket - 14, size, '#c9fff3')
    }
  }

  function drawBeacon(beacon, flight, clock) {
    const point = project(beacon.x, beacon.depth)
    const w = beacon.radius * point.scale
    const h = Math.max(9, w * .31)
    const anim = !motion.matches
    const near = clamp(beacon.depth / SHIP_DEPTH, 0, 1)
    const aligned = Math.abs(flight.player.x - beacon.x) <= BEACON_RADIUS
    const passed = beacon.depth > SHIP_DEPTH
    const alpha = passed ? clamp(1 - (beacon.depth - SHIP_DEPTH) / 90, 0, 1) : 1
    const tint = aligned ? CYAN : '#7fd6e8'

    ctx.save()
    ctx.globalAlpha = alpha
    ctx.translate(point.x, point.y)

    // 光柱（线性渐变平面）
    const column = ctx.createLinearGradient(0, -h - 74 * point.scale, 0, h)
    column.addColorStop(0, 'rgba(101,217,202,0)')
    column.addColorStop(1, aligned ? 'rgba(162,245,225,.3)' : 'rgba(101,217,202,.16)')
    polygon(ctx, column, [[-w * .5, -h - 74 * point.scale], [w * .5, -h - 74 * point.scale], [w * .82, h], [-w * .82, h]])

    ctx.strokeStyle = 'rgba(101,217,202,.22)'
    ctx.lineWidth = Math.max(4, 7 * point.scale)
    ctx.beginPath()
    ctx.ellipse(0, 0, w, h, 0, 0, TAU)
    ctx.stroke()

    ctx.strokeStyle = tint
    ctx.lineWidth = Math.max(1.6, 2.2 * point.scale)
    ctx.beginPath()
    ctx.ellipse(0, 0, w, h, 0, 0, TAU)
    ctx.stroke()

    const pulse = anim ? (clock * .6) % 1 : .5
    ctx.strokeStyle = `rgba(162,245,225,${.45 * (1 - pulse)})`
    ctx.lineWidth = Math.max(1, 1.6 * point.scale)
    ctx.beginPath()
    ctx.ellipse(0, 0, w * (.6 + pulse * .45), h * (.6 + pulse * .45), 0, 0, TAU)
    ctx.stroke()

    // 门柱
    ctx.fillStyle = tint
    for (const side of [-1, 1]) {
      ctx.fillRect(side * w - 2 * point.scale, -h - 16 * point.scale, 4 * point.scale, 18 * point.scale)
    }

    const size = clamp(13 * point.scale + 3, 11, 15)
    const boxWidth = size * 3.4
    ctx.fillStyle = 'rgba(8,32,38,.92)'
    ctx.strokeStyle = tint
    ctx.lineWidth = 1.2
    ctx.fillRect(-boxWidth / 2, -h - 30 - size * .2, boxWidth, size + 9)
    ctx.strokeRect(-boxWidth / 2, -h - 30 - size * .2, boxWidth, size + 9)
    label(ctx, aligned ? '信标 就绪' : '信标', 0, -h - 30 + size * .78, size, aligned ? PALE : '#bfe9e4')
    ctx.restore()

    // 交汇线上的对准区
    if (!passed) {
      const gate = project(beacon.x, SHIP_DEPTH)
      const half = BEACON_RADIUS * gate.scale
      ctx.globalAlpha = alpha * (.35 + near * .45)
      ctx.strokeStyle = aligned ? CYAN : '#6fd8cf'
      ctx.lineWidth = aligned ? 2 : 1.2
      ctx.setLineDash(aligned ? [] : [4, 5])
      ctx.beginPath()
      ctx.moveTo(gate.x - half, view.shipY + 12)
      ctx.lineTo(gate.x - half, view.shipY + 4)
      ctx.lineTo(gate.x + half, view.shipY + 4)
      ctx.lineTo(gate.x + half, view.shipY + 12)
      ctx.stroke()
      ctx.setLineDash([])
      ctx.globalAlpha = 1
    }
  }

  function drawHangar(clock) {
    const { width, height, portrait } = view
    const short = Math.min(width, height)
    const anim = !motion.matches
    const drift = anim ? Math.sin(clock * 1.2) : 0
    const look = LOOKS[0]

    const stationX = width * (portrait ? .38 : .68)
    const stationY = height * (portrait ? .208 : .27)
    drawRelay(stationX, stationY, Math.min(width * .0033, height * .0032, 2.6), -.24 + drift * .025, RELAY_MAX, false, clock, true)

    for (const [x, y, radius, angle, variant] of [
      [.94, .17, .09, 1.4, 2], [.59, .17, .046, .2, 1], [.9, .74, .065, 1.3, 1],
      [.52, .47, .045, -.45, 0], [.97, .48, .036, .6, 0], [.47, .87, .08, .3, 2], [.1, .22, .058, -.8, 0],
    ]) {
      drawRockSprite(width * x, height * (y + drift * .005), short * radius, angle + drift * .04, variant)
    }

    const x = width * (portrait ? .6 : .745)
    const y = height * (portrait ? .4 : .58) + drift * 4
    const scale = Math.min(width * (portrait ? .0053 : .0042), height * .0044, 4.9)
    ctx.strokeStyle = rgba(look.accent, .26)
    ctx.lineWidth = 1
    ctx.beginPath()
    ctx.ellipse(x, y + 43 * scale, scale * 63, scale * 13, -.33, .12, Math.PI * 1.43)
    ctx.stroke()
    ctx.strokeStyle = rgba(look.accent, .12)
    ctx.beginPath()
    ctx.ellipse(x, y + 43 * scale, scale * 84, scale * 18, -.33, .2, Math.PI * 1.3)
    ctx.stroke()
    drawShip(ctx, art.ship, x, y, scale, .28 + drift * .02, .68)
  }

  // ---- 事件反馈 ----
  function event(name, worldX, points, detail) {
    const point = project(worldX, detail?.depth ?? SHIP_DEPTH)
    const anim = !motion.matches
    const color = name === 'relayHit' || name === 'hit' ? FLARE
      : name === 'break' || name === 'intercept' ? AMBER
        : name === 'miss' ? '#9db4bd' : CYAN
    const burst = { hit: 30, break: 26, beacon: 24, boost: 14, graze: 9, pulse: 8, intercept: 34, relayHit: 26, miss: 6 }[name] || 0

    if (detail?.fromX !== undefined) {
      const ship = project(detail.fromX, SHIP_DEPTH)
      beams.push({ x: point.x, y: point.y, fromX: ship.x, fromY: ship.y - 26 * ship.scale, life: .18, duration: .18 })
      if (beams.length > 8) beams.splice(0, beams.length - 8)
    }
    if (name === 'relayHit') { relayImpact = .45; impact = Math.max(impact, .16); hitFlash = Math.max(hitFlash, .55) }
    if (name === 'hit') { impact = Math.max(impact, .26); hitFlash = Math.max(hitFlash, .8) }
    if (name === 'intercept') { impact = Math.max(impact, .12); healFlash = Math.max(healFlash, .3) }
    if (name === 'beacon') healFlash = Math.max(healFlash, .75)
    if (name === 'boost') boostFlash = .35

    if (name === 'intercept' || name === 'relayHit' || name === 'break' || name === 'beacon' || name === 'hit' || name === 'pulse' || name === 'miss') {
      rings.push({
        x: point.x, y: point.y, radius: (detail?.radius ?? (name === 'pulse' ? 16 : 32)) * point.scale,
        color, life: name === 'pulse' ? .22 : .42, duration: name === 'pulse' ? .22 : .42,
        flat: name === 'beacon',
      })
      if (rings.length > 14) rings.splice(0, rings.length - 14)
    }

    if (burst && anim) {
      for (let i = 0; i < burst; i++) {
        const angle = i / burst * TAU + Math.random() * .5
        const velocity = 70 + Math.random() * 165
        const life = .22 + Math.random() * .42
        particles.push({
          x: point.x, y: point.y, vx: Math.cos(angle) * velocity, vy: Math.sin(angle) * velocity,
          life, duration: life, color, size: 1.25 + Math.random() * 2,
        })
      }
      if (particles.length > 180) particles.splice(0, particles.length - 180)
    }

    if (points) {
      labels.push({
        x: clamp(point.x, 44, view.width - 44),
        y: Math.max(view.hudBottom + 18, point.y - 34),
        life: .85, duration: .85, color, text: '+' + points, size: 15,
      })
      if (labels.length > 10) labels.splice(0, labels.length - 10)
    } else if (name === 'miss') {
      labels.push({
        x: clamp(point.x, 44, view.width - 44),
        y: Math.max(view.hudBottom + 18, point.y - 30),
        life: .8, duration: .8, color: '#9db4bd', text: '错过', size: 13,
      })
      if (labels.length > 10) labels.splice(0, labels.length - 10)
    }

    if (name === 'sector') {
      const index = clamp(Math.round(worldX) >= 0 ? currentSector : 0, 0, SECTORS.length - 1)
      banner = { text: SECTORS[index].name, sub: `航段 ${index + 1} / ${SECTORS.length}`, life: 2.1, duration: 2.1 }
    }
  }

  let currentSector = 0

  function reset() {
    particles.length = 0
    labels.length = 0
    beams.length = 0
    rings.length = 0
    banner = null
    impact = 0
    relayImpact = 0
    hitFlash = 0
    healFlash = 0
    boostFlash = 0
    currentSector = 0
  }

  function draw(flight, phase, time, dt, target) {
    const menu = phase === 'menu'
    const anim = !motion.matches
    const step = clamp(dt, 0, .05)
    const clock = menu ? time : flight.time
    currentSector = clamp(flight.sector, 0, SECTORS.length - 1)
    const look = menu ? LOOKS[0] : lookOf(flight)
    const shift = menu ? 0 : (flight.player.x - HALF_TRACK) / HALF_TRACK

    background(menu, look, clock, shift)
    if (menu) {
      drawHangar(time)
      return
    }

    impact = Math.max(0, impact - step)
    relayImpact = Math.max(0, relayImpact - step)
    hitFlash = Math.max(0, hitFlash - step * 2.1)
    healFlash = Math.max(0, healFlash - step * 1.6)
    boostFlash = Math.max(0, boostFlash - step * 2.4)
    if (banner) banner.life -= step

    const boost = flight.boost > 0
    const ship = project(flight.player.x, SHIP_DEPTH)
    const relay = project(RELAY_X, RELAY_DEPTH)
    const shake = anim && phase !== 'paused' ? Math.sin(time * 92) * impact * 22 : 0
    const shakeY = anim && phase !== 'paused' ? Math.cos(time * 71) * impact * 9 : 0

    ctx.save()
    ctx.translate(shake, shakeY)

    drawTrack(flight, look, clock, boost)

    // 护航牵引索：连接飞船与中继站，强化纵深关系
    ctx.strokeStyle = flight.relayShield <= 1 ? 'rgba(255,146,91,.3)' : 'rgba(143,199,255,.2)'
    ctx.lineWidth = 1
    ctx.setLineDash([2, 9])
    ctx.lineDashOffset = anim ? -clock * 34 : 0
    ctx.beginPath()
    ctx.moveTo(ship.x, ship.y - 26 * ship.scale)
    ctx.lineTo(relay.x, relay.y + 24 * relay.scale)
    ctx.stroke()
    ctx.setLineDash([])
    ctx.lineDashOffset = 0

    drawRelay(relay.x, relay.y, relay.scale, anim ? -.18 + Math.sin(clock * .3) * .16 : -.18,
      flight.relayShield, flight.threats.length > 0, clock)

    if (flight.beacon) drawBeacon(flight.beacon, flight, clock)

    for (const comet of flight.threats) drawCometBody(comet, relay, clock)

    order.length = 0
    for (const rock of flight.rocks) order.push(rock)
    order.sort((a, b) => a.depth - b.depth)
    for (const rock of order) drawRock(rock, look, clock)

    for (const comet of flight.threats) drawCometLock(comet, comet === target, flight, relay, clock)

    // 锁定窗提示
    if (flight.threats.length > 0) {
      const half = LOCK_RANGE * ship.scale
      ctx.strokeStyle = target ? 'rgba(162,245,225,.5)' : 'rgba(162,245,225,.2)'
      ctx.lineWidth = 1.2
      ctx.beginPath()
      ctx.moveTo(ship.x - half, ship.y + 22)
      ctx.lineTo(ship.x - half, ship.y + 28)
      ctx.moveTo(ship.x + half, ship.y + 22)
      ctx.lineTo(ship.x + half, ship.y + 28)
      ctx.moveTo(ship.x - half, ship.y + 25)
      ctx.lineTo(ship.x + half, ship.y + 25)
      ctx.stroke()
    }

    // 脉冲束
    for (const beam of beams) {
      beam.life -= step
      const fade = clamp(beam.life / beam.duration, 0, 1)
      ctx.globalAlpha = fade
      ctx.lineCap = 'round'
      ctx.strokeStyle = 'rgba(24,201,221,.5)'
      ctx.lineWidth = 9 * fade + 2
      ctx.beginPath()
      ctx.moveTo(beam.fromX, beam.fromY)
      ctx.lineTo(beam.x, beam.y)
      ctx.stroke()
      ctx.strokeStyle = '#dcffff'
      ctx.lineWidth = 2
      ctx.stroke()
      ctx.lineCap = 'butt'
      ctx.strokeStyle = 'rgba(183,255,250,.85)'
      ctx.lineWidth = 1.6
      const hit = 10 + (1 - fade) * 12
      ctx.beginPath()
      ctx.moveTo(beam.x - hit, beam.y)
      ctx.lineTo(beam.x + hit, beam.y)
      ctx.moveTo(beam.x, beam.y - hit)
      ctx.lineTo(beam.x, beam.y + hit)
      ctx.stroke()
      ctx.globalAlpha = 1
    }

    // 飞船
    if (flight.shield > 0) {
      const angle = clamp(flight.player.velocity / 2600, -.3, .3) - .13
      const scale = ship.scale * .92
      if (boost && anim) {
        for (let i = 1; i <= 2; i++) {
          ctx.globalAlpha = .18 / i
          drawShip(ctx, art.ship, ship.x, ship.y + i * 16 * scale, scale, angle, .4)
        }
        ctx.globalAlpha = 1
      }
      const flicker = !anim || phase !== 'playing' || flight.immunity === 0 || Math.floor(flight.time * 14) % 2 === 0
      ctx.globalAlpha = flicker ? 1 : .45
      drawShip(ctx, art.ship, ship.x, ship.y, scale, angle, boost ? 1.5 : .24)
      ctx.globalAlpha = 1
      if (boost || flight.immunity > 0) {
        ctx.strokeStyle = boost ? CYAN : AMBER
        ctx.lineWidth = boost ? 2 : 1.2
        ctx.beginPath()
        ctx.ellipse(ship.x, ship.y, scale * 38, scale * 44, angle, 0, TAU)
        ctx.stroke()
        if (boost) {
          ctx.strokeStyle = 'rgba(162,245,225,.28)'
          ctx.lineWidth = 1
          ctx.beginPath()
          ctx.ellipse(ship.x, ship.y, scale * 48, scale * 55, angle, 0, TAU)
          ctx.stroke()
        }
      }
      if (flight.shield <= 1) {
        const warn = anim ? .35 + .3 * Math.sin(clock * 7) : .45
        ctx.strokeStyle = `rgba(255,122,82,${warn})`
        ctx.lineWidth = 1.4
        ctx.setLineDash([5, 6])
        ctx.beginPath()
        ctx.ellipse(ship.x, ship.y, scale * 34, scale * 40, angle, 0, TAU)
        ctx.stroke()
        ctx.setLineDash([])
      }
    }

    // 冲击环
    for (const ring of rings) {
      ring.life -= step
      const progress = 1 - clamp(ring.life / ring.duration, 0, 1)
      ctx.globalAlpha = (1 - progress) * .85
      ctx.strokeStyle = ring.color
      ctx.lineWidth = 2.6 - progress * 1.6
      const grow = anim ? .7 + progress * 2.8 : 1.1
      ctx.beginPath()
      if (ring.flat) ctx.ellipse(ring.x, ring.y, ring.radius * grow, ring.radius * grow * .34, 0, 0, TAU)
      else ctx.arc(ring.x, ring.y, ring.radius * grow, 0, TAU)
      ctx.stroke()
      ctx.globalAlpha = 1
    }

    // 粒子
    for (const p of particles) {
      p.life -= step
      p.x += p.vx * step
      p.y += p.vy * step
      p.vx *= 1 - 2.1 * step
      p.vy *= 1 - 2.1 * step
      ctx.globalAlpha = clamp(p.life / p.duration, 0, 1)
      ctx.fillStyle = p.color
      ctx.fillRect(p.x, p.y, p.size, p.size * 1.7)
    }
    ctx.globalAlpha = 1

    // 飘字
    for (const item of labels) {
      item.life -= step
      if (anim) item.y = Math.max(view.hudBottom + 18, item.y - 26 * step)
      ctx.globalAlpha = clamp(item.life * 3, 0, 1)
      label(ctx, item.text, item.x, item.y, item.size, item.color)
    }
    ctx.globalAlpha = 1
    ctx.restore()

    // 屏幕级反馈（不随抖动位移）
    const { width, height } = view
    if (hitFlash > 0) {
      ctx.fillStyle = `rgba(255,86,54,${hitFlash * .2})`
      ctx.fillRect(0, 0, width, height)
      ctx.strokeStyle = `rgba(255,122,82,${hitFlash * .8})`
      ctx.lineWidth = 6
      ctx.strokeRect(3, 3, width - 6, height - 6)
    }
    if (healFlash > 0) {
      ctx.fillStyle = `rgba(120,240,214,${healFlash * .1})`
      ctx.fillRect(0, 0, width, height)
      ctx.strokeStyle = `rgba(162,245,225,${healFlash * .6})`
      ctx.lineWidth = 4
      ctx.strokeRect(2, 2, width - 4, height - 4)
    }
    if (boostFlash > 0) {
      ctx.strokeStyle = `rgba(162,245,225,${boostFlash * .7})`
      ctx.lineWidth = 3
      ctx.strokeRect(2, 2, width - 4, height - 4)
    }
    if (phase === 'playing' && flight.relayShield <= 1) {
      const warn = anim ? .2 + .16 * Math.sin(clock * 5) : .28
      ctx.fillStyle = `rgba(255,146,91,${warn})`
      ctx.fillRect(0, 0, width, 3)
    }

    if (banner && banner.life > 0) {
      const fade = clamp(banner.life / banner.duration, 0, 1)
      const appear = clamp((banner.duration - banner.life) * 4, 0, 1)
      ctx.globalAlpha = Math.min(fade * 1.6, appear)
      const y = Math.max(view.hudBottom + 40, view.horizonY - 14)
      const size = clamp(width * .032, 17, 26)
      label(ctx, banner.text, width / 2, y, size, PALE)
      label(ctx, banner.sub, width / 2, y + size * .95, clamp(size * .5, 11, 13), rgba(look.accent, .95), 'center', 600)
      ctx.strokeStyle = rgba(look.accent, .5)
      ctx.lineWidth = 1.5
      const half = Math.min(width * .22, 150)
      ctx.beginPath()
      ctx.moveTo(width / 2 - half, y + size * 1.4)
      ctx.lineTo(width / 2 + half, y + size * 1.4)
      ctx.stroke()
      ctx.globalAlpha = 1
    } else if (banner) {
      banner = null
    }

    for (const items of [particles, labels, beams, rings]) {
      for (let index = items.length - 1; index >= 0; index--) {
        if (items[index].life <= 0) items.splice(index, 1)
      }
    }
  }

  return { view, resize, draw, project, event, reset }
}