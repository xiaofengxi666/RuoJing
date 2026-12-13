"""Shared game and browser inputs for the audio repair regression and model benchmark."""
from ruojing.engines.web import VENDOR_DIR
from ruojing.game_production import SUPPORT

RESTORE = "effectsEnabled = !muted;"
BROKEN_RESTORE = "effectsEnabled = !muted && innerWidth >= 500;"
SOURCE = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
    <button id="start">开始</button><button id="collect">拾取</button><button id="toggle">静音</button>
    <output id="score">0</output><script type="module">
    import {createGameAudio} from './vendor/ruojing-production.js';
    const audio = createGameAudio();
    let count = 0, effectsEnabled = true;
    document.querySelector('#start').onclick = () => audio.startMusic();
    document.querySelector('#collect').onclick = () => {
      document.querySelector('#score').textContent = ++count;
      if (effectsEnabled) audio.effect(520);
    };
    document.querySelector('#toggle').onclick = event => {
      const muted = audio.mute(!audio.muted);
      effectsEnabled = !muted;
      event.target.textContent = muted ? '恢复声音' : '静音';
    };
    window.__ruojingInspect = () => ({count});
    </script>"""

FULL_ROUTE = ("start", "collect", "mute", "muted_collect", "unmute", "restored_collect")
MISSING_UNMUTE = tuple(step for step in FULL_ROUTE if step != "unmute")


def install_pickup(storage, pid, *, broken_restore=False):
    source = SOURCE
    if broken_restore:
        if source.count(RESTORE) != 1:
            raise ValueError("The audio fault must replace exactly one restore handler")
        source = source.replace(RESTORE, BROKEN_RESTORE)
    storage.write_game_file(pid, "index.html", source)
    storage.write_game_bytes(pid, SUPPORT, (VENDOR_DIR / SUPPORT.removeprefix("vendor/")).read_bytes())


def pickup_steps(device, actions):
    action = "touch" if device == "mobile" else "click"
    collect = dict(selector="#collect", duration_ms=350,
                   expect=dict(area="progress", path="count", operator="changed"))
    toggle = dict(selector="#toggle", duration_ms=350)
    steps = {
        "start": dict(selector="#start", label="开始", duration_ms=550),
        "collect": dict(collect, label="拾取", purpose="core"),
        "mute": dict(toggle, label="静音", purpose="mute"),
        "muted_collect": dict(collect, label="静音时拾取", purpose="muted_core"),
        "unmute": dict(toggle, label="恢复声音", purpose="unmute"),
        "restored_collect": dict(collect, label="恢复后拾取", purpose="core"),
    }
    return [dict(steps[name], action=action) for name in actions]
