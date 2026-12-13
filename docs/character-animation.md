# 角色动画管线：绑骨、动作与 3D 转精灵图

生成式 3D 模型是静态的。这条管线给角色加上骨架和标准动作，再按需渲染成 2D 精灵图，供 3D 和 2D 游戏共用同一套角色资产。2D 用法与《死亡细胞》的美术管线相同：先做 3D 动画，再固定机位逐帧渲染，所以同一角色的所有帧比例、配色、朝向一致。

全部工具属于 3D 建模师（`modeler`）。

```
generate_3d_model ─→ review_model ─→ rig_and_animate ─┬─→ review_animation ─→ import_asset      （3D 游戏：glb）
                                                     └─→ render_sprites ─→ review_animation ─→ import_asset（2D 游戏：png + json）
```

## 规划阶段

制作人的可用专家名单里有一节「角色动画管线」，由 `Services.animation_pipeline_status()` 按当前设置生成：

- 云端绑骨需要配置 Tripo 或 Meshy。站姿四足模型也可通过本地 Blender 制作原地步行。
- 精灵图渲染和动画评审还需要 Blender。

不可用时，制作人不安排这些任务，改用静态资产加代码动画，并在方案说明里告知用户，避免执行到一半才失败、白花 credits。策划在 GDD 资产清单里用标准动作名列出每个角色的动作；2D 角色还要写视角、单帧高度和风格。

## 工具

### `rig_and_animate`

服务商绑骨并套用标准动作，产出新的模型资产，原模型不变。

- **标准动作名**：`idle walk run jump fall attack shoot hurt death`。各服务商在内部映射到自己的动作库；没有的动作跳过，并列在 `unsupported_motions` 里，不用相近动作冒充。
- **服务商选择**：云端优先用生成该模型的服务商。人形可用 Meshy 或 Tripo，其他云端骨架交给 Tripo。
  - 同一服务商生成、且本地 glb 与生成时的 sha256 一致，才凭任务 id 引用；否则上传 glb。任务 id 被拒（如过期）时改走上传重试一次。
- **Tripo v3**：`rig-check`（免费）→ `rig`（人形 `v1.0-20240301`，其他骨架 `v2.5-20260210`）→ `retarget`（每批最多 5 个预设）。约 25 + 10/动作 credits。
- **Meshy**：`rigging` → `animations`（`action_ids` 一次最多 10 个，单文件多剪辑）。约 5 + 3/动作 credits，只支持有贴图的人形。动作 id 运行时按名称搜索动作库并缓存；动作库查询失败直接报错，不当成"没有这个动作"。
- **剪辑命名**：剪辑统一改成标准动作名（`modeling/gltf.py`，纯 Python 改写 glb）。服务商按动作分文件返回时，由 Blender 合成一个 glb，每个动作一条 NLA 轨道（`blender_worker.merge_clips`）。
- **验收**：没有蒙皮、缺少请求的动作、动作时长为 0，任一情况都不入库。资产 meta 记录父资产、骨架类型、骨骼数、剪辑、跳过的动作、服务商任务 id、实际消耗和 `rig_input`（`task_id` 或 `upload`）。

本地四足步态接受无骨架、无底座、四脚分开站立的 GLB。例：`rig_and_animate(asset_id=…, provider="blender", rig_type="quadruped", motions=["walk"], walk_settings={"forward_axis":"+Z","cycle_seconds":1.2,"stride_degrees":20})`。正面轴使用源 GLB 的坐标。工具为原网格绑定躯干和四组上下腿骨，导出后重新载入并测量四条腿的蒙皮位移。结果资产记录源文件指纹、步态参数和四脚位移，消耗 0 个服务商 credits。

### `render_sprites`

用 Blender 固定正交机位，把带动画的模型逐帧渲染成透明背景精灵图，每个动作一行。

- **视角**：`side`（横版，角色朝向画面右侧）、`front`、`three_quarter`（斜 45° 俯视）。
- **风格**：`smooth`；`pixel` 关闭抗锯齿并二值化 alpha，配合 48–96 像素的单帧高度得到像素风。
- **去除根运动**：相机水平跟随根骨骼，动作原地播放。动作本来的位移记为 `advance_px`，引擎按 `advance_px / duration` 设置移动速度，避免滑步。
- **固定尺寸与锚点**：所有动作的所有帧共用一个包围盒，单帧尺寸固定，脚底锚点在每格的同一像素。
- **检查**：空白帧不入库；角色碰到画面边缘记为警告。
- **颜色管理**：用 Standard。Blender 默认的 AgX 会让贴图颜色发灰。

### `review_animation`

把精灵图（或带动画的模型先渲染一张 `three_quarter` 临时精灵图）铺中灰底、画格线、小尺寸整数倍放大，再连同各行动作说明交给视觉模型（设置里的 `llm.vision_model`）。

- **检查项**：网格穿插、肢体变形、动作是否符合名称、循环动作首尾是否连贯、各动作比例是否一致。
- **强制打回**：渲染发现空白帧时，无论视觉模型怎么评，`decision` 都是 `revise`。
- **局限**：静态总览图看不出节奏和手感。主观品质仍应在验收清单里列为 `human_review`。

## 帧信息 json

`render_sprites` 在资产库和工程里都写一份与 png 同名的 `.json`。`import_asset` 导入精灵图时会一起写入，两个文件都先通过版本检查再写。

```json
{
  "format": "ruojing-spritesheet", "version": 1, "image": "hero_side.png",
  "frame_width": 48, "frame_height": 96, "columns": 7,
  "anchor": [17.08, 92.44], "pixels_per_meter": 53.87, "view": "side", "style": "pixel",
  "animations": [
    {"name": "run", "row": 0, "frames": 7, "duration": 0.583, "loop": true, "advance_px": 53.9, "fps": 12}
  ]
}
```

- `anchor`：脚底在单帧内的像素坐标。
- `loop`：`idle walk run fall` 为循环动作，其余不循环；不循环的动作保留最后一帧，例如倒地姿态。

Godot 与 Web 的读取示例分别在 `core/ruojing/engines/guides/godot.md` 和 `web.md` 里。Godot 导出时，json 默认不会打包，新工程的 `export_presets.cfg` 已设置 `include_filter="*.json"`。

## 验证状态

- **自动化测试**：`test_model3d_providers.py`、`test_model3d_rigging_api.py`、`test_rigging.py`、`test_sprites.py`、`test_animation_review.py`。服务商请求全部走 `httpx.MockTransport`，不消耗额度。依赖 Blender 的用例会用 `tests/blender/make_rigged_fixture.py` 现场生成带蒙皮的测试角色，跑真实的合并、渲染和总览图；没装 Blender 时这些用例跳过。
- **尚未对真实服务商调用过**。以下几点来自文档摘录，代码做了兼容，需要第一次真实调用确认：
  - Tripo 图生模型的字段名是 `input` 还是 `file_token`；
  - Tripo 批量重定向返回一个多剪辑文件，还是每个动作一个文件；
  - Tripo 绑骨的模型版本名；
  - Meshy 动作库接口的返回结构，以及 idle、walk 等动作的实际 id。
- **Web 读取示例**：已在 Node 里用模拟画布验证帧选择、锚点和翻转。
- **Godot 读取示例**：还没有在真实 Godot 里运行过。
