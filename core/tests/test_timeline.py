"""Check actual preview scripts with exact same-tick input order and a virtual clock."""
import json

import quickjs

from ruojing.preview import CONSOLE_HOOK, EDIT_ASSETS


def context():
    ctx = quickjs.Context()
    ctx.eval("""
      const window = globalThis, location = {search: '?__ruojing_timeline=record'};
      const console = {error(){}, warn(){}}, events = {}, posted = [], frames = [];
      const parent = {postMessage: data => posted.push(data)};
      const performance = {now: () => 25};
      const requestIdle = () => 1;
      window.requestAnimationFrame = fn => frames.push(fn);
      window.setTimeout = (fn, ms) => {if (ms) throw Error('unexpected wait');fn()};
      window.addEventListener = (type, fn) => (events[type] ??= []).push(fn);
      function send(e){ for (const fn of events[e.type] || []) fn(e) }
      function request(type){
        send({type:'message', origin:'studio', source:parent,
              data:{type:'ruojing.record.'+type, request:'take'}})
      }
      class URLSearchParams {get(key) {return key==='__ruojing_timeline' ? 'record' : null}}
      class KeyboardEvent {constructor(type, options) {this.type=type;Object.assign(this,options)}}
      const document = {body:{ dispatchEvent: send }};
      const trace = [];
      const inspect = () => ({keys:trace.join(',')});
      window.__ruojingInspect = inspect;
      function game(){
        for (const type of ['keydown','keyup']) addEventListener(type,e=>{
          trace.push((type==='keydown'?'+':'-')+e.code+(e.shiftKey?'*':''))
        })
      }
    """)
    return ctx


def test_frozen_lanes_do_not_read_or_change_browser_saves():
    for mode in ("live", "record", "replay"):
        ctx = context()
        ctx.eval("""
          const original = {slot:'original'};
          window.localStorage = window.sessionStorage = original;
          document.currentScript = {dataset:{parent:'studio',seed:'0'}};
        """)
        if mode != "record":
            ctx.eval("URLSearchParams.prototype.get = () => null")
        if mode != "live":
            ctx.eval((EDIT_ASSETS / "timeline.js").read_text("utf-8"))
        ctx.eval((EDIT_ASSETS / "co-play.js").read_text("utf-8"))
        ctx.eval("""
          const before = [localStorage.slot, sessionStorage.slot];
          localStorage.slot = 9;
          sessionStorage.setItem('slot', 4);
          sessionStorage.setItem('second', 2);
          delete sessionStorage.second;
          const during = [localStorage.getItem('slot'), sessionStorage.slot, sessionStorage.length,
                          Object.keys(localStorage), 'slot' in localStorage, sessionStorage.key(0),
                          (()=>{const keys=[];for(const key in localStorage)keys.push(key);return keys})()];
          localStorage.clear();
          sessionStorage.removeItem('slot');
        """)
        assert json.loads(ctx.eval("JSON.stringify(before)")) == [None, None]
        assert json.loads(ctx.eval("JSON.stringify(during)")) == ["9", "4", 1, ["slot"], True, "slot", ["slot"]]
        assert ctx.eval("!localStorage.length && !sessionStorage.length && original.slot === 'original'")


def recorded(events, *, from_start=True):
    ctx = context()
    script = CONSOLE_HOOK.removeprefix("<script>").removesuffix("</script>")
    ctx.eval(script.replace("PARENT_ORIGIN", '"studio"'))
    if not from_start:
        # A regular baseline can follow a completed take in the same iframe.
        ctx.eval("request('start');request('stop');posted.length=0")
    ctx.eval("game();request('start')")
    for kind, code, shift in events:
        event = dict(type=kind, code=code, shiftKey=shift, isTrusted=True)
        ctx.eval(f"send({json.dumps(event)})")
    ctx.eval("request('stop')")
    return json.loads(ctx.eval("JSON.stringify(posted)"))


def playback(events, seek_at, forward_to):
    ctx = context()
    ctx.eval((EDIT_ASSETS / "timeline.js").read_text("utf-8"))
    ctx.eval("""
      const runner = window.__ruojingTimeline({observe: () => ({state: inspect()})});
      game();
      let result, error;
      function run(data) {
        result=error=undefined;
        runner.run(data).then(x=>{result=x},e=>{error=e.message});
      }
    """)

    def invoke(**kwargs):
        ctx.eval(f"run({json.dumps(dict(context='1', **kwargs))})")
        while ctx.execute_pending_job():
            pass
        assert ctx.eval("error") is None, ctx.eval("error")
        return json.loads(ctx.eval("JSON.stringify(result)"))

    return invoke(action="seek", at=seek_at, events=events), invoke(action="forward", at=forward_to)


