# 模型资产交付契约

在已有动作契约、导入来源和 Blender 场景追踪之上，若境增加了可选的工程文件 `MODEL_DELIVERY.json`。它描述模型进入游戏时应满足的规格。清单、模型字节、来源版本或游戏源码改变后，旧检查不能用于当前交付。没有清单的旧工程保留原有流程。

几何检查针对单场景 GLB。所有节点都须接入该场景，多场景或游离节点会记为 `unknown`。Web / three.js 可用浏览器采集实际绘制记录。Godot 4 可用原生试玩路线采集模型实例和骨骼动作。其他引擎仍可使用几何检查，并在原有验收清单中安排原生运行验证。

## 清单

由建模师和工程师依据用户要求维护，使用已有 `write_file` / `edit_file` 的版本冲突保护。以下是一个测试道具的示例，尺寸与预算不能直接套用到其他资产：

```json
{
  "schema": 1,
  "models": [
    {
      "target": "assets/models/prop.glb",
      "unit": "meter",
      "up_axis": "+Y",
      "dimensions_m": [2, 1, 3],
      "tolerance_m": 0.02,
      "ground_origin": true,
      "forward_axis": "+Z",
      "forward_marker": "Front",
      "required_materials": ["wood"],
      "max_materials": 1,
      "max_triangles": 2000,
      "collision_nodes": ["Collider"],
      "animations": ["Open"],
      "require_runtime": true
    }
  ]
}
```

每项都要填写 `target`，值为 `.glb` 文件相对工程根目录的规范化路径。每个目标只能出现一次，清单最多 32 项。`role` 为 `character`、`vehicle` 或 `weapon` 时还要填写 `forward_axis`。`require_runtime` 默认 `true`。未知字段会报错。尺寸按 **glTF 的 X/Y/Z** 填写，Y 为高度。允许零厚度，但至少一轴必须大于零。

| 字段 | 实际检查范围 |
| --- | --- |
| `role` | 角色 `character`、载具 `vehicle`、武器 `weapon` 必须声明 `forward_axis`。普通道具和布景可用 `prop`、`scenery`，兼容历史清单省略角色字段。 |
| `unit / up_axis` | 当前只接受 glTF 2.0 的米 / +Y 坐标约定；物体实际尺度由尺寸要求核对 |
| `dimensions_m / tolerance_m` | Blender 重新导入后第 0 帧的实际网格顶点世界轴包围盒；保留导出原点与缩放，不自动归一化 |
| `ground_origin` | 网格最低点是否在 Y=0 的容差内；不校验原点是否位于水平中心 |
| `forward_axis / forward_marker` | 指定标记时测量从原点到标记的向量，夹角余弦至少 0.999。省略标记时核对绑定当前 GLB 摘要的四视图评审或内置审查记录，缺少证据时为 `unknown`。 |
| `required_materials / max_materials` | 导入场景中网格面实际使用的材质名称和数量；不证明纹理外观或着色正确 |
| `max_triangles` | 导入场景中各网格实例的三角形总数，包含碰撞代理 |
| `collision_nodes` | 命名节点存在且具有非空三角形网格；不证明已接入物理引擎或碰撞形状合适 |
| `animations` | 指定名称的剪辑导入为可用动作并有非零时长；不证明游戏已播放、循环设置或变形质量 |
| `require_runtime` | Web 核验加载字节、场景树与绘制回调。Godot 核验槽位的 GLB 来源路径、文件 SHA-256、已实例化的可见网格，以及试玩步骤声明的骨骼动作 |

正面标记的语义需作者确认，工具不会从网格推断“脸朝哪边”。动画模型的尺寸是指定初始帧的测量，不是整个动画的包络。GLB 容器、外部依赖和扩展检查复用已有结构报告；有外部 URI 或未验证扩展时不会按完整单文件交付通过，也不会为检查下载依赖。

Godot 试玩还可在向前行走的步骤核验模型的实际朝向。在画布选择「模型换装与复验」后，步骤报告会显示被测实例的正面轴、移动帧数和最小点积。正面轴按 GLB 文件哈希匹配视觉评审或人工登记的结果；文件内容变化后，原哈希的结论失效。[路线声明与公差](../core/ruojing/engines/guides/godot.md) · [内置骑士与法师的四向实拍](../core/ruojing/game_assets/kaykit-orientation.png)

## 使用流程

