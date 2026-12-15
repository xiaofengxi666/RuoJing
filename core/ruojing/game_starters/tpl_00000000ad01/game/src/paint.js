// Reusable drawing primitives. All paths and textures use local, pre-camera units.
export function canvas(w, h) {
  const surface = document.createElement('canvas')
  surface.width = w
  surface.height = h
  return surface
}

export function randomStream(seed) {
  return () => ((seed = Math.imul(1664525, seed) + 1013904223 >>> 0) / 4294967296)
}

function stops(g, colors) {
  colors.forEach((color, i) => g.addColorStop(i / (colors.length - 1), color))
  return g
}

// Immutable SVG paths are shared across the six articulated figures. Avoid
// keeping the varying vertex strings used for tails and fluttering ropes.
const paths=new Map()
export function pen(c) {
  c.lineCap = 'round'
  c.lineJoin = 'round'
  const line = (x, y, u, v, ...colors) => stops(c.createLinearGradient(x, y, u, v), colors)
  const radial = (x, y, r, ...colors) => stops(c.createRadialGradient(x, y, 0, x, y, r), colors)
  function paint(path, fill, stroke, w) {
    if (fill) {
      c.fillStyle = fill
      c.fill(path)
    }
    if (stroke) {
      c.strokeStyle = stroke
      c.lineWidth = w
      c.stroke(path)
    }
  }
  function p(d, fill, stroke, w = 1) {
    let shape=paths.get(d)
    if(!shape){
      shape=new Path2D(d)
      if(paths.size<640&&!/\.\d{4}/.test(d))paths.set(d,shape)
    }
    paint(shape, fill, stroke, w)
  }
  function oval(x, y, rx, ry, fill, stroke, w = 1, rotation = 0) {
    const path = new Path2D()
    path.ellipse(x, y, rx, ry, rotation, 0, 2 * Math.PI)
    paint(path, fill, stroke, w)
  }
  function poly(points, fill, stroke, w = 1, close = true) {
    const path = new Path2D()
    path.moveTo(...points[0])
    for (let i = 1; i < points.length; i++) path.lineTo(...points[i])
    if (close) path.closePath()
    paint(path, fill, stroke, w)
  }
  function rect(x, y, w, h, color) {
    c.fillStyle = color
    c.fillRect(x, y, w, h)
  }
  function star(x, y, size, color, angle = 0, aspect = .65) {
    c.save()
    c.translate(x, y)
    c.rotate(angle)
    c.scale(size * aspect, size)
    p('M0 -1 Q.09 -.08 1 0 Q.09 .08 0 1 Q-.09 .08 -1 0 Q-.09 -.08 0 -1Z', color)
    c.restore()
  }
  return { p, poly, rect, oval, line, radial, star }
}

export async function preload(path) {
  const image = new Image()
  image.src = path
  await image.decode()
  return image
}
