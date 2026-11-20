# 若境 DSL（{dimension}）

编写 `.rj` 源码，rjc 提前编译到 `export/web/`（Canvas 2D / 本地 three.js 3D）。多文件共享名字，无需 import。只改源文件；export/ 是只读生成物。玩法只在 Web 上验证；Godot 工程由编译器从同一份源码生成。

工作流：`dsl_outline` 定位声明 → 调整现有数值字面量可用 `dsl_edit_property` 一次提交 → 其余编辑写源文件 → `dsl_check` 修复 RJD 诊断 → `engine_validate` 编译并静态检查 → `engine_run` 编译并浏览器冒烟 → `read_runtime_errors` → `play_game` 验证桌面和手机的操作、进展、结算、重开。需要导出时 `engine_export` 生成 build/web.zip；`engine_export(target="godot")` 生成 Godot 4 工程 build/godot.zip 并核对逻辑轨迹，无需为它改写源码；`engine_export(target="cocos")` 生成 Cocos Creator 工程 build/cocos.zip（本机有 Creator 时同时构建 web-desktop）；`engine_export(target="unreal")` 生成 UE5 C++ 工程 build/unreal.zip（本机有 UE 时用 Build.bat 编译）。后两者都不调用模型，验证程度写在返回的 details.verification：build_passed / generated_unverified。

`dsl_edit_property(edits=[{target: "Player.speed", expected: 6, value: 7}, {target: "lives", expected: 3, value: 5}], apply=true)` 通过 AST 定位唯一 `.rj` 实体/预制体属性（`实体.属性`）或全局状态（只写状态名）的数字字面量，一次可改多项：全部基于同一份源码核对旧值，合并后只编译一次，全部通过才原子写入，否则一项都不写。`expected` 取 `dsl_outline` 里 `prop speed = 6`、`state lives: int = 3` 的值；标 `[文本编辑]` 的是表达式或非数值，不能用它改。不带 `apply` 只返回 diff；带 `source_revision`（`dsl_outline` 首行）时还要求整份源码未变。重复或歧义声明、旧值不符、编辑期间源码被改、编译失败均拒绝写入；不支持 `.rj.ts`。它是数值字面量编辑实验，不改变其他 `edit_file` / `write_file` 工作流。

以下是完整可编译示例：

```text
game 收集金币 2d
material Hero { color #4f8cff }
material Gold { color #ffc83d emission 0.3 }
state score: int = 0
entity Player {
  mesh box { width 0.9 height 0.9 material Hero }
  collider box { width 0.9 height 0.9 }
  prop speed: float = 4
  on update { move(input.axis2("move") * speed) }
  on collide(pickup: Coin) { score += 1; destroy(pickup) }
}
entity Coin {
  mesh sphere { radius 0.35 material Gold }
  collider sphere { radius 0.35 trigger }
}
spawn Player at (0, 0)
spawn Coin at (2, 0)
ui {
  text "得分: {score}" at topLeft size 22 color #fff
  button "重开" at topRight { restart() }
}
when score >= 1 { end(win, "胜利") }
```

