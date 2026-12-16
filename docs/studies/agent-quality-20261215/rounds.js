// For the eight packaged games only. Observe the public controls in a single live frame.
// No key sequence, result text, coordinates, timestamps, device or game API are collected.
(() => {
  'use strict';
  const controls = 'CONTROLS';
  const choices = [...controls].map(n => 'k' + n);
  const send = stage => parent.postMessage('round-study:' + stage, '*');
  let stage = 'menu', request = '';
  let timer = 0;
  function shown(id) {
    const el = document.getElementById(id);
    if (!el || el.disabled) return false;
    if (el.checkVisibility) {
      if (!el.checkVisibility({opacityProperty:true,visibilityProperty:true})) return false;
    } else {
      for (let node = el; node; node = node.parentElement) {
        const style = getComputedStyle(node);
        if (style.display === 'none' || style.visibility !== 'visible' || Number(style.opacity) === 0) return false;
      }
    }
    const r = el.getBoundingClientRect();
    return r.width > 1 && r.height > 1 &&
        el.contains(document.elementFromPoint(r.x + r.width/2, r.y + r.height/2));
  }
  // A new sandboxed frame can briefly report a 0 x 0 viewport on Windows.
  // Start the unmodified inline scripts in order, once the viewport is laid out.
  function launch() {
    if (!innerWidth || !innerHeight) return requestAnimationFrame(launch);
    for (const placeholder of document.querySelectorAll('script[data-round-script]')) {
      const script = document.createElement('script');
      if (placeholder.dataset.roundScript === 'module') script.type = 'module';
      script.textContent = placeholder.textContent;
      placeholder.replaceWith(script);
    }
    function ready() {
      if (stage !== 'menu' || shown('start')) send('ready');
      else requestAnimationFrame(ready);
    }
    requestAnimationFrame(ready);
  }
  document.addEventListener('DOMContentLoaded', () => requestAnimationFrame(launch), {once:true});
  function observe() {
    if (!request) return;
    const playing = choices.some(shown);
    if (request === 'play' && playing && !shown('start') && !shown('replay')) {
      stage = stage === 'finished' ? 'restarted' : 'started';
    } else if (request === 'end' && !playing && shown('replay') && !shown('start')) {
      stage = 'finished';
    } else return;
    request = '';
    send(stage);
  }
  function follow(target) {
    request = target;
    clearTimeout(timer);
    let remaining = 45;
    function check() {
      observe();
      if (request && --remaining) timer = setTimeout(check, 60);
    }
    timer = setTimeout(check, 0);
  }
  function input(id) {
    observe();
    if ((stage === 'menu' && id === 'start' || stage === 'finished' && id === 'replay') && shown(id)) {
      follow('play');
    } else if (choices.includes(id) && shown(id)) {
      if (stage === 'started') {
        stage = 'played';
        send(stage);
      }
      if (stage === 'played') follow('end');
      else if (stage === 'restarted') {
        stage = 'continued';
        send(stage);
      }
    }
  }
  addEventListener('keydown', event => {
    if (!event.isTrusted || event.repeat || event.isComposing || event.altKey || event.ctrlKey || event.metaKey) return;
    if (event.key === 'Enter') input(shown('replay') ? 'replay' : 'start');
    if (/^(Digit|Numpad)[123]$/.test(event.code) && event.key === event.code.slice(-1)) input('k' + event.key);
  }, true);
  addEventListener('click', event => {
    if (event.isTrusted && event.button === 0 && event.target instanceof Element) {
      input(event.target.closest('button:enabled')?.id);
    }
  }, true);
})();
