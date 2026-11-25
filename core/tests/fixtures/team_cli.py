"""Offline Codex App Server / Claude Code peer for team planning, delivery and recovery."""
import json
import os
import sys
import uuid

sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")


def send(**packet):
    print(json.dumps(packet), flush=True)


def receive():
    line = sys.stdin.readline()
    if not line:
        raise SystemExit(0)
    return json.loads(line)


def finish_turn(tools, prompt, resumed, call):
    if isinstance(prompt, str) and "检查工具重发" in prompt:
        args = {"path": "sample.txt", "limit": 1}
        first = call("read_file", args)
        assert first == (True, "    1| original")
        assert call("read_file", args) == first
        assert call("read_file", dict(reversed(args.items()))) == first
        for name, changed in [("read_file", {**args, "offset": 1}), ("list_files", args)]:
            ok, text = call(name, changed, call_id="read_file")
            assert not ok and "调用标识" in text, text
        assert call("read_file", args) == first
        if "检查新调用上限" in prompt:
            ok, text = call("read_file", args, call_id="next-read")
            assert not ok and "步数上限" in text
        return "已收到原回执"
    summary = delivery(tools, prompt, resumed, call)
    if not resumed and os.getenv("RUOJING_FIXTURE_EXIT_AFTER_RECEIPT"):
        raise SystemExit(1)
    return summary or "处理完成"


def delivery(tools, prompt, resumed, call):
    if resumed:
        assert "write_file" in prompt and "coins.json" in prompt
        return
    if not tools:
        # The independent handoff review receives two cited excerpts and no project tools.
        if isinstance(prompt, list):
            [part] = prompt
            prompt = part["text"]
        sources = json.loads(prompt)["sources"]
        assert {source["path"] for source in sources} == {"MOTION.md", "LEVEL.md"}
        return json.dumps(dict(findings=[dict(detail="断桥宽度超过短跳上限", recommendation="调整净距后复验",
            evidence=[dict(source=s["source"], quote=s["excerpt"].splitlines()[-1]) for s in sources])]), ensure_ascii=False)
    if "submit_plan" in tools:
        assert "report_qa" not in tools
        recovery_case = "补齐未交付的金币配置" in prompt
        followup = "# 请重新规划" in prompt or "为补充要求和仍未完成的工作新增任务" in prompt
        maker_id, qa_id = ("config_fix", "check_fix") if followup else ("config", "check")
        instructions = "写入金币数量"
        if recovery_case:
            instructions = "写入后委派只读核对" if followup else "先核对交付目录，暂不写入"
        plan = dict(summary="交付金币配置", tasks=[
            dict(id=maker_id, role="web_engineer", title="写入配置", instructions=instructions,
                 required_artifacts=["coins.json"]),
            dict(id=qa_id, role="qa", title="验收配置", instructions="读取并核对数量", depends_on=[maker_id]),
        ], acceptance=dict(scope="asset", goal="提交金币配置", criteria=[
            dict(id="coins", method="source_review", description="金币数量等于三",
                 procedure="读取 coins.json 并比较 coins 的值")]))
        assert call("submit_plan", plan)[0]
    elif "report_qa" in tools:
        ok, text = call("read_file", dict(path="coins.json"))
        assert ok and '"coins": 3' in text
        assert call("report_qa", dict(passed=True, summary="金币数量为三", issues=[], criterion_reviews=[
            dict(criterion_id="coins", status="passed", detail="已读取三个金币的配置", files=["coins.json"])]))[0]
    elif "先核对交付目录，暂不写入" in prompt:
        return "未交付配置文件"
    elif "写入后委派只读核对" in prompt:
        assert call("write_file", dict(path="coins.json", content='{"coins": 3}'))[0]
        ok, output = call("delegate_task", dict(title="检查金币", instructions="独立读取 coins.json 并返回金币数量"))
        assert ok and json.loads(output)["result"] == "coins.json 包含 3 个金币"
    elif "独立读取 coins.json 并返回金币数量" in prompt:
        assert {"write_file", "edit_file", "delegate_task", "report_qa"}.isdisjoint(tools)
        ok, text = call("read_file", dict(path="coins.json"))
        assert ok and '"coins": 3' in text
        return "coins.json 包含 3 个金币"
    else:
        assert "write_file" in tools
        ok, _ = call("write_file", dict(path="coins.json", content='{"coins": 3}'))
        assert not ok  # ask mode pauses this session. RuoJing performs the approved write on resume.


def codex():
    tools = set()
    while True:
        packet = receive()
        method = packet.get("method")
        if method in {"initialize", "turn/interrupt"}:
            send(id=packet["id"], result={})
        elif method in {"thread/start", "thread/resume"}:
            params = packet["params"]
            resumed = method == "thread/resume"
            thread = params["threadId"] if resumed else str(uuid.uuid4())
            tools = {tool["name"] for tool in params.get("dynamicTools", [])}
            send(id=packet["id"], result={"thread": {"id": thread}})
        elif method == "turn/start":
            turn = str(uuid.uuid4())
            ids = dict(threadId=thread, turnId=turn)
            send(id=packet["id"], result={"turn": {"id": turn, "status": "inProgress"}})
            send(method="thread/tokenUsage/updated", params={**ids, "tokenUsage": {
                "last": {"inputTokens": 11, "outputTokens": 5}}})

            def call(name, args, call_id=None):
                send(id=name, method="item/tool/call", params={**ids, "callId": call_id or name, "tool": name, "arguments": args})
                while True:
                    reply = receive()
                    if reply.get("method") == "turn/interrupt":
                        send(id=reply["id"], result={})
                    else:
                        assert reply["id"] == name
                        return reply["result"]["success"], reply["result"]["contentItems"][0]["text"]

            summary = finish_turn(tools, packet["params"]["input"][0]["text"], resumed, call)
            send(method="turn/completed", params={"threadId": thread, "turn": {"id": turn, "status": "completed",
                 "items": [{"type": "agentMessage", "text": summary}]}})


def claude():
    resumed = "--resume" in sys.argv
    while True:
        packet = receive()
        if packet["type"] == "control_request":
            send(type="control_response", response={"subtype": "success", "request_id": packet["request_id"],
                                                    "response": {}})
        elif packet["type"] == "user":
            def mcp(method, **params):
                request_id = str(uuid.uuid4())
                send(type="control_request", request_id=request_id, request={"subtype": "mcp_message",
                     "message": {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}})
                while True:
                    reply = receive()
                    if reply["type"] == "control_request":
                        send(type="control_response", response={"subtype": "success", "request_id": reply["request_id"]})
                    else:
                        assert reply["response"]["request_id"] == request_id
                        return reply["response"]["response"]["mcp_response"]["result"]

            def call(name, args, call_id=None):
                response = mcp("tools/call", name=name, arguments=args, _meta={"claudecode/toolUseId": call_id or name})
                return not response["isError"], response["content"][0]["text"]

            tools = {tool["name"] for tool in mcp("tools/list")["tools"]}
            summary = finish_turn(tools, packet["message"]["content"], resumed, call)
            send(type="result", subtype="success", result=summary, usage={"input_tokens": 11, "output_tokens": 5})


if __name__ == "__main__":
    if "--input-format" in sys.argv:
        claude()
    else:
        codex()
