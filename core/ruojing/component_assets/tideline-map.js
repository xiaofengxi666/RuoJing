// The compact pier and sea are embedded in the catalog's art stylesheet.
function mapSurface(panel, host, model) {
  const scenery = canvas(1, 1), field = canvas(1, 1)
  const loading = node('span', 'rjt-loading', '正在载入港区…')
  scenery.setAttribute('aria-hidden', 'true')
  field.setAttribute('aria-hidden', 'true')
  host.prepend(scenery, field, loading)
  const motion = matchMedia('(prefers-reduced-motion: reduce)')
  let view, frame, previous = 0, closed = false
  const loadingStyles = new AbortController()
  function animate(now) {
    frame = null
    if (closed || !host.isConnected) return
    const elapsed = previous ? clamp((now - previous) / 1000, 0, .25) : 0
    previous = now
    model.paint(view, elapsed, motion.matches)
    if (!closed && frame == null) frame = requestAnimationFrame(animate)
  }
  function layout() {
    if (!view || closed) return
    const w = host.clientWidth, h = host.clientHeight
    if (!w || !h) {
      cancelAnimationFrame(frame)
      frame = null
      previous = 0
      return
    }
    const g = view.resize(0, h, model.stage(), w, h)
    model.layout?.(g)
    model.paint(view, 0, motion.matches)
    if (frame == null) frame = requestAnimationFrame(animate)
  }
  const observer = new ResizeObserver(layout)
  function texture(name) {
    const value = getComputedStyle(panel).getPropertyValue('--art-tideline-' + name)
    const uri = value.match(/data:image\/webp;base64,[A-Za-z0-9+/=]+/)
    if (!uri) throw Error('缺少潮痕防线的贴图样式表')
    return preload(uri[0])
  }
  async function load() {
    try {
      // Exported pages attach link elements immediately before mounting the slots.
      // Inline catalog previews already have their art at this point.
      const links = [...document.querySelectorAll('link[rel="stylesheet"]')].filter(link =>
        !link.sheet && link.href.includes('/' + panel.dataset.kit + '-art-'))
      await Promise.all(links.map(link => new Promise((resolve, reject) => {
        const options = { once: true, signal: loadingStyles.signal }
        link.addEventListener('load', resolve, options)
        link.addEventListener('error', reject, options)
      })))
      if (closed) return
      const [sea, pier] = await Promise.all([texture('lagoon'), texture('pier')])
      if (closed) return
      view = createView(field, scenery, { sea, pier })
      observer.observe(host)
      layout()
      loading.remove()
    } catch (error) {
      if (closed) return
      loading.textContent = '港区未能加载，请检查配套样式表。'
      console.error(error)
    }
  }
  load()
  return {
    get view() { return view },
    layout,
    destroy() {
      closed = true
      loadingStyles.abort()
      observer.disconnect()
      cancelAnimationFrame(frame)
      view = null
    },
  }
}
