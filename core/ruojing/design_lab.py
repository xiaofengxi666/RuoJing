"""One metered design commission. Model output is game data, never executable code."""
import asyncio
import hashlib
import json
import time
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .benchmark_data import model_credentials
from .credentials import SecretFilter
from .llm import LLMError, parse_json
from .playtest_assets import read_json
from .storage import _write_json

AXES = {
    "links": ("在每格边缘用短刻线标出所有联动方向", "clarity"),
    "feedback": ("为本次翻转的格子保留描边，直到下一次操作", "feel"),
    "shape": ("亮暗除颜色外还用不同剪影区分", "art"),
    "story": ("把每关的一句故事从开局移至解开时展示", "again"),
    "finale": ("让末关的每条最短解都需要至少点一次亮格", "again"),
}
GENERATION_AXES = tuple(axis for axis in AXES if axis != "finale")
OUTPUT_LIMIT = 3072
TIMEOUT = 120
Text = Annotated[str, Field(min_length=2, max_length=96, pattern=r"^[\u3400-\u9fff，。！？、：；‘’“”《》…·—]+$")]
Cell = Annotated[int, Field(ge=1, le=9)]


class Data(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Level(Data):
    name: Text = Field(max_length=6)
    line: Text = Field(max_length=18)
    presses: list[Cell] = Field(min_length=1, max_length=3)


class Concept(Data):
    title: Text = Field(max_length=7)
    sky: Literal["jade", "plum", "indigo"]
    emblem: Literal["lotus", "star", "shell"]
    rule: Literal["cross", "diagonal"]
    levels: list[Level] = Field(min_length=3, max_length=3)
    hypothesis: Text
    risk: Text

    @model_validator(mode="after")
    def progression(self):
        for count, level in enumerate(self.levels, 1):
            if len(level.presses) != count or len(set(level.presses)) != count:
                raise ValueError("三关须分别提供一、二、三个不同格子")
        if self.levels[0].presses == [5]:
            raise ValueError("第一关不能以中心格为解")
        return self


class Commission(Data):
    games: list[Concept] = Field(min_length=2, max_length=2)

    @model_validator(mode="after")
    def contrast(self):
        first, second = self.games
        if any(getattr(first, key) == getattr(second, key) for key in ("title", "rule", "sky", "emblem")):
            raise ValueError("两款实验需不同题材、美术与联动规则")
        return self


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def brief(axis):
    if axis not in GENERATION_AXES:
        raise ValueError("末关对照只使用已有设计和本地筛关，不调用模型")
    return f"""设计两款原创中文夜景解谜小品。玩家要点亮九格，点一格会翻转自己和相邻格的亮暗。
两款分别用 cross（上下左右）与 diagonal（四个斜角）。同样测试一个变量：{AXES[axis][0]}。
请设计有记忆点的世界与三幕微故事，关卡要教玩家看懂联动，再解决相互抵消，不要致敬现成作品。
仅返回 JSON 对象，唯一字段 games 是两个对象的数组。每款字段严格如下：
title 二到六个汉字，sky 从 jade/plum/indigo 选一，emblem 从 lotus/star/shell 选一，rule 从 cross/diagonal 选一。
两款的 title、sky、emblem、rule 分别不能相同。hypothesis 是这个变量可能如何改变玩家行为，risk 是可能适得其反的情形，各一句中文。
levels 数组三项，每项仅有 name（二到四个汉字）、line（剧情，每句六到十四个汉字）、presses（从全亮逆推开局的数字数组）。
九格从左到右从上到下编号一到九，三关 presses 分别取一、二、三个不同的整数，第一关不要取五。
所有中文文本只能使用汉字和中文标点，不用数字、英文、空格或换行。不要在玩家看到的文本里提及实验、符号、解法或模型。"""


def credentials(path: Path):
    return model_credentials(path, default_v1=True)


async def generate(env_file, output, axis, *, direct=False):
    from .benchmark import MeteredModel

    config = credentials(env_file)
    prompt = brief(axis)
    output.mkdir(parents=True, exist_ok=False)
    meter = MeteredModel(dict(config, max_tokens=OUTPUT_LIMIT, temperature=.7, use_environment_proxy=not direct), 1)
    started = time.monotonic()
    receipt = dict(version=1, axis=axis, mode="live", direct=direct, status="failed", prompt_sha256=digest(prompt),
                   model_sha256=digest(config["model"]), request_limit=1, output_limit=OUTPUT_LIMIT, timeout=TIMEOUT)
    try:
        result = await asyncio.wait_for(meter.chat([dict(role="user", content=prompt)]), TIMEOUT)
        clean = SecretFilter((config["api_key"], config["base_url"]))
        if clean(result.content) != result.content:
            raise ValueError("模型返回中含私有配置")
        games = Commission.model_validate(parse_json(result.content)).model_dump()["games"]
        receipt.update(status="completed", games=games, games_sha256=digest(games))
    except Exception as error:
        receipt["error"] = type(error).__name__
        if isinstance(error, LLMError):
            receipt.update(http_status=error.status, code=error.code, transport=error.transport_error)
        raise ValueError("生成未完成；仅记录错误类型和用量，不自动重试。") from None
    finally:
        receipt.update(requests=meter.calls, responses=meter.responses,
                       attempts=sum(record.get("network_attempts", 0) for record in meter.call_records),
                       tokens=meter.usage if meter.usage_complete else None,
                       elapsed_ms=round(1000 * (time.monotonic() - started)))
        _write_json(output / "generation.json", receipt)
        await meter.client.aclose()
    return receipt


def load_generation(path):
    receipt = read_json(path, limit=32000)
    if (not isinstance(receipt, dict) or receipt.get("mode") != "live" or receipt.get("status") != "completed" or receipt.get("version") != 1
            or not all(receipt.get(key) == 1 for key in ("requests", "responses", "attempts"))
            or receipt.get("axis") not in GENERATION_AXES or receipt.get("games_sha256") != digest(receipt.get("games"))
            or receipt.get("prompt_sha256") != digest(brief(receipt["axis"]))):
        raise ValueError("需要完整且未修改的真实生成记录")
    return receipt, Commission(games=receipt["games"]).games
