// WebAudio 合成的全部声音：不依赖音频文件，首次交互后启用；任何一步失败都静音继续。
// 总线：音效 / 环境 / 音乐 → 主音量 → 压缩限幅 → 输出；音效另有一路进卷积混响。
const PENTATONIC = [220, 261.63, 293.66, 329.63, 392, 440, 523.25, 587.33, 659.25, 783.99];
const STEP_KITS = {
  grass: [{ type: 'bandpass', freq: 1500, q: 0.9, decay: 0.12, gain: 0.2 }, { type: 'bandpass', freq: 2100, q: 0.7, decay: 0.1, gain: 0.17 },
    { type: 'bandpass', freq: 1250, q: 1.1, decay: 0.14, gain: 0.2 }, { type: 'highpass', freq: 1800, q: 0.5, decay: 0.09, gain: 0.12 }],
  dirt: [{ type: 'lowpass', freq: 820, q: 0.8, decay: 0.09, gain: 0.34 }, { type: 'lowpass', freq: 640, q: 1, decay: 0.11, gain: 0.36 },
    { type: 'bandpass', freq: 520, q: 0.8, decay: 0.08, gain: 0.34 }],
  ash: [{ type: 'highpass', freq: 2600, q: 0.6, decay: 0.07, gain: 0.16 }, { type: 'bandpass', freq: 3200, q: 1.4, decay: 0.06, gain: 0.2 },
    { type: 'highpass', freq: 3400, q: 0.5, decay: 0.09, gain: 0.13 }],
};

