import asyncio
import re


def best_trial(report):
    """Keep Core's eligibility checks. For ties prefer the smallest change."""
    if report["status"] != "compared":
        return None
    original, *trials = report["trials"]
    eligible = [row for row in trials if not row["problem"]]
    score = report["request"]["goal"] == "score"
    return min(eligible, default=None, key=lambda row: (
        -row["score"] if score else 0, abs(row["value"] - original["value"]), row["value"]))


def example():
    # Replay the two turns of the Starlight Relay fixture without a server.
    def replay(reward):
        score = 4 + reward
        return [0, 4, score], "won" if score >= 6 else "lost"

    rows = []
    for value in (2, 1, 3):
        trace, phase = replay(value)
        rows.append(dict(value=value, phase=phase, score=trace[-1], trace=trace,
                         problem="丢失胜局" if phase == "lost" else None))
    winner = best_trial({"status": "compared", "request": {"goal": "score"}, "trials": rows})
    return dict(mode="offline_demo", route=["开始", "聚光", "充能"], trials=rows,
                selected_value=winner["value"], original_repeated=replay(2)[0] == rows[0]["trace"],
                candidate_repeated=replay(winner["value"])[0] == winner["trace"],
                detail="固定规则演算，未运行浏览器、模型或项目回归。")


def experiment(args):
    if not args.get("project_id"):
        raise ValueError("需要本机若境 Web 项目 project_id。")
    try:
        from ruojing.client import CoreClient
    except ImportError:
        raise ValueError("真实试验需要在宿主安装若境的 Python 客户端。") from None
    client = CoreClient()
    # Only the trusted Core client handles credentials. No endpoint is supplied by the model.
    match = re.fullmatch(r"http://(?:127\.0\.0\.1|localhost|\[::1\]):([0-9]{1,5})", client.base_url)
    if not match or not 1 <= int(match[1]) <= 65535:
        raise ValueError("仅支持带端口的本机若境 Core。")
    path = "/api/projects/" + args["project_id"]
    explore = path + "/play-exploration"
    if args["action"] == "inspect":
        config = client.request("GET", path + "/game-tuning")
        if not config:
            raise ValueError("需要提供 tuning.json 的 Web 工程。")
        state = client.request("GET", explore)
        return dict(expected_revision=config["current_revision"], expected_snapshot=state["snapshot"],
                    parameters=config["parameters"], team_available=state["team_available"],
                    latest=state["latest"], warning=state["warning"])
    for key in ("expected_revision", "expected_snapshot", "parameter_id", "goal", "source"):
        if key not in args:
            raise ValueError(f"需要 {key}，请先 inspect。")
    if args["source"] == "swarmflow" and not args.get("confirm_model"):
        raise ValueError("SwarmFlow 可能产生模型费用，请先取得用户明确同意。")
    frozen = {key: args[key] for key in ("expected_revision", "expected_snapshot")}
    payload = {key: args[key] for key in ("parameter_id", "source", "goal", "route_id", "token_budget")
               if key in args}
    result = client.request("POST", explore, {**frozen, **payload}, timeout=240)
    chosen = best_trial(result)
    if chosen:
        choice = {**frozen, "evidence_id": chosen["evidence_id"]}
        review = client.request("POST", explore + "/verify", choice, timeout=240)
        if review["id"] != result["id"] or review["selected"] != chosen["evidence_id"]:
            raise ValueError("复验记录和本轮候选不一致。")
        result = review
    return dict(report=result, verified=result["status"] == "verified", applied=False)


class GameBalanceTool(Tool):
    def __init__(self):
        super().__init__(ToolCard(
            id="ruojing_game_balance", name="ruojing_game_balance", parallel_safe=False, call_timeout=600,
            description="若境单参数调优。demo 离线演算，inspect 读取版本与参数，experiment 使用冻结版本对照并自动复验最佳改善项。只生成试验记录。",
            input_params={"type": "object", "additionalProperties": False, "required": ["action"],
                          "properties": {
                              "action": {"enum": ["demo", "inspect", "experiment"], "type": "string"},
                              "project_id": {"type": "string", "pattern": "^prj_[A-Za-z0-9_]{1,96}$"},
                              "parameter_id": {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,39}$"},
                              "source": {"enum": ["check", "local", "swarmflow"], "type": "string",
                                         "description": "仅原版、本地规则、双路模型提案"},
                              "goal": {"type": "string", "enum": ["win", "score"]},
                              "route_id": {"type": "string", "pattern": "^pt_[a-f0-9]{32}$"},
                              "expected_revision": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
                              "expected_snapshot": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
                              "token_budget": {"type": "integer", "minimum": 2048, "maximum": 16000},
                              "confirm_model": {"type": "boolean", "description": "仅用户明确同意模型费用后才为 true"},
                          }}))

    async def invoke(self, inputs, **kwargs):
        try:
            validate(self.card, inputs)
            data = example() if inputs["action"] == "demo" else await asyncio.to_thread(experiment, inputs)
            return {"ok": True, **data}
        except (KeyError, TypeError, json.JSONDecodeError):
            return failure("Core 返回格式不匹配，请检查版本和项目。")
        except ValueError as exc:
            return failure(str(exc)[:500])
        except Exception:
            return failure("无法完成本机试验。请检查 Core 并先 inspect 核对记录，避免重复付费。")

    async def stream(self, inputs, **kwargs):
        yield await self.invoke(inputs, **kwargs)
