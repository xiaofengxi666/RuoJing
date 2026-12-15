import * as THREE from 'three'
import { clamp, outCubic, ramp, random } from '../../effects-2d.ts'
import { Glows, Streaks, TAU, VARYINGS, ground, shader, tint, type Effect3DModule, type V3 } from '../../effects-3d.ts'
import { progress, shockwave } from './small-magic/materials.ts'

const duration = 2.5, breach = 15 / 30, dive = 47 / 30

// 沿脊柱放样，半径从尾柄经胸腔过渡到饱满的额部。背部、腹面和两侧分别占圆周的不同区段。
function whaleBody() {
  const profile = new THREE.CatmullRomCurve3([
    [-1.74, .035, .06], [-1.51, .08, .14], [-1.20, .05, .18], [-.61, .018, .36],
    [.02, .02, .57], [.52, .045, .68], [.95, .072, .62], [1.35, .11, .45],
    [1.54, .08, .23], [1.60, .026, .008],
  ].map(([x, y, radius]) => new THREE.Vector3(x, y, radius)))
  const pos: number[] = [], uv: number[] = [], faces: number[] = []
  const rows = 48, sides = 32
  for (let row = 0; row <= rows; row++) {
    const { x, y, z: radius } = profile.getPointAt(row / rows)
    for (let side = 0; side <= sides; side++) {
      const phi = side * TAU / sides
      pos.push(x, y + radius * Math.cos(phi), .92 * radius * Math.sin(phi))
      uv.push(row / rows, side / sides)
      if (row < rows && side < sides) {
        const i = row * (sides + 1), a = i + side, b = a + sides + 1
        faces.push(a, a + 1, b, a + 1, b + 1, b)
      }
    }
  }
  const body = new THREE.BufferGeometry()
  body.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3))
  body.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2))
  body.setIndex(faces); body.computeVertexNormals()
  return body
}

// 鳍与尾叶都在鲸身的局部坐标中建模，和尾柄一起随顶点着色器弯曲。
function flipper(tail: boolean, side: number) {
  const shape = new THREE.Shape()
  shape.moveTo(0, 0)
  if (tail) {
    shape.bezierCurveTo(.16, .45, -.12, .89, -.72, 1.18)
    shape.bezierCurveTo(-.44, .59, -.71, .25, -.35, 0)
  } else {
    shape.bezierCurveTo(.09, .44, -.39, 1.03, -1.14, 1.17)
    shape.bezierCurveTo(-.72, .87, -.83, .27, -.38, 0)
  }
  shape.closePath()
  const fin = new THREE.ExtrudeGeometry(shape, {
    depth: .036, bevelSize: .035, bevelThickness: .026, bevelSegments: 2, curveSegments: 14,
  })
  return fin.rotateX(side * (tail ? 1.35 : 2.12)).translate(tail ? -1.43 : .62, tail ? .08 : -.075, tail ? 0 : side * .43)
}

const swim = VARYINGS + /* glsl */`
  uniform float uTime; varying float height;
  void main() {
    vUv = uv; vPos = position;
    float weight = max(0., -position.x);
    float a = uTime * 6.2 + position.x * 1.3;
    vec3 bend = position;
    bend.y += .14 * weight * weight * sin(a);
    float slope = .14 * weight * (1.3 * weight * cos(a) - 2. * sin(a));
    vec3 n = vec3(normal.x - normal.y * slope, normal.yz);
    vNormal = normalMatrix * n;
    height = (modelMatrix * vec4(bend, 1.)).y;
    vec4 mv = modelViewMatrix * vec4(bend, 1.);
    vView = -mv.xyz; gl_Position = projectionMatrix * mv;
  }`

const midnight = /* glsl */`
  varying float height;
  uniform vec3 uNight, uBlue, uSea, uMist, uGold, uStar;
  uniform float uTime, uFin;
  void main() {
    if (height < 0.) discard;
    vec3 n = normalize(vNormal), v = normalize(vView);
    float x = vPos.x, y = vPos.y;
    float rim = pow(1. - abs(dot(n, v)), 2.4);
    float sun = clamp(dot(n, normalize(vec3(-.5, .9, .5))) * .5 + .5, 0., 1.);
    float tide = .5 + .5 * sin(9. * y + 4. * x + 1.3 * sin(3. * x - uTime * 3.));
    vec3 color = mix(uNight, uBlue, .23 + .5 * sun + .23 * tide);
    color = mix(color, uSea, sun * .22 + rim * .55);
    float mouth = y + .16 - .095 * x * x + .09 * sin(2.4 * x + .62);
    float belly = (1. - smoothstep(-.065, -.038, mouth)) * smoothstep(-1.48, -.10, x);
    float pleat = .5 + .5 * cos(49. * (mouth + .15 * sin(2. * x)));
    color = mix(color, mix(uSea, uMist, .47 + .32 * pleat + .15 * sun), belly * (1. - uFin));
    float smile = (1. - smoothstep(.011, .024, abs(mouth + .016))) * smoothstep(.82, 1.02, x);
    color = mix(color, uNight, smile * (1. - uFin));
    // 在物体空间采样，星斑随转身和摆尾移动。眼点位于两侧，留一颗迎光的瞳光。
    vec2 p = vPos.xy * 8.;
    float id = hash21(floor(p)), d = length(fract(p) - .5);
    float spots = (1. - smoothstep(.04, .18, d)) * step(.56, id);
    float flicker = .65 + .35 * cos(7. * uTime + id * TAU);
    color = mix(color, uStar, spots * flicker * smoothstep(-.1, .38, y));
    vec2 moon = vec2(x - .35, y - .31);
    float crescent = (1. - smoothstep(.125, .144, length(moon))) * smoothstep(.094, .114, length(moon - vec2(.047, .032)));
    vec2 star = abs(vPos.xy - vec2(-.12, .22));
    float gleam = 1. - smoothstep(.26, .34, sqrt(star.x) + sqrt(.66 * star.y));
    color = mix(color, uGold, (crescent + gleam) * (1. - uFin));
    vec2 eye = vPos.xy - vec2(.85, .044);
    float e = length(eye);
    if (e < .078 && uFin < .5) {
      color = e > .062 ? uGold : uNight * .39;
      if (length(eye - vec2(.018,.021)) < .022) color = uStar;
    }
    color += uSea * .25 * rim;
    color = mix(color, uStar, 1. - smoothstep(.01, .11, height));
    gl_FragColor = vec4(color, 1.);
  }`

