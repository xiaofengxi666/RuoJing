"""The user's words supply the expected results. A scripted maker supplies game code only."""
import asyncio
import json
from copy import deepcopy

import pytest

from conftest import reply
from ruojing.delivery import current_delivery
from ruojing.runtime import paired_play, requirement_rules as rules
from ruojing.runtime.paired_play import Walk, _inferred_probes
from ruojing.runtime.team import Team
from test_paired_play import KEYED, make_service, maker, timed_game, timed_plan, write_game


BASE = ("做一款原创点灯游戏。首页用 Enter 或 #go 开始，结算后用 R 或 #go 重开。"
        "提供只读 window.__ruojingInspect()，phase 用 ready、playing、done 表示首页、局内和结算。"
        "观测字段 lights 表示本局点灯数。")
PRESS = "初始零分，每按一次空格或点 #go 加一分，累计2分自动结算，重开后分数归零。"
RHYTHM = ("每轮2秒，计分窗口为700到1300毫秒，按空格或点 #go 点灯，每轮最多得1分。"
          "共两轮，4秒后自动结算，静置应为零分。")


ORDINARY = "做一款点灯游戏，起始零分，每按一次加一分，满三分结算，重开后归零。"
BUTTONS = """
document.body.innerHTML = '<button id="start">开始</button><button id="act">点亮</button><button id="restart">重开</button><p id="total"></p>';
const id = name => document.getElementById(name);
let phase='ready', score=0;
const restart = () => {phase='playing'; score=0; id('total').textContent='0';};
id('start').onclick = id('restart').onclick = restart;
id('act').onclick=()=>{
  if (phase !== 'playing') return;
  if (++score === 3) phase='done';
  id('total').textContent=String(score);
};
const KEYS = {Enter:"start", Space:"act", KeyR:"restart"};
window.addEventListener('keydown', event => {
  const target = KEYS[event.code];
  if (target) {event.preventDefault(); id(target).click();}
});
window.__ruojingInspect=()=>({phase,score});
"""


def test_optional_controls_require_a_registered_matching_map():
    rule, _ = compile_full(ORDINARY)
    assert rule["convention"] and "counter" not in rule["sources"]
    assert rules.source_matches(rule, {"src/main.js": BUTTONS})
    for old, new in (('Space:"act"', 'Space:"restart"'), ("event.code", "event.key"),
                     ("'keydown'", "'keyup'"), ("{phase,score}", "{phase,stars:score}")):
        assert not rules.source_matches(rule, {"src/main.js": BUTTONS.replace(old, new)})
    for alternative in ("按一次 F", "按一次回车", "按两次", "长按一次", "按住"):
        assert not rules.compile_rules(ORDINARY.replace("按一次", alternative))
    assert not rules.compile_rules(ORDINARY.replace("起始零分，", "").replace("，重开后归零", ""))


def compile_full(text):
    plan = rules.compile_rules(text)
    assert plan and not plan["missing"], plan
    return plan, Walk.model_validate(rules.walk_data(plan)).routes(["desktop", "mobile"])


def test_counter_uses_given_fields_and_inputs_without_a_game_or_sidecar():
    goal = (BASE + PRESS).replace("lights", "coins").replace("累计2分", "满五分").replace("空格", "F")
    plan, ((desktop, mobile), probes) = compile_full(goal)
    assert plan["kind"] == "per_press" and plan["counter"] == "coins"
    assert "五分" in plan["sources"]["target"] and not probes
    assert [s.key for s in desktop.steps if s.action == "key"] == ["Enter", *(["KeyF"] * 5), "KeyR"]
    for route in (desktop, mobile):
        assert [s.expect.value for s in route.steps if s.expect and s.expect.path == "coins"] == [0, 1, 2, 3, 4, 5, 0]
    assert all(s.selector == "#go" for s in mobile.steps if s.action == "touch")


@pytest.mark.parametrize("window", ["计分窗口为700到1300毫秒", "得分区间 0.7秒至1.3秒", "有效窗口 700–1300ms"])
def test_milliseconds_and_seconds_give_same_expected_schedule(window):
    text = BASE + RHYTHM.replace("计分窗口为700到1300毫秒", window)
    plan, (main, counterexamples) = compile_full(text)
    assert plan["period_ms"] == 2000 and plan["count"] == 2 and plan["duration_ms"] == 4000
    assert plan["hit_window_ms"] == [700, 1300]
    assert [s.at_ms for s in main[0].steps if s.at_ms is not None] == [0, 1000, 3000]
    assert [s.expect.value for s in main[0].steps if s.expect][-3:] == ["playing", "done", 0]
    assert all([s.expect.value for s in r.steps] == ["playing", 0, 1, 1] for r in counterexamples)


