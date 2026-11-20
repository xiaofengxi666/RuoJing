# UE 材质与骨骼动画验收 · 2026-11-17

在首轮共享能力、诊断和资产导入的基础上，补齐 UE 基本体贴图材质，并用真实 UE5.8 验证命名骨骼动画。
实现与接手方式见 [DSL 交付说明](../dsl-delivery.md)，原始测量摘要见
[机器可读结果](dsl-unreal-materials-20261117.json)。

参考 DreamShader 的 `Docs/zh-CN/getting-started/first-material.md` 和 `Tools/Parity/README.md` 中
材质资产与可复验结果的工作方式；本轮代码独立实现，未复制 DreamShader 代码。

## 结果

| 检查 | 结果 |
| --- | --- |
| DSL 完整回归 | 105 项通过，5 项 Godot 实机用例因未配置 Godot 跳过 |
| 后端相关回归 | 150 项通过，1 项跳过，1 项 Godot 实机用例未选取 |
| 类型、构建与文档 | DSL 类型检查、单文件打包、能力文档一致性检查通过 |
| 无 UE 交付 | ZIP 含源码、4 个原始文件、清单和导入脚本；准确显示 3 项资源和 1 项材质待导入 |
| 真实 Edge | 目标选择、警告、源码位置、ZIP 下载、390px 布局及缺失资产失败共 6 项通过 |
| UE5.8 真实构建 | `AssetProofEditor Win64 Development` 编译通过，3 项资源与 1 项材质导入检查通过 |
| UE 重复导入 | 原始资源和当前材质全部返回 `unchanged`，新报告绑定本次请求与清单 |
| UE 动作资源 | `idle`、`walk` 两个 AnimSequence 可加载，骨架与模型匹配 |
| UE 实际运行 | GPU 模式正常启动、tick 并退出；运行日志无本脚本匹配的错误或缺失资源信息 |
| UE 运行证据 | 贴图绑定、材质参数、动画时间推进和骨骼姿态变化全部通过 |
| 材质版本交付 | 导出包只包含当前引用的 1 个材质 `.uasset`，本地历史版本保留 |

后端命令从 `core/` 执行，使用短临时目录及 `-p no:cacheprovider`，覆盖
`test_dsl_delivery.py`、`test_dsl_engine.py`、`test_dsl_workflow.py`、`test_dsl_sourcemap.py`、
`test_engine_execution.py`、`test_engines.py`、`test_local_toolchains.py`，并排除 `real_godot`。
类型检查、真实 Edge 和 UE 验收在宿主环境执行。
本轮未重跑完整后端或前端单元套件；首轮完整测试结果保留在 [历史记录](dsl-delivery-20261117.md)。

## 实机样例与观察

样例由脚本本地生成：一个包含 `root`、`hips` 两根骨骼及 `idle`、`walk` 动作的 glTF 三角模型，
外部几何缓冲、四色 PNG、WAV，以及使用此纹理的平面。没有调用模型生成服务。
基本体材质声明为：

```text
material Checker {
  color #fff
  texture "assets/checker.png"
  metallic 0.25
  roughness 0.65
  emission 1
  opacity 0.75
}
```

生成的材质图连接基础色、金属度、粗糙度、自发光和透明度；纹理乘颜色，alpha 乘透明度。
`opacity < 1` 使用半透明混合。运行中的动态材质核对颜色为白色，金属度为 0.25、粗糙度为 0.65、
透明度为 0.75；真实 GPU 截图中红、绿、蓝、黄各有超过画面 2% 的像素。
模型在视口外播放 `walk`，观察扩展持续刷新其姿态，检查动画时间变化与 `hips` 的实际位置变化。
`idle` 验证导入及骨架引用，本样例未播放它。

![UE5.8 GPU 视口中的四色纹理](dsl-unreal-materials-20261117.png)

截图来自实际游戏视口的 `FScreenshotRequest`。验收专用 native 扩展固定曝光并关闭泛光，
只影响隔离样例；本次不是 NullRHI 画面验收。

## 交付和失败处理

材质图由随包的 `Tools/import_assets.py` 创建。节点连接、材质编译、保存、参数或贴图绑定不符时，
导入失败，后端不生成新的 ZIP。报告必须与本次请求、清单 SHA-256、全部资源及材质路径匹配。
生成的材质路径带配置版本，参数变更新增资产，回到旧配置通过历史记录复用；不覆盖旧资产。
原始模型、音频或贴图来源及依赖改变时仍要求新的导出目录。

失败回归覆盖着色器编译、节点连接、贴图绑定、保存、无来源已有材质、来源配置冲突、缺失或错误的
材质报告，以及动作歧义和骨架不匹配；另有材质配置修改后恢复旧版本的回归。
复用时检查标量与贴图绑定，没有逐一比较人工修改过的完整材质图。

## 重现与证据

在 `core/` 执行：

```powershell
& '..\.venv\Scripts\python.exe' -X utf8 -B scripts/verify_dsl_unreal_assets.py --output '<新的证据目录>' --editor 'E:\UE\UE5.8\UE_5.8\Engine\Binaries\Win64\UnrealEditor-Cmd.exe'
```

复跑已存在的合成工程时加 `--reuse-fixture`，脚本备份先前报告，重新检查导入与当前材质打包，
并要求本次新生成运动报告和 GPU 截图。

本机完整证据位于 `.validation/`：

- `dsl-unreal-materials-core.xml`：最终相关后端结果。
- `dsl-ue-material-portable-final/report.json`：最终编译器的无 UE 导出结果。
- `dsl-ue-material-ui-final/report.json`、`desktop.png`、`mobile.png`：Edge 验收。
- `dsl-ue-material-motion4/report.json`、`runtime.log`、`texture-proof.png`：真实 UE、动画与 GPU 结果。
- `dsl-ue-material-motion4/game/build/unreal.zip`：包含实际 `.uasset` 的独立工程包。
- `dsl-ue-material-native/report.json`：本轮较早的静态模型、音频、贴图和材质导入记录。

真实引擎验证限于 UE5.8 和上述简单样例。没有验证所有骨骼模型、导入插件、引擎版本、
独立打包的游戏播放器或完整游戏的跨引擎视觉一致性；PBR 参数验证也不等同于光照下的画质对比。
