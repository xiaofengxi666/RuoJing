import * as THREE from 'three'
import { RoundedBoxGeometry } from 'addons/geometries/RoundedBoxGeometry.js'
import { GLTFLoader } from 'addons/loaders/GLTFLoader.js'
import { RoomEnvironment } from 'addons/environments/RoomEnvironment.js'

const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'high-performance' })
const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, .01, 60)
const stage = new THREE.Scene()
const light = (color, energy, ...where) => {
  const lamp = new THREE.DirectionalLight(color, energy)
  lamp.position.set(...where)
  stage.add(lamp)
}
const probe = new THREE.PMREMGenerator(renderer)
stage.environment = probe.fromScene(new RoomEnvironment(), .04).texture
stage.environmentIntensity = .54
stage.add(new THREE.HemisphereLight(0xfff5ee, 0xa28ee9, 1.25))
light(0xfff5dc, 2.15, -3, 5, 4)
light(0xcbd4ff, 1.1, 3, .6, 2)
light(0xe5d8ff, 3.1, 3, 2, -2)
const loader = new GLTFLoader()
const group = () => new THREE.Group()
const surface = (shell, color, metallic = 0) => new THREE.Mesh(shell, new THREE.MeshStandardMaterial({color, metalness:metallic, roughness:.29}))
const block = (width, height, depth, radius, color) => surface(new RoundedBoxGeometry(width, height, depth, 5, radius),color)
const add = (parent, item, left, up, near, roll = 0) => {
  item.position.set(left, up, near)
  item.rotation.z = roll
  parent.add(item)
  return item
}
function extrusion(points, depth, color, bevel = .05, metallic = .12) {
  const shape = new THREE.Shape(points.map(([left,up]) => new THREE.Vector2(left,up)))
  const shell = new THREE.ExtrudeGeometry(shape, { depth, bevelSize:bevel, bevelThickness:bevel, bevelSegments:6 })
  shell.center()
  return surface(shell,color,metallic)
}
function star(radius = 1, arms = 5) {
  const points = Array.from({length:arms*2}, (_,index) => {
    const angle = index * Math.PI / arms
    const length = index % 2 ? radius * (arms === 5 ? .54 : .29) : radius
    return [Math.sin(angle) * length, Math.cos(angle) * length]
  })
  return extrusion(points, radius * .16, '#ffb30e', radius * .09, .54)
}
function coin() {
  const result = group()
  const disc = surface(new THREE.CylinderGeometry(.91,.91,.22,64), '#ef8e00', .62)
  disc.rotation.x = Math.PI / 2
  result.add(disc)
  for (const sign of [-1,1]) {
    add(result, surface(new THREE.TorusGeometry(.83,.089,12,64), '#ffd221', .6), 0, 0, .119*sign)
    add(result, star(.57,4), 0, 0, .135*sign)
  }
  return result
}
function heart() {
  const points = [[0,3],[1,3],[1,4],[4,4],[4,3],[5,3],[5,2],[6,2],[6,-1],[5,-1],[5,-2],[4,-2],[4,-3],[3,-3],[3,-4],[2,-4],[2,-5],[1,-5],[1,-6],[0,-6]]
  const full = [...points,...points.slice(1,-1).reverse().map(([left,up]) => [-left,up])]
  const result = group()
  result.add(extrusion(full,2,'#fb1039',.17))
  add(result,block(1.55,.84,.3,.09,'#fff3cf'),-2.6,3.64,1.1)
  add(result,block(.86,1.54,.3,.09,'#fff3cf'),-3.84,2.51,1.1)
  return result
}
function pad() {
  const result = group()
  const lavender = '#8e73ff', dark = '#211b37'
  add(result, block(3.86,1.65,1,.53,lavender),0,.2,0)
  for (const sign of [-1,1]) {
    add(result,block(1.52,2.55,1,.5,lavender),sign*1.33,-.16,0,sign*.31)
    add(result,block(1.15,.64,.65,.18,dark),sign*1.22,.96,-.09,sign*-.18)
    add(result,block(.36,.12,.11,.055,dark),sign*.275,.15,.516,sign*.28)
  }
  add(result,block(1.06,.33,.25,.07,dark),-1.2,.24,.536)
  add(result,block(.33,1.06,.25,.07,dark),-1.2,.24,.536)
  for (const [index,color] of ['#ff3355','#ffcd28','#61f6f9','#a5ff21'].entries()) {
    const angle = index * Math.PI / 2
    const button = surface(new THREE.CylinderGeometry(.193,.2,.21,32),color)
    add(result,button,1.2 + Math.cos(angle)*.385,.24 + Math.sin(angle)*.385,.53).rotation.x = Math.PI/2
  }
  return result
}
function gem() {
  const item = surface(new THREE.OctahedronGeometry(1,0), '#69f5e8', .58)
  item.scale.set(.55,1.29,.55)
  item.material.flatShading = true
  return item
}
function chest() {
  const result = group(), wood = '#a63d18', rim = '#ffb629'
  add(result,block(2.6,1.22,1.7,.09,wood),0,-.42,0)
  add(result,block(2.62,1.0,1.74,.43,'#da4b23'),0,.63,0)
  for (const sign of [-1,1]) {
    add(result,block(.24,2.08,1.81,.11,rim),sign*.95,-.02,0)
    add(result,block(2.72,.18,1.82,.064,rim),0,-.4+.53*sign,0)
  }
  add(result,block(.56,.7,.17,.07,rim),0,.05,.93)
  add(result,block(.16,.27,.13,.05,'#532524'),0,.05,1.01)
  return result
}
const props = { pad, heart, coin, star, gem, chest, tree:'/art/asset-library/models/tree-pine.glb', lamp:'/meadow/assets/lantern.glb', spirit:'/art/star-spirit.glb' }
window.takeProps = async test => {
  for (const [key, prop] of Object.entries(props)) {
    const model = typeof prop === 'string' ? (await loader.loadAsync(prop)).scene : prop()
    const spirit = key === 'spirit'
    const bounds = new THREE.Box3().setFromObject(model)
    const center = bounds.getCenter(new THREE.Vector3())
    const size = bounds.getSize(new THREE.Vector3())
    const span = Math.max(size.x,size.y,size.z) * (spirit ? .59 : .64)
    Object.assign(camera, { left:-span, right:span, top:span, bottom:-span })
    camera.updateProjectionMatrix()
    renderer.setSize(spirit ? 900 : 540,spirit ? 900 : 540)
    renderer.toneMapping = spirit ? THREE.ACESFilmicToneMapping : THREE.AgXToneMapping
    renderer.toneMappingExposure = spirit ? 1.19 : 1.54
    stage.add(model)
    const count = spirit ? 121 : 1
    for (let index = 0; index < count; index += test ? 30 : 1) {
      const angle = spirit ? (index-60)*.018 : key === 'gem' ? .59 : key === 'pad' ? .24 : -.39
      const distance = span*4.2
      camera.far = distance * 4
      camera.near = distance / 35
      camera.updateProjectionMatrix()
      camera.position.setFromSphericalCoords(distance, Math.PI/2 - (spirit ? .091 : .25), angle).add(center)
      camera.lookAt(center)
      renderer.render(stage,camera)
      await expose(renderer.domElement, key + (spirit ? '-' + index : '') + '.png')
    }
    stage.remove(model)
  }
}
window.propsReady = true
