# 参数化建模首图预览验证

日期：2026-10-24。范围：`build_parametric_model` 首图预览、建模师 Blender 运行约束，以及已有模型评审流程的兼容性。

## 行为

- 参数化构建后只渲染一张 384×384 透视 PNG；首次工具返回提供 `preview_url`，同时通过既有资产事件供资产库展示。
- `preview_url` 进入工具产物列表；预览渲染失败或未生成文件时保留模型，返回空链接及 `preview_warning`，不能据此宣称视觉验收通过。
- 未填写 `name` 时使用 `ModelSpec.title`，避免访问不存在的 `spec.name`。构建本身失败时仍返回失败，不发布模型或预览。
- `review_model` 仍请求全套 768px 四视图，不复用构建时的快速预览。
- 建模师说明补充 GUI 与无头进程的职责、时间轴相机绑定检查，以及临时关闭保存备份后恢复用户会话设置。

## 验证结果

- 受控回归：90 项通过，1 项真实 Blender 测试单独运行。覆盖建模、视觉评审、动画评审、3D 服务、制作路线与实时通道。
- 真实 Blender 集成：1 项通过，运行环境为本机 `D:/Blender5/blender.exe`，返回版本 `5.2.0 LTS`。实际构建 GLB，生成唯一一张 384×384 PNG，并成功导入游戏工程。
- 同一真实资产继续调用默认 `views`，生成正视、侧视、俯视、透视四张 128×128 PNG；此处缩小尺寸用于集成验证，正式评审的 768px 参数另由回归测试检查。
- 目视检查快速预览：主体、金色锁扣和测试用悬浮球均可见。悬浮球是验证几何硬错误的刻意输入，报告仍标记 `floating`。
- `py_compile` 和目标文件 `git diff --check` 通过。

首次回归使用仓库内的较长临时路径，一项已有的截图替换测试在普通 Windows 路径下失败；文件路径长 263 个字符，经扩展路径确认文件实际存在。换到短临时目录后，同组 90 项全部通过。仍有一条已有的 Starlette/httpx 弃用提示。

## 复现

在仓库根目录使用 PowerShell：

```powershell
$env:PYTHONUTF8 = '1'
$previewTestRoot = Join-Path ([System.IO.Path]::GetTempPath()) ('rjp-' + [guid]::NewGuid().ToString('N').Substring(0,8))
python -m pytest core/tests/test_modeling.py core/tests/test_visual_review.py core/tests/test_animation_review.py core/tests/test_model3d_providers.py core/tests/test_production_routes.py core/tests/test_blender_rt.py -k 'not test_blender_builds_game_ready_glb' -q -p no:cacheprovider --basetemp $previewTestRoot

$previewBlenderRoot = Join-Path ([System.IO.Path]::GetTempPath()) ('rjb-' + [guid]::NewGuid().ToString('N').Substring(0,8))
python -m pytest core/tests/test_modeling.py::test_blender_builds_game_ready_glb -q -p no:cacheprovider --basetemp $previewBlenderRoot
```

## 边界

- 首次响应仍需完成建模、GLB 导出和单张渲染；没有实现逐部件流式预览，也没有承诺固定响应秒数。
- 真实集成只验证了上述本机 Blender 环境，未覆盖所有 Blender 版本和 GPU。没有重新打包安装版或执行前端浏览器验收。
- 本轮不包含运行日志入口或交付报告字段的完整验收；已有校验报告实现保留。
