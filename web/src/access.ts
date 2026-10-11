const key = 'ruojing.session:' + (window.ruojing?.coreUrl || window.location.origin)
let token = ''
try { token = window.sessionStorage?.getItem(key) || '' } catch { /* storage unavailable */ }
token ||= window.ruojing?.authToken || ''

export function accessHeaders(): Record<string, string> {
  return token ? { Authorization: `Bearer ${token}` } : {}
}

export function setAccessToken(value: string) {
  token = value
  try {
    if (value && value !== window.ruojing?.authToken) window.sessionStorage?.setItem(key, value)
    else window.sessionStorage?.removeItem(key)
  } catch { /* keep the session in memory */ }
}

export function accessExpired() {
  setAccessToken('')
  window.dispatchEvent(new Event('ruojing:unauthorized'))
}
