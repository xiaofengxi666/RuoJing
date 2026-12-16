"""Real browser counterexamples for the native Web maker's incremental delivery."""
import json

import pytest

from conftest import call, reply
from ruojing.benchmark import scenarios
from ruojing.delivery import current_delivery
from ruojing.tools import playtest
from test_candidate_review import RENAME, edit, execute, start_route


def script(services, turns):
    actions = iter(turns)
    svc = services(lambda *_: next(actions, reply("请验收本版。")))
    svc.settings.update({"llm": {"vision_model": ""}})
    return svc


def test_static_title_stays_on_the_light_path_without_a_review_request(services):
    turns = [reply("", call("read_file", path="index.html")), edit("<h1>星格寻路</h1>", "<h1>星格漫步</h1>")]

    def maker(messages, tools):
        assert tools, "Static copy has no independent model review"
        return turns.pop(0) if turns else reply("本版提交")

    svc = services(maker)
    run = execute(svc, "只把标题「星格寻路」改为「星格漫步」，其他别动。", stage="deliver")
    assert current_delivery(svc.storage, run["project_id"])["accepted"], run["error"]
    task, = run["tasks"]
    only, = task["experience"]["evidence"]
    assert only["device"] == "desktop" and not only["input_actions"]
    assert [c["tool"] for c in task["diagnostics"]["free_checks"]] == ["engine_validate", "engine_run", "play_game"]


@pytest.mark.parametrize("problem", ["missing_module", "crash"])
def test_bad_cooperation_level_stops_before_play_or_review(services, problem):
    content = ('import "./missing-coop-level.js";' if problem == "missing_module"
               else 'throw new Error("co-op level failed to start");')
    turns = [reply("", call("read_file", path="src/main.js")),
             reply("", call("write_file", path="src/main.js", content=content))]

    def maker(messages, tools):
        assert tools, "A failed smoke check must not start an independent review"
        return turns.pop(0) if turns else reply("请检查本版")

    svc = services(maker)
    run = execute(svc, "新增一个可玩的双人合作关卡。", stage="deliver")
    task, = run["tasks"]
    assert run["status"] == "incomplete" and not task.get("playtests")
    assert all(request["tools"] for request in svc.model.requests)
    assert [c["tool"] for c in task["diagnostics"]["free_checks"]] == (
        ["engine_validate"] if problem == "missing_module" else ["engine_validate", "engine_run"])
    failure = task["diagnostics"]["candidates"][0]["findings"][0]
    assert failure["level"] == "P0" and failure["area"] == ("validate" if problem == "missing_module" else "run")


def test_a_failed_keypress_on_a_uniform_screen_does_not_open_review(services):
    def prepare(svc, pid):
        svc.storage.write_game_file(pid, "style.css", "body{display:none}")

    turns = [reply("", call("play_game", name="键盘开局", device="desktop", steps=[
        dict(action="key", key="Space", label="开始", capture=True, expect=dict(area="start", value="playing"))]))]
    svc = services(lambda *_: turns.pop(0) if turns else reply("请验收本版"))
    run = execute(svc, "修复键盘的开局操作", prepare=prepare)
    task, = run["tasks"]
    assert run["status"] == "incomplete"
    assert all(request["tools"] for request in svc.model.requests)
    issue, = task["qa"]["findings"]
    assert issue["level"] == "P0" and issue["input"]["key"] == "Space"
    assert "纯色" in issue["detail"] and issue["actual"] == "menu"


def test_label_dependent_button_cannot_pass_by_looking_clickable(services):
    def prepare(svc, pid):
        source = svc.storage.read_game_file(pid, "src/main.js").replace(
            "document.querySelector('[data-action=start]').onclick = reset;",
            "document.querySelector('[data-action=start]').onclick = e => {if(e.target.textContent==='开始') reset()};")
        svc.storage.write_game_file(pid, "src/main.js", source)

    svc = script(services, [reply("", call("read_file", path="index.html")), edit(">开始</button>", ">出发</button>")])
    run = execute(svc, RENAME, prepare=prepare)
    assert run["status"] == "incomplete"
    task, = run["tasks"]
    assert any(e["input_actions"] == ["click"] and not e["ok"] for e in task["playtests"])
    assert task["diagnostics"]["candidates"][-1]["findings"][0]["level"] == "P0"
    assert not current_delivery(svc.storage, run["project_id"])["accepted"]


