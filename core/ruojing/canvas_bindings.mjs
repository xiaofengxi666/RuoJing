// Flat component parameters can bind a typed field or a callback rule by canvas ID.
export function mountCanvasComponent(mount, root, params, runtime, overrides = {}, defaults = {}) {
  const isBinding = (v, key) => v && typeof v === 'object' && Object.keys(v).length === 1 && Object.hasOwn(v, key)
  function options() {
    const opts = { ...defaults }
    for (const [key, binding] of Object.entries(params)) {
      const parts = key.split('.')
      if (parts.some(p => ['__proto__', 'prototype', 'constructor'].includes(p))) throw Error('无效组件参数名')
      let value = binding
      if (isBinding(binding, '$ref')) {
        value = runtime?.get(binding.$ref)
        if (value === undefined) continue
      } else if (isBinding(binding, '$rule')) {
        if (!runtime) continue
        value = (...args) => runtime.runRule(binding.$rule, ...args)
      }
      let target = opts
      for (const part of parts.slice(0, -1)) target = target[part] = { ...target[part] }
      target[parts.at(-1)] = value
    }
    return Object.assign(opts, overrides)
  }
  let instance = mount(root, options())
  const clean = () => typeof instance === 'function' ? instance() : instance?.destroy?.()
  const watched = Object.entries(params).filter(([, v]) => isBinding(v, '$ref'))
  const unsubscribe = watched.length && runtime?.subscribe(ref => {
    const changed = watched.filter(([, { $ref: r }]) => r.node_id === ref.node_id && r.item_id === ref.item_id)
    if (!changed.length) return
    const next = options()
    // Stateful components opt in to receiving only changed fields. Replaying all defaults
    // would reset interactions such as a claimed reward on an unrelated title change.
    if (typeof instance?.updateBindings === 'function') {
      const keys = new Set(changed.map(([key]) => key.split('.')[0]))
      instance.updateBindings(Object.fromEntries([...keys].map(key => [key, next[key]])))
    } else if (typeof instance?.update === 'function') instance.update(next)
    else { clean(); root.replaceChildren(); instance = mount(root, next) }
  })
  return { get instance() { return instance }, destroy() { if (unsubscribe) unsubscribe(); clean() } }
}
