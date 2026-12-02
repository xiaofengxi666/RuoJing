import * as THREE from 'three'
import { clamp, type RGB } from '../../../effects-2d.ts'
import { ground, RING, shader, tint, VARYINGS, type Effect3DModule } from '../../../effects-3d.ts'

// Caster-to-target effects need more room left of the ground anchor.
export function frame(duration: number, palette: string[], layout: 'ground' | 'cast' = 'ground',
  extra: Partial<Pick<Effect3DModule['meta'], 'loop' | 'hits' | 'unit'>> = {}): Effect3DModule['meta'] {
  return { size: layout === 'cast' ? [312, 200] : [256, 240],
    origin: layout === 'cast' ? [198, 150] : [128, 188], unit: layout === 'cast' ? 40 : 42,
    fps: 30, loop: false, duration, palette, ...extra }
}

export const progress = (t: number, start: number, end: number) => clamp((t - start) / (end - start))
export const envelope = (t: number, start: number, peak: number, release: number, end: number) =>
  progress(t, start, peak) * (1 - progress(t, release, end))

// The default vertex shader ignores instanceMatrix; InstancedMesh parts need this one.
const INSTANCED_VERTEX = VARYINGS + /* glsl */`
void main() {
  vUv = uv; vPos = position;
  vec4 mv = modelViewMatrix * instanceMatrix * vec4(position, 1.);
  vNormal = normalMatrix * normal; vView = -mv.xyz;
  gl_Position = projectionMatrix * mv;
}`

export function surface(colors: RGB[], seed: number, { instanced = false } = {}) {
  return shader(`
    uniform vec3 uDark, uBody, uLight, uRim;
    uniform float uSeed;
    void main() {
      vec3 n = flatNormal(vView), eye = normalize(vView);
      float grain = noise3(vPos * 7. + uSeed);
      vec3 c = facet(n, eye, uDark, uBody, uLight, uRim * .28, 90.);
      gl_FragColor = vec4(c * (.82 + .24 * grain), 1.);
    }`, { uDark: tint(colors[1]), uBody: tint(colors[3]), uLight: tint(colors[4]), uRim: tint(colors[5]), uSeed: seed },
  { blend: 'solid', side: THREE.DoubleSide, ...instanced ? { vertex: INSTANCED_VERTEX } : {} })
}

export function shockwave(colors: RGB[]) {
  const mesh = new THREE.Mesh(ground(1), shader(RING, {
    uColor: tint(colors[3]), uHot: tint(colors[6]), uGrow: .89, uWidth: .11, uAlpha: 0,
  }, { side: THREE.DoubleSide }))
  mesh.position.y = .04
  return { mesh, set(radius: number, alpha: number) {
    mesh.visible = radius > .001 && alpha > .002
    mesh.scale.setScalar(Math.max(.001, radius))
    mesh.material.uniforms.uAlpha.value = alpha
  } }
}

// A burnt patch split by radial cracks. Heat lights the cracks from inside and
// cools to soot; reach (0–1 of the plane's half size) opens them from the center.
export function scorch(colors: RGB[], seed: number, radius = 1) {
  const mesh = new THREE.Mesh(ground(radius), shader(`
    uniform vec3 uSoot, uEmber, uHot;
    uniform float uReach, uHeat, uAlpha, uSeed;
    void main() {
      vec2 p = vUv * 2. - 1.;
      float r = length(p), a = atan(p.y, p.x);
      float n = fbm3(vec3(p * 4.2, uSeed));
      float lines = abs(sin(a * 5. + n * 3.4 + uSeed));
      float crack = 1. - smoothstep(.025, .025 + max(fwidth(lines) * 1.4, .02), lines);
      crack *= smoothstep(.05, .16, r) * (1. - smoothstep(uReach * .78, uReach, r + .22 * (n - .5)));
      float burn = (1. - smoothstep(.12, .92, r + .34 * (n - .5))) * smoothstep(0., .35, uReach);
      vec3 c = mix(uSoot, uEmber, crack * uHeat);
      c = mix(c, uHot, crack * uHeat * uHeat * .65);
      gl_FragColor = vec4(c, min(1., burn * (.42 + .2 * n) + crack * (.5 + .45 * uHeat)) * uAlpha);
    }`, { uSoot: tint(colors[0]), uEmber: tint(colors[4]), uHot: tint(colors[6]),
    uReach: 0, uHeat: 0, uAlpha: 0, uSeed: seed }, { blend: 'alpha' }))
  mesh.position.y = .014
  mesh.renderOrder = -1
  return { mesh, set(reach: number, heat: number, alpha: number) {
    mesh.visible = alpha > .002 && reach > .001
    const u = mesh.material.uniforms
    u.uReach.value = reach; u.uHeat.value = clamp(heat); u.uAlpha.value = alpha
  } }
}

