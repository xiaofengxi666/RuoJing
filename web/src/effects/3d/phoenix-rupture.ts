import * as THREE from 'three'
import { clamp, outCubic, ramp, random } from '../../effects-2d.ts'
import { Glows, HIT, Streaks, TAU, VARYINGS, ground, shader, tint, type Effect3DModule, type V3 } from '../../effects-3d.ts'
import { progress, shockwave } from './small-magic/materials.ts'

const duration = 2.2, clash = .4, eruption = .8

function plumage() {
  const positions: number[] = [], coords: number[] = [], indices: number[] = []
  function plume(bend: V3, curl: V3, tip: V3, width: number) {
    const spine = new THREE.CubicBezierCurve3(new THREE.Vector3(), new THREE.Vector3(...bend),
      new THREE.Vector3(...curl), new THREE.Vector3(...tip))
    for (let step = 0; step <= 32; step++) {
      const along = step / 32, point = spine.getPoint(along), tangent = spine.getTangent(along)
      const breadth = width * Math.sin(Math.PI * along) ** .78 * (1.2 - .53 * along)
      const start = positions.length / 3
      for (const side of [-1, 1]) {
        positions.push(point.x - side * tangent.y * breadth, point.y + side * tangent.x * breadth, point.z)
        coords.push(along, side)
      }
      if (step) indices.push(start - 2, start, start - 1, start - 1, start, start + 1)
    }
  }
  const tips = [[2.39, 2.21], [2.8, 1.76], [3.31, 1.5], [3.23, .82], [3.36, .33], [2.88, -.12], [2.63, -.66], [1.95, -.8], [1.54, -1.02]]
  tips.forEach(([span, rise], index) => {
    plume([.86, 1.37 - index * .14, -.25], [span * .77, rise * .82 - .95, -.42],
      [span, rise, -.57 + index * .11], .29 - index * .014)
  })
  for (let index = 0; index < 6; index++) {
    plume([.59, 1.05 - index * .1, .3], [1.44 - index * .13, .39 - index * .29, .3],
      [1.97 - index * .19, 1.12 - index * .4, .12], .17)
  }
  plume([.96, 1.65, .06], [1.65, .86, -.24], [2.2, 2.34, -.65], .074)
  plume([.72, -.35, .38], [.22, -1.09, .48], [1.55, -1.42, .43], .15)
  plume([.04, -.8, .55], [.94, -1.07, .53], [.53, -1.62, .45], .12)
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3))
  geometry.setAttribute('uv', new THREE.Float32BufferAttribute(coords, 2))
  geometry.setIndex(indices)
  return geometry
}

const unfold = VARYINGS + `
  uniform float uTime, uOpen, uAsh;
  void main() {
    vUv = uv; vPos = position;
    float span = position.x / 3.4;
    float fold = (1. - uOpen) * span;
    float beat = sin(9.5 * uTime - 2.25 * span + .23 * position.y + 1.46);
    vec3 pos = position;
    pos.x *= 1. - .68 * fold - .1 * uAsh;
    pos.y += 1.3 * fold + span * (.59 * beat - .16) + uAsh * (.18 + .46 * uv.x);
    pos.z += span * (-.68 * beat + 1.5 * fold);
    vec4 mv = modelViewMatrix * vec4(pos, 1.);
    vView = -mv.xyz;
    gl_Position = projectionMatrix * mv;
  }`