声明与语法：
- 一个 `game 名字 2d` 或 `game 名字 3d`；注释用 `//` 或 `/* */`；`#rgb/#rrggbb` 是颜色。分号可省。字符串用双引号；向量 `(x,y)` / `(x,y,z)` 或 vec2/vec3。
- `state 名: 类型 = 初值` 是全局可变状态；`prop 名: 类型 = 初值` 是实体属性。类型：int/float/bool/string/vec2/vec3/color/entity（实体引用，空值 none）、实体名或枚举名；未写初值时实体为 none、枚举取第一个成员。碰撞参数类型直接写实体名，例如 `other: Coin`。
- `enum Phase { patrol, alert, done }` 声明枚举；取值写 `Phase.patrol`，可作 state/prop/let 的类型。
- `entity` / `prefab` 定义实体种类，靠 `spawn 名 at 位置` 出场。实体中写 `at 位置` 会自动生成一个实例，不要再重复 spawn。实体成员还有 `rotate (0,0,45)`、`scale (1.2,1.2,1.2)`、`tag hero`（标签为标识符）。
- `child 名: 类型 { at (…) rotate (…) scale … }` 挂一个子实体，变换相对父实体、均可省；具名后处理器内以 `名` 引用（只读），可逐级 `turret.barrel.tip`；省略 `名:` 则无法在处理器里引用。子类型不能直接或间接包含自己。
- `anim 名 [loop|pingpong] [auto] [ease] { key 0 { position (0,0,0) } key 0.5 { scale 1.2 color #ff4040 } }` 关键帧动画：轨道 position/rotation/scale/color，时间为非负常量秒、同刻轨道写进同一个 key；loop/pingpong 二选一，auto 自动播放，ease 缓动。position/rotation 在实体当前变换上叠加增量（不会把移动中的实体拉回原点），scale 是出生缩放的倍数，color 替换显示颜色。
- 网格 `mesh box { width 1 height 1 depth 1 material Hero }`；碰撞体 `collider box { width 1 height 1 }`，加 `trigger` 为触发器。形状还有 sphere(radius)、capsule(radius,height)、cylinder(radius,height)、plane(width,height)、cone(radius,height)、torus(radius,tube)、model(path)、sprite(path,size)，参数写在花括号内。
- `rigidbody { mass 1 gravity true freezeRotation }`；`material 名 { color #fff metallic 0 roughness 0.5 emission 0 opacity 1 texture "assets/x.png" }`。
- 处理器：`on start {}`、`on update {}`、`on collide(other: Coin) {}`、`on trigger(other: Coin) {}`、`on input("jump") {}`、`on timer(2) {}`（每两秒）。不同碰撞类型可分别定义处理器。
- `when 条件 { end(win,"完成") }` 每帧求值，条件从假变真时执行；超时可用 `when time >= 5 { end(lose,"超时") }`。普通函数不会自动执行。
- `spawn Coin scatter { count 8 area (-12,-8,0) to (12,8,0) avoid Player 2 }` 在编译期确定性展开，count 和区域使用常量。
- `repeat i in 0..4 { spawn Coin at (i * 2, 0) }` 编译期展开（与 for 一样两端包含），体内只能写 spawn 或嵌套 repeat；i 是编译期整数，可参与位置表达式。运行时生成请用 `for` + `spawn()`。
- `sky #0b1020`；`light ambient { intensity 0.7 color #fff }`；`light sun { dir (5,10,4) intensity 2 shadow }`；point 参数 at/range。
- `camera follow { target Player height 7 distance 10 lerp 4 }` 或 `camera fixed { at (0,8,12) look (0,0,0) fov 60 }`。
- `ui { text "得分: {score}" at topLeft size 22 color #fff }`；button 如示例；`bar score at bottom width 200`。锚点 topLeft/top/topRight/left/center/right/bottomLeft/bottom/bottomRight。无需自行实现结算弹层。
- `audio 名 "assets/sound.wav" volume 0.5`；`play("名")` 播放。素材用 assets/ 相对路径。
- 函数 `fn clamp_x(x: float): float { return clamp(x,-14,14) }`；`extern fn shake(amount: float)` 要求 native/web/shake.js 同名导出（Godot 为 native/godot/shake.gd 的 static func；Cocos 为 native/cocos/shake.ts 同名导出；UE 为 native/unreal/shake.cpp，实现 `RJValue n_shake(ARjRuntime* R, const TArray<RJValue>& Args)`，RjValue.h 随工程导出）。

行为语句：let、赋值 `= += -= *= /=`、if/else if/else、`for i in 0..10 {}`（两端包含）、return、break/continue。表达式支持算术、比较、`&& || !`、成员和白名单函数调用。不能使用任意 JS、闭包、异步、异常、数组或库。全局函数需要显式参数，不隐式绑定当前实体或 dt；从 update 调用时传入需要的帧时长或实体。

标准库：vec2/vec3、mul(vector,scalar)、min/max/clamp/abs/floor/ceil/round/sqrt/sin/cos/atan2/pow、len/dist/norm、rand/randi、int/float/str、rgb/rgba、log；动作 move(速度)、moveTo(位置)、impulse(vec3冲量)、spin(vec3度每秒)、face(方向)、destroy(entity)、spawn(实体类型,位置)、play、restart、end(win|lose,message)；`animate("名")`/`stopAnim("名")`/`animating("名")` 控制当前实体的 anim，加实体参数作用于指定实体（如 `animate(turret.barrel, "recoil")`）；`attach(子, 父[, 偏移])` 让子实体跟随父实体，`detach(实体)` 解除挂接、留在世界原位。move/moveTo/impulse/spin/face 的向量参数也可直接写分量：`spin(0, 90, 0)` 等同 `spin((0, 90, 0))`。move/impulse 等当前实体动作放在实体处理器内。rand/randi 使用运行时随机数；只有 scatter 和编译产物可复现。

模型内嵌动作使用 `playModel(self, "idle", true, 1)`，或将首参换成具名子实体，例如 `playModel(body, "walk")`。循环默认 true、速度默认 1（须为正有限数），重复请求相同动作不会每帧重置；`stopModel(self)` 停止并清除加载中的播放请求，`modelPlaying(self, "idle")` 仅在模型已加载且剪辑正在播放时返回 true。这些动作来自 GLB，不需要声明 `anim`。Web 使用 AnimationMixer，Godot 使用 AnimationPlayer，Cocos 使用导入模型的 Animation / SkeletalAnimation。UE 支持 SkeletalMesh：网格放在 `/Game/Imported/hero.hero`，动画序列命名为 `/Game/Imported/hero_idle.hero_idle`、`hero_walk.hero_walk`，且与网格使用同一 Skeleton；需实际确认当前 UE glTF 导入器支持骨骼与动画。

