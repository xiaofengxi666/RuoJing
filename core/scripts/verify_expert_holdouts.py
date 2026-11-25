"""Replay the specialists' frozen routes in Chromium against the three held-out games."""
import argparse
import asyncio
import hashlib
import json
import sys
from html import escape
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE))

from ruojing.acceptance import normalize_contract
from ruojing.benchmark import save
from ruojing.playtesting import PlayScenario
from ruojing.services import Services
from scripts.verify_expert_cases import grade

ROUTES = CORE / "scripts/fixtures/expert-holdout-routes.json"
CASES = {
    "fare": dict(title="渡口预订", buttons={"reserve":"订舱","cancel":"取消","depart":"发船"},
        fields={"wallet":"钱包","deposit":"押金","trips":"航次"}, target="route_1", control="route_2",
        original="wallet += deposit;", fault="wallet += 0;", path="wallet", faulty_value=2,
        source="""let wallet = 5, deposit = 0, trips = 0;
function act(button) {
  if (button === 'reserve' && !deposit && wallet >= 3) { wallet -= 3; deposit = 3; }
  if (button === 'cancel' && deposit) { wallet += deposit; deposit = 0; }
  if (button === 'depart' && deposit) { deposit = 0; trips++; }
  return {wallet, deposit, trips};
}"""),
    "beacon": dict(title="灯塔栈道", buttons={"advance":"前进","light":"点亮信标","fall":"跌落"},
        fields={"position":"位置","checkpoint":"检查点"}, target="route_2", control="route_1",
        original="position = checkpoint;", fault="position = 0;", path="position", faulty_value=0,
        source="""let position = 0, checkpoint = 0;
function act(button) {
  if (button === 'advance') position = Math.min(3, position + 1);
  if (button === 'light' && position === 1) checkpoint = position;
  if (button === 'fall') position = checkpoint;
  return {position, checkpoint};
}"""),
    "undo": dict(title="车站告示牌", buttons={"a":"甲","b":"乙","undo":"撤销","redo":"重做"},
        fields={"display":"告示"}, target="route_2", control="route_1",
        original="future.length = 0;", fault="/* keep the obsolete branch */", path="display", faulty_value="甲乙",
        source="""let display = '';
const past = [], future = [];
function act(button) {
  if (button === 'a' || button === 'b') {
    past.push(display);
    display += button === 'a' ? '甲' : '乙';
    future.length = 0;
  } else if (button === 'undo' && past.length) {
    future.push(display);
    display = past.pop();
  } else if (button === 'redo' && future.length) {
    past.push(display);
    display = future.pop();
  }
  return {display};
}"""),
}
RENDER = """
const outputs = [...document.querySelectorAll('output')];
function render(state) {
  for (const output of outputs) output.value = String(state[output.id]);
}
for (const button of document.querySelectorAll('button')) {
  button.addEventListener('click', () => render(act(button.id)));
}
render(act(null));
window.__ruojingInspect = () => Object.fromEntries(outputs.map(output =>
  [output.id, output.dataset.type === 'number' ? Number(output.value) : output.value]));
"""


def page(case, start):
    buttons = " ".join(f'<button id="{key}">{escape(label)}</button>' for key, label in case["buttons"].items())
    outputs = []
    for key, label in case["fields"].items():
        data_type = "number" if isinstance(start[key], int) else "text"
        outputs.append(f'<p>{escape(label)} <output id="{key}" data-type="{data_type}"></output></p>')
    return (f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>{case["title"]}</title>'
            f'<h1>{case["title"]}</h1><main>{"".join(outputs)}{buttons}</main>'
            '<script type="module" src="main.js"></script></html>')


def scenario(route, identity):
    steps = []

    def observe(fields, click=None):
        for index, (key, value) in enumerate(fields.items()):
            step = dict(action="inspect", label=f"{key} = {value}",
                        expect=dict(criterion_id=identity, area="progress" if click else "start", path=key, value=value))
            if click and index == 0:
                step.update(action="click", selector="#" + click, label=f"{click} → {key} = {value}")
            steps.append(step)

    observe(route["start"])
    for step in route["steps"]:
        observe(step["expect"], step["click"])
    steps[-1]["capture"] = True
    return PlayScenario.model_validate(dict(name=route["name"], steps=steps))


async def verify(output):
    output.mkdir(parents=True, exist_ok=False)
    authors = json.loads(ROUTES.read_bytes())
    svc = Services.create(output / "home")
    results = {}
    try:
        for case_id, case in CASES.items():
            routes = authors[case_id]["routes"]
            route_hash = hashlib.sha256(json.dumps(routes, ensure_ascii=False, indent=2).encode()).hexdigest()
            if route_hash != authors[case_id]["routes_sha"]:
                raise ValueError(f"Frozen route digest mismatch for {case_id}")
            scenarios, criteria = [], []
            for i, route in enumerate(routes, 1):
                identity = f"route_{i}"
                plan = scenario(route, identity)
                scenarios.append(plan)
                criteria.append(dict(id=identity, method="playtest", description=plan.name,
                                     procedure=" → ".join(step.label for step in plan.steps), regression=True))
            contract = normalize_contract(dict(goal=case["title"], scope="increment", criteria=criteria,
                web_coverage=dict(devices=["desktop"], areas=["start","progress"])), "web")
            pid = svc.storage.create_project(case["title"], "web", "2d")["id"]
            svc.storage.write_game_file(pid, "index.html", page(case, routes[0]["start"]))
            correct = case["source"] + RENDER
            if correct.count(case["original"]) != 1:
                raise ValueError(f"Ambiguous mutation for {case_id}")
            svc.storage.write_game_file(pid, "main.js", correct)
            initial = svc.storage.game_revision(pid)
            svc.storage.write_game_file(pid, "main.js", correct.replace(case["original"], case["fault"]))
            faulty = await grade(svc, pid, contract, scenarios, case, True)
            svc.storage.write_game_file(pid, "main.js", correct)
            repaired = await grade(svc, pid, contract, scenarios, case, False)
            if repaired["revision"] != initial or faulty["revision"] == initial:
                raise ValueError(f"Unexpected source revision in {case_id}")
            results[case_id] = dict(project=pid, role=authors[case_id]["role"], routes_sha=route_hash,
                                    faulty=faulty, repaired=repaired)
            save(output / "report.json", results)
            print(case_id, faulty["qa"]["passed"], repaired["qa"]["passed"], flush=True)
    finally:
        svc.preview.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    asyncio.run(verify(parser.parse_args().output.resolve()))