const flame = `
  uniform vec3 uRed, uFlame, uGold, uLight;
  uniform float uTime, uAsh;
  void main() {
    float along = vUv.x, side = vUv.y;
    float noise = noise3(vec3(along * 5. - 4. * uTime, side * 2., vPos.y * 1.8));
    float vein = side - .26 + .22 * sin(along * 5. - 1.7) + .24 * (noise - .5);
    float heat = .46 - .49 * along + .37 * side + .37 * noise;
    float fire = .92 - abs(vein) * 1.35 - .19 * along;
    float ridge = 1. - smoothstep(.02, .12, abs(vein));
    float edge = smoothstep(.71, .94, side);
    float barbs = sin(along * 71. + 3. * noise - 7. * abs(vein) - 11. * uTime);
    float stroke = smoothstep(.85, 1., barbs) * smoothstep(.3, .85, abs(vein));
    vec3 color = mix(uRed, uFlame, smoothstep(.08, .54, heat));
    color = mix(color, uGold, smoothstep(.46, .87, max(heat, fire)));
    color = mix(color, uLight, clamp(ridge * .93 + edge * .73 + .34 - .46 * along + .26 * stroke, 0., 1.));
    float burn = noise * .38 + along * .55 + .09 * (1. - abs(side)) - uAsh * 1.13;
    color = mix(uLight, color, smoothstep(.025, .13, burn));
    float gaps = (1. - smoothstep(-.98, -.34, side)) * (.21 * stroke + .38 * noise);
    float alpha = smoothstep(-.06, .07, burn) * (1. - smoothstep(.87, 1., abs(side) + gaps));
    gl_FragColor = vec4(color, alpha);
  }`

function crest() {
  const bird = new THREE.Shape()
  bird.moveTo(0, -1.43)
  bird.bezierCurveTo(.05, -.77, .48, -.34, .16, .18)
  bird.bezierCurveTo(-.04, .52, -.12, .95, .34, .91)
  bird.quadraticCurveTo(.53, .96, .64, .82)
  bird.quadraticCurveTo(.65, 1.07, .41, 1.12)
  bird.bezierCurveTo(.18, 1.49, -.23, 1.13, -.61, 1.74)
  bird.quadraticCurveTo(-.55, 1.41, -.29, 1.26)
  bird.quadraticCurveTo(-.68, 1.36, -.87, 1.6)
  bird.quadraticCurveTo(-.77, 1.21, -.37, 1.13)
  bird.quadraticCurveTo(-.59, 1.15, -.83, 1.04)
  bird.quadraticCurveTo(-.55, 1.03, -.39, .97)
  bird.bezierCurveTo(-.57, .6, -.32, .36, -.44, -.13)
  bird.lineTo(-.28, .03)
  bird.bezierCurveTo(-.39, -.41, -.07, -.58, 0, -1.43)
  return new THREE.ShapeGeometry(bird)
}

const crown = `
  uniform vec3 uInk, uFlame, uGold, uLight;
  uniform float uAsh;
  void main() {
    vec2 pos = vPos.xy;
    float spine = abs(pos.x + .26 * sin(pos.y * 3.2) + .09);
    float heat = .71 - spine * 2.4 + .23 * pos.y;
    heat -= .51 * smoothstep(.08, .13, spine) * (1. - smoothstep(.14, .19, spine)) * (1. - smoothstep(.23, .81, abs(pos.y)));
    vec3 color = mix(uFlame, uGold, smoothstep(-.28, .53, heat));
    color = mix(color, uLight, smoothstep(.4, .77, heat));
    vec2 eye = pos - vec2(.235, 1.115);
    float mark = abs(eye.x * .33) + abs(eye.y + eye.x * .25);
    color = mix(uInk, color, smoothstep(.032, .049, mark));
    float ash = noise3(vPos * 5.) * .5 + .15 * pos.y + .27 - uAsh;
    gl_FragColor = vec4(mix(uLight, color, smoothstep(.03, .19, ash)), smoothstep(0., .09, ash));
  }`

const corona = `
  uniform vec3 uFlame, uGold, uLight;
  uniform float uTurn, uAlpha;
  void main() {
    vec2 pos = vUv * 2. - 1.;
    float radius = length(pos), angle = atan(pos.y, pos.x + .00001) + uTurn;
    float edge = abs(radius - .69);
    float rays = abs(fract(angle * 12. / TAU + .5) - .5);
    float spikes = 1. - smoothstep(.085, .115, rays + abs(radius - .78) * .53);
    float ticks = smoothstep(.25, .35, abs(sin(angle * 30.))) * (1. - smoothstep(.014, .024, abs(radius - .77)));
    float lines = 1. - smoothstep(.002, .015, edge) + .7 * (1. - smoothstep(.003, .012, abs(radius - .62)));
    float shine = min(1., spikes + ticks * .65 + lines);
    float glow = exp(-edge * 11.) * .56 + .28 * (1. - smoothstep(.25, .73, radius));
    vec3 color = mix(uFlame, mix(uGold, uLight, spikes), shine);
    gl_FragColor = vec4(color, min(1., glow + shine) * uAlpha);
  }`

