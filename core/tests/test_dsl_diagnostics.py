import asyncio
import json

import pytest
from pydantic import ValidationError

from ruojing.runtime.tools import ToolContext, ToolFailure
from ruojing.services import Services
from ruojing.tools.dsl import DslExplainArgs, dsl_explain


@pytest.mark.parametrize("outcome", ["ok", "missing", "unknown", "invalid_json", "array", "mismatch", "incomplete"])
def test_diagnostic_explanation_is_available_to_the_dsl_agent_and_checks_the_compiler_response(tmp_path, monkeypatch, outcome):
    async def run():
        services = Services.create(tmp_path)
        try:
            project = services.storage.create_project("explain", "dsl", "2d")
            engine = services.engine_for(project)
            monkeypatch.setattr(engine, "compiler_cmd", lambda: None if outcome == "missing" else ["node", "rjc.mjs"])
            calls = []

            async def process(args, **kwargs):
                calls.append(args)
                assert args == ["node", "rjc.mjs", "explain", "RJD4002"]
                diagnostic = {"code": "RJD9999" if outcome == "mismatch" else "RJD4002", "severities": ["error"],
                              "title": "生成物冲突", "cause": "生成物被修改", "fix": "恢复或使用新目录"}
                if outcome == "incomplete":
                    diagnostic.pop("fix")
                if outcome == "invalid_json":
                    return 0, "not json"
                if outcome == "array":
                    return 0, "[]"
                if outcome == "unknown":
                    return 1, json.dumps({"ok": False, "error": "unknown diagnostic"})
                return 0, json.dumps({"ok": True, "diagnostic": diagnostic})

            monkeypatch.setattr("ruojing.engines.base.run_process", process)
            context = ToolContext(services=services, project_id=project["id"], role="dsl_engineer", state={})
            assert "dsl_explain" in services.roles["dsl_engineer"].tools
            if outcome == "ok":
                result = await dsl_explain(context, DslExplainArgs(code="RJD4002"))
                assert result["code"] == "RJD4002" and result["cause"] and result["fix"]
            else:
                with pytest.raises(ToolFailure):
                    await dsl_explain(context, DslExplainArgs(code="RJD4002"))
            assert len(calls) == (0 if outcome == "missing" else 1)
        finally:
            await asyncio.to_thread(services.preview.close)
    asyncio.run(run())


@pytest.mark.parametrize("code", ["RJD1", "RJD４００２", "../RJD4002", "RJD4002 extra"])
def test_diagnostic_explanation_accepts_only_an_ascii_diagnostic_code(code):
    with pytest.raises(ValidationError):
        DslExplainArgs(code=code)