@pytest.mark.parametrize("fault", ["clean", "disconnect", "always_disconnected", "overlay"])
def test_preserve_changes_during_connection_loss_and_restore_only_real_regression(services, monkeypatch, fault):
    real = playtest.run_scenario
    count = 0

    async def scenario_runner(browser, folder, output, scenario, **kwargs):
        nonlocal count
        count += 1
        if (fault == "disconnect" and count == 2) or (fault == "always_disconnected" and count >= 2):
            output.mkdir(parents=True, exist_ok=True)
            return dict(name=scenario.name, entry="index.html", device=scenario.device, ok=False, initial={},
                        steps=[], input_actions=[], checks=[], screenshots=[], blocked_requests=[],
                        errors=["Page.enable：试玩浏览器连接中断（模拟断连）"])
        return await real(browser, folder, output, scenario, **kwargs)

    monkeypatch.setattr(playtest, "run_scenario", scenario_runner)
    ask = "请把手机端按钮最小宽度从64px调整到68px，并确保结算后能重开。"
    path = "style.css"
    change = edit("button{min-width:64px", "button{min-width:68px", path)
    if fault == "overlay":
        ask, path = "优化胜利动画，保留一键重开。", "src/main.js"
        change = edit("  board.replaceChildren();", """  board.replaceChildren();
  if (phase === 'won') {
    const veil = document.createElement('div');
    veil.id = 'victory-veil';
    veil.style.cssText = 'position:fixed;inset:0;z-index:20;background:rgba(12,32,45,.08)';
    document.body.append(veil);
  }""", path)
    scenario = scenarios("desktop" if fault == "overlay" else "mobile", ["core"])[0]
    scenario.steps, scenario.seed = scenario.steps[:10], 43

    def play():
        return reply("", call("play_game", **scenario.model_dump()))

    turns = [play(), reply("", call("read_file", path=path)), change, play(), reply("提交本版。")]
    svc = script(services, turns)
    run = execute(svc, ask)
    accepted = current_delivery(svc.storage, run["project_id"])["accepted"]
    assert accepted is (fault in {"clean", "disconnect"}), run.get("error")
    assert len(run["champion"]["restores"]) == int(fault == "overlay")
    code = svc.storage.read_game_file(run["project_id"], path)
    assert ("victory-veil" not in code) if fault == "overlay" else ("min-width:68px" in code)
    if fault == "always_disconnected":
        assert count == 3
        assert run["champion"]["checkpoints"][-1]["metrics"]["pending_measurement"]
    if fault == "disconnect":
        assert count == 3 and len(svc.model.requests) == 5
        candidate, = run["tasks"][0]["diagnostics"]["candidates"]
        assert candidate["round"] == 1 and candidate["status"] == "completed"


@pytest.mark.parametrize("prompt", [
    "让玩家在落地后立刻可以再次起跳。", "新增一个可玩的双人合作关卡。", "优化胜利动画，保留一键重开。"])
def test_only_opening_cannot_verify_more_specific_goal(services, prompt):
    svc = script(services, [start_route()])
    run = execute(svc, prompt, stage="deliver")
    assert run["status"] == "incomplete"
    assert not current_delivery(svc.storage, run["project_id"])["accepted"]
    assert run["tasks"][0]["diagnostics"]["candidates"][0]["findings"][0]["level"] == "unverified"


@pytest.mark.parametrize("genuine", [False, True])
def test_small_screen_restart_needs_a_real_ending_and_reset(services, genuine):
    route = scenarios("mobile", ["core"])[0]
    route.steps, route.width, route.height = route.steps[:10], 360, 740
    if not genuine:
        route.steps = route.steps[:1]
        route.steps[0].expect = route.steps[0].expect.model_copy(update=dict(area="restart", path="moves", value=0.0))
    svc = script(services, [reply("", call("play_game", **route.model_dump()))])
    run = execute(svc, "确认手机端结算页在小屏也能重开。")
    assert current_delivery(svc.storage, run["project_id"])["accepted"] is genuine, run["error"]


