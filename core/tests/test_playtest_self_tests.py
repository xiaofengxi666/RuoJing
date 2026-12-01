import asyncio
import json

import pytest

from conftest import reply
from ruojing.playtesting import PlayScenario, SELF_TESTS, game_server, probe_page
from ruojing.project_baselines import replay_baseline
from ruojing.runtime.tools import ToolContext, ToolFailure
from ruojing.tools.playtest import ExperienceArgs, record_playtest, report_experience


PAGE = """<!doctype html><meta charset="utf-8"><button id="good">play</button><button id="bad">spend</button>
<script>
let inventory = 1;
document.querySelector('#bad').onclick = () => { inventory = -1 };
window.__ruojingInspect = () => ({inventory});
window.__ruojingSelfTests = () => [
  {name:'inventory', passed:inventory >= 0},
  {name:'integer', passed:Number.isInteger(inventory)}
];
</script>"""


def test_actual_play_report_and_omitted_failure(services):
    svc = services(lambda *_: reply(""))
    project = svc.storage.create_project("只读验收", "web", "2d")
    if not svc.engine_for(project).browser():
        pytest.skip("需要 Edge/Chrome")
    ctx = ToolContext(svc, project["id"], role="playtester")
    svc.storage.write_game_file(ctx.project_id, "index.html", PAGE)

    async def play():
        for button, expected in (("good", 1), ("bad", -1)):
            scenario = PlayScenario(name=button, device="desktop", steps=[dict(action="click", selector="#" + button,
                label=button, expect=dict(area="controls", path="inventory", value=expected))])
            record, _ = await record_playtest(ctx, scenario)
            folder = svc.storage.project_dir(ctx.project_id) / record["directory"]
            report = json.loads((folder / "report.json").read_bytes())
            assert report["checks"] == record["checks"]
            assert [c["label"] for c in report["checks"]] == [button, "inventory", "integer"]
            assert [c["passed"] for c in report["checks"]] == [True, button == "good", True]
            assert report["ok"] == (button == "good")
            if button == "good":
                passing_id = record["id"]
                run = {"id": "run_fixture", "project_id": ctx.project_id, "status": "incomplete",
                       "tasks": [{"id": "play", "playtests": [record]}]}
                version = svc.storage.history.capture(ctx.project_id, kind="run_end", label="带自检的基线", run=run)
                baseline = svc.storage.baselines.save(ctx.project_id, version["id"], passing_id)
                replay = await replay_baseline(ctx, baseline)
                assert replay["status"] == "passed" and "1 项玩法断言" in replay["detail"]
        with pytest.raises(ToolFailure, match="inventory"):
            await report_experience(ctx, ExperienceArgs(passed=True, summary="成功", evidence_ids=[passing_id]))
        assert "experience" not in ctx.state

    asyncio.run(play())


def test_invalid_self_tests_fail_in_the_browser(services, tmp_path):
    svc = services(lambda *_: reply(""))
    browser = svc.engines["web"].browser()
    if not browser:
        pytest.skip("需要 Edge/Chrome")
    (tmp_path / "index.html").write_text(PAGE, encoding="utf-8")

    async def exercise():
        with game_server(tmp_path) as origin:
            async with probe_page(browser, origin + "/index.html", local_only=True) as cdp:
                async with asyncio.timeout(10):
                    while not await cdp.evaluate("typeof window.__ruojingSelfTests === 'function'"):
                        await asyncio.sleep(.05)
                await cdp.evaluate("void (window.__ruojingInspect = () => ({value:window.count || 0}))")
                for hook, error in [
                    ("() => {window.count = 1; return [{name:'mutated',passed:true}]}", "快照"),
                    ("() => {throw Error('broken')}", "broken"),
                    ("() => [{name:'size',passed:true,detail:'大'.repeat(3000)}]", "8 KiB"),
                    ("() => [{name:'invalid',passed:'true'}]", "无效"),
                    ("async () => []", "同步"),
                ]:
                    await cdp.evaluate("void (window.__ruojingSelfTests = " + hook + ")")
                    checks = await cdp.evaluate(SELF_TESTS)
                    assert any(not c["passed"] and error in c["detail"] for c in checks), checks
                await cdp.evaluate("delete window.__ruojingSelfTests")
                assert await cdp.evaluate(SELF_TESTS) == []

    asyncio.run(exercise())
