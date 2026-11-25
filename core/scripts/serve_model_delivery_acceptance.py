"""Isolated model-delivery and replay UI fixture; no model or Blender calls."""
import argparse
import json
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from ruojing.app import app
from ruojing.modeling.gltf import write_glb
from ruojing.project_rules import freeze_task_rules
from ruojing.runtime.team import Team
from ruojing.security import Access
from ruojing.services import Services

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--output", required=True, type=Path)
parser.add_argument("--port", required=True, type=int)
args = parser.parse_args()


class NoModel:
    async def chat(self, *args, **kwargs):
        raise AssertionError("Replay acceptance must never invoke a model")


@asynccontextmanager
async def lifespan(application):
    application.state.access = Access()
    svc = Services.create(args.output, model=NoModel())
    team = Team(svc)
    application.state.services, application.state.team = svc, team
    project = svc.storage.create_project("模型交付与日志验收", "web", "3d")
    pid, rid = project["id"], "run_delivery_fixture"
    tasks = [dict(id=tid, role=role, title=title, instructions="仅为回放界面夹具",
                  depends_on=[], status="completed", result="受控任务完成", error="", artifacts=[],
                  started_at=None, finished_at=None) for tid, role, title in (
                      ("model", "modeler", "创建宝箱模型"), ("review", "qa", "检查交付报告"))]
    events = []
    start = datetime(2026, 10, 24, 12, tzinfo=timezone.utc)

    def event(kind, data, task=None):
        events.append(dict(seq=len(events) + 1, ts=(start + timedelta(seconds=len(events))).isoformat(),
            type=kind, data=data, project_id=pid, run_id=rid, task_id=task, agent="modeler" if task else None))

    event("run.status", {"status": "running"})
    event("plan.created", {"summary": "先建模，再检查交付",
          "tasks": [{**task, "status": "pending", "result": ""} for task in tasks]})
    event("task.status", {"status": "running"}, "model")
    event("agent.message", {"text": "历史对话：先构建宝箱主体，再检查透视图。"}, "model")
    event("tool.started", {"call_id": "build", "tool": "build_parametric_model",
          "arguments": {"name": "chest"}}, "model")
    event("tool.completed", {"call_id": "build", "tool": "build_parametric_model",
          "ok": True, "output": "历史工具输出：384px 预览已生成。"}, "model")
    event("task.status", {"status": "completed", "result": "宝箱构建完成"}, "model")
    event("task.status", {"status": "running"}, "review")
    event("agent.message", {"text": "检查记录：外部贴图缺失时不能宣称交付完整。"}, "review")
    event("task.status", {"status": "completed", "result": "交付报告已核对"}, "review")
    event("run.status", {"status": "completed"})
    run = dict(id=rid, project_id=pid, prompt="制作宝箱并保留交付和运行记录", mode="team",
        requested_mode="team", role=None, status="completed", plan_summary="先建模，再检查交付",
        tasks=tasks, summary="界面验收夹具，不代表真实模型生成。", error="", notes=[], steering=[],
        created_at=events[0]["ts"], finished_at=events[-1]["ts"],
        usage={"prompt_tokens": 0, "completion_tokens": 0}, events=events)
    for task, folder in zip(tasks, ("addons", "levels")):
        svc.storage.write_game_file(pid, folder + "/AGENTS.md", folder + " rules v1")
        task["required_artifacts"] = [folder + "/sample.js"]
    svc.storage.write_game_file(pid, "AGENTS.md", "global project rules")
    run["context"] = svc.context_snapshot(project, run["prompt"], [])
    run["context"]["task_rules"] = {}
    freeze_task_rules(svc, run, tasks)
    svc.storage.save_run(run)
    glb = svc.storage.new_asset_path(pid, "model", ".glb", "external_reference")
    glb.write_bytes(write_glb({"asset": {"version": "2.0"}, "images": [{"uri": "missing_texture.png"}]}, None))
    validation = svc._write_validation_report(pid, glb, source="generated", stats={},
        extra={"checks": {"inspect": {"status": "not_run"}, "preview": {"status": "not_run"}}})
    paths = [svc.storage.project_dir(pid) / "runs" / f"{rid}.json",
             svc.storage.project_dir(pid) / "runs" / f"{rid}.events.jsonl", glb,
             svc.storage.project_dir(pid) / validation["path"]]
    (args.output / "manifest.json").write_text(json.dumps(dict(project_id=pid, run_id=rid,
        event_count=len(events), immutable_paths=[str(path) for path in paths], report_url=validation["url"]),
        ensure_ascii=False), encoding="utf-8")
    try:
        yield
    finally:
        await team.shutdown()
        svc.preview.close()


app.router.lifespan_context = lifespan
uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)