const spiral = VARYINGS + `
  uniform float uRadius, uTurn, uWidth, uTail;
  void main() {
    float along = uv.x, across = 2. * uv.y - 1.;
    float angle = uTurn - 3.65 * (1. - along);
    float width = sin(along * 3.1415926) * uWidth * (.46 + along);
    float radius = uRadius + (1. - along) * uTail + width * across;
    vec3 pos = vec3(cos(angle) * radius, sin(angle) * radius, .36 * (1. - along));
    vUv = vec2(1. - along, across); vPos = pos;
    vec4 mv = modelViewMatrix * vec4(pos, 1.);
    vView = -mv.xyz;
    gl_Position = projectionMatrix * mv;
  }`

const firefront = `
  uniform vec3 uRed, uFlame, uGold, uLight;
  uniform float uTime, uAlpha;
  void main() {
    float height = vUv.y;
    vec3 flow = vec3(vPos.xz * 9., height * 2.7 - 8. * uTime);
    float billow = noise3(flow);
    float grain = noise3(2.6 * flow + 1.9 * billow);
    float fuel = .64 * billow + .36 * grain - .97 * height;
    float heat = smoothstep(.02, .67, fuel);
    float edge = 1. - smoothstep(.0, .15, height);
    vec3 color = mix(mix(uRed, uFlame, heat), uGold, heat * heat);
    color = mix(color, uLight, edge * .84);
    float alpha = (.74 * smoothstep(.02, .18, fuel) + .26 * edge) * (1. - height);
    gl_FragColor = vec4(color, alpha * uAlpha);
  }`

