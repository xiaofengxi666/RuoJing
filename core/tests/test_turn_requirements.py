"""Independent turn outcomes and boundary cases in the native free Web maker."""
import asyncio
import json

import pytest

from conftest import reply
from ruojing.delivery import current_delivery
from ruojing.playtesting import PlayScenario, planned_captures
from ruojing.runtime import paired_play, requirement_rules as rules, turn_play
from ruojing.runtime.paired_play import Walk
from ruojing.runtime.turn_model import Rules
from test_paired_play import make_service, maker, write_game
from test_requirement_rules import run_prompt


UNDO = "做一款点灯游戏。初始零分，每按一次加一分，满三分结算。可以撤回上一步，连续撤回无效。重开后归零。"
MINE = ("做一款采矿游戏。初始零分，初始体力2点，上限3点。每次采集消耗1点体力并加1分，体力不足时采集无效。"
        "休息恢复1点体力。满4分结算。允许撤回上一步，连续撤回无效。重开后归零。")
GATE = ("做一款开锁游戏。第一关初始零把钥匙，每次收集一把钥匙，集齐两把钥匙后还需等待两回合才能解锁第二关。"
        "提前进入无效，进入第二关即通关。")
DEADLINE = "做一款回合游戏。初始零分，每次采集得一分，跳过不得分。共四回合，结算时满三分胜利，否则失败。"
COMBO = (GATE.replace("每次收集一把钥匙", "初始体力2点，上限3点，每次收集消耗1点体力并获得一把钥匙，"
                      "体力不足时收集无效，休息恢复1点体力").replace("两把", "三把")
         + "可以撤回上一步，连续撤回无效。")
VERDICT = MINE.replace("满4分结算。", "休息占用一回合。共四回合，满三分胜利，否则失败。")
DEVICES = ["desktop", "mobile"]


def routes(goal):
    spec = rules.compile_rules(goal)
    assert spec and spec["kind"] == "turns" and not spec["missing"]
    main, other = Walk.model_validate(rules.walk_data(spec)).routes(DEVICES)
    assert not other
    probes = turn_play.probes(spec, DEVICES)
    return spec, main, probes


SOURCE = """
document.body.innerHTML = '<div id="info"></div><button id="start">开始</button><button id="act">采集</button>'+
    '<button id="charge">补充</button><button id="undo">撤回</button><button id="skip">跳过</button>'+
    '<button id="wait">等待</button><button id="enter">进入</button><button id="restart">重开</button>';
const id = name => document.getElementById(name);
const mapping = { Enter:"start", Space:"act", KeyC:"charge", KeyW:"wait", KeyE:"enter", KeyS:"skip",
                  KeyZ:"undo", KeyR:"restart" };
let phase='ready', level=1, keys=0, waited=0, power=2, score=0, turn=0, outcome='', last=null, unlocked=false;
function draw(){
    id('info').textContent=[phase,level,keys,waited,power,score,turn,outcome,unlocked].join(' / ');
}
id('start').onclick=id('restart').onclick=()=>{
    phase='playing'; level=1; keys=waited=turn=score=0; last=null; power=2; outcome=''; unlocked=false; draw();
};
function decide(collect){
    if (phase!=='playing') return;
    if (collect && power<1) return;
    last={power,score,keys};
    if (collect) { power--; score++; keys++; }
    else power=Math.min(power+1,3);
    draw();
}
id('act').onclick=()=>decide(true);
id('charge').onclick=()=>decide(false);
id('undo').onclick=()=>{
    if (!last) return;
    score=last.score; keys=last.keys; power=last.power; last=null; draw();
};
id('wait').onclick=()=>{ if(keys>=3) waited++; unlocked=waited>=2; draw(); };
id('enter').onclick=()=>{ if(unlocked){ level=2; phase='done'; } draw(); };
window.addEventListener("keydown", e => {
    const btn=mapping[e.code];
    if(btn) {e.preventDefault(); id(btn).click();}
});
window.__ruojingInspect=()=>({phase,level,keys,power,unlocked,score,outcome});
draw();
"""
ROUND_GAME = SOURCE + """
function playTurn(points) {
    score+=points; turn++;
    if(turn===4){ phase='done'; outcome=score>=3?'won':'lost'; }
    draw();
}
id('act').onclick=()=>playTurn(1);
id('skip').onclick=()=>playTurn(0);
"""


