"""DSL → Godot 的产品链路验收：经 HTTP 接口建项目、导出、下载，全程不配置模型。

用法（在 core/ 下，需 Node、已构建的 dsl/dist/rjc.mjs）：
    python -B scripts/verify_dsl_godot.py --output ../.validation/dsl-godot-http --require-trace

服务用临时数据目录，不读取本机设置，所以 Godot 要经环境变量 GODOT 或 PATH 找到；
找不到时导出仍会成功，但只到“已生成，未验证”，加 --require-trace 时判失败。
"""
import argparse
import io
import json
import os
import secrets
import shutil
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--require-trace", action="store_true",
                        help="要求每个用例都达到 trace_matched；找不到 Godot 时判失败，而不是接受“已生成，未验证”")
    args = parser.parse_args(argv)
    output = args.output.resolve()
    if output.exists():
        parser.error(f"输出目录已存在：{output}（请换一个新目录，避免覆盖历史记录）")
    home = output / "home"
    home.mkdir(parents=True)
    os.environ["RUOJING_HOME"] = str(home)
    # 临时目录里的一次性服务：每次运行用新的随机凭据，不沿用环境里的任何令牌
    os.environ["RUOJING_AUTH_TOKEN"] = secrets.token_hex(24)
    os.environ["RUOJING_CREATOR_HOSTS"] = "127.0.0.1,localhost,::1,testserver"

    from fastapi.testclient import TestClient
    from ruojing.app import app
    from ruojing.engines.dsl import DSL_DIR

    headers = {"Authorization": "Bearer " + os.environ["RUOJING_AUTH_TOKEN"]}
    report = {"cases": []}
    with TestClient(app, headers=headers) as http:
        services = http.app.state.services
        # 任何模型请求都记数并拒绝：导出链路不应该用到模型
        model_calls = []

        async def refuse(*call_args, **call_kwargs):
            model_calls.append(1)
            raise RuntimeError("导出链路不应调用模型")

        services.model.chat = refuse
        report["godot"] = services.engines["godot"].executable()
        report["engine_detail"] = next(e for e in http.get("/api/engines").json() if e["id"] == "dsl")["detail"]
        for name, dimension in (("trace-2d", "2d"), ("trace-3d", "3d")):
            source = (DSL_DIR / "test-data" / f"{name}.rj").read_text(encoding="utf-8")
            project = http.post("/api/projects", json={"name": name, "engine": "dsl", "dimension": dimension}).json()
            pid = project["id"]
            current = http.get(f"/api/projects/{pid}/file", params={"path": "main.rj"}).json()
            saved = http.put(f"/api/projects/{pid}/file", params={"path": "main.rj"},
                             json={"content": source, "expected_revision": current["revision"]})
            assert saved.status_code == 200, saved.text
            web = http.post(f"/api/projects/{pid}/build", json={"action": "export", "target": "web"}).json()
            evidence = services.storage.game_revision(pid)
            result = http.post(f"/api/projects/{pid}/build", json={"action": "export", "target": "godot"}).json()
            row = {"case": name, "web_ok": web["ok"], "ok": result["ok"], "target": result["target"],
                   "error_code": result["error_code"], "artifacts": result["artifacts"],
                   "verification": result["details"].get("verification"), "usage": result["usage"], "log": result["log"],
                   # 导出另一个引擎的工程不应使 Web 试玩证据失效
                   "web_evidence_unchanged": services.storage.game_revision(pid) == evidence}
            if result["ok"]:
                download = http.get(f"/api/projects/{pid}/artifact", params={"path": "build/godot.zip"})
                assert download.status_code == 200, download.text
                (output / f"{name}-godot.zip").write_bytes(download.content)
                with zipfile.ZipFile(io.BytesIO(download.content)) as archive:
                    row["zip_files"] = sorted(archive.namelist())
                # 生成物不可手改：带着正确的版本号写 export/godot 也应被拒绝（400），文件保持原样
                target = {"path": "export/godot/scripts/main.gd"}
                generated = http.get(f"/api/projects/{pid}/file", params=target).json()
                refused = http.put(f"/api/projects/{pid}/file", params=target,
                                   json={"content": "extends Node", "expected_revision": generated["revision"]})
                row["hand_edit_status"] = refused.status_code
                row["hand_edit_refused"] = (refused.status_code == 400 and
                                            http.get(f"/api/projects/{pid}/file", params=target).json()["content"] == generated["content"])
            report["cases"].append(row)
        report["model_requests"] = len(model_calls)
    levels = sorted({str(row["verification"]) for row in report["cases"]})
    report["verification_levels"] = levels
    report["passed"] = (not report["model_requests"]
                        and all(row["ok"] and row["web_ok"] and row["web_evidence_unchanged"] and row.get("hand_edit_refused")
                                for row in report["cases"])
                        and (not args.require_trace or levels == ["trace_matched"]))
    shutil.rmtree(home, ignore_errors=True)
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for row in report["cases"]:
        print(f"{row['case']}: ok={row['ok']} verification={row['verification']} frames={row['usage'].get('frames')} "
              f"web_evidence_unchanged={row['web_evidence_unchanged']} hand_edit_refused={row.get('hand_edit_refused')}({row.get('hand_edit_status')})")
    # 结论里写明验证到了哪一级：链路通过不等于在 Godot 里运行过
    print(("passed" if report["passed"] else "FAILED") + f"（验证等级：{'、'.join(levels)}；模型请求 {report['model_requests']}）",
          "→", output / "report.json")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
