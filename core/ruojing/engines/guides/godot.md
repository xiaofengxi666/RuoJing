# Godot 4 工程规范（{dimension} 游戏）

工程根目录就是 `res://`。脚手架已有：`project.godot`、`scenes/main.tscn`（入口场景）、`scripts/main.gd`、`export_presets.cfg`、`assets/`。

## 必须遵守（Godot 4 语法，不是 Godot 3）
- `extends CharacterBody2D` / `CharacterBody3D`（不是 KinematicBody）；移动：设置 `velocity` 后调用无参 `move_and_slide()`。
- 信号：`button.pressed.connect(_on_pressed)`、自定义 `signal died(score: int)`，触发 `died.emit(10)`。不要用字符串形式的 `connect("pressed", self, "...")`。
- 导出变量 `@export var speed := 300.0`；节点引用 `@onready var sprite: Sprite2D = $Sprite2D`。
- `instantiate()`（不是 instance()）、`queue_free()`、`get_tree().change_scene_to_file("res://scenes/x.tscn")`、`await get_tree().create_timer(1.0).timeout`（不是 yield）。
- 静态类型优先：`func hit(amount: int) -> void:`；缩进只用 Tab。
- 2D：`Sprite2D`、`AnimatedSprite2D`、`Area2D`+`CollisionShape2D`、`Camera2D`、`TileMapLayer`。3D：`MeshInstance3D`、`StaticBody3D`、`Camera3D`、`DirectionalLight3D`、`WorldEnvironment`。
- 渲染器为 GL Compatibility（兼容 Web 导出），不要依赖 Forward+ 专属特性（如 SDFGI、体积雾）。

## 输入
不要手写 project.godot 的 `[input]` 段（序列化格式复杂易错）。在入口脚本 `_ready()` 里用代码注册：
```gdscript
func _ensure_action(action: String, keys: Array[Key]) -> void:
	if not InputMap.has_action(action):
		InputMap.add_action(action)
	for key in keys:
		var ev := InputEventKey.new()
		ev.physical_keycode = key
		InputMap.action_add_event(action, ev)
```
之后用 `Input.get_axis("move_left", "move_right")`、`Input.is_action_just_pressed("jump")`。

## 场景文件 .tscn（文本格式）
```
[gd_scene load_steps=3 format=3]

[ext_resource type="Script" path="res://scripts/player.gd" id="1"]
[ext_resource type="Texture2D" path="res://assets/player.png" id="2"]

[sub_resource type="RectangleShape2D" id="shape_1"]
size = Vector2(32, 48)

[node name="Player" type="CharacterBody2D"]
script = ExtResource("1")

[node name="Sprite2D" type="Sprite2D" parent="."]
texture = ExtResource("2")

[node name="CollisionShape2D" type="CollisionShape2D" parent="."]
shape = SubResource("shape_1")
```
- `load_steps` = ext_resource 数 + sub_resource 数 + 1。id 在文件内唯一即可，不要写 `uid=`。
- 子节点 `parent="."`，孙节点 `parent="Sprite2D"`。实例化子场景：`[ext_resource type="PackedScene" path="res://scenes/enemy.tscn" id="3"]` 然后 `[node name="Enemy" parent="." instance=ExtResource("3")]`。
- 复杂结构推荐在 GDScript 中用代码创建节点（`add_child`），更不容易写错。

## 资源
- 图片/模型先用 `import_asset` 复制进 `assets/`，得到 `res://assets/...` 路径。
- `.glb` 模型：`var scene: PackedScene = load("res://assets/xxx.glb")`，`add_child(scene.instantiate())`。glTF 为 Y 轴向上、单位米。
- 精灵图默认像素风过滤（Nearest）；需要平滑时设置 `texture_filter = CanvasItem.TEXTURE_FILTER_LINEAR`。
- `render_sprites` 生成的精灵图带同名 `.json` 帧信息（每个动作一行，`anchor` 是脚底在单帧内的像素坐标）。导出时 json 不是资源，`export_presets.cfg` 的 `include_filter` 必须包含 `*.json`（新工程已配置）。用代码构建 `SpriteFrames`：
```gdscript
func load_sheet(json_path: String) -> Dictionary:
	var info: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(json_path))
	var texture: Texture2D = load(json_path.get_base_dir().path_join(info.image))
	var frames := SpriteFrames.new()
	frames.remove_animation("default")
	var w := int(info.frame_width)
	var h := int(info.frame_height)
	for anim in info.animations:
		frames.add_animation(anim.name)
		frames.set_animation_speed(anim.name, anim.fps)
		frames.set_animation_loop(anim.name, anim.loop)
		for i in int(anim.frames):
			var atlas := AtlasTexture.new()
			atlas.atlas = texture
			atlas.region = Rect2(i * w, int(anim.row) * h, w, h)
			frames.add_frame(anim.name, atlas)
	return {"frames": frames, "anchor": Vector2(info.anchor[0], info.anchor[1])}
```
  `AnimatedSprite2D` 设 `sprite_frames = sheet.frames`、`centered = false`、`offset = -sheet.anchor`，节点原点即脚底。side 视角角色朝右；朝左时把精灵节点 `scale.x = -1`（以脚底为轴翻转，不要用 `flip_h`，它不随锚点翻转）。动作已原地播放，`advance_px / duration` 是动画对应的移动速度（像素/秒），角色速度按它设置可避免滑步。

