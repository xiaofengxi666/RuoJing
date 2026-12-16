// WebAudio instruments. Frequencies are Hz and all scheduling uses the audio clock.
const moods = {
  arcade:  {root: 220, chords: [0, 5, 7, 2], third: 4, tune: [0, 7, 12, 4, 9, 7, 4, 2]},
  tense:   {root: 147, chords: [0, 1, 5, 7], third: 3, tune: [0, 3, 1, 7, 6, 3, 7, 1]},
  cozy:    {root: 196, chords: [0, 5, 2, 7], third: 4, tune: [4, 7, 9, 7, 2, 4, 7, 0]},
  mystery: {root: 165, chords: [0, 3, 8, 5], third: 3, tune: [0, 7, 10, 3, 14, 7, 3, 0]},
};

// Wave, initial pitch, final pitch, release length, noise layer.
const presets = {
  jump: ["triangle", 260, 620, .16, 0], land: ["sine", 140, 66, .13, .12],
  hit: ["triangle", 195, 70, .14, .24], explode: ["sawtooth", 115, 32, .38, .55],
  coin: ["sine", 690, 1380, .19, 0], powerup: ["triangle", 340, 1150, .32, 0],
  click: ["sine", 480, 390, .09, 0], error: ["square", 210, 128, .16, 0],
  win: ["triangle", 494, 988, .36, 0], lose: ["triangle", 300, 90, .4, .04],
  dash: ["sawtooth", 300, 118, .18, .18], step: ["sine", 105, 58, .08, .1],
};

