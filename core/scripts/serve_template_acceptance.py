"""Disposable UI fixture with synthetic acceptance and a controlled authoring model."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn

from ruojing.app import app
from ruojing.events import now
from ruojing.examples_api import EXAMPLES, _game_files
from ruojing.llm import ChatResult
from ruojing.services import Services
from ruojing.storage import new_id
from ruojing.workspaces import WorkspaceSkillInput


class FixtureModel:
    async def chat(self, messages, tools=None, **kwargs):
        text = messages[0]["content"]
        if "沉淀「专属技能」" in text:
            data = dict(skill=dict(name="跑酷改造检查", description="改造跑酷主题后检查玩法", roles=["web_engineer"],
                activation="on_demand", instructions="保留键盘与触屏控制；检查得分、碰撞和重开。"), reason="合成方法草稿，仅验证候选保存流程。")
        elif "整理一个供创作者再次使用的模板草稿" in text:
            data = dict(name="星海跑酷模板", description="复用躲避与计分玩法，替换主题和难度。", tags=["跑酷", "Web"],
                instructions="先试玩固定副本；修改视觉主题后复查键盘、触屏、计分和重开。", customizations=[
                    dict(key="theme", label="主题", description="替换背景与角色风格", default_value="星海")])
        else:
            raise RuntimeError("This fixture only supports template and Skill authoring, never live generation")
        return ChatResult(content=json.dumps(data, ensure_ascii=False), usage=dict(prompt_tokens=40, completion_tokens=30))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    services = Services.create(args.output, model=FixtureModel())
    store = services.storage
    project = store.create_project("星海跑酷 · 隔离验收夹具", "web", "2d")
    pid = project["id"]
    for name, data in _game_files(EXAMPLES / "meteor-dodge"):
        store.write_game_bytes(pid, name, data)
    revision = store.game_revision(pid)
    run = dict(id=new_id("run"), project_id=pid, prompt="隔离浏览器测试：复用游戏制作成果", status="completed",
        mode="team", created_at=now(), updated_at=now(), summary="合成验收记录，不表示已验证 AI 生成质量。",
        events=[], notes=[], steering=[], sessions={}, usage={}, final_qa_id="qa", final_playtest_id="play",
        tasks=[dict(id="qa", role="qa", title="合成 QA", status="completed", dependencies=[], instructions="合成夹具",
                    qa=dict(passed=True, summary="合成 QA 记录", issues=[], checks={
                        action: dict(ok=True, revision=revision) for action in ("validate", "run")})),
               dict(id="play", role="playtester", title="合成体验", status="completed", dependencies=[], instructions="合成夹具",
                    experience=dict(passed=True, revision=revision, summary="合成体验记录", issues=[]))])
    store.save_run(run)
    version = store.history.capture(pid, kind="run_end", label="隔离合成验收版本", run=run)
    assert version["accepted"]
    services.workspaces.save_skill(pid, WorkspaceSkillInput(name="保留输入反馈", description="复用时保留控制与反馈",
        instructions="更换主题时保留键盘、触屏与重开。", roles=["web_engineer"], source_run_id=run["id"]))
    services.refresh_preview(pid)
    (args.output / "manifest.json").write_text(json.dumps(dict(project_id=pid, version_id=version["id"], run_id=run["id"])), "utf-8")
    Services.create = classmethod(lambda cls: services)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
