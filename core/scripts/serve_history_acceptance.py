"""Isolated history UI fixture. Acceptance labels are seeded facts, not live model/game scores."""
import argparse
import json
from contextlib import asynccontextmanager
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from ruojing.app import app
from ruojing.events import now
from ruojing.playtesting import PlayScenario
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext
from ruojing.security import Access
from ruojing.services import Services
from ruojing.tools.playtest import record_playtest

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--output", required=True, type=Path)
parser.add_argument("--port", required=True, type=int)
args = parser.parse_args()


@asynccontextmanager
async def lifespan(application):
    application.state.access = Access()
    svc = Services.create(args.output)
    team = Team(svc)
    application.state.services, application.state.team = svc, team
    project = svc.storage.create_project("版本与记忆验收 · 星格寻路", "web", "2d")
    pid = project["id"]
    fixture = Path(__file__).resolve().parents[1] / "benchmarks" / "fixtures" / "grid"
    for path in fixture.rglob("*"):
        if path.is_file():
            svc.storage.write_game_bytes(pid, path.relative_to(fixture).as_posix(), path.read_bytes())
    base = svc.storage.history.capture(pid, kind="run_start", label="受控验收初始工程")
    svc.storage.write_game_file(pid, "design.md", "中文界面；蓝色棋盘；重开时重置计步。\n")
    revision = svc.storage.game_revision(pid)
    evidence = []
    context = ToolContext(svc, pid, run_id="run_history_fixture")
    for device, action in (("desktop", "click"), ("mobile", "touch")):
        scenario = PlayScenario(name="重开后计步归零", device=device, steps=[
            dict(action=action, label="开始", selector="[data-action=start]"),
            dict(action=action, label="向右一步", selector="[data-action=right]", expect=dict(area="controls", path="moves", value=1)),
            dict(action=action, label="重开归零", selector="[data-action=restart]", expect=dict(area="restart", path="moves", value=0))])
        record, _ = await record_playtest(context, scenario)
        if not record["ok"]:
            raise ValueError(f'历史界面验收无法准备{device}操作记录：{record["errors"]}')
        evidence.append(record)
    run = dict(id="run_history_fixture", project_id=pid, prompt="实现蓝色棋盘与中文界面", status="completed",
        created_at=base["created_at"], final_qa_id="qa", final_playtest_id="play", summary="受控 UI 验收记录，不计入真实模型跑分。",
        notes=[dict(kind="decision", text="保留蓝色棋盘与中文界面", task_id="design"),
               dict(kind="rejected", text="不用自动翻牌：保留玩家记忆挑战", task_id="design")],
        steering=[dict(id="steer_fixture", text="重开后必须归零计步")], tasks=[
            dict(id="qa", title="受控 QA", role="qa", qa=dict(passed=True, summary="对应版本校验通过（界面夹具）",
                 checks={action: dict(ok=True, revision=revision) for action in ("validate", "run")})),
            dict(id="play", title="受控体验记录", role="playtester", experience=dict(passed=True, revision=revision,
                 summary="桌面与手机证据展示夹具；本次只验证历史操作界面。", issues=[], evidence=evidence, suggestions=[], unverified=["本次非真实模型执行"]))])
    accepted = svc.storage.history.capture(pid, kind="run_end", label="中文棋盘 · 已验收夹具", run=run, parent_id=base["id"])
    run["version_id"] = accepted["id"]
    decision = svc.storage.memory.collect(run)[0]
    svc.storage.memory.update(pid, decision["id"], rule_key="棋盘", expected_revision=1)
    change = dict(id="run_rule_fixture", project_id=pid, prompt="棋盘改为青色。", created_at=now(), status="completed",
                  steering=[dict(id="pink", text="棋盘改成粉色。"), dict(id="withdraw", text="取消棋盘配色限制。")], tasks=[])
    svc.storage.save_run(change)
    svc.storage.memory.collect(change)
    svc.storage.write_game_file(pid, "design.md", "临时改为红色棋盘，等待验收。\n")
    svc.storage.write_game_file(pid, "temporary.md", "恢复后应移除本文件。")
    svc.storage.history.capture(pid, kind="run_end", label="临时红色方案 · 未验收", parent_id=accepted["id"])
    svc.refresh_preview(pid)
    (args.output / "manifest.json").write_text(json.dumps(dict(project_id=pid, accepted_id=accepted["id"],
        accepted_revision=revision), ensure_ascii=False), "utf-8")
    try:
        yield
    finally:
        await team.shutdown()
        svc.preview.close()


app.router.lifespan_context = lifespan
uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)