def test_thirds_and_round_count_are_derived_from_duration_not_the_game_title():
    task = ("每三秒有一颗匀速移动的星。每趟经过中间三分之一时按 A 或点 #collect 收集，"
            "同一趟至多得一分。九秒后自动结算，静置应为零分。")
    plan, (main, probes) = compile_full(BASE + task)
    assert plan["hit_window_ms"] == [1000, 2000] and plan["count"] == 3
    assert [s.at_ms for s in main[0].steps if s.at_ms is not None] == [0, 1500, 4500, 7500]
    assert probes[0].steps[1].key == "KeyA" and probes[1].steps[1].selector == "#collect"
    assert max(s.duration_ms for s in main[0].steps) <= 5000


def test_chinese_numbers_at_count_and_time_limits():
    for name, value in (("十一", 11), ("十二", 12)):
        rule, (main, _) = compile_full(ORDINARY.replace("三分", name + "分"))
        assert rule["count"] == value
        assert main[0].steps[-4].expect.value == value
    rule, _ = compile_full(BASE + RHYTHM.replace("两轮", "十轮").replace("4秒后", "二十秒后"))
    assert rule["duration_ms"] == 20000 and rule["count"] == 10


@pytest.mark.parametrize("change", [
    ("两轮", "零轮"), ("两轮", "0轮"), ("两轮", "三十轮"), ("4秒后", "零秒后"),
    ("每轮最多", "每次最多"), ("每轮最多", "每次点击最多"),
])
def test_invalid_duration_or_per_action_limit_cannot_infer_a_window_probe(change):
    assert rules.compile_rules(BASE + RHYTHM.replace(*change)) is None


@pytest.mark.parametrize("text", [
    "", "每按一次加一分", "只改文案“" + PRESS + "”", "示例：" + PRESS, "不要" + PRESS,
    "\n项目背景：" + RHYTHM, "取消" + RHYTHM, RHYTHM + "提前操作直接失败。",
    RHYTHM + "重复按还可得分，允许重复得分。", RHYTHM.replace("最多得1分", "最多得2分"),
    RHYTHM.replace("700到1300", "900到1100"), RHYTHM.replace("两轮", "三轮"),
    RHYTHM.replace("4秒后", "5秒后"), RHYTHM + "另一计分窗口为800到1500毫秒。",
    RHYTHM + "每轮3秒。", PRESS + "满三分结束。", PRESS + "按 Q 或 #quit 退出。",
    PRESS + "观测字段 stars 表示奖励。", PRESS.replace("累计2分", "累计100分"),
    PRESS + "连击时双倍。", "长按才能触发。" + PRESS, "a" * 2000 + PRESS,
    PRESS.replace("一次", "两次"), PRESS.replace("一次", "2次"),
    PRESS + "结算后回首页。", PRESS + "第二关每次加2分。", PRESS + "初始分数为三分。",
    "不是" + PRESS, "不能" + PRESS, "```\n" + PRESS + "\n```",
])
def test_ambiguous_quoted_negative_or_out_of_bounds_requirements_do_not_dispatch(text):
    rule = rules.compile_rules(BASE + text)
    assert not rule or rule["missing"]


def test_fixed_window_boundaries_always_compile_to_valid_dual_routes():
    # Include zero durations, inconsistent page lengths, too narrow windows and long waits.
    from itertools import product

    sizes = product(range(15), (0, 1, 2, 3, 4, 6, 7, 10, 14), (600, 700, 900, 1300, 1600, 3600, 8400),
                    (1200, 1300, 1500, 1800, 2400, 4300, 9800, 11500), ("静置应为零分", "初始零分"))
    for count, period, left, right, zero in sizes:
        text = (f"做一个游戏。每轮{period}秒，计分窗口为{left}至{right}毫秒，每轮最多得一分，"
                f"共{count}轮，{period*count}秒后自动结算，{zero}。")
        spec = rules.compile_rules(text)
        applicable = (2 <= count <= 12 and 0 < period * count <= 20 and left + 600 <= right <= min(10000, 1000 * period))
        assert bool(spec and not spec["missing"]) == applicable, text
        if applicable:
            main, probes = Walk.model_validate(rules.walk_data(spec)).routes(["desktop", "mobile"])
            assert len(main) == len(probes) == 2
            assert spec["count"] == count and spec["period_ms"] == period * 1000
            for probe in probes:
                _, early, hit, second = probe.steps
                assert 0 < early.at_ms < left < hit.at_ms < second.at_ms < right