export function createSynthAudio({mood = "arcade", tempo = 112, masterGain = .7} = {}) {
  const score = moods[mood] ?? moods.arcade;
  const beat = 60 / Math.min(230, Math.max(40, tempo));
  const volume = Math.max(0, Math.min(1, masterGain));
  const samples = new Map(), musicVoices = new Set();
  let ctx, music, sfx, noise, timer, startRequest, generation = 0, disposed = false;
  let preparation, muted = false, nextBeat = 0, step = 0, intensity = .5;

  function connect() {
    if (disposed) return false;
    if (ctx) return true;
    const Context = globalThis.AudioContext || globalThis.webkitAudioContext;
    if (!Context) return false;
    try {
      const started = globalThis.__rjProductionProbe && performance.now();
      ctx = new Context();
      if (typeof started === "number") {
        try { performance.measure("ruojing.synth.context", {start: started}); } catch {}
      }
      const compressor = ctx.createDynamicsCompressor();
      compressor.threshold.value = -14;
      compressor.ratio.value = 5;
      compressor.connect(ctx.destination);
      function channel(id) {
        const gain = ctx.createGain(), analyser = ctx.createAnalyser();
        gain.gain.value = muted ? 0 : volume;
        analyser.fftSize = 512;
        gain.connect(analyser).connect(compressor);
        globalThis.__rjProductionProbe?.audio(id, analyser);
        return gain;
      }
      music = channel("music");
      sfx = channel("sfx");
      return true;
    } catch {
      if (ctx && ctx.state !== "closed") void ctx.close().catch(() => {});
      ctx = music = sfx = undefined;
      return false;
    }
  }

  async function prepare() {
    if (disposed || muted) return false;
    if (ctx) return preparation ?? true;
    if (!connect()) return false;
    try {
      preparation = ctx.suspend().then(() => !disposed, () => false);
      return await preparation;
    } catch { return false; }
    finally { preparation = undefined; }
  }

  async function unlock() {
    if (!connect()) return false;
    if (preparation || ctx.state !== "running") {
      try { await ctx.resume(); } catch { return false; }
    }
    return !disposed && ctx.state === "running";
  }

  function route(source, nodes, bus, when, end) {
    let tail = source;
    for (const node of nodes) { tail.connect(node); tail = node; }
    tail.connect(bus);
    if (bus === music) musicVoices.add(source);
    source.onended = () => {
      musicVoices.delete(source);
      source.disconnect();
      for (const node of nodes) node.disconnect();
    };
    source.start(when);
    if (end !== undefined) source.stop(end);
  }

  function envelope(when, length, level) {
    const gain = ctx.createGain();
    const attack = Math.min(.012, length * .15);
    gain.gain.setValueAtTime(.0001, when);
    gain.gain.exponentialRampToValueAtTime(Math.max(.0002, level), when + attack);
    gain.gain.exponentialRampToValueAtTime(Math.max(.00015, level * .55), when + length * .45);
    gain.gain.exponentialRampToValueAtTime(.0001, when + length);
    return gain;
  }

  function tone(bus, wave, from, to, when, length, level) {
    const osc = ctx.createOscillator();
    osc.type = wave;
    osc.frequency.setValueAtTime(from, when);
    osc.frequency.exponentialRampToValueAtTime(to, when + length);
    route(osc, [envelope(when, length, level)], bus, when, when + length + .01);
  }

  function percussion(when, length, level) {
    if (!noise) {
      noise = ctx.createBuffer(1, Math.ceil(ctx.sampleRate * .5), ctx.sampleRate);
      const values = noise.getChannelData(0);
      for (let i = 0; i < values.length; i++) values[i] = Math.random() * 2 - 1;
    }
    const source = ctx.createBufferSource(), filter = ctx.createBiquadFilter();
    source.buffer = noise;
    filter.type = "lowpass";
    filter.frequency.setValueAtTime(2200, when);
    filter.frequency.exponentialRampToValueAtTime(140, when + length);
    route(source, [filter, envelope(when, length, level)], sfx, when, when + length);
  }

  function schedule() {
    if (ctx.state !== "running") return;
    nextBeat = Math.max(nextBeat, ctx.currentTime + .008);
    while (nextBeat < ctx.currentTime + .16) {
      const bar = Math.floor(step / 8);
      const root = score.root * 2 ** (score.chords[bar % score.chords.length] / 12);
      if (step % 2 === 0) tone(music, "sine", root / 2, root / 2, nextBeat, beat * 1.03, .13);
      if (step % 8 === 0) {
        for (const interval of [0, score.third, 7]) {
          const pitch = root * 2 ** (interval / 12);
          tone(music, "sine", pitch, pitch, nextBeat, beat * 4.1, .06);
        }
      }
      if (step % 2 === 0 || intensity > .6) {
        const pitch = root * 2 ** (score.tune[(step + bar) % 8] / 12);
        tone(music, "triangle", pitch * 2, pitch * 2, nextBeat, beat * .72, .035 + .055 * intensity);
      }
      nextBeat += beat / 2;
      step++;
    }
  }

  function decode(url) {
    if (!samples.has(url)) {
      const task = fetch(url).then(response => {
        if (!response.ok) throw new Error("Unable to load audio");
        return response.arrayBuffer();
      }).then(bytes => ctx.decodeAudioData(bytes)).catch(error => { samples.delete(url); throw error; });
      samples.set(url, task);
    }
    return samples.get(url);
  }

  function stopMusic() {
    generation++;
    startRequest = undefined;
    clearInterval(timer);
    timer = undefined;
    for (const source of musicVoices) source.stop();
    musicVoices.clear();
  }

  async function play(preset = "click", {pitch = 1, volume: level = 1, url} = {}) {
    if (muted || level <= 0 || !await unlock() || muted || disposed) return;
    const scale = Math.min(2, Math.max(.25, pitch)) * (.92 + Math.random() * .16);
    level = Math.min(1, level);
    if (url) {
      try {
        const buffer = await decode(url);
        if (muted || disposed) return;
        const source = ctx.createBufferSource(), gain = ctx.createGain();
        source.buffer = buffer;
        source.playbackRate.value = scale;
        gain.gain.value = level;
        route(source, [gain], sfx, ctx.currentTime);
        return;
      } catch { if (muted || disposed) return; }
    }
    const [wave, from, to, length, noiseLevel] = typeof preset === "number"
      ? ["sine", Math.max(20, preset), Math.max(20, preset), .17, 0] : presets[preset] ?? presets.click;
    const when = ctx.currentTime + .005;
    tone(sfx, wave, from * scale, to * scale, when, length, .24 * level);
    if (noiseLevel) percussion(when, length, noiseLevel * level);
  }

  return {
    startMusic(input) {
      if (startRequest || disposed) return startRequest;
      const id = ++generation;
      const url = typeof input === "string" || input instanceof URL ? input : input?.url;
      startRequest = (async () => {
        if (!await unlock()) { if (id === generation) startRequest = undefined; return; }
        if (id !== generation) return;
        if (url) {
          try {
            const buffer = await decode(url);
            if (id !== generation) return;
            const source = ctx.createBufferSource();
            source.buffer = buffer;
            source.loop = true;
            route(source, [], music, ctx.currentTime);
            return;
          } catch { if (id !== generation) return; }
        }
        nextBeat = ctx.currentTime; step = 0;
        schedule();
        timer = setInterval(schedule, 90);
      })();
      return startRequest;
    },
    prepare, stopMusic, play,
    effect(frequencyOrPreset = "click", url) { return play(frequencyOrPreset, {url}); },
    setIntensity(level = .5) { intensity = Math.max(0, Math.min(1, level)); },
    mute(value) {
      muted = Boolean(value);
      if (ctx && !disposed) for (const bus of [music, sfx]) {
        bus.gain.cancelScheduledValues(ctx.currentTime);
        bus.gain.setTargetAtTime(muted ? 0 : volume, ctx.currentTime, .006);
      }
      return muted;
    },
    get muted() { return muted; },
    suspendForEdit() {
      if (!ctx || disposed || ctx.state !== "running") return;
      const stopped = ctx.suspend().then(() => true, () => false);
      return () => { void stopped.then(ok => {
        if (ok && !disposed && ctx.state === "suspended") return ctx.resume();
      }).catch(() => {}); };
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      stopMusic(); samples.clear();
      if (ctx && ctx.state !== "closed") void ctx.close().catch(() => {});
    },
  };
}
