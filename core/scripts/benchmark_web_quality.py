"""Run the Web quality suite. Generation runs in a fresh interpreter for each frozen source tree."""
import asyncio
import json
import os
import sys
import time
from pathlib import Path


async def generate(folder):
    from ruojing.benchmark import MeteredModel, save
    from ruojing.credentials import SecretFilter
    from ruojing.llm import ChatResult, OpenAICompatible, ToolCall
    from ruojing.runtime.team import Team
    from ruojing.services import Services

    job = json.loads((folder / "job.json").read_text("utf-8"))
    fixture = job.get("fixture", False)
    config = (dict(base_url="", api_key="", model="controlled-static-page") if fixture else
              dict(base_url=os.environ["RJ_TEST_URL"], api_key=os.environ["RJ_TEST_KEY"], model=os.environ["RJ_TEST_MODEL"]))
    # 基准不重试模型请求；工具回合后的首事件等待固定为整体读超时，避免大上下文预填充被短阈值判为挂死。
    config.update(temperature=0.2, max_tokens=32768, post_tool_first_event_timeout=120)
    # 两组都允许在收到输出前对连接失败、超时、5xx、429 重试一次，每次尝试占一个请求名额。
    meter = MeteredModel(config, job["max_requests"], retry_transient=True)
    # 与产品默认读超时一致：长工具参数可能整段推送，120 秒的块间静默会被误判为断流。
    meter.client = OpenAICompatible(lambda: meter.config, retries=0, stream_retries=0, rate_retries=0, timeout=300)
    if fixture:
        class StaticPage:
            async def chat(self, messages, tools=None, **options):
                steps = [("read_file", {"path": "index.html"}),
                         ("write_file", {"path": "index.html", "content": "<html><title>Fixture</title>Fixture</html>"})]
                completed = sum(m["role"] == "tool" for m in messages)
                if completed >= len(steps):
                    return ChatResult(content="Done.")
                name, args = steps[completed]
                return ChatResult(tool_calls=[ToolCall(id=f"fixture{completed}", name=name, arguments=json.dumps(args))])
        meter.client = StaticPage()
    svc = Services.create(folder / "home", model=meter)
    result = dict(status="failed", project_id=None)
    started = time.monotonic()
    try:
        provider = job.get("image_provider", "none")
        settings = {"engines": {"browser_path": job["browser"]},
                    # 运行时从 settings 读取单次输出上限，计量模型配置里的 max_tokens 不会传到专家请求。
                    "llm": {"model": config["model"], "vision_model": job.get("vision_model") or config["model"],
                            "max_tokens": config["max_tokens"]},
                    "agent": {"max_run_tokens": job["max_run_tokens"]}}
        if provider != "none":
            image_options = {option: value for option, key in (
                ("model", "RJ_TEST_IMAGE_MODEL"), ("base_url", "RJ_TEST_IMAGE_URL")) if (value := os.getenv(key))}
            settings["image"] = {"default": provider, provider: image_options}
        svc.settings.update(settings)
        if provider != "none":
            image_key = os.environ["RJ_TEST_IMAGE_KEY"]
            # The isolated project and its reports can be shared. Keep the key in memory.
            svc.settings.get(f"image.{provider}")["api_key"] = image_key
            svc.settings.redact = SecretFilter([config["api_key"], image_key])
        svc.reload()
        project = svc.storage.create_project(job["case"], "web", job["dimension"])
        pid = project["id"]
        svc.ensure_scaffold(pid)
        result.update(project_id=pid, initial_revision=svc.storage.game_revision(pid))
        team = Team(svc)
        run = team.start(pid, job["prompt"], mode="agent", production_route="engine", quality="high",
                         creation_stage="deliver", game_wiki_enabled=False,
                         generation_options={"image": provider != "none", "model3d": False})
        try:
            await asyncio.wait_for(asyncio.shield(team.active[run["id"]]), job["timeout"])
        except TimeoutError:
            await team.cancel(run["id"])
            result["timed_out"] = True
        result.update(status=run["status"], error=run.get("error"), run_id=run["id"],
                      final_revision=svc.storage.game_revision(pid),
                      game=svc.storage.game_dir(pid).relative_to(folder).as_posix(),
                      production=run.get("production"), acceptance=run.get("acceptance"),
                      remix_route=run.get("remix_route"),
                      run_file=(svc.storage.project_dir(pid) / "runs" / (run["id"] + ".json")).relative_to(folder).as_posix())
        if fixture:
            result["static_entry_written"] = svc.storage.read_game_file(pid, "index.html").strip() == "<html><title>Fixture</title>Fixture</html>"
    finally:
        result.update(seconds=round(time.monotonic() - started, 2), model=config["model"],
                      requests=meter.calls, usage=meter.usage, usage_complete=meter.usage_complete)
        save(folder / "generation.json", result)
        svc.preview.close()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--generate"]:
        runtime, folder = map(Path, sys.argv[2:])
        sys.path.insert(0, str(runtime / "core"))
        asyncio.run(generate(folder))
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from ruojing.web_quality_benchmark import main
        raise SystemExit(main())