def test_phase_only_restart_cannot_hide_a_persistent_move_counter(services):
    def prepare(svc, pid):
        source = svc.storage.read_game_file(pid, "src/main.js")
        svc.storage.write_game_file(pid, "src/main.js", source.replace(
            "x = 0; y = 0; moves = 0; render();", "x = 0; y = 0; render();"))

    route = scenarios("mobile", ["core"])[0]
    route.steps, route.width, route.height = route.steps[:9], 360, 740
    svc = script(services, [reply("", call("play_game", **route.model_dump()))])
    run = execute(svc, "确认手机端结算页在小屏也能重开。", prepare=prepare)
    task, = run["tasks"]
    row, = task["playtests"]
    assert row["ok"] and row["checks"][-1]["actual"] == "playing"
    failure, = task["qa"]["findings"]
    assert failure["level"] == "P0" and failure["evidence"] == [row["id"]]
    assert "moves" in failure["detail"] and "实际 4" in failure["detail"]
    metrics = run["champion"]["checkpoints"][-1]["metrics"]
    assert metrics["playtest_failed_count"] == 1
    assert metrics["coverage"]["criteria"]["target"] == "failed"
    assert current_delivery(svc.storage, run["project_id"])["state"] == "failed"


@pytest.mark.parametrize("broken", [False, True])
def test_timed_landing_uses_trusted_keydown_observation(services, broken):
    def prepare(svc, pid):
        # The fixture pauses on its landing frame until the next key. It tests
        # receipt alignment, not the precision of Windows timers or real game physics.
        svc.storage.write_game_file(pid, "src/main.js", """
let grounded = true, frame = 0, lastLandingFrame = -1;
const board = document.querySelector('#board');
window.__ruojingInspect = () => ({grounded, frame, lastLandingFrame});
addEventListener('keydown', event => {
  if(event.code !== 'Space' || !grounded) return;
  if(BROKEN && lastLandingFrame >= 0) return;
  grounded = false;
  board.textContent = "腾空";
  setTimeout(() => {
    grounded = true; frame += 21; lastLandingFrame = frame; board.textContent = "落地";
  }, 410);
});
""".replace("BROKEN", json.dumps(broken)))

    steps = [dict(action="key", key="Space", at_ms=t, duration_ms=25, capture=True, label=f"跳跃{i}",
                  expect=dict(area="controls", path="grounded", value=False)) for i, t in enumerate([0, 1200])]
    turns = [reply("", call("play_game", name="连续跳跃", device="desktop", seed=21, steps=steps))]
    reviews = []

    def maker(messages, tools):
        if tools:
            return turns.pop(0) if turns else reply("提交本版。")
        reviews.append(messages)
        return reply(json.dumps(dict(observations="第二次按下后画面仍为落地。", limitations="只核对该帧。",
                          issues=[dict(kind="defect", severity="major", detail="角色仍在地面",
                                       frame="frame-02.png", corroborates_step=1)])))

    svc = services(maker)
    if not broken:
        svc.settings.update({"llm": {"vision_model": ""}})
    run = execute(svc, "让玩家在落地后立刻可以再次起跳。", prepare=prepare)
    assert run["status"] == ("incomplete" if broken else "completed"), run["error"]
    task, = run["tasks"]
    row, = task["experience"]["evidence"]
    report = playtest.verify_playtest_files(svc.storage, run["project_id"], row)
    assert report["capture_trial"]["aligned"]
    assert report["steps"][1]["input_state"] == dict(grounded=True, frame=21, lastLandingFrame=21)
    assert report["input_timing"][1]["actual_ms"] >= 1199
    if broken:
        assert not report["ok"] and not report["errors"]
        assert len(reviews) == 1 and "frame-02.png" in str(reviews[0])
        problem, = task["qa"]["findings"]
        assert problem["areas"] == ["target", "visual"] and problem["level"] == "P0"
        assert problem["input"]["key"] == "Space" and problem["input"]["at_ms"] == 1200
        assert problem["input"]["actual_ms"] == report["input_timing"][1]["actual_ms"]
        assert problem["expected"] is False and problem["actual"] is True
        assert problem["evidence"] == [row["id"], row["id"] + "/frame-02.png"]
        assert not current_delivery(svc.storage, run["project_id"])["accepted"]


