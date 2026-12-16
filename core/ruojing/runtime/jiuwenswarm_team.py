"""Opt-in openJiuwen Agent Teams SwarmFlow bridge, independent of single-task ACP."""
import asyncio
import json
import os
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StrictFloat

ROLES = ("minimal", "contrast")


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    value: StrictFloat = Field(ge=-1_000_000, le=1_000_000)


class TeamReply(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    proposals: list[Proposal | None] = Field(max_length=2)
    calls: dict[str, int | None]
    spent: int = Field(ge=0)

    def accounted(self):
        if set(self.calls) != set(ROLES) or not all(v and v > 0 for v in self.calls.values()):
            return None
        return self.spent if sum(self.calls.values()) == self.spent else None


def _configuration():
    root = Path(os.environ.get("RUOJING_AGENT_CORE", ""))
    python = Path(os.environ.get("RUOJING_SWARM_PYTHON", ""))
    base = os.environ.get("RUOJING_SWARM_BASE_URL", "").rstrip("/")
    model = os.environ.get("RUOJING_SWARM_MODEL", "").strip()
    try:
        url = urlsplit(base)
        if (not model or not url.hostname or url.username is not None or url.query or url.fragment
                or not (url.scheme == "https" or url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"})
                or not python.is_absolute() or not python.is_file() or not root.is_absolute()
                or not (root / "openjiuwen/agent_teams/workflow/engine/runner.py").is_file()):
            return None
    except (ValueError, OSError):
        return None
    return python, dict(root=str(root), url=base + "/chat/completions", model=model,
                        key=os.environ.get("RUOJING_SWARM_API_KEY", ""))


def available():
    return _configuration() is not None


async def propose(run_id, goal, parameter, observation, budget):
    config = _configuration()
    if not config:
        raise ValueError("未配置 SwarmFlow 独立环境和模型，请参阅 README 或选择本地规则。")
    python, settings = config
    # No user notes, filenames, project paths, source files, or game-provided strings.
    prompt = json.dumps(dict(goal=goal, parameter=parameter.model_dump(include={"id", "min", "max", "step", "value"}),
                             observed=observation), separators=(",", ":"))
    data = dict(settings, id=run_id, prompt=prompt, budget=budget)
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP") if k in os.environ}
    with tempfile.TemporaryDirectory() as work:
        proc = await asyncio.create_subprocess_exec(
            str(python), "-I", "-B", "-X", "utf8", str(Path(__file__).with_name("swarmflow_worker.py").resolve()),
            env=env, cwd=work, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, creationflags=0x08000000 if os.name == "nt" else 0)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(json.dumps(data).encode()), timeout=48)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        if proc.returncode or len(out) > 4096:
            raise ValueError("SwarmFlow 运行失败，请检查独立环境和模型。")
        return TeamReply.model_validate_json(out)
