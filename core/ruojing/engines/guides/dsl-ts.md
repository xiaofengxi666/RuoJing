# 若境 TypeScript 子集（第 0 阶段候选）

编写 `.rj.ts` 文件；由 TypeScript 编译器 API 解析，编译到与 `.rj` 相同的 AST、静态检查、IR 和 Web 后端。没有运行时解释器，也不会执行源码。不要同时保留包含 game 声明的 main.rj。`dsl_check`、`dsl_outline`、`engine_validate`、`engine_run` 和 `play_game` 工作方式相同。export/ 是只读编译产物，只修改源文件。

这是受限的 TS 语法，使用下列编译期声明。类代表实体种类，方法体编译为游戏处理器。全局 `let` 是可变 state；类字段是 prop。`number/boolean/string/vec2/vec3` 是类型；省略字段类型时从初值推断。`this` 指当前实体。无需 import、继承或 new。多文件共享名字。

```ts
game("收集金币", "2d");
material("Hero", {color: "#4f8cff"});
material("Gold", {color: "#ffc83d", emission: 0.3});
let score = 0;
class Player {
  mesh = box({width: 0.9, height: 0.9, material: "Hero"});
  collider = box({width: 0.9, height: 0.9});
  speed: number = 4;
  update() { move(mul(input.axis2("move"), this.speed)); }
  collide_coin(other: Coin) { score += 1; destroy(other); }
}
class Coin {
  mesh = sphere({radius: 0.35, material: "Gold"});
  collider = trigger(sphere({radius: 0.35}));
}
spawn(Player, vec2(0, 0));
spawn(Coin, vec2(2, 0));
text("得分: {score}", {at: "topLeft", size: 22, color: "#fff"});
button("重开", {at: "topRight"}, () => { restart(); });
when(score >= 1, () => { end(win, "胜利"); });
```

顶层声明：`game(name,"2d"|"3d")`、`material(name, options)`、`spawn(EntityType, position)`、`sky("#...")`、`light("sun"|"ambient"|"point", options)`、`camera("fixed"|"follow", options)`、`audio(name,path,options)`、`text`、`button`、`bar(bind,options)`、`when(condition,()=>{...})`。仅这里允许无参箭头函数作为声明体，不能把函数当值。

网格形状：box(width,height,depth)、sphere(radius)、capsule(radius,height)、cylinder(radius,height)、plane(width,height)、cone(radius,height)、torus(radius,tube)、model(path)、sprite(path,size)；参数全部写成对象属性。mesh 的 material 用材质名字字符串；collider 可套 trigger(...)；`rigidbody={mass:1,gravity:true,freezeRotation:true}`。类的 `at/rotate/scale` 字段定义变换，`tag="..."` 定义标签。

处理器：`start()`、`update()`、`collide_NAME(other: EntityType)`、`trigger_NAME(other: EntityType)`、`input_jump()`、`input_action()`、`timer(interval=2)`。不同碰撞对象用不同后缀，例如 collide_coin 和 collide_hazard。没有状态机、继承、构造器、异步、任意对象/数组、索引、模板字符串、异常、泛型或任意 JS 库。

行为语句：let、赋值、if/else、return、break/continue、`for(let i=0;i<10;i++)`。全局函数使用 `function f(x:number):number {...}`；外部函数 `declare function shake(x:number):void` 必须在 native/web/shake.js 有同名导出。只能调用白名单标准库。

枚举、实体引用、层级与动画：
- `enum Phase { idle, armed }`：成员不写值，取值 `Phase.idle`，可作全局 `let`、类字段与参数的类型。实体引用类型写 `Entity` 或类名，空值写 `null`，判断用 `=== null` / `!== null`。
- 类字段 `hand = child(Hand, {at: vec3(0.9, 0, 0), rotate: vec3(0, 0, 30), scale: 0.5});` 挂一个子实体：变换相对父实体、须为常量、均可省；随父实体移动和销毁。字段名就是引用名，方法里写 `this.hand`，可逐级 `this.turret.barrel`，不能赋值。子类型不能直接或间接包含自己。
- 类字段 `hurt = anim({loop: true, auto: true, ease: true}, key(0, {scale: 1, color: "#4f8cff"}), key(0.2, {scale: 1.3, color: "#ff4040"}));` 是关键帧动画。首个选项对象可省，只写 true/false；loop 与 pingpong 二选一，auto 出生即播放，ease 缓动。轨道 position/rotation/scale/color，时间为非负常量秒，同一时刻的轨道写进同一个 key。position/rotation 在实体当前变换上叠加增量（不会把移动中的实体拉回原点），scale 是出生缩放的倍数，color 替换显示颜色。
- 顶层 `for (let i = 0; i < 4; i++) { spawn(Coin, vec2(i * 2, 0)); }` 在编译期展开：边界须为常量，体内只能写 spawn(...) 与嵌套 for，i 可参与位置表达式。运行时生成请在方法里用 for + spawn。
- `animate("hurt")` / `stopAnim("hurt")` / `animating("hurt")` 作用于当前实体，首参加实体则作用于它，如 `animate(this.hand, "wave")`；不在类方法里时必须给实体。`attach(子, 父, 偏移?)` 让子实体跟随父实体，不给偏移时保持世界位置；`detach(实体)` 解除挂接、留在原位。实体的 `parent`、`attached` 只读，`offset`（相对父实体的位置）可写，如 `this.hand.offset.y += 0.25`。
- GLB 内嵌模型动作用 `playModel(this, "idle", true, 1)` / `stopModel(this)` / `modelPlaying(this, "idle")`；具名子实体也可作为首参。循环默认 true、速度默认 1，重复同一请求不重置；模型尚未加载时查询返回 false。剪辑必须真实存在于模型中，无需 `anim` 声明。UE 的骨骼网格及动画序列资源命名、glTF 导入条件见 DSL 指南。

标准库：vec2(x,y)、vec3(x,y,z)、mul(vector,scalar)、min/max/clamp/abs/floor/ceil/round/sqrt/sin/cos/atan2/pow、len/dist/norm、rand/randi、int/float/str、rgb/rgba、log、move(vector速度)、moveTo(vector位置)、impulse(vec3冲量)、spin(vec3角速度)、face(vector方向)、destroy(entity)、spawn(EntityType,position)、play(audioName)、restart()、end(win|lose,message)。向量缩放用 mul，不使用 TS 的 `*` 运算符。

输入：input.axis2("move") → vec2，input.pressed/down("jump"|"action"|"pause")，input.pointer()，input.tap()。键盘方向键/WASD 与左下 #rjjoy 摇杆（120px，距左/下24px）由支持库提供，jump/action 自动生成手机按钮。实体处理器的 `dt` 为帧时长，`time` 为本局秒数。全局函数需要显式传入 dt 或实体，不隐式绑定当前实体。`this.position/rotation/scale/tag/alive` 和实体 prop 可访问；3D 刚体处理器可用 grounded。rand/randi 是运行时随机数。

UI 锚点 topLeft/top/topRight/left/center/right/bottomLeft/bottom/bottomRight，文本用 `{score}` 绑定真实 state。结算自动生成 #rjovb 重开按钮。`__ruojingInspect` 返回真实 `{phase,result,states,time,entities}`，`__ruojingReady` 表示已初始化。2D 为 xy 平面、米制、角度制；3D 统一右手系 Y 向上。Web、Godot、Cocos、UE 从同一份源码生成；实际引擎验收以 verification 记录为准。Unity 后端与动画状态机尚未实现。
