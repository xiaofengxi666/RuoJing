import { readFile } from 'node:fs/promises'
import { studio, saveShot } from './studio.mjs'

const plan = process.argv.slice(2)
const test = plan.includes('test')
const shoot = name => plan.includes(name) || plan.includes('all')
const rig = await readFile(new URL('rig.js', import.meta.url), 'utf8')
const costume = `
      shader.uniforms.costume = window.costume;
      shader.vertexShader = 'varying float bodyHeight;\\n' + shader.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\\nbodyHeight = position.y;');
      shader.fragmentShader = 'uniform float costume; varying float bodyHeight;\\n' + shader.fragmentShader.replace('#include <map_fragment>', \`#include <map_fragment>
        vec3 cloth = diffuseColor.rgb;
        float blue = smoothstep(0.02, 0.21, (cloth.b - cloth.r) / (cloth.b + .01));
        vec3 dye = vec3(cloth.b * 1.19, cloth.g * .105, cloth.r * .28);
        diffuseColor.rgb = mix(cloth, dye, blue * costume);
      \`);
`
function patch(url, source) {
  if (url === '/meadow/src/hero.js') return source.replace('shader.fragmentShader = shader.fragmentShader', costume + 'shader.fragmentShader = shader.fragmentShader')
  if (url === '/meadow/src/main.js') return source.replace('renderer.setAnimationLoop(frame);', rig)
    .replace('post.render(scene, camera);', 'if (window.lens) window.lens(); post.render(scene, camera);')
  if (url === '/rush/src/main.js') return source.replace('renderer.setAnimationLoop(frame)', 'window.advance = delta => frame(last + delta)')
  if (url === '/courier/src/main.js') return source.replaceAll('requestAnimationFrame(frame);', 'window.advance = delta => frame(lastFrame + delta);')
  if (url === '/drop/src/main.js') return source.replaceAll('window.requestAnimationFrame(frame)', 'window.advance = delta => frame(lastFrame + delta)')
    .replace(`type: 'start', seed`, `type: 'start', level: 2, seed`)
  return source
}
const page = await studio({ patch, receive: saveShot, label: 'camera' })
const { evaluate, navigate, until, send, resize } = page
async function sequence(name, count, fps, setup = '') {
  console.time(name)
  await evaluate(`window.fps = ${fps}; window.total = ${count}; ${setup}`)
  for (let start = 0; start < count; start += 24) {
    const state = await evaluate(`(async () => {
      for (let frameNo = ${start}; frameNo < ${Math.min(start + 24, count)}; frameNo++) {
        const source = window.shootFrame('${name}', frameNo, frameNo / fps, frameNo / (total - 1));
        if (!${test} || frameNo % Math.round(fps/2) === 0 || frameNo === total - 1) await expose(source, '${name}-' + frameNo + '.jpg');
      }
      return window.__ruojingInspect?.();
    })()`)
    if (start === 0 || start + 24 >= count || start % 120 === 0) console.log(name, Math.min(start + 24, count), state?.phase, state?.lit ?? state?.delivered ?? state?.score ?? state?.z, state?.player || '')
  }
  console.timeEnd(name)
}

