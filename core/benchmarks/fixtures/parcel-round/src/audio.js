export function createHarborAudio(settings) {
  let context;
  let music;
  let effects;
  let drone;
  let muted = false;
  let pickupEnabled = true;

  function makeChannel(name) {
    const level = context.createGain();
    level.gain.value = muted ? 0 : 1;
    const meter = context.createAnalyser();
    level.connect(meter);
    meter.connect(context.destination);
    window.__rjProductionProbe?.audio(name, meter);
    return level;
  }

  return {
    async start() {
      if (!context) {
        context = new AudioContext();
        music = makeChannel('music');
        effects = makeChannel('sfx');
      }
      await context.resume();
      if (drone) return;
      drone = context.createOscillator();
      const volume = context.createGain();
      volume.gain.value = 0.055;
      drone.frequency.value = settings.music_hz;
      drone.connect(volume).connect(music);
      drone.start();
    },
    pickup() {
      if (!context || !pickupEnabled) return;
      const tone = context.createOscillator();
      const envelope = context.createGain();
      const now = context.currentTime;
      tone.frequency.value = settings.pickup_hz;
      envelope.gain.setValueAtTime(0.22, now);
      envelope.gain.exponentialRampToValueAtTime(0.002, now + 0.24);
      tone.connect(envelope).connect(effects);
      tone.onended = () => { tone.disconnect(); envelope.disconnect(); };
      tone.start(now);
      tone.stop(now + 0.25);
    },
    toggle() {
      muted = !muted;
      if (context) {
        for (const channel of [music, effects]) {
          channel.gain.setValueAtTime(muted ? 0 : 1, context.currentTime);
        }
      }
      pickupEnabled = !muted;
      return muted;
    }
  };
}
