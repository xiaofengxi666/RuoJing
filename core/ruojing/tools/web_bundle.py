"""Bounded local packaging: short tool reports, no model copies of source files."""
from pathlib import PurePosixPath

from pydantic import BaseModel, Field

from ..engines.web_bundle import BUNDLE_SUFFIXES, LICENSE_NAMES, MAX_BUNDLE_BYTES, MAX_BUNDLE_FILES, bundle_html, bundled_node, esbuild_module
from ..runtime.permissions import evaluate
from ..runtime.tools import ToolContext, ToolFailure, ToolOutput, registry
from ..storage import FileConflictError, content_revision, safe_join


class BundleWebArgs(BaseModel):
    entry: str = Field("index.html", description="现有 HTML 入口，相对工程根目录")
    output: str = Field("standalone.html", description="生成的单文件 HTML 路径；默认保留原入口和模块源码")


@registry.register("bundle_web_game", "用本地打包器把 HTML、ES Module、importmap、CSS 和静态导入资源合成一个 HTML；"
                   "不需要读取/重写库源码。不安装依赖、不访问网络；失败时返回具体原因。产物仍需实际试玩验收。", BundleWebArgs)
async def bundle_web_game(ctx: ToolContext, args: BundleWebArgs):
    if ctx.project["engine"] != "web":
        raise ValueError("单文件 HTML 打包只适用于 Web 工程。")
    storage = ctx.services.storage
    root = storage.game_dir(ctx.project_id).resolve()
    entry, output = (safe_join(root, path).relative_to(root).as_posix() for path in (args.entry, args.output))
    if PurePosixPath(entry).suffix.lower() not in {".html", ".htm"} or PurePosixPath(output).suffix.lower() != ".html":
        raise ValueError("入口须为 HTML，输出路径须以 .html 结尾。")
    node = ctx.services.engine_for(ctx.project).node() or bundled_node()
    compiler = esbuild_module(node) if node else None
    if not node or not compiler:
        raise ToolFailure("缺少本地 Node.js/esbuild/Babel 打包器。源码版先安装 web 依赖；桌面版需包含打包运行库。"
                          "不要通过模型手工抄写库源码代替打包。", error_code="NOT_CONFIGURED")
    snapshot, revisions, size = {}, {}, 0
    with storage._lock:
        for path in storage.list_game_files(ctx.project_id):
            if path == output and output != entry:
                continue
            part = PurePosixPath(path)
            if part.suffix.lower() not in BUNDLE_SUFFIXES and part.name.lower() not in LICENSE_NAMES:
                continue
            if evaluate(ctx, "read_file", {"path": path}).action != "allow":
                continue
            content, revision = storage.read_game_bytes_snapshot(ctx.project_id, path)
            size += len(content)
            if len(snapshot) >= MAX_BUNDLE_FILES or size > MAX_BUNDLE_BYTES:
                raise ValueError("打包快照超过 1000 个文件或 40 MB，请缩小工程或使用目录发布。")
            snapshot[path], revisions[path] = content, revision
        try:
            output_revision = storage.read_game_bytes_snapshot(ctx.project_id, output)[1]
        except FileNotFoundError:
            output_revision = None
    if entry not in snapshot:
        raise ValueError(f"找不到可打包入口：{entry}")
    content, report = await bundle_html(entry, snapshot, node, compiler)
    with storage._lock:
        for path in report["inputs"]:
            try:
                current = storage.read_game_bytes_snapshot(ctx.project_id, path)[1]
            except FileNotFoundError:
                current = None
            if current != revisions[path]:
                raise FileConflictError(f"打包期间 {path} 已变化，请重新调用 bundle_web_game。")
        storage.write_game_file(ctx.project_id, output, content, expected_revision=output_revision)
        ctx.state.setdefault("file_revisions", {})[storage.game_file_key(ctx.project_id, output)] = content_revision(content.encode("utf-8"))
    ctx.services.refresh_preview(ctx.project_id)
    ctx.emit("file.changed", {"path": output, "size": len(content)})
    warnings = "\n" + "\n".join(report["warnings"]) if report["warnings"] else ""
    return ToolOutput(f"已生成 {output}（{len(content.encode('utf-8'))} 字节，合并 {len(report['inputs'])} 个源文件）。"
                      f"预览：/play/{ctx.project_id}/{output}。"
                      f"请用 play_game(entry=\"{output}\", standalone=true, ...) 验证产物。打包成功不代表玩法验收通过。{warnings}", [output])