@pytest.mark.parametrize("variant,expected", [
    ("combo", None), ("refund", ("power", 0, 1)), ("empty", ("keys", 3, 2)),
    ("early", ("level", 2, 1)), ("verdict", None), ("false_win", ("outcome", "won", "lost")),
    ("capped", ("score", 3, 4)),
])
def test_browser_checks_composed_rules_before_submission(services, variant, expected):
    source, goal = SOURCE, COMBO
    if variant == "combo":
        source = source.replace("function draw(){", """function draw(){
            id("enter").disabled=!unlocked;
            id("undo").disabled=!last;
        """)
    if variant == "refund":
        source = source.replace("power=last.power;", "")
    if variant == "empty":
        source = source.replace("if (collect && power<1) return;", "")
    if variant == "early":
        source = source.replace("if(unlocked)", "if(unlocked || waited===1)")
    if variant in {"verdict", "false_win", "capped"}:
        source, goal = ROUND_GAME, DEADLINE
        if variant == "false_win":
            source = source.replace("score>=3", "score>=2")
        if variant == "capped":
            source = source.replace("score+=points;", "score=Math.min(3, score+points);")
    spec, main, probes = routes(goal)
    assert rules.source_matches(spec, {"src/main.js": source})
    turns = []

    def script(messages, tools):
        turns.append(messages)
        if len(turns) == 1:
            return reply("", *write_game(source))
        return reply("请核对本版实测。")

    service = make_service(services, script)
    run = run_prompt(service, goal)
    task, = run["tasks"]
    log = task["diagnostics"].get("paired_play", [])
    assert "已从用户要求识别回合规则" in str(turns[0])
    assert log and all(row.get("source") == "requirement" for row in log), (run.get("error"), log)
    assert [row["status"] for row in log[:2]] == ["passed"] * 2, log
    if goal == DEADLINE:
        assert "16 种合法走法" in str(turns[0])
        assert run["game_production"]["turn_search"]["winning_paths"] == 5
        study = task["diagnostics"]["turn_search"]
        if not expected:
            assert study["status"] == "observed" and study["scores"] == dict(main=3, loss=2, optimum=4)
            assert "同版键盘与模拟触控结算一致" in str(turns[-1])
        else:
            assert study["status"] == "unverified" and "scores" not in study
            assert "同版键盘与模拟触控结算一致" not in str(turns[-1])
            if variant == "capped":
                assert [p["status"] for p in log] == ["passed"] * 4 + ["failed"]
                assert log[-1]["route"] == "搜索最高收益路线-desktop"
    if not expected:
        assert len(turns) == 2 and run["status"] == "completed", log
        assert [row["route"] for row in log] == [p.name for p in main + probes]
        assert all(row["status"] == "passed" for row in log)
        assert current_delivery(service.storage, run["project_id"])["accepted"]
        if variant == "combo":
            blocked = [r["device"] for r in log if r["blocked_inputs"]]
            assert blocked == ["mobile"] * 3
            assert "未派发这些触控" in str(turns[-1])
        return
    assert run["status"] == "incomplete" and log[-1]["status"] == "failed", log
    failed = next(row for row in task["playtests"] if row["id"] == log[-1]["evidence_id"])
    problem = next(check for check in failed["checks"] if not check["passed"])
    assert (problem["path"], problem["actual"], problem["value"]) == expected


@pytest.mark.parametrize("goal", [UNDO, MINE, GATE, DEADLINE, COMBO, VERDICT])
def test_predictions_are_json_stable_bounded_and_only_use_real_controls(goal):
    spec, main, probes = routes(goal)
    assert spec == json.loads(json.dumps(spec))
    assert spec["convention"] and spec["sources"] and spec["paths"]["main"]
    assert len(main) == 2 and 2 <= len(probes) <= 8
    for plan in main + probes:
        assert 1 <= len(plan.steps) <= 40 and len(planned_captures(plan.steps)) <= 7
        assert PlayScenario.model_validate_json(plan.model_dump_json()) == plan
        assert all(step.expect and step.expect.source == "state" for step in plan.steps)
        assert {step.expect.path for step in plan.steps} <= set(spec["fields"])
        assert set(step.action for step in plan.steps) <= {"inspect", "touch" if plan.device == "mobile" else "key"}
        if plan in main:
            assert {"start", "controls", "progress", "ending", "restart"} <= {step.expect.area for step in plan.steps}
        else:
            assert all(s.expect.area == "feedback" and s.expect.criterion_id is None for s in plan.steps)


