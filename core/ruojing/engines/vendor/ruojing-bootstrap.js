import {loadTuning} from "./ruojing-production.js";
import {createSynthAudio} from "./ruojing-synth.js";
import {createCoPlay} from "./ruojing-coplay.js";

export async function bootstrapGame({inspect, selfTests, onTuning, onSuspend, onPauseForEdit, audioOptions, init} = {}) {
  if (typeof inspect !== "function" || typeof init !== "function") throw Error("bootstrapGame needs inspect and init");
  const audio = createSynthAudio(audioOptions);
  const listeners = new AbortController();
  let cleanup, setter, disposed = false, suspended = false;
  window.__ruojingReady = false;
  function snapshot() {
    const state = inspect();
    if (!state || typeof state !== "object" || Array.isArray(state) || "overflow" in state) return state;
    return {...state, overflow: document.documentElement.scrollWidth > window.innerWidth + 1};
  }
  function suspend() {
    if (!suspended) onSuspend?.();
    suspended = true;
  }
  function resumeFocus() { if (!document.hidden && document.hasFocus()) suspended = false; }
  function dispose() {
    if (disposed) return;
    disposed = true;
    listeners.abort();
    audio.dispose();
    if (setter && window.__ruojingSetTuning === setter) delete window.__ruojingSetTuning;
    if (window.__ruojingInspect === snapshot) {
      delete window.__ruojingInspect;
      window.__ruojingReady = false;
    }
    if (selfTests && window.__ruojingSelfTests === selfTests) delete window.__ruojingSelfTests;
    if (typeof cleanup === "function") cleanup();
  }
  try {
    const tuning = await loadTuning(undefined, onTuning);
    setter = window.__ruojingSetTuning;
    const rule = createCoPlay({signal: listeners.signal, audio, onPauseForEdit});
    cleanup = await init({tuning, audio, rule});
    window.__ruojingInspect = snapshot;
    if (selfTests) window.__ruojingSelfTests = selfTests;
    document.addEventListener("visibilitychange", () => document.hidden ? suspend() : resumeFocus(), {signal: listeners.signal});
    window.addEventListener("blur", suspend, {signal: listeners.signal});
    window.addEventListener("focus", resumeFocus, {signal: listeners.signal});
    window.__ruojingReady = true;
    window.__rjProductionProbe?.coPlayReady?.();
    if (window.__rjProductionProbe) performance.mark("ruojing.bootstrap.ready");
    return {tuning, audio, dispose};
  } catch (error) {
    dispose();
    throw error;
  }
}
