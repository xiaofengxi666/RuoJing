const assert = require('node:assert/strict')
const globalKey = process.argv[2]
const entry = process.argv[3]
assert.ok(globalKey === 'tt' || globalKey === 'ks', 'expected tt or ks')

const handlers = {}
const labels = []
let circle, transform, lastTitleY
const info = { windowWidth: 360, windowHeight: 640, pixelRatio: 3, statusBarHeight: 44, safeArea: { top: 44 } }
const capsule = { bottom: 86 }
const ctx = {
  fillRect() { labels.length = 0 },
  fillText(text, _x, y) {
    if (labels.length === 0) lastTitleY = y
    labels.push(text)
  },
  beginPath() {},
  fill() {},
  arc(x, y, radius) { circle = { clientX: x, clientY: y, radius } },
  setTransform(a, _b, _c, d) { transform = [a, d] },
}
const canvas = { getContext: () => ctx }
global[globalKey] = {
  createCanvas: () => canvas,
  getSystemInfoSync: () => info,
  getMenuButtonBoundingClientRect: () => capsule,
  onTouchStart(handler) { assert.equal(handlers.touch, undefined); handlers.touch = handler },
  onHide(handler) { handlers.hide = handler },
  onShow(handler) { handlers.show = handler },
  onWindowResize(handler) { handlers.resize = handler },
}

require(entry)
assert.deepEqual([canvas.width, canvas.height], [1080, 1920])
assert.deepEqual(transform, [3, 3])
assert.ok(lastTitleY >= capsule.bottom + 28, 'HUD title must clear host capsule')
assert.ok(labels.includes('0 / 3'))

// Miss and multi-touch are ignored.
handlers.touch({ changedTouches: [{ clientX: 0, clientY: 0 }] })
handlers.touch({ changedTouches: [circle, circle] })
assert.ok(labels.includes('0 / 3'))

// Hit #1.
handlers.touch({ changedTouches: [circle] })
assert.ok(labels.includes('1 / 3'))

// Background pause ignores touches until foreground resume.
handlers.hide()
handlers.touch({ changedTouches: [circle] })
assert.ok(labels.includes('1 / 3'))

info.windowWidth = 390
handlers.show()
assert.equal(canvas.width, 1170)
assert.ok(labels.includes('1 / 3'))

// Window resize updates backing resolution.
info.windowWidth = 412
handlers.resize()
assert.equal(canvas.width, 1236)

// Hit #2 and #3 -> complete -> replay resets to 0 / 3.
handlers.touch({ changedTouches: [circle] })
assert.ok(labels.includes('2 / 3'))
handlers.touch({ changedTouches: [circle] })
assert.deepEqual(labels, ['本局完成', '3 / 3', '重玩'])
handlers.touch({ changedTouches: [circle] })
assert.deepEqual(labels, ['依次点亮目标', '0 / 3', '1'])
