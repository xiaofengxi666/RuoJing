const assert = require('node:assert/strict')
const handlers = {}
const labels = []
let circle, transform
const info = { windowWidth: 360, windowHeight: 640, pixelRatio: 3 }
const ctx = {
  fillRect() { labels.length = 0 },
  fillText(text) { labels.push(text) },
  beginPath() {}, fill() {},
  arc(x, y, radius) { circle = { clientX: x, clientY: y, radius } },
  scale(x, y) { transform = [x, y] },
}
const canvas = { getContext: () => ctx }
global.wx = {
  createCanvas: () => canvas,
  getWindowInfo: () => info,
  onTouchStart(handler) { assert.equal(handlers.touch, undefined); handlers.touch = handler },
  onShow(handler) { handlers.show = handler },
  onWindowResize(handler) { handlers.resize = handler },
}
require(process.argv[2])
assert.deepEqual([canvas.width, canvas.height], [1080, 1920])
assert.deepEqual(transform, [3, 3])
assert.ok(labels.includes('0 / 3'))
handlers.touch({ touches: [{ clientX: 0, clientY: 0 }] })
handlers.touch({ touches: [circle, circle] })
assert.ok(labels.includes('0 / 3'))
handlers.touch({ touches: [circle] })
assert.ok(labels.includes('1 / 3'))
info.windowWidth = 390
handlers.resize()
handlers.show()
assert.equal(canvas.width, 1170)
assert.ok(labels.includes('1 / 3'))
handlers.touch({ touches: [circle] })
assert.ok(labels.includes('2 / 3'))
handlers.touch({ touches: [circle] })
assert.deepEqual(labels, ['三盏灯都亮了', '3 / 3', '再玩'])
handlers.touch({ touches: [circle] })
assert.deepEqual(labels, ['点亮圆灯', '0 / 3', '1'])
