"""角色动画管线的真实服务商验收：生成角色 → 各服务商绑骨套动作 → 渲染精灵图 → 视觉评审。

会消耗 Tripo / Meshy credits 与视觉模型 Token，必须显式传 --yes。密钥只从设置文件（RUOJING_HOME/settings.json）读取，
视觉模型密钥为空时可用 --llm-key-env 指定环境变量；所有 HTTP 往来（去掉认证头、截断正文、去掉签名 URL 的查询串）
写入 api-log.jsonl，用于核对文档没写清的接口细节。"""
import argparse
import asyncio
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from ruojing.config import Settings, home  # noqa: E402
from ruojing.providers import model3d  # noqa: E402
from ruojing.services import Services  # noqa: E402

DEFAULT_PROMPT = ("a stylized knight character, full body, standing in A-pose, arms slightly away from the body, "
                  "simple armor, game asset, clean silhouette")


def install_api_log(path: Path):
    """包装 provider 模块里的 AsyncClient，逐条记录请求与响应摘要。"""
    original = httpx.AsyncClient

    def clip(text: str, limit: int) -> str:
        return text if len(text) <= limit else text[:limit] + f"…(+{len(text) - limit})"

    async def on_request(request: httpx.Request):
        request.extensions["rj_started"] = time.monotonic()

    async def on_response(response: httpx.Response):
        request = response.request
        await response.aread()
        content_type = response.headers.get("content-type", "")
        body = (clip(response.text, 4000) if "json" in content_type or "text" in content_type
                else f"<{len(response.content)} bytes {content_type}>")
        sent = request.content.decode("utf-8", "replace") if request.content and b"multipart" not in request.headers.get(
            "content-type", "").encode() else f"<{len(request.content or b'')} bytes>"
        entry = {"t": round(time.monotonic() - request.extensions.get("rj_started", time.monotonic()), 2),
                 "method": request.method, "host": request.url.host, "path": request.url.path,
                 "query": dict(request.url.params) if request.url.host.endswith(("tripo3d.ai", "meshy.ai")) else "<signed>",
                 "status": response.status_code, "request": clip(sent, 1500), "response": body}
        with path.open("a", encoding="utf-8") as log:
            log.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def make_client(**kwargs):
        kwargs.setdefault("event_hooks", {"request": [on_request], "response": [on_response]})
        return original(**kwargs)

    model3d.httpx.AsyncClient = make_client


async def step(report: dict, name: str, action):
    started = time.monotonic()
    try:
        result = await action()
        report["steps"].append({"name": name, "ok": True, "seconds": round(time.monotonic() - started, 1),
                                "result": result})
        return result
    except Exception as error:  # noqa: BLE001 — 记录失败并继续其余服务商
        report["steps"].append({"name": name, "ok": False, "seconds": round(time.monotonic() - started, 1),
                                "error": f"{type(error).__name__}: {error}"})
        print(f"[失败] {name}: {error}", flush=True)
        return None


