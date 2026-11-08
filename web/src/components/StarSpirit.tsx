import { useEffect, useRef } from 'react'
import * as THREE from 'three'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js'

const studioLooks = {
  light: {
    exposure: 1, environment: .58,
    sky: '#fff8f1', ground: '#91899b', ambient: .74,
    key: '#fff6e8', keyPower: 1.75,
    fill: '#e1e2f8', fillPower: .69,
    rim: '#e4e1ff', rimPower: .64,
    shadow: '#514963', shadowOpacity: .13,
  },
  dark: {
    exposure: 1.04, environment: .26,
    sky: '#c4c6ff', ground: '#524267', ambient: .34,
    key: '#ffdfbc', keyPower: 2.3,
    fill: '#87a3ff', fillPower: .84,
    rim: '#b7a9ff', rimPower: 2.1,
    shadow: '#090c25', shadowOpacity: .52,
  },
}
const lastOrbit = { azimuth: THREE.MathUtils.degToRad(4), polar: Math.atan2(1, .075) }

function disposeFigurine(root: THREE.Object3D) {
  root.traverse(object => {
    if (!(object instanceof THREE.Mesh)) return
    object.geometry.dispose()
    const materials = Array.isArray(object.material) ? object.material : [object.material]
    for (const material of materials) {
      if (material instanceof THREE.MeshStandardMaterial) {
        const texture = material.map
        texture?.dispose()
        texture?.image?.close?.()
      }
      material.dispose()
    }
  })
}