def test_frozen_rule_cannot_be_replaced_by_a_changed_contract_or_generated_text():
    goal = BASE + PRESS
    contract = dict(scope="game", goal=goal)
    run = dict(prompt=goal, acceptance=contract, remix_route=dict(kind="original"), game_production={})
    rules.freeze(run)
    assert rules.active(run)
    assert not rules.ready(run)
    run["file_changes"] = [dict(path="src/main.js")]
    assert rules.ready(run)
    changed = deepcopy(run)
    changed["game_production"]["play_rules"]["counter"] = "other"
    assert not rules.active(changed)
    assert not rules.active(dict(run, acceptance=dict(contract, goal=goal + "新要求")))
    for override in (dict(prompt=goal + "不要试玩"), dict(remix_route={}), dict(prompt="继续")):
        modified = dict(run, game_production={}, **override)
        rules.freeze(modified)
        assert not modified["game_production"]


@pytest.mark.parametrize("change", ["button", "field", "state", "key", "missing", "unloaded"])
def test_static_readiness_never_fills_in_a_missing_control_or_counter(change):
    plan = rules.compile_rules(BASE + PRESS)
    example = {"src/main.js": KEYED}
    assert rules.source_matches(plan, example)
    if change == "unloaded":
        example["index.html"] = "<main>no script</main>"
    elif change == "missing":
        example.clear()
    else:
        old, new = dict(button=('id="go"', 'id="other"'), field=("lights", "other"),
                        state=("done", "over"), key=("Space", "KeyX"))[change]
        example["src/main.js"] = KEYED.replace(old, new)
    assert not rules.source_matches(plan, example)


def test_window_can_augment_the_makers_own_route_but_cannot_overwrite_its_expectations():
    rule = rules.compile_rules("观测字段 lights 表示得分。初始零分，首个窗口为0.7至1.3秒，每轮最多得一分。")
    assert rule and rule["missing"]
    with pytest.raises(ValueError):
        rules.walk_data(rule)
    data = timed_plan()
    del data["hit_window_ms"]
    main, original = Walk.model_validate(data).routes(["desktop", "mobile"])
    assert not original and len(_inferred_probes(rule, main)) == 2
    assert not _inferred_probes(dict(rule, counter="score"), main)
    assert not _inferred_probes(dict(rule, bindings=dict(core=["Space", "#another"])), main)
    assert main[0].steps[1].expect.value == 1 and main[0].steps[1].at_ms == 1000