async def run(args, out: Path):
    real = Settings(Path(args.settings) if args.settings else None)
    work = Path(tempfile.mkdtemp(prefix="rj-anim-"))
    svc = Services.create(work)
    patch = {"model3d": real.section("model3d"), "llm": real.section("llm"), "engines": real.section("engines")}
    if not patch["llm"].get("api_key") and args.llm_key_env:
        patch["llm"]["api_key"] = os.environ.get(args.llm_key_env, "")
    svc.settings.update(patch)
    svc.reload()
    report = {"started_at": time.strftime("%Y-%m-%d %H:%M:%S"), "prompt": args.prompt, "motions": args.motions,
              "generate_with": args.generate_with, "rig_with": args.rig_with, "steps": []}
    pid = svc.storage.create_project("角色动画验收", "godot", "2d")["id"]

    async def generate():
        asset = await svc.generate_model(pid, prompt=args.prompt, provider=args.generate_with, name="knight")
        shutil.copy(svc.storage.asset_path(pid, asset), out / "model.glb")
        if asset.get("preview_url"):
            preview = svc.storage.asset_path(pid, asset).with_name(Path(asset["path"]).stem + "_views") / "perspective.png"
            if preview.is_file():
                shutil.copy(preview, out / "model_perspective.png")
        return {"asset_id": asset["id"], "meta": asset["meta"]}

    model = await step(report, f"generate:{args.generate_with}", generate)
    if model:
        for provider in args.rig_with:
            async def rig(provider=provider):
                asset = await svc.rig_and_animate(pid, model["asset_id"], motions=args.motions, provider=provider)
                shutil.copy(svc.storage.asset_path(pid, asset), out / f"rigged_{provider}.glb")
                return {"asset_id": asset["id"], "meta": {k: v for k, v in asset["meta"].items() if k != "stats"}}

            rigged = await step(report, f"rig:{provider}", rig)
            if not rigged:
                continue

            async def sprites(asset_id=rigged["asset_id"], provider=provider):
                asset = await svc.render_sprites(pid, asset_id, view="side", frame_height=args.frame_height, fps=12,
                                                 style=args.style)
                png = svc.storage.asset_path(pid, asset)
                shutil.copy(png, out / f"sprites_{provider}.png")
                shutil.copy(png.with_suffix(".json"), out / f"sprites_{provider}.json")
                return {"asset_id": asset["id"], "sheet": asset["meta"]["sheet"], "issues": asset["meta"]["issues"]}

            sheet = await step(report, f"sprites:{provider}", sprites)
            if sheet:
                await step(report, f"review:{provider}", lambda a=sheet["asset_id"]: svc.critique_animation(
                    pid, a, "风格化骑士角色，横版动作游戏主角；各动作应清晰可辨、比例一致"))
    svc.preview.close()
    report["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    report["credits"] = {s["name"]: s["result"]["meta"].get("credits") for s in report["steps"]
                         if s["ok"] and s["name"].startswith("rig:")}
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    shutil.rmtree(work, ignore_errors=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, help="全新的证据目录，例如 docs/evidence/character-animation")
    parser.add_argument("--settings", help=f"设置文件，默认 {home() / 'settings.json'}")
    parser.add_argument("--generate-with", default="tripo", choices=["tripo", "meshy"])
    parser.add_argument("--rig-with", nargs="+", default=["tripo", "meshy"], choices=["tripo", "meshy"])
    parser.add_argument("--motions", nargs="+", default=["idle", "walk"], choices=list(model3d.MOTIONS))
    parser.add_argument("--prompt", default=DEFAULT_PROMPT)
    parser.add_argument("--frame-height", type=int, default=96)
    parser.add_argument("--style", default="pixel", choices=["pixel", "smooth"])
    parser.add_argument("--llm-key-env", help="设置里视觉模型密钥为空时，从这个环境变量读取")
    parser.add_argument("--yes", action="store_true", help="确认会消耗真实额度")
    args = parser.parse_args()
    settings = Settings(Path(args.settings) if args.settings else None)
    missing = [p for p in {args.generate_with, *args.rig_with} if not settings.get(f"model3d.{p}.api_key")]
    if missing:
        parser.error(f"设置里没有这些服务商的 API Key：{', '.join(missing)}（设置 → 3D 生成）")
    out = Path(args.output)
    if out.exists() and any(out.iterdir()):
        parser.error(f"{out} 已存在且非空，请换一个目录")
    if not args.yes:
        print(f"将用 {args.generate_with} 生成 1 个角色，并用 {', '.join(args.rig_with)} 各绑骨套用 "
              f"{len(args.motions)} 个动作（{', '.join(args.motions)}），会消耗真实额度。确认后加 --yes 重新运行。")
        return
    out.mkdir(parents=True, exist_ok=True)
    install_api_log(out / "api-log.jsonl")
    report = asyncio.run(run(args, out))
    for item in report["steps"]:
        print(("[通过] " if item["ok"] else "[失败] ") + item["name"], item.get("seconds"), "s")
    print("证据目录：", out.resolve())


if __name__ == "__main__":
    main()