def test_long_recording_keeps_precise_events_and_excludes_partial_calibration():
    key = [("keydown", "KeyB", False), ("keyup", "KeyB", False)]
    batch = recorded(key * 512)
    assert not batch[-1]["clipped"] and batch[-1]["native"]
    events = [dict(kind=e["kind"], t=e["t"], code=e["code"], duration_ms=e["raw_ms"], order=e["order"])
              for e in batch if e["type"] == "ruojing.record.event"]
    assert len(events) == 512
    _, after = playback(events, 0, 1)
    assert after["state"] == batch[-1]["state"]
    assert len([item for item in after["samples"] if item.get("up")]) == 512
    regular = recorded(key * 65, from_start=False)
    assert regular[-1]["clipped"] and not regular[-1]["native"]
    assert sum(e["type"] == "ruojing.record.event" for e in regular) == 64
    overflow = recorded(key * 515)
    assert overflow[-1]["clipped"] and not overflow[-1]["native"]
    assert sum(e["type"] == "ruojing.record.limit" for e in overflow) == 1
    assert sum(e["type"] == "ruojing.record.event" for e in overflow) == 512


def test_full_time_and_input_budgets_survive_a_seek_before_the_last_release():
    def simulate(split):
        ctx = context()
        ctx.eval((EDIT_ASSETS / "timeline.js").read_text("utf-8"))
        ctx.eval(f"const split = {split}")
        ctx.eval("""
          let displayed=0, seconds=0, releases=0, failure, result;
          const state = () => ({displayed, seconds, releases});
          const runner = window.__ruojingTimeline({observe: () => ({state:state()})});
          setInterval(() => seconds++, 1000);
          requestAnimationFrame(function step(){ displayed++; requestAnimationFrame(step) });
          addEventListener('keyup', () => releases++);
          const marks = [250, ...Array.from({length:180}, (_,i)=>(i+1)*1000)];
          const inputs = Array.from({length:512}, (_,i)=>({
            kind:'key', code:'Space', t:Math.floor((i+1)*180000/512)-20, duration_ms:20,
          }));
          (async () => {
            const first = await runner.run({context:'a',action:'seek',events:inputs,marks,at:split});
            const last = await runner.run({context:'a',action:'forward',at:180000});
            const readings = [...first.samples, ...last.samples].filter(s => s.clock);
            result = [first.held, last.held, last.state, readings.map(s => s.at), readings.at(-1).state];
            await runner.run({context:'a',action:'forward',at:180001});
          })().catch(e => { failure = e.message });
        """)
        while ctx.execute_pending_job():
            pass
        assert ctx.eval("failure") == "时间超出回放范围。"
        return json.loads(ctx.eval("JSON.stringify(result)"))

    original = simulate(0)
    resumed = simulate(179999)
    assert original[0] == [] and resumed[0] == ["Space"]
    assert original[1:] == resumed[1:]
    assert resumed[1] == []
    assert resumed[2] == dict(displayed=10800, seconds=180, releases=512)
    assert resumed[3] == [250, *range(1000, 180001, 1000)]
    # The last timed reading precedes the release at exactly the same time.
    assert resumed[4] == dict(displayed=10800, seconds=180, releases=511)


def test_an_unfinished_mouse_press_cannot_calibrate_the_rest_of_a_take():
    ctx = context()
    ctx.eval(CONSOLE_HOOK.removeprefix("<script>").removesuffix("</script>").replace("PARENT_ORIGIN", '"studio"'))
    ctx.eval("""
        request('start');
        send({type:'keydown',code:'Space',isTrusted:true});
        send({type:'keyup',code:'Space',isTrusted:true});
        send({type:'mousedown',button:0,clientX:80,clientY:140,isTrusted:true});
        request('stop');
    """)
    assert ctx.eval('posted[posted.length - 1].native') is False


def test_same_millisecond_keys_replay_in_order_with_original_release_readings():
    posted = recorded([("keydown", "ShiftLeft", True), ("keydown", "KeyA", True),
                       ("keyup", "KeyA", True), ("keyup", "ShiftLeft", False)])
    first, second = posted[1:3]
    assert first["order"] == [2, 3] and second["order"] == [1, 4]
    assert first["state"]["keys"] == "+ShiftLeft*,+KeyA*,-KeyA*"
    assert second["state"]["keys"] == first["state"]["keys"] + ",-ShiftLeft"
    assert posted[-1]["native"]
    # The UI sorts presses for display. Zero-length taps still have two distinct edges.
    events = [dict(kind=e["kind"], t=e["t"], code=e["code"], duration_ms=e["raw_ms"], order=e["order"])
              for e in [second, first]]
    before, after = playback(events, 0, 0)
    assert before["state"] == {"keys": ""}
    assert after["state"] == posted[-1]["state"]
    assert [s["state"] for s in after["samples"] if s.get("up")] == [first["state"], second["state"]]


