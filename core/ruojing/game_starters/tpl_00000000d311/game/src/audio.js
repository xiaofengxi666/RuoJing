export function courierAudio() {
  let context;
  let master;
  let music;
  let effects;
  let muted = true;
  let phrase = 0;
  let nextBeat = 0;
  const melody = [72, 76, 79, 81, 79, 76, 74, 71, 72, 76, 79, 84, 81, 79, 76, 74];
  const bass = [48, 53, 45, 55];

  function pluck(bus, pitch, time, length, gain, type = 'triangle') {
    const tone = context.createOscillator();
    const level = context.createGain();
    tone.type = type;
    tone.frequency.value = 440 * 2 ** ((pitch - 69) / 12);
    level.gain.setValueAtTime(0.001, time);
    level.gain.exponentialRampToValueAtTime(gain, time + .018);
    level.gain.exponentialRampToValueAtTime(0.001, time + length);
    tone.connect(level).connect(bus);
    tone.start(time);
    tone.stop(time + length + .01);
  }

  return {
    get enabled() { return !muted && context?.state === 'running'; },
    async toggle() {
      if (!context) {
        if (!globalThis.AudioContext) return false;
        context = new AudioContext();
        master = context.createGain();
        music = context.createGain();
        effects = context.createGain();
        master.gain.value = 0;
        music.gain.value = .55;
        effects.gain.value = .85;
        music.connect(master);
        effects.connect(master);
        master.connect(context.destination);
      }
      if (muted) {
        try { await context.resume(); } catch { return false; }
      }
      muted = !muted;
      master.gain.setTargetAtTime(muted ? 0 : .47, context.currentTime, .022);
      return !muted;
    },
    update(urgent) {
      if (muted || context?.state !== 'running' || document.hidden) return;
      const now = context.currentTime;
      if (now + .08 < nextBeat) return;
      const time = Math.max(now + .025, nextBeat);
      pluck(music, melody[phrase % 16], time, .43, .12);
      if (phrase % 4 === 0) pluck(music, bass[Math.floor(phrase / 4) % 4], time, .72, .18, 'sine');
      if (urgent) pluck(music, 84, time + .13, .16, .07, 'sine');
      phrase++;
      nextBeat = time + (urgent ? .29 : .46);
    },
    cue(event) {
      if (muted || context?.state !== 'running') return;
      const chords = {
        delivery: [72, 76, 81],
        clean: [69, 74, 81],
        skid: [52, 46],
        boost: [57, 69],
        won: [72, 76, 79, 84],
        lost: [67, 64, 60],
      };
      const notes = chords[event];
      if (!notes) return;
      const now = context.currentTime + .025;
      music.gain.cancelScheduledValues(now);
      music.gain.setTargetAtTime(.23, now, .04);
      music.gain.setTargetAtTime(.55, now + .28, .10);
      notes.forEach((pitch, index) => pluck(effects, pitch, now + index * .07, .24, .17));
    },
  };
}
