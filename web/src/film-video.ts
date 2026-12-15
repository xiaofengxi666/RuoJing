import { chapterNames, sceneAt, timecode, timing, type Film } from './film'

const faces = '"Microsoft YaHei", "PingFang SC", system-ui, sans-serif'
type Frame = ReturnType<typeof sceneAt>

export function webmType() {
  if (typeof MediaRecorder === 'undefined' || typeof HTMLCanvasElement === 'undefined'
    || !HTMLCanvasElement.prototype.captureStream) return ''
  return ['video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm'].find(t => MediaRecorder.isTypeSupported(t)) || ''
}

function lines(ctx: CanvasRenderingContext2D, text: string, width: number) {
  const rows: string[] = []
  let row = ''
  for (const c of text) {
    if (row && ctx.measureText(row + c).width > width) {
      rows.push(row)
      row = ''
    }
    row += c
  }
  return [...rows, row]
}

function draw(ctx: CanvasRenderingContext2D, frame: Frame, pictures: Map<string, HTMLImageElement>) {
  const { scene: c, index, cursor, total, frames } = frame
  const gradient = ctx.createLinearGradient(0, 0, 1280, 720)
  gradient.addColorStop(0, '#10192e')
  gradient.addColorStop(1, '#183445')
  ctx.fillStyle = gradient
  ctx.fillRect(0, 0, 1280, 720)
  ctx.textAlign = 'left'
  ctx.fillStyle = '#91e9d5'
  ctx.font = '600 21px ' + faces
  ctx.fillText('若境  /  RUOJING     ' + String(index + 1).padStart(2, '0') + '   ' + chapterNames[c.kind], 44, 43)
  ctx.fillStyle = '#c7d9e8'
  ctx.textAlign = 'right'
  ctx.font = '19px ' + faces
  ctx.fillText(c.source, 1236, 42, 820)
  if (frames.length) {
    for (const [i, data] of frames.entries()) {
      const pic = pictures.get(data)!
      const width = frames.length === 1 ? 1192 : 586, height = frames.length === 1 ? 418 : 386
      const scale = Math.min(width / pic.naturalWidth, height / pic.naturalHeight)
      const x = 44 + (width + 20) * i, y = 64
      ctx.fillStyle = '#0a1221'
      ctx.fillRect(x, y, width, height)
      const w = pic.naturalWidth * scale, h = pic.naturalHeight * scale
      ctx.drawImage(pic, x + (width - w) / 2, y + (height - h) / 2, w, h)
      if (c.comparison) {
        ctx.textAlign = 'center'
        ctx.fillStyle = '#a5c8dd'
        ctx.fillText(i === 0 ? '对照版' : '实验版', x + width / 2, 477)
      }
    }
  } else {
    ctx.strokeStyle = '#34566e'
    ctx.lineWidth = 3
    for (let i = 0; i < 7; i++) {
      ctx.beginPath()
      ctx.arc(1130, 205, 32 + i * 26, 0, Math.PI * 2)
      ctx.stroke()
    }
    ctx.fillStyle = '#aaf1d8'
    ctx.font = '600 24px ' + faces
    ctx.textAlign = 'left'
    ctx.fillText('游 戏 制 作 记 录', 52, 136)
  }
  ctx.font = 'bold ' + (frames.length ? 32 : 52) + 'px ' + faces
  ctx.fillStyle = '#f5f9ff'
  ctx.textAlign = 'left'
  if (frames.length) ctx.fillText(c.title, 44, 532, 1192)
  else lines(ctx, c.title, 1120).forEach((l, i) => ctx.fillText(l, 52, 226 + i * 68))
  ctx.font = '25px ' + faces
  ctx.fillStyle = '#e5eff8'
  lines(ctx, c.caption, 1170).forEach((l, i) => ctx.fillText(l, 48, (frames.length ? 574 : 450) + i * 34))
  ctx.fillStyle = '#bed5eb'
  ctx.font = '18px ' + faces
  ctx.fillText(timecode(cursor) + '  /  ' + timecode(total), 44, 689)
  ctx.fillStyle = '#39617a'
  ctx.fillRect(193, 680, 1043, 5)
  ctx.fillStyle = '#8fead3'
  ctx.fillRect(193, 680, 1043 * cursor / total, 5)
}

export async function recordFilm(film: Film, onProgress: (seconds: number) => void, signal: AbortSignal) {
  const canvas = document.createElement('canvas')
  canvas.width = 1280; canvas.height = 720
  const ctx = canvas.getContext('2d', { alpha: false })
  const mimeType = webmType()
  if (!ctx || !mimeType) throw Error('此浏览器无法录制 WebM，请使用离线播放器。')
  const pictures = new Map<string, HTMLImageElement>()
  for (const chapter of film.chapters) {
    for (const data of chapter.images ?? []) {
      if (pictures.has(data)) continue
      signal.throwIfAborted()
      const pic = new Image()
      pic.src = 'data:image/jpeg;base64,' + data
      await pic.decode()
      pictures.set(data, pic)
    }
  }
  const { total } = timing(film)
  draw(ctx, sceneAt(film, 0), pictures)
  const stream = canvas.captureStream(24)
  try {
    const recorder = new MediaRecorder(stream, { mimeType, videoBitsPerSecond: 3200000 })
    const parts: Blob[] = []
    return await new Promise<Blob>((resolve, reject) => {
      let raf = 0, last = -1
      const start = performance.now()
      const stop = () => {
        cancelAnimationFrame(raf)
        signal.removeEventListener('abort', stop)
        document.removeEventListener('visibilitychange', visibility)
        if (recorder.state !== 'inactive') recorder.stop()
        if (signal.aborted) reject(signal.reason)
      }
      const visibility = () => {
        if (document.hidden) {
          stop()
          reject(Error('窗口进入后台，已停止录制。请保持前台后重试。'))
        }
      }
      const tick = (now: number) => {
        const seconds = Math.min(total, Math.max(0, now - start) / 1000)
        if (seconds - last >= 1 / 24 || seconds === total) {
          draw(ctx, sceneAt(film, seconds), pictures)
          if (Math.floor(last * 5) !== Math.floor(seconds * 5)) onProgress(seconds)
          last = seconds
        }
        if (seconds < total) raf = requestAnimationFrame(tick)
        else stop()
      }
      recorder.ondataavailable = e => { if (e.data.size) parts.push(e.data) }
      recorder.onerror = () => { stop(); reject(Error('浏览器编码失败，请使用离线播放器。')) }
      recorder.onstop = () => parts.length ? resolve(new Blob(parts, { type: 'video/webm' })) : reject(Error('未采集到视频画面。'))
      signal.throwIfAborted()
      recorder.start(1000)
      signal.addEventListener('abort', stop, { once: true })
      document.addEventListener('visibilitychange', visibility)
      raf = requestAnimationFrame(tick)
      visibility()
    })
  } finally { stream.getTracks().forEach(t => t.stop()) }
}
