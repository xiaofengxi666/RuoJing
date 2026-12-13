import json
import uuid

from ..player_strategies import StrategyPairArgs, route_observation
from ..playtesting import PlayScenario, PlayStep, run_scenario
from ..runtime.tools import ToolContext, ToolFailure, ToolOutput, registry
from ..storage import _write_json, safe_join
from ..web_artifact import DSL_WEB, public_web_files, staged_web_files, web_build_files
from .playtest import PLAYTEST_PAGE_LIMIT, available_playtest_pages, saved_choices_for_playtest, used_playtest_pages


@registry.register("compare_player_strategies", "同版同设备从首屏独立试玩两次：只按首屏可见文字提示，以及走已知目标路线。记录每步操作、教学/目标状态和截图；不签署 QA。",
                   StrategyPairArgs, timeout=250, replay_safe=True)
async def compare_player_strategies(ctx: ToolContext, args: StrategyPairArgs):
    storage, pid = ctx.services.storage, ctx.project_id
    engine = ctx.project["engine"]
    if engine not in {"web", "dsl"}:
        raise ToolFailure("策略试玩仅支持 Web 与 DSL 网页产物")
    pairs = ctx.state.setdefault("strategy_comparisons", [])
    if len(pairs) >= 2 or used_playtest_pages(ctx.state) + 2 > PLAYTEST_PAGE_LIMIT:
        raise ToolFailure("试玩额度不足：每任务最多两组策略对照，每组占两次试玩")
    browser = ctx.services.engine_for(ctx.project).browser()
    if not browser:
        raise ToolFailure("未找到 Edge/Chrome，无法执行策略对照", error_code="BROWSER_MISSING")
    await ctx.services.scene_observer.refresh_imports(pid)
    revision = storage.game_revision(pid)

    def require_current():
        if storage.game_revision(pid) != revision or ctx.verification_revision not in (None, revision):
            raise ToolFailure("策略对照期间或验证开始前工程已改变，两条路线不可比较，请重新试玩")

    require_current()
    root = storage.game_dir(pid)
    if engine == "dsl":
        files = web_build_files(storage, pid, revision)
        root = root / DSL_WEB
    else:
        files = storage.list_game_files(pid)
        if "index.html" not in files:
            raise ToolFailure("缺少 Web 入口 index.html，无法比较路线")
        files = public_web_files(files)
    identity = "pair_" + uuid.uuid4().hex
    relative = f"runtime/playtests/{identity}"
    output = safe_join(storage.project_dir(pid), relative)
    url = f"/files/{pid}/{relative}"
    pair = dict(id=identity, name=args.name, revision=revision, run_id=ctx.run_id, device=args.device, seed=args.seed,
                evidence_scope="strategy_observation", goal=args.goal.model_dump(), tutorial=args.tutorial.model_dump(), routes=[])
    artifacts = []
    async with ctx.lane("engine"):
        pages = used_playtest_pages(ctx.state)
        routes = saved_choices_for_playtest(ctx, root)
        if len(pairs) >= 2 or available_playtest_pages(ctx, routes, revision) < 2:
            raise ToolFailure("试玩额度不足，策略对照需要两次试玩" + ("；请先复验保存路线" if routes else ""))
        ctx.state["used_playtest_pages"] = pages + 2
        with staged_web_files(root, files) as playable:
            require_current()
            for policy, steps in (("first_screen", [PlayStep(action="inspect", label="首屏")]), ("goal_route", args.goal_route)):
                ctx.progress(f"{args.name}：正在试玩" + ("首屏提示路线" if policy == "first_screen" else "已知目标路线"))
                scenario = PlayScenario(name=args.name, device=args.device, seed=args.seed,
                                        steps=[step.model_copy(update={"capture": True}) for step in steps])
                raw = await run_scenario(browser, playable, output / policy, scenario, allowed_files=files, first_screen_only=policy == "first_screen")
                route = route_observation(raw, args, policy)
                for frame in raw["screenshots"]:
                    frame["url"] = f"{url}/{policy}/{frame['file']}"
                route.update(report_url=f"{url}/{policy}/report.json", screenshots=[{key: frame[key] for key in ("file", "label", "url", "step_index")} for frame in raw["screenshots"]])
                raw.update(policy=policy, comparison_id=identity, revision=revision, run_id=ctx.run_id, evidence_scope=pair["evidence_scope"],
                           goal=pair["goal"], tutorial=pair["tutorial"], observation=route)
                _write_json(output / policy / "report.json", raw)
                artifacts.extend([route["report_url"], *[frame["url"] for frame in route["screenshots"]]])
                pair["routes"].append(route)
                require_current()
    await ctx.services.scene_observer.refresh_imports(pid, required=False)
    require_current()
    first, directed = pair["routes"]
    pair["comparable"] = all(route["status"] != "unverified" for route in pair["routes"]) and all(
        json.dumps(first["trace"][0][field]) == json.dumps(directed["trace"][0][field]) for field in ("goal", "tutorial"))
    pair["report_url"] = f"{url}/comparison.json"
    _write_json(output / "comparison.json", pair)
    pairs.append(pair)
    return ToolOutput(json.dumps({**pair, "routes": [{key: value for key, value in route.items() if key != "screenshots"}
        for route in pair["routes"]]}, ensure_ascii=False), [pair["report_url"], *artifacts])
