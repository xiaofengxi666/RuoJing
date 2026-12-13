// Keep native dispatch, removal, duplicate suppression, once and signal handling.
(() => {
  const targets = new WeakMap();
  let observed = [];
  const proto = EventTarget.prototype;
  const supported = (type, listener) => (type === 'keydown' || type === 'keyup') &&
    listener !== null && (typeof listener === 'function' || typeof listener === 'object');
  const slot = (type, options) => type + (typeof options === 'boolean' ? options : !!options?.capture);
  for (const method of ['addEventListener', 'removeEventListener']) {
    const descriptor = Object.getOwnPropertyDescriptor(proto, method);
    const original = descriptor.value;
    Object.defineProperty(proto, method, { ...descriptor, value: function (type, listener, options) {
      if (!supported(type, listener)) return Reflect.apply(original, this, arguments);
      let callbacks = targets.get(this);
      if (!callbacks) targets.set(this, callbacks = new WeakMap());
      let entries = callbacks.get(listener);
      if (!entries) callbacks.set(listener, entries = new Map());
      const key = slot(type, options);
      let binding = entries.get(key);
      if (method === 'removeEventListener') {
        const result = Reflect.apply(original, this, [type, binding?.handler ?? listener, options]);
        entries.delete(key);
        return result;
      }
      if (!binding || binding.signal?.aborted) {
        const stack = String(new Error().stack).slice(0, 4096);
        const once = !!options?.once;
        binding = { signal: options?.signal, handler: function (event) {
          if (once) entries.delete(key);
          if (event.isTrusted && observed.length < 32) observed.push({ type, code: event.code, stack });
          if (typeof listener === 'function') return Reflect.apply(listener, this, [event]);
          return listener.handleEvent(event);
        } };
      }
      const result = Reflect.apply(original, this, [type, binding.handler, options]);
      entries.set(key, binding);
      return result;
    } });
  }
  Object.defineProperty(window, '__rjKeyRegistrations', { value(reset) {
    if (reset) { observed = []; return; }
    return observed;
  } });
})();