const phoenixRupture: Effect3DModule = {
  meta: { size: [384, 320], origin: [192, 236], unit: 43, duration, loop: false, fps: 30,
    palette: ['#300c2b', '#9a1042', '#ee2241', '#ff571d', '#ff982b', '#ffe469', '#fffde6'],
    hits: [{ at: clash, power: .47 }, { at: eruption, power: 1.38, crit: true }] },
  build({ palette, seed }) {
    const root = new THREE.Group(), phoenix = new THREE.Group(), colors = ramp(palette), rng = random(seed)
    const fire = { uRed: tint(colors[2]), uFlame: tint(colors[3]), uGold: tint(colors[5]), uLight: tint(colors[6]) }
    const feathers = plumage(), silk = shader(flame, { ...fire, uTime: 0, uOpen: 0, uAsh: 0 },
      { blend: 'alpha', side: THREE.DoubleSide, vertex: unfold })
    silk.forceSinglePass = true
    const head = new THREE.Mesh(crest(), shader(crown, { ...fire, uInk: tint(colors[0]), uAsh: 0 },
      { blend: 'alpha', side: THREE.DoubleSide }))
    head.position.z = .27; head.renderOrder = 2
    phoenix.add(head)
    const ribbon = new THREE.PlaneGeometry(1, 1, 96, 1)
    const arcs = [-1, 1].map(side => {
      const wing = new THREE.Mesh(feathers, silk)
      wing.scale.x = side; wing.renderOrder = 1
      phoenix.add(wing)
      const arc = new THREE.Mesh(ribbon, shader(flame, { ...fire, uTime: 0, uAsh: 0, uRadius: 0, uTurn: 0, uWidth: 0, uTail: 0 },
        { vertex: spiral, side: THREE.DoubleSide }))
      arc.frustumCulled = false
      root.add(arc)
      return { arc, side }
    })
    const seal = new THREE.Mesh(ground(1), shader(corona, { ...fire, uAlpha: 0, uTurn: 0 }))
    const sun = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), shader(corona, { ...fire, uAlpha: 0, uTurn: 0 }, { side: THREE.DoubleSide }))
    seal.position.y = .024; sun.renderOrder = -1
    const wave = shockwave(colors)
    const blaze = new THREE.Mesh(new THREE.CylinderGeometry(1.22, .84, 1, 96, 1, true).translate(0, .5, 0),
      shader(firefront, { ...fire, uAlpha: 0, uTime: 0 }, { side: THREE.DoubleSide }))
    blaze.material.forceSinglePass = true
    blaze.position.y = .05
    const wind = Array.from({ length: 40 }, () => ({ angle: rng.range(0, TAU), reach: rng.range(1.36, 3.35),
      height: rng.range(-.9, 1.95), delay: rng.range(-.06, .16), size: rng.range(.025, .072) }))
    const sparks = Array.from({ length: 108 }, (_, index) => {
      const light = index < 24, ember = index >= 78
      const born = (light ? clash : eruption) + (ember ? rng.range(.23, .67) : rng.range(0, .055))
      const angle = rng.range(0, TAU), reach = light ? rng.range(.65, 1.6) : rng.range(1.5, 3.69)
      return { born, life: Math.min(duration - born, rng.range(.46, 1.06) * (light ? .53 : 1)), ember,
        spread: Math.cos(angle) * reach, depth: Math.sin(angle) * reach * .58, lift: rng.range(-.97, light ? 1.25 : 3.36),
        size: rng.range(.032, .1), color: colors[index % 4 + 3] }
    })
    const glow = new Glows(16), stars = new Glows(sparks.length + 2, { shape: 'star' }), trails = new Streaks(sparks.length + wind.length + 8)
    glow.points.renderOrder = -2; stars.points.renderOrder = trails.mesh.renderOrder = 3
    root.add(phoenix, seal, sun, wave.mesh, blaze, glow.points, stars.points, trails.mesh)
    return { root, face(yaw) { root.rotation.y = yaw }, update(elapsed) {
      const time = Math.round(elapsed * 1e6) / 1e6
      root.visible = time < duration
      if (!root.visible) return
      const age = time - eruption, pull = progress(time, .03, clash) ** 2, squeeze = progress(time, clash, .69)
      const first = time < clash ? 0 : (1 - squeeze) ** 2, hit = age < 0 ? 0 : (1 - clamp(age / .32)) ** 2
      const rise = outCubic(progress(age, -.115, .15)), spread = outCubic(progress(age, -.055, .23))
      const ash = progress(age, .47, 1.1), expansion = outCubic(clamp(age / .76))
      phoenix.visible = rise > 0 && ash < 1
      phoenix.rotation.z = .14 * Math.sin(7.8 * age - 1) * (1 - .46 * spread)
      phoenix.position.y = HIT[1] + .56 * rise + .32 * ash
      phoenix.scale.set(.05 + .95 * spread, rise, rise)
      silk.uniforms.uTime.value = age; silk.uniforms.uOpen.value = spread; silk.uniforms.uAsh.value = ash
      head.material.uniforms.uAsh.value = ash
      const charge = outCubic(progress(time, 0, .36)), fade = 1 - progress(age, .29, 1.14)
      seal.visible = fade > 0
      seal.scale.setScalar(.41 + 1.58 * charge - .68 * squeeze + 1.25 * expansion)
      seal.material.uniforms.uTurn.value = time * 2.4 + 1.7 * pull
      seal.material.uniforms.uAlpha.value = (.24 + .46 * charge + .28 * hit) * fade
      sun.visible = time >= clash && fade > 0
      sun.position.set(0, HIT[1] + 1.18 * rise, -.56)
      sun.scale.setScalar(.84 - .53 * squeeze + 1.23 * rise + .19 * ash)
      sun.material.uniforms.uAlpha.value = (.77 + .23 * first) * fade
      sun.material.uniforms.uTurn.value = -1.26 * time - 1.7 * squeeze
      wave.set(age < 0 ? 1.7 * outCubic(squeeze) : 3.53 * expansion, age < 0 ? first : (1 - clamp(age / .65)) ** 1.5)
      blaze.visible = age > 0 && age < .79
      blaze.scale.set(3.35 * expansion, 1.64 * (1 - clamp(age / .79) ** 2), 3.35 * expansion)
      blaze.material.uniforms.uAlpha.value = 1 - progress(age, .04, .79)
      blaze.material.uniforms.uTime.value = age
      glow.begin(); stars.begin(); trails.begin()
      for (const { arc, side } of arcs) {
        arc.visible = time < .63 || (age >= 0 && age < .76)
        if (!arc.visible) continue
        const uniforms = arc.material.uniforms
        arc.position.y = age < 0 ? HIT[1] : .12 + .21 * (1 - expansion)
        arc.rotation.x = age < 0 ? side * .66 - .32 : -Math.PI / 2
        uniforms.uTime.value = time
        uniforms.uRadius.value = age < 0 ? 1.76 * (1 - pull) : 3.18 * expansion
        uniforms.uTurn.value = side * Math.PI / 2 + 6 * time + 2.5 * (age < 0 ? pull : expansion)
        uniforms.uTail.value = age < 0 ? .62 + .95 * pull : -1.16 * expansion
        uniforms.uWidth.value = age < 0 ? (.1 + .19 * charge) * (1 - progress(time, clash, .63)) : .37 * (1 - expansion)
        uniforms.uAsh.value = age < 0 ? progress(time, clash, .63) : progress(age, .12, .76)
        const radius = uniforms.uRadius.value, turn = uniforms.uTurn.value, offset = Math.sin(turn) * radius
        glow.add(Math.cos(turn) * radius, arc.position.y + offset * Math.cos(arc.rotation.x),
          offset * Math.sin(arc.rotation.x), 1.28, colors[4], .84 * (1 - uniforms.uAsh.value))
      }
      const flash = .72 * first + hit, core = (1 - progress(age, .1, .65)) * (.18 + .78 * charge)
      glow.add(...HIT, 1.34 + 1.1 * charge + 1.62 * flash, colors[3], core)
      glow.add(...HIT, .47 + 1.72 * flash, colors[5], core)
      stars.add(...HIT, .45 + 1.1 * charge + 3.45 * flash, colors[6], core)
      for (const side of [-1, 1]) {
        glow.add(side * 2.56 * spread, 2.24, -.26, 2.91 * spread, colors[2], .66 * fade)
        glow.add(side * 1.45 * spread, 1.96, -.32, 3.8 * spread, colors[2], .74 * fade)
        glow.add(side * .7 * spread, 1.84, 0, 2.5 * spread, colors[4], .63 * fade)
        trails.add(HIT, [side * (1.9 + hit), HIT[1], 0], .12, colors[5], flash)
        trails.add(HIT, [0, side > 0 ? 4.02 : 0, 0], .24, colors[6], flash)
      }
      for (const mote of wind) {
        const phase = progress(time, mote.delay, clash)
        if (phase === 0 || phase === 1) continue
        const spiralPoint = (part: number): V3 => {
          const angle = mote.angle + part * 2.4, radius = mote.reach * (1 - part * part)
          return [Math.cos(angle) * radius, HIT[1] + mote.height * (1 - part), Math.sin(angle) * radius * .55]
        }
        trails.add(spiralPoint(phase), spiralPoint(Math.max(0, phase - .1)), mote.size, colors[4], Math.sin(Math.PI * phase))
      }
      for (const spark of sparks) {
        const phase = (time - spark.born) / spark.life
        if (phase <= 0 || phase >= 1) continue
        const place = (part: number): V3 => {
          const travel = spark.ember ? .78 + .22 * part : 1 - (1 - part) ** 6
          const height = spark.ember ? .22 + .76 * part : travel - .73 * part * part
          return [spark.spread * travel, HIT[1] + spark.lift * height, spark.depth * travel]
        }
        const point = place(phase), intensity = spark.ember ? Math.sin(Math.PI * phase) : 1 - phase
        trails.add(point, place(Math.max(0, phase - .16)), spark.size, spark.color, intensity)
        stars.add(...point, spark.size * 3.7, spark.color, intensity)
      }
      glow.end(); stars.end(); trails.end()
    } }
  },
}
export default phoenixRupture