def run_prompt(service, goal):
    project = service.storage.create_project("计分规则", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")

    async def play():
        team = Team(service)
        run = team.start(project["id"], goal, mode="agent", quality="high", creation_stage="deliver",
                         game_wiki_enabled=False, knowledge_enabled=False, generation_options=dict(image=False, model3d=False))
        await team.active[run["id"]]
        return run

    return asyncio.run(play())


@pytest.mark.parametrize("game", ["ordinary", "counter", "bad_reset", "repeat"])
def test_real_browser_uses_only_the_request_and_game_code(services, game):
    turns = []
    goal = BASE + (RHYTHM if game == "repeat" else PRESS)
    source = KEYED
    if game == "ordinary":
        source, goal = BUTTONS, ORDINARY
    if game == "bad_reset":
        source = KEYED.replace("lights=0; phase='playing';", "phase='playing';")
    if game == "repeat":
        source = timed_game("repeat").replace("phase='playing';",
            "phase='playing'; setTimeout(() => { phase='done'; lamp.textContent='再来'; },4000);")

    def script(messages, tools):
        turns.append(messages)
        if len(turns) == 1:
            return reply("", *write_game(source))
        return reply("已核对结果。")

    service = make_service(services, script)
    run = run_prompt(service, goal)
    task, = run["tasks"]
    assert "已从用户要求识别" in str(turns[0])
    log = task["diagnostics"].get("paired_play", [])
    assert log and all(r.get("source") == "requirement" for r in log), (run.get("error"), log)
    if game in {"counter", "ordinary"}:
        assert len(turns) == 2 and run["status"] == "completed"
        assert current_delivery(service.storage, run["project_id"])["accepted"]
        assert [r["device"] for r in log] == ["desktop", "mobile"]
        assert [p["checks"][-1]["actual"] for p in task["playtests"]] == [0, 0]
    else:
        assert run["status"] == "incomplete" and log[-1]["status"] == "failed"
        failed = next(p for p in task["playtests"] if p["id"] == log[-1]["evidence_id"])
        failure = next(c for c in failed["checks"] if not c["passed"])
        assert (failure["actual"], failure["value"]) == (2, 1 if game == "repeat" else 0)
        if game == "repeat":
            assert [r["status"] for r in log] == ["passed", "passed", "failed"]
            assert all(r["checks"][-1]["actual"] == 0 for r in task["playtests"][:2])


@pytest.mark.parametrize("case", ["missing_controls", "no_read", "changed_contract", "budget", "superseded", "steering"])
def test_automatic_route_respects_original_guards(maker, monkeypatch, case):
    state = maker.ctx.state
    state.update(prompt=ORDINARY, remix_route=dict(kind="original"),
                 file_changes=[dict(path="src/main.js")])
    state["acceptance"].update(scope="game", goal=ORDINARY)
    rules.freeze(state)
    reads = []

    def read(agent, path):
        reads.append(path)
        return KEYED.encode() if case == "missing_controls" else BUTTONS.encode()

    monkeypatch.setattr(paired_play, "_input", read)
    if case == "no_read":
        maker._call_scope = lambda: {"engine_validate", "engine_run", "play_game"}
    elif case == "changed_contract":
        state["acceptance"]["goal"] = "修改后的规则"
    elif case == "budget":
        state["used_playtest_pages"] = 12
    elif case == "superseded":
        contract = state["game_production"]["play_rules"]["contract"]
        maker.execution["paired_builds"] = {"goal:" + contract: "previous"}
    elif case == "steering":
        maker.steering = True
    assert not asyncio.run(paired_play.assist(maker))
    if case in {"steering", "changed_contract", "no_read"}:
        assert not reads
    else:
        assert reads == ["src/main.js"]
    if case in {"no_read", "missing_controls"}:
        assert maker.result.diagnostics["rule_readiness"]["status"] == "unverified"
    elif case == "budget":
        item, = maker.result.diagnostics["paired_play"]
        assert item["status"] == "budget" and item["pages"] == 0
    else:
        assert not maker.result.diagnostics


def test_declared_plan_still_owns_the_inputs_when_full_requirements_exist(maker, monkeypatch):
    state = maker.ctx.state
    state.update(prompt=ORDINARY, remix_route=dict(kind="original"))
    state["acceptance"].update(scope="game", goal=ORDINARY)
    rules.freeze(state)
    seen = []

    def read(agent, path):
        assert path == "playthrough.json"
        return json.dumps(timed_plan()).encode()

    async def engine(agent, revision):
        return True

    async def call_tool(agent, revision, tool, args):
        seen.append(args)
        return None

    monkeypatch.setattr(paired_play, "_input", read)
    monkeypatch.setattr(paired_play, "smoke", engine)
    monkeypatch.setattr(paired_play, "_call", call_tool)
    assert not asyncio.run(paired_play.assist(maker))
    request, = seen
    assert request["steps"][1]["at_ms"] == 1000 and request["steps"][2]["expect"]["value"] == 2


def test_user_rules_augment_an_ordinary_declared_plan_without_rewriting_it():
    data = timed_plan()
    del data["hit_window_ms"]
    spec = Walk.model_validate(data)
    main, _ = spec.routes(["desktop", "mobile"])
    before = [r.model_dump() for r in main]
    rule = rules.compile_rules(BASE + RHYTHM)
    checks = _inferred_probes(rule, main)
    assert len(checks) == 2 and [s.at_ms for s in checks[0].steps] == [0, 420, 940, 1150]
    assert before == [r.model_dump() for r in main]
    assert spec.hit_window_ms is None
    assert not _inferred_probes(dict(rule, hit_window_ms=[2000, 3000]), main)
    assert not _inferred_probes(dict(rule, missing=["zero"]), main)