1. 按需求编写清单，并通过 `import_asset` 导入模型。清单要求的模型没有当前导入来源记录时，几何交付检查不通过。
2. 完成加载与游戏接线。新的 three.js 工程自带 `vendor/ruojing-models.js`；已有工程调用 `install_model_delivery_runtime` 安装。替换已有且不同的模块前须 `read_file`，与其他工程文件一样执行版本检查。
3. 完成源码修改后调用 `check_model_delivery`。它在独立的 Blender 后台进程中测量导入副本的不可变临时快照，报告每个目标路径及检查项。未配置 Blender 为 `not_run`；没有证据、无法判断或检查中途改版均不算通过。
4. 依照原有流程运行 `engine_validate` / `engine_run`。这些诊断工具不要求交付先通过，便于继续修复。
5. 使用 `play_game` 正常操作到所需模型所在场景。它同时采集运行引用，并将规格检查和运行检查纳入结果。声明的必需模型尚未验证时，本次试玩 `ok` 为 `false`。
6. `report_qa(passed=true)`、`report_experience(passed=true)` 及 `engine_export` 要求当前交付检查通过；原有验收项仍须分别满足。提交未通过结论不受这个门槛限制。服务层直接导出也执行同一检查。

从 `src/main.js` 使用本地加载器：

```js
import { loadModel } from '../vendor/ruojing-models.js';

window.__ruojingReady = false;
const gltf = await loadModel(new URL('../assets/models/prop.glb', import.meta.url).href, scene);
// gltf.scene 已加入 scene；继续真实游戏接线与渲染。
window.__ruojingReady = true;
// 永久销毁该实例时清理观测记录（不代替释放几何/材质/纹理）。
// gltf.releaseDeliveryObservation();
```

模块复用工程的 `three` / `three/addons/` importmap，当前仓库固定版本是 r180，不升级库。需要解码器时可传入已配置的 `GLTFLoader` 作为第三个参数。模块对真实响应字节计算 SHA-256、解析 GLB、加入指定 `THREE.Scene`，并串接网格 `onAfterRender`。仅记录连接到页面的 canvas、默认渲染目标和指定场景的绘制；离屏渲染不计入。

对于[单文件 HTML](token-efficiency.md#打包使用与限制)，内嵌模型保留工程相对路径，但哈希仍取自实际加载的字节。原本自包含的 GLB 字节不变；把外部贴图内嵌进 GLB 后，成品可以试玩，但它的新哈希不能作为原始 GLB 的一致性证据。

试玩在初始画面和各操作后采样 `window.__ruojingModelEvidence()`。模型至少一次满足字节一致、仍在其场景树中、完成过绘制即可证明本场景曾使用它，因此正常游戏后续移除已消费的物品不会抹掉此前采样。只加载而在绘制前移除的模型不能通过。记录和钩子属于协作式诊断，游戏代码可以修改它们；它们不是对抗恶意游戏代码的认证机制。绘制提交不证明像素可见、未被遮挡、材质正确或画面好看，这些仍需截图和视觉评审。

## 证据与失效

Godot 项目在 `ruojing-playtest.json` 中声明与交付清单目标对应的模型槽位，在输入步骤通过 `model_slot` 引用。执行「工程 → 校验」或在画布复验槽位可取得当前工程的原生运行记录。几何测量仍通过 `check_model_delivery` 完成。勾选画布的实机帧选项会打开本机 Godot 渲染窗口，便于检查朝向、遮挡和材质。无头运行只采集节点、来源和动作状态。[Godot 试玩路线](../core/ruojing/engines/guides/godot.md)

`read_project.creation_state.model_delivery` 显示当前清单、每项检查和缺失原因。`check_model_delivery` 返回独立报告 URL。项目的 `runtime/model_delivery/` 保存带 UUID 的历史报告和 `static.json` / `runtime.json` 最新记录；报告不写进游戏目录，避免报告本身改变工程版本。

几何报告绑定工程版本、实际检查的 GLB SHA-256、测量数据及 Blender 版本。运行报告绑定工程版本、试玩 id、浏览器场景是否成功，以及通过采样的索引。逐次运行观测保存在原试玩 `report.json` 的 `model_observations` 中。最终交付同时需要当前版本的几何与运行证据；只修改清单放宽要求同样会使旧证据过期，不能沿用旧通过结论。

报告中的 `passed` 仅覆盖该检查的范围；`failed`、`unknown`、`not_run` 均不构成通过。清单损坏会在概览中显示原因，并阻止交付。已有交付报告的工程若清单被删除，返回 `DELIVERY_CONTRACT_MISSING`，需恢复清单；不会自动退回旧工程流程。清单文件本身由既有文件权限和工程历史管理，不是独立的用户签署审批文档。

## 验证

在 `core/` 运行：

```text
python -m pytest tests/test_asset_delivery.py tests/test_creation_actions.py tests/test_model_validation.py -q -p no:cacheprovider
python scripts/verify_model_delivery.py --output ../.validation/model-delivery --blender D:/Blender5/blender.exe
```

第一条的 worker 和浏览器事实明确使用隔离合成夹具。第二条实际启动 Blender 后台和隔离浏览器，创建测试 GLB、检查尺寸/材质/标记/代理/动画，验证点击、加载未入场景的失败、恢复及错误尺寸定位，不调用模型或付费服务。`--blender` 替换为本机路径，也可省略使用现有路径发现。
