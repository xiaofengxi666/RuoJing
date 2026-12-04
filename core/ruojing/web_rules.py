"""Replay the game's production rules in QuickJS or its legacy browser origin."""
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .playtesting import game_server, probe_page
from .preview import ordinary_file
from .engines.rule_source import RULE_MODULE, inspect_rule_source
from .engines.base import run_process

Scalar = str | bool | int | float | None
StatePath = Annotated[str, Field(min_length=1, max_length=120, pattern=r"^[\w-]+(?:\.[\w-]+)*$")]
RULE_CONFIG = "src/rules.json"


class RuleRoute(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    name: str = Field(min_length=1, max_length=80)
    actions: list[str | dict[str, Scalar]] = Field(max_length=256)
    repetitions: list[Annotated[int, Field(ge=1, le=8192)]] | None = Field(None, max_length=256)
    expect: dict[StatePath, Scalar] = Field(min_length=1, max_length=24)


class RuleSuite(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    seed: int = Field(ge=0, le=4294967295)
    routes: list[RuleRoute] = Field(min_length=1, max_length=12)
    criterion_id: str | None = Field(None, pattern=r"^[a-z][a-z0-9_]{0,39}$")
    environment: Literal["rj-env"] | None = Field(None, description="使用 RJ-Env v1，断言读取完整观测对象")
    step_seconds: float | None = Field(None, gt=0, le=1, description="RJ-Env 的固定步长，默认 1/60 秒")

    @model_validator(mode="after")
    def check_routes(self):
        if self.step_seconds is not None and self.environment is None:
            raise ValueError("step_seconds 需要 environment=rj-env")
        if len({route.name for route in self.routes}) != len(self.routes):
            raise ValueError("规则路线名称需要唯一")
        for route in self.routes:
            if route.repetitions is not None and (len(route.repetitions) != len(route.actions)
                    or sum(route.repetitions) > 8192):
                raise ValueError("repetitions 必须与动作逐一对应，每条路线最多 8192 步")
        if len(self.model_dump_json(exclude_none=True).encode("utf-8")) > 65536:
            raise ValueError("规则测试输入上限为 64 KiB")
        return self


# The page exposes the same pure functions its input handlers call. Each replay starts from a fresh state.
_REPLAY = r"""(suite => {
    const {createState, step} = window.__ruojingRules;
    function replay(route) {
        let state = createState(suite.seed);
        for (const [i, action] of route.actions.entries())
            for (let n = route.repetitions?.[i] ?? 1; n > 0; n--) state = step(state, structuredClone(action));
        if (!state || typeof state !== 'object' || typeof state.then === 'function')
            throw new Error('Rules must return synchronous JSON state');
        const json = JSON.stringify(state, (key, value) => {
            if (value === undefined || typeof value === 'function' || typeof value === 'symbol' ||
                (typeof value === 'number' && !Number.isFinite(value)))
                throw new Error('Rule state contains a non-JSON value');
            return value;
        });
        if (json.length > 262144) throw new Error('Rule state exceeds 256 KiB');
        return json;
    }
    return suite.routes.map(route => {
        try {
            const first = replay(route);
            const repeatable = first === replay(route);
            const state = JSON.parse(first);
            const checks = Object.entries(route.expect).map(([path, expected]) => {
                let value = state;
                for (const key of path.split('.')) {
                    if (value === null || typeof value !== 'object' || !Object.hasOwn(value, key))
                        return {path, expected, missing: true, passed: false};
                    value = value[key];
                }
                const actual = typeof value === 'string' ? value.slice(0, 400) :
                    (value !== null && typeof value === 'object' ? '[object]' : value);
                return {path, expected, actual, passed: value === expected};
            });
            return {name: route.name, repeatable, checks, passed: repeatable && checks.every(c => c.passed)};
        } catch (error) {
            return {name: route.name, passed: false, error: String(error).slice(0, 400)};
        }
    });
})"""


class NoRuleExports(ValueError):
    pass


def read_rule_file(game: Path, name: str, limit: int) -> str:
    with ordinary_file(game, name).open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{name} 超过大小限制")
    return data.decode("utf-8-sig")


def read_rules(game: Path, *, environment: bool = False):
    source = read_rule_file(game, RULE_MODULE, 256 * 1024)
    exports, errors = inspect_rule_source(source)
    if not exports:
        if environment:
            raise NoRuleExports("RJ-Env v1 requires a createEnvironment export in src/rules.js")
        raise NoRuleExports("src/rules.js 需要导出 createState 和 step 才能无浏览器重放")
    if errors:
        raise ValueError("\n".join(errors))
    config = json.loads(read_rule_file(game, RULE_CONFIG, 65536)) if (game / RULE_CONFIG).exists() else None
    return source, config


async def run_rule_worker(payload: dict, *, batch: bool = False, mode: str | None = None) -> dict:
    command = [sys.executable, "-I", "-B", str(Path(__file__).with_name("rule_worker.py"))]
    mode = mode or ("batch" if batch else None)
    if mode:
        command.append("--" + mode)
    encoded = json.dumps(payload, allow_nan=False).encode()
    code, output = await run_process(command, input=encoded, timeout=90 if mode else 5)
    if code:
        raise ValueError("规则执行器异常退出：" + output[-500:])
    result = json.loads(output)
    if "error" in result:
        raise ValueError(result["error"])
    return result


async def simulate_rules(game: Path, suite: RuleSuite) -> dict:
    started = time.monotonic()
    environment = suite.environment == "rj-env"
    source, config = read_rules(game, environment=environment)
    data = suite.model_dump(exclude_none=True)
    if environment:
        data["step_seconds"] = suite.step_seconds or 1 / 60
    result = await run_rule_worker(dict(source=source, config=config, suite=data))
    if environment:
        result.update(environment_version=1, step_seconds=data["step_seconds"])
    return dict(ok=all(r["passed"] for r in result["routes"]), runtime="quickjs", seed=suite.seed,
                elapsed_ms=round((time.monotonic() - started) * 1000), **result)


async def check_rules(ctx, suite: RuleSuite) -> dict:
    if ctx.project["engine"] != "web":
        raise ValueError("规则路线测试适用于 Web 游戏")
    store = ctx.services.storage
    game = store.game_dir(ctx.project_id)
    contract = ctx.state.get("acceptance")
    if suite.criterion_id and not any(c["method"] == "simulate" and c["id"] == suite.criterion_id
                                      for c in (contract or {}).get("criteria", [])):
        raise ValueError("criterion_id 必须对应本次固定清单中的 simulate 项")
    async with ctx.lane("engine"):
        revision = store.game_revision(ctx.project_id)
        if ctx.verification_revision and ctx.verification_revision != revision:
            raise ValueError("待检查的游戏版本已改变")
        if suite.criterion_id:
            key = "simulate/" + suite.criterion_id
            checks = ctx.state.setdefault("engine_checks", {})
            checks.pop(key, None)
        result = None
        if (game / RULE_MODULE).exists() or suite.criterion_id or suite.environment:
            try:
                result = await simulate_rules(game, suite)
            except NoRuleExports:
                if suite.criterion_id or suite.environment:
                    raise
        if result is None:
            browser = ctx.services.engine_for(ctx.project).browser()
            if not browser:
                raise ValueError("旧版浏览器规则接口需要本机 Edge 或 Chrome")
            result = await _browser_rules(browser, game, suite)
        if store.game_revision(ctx.project_id) != revision:
            raise ValueError("规则检查期间工程已修改，请重新检查当前版本")
        result["revision"] = revision
        if suite.criterion_id:
            from .acceptance import contract_hash
            checks[key] = {**result, "contract_hash": contract_hash(contract), "suite": suite.model_dump(exclude_none=True)}
    return result


async def _browser_rules(browser, game, suite):
    with game_server(game) as origin:
        url = origin + "/index.html"
        async with asyncio.timeout(60), probe_page(browser, url, local_only=True) as cdp:
            for _ in range(50):
                if await cdp.evaluate("location.href === " + json.dumps(url) +
                        " && typeof window.__ruojingRules?.createState === 'function'"
                        " && typeof window.__ruojingRules?.step === 'function'"):
                    break
                await asyncio.sleep(.1)
            else:
                raise ValueError("当前页面未提供 __ruojingRules.createState 和 step")
            results = await cdp.evaluate(_REPLAY + "(JSON.parse(" + json.dumps(suite.model_dump_json()) + "))")
    return dict(ok=all(r["passed"] for r in results), runtime="browser", seed=suite.seed, routes=results)
