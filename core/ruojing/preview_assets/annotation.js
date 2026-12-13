// Installed before game scripts, only in the creator's editable Web previews.
(() => {
  if (window === parent) return;
  const script = document.currentScript;
  const origin = script.dataset.parent;
  const library = new URL('modern-screenshot.mjs', script.src).href;
  const getContext = HTMLCanvasElement.prototype.getContext;
  HTMLCanvasElement.prototype.getContext = function (type, options, ...rest) {
    // A composited WebGL buffer can be discarded before the user clicks the tool.
    if (['webgl', 'webgl2', 'experimental-webgl'].includes(type)) {
      return getContext.call(this, type, { ...options, preserveDrawingBuffer: true }, ...rest);
    }
    return getContext.apply(this, arguments);
  };

  let session = null;
  const loaded = new Promise(resolve => addEventListener('load', resolve, { once: true }));
  const reply = (type, id, fields = {}) => parent.postMessage({ type, id, ...fields }, origin);
  function release() {
    const current = session;
    session = null;
    current?.resume?.();
  }

  async function capture(id) {
    release();
    const current = session = { id };
    try {
      if (document.readyState !== 'complete') await loaded;
      while (session === current && window.__ruojingReady === false) {
        await new Promise(resolve => setTimeout(resolve, 50));
      }
      // The first game frame and any resize redraw must have reached the screen.
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      if (session !== current) return;
      current.width = innerWidth;
      current.height = innerHeight;
      if (document.pointerLockElement) document.exitPointerLock();
      const resume = window.__ruojingPauseForEdit?.();
      if (typeof resume === 'function') current.resume = resume;
      // Capture the pixels now, before loading fonts/images or cloning the DOM.
      const canvasImages = new WeakMap();
      for (const canvas of document.querySelectorAll('canvas')) {
        if (canvas.width && canvas.height && canvas.getClientRects().length) {
          canvasImages.set(canvas, canvas.toDataURL('image/png'));
        }
      }
      const { createContext, destroyContext, domToBlob } = await import(library);
      if (session !== current) return;
      const context = await createContext(document.documentElement, {
        width: current.width, height: current.height,
        scale: Math.min(1, 1600 / Math.max(current.width, current.height)),
        timeout: 2500, workerNumber: 0, canvasImages,
        features: { restoreScrollPosition: true },
        filter: node => !['HEAD', 'IFRAME', 'NOSCRIPT'].includes(node.nodeName),
      });
      // The game origin forbids nested frames. Copy computed styles without
      // loading the library's optional comparison document.
      context.sandbox = document.createElement('iframe');
      let image;
      try {
        if (session !== current) return;
        image = await domToBlob(context);
      } finally {
        destroyContext(context);
      }
      if (session !== current) return;
      if (innerWidth !== current.width || innerHeight !== current.height) throw Error('画面尺寸已变化，请重新定格。');
      reply('ruojing.edit.frame', id, { image, width: current.width, height: current.height,
        paused: Boolean(current.resume), canPick: Boolean(current.resume && window.__rjTrace?.pickAt) });
    } catch (error) {
      if (session !== current) return;
      release();
      reply('ruojing.edit.error', id, { message: String(error.message || error).slice(0, 240) });
    }
  }

  addEventListener('message', event => {
    const data = event.data;
    if (event.source !== parent || event.origin !== origin || !data ||
        typeof data.id !== 'string' || !/^[a-f0-9-]{36}$/.test(data.id)) return;
    if (data.type === 'ruojing.edit.capture') {
      if (session?.id !== data.id) void capture(data.id);
    } else if (session?.id === data.id) {
      if (data.type === 'ruojing.edit.release') release();
      if (data.type === 'ruojing.edit.pick' && Number.isFinite(data.x) && Number.isFinite(data.y)
          && data.x >= 0 && data.x <= 1 && data.y >= 0 && data.y <= 1) {
        const hit = session.resume && innerWidth === session.width && innerHeight === session.height
          ? window.__rjTrace?.pickAt(data.x * innerWidth, data.y * innerHeight) : null;
        reply('ruojing.edit.picked', data.id, { mark: data.mark, entityType: hit?.entityType, entityId: hit?.entityId });
      }
    }
  });
  addEventListener('pagehide', release);
})();