// A polygon inside graduated concentric rings. All strokes are softened in screen space.
export function dial(colors: RGB[], sides: number, seed: number) {
  const mesh = new THREE.Mesh(ground(1), shader(`
    uniform vec3 uColor, uHot;
    uniform float uSides, uTurn, uAlpha;
    float stroke(float d, float width) {
      return 1. - smoothstep(width, width + max(fwidth(d), .004), abs(d));
    }
    void main() {
      vec2 p = vUv * 2. - 1.;
      float r = length(p), a = atan(p.y, p.x) + uTurn;
      float sector = TAU / uSides;
      float polygon = r * cos(mod(a + sector * .5, sector) - sector * .5);
      float rim = stroke(r - .92, .011) + .5 * stroke(r - .78, .006);
      float marks = step(.8, r) * (1. - step(.89, r)) * stroke(sin(a * uSides * 2.), .13);
      float lines = max(stroke(polygon - .64, .009), marks);
      gl_FragColor = vec4(mix(uColor, uHot, min(1., rim)), min(1., rim + lines * .85) * uAlpha);
    }`, { uColor: tint(colors[4]), uHot: tint(colors[6]), uSides: sides, uTurn: seed, uAlpha: 0 }))
  mesh.position.y = .025
  return { mesh, set(radius: number, alpha: number, turn: number) {
    mesh.visible = radius > .001 && alpha > .002
    mesh.scale.setScalar(Math.max(.001, radius))
    mesh.material.uniforms.uTurn.value = seed + turn
    mesh.material.uniforms.uAlpha.value = alpha
  } }
}

// A tapering strip rolled along a curve. The width and bright spine are carried
// by the geometry so the same trails are visible from a moving arena camera.
export function ribbon(sample: (u: number) => THREE.Vector3, across: (u: number) => THREE.Vector3,
  colors: RGB[], segments = 48) {
  const positions: number[] = [], coords: number[] = [], indices: number[] = []
  for (let i = 0; i <= segments; i++) {
    const u = i / segments, p = sample(u), w = across(u).multiplyScalar(.12 + .88 * Math.sin(Math.PI * u) ** .65)
    positions.push(p.x - w.x, p.y - w.y, p.z - w.z, p.x + w.x, p.y + w.y, p.z + w.z)
    coords.push(u, 0, u, 1)
    const k = i * 2
    if (i < segments) indices.push(k, k + 2, k + 1, k + 1, k + 2, k + 3)
  }
  const geo = new THREE.BufferGeometry()
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3))
  geo.setAttribute('uv', new THREE.Float32BufferAttribute(coords, 2))
  geo.setIndex(indices); geo.computeVertexNormals()
  return new THREE.Mesh(geo, shader(`
    uniform vec3 uColor, uHot; uniform float uAlpha;
    void main() {
      float d = abs(2. * vUv.y - 1.);
      float spine = 1. - smoothstep(.04, .42, d);
      float ends = smoothstep(0., .12, vUv.x) * (1. - smoothstep(.86, 1., vUv.x));
      gl_FragColor = vec4(mix(uColor, uHot, spine), ends * (1. - d * d) * uAlpha);
    }`, { uColor: tint(colors[3]), uHot: tint(colors[6]), uAlpha: 1 }, { side: THREE.DoubleSide }))
}