def test_chord_can_be_viewed_before_two_simultaneous_releases():
    events = [dict(kind="key", t=120, code="KeyA", duration_ms=15, order=[2, 3]),
              dict(kind="key", t=120, code="ShiftLeft", duration_ms=15, order=[1, 4])]
    before, after = playback(events, 130, 135)
    assert before["held"] == ["ShiftLeft", "KeyA"]
    assert before["state"]["keys"] == "+ShiftLeft*,+KeyA*"
    assert after["held"] == []
    assert after["state"]["keys"] == "+ShiftLeft*,+KeyA*,-KeyA*,-ShiftLeft"


def test_record_and_seek_use_the_same_ready_gate_without_running_simulation_time():
    for recording in (False, True):
        ctx = context()
        ctx.eval("""
          window.__ruojingReady = false;
          const waiting = [];
          window.setTimeout = (fn, ms) => { waiting.push(fn) };
        """)
        ctx.eval((EDIT_ASSETS / "timeline.js").read_text("utf-8"))
        ctx.eval("const rec = " + json.dumps(recording))
        ctx.eval("""
          const runner = window.__ruojingTimeline({observe: () => ({state: inspect()}), recording: rec});
          let done = false;
          const promise = rec ? runner.waitReady() : runner.run({context:'a', action:'seek', events:[], at:250});
          promise.then(() => {done=true});
        """)
        assert ctx.eval("waiting.length") == 1
        for _ in range(3):
            ctx.eval("waiting.shift()()")
            while ctx.execute_pending_job():
                pass
            assert not ctx.eval("done") and ctx.eval("performance.now()") == 0
        ctx.eval("window.__ruojingReady=true;waiting.shift()()")
        while ctx.execute_pending_job():
            pass
        assert ctx.eval("done")
        assert ctx.eval("performance.now()") == (0 if recording else 250)


def test_effect_separates_rule_evaluations_from_first_result_change():
    ctx = context()
    ctx.eval((EDIT_ASSETS / "timeline.js").read_text("utf-8"))
    ctx.eval("""
      const runner = window.__ruojingTimeline({observe: () => ({state: inspect()})});
      const id = 'exit';
      window.__ruojingPredicates = () => [{id,label:'进入出口',conditions:['arrived','rune']}];
      for(const t of [10,20,30,40]) {
        setTimeout(() => {
          const passed = window.__ruojingResolveRule(id,{arrived:t>=20,rune:t===40},'exit.js');
          trace.push(passed ? 'yes' : 'no')
        }, t)
      }
      let result;
      runner.run({action:'seek',context:'test',at:5,events:[]}).then(() =>
        runner.run({action:'forward',context:'test',at:45,edit:{rule:{id,mode:'omit',name:'rune'}}})
      ).then(v=>result=v);
    """)
    while ctx.execute_pending_job():
        pass
    result = json.loads(ctx.eval("JSON.stringify(result)"))
    assert result["applied"] == dict(evaluations=4, different=2, firstChange=20)
    assert result["state"]["keys"] == "no,yes,yes,yes"
    assert result["rules"][1]["tests"] == [["arrived", True], ["rune", False]]


def test_fractional_predicate_time_is_first_whole_millisecond_including_that_frame():
    # Frame 2 runs at 33 1/3 ms. Cursor 33 must precede it, cursor 34 must include it.
    for at in (33, 34):
        ctx = context()
        ctx.eval((EDIT_ASSETS / "timeline.js").read_text("utf-8"))
        ctx.eval("const at = " + str(at))
        ctx.eval("""
          const runner = window.__ruojingTimeline({observe: () => ({state: inspect()})});
          const id = 'delivery';
          window.__ruojingPredicates = () => [{id, label:'投递', conditions:['ring','land']}];
          requestAnimationFrame(() => requestAnimationFrame(() => {
            trace.push(window.__ruojingResolveRule(id, {ring:false,land:true}) ? 'won' : 'lost');
          }));
          let before, after;
          runner.run({action:'seek',context:'test',at,events:[]}).then(v => {
            before=v;
            return runner.run({action:'forward',context:'test',at:35,edit:{rule:{id,mode:'omit',name:'ring'}}});
          }).then(v=>after=v);
        """)
        while ctx.execute_pending_job():
            pass
        before, after = json.loads(ctx.eval("JSON.stringify([before,after])"))
        assert after["rules"][0]["at"] == 34
        if at == 33:
            assert not before["rules"] and after["state"]["keys"] == "won"
            assert after["applied"] == dict(evaluations=1, different=1, firstChange=34)
        else:
            assert before["rules"] == after["rules"] and after["state"]["keys"] == "lost"
            assert after["applied"] == dict(evaluations=0, different=0)


def test_stopping_before_release_does_not_create_a_human_duration_sample():
    posted = recorded([("keydown", "KeyA", False)])
    assert posted[1]["state"] is None and posted[1]["unreleased"]
    assert posted[-1]["state"] == {"keys": "+KeyA"}
    assert posted[-1]["native"] is False
