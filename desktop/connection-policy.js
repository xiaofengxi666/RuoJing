'use strict'

function isAppUrl(value, sources) {
  try {
    const url = new URL(value)
    return !url.username && !url.password && ['/', '/index.html'].includes(url.pathname)
      && sources.filter(Boolean).some(source => new URL(source).origin === url.origin)
  } catch { return false }
}

function trustedSender(event, window, sources) {
  return !!window && event.sender === window.webContents
    && event.senderFrame === window.webContents.mainFrame
    && isAppUrl(event.senderFrame?.url, sources)
}

function localUrl(value) {
  const url = new URL(value)
  if (!['http:', 'https:'].includes(url.protocol) || !['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname)
      || url.username || url.password || !['', '/'].includes(url.pathname) || url.search || url.hash) {
    throw new Error('若境核心和开发界面必须使用本机 HTTP 地址')
  }
  return url.origin
}

module.exports = { isAppUrl, trustedSender, localUrl }
