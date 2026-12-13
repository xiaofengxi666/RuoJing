export const MARK_COLORS = [
  { name: '珊瑚红', value: '#ff697c' },
  { name: '琥珀黄', value: '#ffcd59' },
  { name: '湖蓝', value: '#55d7f2' },
] as const

export type Point = { x: number; y: number }
export type Mark = {
  id: string
  tool: 'brush' | 'rect' | 'pin' | 'ellipse'
  color?: typeof MARK_COLORS[number]['value']
  points: Point[]
  comment?: string
  entity?: { type: string; id: number }
}

export function editablePreview(src: string) {
  if (!src) return ''
  const url = new URL(src)
  url.searchParams.set('__ruojing_edit', '1')
  return url.href
}

export function markBounds(mark: Mark) {
  let left = 1, top = 1, right = 0, bottom = 0
  for (const { x, y } of mark.points) {
    left = Math.min(left, x); right = Math.max(right, x)
    top = Math.min(top, y); bottom = Math.max(bottom, y)
  }
  return { left, top, right, bottom }
}

export function markCrop(mark: Mark, width: number, height: number) {
  const { left, top, right, bottom } = markBounds(mark)
  const shorter = Math.min(width, height)
  const size = Math.min(shorter, Math.max(shorter * 0.22, (right - left) * width * 1.25, (bottom - top) * height * 1.25))
  const offset = (center: number, length: number) => Math.max(0, Math.min(length - size, center * length - size / 2))
  return { size, left: offset((left + right) / 2, width), top: offset((top + bottom) / 2, height) }
}

function strokeWidth(width: number, height: number) {
  return Math.max(2, Math.min(width, height) / 175)
}

export function markBadge(bounds: ReturnType<typeof markBounds>, width: number, height: number) {
  const radius = Math.max(9, strokeWidth(width, height) * 2.8)
  return {
    x: Math.max(radius, Math.min(width - radius, bounds.left * width - radius)),
    y: Math.max(radius, Math.min(height - radius, bounds.top * height - radius)),
    radius,
  }
}

/** The editor and the submitted PNG use exactly the same drawing commands. */
export function paintMarks(ctx: CanvasRenderingContext2D, marks: Mark[]) {
  const { width, height } = ctx.canvas
  ctx.clearRect(0, 0, width, height)
  const weight = strokeWidth(width, height)
  ctx.lineCap = ctx.lineJoin = 'round'
  marks.forEach((mark, index) => {
    const bounds = markBounds(mark)
    const { left, top, right, bottom } = bounds
    const x = mark.points[0].x * width, y = mark.points[0].y * height
    ctx.beginPath()
    if (mark.tool === 'ellipse' && left !== right && top !== bottom) {
      ctx.ellipse((left + right) * width / 2, (top + bottom) * height / 2,
        (right - left) * width / 2, (bottom - top) * height / 2, 0, 0, Math.PI * 2)
    } else if (mark.tool === 'rect' && (left !== right || top !== bottom)) {
      ctx.rect(left * width, top * height, (right - left) * width, (bottom - top) * height)
    } else if (mark.tool === 'pin' || (left === right && top === bottom)) {
      ctx.arc(x, y, weight * 2, 0, Math.PI * 2)
    } else {
      ctx.moveTo(x, y)
      for (const point of mark.points.slice(1)) ctx.lineTo(point.x * width, point.y * height)
    }
    const color = mark.color ?? MARK_COLORS[0].value
    ctx.strokeStyle = 'rgba(17, 17, 27, .65)'; ctx.lineWidth = weight + 2; ctx.stroke()
    ctx.strokeStyle = color; ctx.lineWidth = weight; ctx.stroke()
    const { x: bx, y: by, radius } = markBadge(bounds, width, height)
    ctx.beginPath(); ctx.arc(bx, by, radius, 0, Math.PI * 2)
    ctx.fillStyle = color; ctx.fill()
    ctx.strokeStyle = '#171821'; ctx.lineWidth = Math.max(1, weight * 0.4); ctx.stroke()
    ctx.fillStyle = '#151621'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'
    ctx.font = 'bold ' + Math.round(radius * 1.24) + 'px sans-serif'
    ctx.fillText(String(index + 1), bx, by)
  })
}

export function annotationPrompt(note: string, marks: Mark[], revision: string, width: number, height: number) {
  const percent = (n: number) => (n * 100).toFixed(1) + '%'
  const locations = marks.map((mark, i) => {
    const b = markBounds(mark)
    const area = b.left === b.right && b.top === b.bottom ? '' : ' 至 ' + percent(b.right) + '，' + percent(b.bottom)
    const entity = mark.entity ? '，中心命中实体 ' + mark.entity.type + ' #' + mark.entity.id : ''
    const comment = mark.comment?.trim()
    return '标记 ' + (i + 1) + '（' + percent(b.left) + '，' + percent(b.top) + area + '）' + entity + (comment ? '，批注：' + comment : '')
  })
  return ['请按这次试玩标注修改游戏并复验。', ...(note.trim() ? ['整体要求：' + note.trim()] : []), '',
    '试玩版本 ' + revision + '，视口 ' + width + ' × ' + height + '。坐标以画面左上角为原点。',
    ...locations, '请结合附件中的试玩原图和带编号的标注图定位修改对象。'].join('\n')
}
