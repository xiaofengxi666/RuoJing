import {bootstrapGame} from "../vendor/ruojing-bootstrap.js";
import {createJuice} from "../vendor/ruojing-juice.js";
import {createGameUI} from "../vendor/ruojing-ui.js";

const fault = "";
const juice = createJuice({maxParticles: 3, maxPopups: 1, reducedMotion: true});
const impact = createJuice({reducedMotion: false});
const gameplayRandom = Math.random;
Math.random = () => { throw Error("impact consumed gameplay randomness"); };
impact.impact(40, 25, {tier: "tap", pausePose: true});
if (impact.consumeDt(.01) !== .01) throw Error("routine feedback froze the pose");
impact.impact(40, 25, {tier: "finish", pausePose: true});
if (impact.consumeDt(.055) !== 0) throw Error("missing finish accent");
impact.update(.055);
impact.impact(40, 25, {pausePose: true});
if (impact.consumeDt(.01) !== .01) throw Error("rapid hits extended the pause");
impact.reset();
impact.impact(40, 25, {pausePose: true});
if (impact.consumeDt(.028) !== 0) throw Error("reset did not clear the cooldown");
juice.impact(40, 25, {tier: "finish", pausePose: true});
juice.update(.01);
if (juice.consumeDt(.01) !== .01 || juice.cameraOffset().x !== 0) throw Error("reduced motion not respected");
Math.random = gameplayRandom;
juice.reset();
const canvas = document.querySelector("canvas");
const ctx = canvas.getContext("2d");
let parcels = 0, phase = "menu", ui, effects = true, tick;

await bootstrapGame({
  inspect: () => ({phase, parcels, css: getComputedStyle(document.querySelector(".rj-panel")).position}),
  async init({tuning, audio}) {
    if (navigator.maxTouchPoints) await audio.prepare();
    function start() {
      parcels = 0; phase = "playing"; ui.setHud({parcels});
      void audio.startMusic(); audio.setIntensity(.8);
    }
    ui = createGameUI({
      title: "送达", hud: [{id: "parcels", label: "包裹", value: 0}], controls: "lr",
      actions: [{id: "collect", label: "拾取", key: "KeyC"}, {id: "deliver", label: "送达", key: "KeyD"}],
      onStart: start, onRestart: start, onPause: paused => { phase = paused ? "paused" : "playing"; },
      onMuteToggle(value) {
        effects = !(fault === "no-restored-sfx" && !value);
        audio.mute(fault === "mute-leaks" ? false : value);
        return value;
      },
      onControlChange(input, id) {
        if (phase !== "playing" || !input.buttons[id]) return;
        if (id === "collect") {
          parcels++;
          ui.setHud({parcels});
          juice.impact(50, 50, {tier: "tap", text: String(parcels)});
          if (effects) void audio.play("coin");
        } else if (id === "deliver") {
          phase = "won";
          ui.showResult({won: true, title: "包裹送达", stats: [{label: "包裹", value: parcels}]});
        }
      },
    });
    function render() {
      ctx.fillStyle = "#15384a"; ctx.fillRect(0, 0, 160, 100);
      ctx.fillStyle = "#ffa735"; ctx.fillRect(10 + parcels * 4, 15, 40, 32);
      juice.update(.016); juice.render(ctx);
      tick = requestAnimationFrame(render);
    }
    render();
    return () => { cancelAnimationFrame(tick); ui.destroy(); juice.reset(); };
  },
});