export function createAudio(settings) {
  let ctx = null, master, sfx, ambient, music, reverb, noise, chargeNodes = null, fireGain = null;
  let fireLevel = 0, birdIn = 3, noteIn = 1, lastStep = -1;
  const ready = () => ctx && ctx.state === 'running';
  const now = () => ctx.currentTime;
  const safe = play => (...args) => { if (!ready() || !settings.sound) return; try { play(...args); } catch { /* 声音失败不影响游戏 */ } };

  function build() {
    const Context = window.AudioContext || window.webkitAudioContext;
    ctx = new Context();
    const gain = (value, to) => { const node = ctx.createGain(); node.gain.value = value; node.connect(to); return node; };
    const limiter = ctx.createDynamicsCompressor();
    Object.assign(limiter.threshold, { value: -10 }); Object.assign(limiter.ratio, { value: 9 });
    Object.assign(limiter.attack, { value: 0.003 }); Object.assign(limiter.release, { value: 0.18 });
    limiter.connect(ctx.destination);
    master = gain(0.9, limiter);
    sfx = gain(1, master); ambient = gain(0.8, master); music = gain(settings.music ? 0.55 : 0, master);
    const rate = ctx.sampleRate;
    noise = ctx.createBuffer(1, rate * 2, rate);
    const samples = noise.getChannelData(0);
    for (let i = 0; i < samples.length; i++) samples[i] = Math.random() * 2 - 1;
    // 混响的脉冲响应：指数衰减的噪声。
    const impulse = ctx.createBuffer(2, rate * 2.4, rate);
    for (let c = 0; c < 2; c++) {
      const channel = impulse.getChannelData(c);
      for (let i = 0; i < channel.length; i++) channel[i] = (Math.random() * 2 - 1) * Math.exp(-i / rate * 2.6);
    }
    reverb = ctx.createConvolver();
    reverb.buffer = impulse;
    reverb.connect(gain(0.32, master));
    // 环境底噪：低通噪声当风声，滤波频率缓慢起伏。
    const wind = ctx.createBufferSource();
    wind.buffer = noise; wind.loop = true;
    const windFilter = ctx.createBiquadFilter();
    windFilter.type = 'lowpass'; windFilter.frequency.value = 420;
    const drift = ctx.createOscillator(), depth = ctx.createGain();
    drift.frequency.value = 0.09; depth.gain.value = 190;
    drift.connect(depth).connect(windFilter.frequency);
    wind.connect(windFilter).connect(gain(0.085, ambient));
    wind.start(); drift.start();
    // 燃烧底噪，音量跟随火势。
    const roar = ctx.createBufferSource();
    roar.buffer = noise; roar.loop = true; roar.playbackRate.value = 0.6;
    const roarFilter = ctx.createBiquadFilter();
    roarFilter.type = 'bandpass'; roarFilter.frequency.value = 520; roarFilter.Q.value = 0.5;
    fireGain = gain(0, sfx);
    roar.connect(roarFilter).connect(fireGain);
    roar.start();
  }

  // 一段经过滤波的噪声：脚步、爆炸、风声的基础。
  function burst({ type = 'bandpass', freq = 1000, to, q = 1, attack = 0.004, decay = 0.2, gain = 0.3, rate = 1, pan = 0, wet = 0, at = 0 }) {
    const start = now() + at, source = ctx.createBufferSource(), filter = ctx.createBiquadFilter(), envelope = ctx.createGain();
    source.buffer = noise; source.playbackRate.value = rate;
    filter.type = type; filter.Q.value = q;
    filter.frequency.setValueAtTime(freq, start);
    if (to) filter.frequency.exponentialRampToValueAtTime(to, start + attack + decay);
    envelope.gain.setValueAtTime(0.0001, start);
    envelope.gain.exponentialRampToValueAtTime(gain, start + attack);
    envelope.gain.exponentialRampToValueAtTime(0.0001, start + attack + decay);
    const panner = ctx.createStereoPanner();
    panner.pan.value = pan;
    source.connect(filter).connect(envelope).connect(panner).connect(sfx);
    if (wet) { const send = ctx.createGain(); send.gain.value = wet; panner.connect(send).connect(reverb); }
    source.start(start, Math.random() * 1.2);
    source.stop(start + attack + decay + 0.05);
  }
  function tone({ freq, to, type = 'sine', attack = 0.005, decay = 0.3, gain = 0.2, wet = 0, at = 0, bus = sfx, pan = 0 }) {
    const start = now() + at, osc = ctx.createOscillator(), envelope = ctx.createGain(), panner = ctx.createStereoPanner();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, start);
    if (to) osc.frequency.exponentialRampToValueAtTime(to, start + attack + decay);
    envelope.gain.setValueAtTime(0.0001, start);
    envelope.gain.exponentialRampToValueAtTime(gain, start + attack);
    envelope.gain.exponentialRampToValueAtTime(0.0001, start + attack + decay);
    panner.pan.value = pan;
    osc.connect(envelope).connect(panner).connect(bus);
    if (wet) { const send = ctx.createGain(); send.gain.value = wet; panner.connect(send).connect(reverb); }
    osc.start(start);
    osc.stop(start + attack + decay + 0.05);
  }
  const near = distance => 1 / (1 + (distance / 14) ** 2);   // 距离衰减

  const api = {
    // 浏览器要求用户交互后才能出声；重复调用无害。
    unlock() {
      try {
        if (!ctx) build();
        if (ctx.state === 'suspended') ctx.resume();
      } catch { ctx = null; }
    },
    suspend() { try { if (ctx?.state === 'running') ctx.suspend(); } catch { /* 忽略 */ } },
    resume() { try { if (ctx?.state === 'suspended') ctx.resume(); } catch { /* 忽略 */ } },
    applySettings() {
      if (!ctx) return;
      master.gain.setTargetAtTime(settings.sound ? 0.9 : 0, now(), 0.05);
      music.gain.setTargetAtTime(settings.music ? 0.55 : 0, now(), 0.3);
    },
    step: safe((surface, running) => {
      const kit = STEP_KITS[surface] ?? STEP_KITS.grass;
      let pick = Math.floor(Math.random() * kit.length);
      if (pick === lastStep) pick = (pick + 1) % kit.length;   // 不连续重复同一个变体
      lastStep = pick;
      burst({ ...kit[pick], rate: 0.88 + Math.random() * 0.26, gain: kit[pick].gain * (running ? 1.25 : 1), pan: (Math.random() - 0.5) * 0.3 });
      if (surface !== 'ash') burst({ type: 'lowpass', freq: 150, decay: 0.07, gain: running ? 0.22 : 0.14 });
    }),
    land: safe(() => { burst({ type: 'lowpass', freq: 240, decay: 0.16, gain: 0.4 }); burst({ type: 'bandpass', freq: 1300, decay: 0.16, gain: 0.16 }); }),
    // 蓄力声持续存在，按帧更新；amount 为 0 时淡出。
    charge(amount) {
      if (!ready() || !settings.sound) return;
      try {
        if (!chargeNodes) {
          const source = ctx.createBufferSource(), filter = ctx.createBiquadFilter(), level = ctx.createGain(), hum = ctx.createOscillator(), humLevel = ctx.createGain();
          source.buffer = noise; source.loop = true;
          filter.type = 'bandpass'; filter.Q.value = 2.2;
          level.gain.value = 0; humLevel.gain.value = 0; hum.type = 'triangle';
          source.connect(filter).connect(level).connect(sfx);
          hum.connect(humLevel).connect(sfx);
          source.start(); hum.start();
          chargeNodes = { filter, level, hum, humLevel };
        }
        const t = now();
        chargeNodes.filter.frequency.setTargetAtTime(350 + amount * 1700, t, 0.04);
        chargeNodes.level.gain.setTargetAtTime(amount > 0 ? 0.05 + amount * 0.16 : 0, t, 0.04);
        chargeNodes.hum.frequency.setTargetAtTime(110 + amount * 190, t, 0.04);
        chargeNodes.humLevel.gain.setTargetAtTime(amount > 0 ? 0.03 + amount * 0.06 : 0, t, 0.04);
      } catch { /* 忽略 */ }
    },
    fireball: safe(power => {
      burst({ type: 'bandpass', freq: 950, to: 220, q: 0.8, decay: 0.42, gain: 0.3 + power * 0.25 });
      tone({ freq: 190, to: 70, type: 'triangle', decay: 0.34, gain: 0.2 });
    }),
    explosion: safe((power, distance) => {
      const level = near(distance) * (0.5 + power * 0.6), pan = Math.random() * 0.5 - 0.25;
      burst({ type: 'lowpass', freq: 1500, to: 70, q: 0.6, decay: 1 + power * 0.6, gain: 0.85 * level, rate: 0.7, wet: 0.5, pan });
      burst({ type: 'highpass', freq: 2200, decay: 0.12, gain: 0.3 * level, pan });
      tone({ freq: 95, to: 30, decay: 0.75, gain: 0.7 * level });
    }),
    thunder: safe(distance => {
      const level = near(distance * 0.6);
      burst({ type: 'highpass', freq: 3000, decay: 0.07, gain: 0.6 * level, wet: 0.6 });
      burst({ type: 'bandpass', freq: 900, to: 180, q: 0.5, decay: 0.5, gain: 0.55 * level, wet: 0.7, at: 0.02 });
      burst({ type: 'lowpass', freq: 220, to: 50, decay: 2.2, gain: 0.7 * level, rate: 0.5, wet: 0.5, at: 0.06 });
      tone({ freq: 70, to: 28, decay: 1.2, gain: 0.5 * level, at: 0.03 });
    }),
    gust: safe(() => {
      burst({ type: 'bandpass', freq: 380, to: 1700, q: 1.3, attack: 0.12, decay: 0.5, gain: 0.42 });
      burst({ type: 'bandpass', freq: 1500, to: 320, q: 0.9, attack: 0.05, decay: 0.8, gain: 0.26, at: 0.3, wet: 0.2 });
    }),
    growth: safe(() => {
      [4, 5, 6, 8, 9].forEach((note, i) => tone({ freq: PENTATONIC[note] * 2, type: 'triangle', decay: 0.7, gain: 0.09, wet: 0.5, at: i * 0.07 }));
      burst({ type: 'highpass', freq: 5000, attack: 0.2, decay: 0.7, gain: 0.05 });
    }),
    lantern: safe(index => {
      const root = PENTATONIC[5 + index % 5];
      for (const [ratio, level] of [[1, 0.22], [2, 0.12], [2.99, 0.07], [4.2, 0.04]]) tone({ freq: root * ratio, decay: 1.8, gain: level, wet: 0.7 });
    }),
    fizzle: safe(() => tone({ freq: 240, to: 150, type: 'triangle', decay: 0.12, gain: 0.08 })),
    select: safe(index => tone({ freq: PENTATONIC[3 + index], type: 'triangle', decay: 0.12, gain: 0.1 })),
    ui: safe(kind => kind === 'move' ? tone({ freq: 520, decay: 0.05, gain: 0.05 })
      : (tone({ freq: 660, decay: 0.09, gain: 0.1 }), tone({ freq: 990, decay: 0.12, gain: 0.06, at: 0.05 }))),
    win: safe(() => [3, 5, 6, 8, 9].forEach((note, i) => tone({ freq: PENTATONIC[note] * 2, type: 'triangle', decay: 1.1, gain: 0.14, wet: 0.6, at: i * 0.13 }))),
    lose: safe(() => [6, 5, 3, 1].forEach((note, i) => tone({ freq: PENTATONIC[note], type: 'triangle', decay: 0.9, gain: 0.14, wet: 0.5, at: i * 0.2 }))),
    setFire(level) { fireLevel = level; },
    // 每帧调用：火势底噪与噼啪声、鸟鸣、生成式竖琴。
    update(dt) {
      if (!ready()) return;
      try {
        fireGain.gain.setTargetAtTime(settings.sound ? Math.min(0.3, fireLevel * 0.3) : 0, now(), 0.2);
        if (!settings.sound) return;
        if (fireLevel > 0 && Math.random() < dt * (4 + fireLevel * 22)) {
          burst({ type: 'highpass', freq: 2400 + Math.random() * 3000, decay: 0.02 + Math.random() * 0.03, gain: 0.05 + fireLevel * 0.1, pan: Math.random() - 0.5 });
        }
        birdIn -= dt;
        if (birdIn <= 0) {
          birdIn = 2.5 + Math.random() * 6;
          const pan = Math.random() * 1.6 - 0.8, base = 2300 + Math.random() * 1700, notes = 2 + Math.floor(Math.random() * 4);
          for (let i = 0; i < notes; i++) {
            tone({ freq: base * (1 + Math.random() * 0.25), to: base * (0.85 + Math.random() * 0.5), decay: 0.07 + Math.random() * 0.06, gain: 0.035, at: i * 0.13, bus: ambient, pan, wet: 0.3 });
          }
        }
        noteIn -= dt;
        if (noteIn <= 0 && settings.music) {
          noteIn = [0.48, 0.48, 0.96, 1.44][Math.floor(Math.random() * 4)];
          const note = PENTATONIC[Math.floor(Math.random() * 8)];
          tone({ freq: note, type: 'triangle', decay: 2.2, gain: 0.085, wet: 0.8, bus: music, pan: Math.random() * 0.8 - 0.4 });
          if (Math.random() < 0.3) tone({ freq: note * 1.5, type: 'sine', decay: 2.6, gain: 0.045, wet: 0.8, bus: music, at: 0.24 });
          if (Math.random() < 0.18) tone({ freq: note / 2, type: 'sine', attack: 0.4, decay: 3.2, gain: 0.06, bus: music });
        }
      } catch { /* 忽略 */ }
    },
  };
  return api;
}
