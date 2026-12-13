const canvas = wx.createCanvas()
const ctx = canvas.getContext('2d')
const positions = [[0.30, 0.50], [0.70, 0.42], [0.50, 0.62]]
let score = 0
let width, height, radius

function target() {
  const [x, y] = positions[score] || [0.5, 0.55]
  return { x: width * x, y: height * y }
}

function draw() {
  const finished = score === positions.length
  const { x, y } = target()
  ctx.fillStyle = '#102b35'
  ctx.fillRect(0, 0, width, height)
  ctx.textAlign = 'center'
  ctx.textBaseline = 'middle'
  ctx.fillStyle = '#ffffff'
  ctx.font = '22px sans-serif'
  ctx.fillText(finished ? '三盏灯都亮了' : '点亮圆灯', width / 2, height * 0.25)
  ctx.font = '16px sans-serif'
  ctx.fillText(score + ' / ' + positions.length, width / 2, height * 0.32)
  ctx.fillStyle = '#ffcd63'
  ctx.beginPath()
  ctx.arc(x, y, radius, 0, Math.PI * 2)
  ctx.fill()
  ctx.fillStyle = '#102b35'
  ctx.fillText(finished ? '再玩' : String(score + 1), x, y)
}

function resize() {
  const info = wx.getWindowInfo ? wx.getWindowInfo() : wx.getSystemInfoSync()
  width = info.windowWidth
  height = info.windowHeight
  radius = Math.max(24, Math.min(width, height) * 0.09)
  const scale = info.pixelRatio || 1
  canvas.width = Math.round(width * scale)
  canvas.height = Math.round(height * scale)
  ctx.scale(canvas.width / width, canvas.height / height)
  draw()
}

wx.onTouchStart(event => {
  if (event.touches.length !== 1) return
  const { clientX, clientY } = event.touches[0]
  const { x, y } = target()
  if (Math.hypot(clientX - x, clientY - y) > radius) return
  score = score === positions.length ? 0 : score + 1
  draw()
})
resize()
wx.onShow(resize)
if (wx.onWindowResize) wx.onWindowResize(resize)
