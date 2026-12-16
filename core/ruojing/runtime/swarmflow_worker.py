"""Optional isolated Python process for the pinned openJiuwen SwarmFlow engine."""
import asyncio
import json
import sys
from pathlib import Path


async def execute(config):
    # The standalone engine package only requires aiofiles. Importing the entire
    # agent_teams application would also initialize unrelated agent services.
    sys.path.insert(0, str(Path(config["root"]) / "openjiuwen/agent_teams/workflow"))
    from engine import AgentBackend, AgentResult, BudgetLedger, BudgetExhausted, run_workflow
    import httpx

    class ProposalBackend(AgentBackend):
        async def run(self, prompt, opts, schema_json, *, call_key=None):
            role = opts["label"]
            if role not in {"minimal", "contrast"} or role in calls:
                raise ValueError("unexpected worker")
            calls[role] = None
            response = await client.post(config["url"], json={
                "model": config["model"], "max_tokens": 160,
                "messages": [
                    {"role": "system", "content": "优先避开 previous_failures 中同一局未改善的数值。"
                     "仅按此 JSON schema 输出一个合法的新参数值，禁止输出代码。"
                     + json.dumps(schema_json, separators=(",", ":"))},
                    {"role": "user", "content": prompt},
                ],
                "response_format": {"type": "json_object"},
            })
            response.raise_for_status()
            data = response.json()
            usage = data.get("usage") or {}
            total = usage.get("total_tokens")
            parts = [usage.get(key) for key in ("prompt_tokens", "completion_tokens")]
            if all(type(v) is int and v >= 0 for v in parts):
                if total is not None and total != sum(parts):
                    raise ValueError("inconsistent usage")
                total = sum(parts)
            if type(total) is not int or total <= 0:
                raise ValueError("missing usage")
            calls[role] = total
            self.budget.add(total)
            self.workflow_budget.add(total)
            answer = json.loads(data["choices"][0]["message"]["content"])
            if not isinstance(answer, dict) or set(answer) != {"value"} or type(answer["value"]) not in (float, int):
                raise ValueError("invalid proposal")
            return AgentResult(structured=answer, tokens=total)

    calls = {}
    headers = {"Authorization": "Bearer " + config["key"]} if config["key"] else {}
    ledger = BudgetLedger(total=config["budget"])
    async with httpx.AsyncClient(headers=headers, timeout=35, trust_env=False) as client:
        try:
            output = await run_workflow(
                str(Path(__file__).with_name("swarmflow_recipe.py")), args=config["prompt"],
                backend=ProposalBackend(), cap=2, budget=ledger, run_id=config["id"],
            )
        except BudgetExhausted:
            output = []
    return {"proposals": output, "calls": calls, "spent": ledger.spent}


if __name__ == "__main__":
    result = asyncio.run(execute(json.load(sys.stdin)))
    print(json.dumps(result, allow_nan=False))