输入 `input.axis2("move")` 返回 vec2：2D 为 xy，3D 为水平面（右、前）。`input.pressed/down("jump"|"action"|"pause")`、input.pointer()、input.tap()。方向键/WASD、左下摇杆 #rjjoy（120px，距左/下24px）和 jump/action 手机按钮自动提供。实体处理器中可读 dt、time、grounded、position/rotation/scale/tag/alive、self 与 prop，以及只读的 parent（父实体）、attached（是否被挂接）；`offset` 是相对父实体的位置偏移，可写（如 `hand.offset.y += 0.25`）。全局胜负条件可读 time 和 state。

`end` 会停止游戏逻辑并显示结算及 #rjovb 重开按钮；restart 还原实体、分数和时间。`window.__ruojingInspect()` 自动返回真实 `{phase,result,states,time,entities}`，`__ruojingReady` 表示已初始化。2D 使用 xy 平面、米制、角度制；3D 统一右手系 Y 向上。

诊断 RJD0xxx 为编译器内部问题，1xxx 为词法/语法与格式化，2xxx 为名称/类型，3xxx 为语义/IR，4xxx 为目标能力与交付。源码诊断带行列；工程级错误可能没有源码位置。运行时错误的堆栈已映射回 .rj 行号，不要读 export/ 下的生成文件。失败先修复源文件或按诊断处理交付冲突，再重新编译。

写之前先避开这些真实运行中出现过的写法（左边错，右边对）：
- `elif` → `else if`
- `spawn Ground`（Ground 是 material）→ 背景色用 `sky`；装饰地面先 `entity Floor { mesh box { … material Ground } collider none }` 再 `spawn Floor`。不写 collider 会按网格生成实心碰撞体
- 自己写 `fn check_win()`、`fn tick()` → fn 不会自动执行：胜负写 `when score >= 3 { end(win, "…") }`，结算界面和重开按钮自动提供，ui 里不能写 `if`
- 实体里写了 `at (0, 0)`，又 `spawn Player at (0, 0)` → 会有两个玩家，删掉 spawn
- `fn step(dt: float)` → 参数改名 `delta`，在处理器里调用 `step(dt)`；`time` 是内置秒数（结算后停止、restart 归零），直接读，不要声明或累加
- int 的 state 加 float（如 `score += dt`）→ 声明为 float，或用 `int()` / `round()`
- `Math.max` / `print` / `this` / `null` → `max` / `log` / `self` / `none`

常见诊断：未定义名字 RJD2003；类型不符 RJD2100；repeat/scatter 需要常量 RJD3013；实体动作缺少当前实体 RJD3011；子实体成环 RJD3016；原生扩展缺实现 RJD4001；生成物冲突 RJD4002；UE 资产缺失或越界 RJD4005。诊断自带 hint；仍不清楚时用 `dsl_explain(code="RJDnnnn")` 查询详细成因和修法。`dsl_check` 与 DSL 的验证、运行和导出工具返回 `outcome` 和 `next`：仅 `source-error` 表示需要修正源码或依赖；`environment-error` 先检查工具配置。不要为了解决 `output-conflict` 删除清单或直接覆盖生成物，先保留改动并处理冲突或使用新导出目录。

多引擎导出（同一份 .rj，导出过程不调用模型）：
- `cocos`：export/cocos 是 Cocos Creator 3.8+ 工程，assets/scripts/{rjcore.ts,rj.ts,main.ts} + main.scene。物理/层级/动画与 Web 共用同一份逻辑代码，构建产物可用 core/scripts/verify_dsl_cocos.mjs 做浏览器验收与 500 帧轨迹比对。3d 场景的 sprite 会报 RJD4003；材质 texture 走 assets/resources 动态加载。
- `unreal`：export/unreal 是 UE5 C++ 工程（RjValue 动态值、代码搭建场景）。基本体材质支持 texture × color、metallic、roughness、emission、emissiveColor、opacity，由随包 Tools/import_assets.py 生成材质 .uasset；模型使用 glTF 自带材质。本机有 UE 时导出先用 Build.bat 编译，再执行资产和材质导入，导入失败不交付新的 ZIP；成功 ZIP 包含实际生成的资产和报告。没有 UE 时交付原始资产、清单和脚本，如实标注 generated_unverified 与待导入状态。缺失或越界依赖报 RJD4005。限制：torus/sprite 报 RJD4003；不等径 cylinder 以 RJD4004 提示等径近似，model 以同码提示 /Game/Imported/ 加载要求，贴图材质不再降级为纯色。UI 由 AHUD 自绘，内置字体不含中文时中文显示为方块（工程可自行配置字体）。坐标按 IR（右手 Y 上米）逻辑计算，仅渲染时转 UE（Z 上厘米）。
- 各后端的生成及逻辑检查与引擎内实际验收分别记录，画面与手感（光照、旋转朝向、字体、触屏）不作逐像素承诺；Unity 后端及动画状态机尚未实现。模型动作支持见上文，导入插件和资源命名仍需按目标引擎核对。