## 自检流程
对有开始菜单、选人或其他关键状态切换的游戏，在工程根目录编写或更新 `ruojing-playtest.json`，
用实际按键验证从入口进入游玩的路径。每一步可以发送一个 Godot 键名，并断言当前场景节点的属性。
例如下列配置适用于主场景以 `mode` 记录状态、用回车进入选人和战斗的游戏。按工程实际的输入、节点和属性编写。

```json
{"steps":[
  {"expect":{"property":"mode","equals":"title"}},
  {"key":"Enter","expect":{"property":"mode","equals":"crew"}},
  {"key":"Enter","expect":{"property":"mode","equals":"play"}}
]}
```

可用 `expect.node` 指定相对主场景的节点路径；步骤也支持可选 `hold_frames`（按住帧数）、`wait_frames`（等待帧数）、`click: {"x": ..., "y": ...}` 与 `capture`（在有渲染视口时保存 PNG 截帧）。执行 `engine_validate` 后检查各步断言和运行时错误；未配置步骤的工程只检查主场景启动。如需浏览器交互与视觉评审，先用 `engine_export(target="web")` 导出 `build/web/index.html`（导出失败时会自动清理陈旧产物），再对其调用 `play_game` 与 `review_playtest`。

写完后调用 `engine_validate`（headless 导入 + 运行），根据报错修改直到通过；不确定的 API 用 `lookup_api`（例如 `CharacterBody2D`、`Tween.tween_property`）查询本地 Godot 文档。

3D 工程可在同一份试玩文件里声明模型槽位。下面的移动步骤核对 GLB 来源、场景中的可见网格，以及按住方向键时的骨骼姿态变化。

```json
{
  "model_slots": {
    "scout": {"label": "巡岛员", "node": "Player/Avatar", "target": "assets/scout.glb"}
  },
  "steps": [
    {"key": "Up", "hold_frames": 25, "model_slot": "scout", "clip": "Walking_A", "expect_forward_motion": true,
     "expect": {"property": "collected", "equals": 1}, "capture": "拾取第一枚透镜"}
  ]
}
```

槽位路径相对当前场景，目标为工程 `assets/` 下的 GLB。动作名按引擎导入后的名称填写。试玩器在按键和等待帧内采样，至少两帧同时观测到播放时间与绑定骨骼的局部姿态发生变化。静态道具省略 `clip`。画布的「模型换装与复验」使用相同声明和路线。

工程只需声明试玩路线，就可以在画布「模型换装与复验」里勾选实机帧和连续录制。Godot 在视口绘制完成后按模拟时间每秒最多采样 10 帧，最长 20 秒。报告可按时间拖动，并显示与输入步骤关联的未变化、跳变和闪烁观测。减少动态和暂停的验收见《潮汐信标》的 `mechanic_contract.json` 与随模板提供的试玩路线。

本机可用 FFmpeg 和 ffprobe 时，报告还提供静音 H.264 MP4 下载。可在引擎设置中指定两者的路径，也可以通过环境变量 `RUOJING_FFMPEG`、`RUOJING_FFPROBE` 或系统 `PATH` 提供。逐帧回放和时序检查可单独使用。

在角色应当向前行走的步骤设 `expect_forward_motion: true`。每个有水平位移的采样帧都会将模型实例的世界正面与位移方向比较，允许偏差 45°。报告保留正面轴、移动帧数和最小点积。横移、倒退和原地转身步骤可省略此项。

内置 KayKit 骑士和法师按原件 SHA-256 登记为 glTF `+Z`。项目模型可用 `review_model(check_orientation=true)` 核验，保留相机位于正负 X/Z 的视图、可见依据和模型哈希。人工核验或需要将结论随工程分发时，在对应槽位的 `forward_axes` 对象里，以完整的小写 SHA-256 为键、以 `+X`、`-X`、`+Z` 或 `-Z` 为值。模型换版后需核对新字节。

## 护盾反馈

要接入特效页的护盾预设，复用《潮汐信标》的 `game/feedback/`，参考模板 `main.tscn` 的 Player 子树。玩家提供无参数信号 `shield_hit` 和 `wave_blocked`，以及 `Chest` 和 `ShieldHand` 两个 Marker3D。将 `shield_player.gd` 挂在玩家的一个子节点上，`sheet` 和 `atlas` 分别绑定 `res://feedback/shield.json` 与 `res://feedback/shield.png`，在试玩路线顶层声明 `"shield_feedback": "feedback/shield.json"`。从玩家的受击处理发出相应信号。接收器会读取图集原点、帧率、挂点与音色，跟随玩家移动，使用当前视口的 Camera3D 叠加短暂震动。
