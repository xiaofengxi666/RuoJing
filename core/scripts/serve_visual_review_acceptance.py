"""Production UI fixture with controlled images/model; no external model requests."""
import argparse
import asyncio
import io
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from PIL import Image, ImageDraw, ImageFont
from ruojing.app import app
from ruojing.acceptance import normalize_contract
from ruojing.llm import ChatResult
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext
from ruojing.security import Access
from ruojing.services import Services
from ruojing.storage import _atomic_write
from ruojing.tools.playtest import ExperienceArgs, VisualReviewArgs, report_experience, review_playtest
from ruojing.visual import bind_visual_targets, read_image

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--output", type=Path, required=True)
parser.add_argument("--port", type=int, default=18891)
args = parser.parse_args()
root = args.output.resolve()
root.mkdir(parents=True, exist_ok=False)


class Model:
    async def chat(self, messages, tools=None, **kwargs):
        if not isinstance(messages[0]["content"], list):
            await asyncio.Event().wait()
        return ChatResult(content=json.dumps(dict(observations="开始画面的按钮位置与参考图存在差异。", limitations="受控截图仅用于验证界面，不能证明真实游戏品质。",
            issues=[dict(severity="major", owner="web_engineer", detail="开始按钮贴近面板边缘 <svg onload=alert(1)>", expected="按钮位于面板中央", fix="调整按钮布局后复验", frame="frame.png",
                         criterion_id="layout", region=dict(x=.58, y=.65, width=.28, height=.16))],
            assessments=[dict(criterion_id="layout", status="failed", detail="按钮位置需要调整")]), ensure_ascii=False), usage=dict(prompt_tokens=10, completion_tokens=5))


def image(button_x):
    im = Image.new("RGB", (960, 540), "#10252c")
    draw = ImageDraw.Draw(im)
    font_path = Path("C:/Windows/Fonts/msyh.ttc")
    title = ImageFont.truetype(str(font_path), 38) if font_path.exists() else ImageFont.load_default()
    body = ImageFont.truetype(str(font_path), 22) if font_path.exists() else ImageFont.load_default()
    draw.rounded_rectangle((110, 60, 850, 470), 30, fill="#20414a", outline="#476e73", width=2)
    draw.text((180, 115), "若境 · 星海旅人", font=title, fill="#edfaf1")
    draw.text((180, 200), "探索星海，找到回家的航线", font=body, fill="#acc8c6")
    for x, y in ((100, 60), (60, 350), (890, 130), (620, 100), (420, 295)):
        draw.ellipse((x, y, x+5, y+5), fill="#bde5d4")
    draw.rounded_rectangle((button_x, 355, button_x+240, 425), 18, fill="#b9e8d0")
    draw.text((button_x+68, 374), "开始旅程", font=body, fill="#13352d")
    output = io.BytesIO()
    im.save(output, format="PNG")
    return output.getvalue()


@asynccontextmanager
async def lifespan(application):
    application.state.access = Access()
    svc = Services.create(root, model=Model())
    team = Team(svc)
    application.state.services = svc
    application.state.team = team
    application.state.gateway = team.gateway
    project = svc.storage.create_project("视觉对照验收", "web", "2d")
    pid = project["id"]
    reference_path = svc.storage.new_asset_path(pid, "image", ".png", "reference")
    reference_path.write_bytes(image(360))
    asset = svc.storage.add_asset(pid, "image", reference_path, name="目标布局", source="upload")
    contract = bind_visual_targets(svc.storage, pid, normalize_contract(dict(goal="按参考图调整开始画面", scope="increment",
        criteria=[dict(id="layout", description="开始按钮布局符合参考", method="visual_review", procedure="查看开始画面并与参考图对照")],
        web_coverage=dict(devices=["desktop"], areas=["start"]),
        visual_targets=[dict(criterion_id="layout", reference_asset_id=asset["id"], purpose="开始画面布局", must_match=["按钮居中，留有边距"], allowed_differences=["背景星点位置"], frame_labels=["开始画面"])]), "web"))
    reports = []
    for index, x in enumerate((630, 560, 630, 560)):
        svc.storage.write_game_file(pid, "visual-version.txt", str(index % 2))
        identity = "pt_" + "abcd"[index] * 32
        directory = f"runtime/playtests/{identity}"
        path = svc.storage.project_dir(pid) / directory / "frame.png"
        _atomic_write(path, image(x))
        record = dict(id=identity, name="开始画面", device="desktop", directory=directory, ok=True, revision=svc.storage.game_revision(pid),
            report_url=f"/files/{pid}/{directory}/report.json", screenshots=[dict(file="frame.png", label="开始画面", url=f"/files/{pid}/{directory}/frame.png", **read_image(path)[1])],
            checks=[dict(area="start", passed=True, label="开始画面可见", actual=True)], errors=[], input_actions=["click"],
            scenario=dict(name="开始画面", device="desktop", steps=[dict(action="click", label="开始画面")], seed=17))
        if index >= 2:
            setup = dict(scene="level_1", state="hurt", camera="front", time_ms=400)
            record["name"] = "预设受伤画面"
            record["scenario"]["visual_setup"] = setup
            record["capture_environment"] = dict(visual_setup={**setup, "seed": 17}, checkpoint_ack={**setup, "seed": 17, "frozen": True})
        _atomic_write(path.parent / "report.json", json.dumps(record).encode())
        ctx = ToolContext(svc, pid, role="playtester", state=dict(acceptance=contract, playtests={identity: record},
            visual_baselines=[entry for report in reports for entry in report["evidence"]]))
        await review_playtest(ctx, VisualReviewArgs(evidence_id=identity, focus="检查开始按钮布局"))
        await report_experience(ctx, ExperienceArgs(passed=index < 2, summary="已完成受控画面检查", evidence_ids=[identity]))
        reports.append(ctx.state["experience"])
    run = team.start(pid, "视觉反馈验收夹具", "expert", "designer")
    for _ in range(100):
        if run["tasks"]:
            break
        await asyncio.sleep(.01)
    previous = team._task("visual_before", "playtester", "修复前视觉检查", "受控证据")
    previous.update(status="completed", result="记录修复前截图", experience=reports[0])
    current = team._task("visual_current", "playtester", "本轮视觉对照", "对照参考图和修复前截图")
    current.update(status="completed", result="发现按钮布局差异", experience=reports[1])
    preset_before = team._task("visual_preset_before", "playtester", "修复前预设截图", "同条件像素比较基线")
    preset_before.update(status="completed", result="保存修复前受控画面", experience=reports[2])
    preset = team._task("visual_preset", "playtester", "预设截图标注", "检查预设证据用途与场景参数")
    preset.update(status="completed", result="预设截图仍需独立操作验收", experience=reports[3])
    run["tasks"] = [previous, current, preset_before, preset, *run["tasks"]]
    run["acceptance"] = contract
    team._save(run)
    (root / "manifest.json").write_text(json.dumps(dict(project_id=pid, run_id=run["id"])), "utf-8")
    yield
    await team.shutdown()
    svc.preview.close()


app.router.lifespan_context = lifespan
uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)
