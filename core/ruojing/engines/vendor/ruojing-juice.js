// dt and effect lifetimes are in seconds. Apply the camera offset to the view only.
function spring(initial = 1, {stiffness = 260, damping = 18} = {}) {
  return {
    value: initial, target: initial, velocity: 0,
    impulse(speed) { this.velocity += speed; },
    update(dt) {
      let remaining = Math.min(Math.max(0, dt), .25);
      while (remaining > 0) {
        const step = Math.min(remaining, 1 / 120);
        this.velocity += ((this.target - this.value) * stiffness - this.velocity * damping) * step;
        this.value += this.velocity * step;
        remaining -= step;
      }
      return this.value;
    },
  };
}

function createActionBuffer({coyoteSec = .11, bufferSec = .12} = {}) {
  let grace = 0, buffered = 0, spent = false, onGround = false;
  return {
    update(dt, grounded) {
      if (grounded && !onGround) spent = false;
      onGround = grounded;
      grace = grounded ? coyoteSec : Math.max(0, grace - dt);
      buffered = Math.max(0, buffered - dt);
    },
    press() { buffered = bufferSec; },
    consume() {
      if (spent || (!onGround && grace <= 0) || buffered <= 0) return false;
      spent = true;
      buffered = 0;
      return true;
    },
    reset() { grace = buffered = 0; spent = onGround = false; },
  };
}

function pool(capacity) {
  const slots = Array.from({length: Math.min(4096, Math.max(0, capacity | 0))}, () => ({life: 0}));
  let next = 0;
  return {
    slots,
    put(values) {
      if (!slots.length) return;
      Object.assign(slots[next], values);
      next = (next + 1) % slots.length;
    },
    clear() {
      for (const slot of slots) slot.life = 0;
      next = 0;
    },
  };
}

export function createJuice({maxParticles = 240, maxPopups = 32,
    reducedMotion = globalThis.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false} = {}) {
  const particles = pool(maxParticles), popups = pool(maxPopups);
  let freeze = 0, trauma = 0, clock = 0, flashTime = 0, flashLength = 0, flashColor = "";
  let nextAccent = 0, particleSeed = 1;
  function particleRandom() {
    particleSeed = Math.imul(particleSeed, 1664525) + 1013904223 >>> 0;
    return particleSeed / 4294967296;
  }
  const effects = {
    spring, createActionBuffer,
    hitstop(seconds = .05) { freeze = Math.max(freeze, Math.min(.25, seconds)); },
    consumeDt(rawDt) {
      const dt = Math.max(0, rawDt);
      const skipped = Math.min(dt, freeze);
      freeze -= skipped;
      return dt - skipped;
    },
    shake(amount = .35) { if (!reducedMotion) trauma = Math.min(1, trauma + Math.max(0, amount)); },
    cameraOffset() {
      const amplitude = trauma * trauma;
      return {x: 12 * amplitude * Math.sin(clock * 51), y: 8 * amplitude * Math.sin(clock * 67),
              angle: .045 * amplitude * Math.sin(clock * 37)};
    },
    impact(x, y, {tier = "hit", color = "#ffd166", text = "", pausePose = false} = {}) {
      const strong = tier === "finish";
      const accent = !reducedMotion && (strong || tier === "hit") && clock >= nextAccent;
      if (accent) {
        nextAccent = clock + (strong ? .18 : .12);
        effects.shake(strong ? .48 : .25);
        if (pausePose) effects.hitstop(strong ? .055 : .028);
        effects.burst(x, y, {color, count: strong ? 14 : 6, speed: strong ? 160 : 95, random: particleRandom});
      }
      effects.burst(x, y, {preset: "ring", color, speed: reducedMotion ? 0 : accent ? 90 : 42, random: particleRandom});
      if (text) effects.popup(x, y, text, {color, size: strong ? 22 : 16, life: .55});
    },
    burst(x, y, {preset = "spark", color = "#ffd166", count = 14, speed = 180, random = Math.random} = {}) {
      const limit = Math.min(particles.slots.length, count, reducedMotion ? 3 : Infinity);
      for (let i = 0; i < (preset === "ring" ? Math.min(1, limit) : limit); i++) {
        const angle = random() * Math.PI * 2, v = (.35 + random() * .65) * speed;
        const duration = preset === "confetti" ? .65 + random() * .4 : .2 + random() * .22;
        particles.put({x, y, preset, color, life: duration, duration, radius: 1.5 + random() * 2,
          vx: preset === "ring" || preset === "trail" ? 0 : Math.cos(angle) * v,
          vy: preset === "confetti" ? -v : preset === "ring" || preset === "trail" ? 0 : Math.sin(angle) * v,
          gravity: preset === "confetti" ? 360 : preset === "spark" ? 145 : 0, speed});
      }
    },
    popup(x, y, text, {color = "#fff", size = 18, dy = -48, life = .7} = {}) {
      popups.put({x, y, text: String(text), color, size, dy: reducedMotion ? 0 : dy, life, duration: life});
    },
    flash(duration = .08, color = "rgba(255,255,255,.35)") {
      if (!reducedMotion) { flashTime = flashLength = Math.max(0, duration); flashColor = color; }
    },
    update(rawDt) {
      const dt = Math.max(0, rawDt);
      clock += dt;
      trauma = Math.max(0, trauma - dt * 1.8);
      flashTime = Math.max(0, flashTime - dt);
      for (const p of particles.slots) {
        if (p.life <= 0) continue;
        p.life -= dt;
        p.x += p.vx * dt; p.y += p.vy * dt;
        p.vy += p.gravity * dt;
      }
      for (const p of popups.slots) {
        if (p.life > 0) { p.life -= dt; p.y += p.dy * dt; }
      }
    },
    render(ctx) {
      ctx.save();
      for (const p of particles.slots) {
        if (p.life <= 0) continue;
        ctx.globalAlpha = p.life / p.duration;
        ctx.fillStyle = ctx.strokeStyle = p.color;
        ctx.beginPath();
        if (p.preset === "ring") {
          ctx.arc(p.x, p.y, p.radius + (p.duration - p.life) * p.speed, 0, Math.PI * 2);
          ctx.stroke();
        } else if (p.preset === "spark") {
          ctx.moveTo(p.x, p.y); ctx.lineTo(p.x - p.vx * .035, p.y - p.vy * .035);
          ctx.stroke();
        } else if (p.preset === "confetti") {
          ctx.fillRect(p.x, p.y, p.radius * 2, p.radius);
        } else {
          ctx.arc(p.x, p.y, p.radius * (p.preset === "trail" ? ctx.globalAlpha : 2 - ctx.globalAlpha), 0, Math.PI * 2);
          ctx.fill();
        }
      }
      ctx.textAlign = "center";
      for (const p of popups.slots) {
        if (p.life <= 0) continue;
        ctx.globalAlpha = Math.min(1, 3 * p.life / p.duration);
        ctx.fillStyle = p.color;
        ctx.font = "bold " + p.size + "px sans-serif";
        ctx.fillText(p.text, p.x, p.y);
      }
      if (flashTime > 0) {
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.globalAlpha = flashTime / flashLength;
        ctx.fillStyle = flashColor;
        ctx.fillRect(0, 0, ctx.canvas.width, ctx.canvas.height);
      }
      ctx.restore();
    },
    reset() { freeze = trauma = clock = flashTime = nextAccent = 0; particleSeed = 1; particles.clear(); popups.clear(); },
  };
  return effects;
}
