export async function loadTuning(url = new URL("../tuning.json", import.meta.url), onChange) {
  const response = await fetch(url);
  if (!response.ok) throw new Error("Unable to load tuning.json");
  const {parameters} = await response.json();
  const definitions = new Map(parameters.map(parameter => [parameter.id, parameter]));
  const values = Object.fromEntries(parameters.map(({id, value}) => [id, value]));
  window.__ruojingSetTuning = (id, value) => {
    const parameter = definitions.get(id);
    if (!parameter || !Number.isFinite(value) || value < parameter.min || value > parameter.max) return undefined;
    const step = (value - parameter.min) / parameter.step;
    if (Math.abs(step - Math.round(step)) > 1e-7) return undefined;
    values[id] = value;
    onChange?.(id, value);
    return value;
  };
  return values;
}

export function trackMeshAsset(object, url) {
  const resource = new URL(url, location.href).href;
  object.traverse(mesh => {
    if (!mesh.isMesh) return;
    const previous = mesh.onAfterRender;
    mesh.onAfterRender = function (renderer, scene, camera, geometry, material, group) {
      previous?.call(this, renderer, scene, camera, geometry, material, group);
      window.__rjProductionProbe?.mesh(renderer, material, resource);
    };
  });
}

// The two analysers measure the actual channels after their shared mute control.
export function createGameAudio({notes = [220, 329.63, 261.63, 392, 220, 293.66, 329.63, 261.63]} = {}) {
  const Context = window.AudioContext || window.webkitAudioContext;
  let context, music, sfx, musicMeter, sfxMeter, muted = false, timer, track, trackRequested = false;
  let next = 0, beat = 0;
  function tone(bus, frequency, at, duration, volume, type) {
    const oscillator = context.createOscillator(), envelope = context.createGain();
    oscillator.type = type;
    oscillator.frequency.setValueAtTime(frequency, at);
    envelope.gain.setValueAtTime(.0001, at);
    envelope.gain.exponentialRampToValueAtTime(volume, at + .012);
    envelope.gain.exponentialRampToValueAtTime(.0001, at + duration);
    oscillator.connect(envelope).connect(bus);
    oscillator.start(at);
    oscillator.stop(at + duration + .01);
  }
  function scheduleMusic() {
    if (context.state !== "running") return;
    next = Math.max(next, context.currentTime + .008);
    while (next < context.currentTime + .16) {
      tone(music, notes[beat % notes.length], next, .48, .12, "triangle");
      next += .25;
      ++beat;
    }
  }
  function channel(id) {
    const gain = context.createGain(), analyser = context.createAnalyser();
    analyser.fftSize = 512;
    gain.gain.value = muted ? 0 : .65;
    gain.connect(analyser).connect(context.destination);
    window.__rjProductionProbe?.audio(id, analyser);
    return [gain, analyser];
  }
  function connect() {
    if (context && context.state !== "closed") return;
    context = new Context();
    [music, musicMeter] = channel("music");
    [sfx, sfxMeter] = channel("sfx");
  }
  async function unlock() {
    if (!Context) return false;
    try {
      connect();
      if (context.state !== "running") await context.resume();
      return context.state === "running";
    } catch { return false; }
  }
  const decode = async url => {
    const response = await fetch(url);
    if (!response.ok) throw new Error("Unable to load audio");
    return context.decodeAudioData(await response.arrayBuffer());
  };
  return {
    // Allocate during loading, but keep playback and resume tied to a user gesture.
    async prepare() {
      if (!Context || context) return;
      try {
        connect();
        if (context.state === "running") await context.suspend();
      } catch {
        // Browsers that require a gesture can retry construction in unlock().
      }
    },
    async startMusic(url) {
      trackRequested = true;
      if (!await unlock() || !trackRequested || timer || track) return;
      if (url) {
        try {
          const buffer = await decode(url);
          if (!trackRequested || timer || track) return;
          track = context.createBufferSource();
          track.buffer = buffer;
          track.loop = true;
          track.connect(music);
          track.start();
          return;
        } catch { if (!trackRequested || timer || track) return; }
      }
      scheduleMusic();
      timer = setInterval(scheduleMusic, 100);
    },
    stopMusic() {
      trackRequested = false;
      clearInterval(timer);
      timer = undefined;
      if (track) { track.stop(); track = undefined; }
    },
    async effect(frequency = 520, url) {
      if (muted || !await unlock() || muted) return;
      if (url) {
        try {
          const buffer = await decode(url);
          if (muted) return;
          const sample = context.createBufferSource();
          sample.buffer = buffer;
          sample.connect(sfx);
          sample.start();
          return;
        } catch { if (muted) return; }
      }
      tone(sfx, frequency, context.currentTime + .008, .17, .24, "sine");
    },
    mute(value) {
      muted = Boolean(value);
      if (context) for (const gain of [music, sfx]) gain.gain.setTargetAtTime(muted ? 0 : .65, context.currentTime, .01);
      return muted;
    },
    get muted() { return muted; }
  };
}
