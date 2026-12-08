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
from ruojing.visual_temporal import frame_label, frame_time_stats, temporal_facts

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
        if "录制帧" in messages[0]["content"][0]["text"]:
            return ChatResult(content=json.dumps(dict(observations="按空格冲刺时整屏闪白一帧，随后角色回到原位继续移动。",
                limitations="录制帧经压缩并按每秒上限节流，不能证明手感或音画同步。",
                issues=[dict(severity="major", owner="motion_designer", detail="冲刺开始时整屏闪白一帧", expected="冲刺有连续的起步过渡",
                             fix="移除冲刺时的整屏清屏", frame="rec-008.jpg", start_ms=700, end_ms=900)]), ensure_ascii=False),
                usage=dict(prompt_tokens=10, completion_tokens=5))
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


def recording_picture(position, flash=False):
    im = Image.new("RGB", (480, 270), "#f4f7f5" if flash else "#10252c")
    if not flash:
        draw = ImageDraw.Draw(im)
        draw.rectangle((0, 210, 480, 270), fill="#20414a")
        draw.ellipse((40 + position * 24, 160, 90 + position * 24, 210), fill="#b9e8d0")
    output = io.BytesIO()
    im.save(output, format="JPEG", quality=85)
    return output.getvalue()


async def temporal_report(svc, pid, contract):
    """A recorded run with a one-frame flash, reviewed in temporal mode by the controlled model."""
    identity = "pt_" + "e" * 32
    directory = f"runtime/playtests/{identity}"
    folder = svc.storage.project_dir(pid) / directory
    _atomic_write(folder / "frame.png", image(360))
    positions = [*range(8), None, 7, *range(8, 14)]  # None is the flash; the next frame returns to position 7.
    frames = []
    for index, position in enumerate(positions):
        name = f"rec-{index:03}.jpg"
        _atomic_write(folder / name, recording_picture(position or 0, flash=position is None))
        frame = dict(file=name, elapsed_ms=index * 100, step_index=-1 if index == 0 else 0 if index < 8 else 1,
                     sha256=read_image(folder / name)[1]["sha256"], url=f"/files/{pid}/{directory}/{name}")
        frames.append({**frame, "label": frame_label(frame)})
    intervals = [16.7] * 58 + [70.0, 72.5]
    recording = dict(fps=10, max_seconds=20, max_frames=200, truncated=False, started_ms=0, duration_ms=1500, frames=frames,
        steps=[dict(index=0, label="等待开场", action="wait", input=False, expect_unchanged=False, start_ms=50, end_ms=700),
               dict(index=1, label="按空格冲刺", action="key", input=True, expect_unchanged=False, start_ms=750, end_ms=950)],
        raf={**frame_time_stats(intervals), "long_frame_times": [dict(at_ms=820, duration_ms=70.0), dict(at_ms=1310, duration_ms=72.5)],
             "long_frame_count": 2})
    recording["facts"] = temporal_facts(folder, recording)
    record = dict(id=identity, name="冲刺动画", device="desktop", directory=directory, ok=True, revision=svc.storage.game_revision(pid),
        report_url=f"/files/{pid}/{directory}/report.json",
        screenshots=[dict(file="frame.png", label="开始画面", url=f"/files/{pid}/{directory}/frame.png", **read_image(folder / "frame.png")[1])],
        checks=[dict(area="controls", passed=True, label="冲刺可用", actual=True)], errors=[], input_actions=["key"],
        scenario=dict(name="冲刺动画", device="desktop", steps=[dict(action="wait", label="等待开场"), dict(action="key", label="按空格冲刺")],
                      record=dict(fps=10, max_seconds=20)), recording=recording)
    _atomic_write(folder / "report.json", json.dumps(record).encode())
    ctx = ToolContext(svc, pid, role="playtester", state=dict(acceptance=contract, playtests={identity: record}))
    await review_playtest(ctx, VisualReviewArgs(evidence_id=identity, focus="检查冲刺动画的连续性", mode="temporal"))
    await report_experience(ctx, ExperienceArgs(passed=False, summary="冲刺动画存在闪白", evidence_ids=[identity]))
    return ctx.state["experience"]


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
    # Review before the run starts: awaiting after team.start lets its planner replace run["tasks"].
    temporal_experience = await temporal_report(svc, pid, contract)
    run = team.start(pid, "视觉反馈验收夹具", "expert", "designer")
    for _ in range(3000):  # Up to 30 s; seeding before the planner sets tasks gets overwritten.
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
    temporal = team._task("visual_temporal", "playtester", "录制时序评审", "检查录制帧中的闪烁与过渡")
    temporal.update(status="completed", result="发现冲刺闪白", experience=temporal_experience)
    run["tasks"] = [previous, current, preset_before, preset, temporal, *run["tasks"]]
    run["acceptance"] = contract
    team._save(run)
    (root / "manifest.json").write_text(json.dumps(dict(project_id=pid, run_id=run["id"])), "utf-8")
    yield
    await team.shutdown()
    svc.preview.close()


app.router.lifespan_context = lifespan
uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)
