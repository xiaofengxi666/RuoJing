"""Measure new Web projects through Team.start with a local, read-only scripted model."""
import argparse
import asyncio
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "core"))


PROMPTS = json.loads((HERE.parent / "game-mind-flash-20261214/evidence.json").read_bytes())["prompts"]
READS = json.loads((HERE / "reads.json").read_bytes())


class Recorder:
    def __init__(self, batches):
        self.batches = batches
        self.requests = []

    async def chat(self, messages, tools=None, **kwargs):
        from ruojing.llm import ChatResult, LLMError, ToolCall
        from ruojing.model_policy import estimate_tokens

        # A separate art-direction request in the traditional profile has no maker tools.
        names = [s["function"]["name"] for s in tools or []]
        if "write_file" not in names:
            raise LLMError("Offline auxiliary request", code="fixture_end")
        index = len(self.requests)
        self.requests.append({"input": estimate_tokens(messages, tools), "tools": names})
        if index >= len(self.batches):
            raise LLMError("Stop before the next decision", code="fixture_end")
        calls = []
        for i, (name, args) in enumerate(self.batches[index]):
            if name not in names or name not in {"read_file", "list_files", "lookup_api", "discover_tools"}:
                raise ValueError(f"Unexpected read {name} at step {index + 1}")
            calls.append(ToolCall(f"read_{index}_{i}", name, json.dumps(args)))
        return ChatResult(content="", tool_calls=calls, usage=dict(prompt_tokens=10, completion_tokens=5))


async def measure(dest, case, mode, batches):
    from ruojing.services import Services
    from ruojing.tools import builtin  # noqa: F401 - register the Web tools
    from ruojing.runtime.team import Team

    recorder = Recorder(batches)
    service = Services.create(dest, model=recorder)
    try:
        service.settings.update(dict(
            llm=dict(model="deepseek-flash", temperature=0.2, max_tokens=32768),
            agent=dict(web_free_creation=mode != "focused", web_game_mind=mode in {"mind", "draft"},
                       web_game_mind_draft=mode == "draft")))
        project = service.storage.create_project(case, "web", "2d")
        team = Team(service)
        run = team.start(project["id"], PROMPTS[case], mode="agent", creation_stage="deliver", quality="high",
                         game_wiki_enabled=False, knowledge_enabled=False, generation_options=dict(image=False, model3d=False))
        await team.active[run["id"]]
        task = run["tasks"][0]
        diag = task["diagnostics"]
        if (len(recorder.requests) != len(batches) + 1 or task.get("tool_errors")
                or diag.get("creation_context", {}).get("status") != "ready"):
            raise RuntimeError((mode, case, task.get("error"), task.get("tool_errors")))
        return dict(inputs=[r["input"] for r in recorder.requests], first_tools=len(recorder.requests[0]["tools"]),
                    last_tools=recorder.requests[-1]["tools"], focus=diag.get("opening_progress", {}).get("reads"),
                    drafting=bool(run["game_production"].get("game_mind_draft")))
    finally:
        service.preview.close()


async def collect():
    rows = {}
    for case in ("light", "bell", "parcel", "garden"):
        for source, mode in (("current", "default"), ("mind", "mind"), ("compact", "default"),
                             ("draft", "draft"), ("focused", "focused")):
            key = f"{source}/{case}"
            with TemporaryDirectory() as home:
                batches = READS[key] if source in {"current", "mind", "compact"} else []
                rows[key] = await measure(Path(home), case, mode, batches)
    return rows


def control():
    """Import only the three pre-change modules, keeping other local changes identical."""
    import ruojing.runtime

    names = ("starter_context", "web_creation", "opening_progress")
    with TemporaryDirectory() as home:
        for name in names:
            source = subprocess.check_output(["git", "show", f"23c848e:core/ruojing/runtime/{name}.py"], cwd=ROOT)
            (Path(home) / f"{name}.py").write_bytes(source)
        ruojing.runtime.__path__.insert(0, home)
        try:
            rows = asyncio.run(collect())
            for name in names:
                if Path(sys.modules[f"ruojing.runtime.{name}"].__file__).parent != Path(home):
                    raise RuntimeError(f"Control did not use the original {name}")
            return rows
        finally:
            ruojing.runtime.__path__.remove(home)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--control", action="store_true", help="Use the three opening modules from 23c848e")
    args = parser.parse_args()
    print(json.dumps(control() if args.control else asyncio.run(collect()), indent=2))