def test_two_players_can_verify_their_shared_level_through_the_normal_entry(services):
    def prepare(svc, pid):
        svc.storage.write_game_file(pid, "src/main.js", """
let phase = 'menu', p1 = {x:0}, p2 = {x:0}, gates = 0;
function draw() {
  document.querySelector('#board').textContent = [phase, p1.x, p2.x, gates].join(' / ');
}
function start() { phase = 'playing'; p1.x = p2.x = gates = 0; draw(); }
document.querySelector('[data-action=start]').onclick = start;
document.querySelector('[data-action=restart]').onclick = start;
addEventListener('keydown', e => {
  if(phase !== 'playing') return;
  if(e.code === 'KeyD') p1.x++;
  if(e.code === 'ArrowRight') p2.x++;
  if(e.code === 'Space') {
    e.preventDefault(); // Do not activate the still-focused start button.
    if(p1.x && p2.x) gates++;
  }
  if(gates === 2) phase = 'won';
  draw();
});
window.__ruojingInspect = () => ({phase, p1, p2, gates});
draw();
""")

    steps = [dict(action="click", selector="[data-action=start]", label="开始")]
    for key, area, path, value in [("KeyD", "controls", "p1.x", 1), ("ArrowRight", "controls", "p2.x", 1),
                                    ("Space", "progress", "gates", 1), ("Space", "ending", "phase", "won")]:
        steps.append(dict(action="key", key=key, label=path, capture=True,
                          expect=dict(area=area, path=path, value=value)))
    steps.append(dict(action="click", selector="[data-action=restart]", label="重开", capture=True,
                      expect=dict(area="restart", path="phase", value="playing")))
    svc = script(services, [reply("", call("play_game", name="双人过关", device="desktop", steps=steps))])
    run = execute(svc, "新增一个可玩的双人合作关卡。", stage="deliver", prepare=prepare)
    assert current_delivery(svc.storage, run["project_id"])["accepted"], run["error"]


def test_mobile_peak_duration_and_device_limit_are_visible_in_archived_evidence(services):
    steps = [dict(action="touch", selector="[data-action=start]", label="开局")]
    for index, area in enumerate(["controls", "progress"], 1):
        steps.append(dict(action="touch", selector="[data-action=right]", label=area, capture=True,
                          expect=dict(area=area, path="moves", value=index)))
    steps.append(dict(action="wait", purpose="peak", duration_ms=1800, label="局内采样", capture=True))
    svc = script(services, [reply("", call("play_game", name="局内帧率", device="mobile", steps=steps))])
    run = execute(svc, "让低配手机保持稳定帧率，保留现有玩法。")
    assert not current_delivery(svc.storage, run["project_id"])["accepted"]
    row, = run["tasks"][0]["playtests"]
    report = playtest.verify_playtest_files(svc.storage, run["project_id"], row)
    assert report["performance"]["source_step"] == len(steps) - 1
    sample = (report.get("performance_trial") or report)["performance"]
    assert sample["frames"]["sample_count"] > 0
    assert "模拟视口" in run["error"] or "性能采样不足" in run["error"], run.get("error")


def test_victory_sequence_and_restart_reach_an_independent_reviewer(services):
    def prepare(svc, pid):
        js = svc.storage.read_game_file(pid, "src/main.js")
        svc.storage.write_game_file(pid, "src/main.js", js.replace("  board.replaceChildren();", """
  board.replaceChildren();
  if (phase === 'won') board.animate([{opacity:0.2}, {opacity:1}], {duration:3000, iterations:3});"""))

    route = scenarios("desktop", ["core"])[0]
    route.steps = route.steps[:10]
    ending = next(s for s in route.steps if s.expect and s.expect.area == "ending")
    ending.capture, ending.burst = True, True
    turns = [reply("", call("play_game", **route.model_dump()))]
    reviews = []

    def maker(messages, tools):
        if tools:
            return turns.pop(0) if turns else reply("提交本版。")
        reviews.append(messages)
        return reply(json.dumps(dict(observations="结算时棋盘渐亮。", limitations="仅观察连拍。",
                          assessments=[dict(criterion_id="visual", status="passed", detail="连拍中的胜利动效可见。")],
                          issues=[dict(kind="suggestion", severity="minor", detail="可以增加粒子", frame="burst.png")])))

    svc = services(maker)
    run = execute(svc, "优化胜利动画，保留一键重开。", prepare=prepare)
    assert current_delivery(svc.storage, run["project_id"])["accepted"], run["error"]
    assert len(reviews) == 1 and "burst.png" in str(reviews[0])
    task, = run["tasks"]
    assert task["experience"]["suggestions"] == ["可以增加粒子"]
    row, = task["experience"]["evidence"]
    shot, = [s for s in row["screenshots"] if s.get("sequence")]
    assert len(shot["sequence"]) == 4 and len({s["sha256"] for s in shot["sequence"]}) > 1