try {
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `
    window.__ruojingSeed = 783;
    window.costume = { value: 0 };
    window.key = (code, down = true) => window.dispatchEvent(new KeyboardEvent(down ? 'keydown' : 'keyup', { code, key: code.replace('Key', '').toLowerCase(), bubbles:true, cancelable:true }));
    window.tap = code => { key(code); key(code, false); };
    window.expose = async (canvas, file) => {
      const body = await new Promise(resolve => canvas.toBlob(resolve, file.endsWith('png') ? 'image/png' : 'image/jpeg', .974));
      const response = await fetch('/take/' + file, { method: 'POST', body });
      if (!response.ok || !body) throw Error(file);
    };
    localStorage.setItem('ruojing.windsong-meadow.settings', JSON.stringify({sound:false,music:false,hints:false,quality:'high'}));
  ` })
  const scenic = { fly: 240, light: 240, look: 90, red: 180, field: 270, thunder: 240 }
  if ([...Object.keys(scenic), 'play', 'phone'].some(shoot)) {
    if (test) await resize(960, 540)
    await navigate('/meadow/index.html')
    await until('window.__ruojingReady && !!window.shootFrame')
    await evaluate(`expose(document.getElementById('hero-art'), 'wizard.png')`)
    for (const [name, count] of Object.entries(scenic)) {
      if (shoot(name)) await sequence(name, count, 60, `resetTake('${name}')`)
    }
    for (const name of ['play','phone'].filter(shoot)) {
      if (name === 'phone') {
        await resize(414, 844, 1.5)
        await send('Emulation.setTouchEmulationEnabled', {enabled:true, maxTouchPoints:5})
      }
      await evaluate(`window.fps = 30; resetTake('${name}')`)
      for (let frameNo = 0; frameNo < 135; frameNo++) {
        await evaluate(`shootFrame('${name}', ${frameNo}, ${frameNo/30}, ${frameNo/135}); true`)
        if (test && frameNo % 15 !== 0) continue
        const shot = await send('Page.captureScreenshot', { format:'jpeg',quality:97 })
        await saveShot(`${name}-${frameNo}.jpg`, Buffer.from(shot.data, 'base64'))
      }
      console.log(name, await evaluate('window.__ruojingInspect().lit'))
    }
    await send('Emulation.setTouchEmulationEnabled', {enabled:false})
  }
  if (shoot('rush')) {
    await resize(test ? 960 : 1920, test ? 540 : 1080)
    await navigate('/rush/index.html')
    await until('window.__ruojingReady && !!window.advance')
    await sequence('rush', 285, 60, `
      tap('ArrowLeft'); document.querySelector('#start').click();
      for (let tick = 0; tick < 105; tick++) advance(1000 / 30);
      window.shootFrame = (name, frameNo) => {
        if (frameNo === 60) tap('Space');
        advance(1000 / fps); return document.querySelector('#view canvas');
      }`)
  }
  if (shoot('courier')) {
    await navigate('/courier/index.html')
    await until('window.__ruojingReady')
    await sequence('courier', 270, 60, `
      document.getElementById('start').click();
      const canvas = document.querySelector('#map');
      window.shootFrame = (name, frameNo) => {
        const state = window.__ruojingInspect();
        if (!state.moving) tap({office:'ArrowUp', orchard:'ArrowRight', spring:'ArrowDown', bridge:'ArrowRight', mill:'ArrowDown'}[state.node] || 'ArrowUp');
        if (state.boostWindow) tap('Space');
        advance(1150 / fps); return canvas;
      }`)
    console.log(await evaluate('window.__ruojingInspect()'))
  }
  if (shoot('drop')) {
    await resize(450, 900, 2)
    await navigate('/drop/index.html')
    await until('!!window.advance')
    await sequence('drop', 270, 60, `
      document.getElementById('start').click();
      const canvas = document.querySelector('#box');
      canvas.setPointerCapture = () => {};
      const box = canvas.getBoundingClientRect();
      const positions = [170,140,230,105,290,155,240,75,300,168,127,232,198,93,152,276,62,165,179,226,98,240,130,200,118,285,71,260,155,212,99,300];
      window.shootFrame = (name, frameNo) => {
        const index = (frameNo + 340) / 20;
        if (Number.isInteger(index)) for (const type of ['pointerdown','pointerup']) canvas.dispatchEvent(new PointerEvent(type, {clientX:box.x+box.width*positions[index]/360, clientY:box.top+box.height*.4, button:0, pointerId:1}));
        advance(1850 / fps);
        const context = canvas.getContext('2d');
        context.save(); context.globalCompositeOperation = 'destination-over'; context.fillStyle = '#fff0c8';
        context.fillRect(-20,-20,canvas.width+40,canvas.height+40); context.restore(); return canvas;
      };
      for (let tick = -340; tick < 0; tick++) window.shootFrame('drop',tick);`)
  }
  if (shoot('objects')) {
    await navigate('/src/objects.html')
    await until('window.propsReady')
    await evaluate(`takeProps(${test})`)
  }
} finally {
  await page.close()
}