def test_undo_does_not_assume_that_multistep_is_forbidden():
    spec, _, probes = routes(UNDO.replace("连续撤回无效。", ""))
    assert spec["paths"]["undo"] == ["core", "core", "undo", "core"]
    assert [s.expect.value for s in probes[0].steps if s.action == "key"] == ["playing", 1, 2, 1, 2]
    spec, _, (desktop, mobile) = routes(UNDO)
    assert spec["paths"]["undo"].count("undo") == 2
    assert [s.expect.value for s in desktop.steps if s.action == "key"] == ["playing", 1, 2, 1, 1, 2]
    denied, = [s for s in mobile.steps if s.allow_blocked]
    assert denied.selector == "#undo" and denied.expect.operator == "unchanged"


def test_charge_and_undo_restore_two_distinct_fields():
    spec, main, _ = routes(MINE)
    assert spec["paths"]["main"] == ["core", "core", "charge", "core", "charge", "core"]
    assert [s.expect.value for s in main[0].steps if s.expect.path == "power"] == [2, 1, 0, 1, 0, 1, 0, 2]
    trace = list(Rules(**spec["model"]).trace(spec["paths"]["undo"]))
    assert trace[1][1] == trace[3][1] == trace[4][1]
    assert trace[3][1].power == trace[3][1].points == 1 and not trace[3][2] and trace[4][2]


def test_combo_unlock_wait_and_charge_have_separate_counterexamples():
    spec, main, probes = routes(COMBO)
    assert set(spec["paths"]) == {"main", "locked", "early", "empty", "undo"}
    for name, target in (("locked", (2, 0)), ("early", (3, 1))):
        model = Rules(**spec["model"])
        act, state, denied = list(model.trace(spec["paths"][name]))[-1]
        assert act == "enter" and denied and (state.points, state.waited) == target
        assert model.fields(state)["level"] == 1 and not model.fields(state)["unlocked"]
    assert [s.expect.value for s in main[0].steps if s.expect.path == "level"] == [1, 1, 2, 1]
    assert [s.expect.value for s in main[1].steps if s.selector == "#wait"] == [False, True]
    assert [s.expect.value for s in main[1].steps if s.selector == "#enter"] == [2]
    assert not any(s.allow_blocked for route in main for s in route.steps)
    assert [s.selector for route in probes for s in route.steps if s.allow_blocked] == ["#undo", "#act", "#enter", "#enter"]


def test_no_delay_does_not_add_an_unrequested_wait():
    spec, _, probes = routes(GATE.replace("还需等待两回合才能", "即可"))
    assert "wait" not in spec["bindings"] and set(spec["paths"]) == {"main", "locked"}
    assert len(probes) == 2