export default function StarSpirit() {
  const host = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const element = host.current!
    let renderer: THREE.WebGLRenderer
    try { renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true }) }
    catch { return } // The poster already shows this view of the same model.
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
    renderer.outputColorSpace = THREE.SRGBColorSpace
    renderer.toneMapping = THREE.ACESFilmicToneMapping
    renderer.shadowMap.enabled = true
    renderer.shadowMap.type = THREE.VSMShadowMap
    element.appendChild(renderer.domElement)

    const scene = new THREE.Scene()
    const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, .01, 15)
    const controls = new OrbitControls(camera, renderer.domElement)
    controls.enablePan = false
    controls.enableZoom = false
    controls.minPolarAngle = Math.PI * .19
    controls.maxPolarAngle = Math.PI * .74
    controls.target.set(0, -.0125, 0)
    camera.position.setFromSphericalCoords(3, lastOrbit.polar, lastOrbit.azimuth).add(controls.target)
    controls.update()

    const pmrem = new THREE.PMREMGenerator(renderer)
    const room = new RoomEnvironment()
    const environment = pmrem.fromScene(room, .04)
    room.dispose()
    pmrem.dispose()
    scene.environment = environment.texture
    const sky = new THREE.HemisphereLight()
    scene.add(sky)
    const studio = new THREE.Group()
    studio.rotation.order = 'YXZ'
    const key = new THREE.DirectionalLight()
    key.position.set(-1.65, 2.15, 2.4)
    key.castShadow = true
    key.shadow.mapSize.set(1024, 1024)
    key.shadow.radius = 5
    key.shadow.blurSamples = 6
    Object.assign(key.shadow.camera, { left: -.8, right: .8, top: .8, bottom: -.8, near: 1.8, far: 5 })
    key.shadow.camera.updateProjectionMatrix()
    key.shadow.normalBias = .0016
    const fill = new THREE.DirectionalLight()
    fill.position.set(2, .55, 1.4)
    const rim = new THREE.DirectionalLight()
    rim.position.set(1.15, 1.6, -1.8)
    studio.add(key, fill, rim)
    scene.add(studio)
    // The model has a single baked atlas. Local emission preserves the painted orb
    // and follows its actual surface when the hands or hair pass in front.
    const orbCenter = new THREE.Vector3(.038, .055, .176)
    const orbEmission = { value: 0 }
    const orbLight = new THREE.PointLight('#9290ff', 0, .39)
    orbLight.position.copy(orbCenter).add(new THREE.Vector3(0, .018, .082))
    scene.add(orbLight)
    const groundShadow = new THREE.ShadowMaterial()
    // A feathered receiver keeps the studio shadow inside the transparent illustration.
    groundShadow.onBeforeCompile = shader => {
      shader.vertexShader = 'varying vec2 groundPoint;\n' + shader.vertexShader.replace(
        '#include <begin_vertex>', '#include <begin_vertex>\n groundPoint = position.xy;',
      )
      shader.fragmentShader = 'varying vec2 groundPoint;\n' + shader.fragmentShader.replace(
        '#include <tonemapping_fragment>',
        'gl_FragColor.a *= 1.0 - smoothstep(0.20, 0.62, length(groundPoint));\n #include <tonemapping_fragment>',
      )
    }
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(1.3, 1.3), groundShadow)
    floor.rotation.x = -Math.PI / 2
    floor.position.y = -.502
    floor.receiveShadow = true
    scene.add(floor)

    const render = () => {
      // Keep the softboxes on the viewer's side, as on a studio turntable.
      studio.rotation.y = controls.getAzimuthalAngle()
      studio.rotation.x = controls.getPolarAngle() - Math.PI / 2
      scene.environmentRotation.copy(studio.rotation)
      renderer.render(scene, camera)
    }
    const applyTheme = () => {
      const night = document.documentElement.dataset.theme === 'dark'
      const look = night ? studioLooks.dark : studioLooks.light
      renderer.toneMappingExposure = look.exposure
      scene.environmentIntensity = look.environment
      sky.color.set(look.sky)
      sky.groundColor.set(look.ground)
      sky.intensity = look.ambient
      key.color.set(look.key)
      key.intensity = look.keyPower
      fill.color.set(look.fill)
      fill.intensity = look.fillPower
      rim.color.set(look.rim)
      rim.intensity = look.rimPower
      orbLight.intensity = night ? .017 : 0
      orbEmission.value = night ? .95 : 0
      groundShadow.color.set(look.shadow)
      groundShadow.opacity = look.shadowOpacity
      render()
    }
    applyTheme()
    const themeObserver = new MutationObserver(applyTheme)
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
    controls.addEventListener('change', render)
    const resize = () => {
      const width = element.clientWidth, height = element.clientHeight
      if (!width || !height) return
      const aspect = width / height
      const halfHeight = .624 / Math.min(aspect, 1)
      camera.top = halfHeight
      camera.bottom = -halfHeight
      camera.right = halfHeight * aspect
      camera.left = -camera.right
      camera.updateProjectionMatrix()
      renderer.setSize(width, height, false)
      render()
    }
    const observer = new ResizeObserver(resize)
    observer.observe(element)
    resize()

    let model: THREE.Object3D | undefined, disposed = false
    new GLTFLoader().load('/star-spirit.glb', gltf => {
      if (disposed) { disposeFigurine(gltf.scene); return }
      model = gltf.scene
      model.traverse(object => {
        if (object instanceof THREE.Mesh) {
          object.castShadow = true
          object.receiveShadow = true
          const material = object.material
          if (material instanceof THREE.MeshStandardMaterial) {
            material.onBeforeCompile = shader => {
              shader.uniforms.orbCenter = { value: orbCenter }
              shader.uniforms.orbEmission = orbEmission
              shader.vertexShader = 'varying vec3 spiritPosition;\n' + shader.vertexShader.replace(
                '#include <project_vertex>',
                '#include <project_vertex>\n spiritPosition = (modelMatrix * vec4(transformed, 1.0)).xyz;',
              )
              shader.fragmentShader = `
                varying vec3 spiritPosition;
                uniform vec3 orbCenter;
                uniform float orbEmission;
              ` + shader.fragmentShader.replace('#include <map_fragment>', `
                #include <map_fragment>
                float orb = (1.0 - smoothstep(0.059, 0.074, distance(spiritPosition, orbCenter))) * orbEmission;
                diffuseColor.rgb *= mix(vec3(1.0), vec3(0.43, 0.61, 1.12), orb);
              `).replace('#include <emissivemap_fragment>', `
                #include <emissivemap_fragment>
                float rim = pow(1.0 - max(normal.z, 0.0), 2.0);
                vec3 coreGlow = vec3(0.09, 0.09, 0.86) * (0.38 + diffuseColor.b);
                totalEmissiveRadiance += (coreGlow + vec3(0.18, 0.21, 0.65) * rim) * orb;
              `)
            }
          }
        }
      })
      scene.add(model)
      render()
      element.dataset.ready = 'true'
    }, undefined, () => { /* Keep the already visible poster if the GLB could not load. */ })
    return () => {
      disposed = true
      delete element.dataset.ready
      observer.disconnect()
      themeObserver.disconnect()
      lastOrbit.polar = controls.getPolarAngle()
      lastOrbit.azimuth = controls.getAzimuthalAngle()
      controls.removeEventListener('change', render)
      controls.dispose()
      if (model) disposeFigurine(model)
      floor.geometry.dispose()
      floor.material.dispose()
      key.shadow.dispose()
      environment.dispose()
      renderer.dispose()
      renderer.domElement.remove()
    }
  }, [])
  return <div className="moon-figurine-view" ref={host} aria-hidden="true" />
}