const starWhale: Effect3DModule = {
  meta: { size: [384, 320], origin: [192, 232], unit: 51, duration, loop: false, fps: 30,
    palette: ['#102053', '#2144a5', '#2675e9', '#28c9ed', '#86efff', '#ffde87', '#f9ffff'],
    hits: [{ at: breach, power: .48 }, { at: dive, power: 1.05, crit: true }] },
  build({ palette, seed }) {
    const root = new THREE.Group(), whale = new THREE.Group(), c = ramp(palette), rng = random(seed)
    const tones = { uNight: tint(c[0]), uBlue: tint(c[2]), uSea: tint(c[3]), uMist: tint(c[4]), uGold: tint(c[5]), uStar: tint(c[6]) }
    const skin = (uFin: number) => shader(midnight, { ...tones, uTime: 0, uFin }, { vertex: swim, blend: 'solid', side: THREE.DoubleSide })
    const body = skin(0), fins = skin(1)
    whale.scale.setScalar(1.12)
    whale.add(new THREE.Mesh(whaleBody(), body))
    for (const side of [-1, 1]) for (const tail of [false, true]) whale.add(new THREE.Mesh(flipper(tail, side), fins))
    const sea = new THREE.Mesh(ground(3.56), shader(`
      uniform vec3 uBlue, uMist; uniform float uTime, uAlpha;
      void main() {
        vec2 p = vUv * 2. - 1.;
        float r = length(p * vec2(1., 1.31));
        float n = noise3(vec3(p * 5., uTime * 1.9));
        float band = .5 + .5 * cos(37. * r + 9. * n - uTime * 10.);
        float wave = pow(band, 7.);
        gl_FragColor = vec4(mix(uBlue, uMist, .68 * wave), (1. - smoothstep(.41, .96, r)) * uAlpha * (.45 + .44 * wave));
      }`, { ...tones, uTime: 0, uAlpha: 1 }, { blend: 'alpha' }))
    const waves = [shockwave(c), shockwave(c), shockwave(c)]
    const drops = new Glows(158, { shape: 'puff' }), glint = new Glows(44, { shape: 'star' }), tails = new Streaks(158)
    const spray = Array.from({ length: 154 }, (_, i) => {
      const last = i % 2 === 0
      return {
        time: (last ? dive : breach) + rng.range(-.14, .15), life: rng.range(.46, .79),
        origin: last ? .75 : -.87, radius: rng.range(1, 2.32), a: rng.range(0, TAU),
        height: rng.range(.54, last ? 2.64 : 1.86), size: rng.range(.065, .184), color: c[i % 4 ? 4 : 6],
      }
    })
    root.add(whale, sea, ...waves.map(w => w.mesh), drops.points, glint.points, tails.mesh)
    return { root, face(yaw) { root.rotation.y = yaw }, update(t) {
      root.visible = t < duration
      if (!root.visible) return
      const leap = progress(t, .19, 1.96), swell = outCubic(progress(t, 0, .56))
      const arc = 4 * leap * (1 - leap)
      whale.position.set(-1.66 + 3.32 * leap, 2.55 - 4.38 * (1 - arc) - 1.43 * (1 - arc) ** 4, .19 * Math.sin(leap * TAU))
      whale.rotation.set(.48 + .33 * Math.sin(leap * TAU), -.24, 1.37 * (1 - 2 * leap), 'YZX')
      whale.visible = leap > 0 && leap < 1
      body.uniforms.uTime.value = fins.uniforms.uTime.value = t
      sea.material.uniforms.uTime.value = t
      sea.material.uniforms.uAlpha.value = (.4 + .6 * swell) * (1 - progress(t, 1.94, duration))
      sea.scale.setScalar(.16 + .84 * swell)
      for (const [i, time] of [breach, dive, dive + .17].entries()) {
        const u = progress(t, time, time + .76)
        waves[i].mesh.position.x = i ? .77 : -.86
        waves[i].set(2.72 * outCubic(u), (1 - u) ** 1.3)
      }
      drops.begin(); tails.begin(); glint.begin()
      for (const [i, d] of spray.entries()) {
        const u = (t - d.time) / d.life
        if (u < 0 || u >= 1) continue
        const at = (q: number): V3 => {
          const r = .18 + d.radius * q
          return [d.origin + Math.cos(d.a) * r, 4 * d.height * q * (1 - q), Math.sin(d.a) * r]
        }
        const head = at(u), fade = clamp((1 - u) * 4)
        drops.add(...head, d.size, d.color, fade * .85)
        tails.add(head, at(Math.max(0, u - .105)), d.size * .65, c[3], fade * .86)
        if (i % 4 === 0) glint.add(...head, d.size * 3.4, c[6], fade)
      }
      for (const at of [breach, dive]) {
        const flash = clamp(1 - Math.abs(t - at) * 5)
        drops.add(0, .57, .45, flash * 2.04, c[4], flash * .68)
      }
      drops.end(); tails.end(); glint.end()
    } }
  },
}
export default starWhale