def test_all_short_round_cutoffs_include_the_nearest_losing_score():
    for n in range(2, 9):
        for score in range(1, n + 1):
            goal = DEADLINE.replace("四回合", f"{n}回合").replace("满三分", f"满{score}分")
            spec, main, probes = routes(goal)
            assert spec["paths"]["main"].count("core") == score
            assert spec["paths"]["loss"].count("core") == score - 1
            for i, plan in enumerate(main + probes):
                name = list(spec["paths"])[i // len(DEVICES)]
                wins = spec["paths"][name].count("core") >= score
                assert [s.expect.value for s in plan.steps if s.expect.path == "outcome"] == [
                    "won" if wins else "lost"]
                stages = [s.expect.value for s in plan.steps if s.expect.path == "phase"]
                assert stages[:n + 1] == ["playing"] * n + ["done"]


def test_named_inputs_and_weighted_rewards_use_only_the_brief():
    text = ("做一款运输游戏。用 Enter 或 #begin 开始，按 R 或 #again 重开。phase 用 ready、playing、done。"
            "分别装载3、7、1、4袋信，初始有一格电，最多两格。按 F 或点 #give 耗一格电放行当前船只并送达全部信袋。"
            "按 C 或点 #store 补一格电，放弃当前船只。没电时不能放行，补电即使已满也消耗这一回合。四回合结束显示总送达量。")
    spec, main, probes = routes(text)
    assert not spec["convention"] and spec["model"]["rewards"] == [3, 7, 1, 4]
    assert spec["sources"]["input_core"] == "按 F 或点 #give"
    assert [s.selector for s in main[1].steps if s.action == "touch"] == [
        "#begin", "#store", "#give", "#store", "#give", "#again"]
    assert [s.expect.value for s in main[0].steps if s.expect.path == "score"][-2:] == [11, 0]
    assert [s.expect.value for s in probes[0].steps if s.expect.path == "score"][:3] == [0, 3, 3]
    assert [s.expect.value for s in probes[0].steps if s.expect.path == "score"][-1] == 4
    assert all(any(s.action == "wait" for s in plan.steps) for plan in main + probes)
    for old, new in (("7、1", "7"), ("F 或点 #give", "F"), ("#give", "#store"), ("F 或", "C 或"),
                     ("没电时不能放行", "允许透支"), ("放弃当前船只", "放弃当前飞机"), ("四回合", "三回合")):
        assert rules.compile_rules(text.replace(old, new)) is None


@pytest.mark.parametrize("goal", [
    "例如，" + COMBO, "只写简介“" + MINE + "”", "不能" + UNDO, "不需要" + DEADLINE,
    "项目说明\n项目背景：" + MINE, "取消撤回。" + UNDO, "不要" + GATE,
    UNDO.replace("三分", "两分"), UNDO.replace("可以撤回上一步", "支持多步撤回"),
    UNDO.replace("可以撤回上一步，", ""), UNDO + "按Q撤回。", UNDO + "重开后回到菜单。",
    GATE.replace("两把", "零把"), GATE.replace("两回合", "四回合"), GATE.replace("提前进入无效，", ""),
    GATE.replace("初始零把", "初始一把"), GATE + "等待每次消耗1点时间。", GATE + "第二关后还有第三关。",
    COMBO.replace("三把", "六把").replace("体力2点", "体力0点").replace("消耗1点", "消耗2点"),
    DEADLINE.replace("满三分", "满五分"), DEADLINE.replace("否则失败", ""), DEADLINE.replace("跳过不得分。", ""),
    DEADLINE.replace("跳过不得分", "跳过加1分"), DEADLINE + "提前结算。",
    MINE.replace("采集无效", "采集仍然得分"), MINE.replace("上限3点", "能量上限3点"),
    MINE.replace("体力2点", "体力4点"), MINE.replace("上限3点", "上限0点"), MINE.replace("消耗1点", "消耗0点"),
    MINE.replace("恢复1点", "恢复0点"), MINE.replace("恢复1点体力", "恢复1点能量"),
    MINE.replace("体力不足时采集无效", "体力不足时攻击无效"), MINE + "额外奖励一分。",
    MINE + "初始体力1点。", MINE + "观测字段 gems 表示得分。", MINE + "开启随机事件。",
    MINE + "长按攻击。", MINE + "按 Z 或点 #undo 撤回。", MINE + "改为按两次才消耗。",
])
def test_turn_rules_decline_incomplete_or_conflicting_facts(goal):
    assert rules.compile_rules(goal) is None


def test_rule_is_bound_to_the_unmodified_contract_and_inputs():
    state = dict(acceptance=dict(goal=COMBO, scope="game"), prompt=COMBO,
                 game_production={}, remix_route=dict(kind="original"))
    rules.freeze(state)
    assert rules.active(state)
    state["game_production"]["play_rules"]["paths"]["main"][0] = "enter"
    assert not rules.active(state)
    rules.freeze(state)
    state["game_production"]["play_rules"]["model"]["delay"] = 1
    assert not rules.active(state)


@pytest.mark.parametrize("old,new", [
    ("keys,power", "power"), ("unlocked,score", "score"), ('KeyZ:"undo"', 'KeyZ:"act"'),
    ('KeyW:"wait"', 'KeyW:"start"'), ('KeyE:"enter"', 'KeyE:"wait"'), ("mapping[e.code]", "mapping[e.key]"),
])
def test_readiness_requires_every_effect_and_input(old, new):
    rule = rules.compile_rules(COMBO)
    assert rules.source_matches(rule, {"src/main.js": SOURCE})
    assert not rules.source_matches(rule, {"src/main.js": SOURCE.replace(old, new)})


def test_lowercase_key_comparison_must_use_the_registered_event():
    from ruojing.runtime.play_hints import candidates
    source = """window.addEventListener('keydown', e=>{const k=e.key.toLowerCase(); if(k==='enter') start();});"""
    assert candidates(source).keys == ["Enter"]
    for before, after in (("e.key", "other.key"), ("k===", "other==="), ("keydown", "keyup"), ("enter", "start")):
        assert "Enter" not in candidates(source.replace(before, after)).keys


def test_composed_resource_and_gate_boundaries():
    from itertools import product

    accepted = set()
    sizes = product(range(1, 7), (1, 2, 3), (0, 1, 2), (1, 2), (1, 2), (0, 1, 3), (False, True))
    for n, cap, initial, cost, refill, delay, undo in sizes:
        wait = f"后等待{delay}回合才能" if delay else "即可"
        text = (f"做一款开锁游戏。初始零把钥匙，初始体力{initial}点，上限{cap}点，"
                f"每次收集消耗{cost}点体力并获得一把钥匙，体力不足时收集无效，休息恢复{refill}点体力，"
                f"集齐{n}把钥匙{wait}解锁第二关，提前进入无效，进入第二关即通关。"
                + ("可以撤回上一步，连续撤回无效。" if undo else ""))
        spec = rules.compile_rules(text)
        if not spec:
            continue
        assert max(initial, cost, refill) <= cap
        model = Rules(**spec["model"])
        accepted.add((delay, undo))
        main, _ = Walk.model_validate(rules.walk_data(spec)).routes(DEVICES)
        probes = turn_play.probes(spec, DEVICES)
        assert len(probes) + len(main) <= 10
        expected = {"main", "empty", "locked"} | ({"early"} if delay else set()) | ({"undo"} if undo else set())
        assert set(spec["paths"]) == expected
        for name, path in spec["paths"].items():
            trace = list(model.trace(path))
            assert all(0 <= state.power <= cap for _, state, _ in trace)
            _, last, denied = trace[-1]
            if name == "main":
                assert last.done and last.points == n and last.waited == delay and not any(x[2] for x in trace)
            elif name == "locked":
                assert last.points == n - 1 and denied
            elif name == "early":
                assert last.points == n and last.waited == delay - 1 and denied
            elif name == "empty":
                assert last.power < cost and denied
            elif name == "undo":
                before, after, restored, repeated, replayed = trace[-5:]
                assert restored[1] == before[1] == repeated[1] and repeated[2]
                assert after[1] == replayed[1] and not replayed[2]
    assert accepted == set(product((0, 1, 3), (False, True)))


def test_explicit_plan_has_priority_over_composed_predictions(maker, monkeypatch):
    from test_paired_play import plan
    state = maker.ctx.state
    state.update(prompt=COMBO, remix_route=dict(kind="original"))
    state["acceptance"].update(scope="game", goal=COMBO)
    rules.freeze(state)
    seen = []

    def read(agent, path):
        assert path == "playthrough.json"
        return json.dumps(plan()).encode()

    async def smoke(*args):
        return True

    async def tool(agent, revision, name, args):
        seen.append(args)

    monkeypatch.setattr(paired_play, "_input", read)
    monkeypatch.setattr(paired_play, "smoke", smoke)
    monkeypatch.setattr(paired_play, "_call", tool)
    assert not asyncio.run(paired_play.assist(maker))
    assert len(seen) == 1 and seen[0]["steps"][1]["expect"]["path"] == "lights"
