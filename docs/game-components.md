# 游戏组件

在 **资产 → 游戏组件** 选一个系列，点击封面即可试用，无需先建项目。选定 Web 项目后，点「安装到项目」会写入组件文件，并在画布上放入组件节点。若画布有未保存的编辑，可在画布的「库」面板手动添加。接入现有游戏逻辑时，可点「让 Agent 接入」，也可按下面的示例绑定回调。

## 让 Agent 从需求匹配模板和组件

在首页「制作」选择 HTML5、2D、单智能体和「准备交付」。输入需求后，点模板旁的「试玩」或直接点推荐的组件名称。试用弹窗可以切换组件和窄屏布局。匹配和试用都只读取本地资源，不建项目，也不调用生成模型。

点「不用组件」可以保留模板，点「恢复组件匹配」可以撤回。也可以在需求中写「不用模板，只用组件」，或指明「不要技能栏组件」。选择「从零制作」会同时退出自动模板和组件复用。

| 输入示例 | 实际复用方式 |
| --- | --- |
| 制作一个二次元风格的塔防游戏 | 以《潮痕防线》的副本开工。暂停后可进入队员档案、转动朝向、选用队员并返回战场部署。费用、冷却和人数上限沿用本局规则 |
| 做一款星鲸冒险游戏，包含角色档案、技能栏和祝福三选一 | 安装《灯港》的三个组件和组合模块。制作 Agent 绑定游戏规则，玩家可以选人、确认祝福和释放技能 |
| 用《风渠守护》做二次元塔防 | 保留指定的玩法模板。明确要求建塔、风机或水渠时也优先保留这类玩法 |

下图来自手机尺寸的浏览器试玩。第一组在《潮痕防线》的副本里选用砾岸，旋转朝向并完成部署。费用由 34 变为 19。

![战场、队员档案和付费部署后的战场](screenshots/tideline/project-journey.webp)

第二组用示例规则连接《灯港》的三个组件。选绯铃、确认「弦月回廊」后释放「跃潮」，技能栏保留角色头像，能量由 100 变为 45。

![绯铃的档案、祝福选中态、技能冷却和剩余能量](screenshots/harbor/project-journey.webp)

### 接入与复验

自动安装适用于默认原生单 Agent 的新 Web 2D 游戏首轮交付。已有工程、已装组件的项目、附件或画布任务、独立验证、逐次询问权限、整次暂存、GameMind 和自由创作保留原流程。系统按具体功能和组件名匹配，每次最多装入三件。单独提到海港、角色或配色不会触发整套安装。用户排除的组件、已在模板内实现的战场和波次预告会跳过。

组件、样式链接和模块入口按同一版工程写入。开工前有其他人修改工程时跳过安装。任务内的 `game_production.component_plan` 记录选择理由、实际版本、安装状态与组合入口。制作 Agent 可从 `src/ruojing-ui.js` 具名导入所选组件，样式已链接到 `index.html`。

同时选中《灯港》的角色档案、祝福三选一和技能栏时，可从 `src/harbor-journey.js` 导入 `mountHarborJourney(root, { profile, draft, battleOptions })`。给容器明确宽高，`profile` 传入角色数据，`draft` 传入本局祝福。读档时提供 `draft.chosenId`，选人后直接进入战斗，不会再次触发 `onChoose`。

玩家选定角色和祝福后，`battleOptions(hero, relicId)` 返回战斗状态、技能表与 `onCast` 等回调。宿主负责应用实际效果、扣除能量和处理胜负，调用 `update(patch)` 同步当前画面。用 `state()` 读取当前阶段、角色与祝福，切场景时用 `destroy()` 卸载。

试玩记录中，截图下方列出当时可见的组件。工具回执的 `component_frames` 按组件 ID 列出对应截图，空数组表示该路线未拍到。确认交互生效还要核对操作前后的游戏状态。

## 潮痕防线

想改造整款游戏，请在「模板」搜索[《潮痕防线》](game-templates.md)，点击「做同款」。想在自己的项目里加一场塔防或单独使用角色界面，可选「潮痕防线」系列中的任一组件。每套都能独立安装，无需外部资源。

![潮痕防线在组件库中的三个入口](screenshots/tideline/components.webp)

| 组件 | 可以先试的操作 | 主要接口 |
| --- | --- | --- |
| 布防战场 `tideline-battle` | 选砾岸，点金色菱形，选朝向。点铜轮开闸，首次触发前可换闸。点「战术演习」可观看本关打法并随时接管 | `select(id, dir)`、`openGate(x, y)`、`onGate`、`onTide`、`start()`、`rehearse()`、`restart()`、`state()`、`onDeploy`、`onRecall`、`onCast`、`onWave`、`onFinish` |
| 队员档案 `tideline-crew` | 选夜珀，点「朝左」转动范围图。改低 `budget` 或调整 `available` 可限制选用 | `onInspect(id)`、`onFace(id, dir)`、`onChoose(id, dir)`、`current()` |
| 波次预告 `tideline-intel` | 在深蓝信标第四波切换渊冠和浮翼，比较入口、时间与路线 | `onStage(stage)`、`onWave(stage, wave)`、`onInspect(stage, wave, kind)`、`current()` |

布防战场保留三关十一波、六名队员、费用、技能与结算。调整 `speed` 或 `hints` 保留进度。改变关卡、费用增减 `supply`、耐久 `durability`、队员伤害 `power` 或海兽生命 `pressure` 会重新布防。默认演习按原版数值编排，遇到无法执行的指令时停止自动指挥。演习和中途接管的结算都带有 `training = true`，由宿主决定是否保存成绩。完整游戏的音效、操作手册与星级存档保留在模板里。

每波可开启一处回潮闸。未选人时点铜轮或调用 `battle.openGate(x, y)`，坐标使用横屏地图的零基格号，例如晴湾长桥的 `(3, 4)`。成功返回 `true`，首次回推后锁定本波。开闸触发 `onGate(x, y)`，回推触发 `onTide(x, y, swept)`，其中 `swept` 是本局累计推回的海兽数。`state()` 提供 `gate`、`gateLocked` 和 `swept`。进入下一波时闸门关闭，等待重新选择。

### 让三个组件联动

把三个组件放到同一画布页面，将槽位名称分别设为 `battle`、`crew`、`intel`，导出页面。用以下代码替换页面入口原来的 `mountPage` 调用。切换关卡后，预告显示该关第一波。开战后，预告跟随实际波次。从队员档案选用队员后，还需在战场点格子并确认朝向，费用在部署成功时扣除。

```js
import { mountPage } from "./page.js"

const page = mountPage(document.getElementById("app"), {
  battle: {
    onStage(stage) { page.slots.intel.update({ stage, wave: 1 }) },
    onWave(stage, wave) { page.slots.intel.update({ stage, wave }) },
    onBudget(budget) { page.slots.crew.update({ budget }) },
  },
  crew: {
    onChoose(id, dir) { return page.slots.battle.select(id, dir) },
  },
  intel: { stage: 1, wave: 1 },
})
page.slots.crew.update({ budget: page.slots.battle.state().dp })
window.addEventListener("pagehide", () => page.destroy(), { once: true })
```

选项和回调中的关卡、波次从 1 开始。队员编号从 0 开始，方向 0、1、2、3 依次为原地图的右、下、左、上。竖屏会自动旋转地图和箭头。战场的 `state()` 返回一份规则快照，沿用模板 `src/rules.js` 的零基关卡和波次下标。档案的 `budget` 由宿主提供，战场仍会独立检查实际费用、地形和冷却。

## 灯港

打开 **资产 → 游戏组件 → 灯港**，点封面即可试用 12 套 Web 组件。无需先创建项目。选「窄屏」会切换到 320 × 568 并保留进度，点「重置试用」可恢复示例数据。标题栏的左右箭头可在筛选结果中切换组件，每次切换都会重新开始试用。

试用窗口下方显示最近一次回调和参数。试着释放「跃潮」、领取签到奖励，或在背包里使用露水草。试用会播放配套特效，演示中的能量和库存只在本次试用中生效。安装到游戏后可自行选择事件和特效的对应关系。

![灯港的十二种游戏界面](screenshots/harbor/components.webp)

## 先试这几种操作

- 打开[星航图鉴](screenshots/harbor/relic-gallery.webp)，点「星轨仪」查看触发条件，再点「加入收藏」。返回后可在「已收藏」里找到它。第二页有一件未解锁的奇物，点剪影可看获取条件。
- 打开[存档管理](screenshots/harbor/save-slots.webp)，选「星鲸归途」，展开携带奇物或修改名称。高亮表示正在浏览的槽位，「使用中」表示当前进度。只有点「切换存档」再确认才会请求加载。
- 打开[祝福三选一](screenshots/harbor/relic-draft-selected.webp)，用「简略描述」比较效果。确认前可改选，确认后锁定本轮。游戏开始新一轮时调用 `update({ round, choices })`，其中 `round` 需与上一轮不同。
- 在[晨光签到](screenshots/harbor/daily-signin.webp)中领取第三天的远航手记，再切到[绯夜版](screenshots/harbor/daily-poster.webp)。两个版式共享领取记录。游戏通过 `days` 传入已登录天数，`remaining` 是展示文字，活动到期需同时设置 `ended: true`。
- 在[角色档案](screenshots/harbor/hero-profile.webp)里依次选择澄星、绯铃和溯海，点技能图标查看说明。选绯铃并升级，示例会消耗 3 本手记，等级从 26 升至 27。到达等级上限或材料不足时无法继续升级。

## 把特效装进项目

1. 在「资产 → 游戏特效 → 自制特效 → 灯港」选「双鲤游印」，选好目标项目，点「加入项目资产」。
2. 回到「资产 → 游戏组件」，选择同一个 Web 项目。找到「透明特效播放器」，展开「关联项目特效」，勾选刚刚保存的图集，点「安装到项目」。
3. 打开画布。新建的播放器节点会带入首个关联图集的图片、帧信息、原点和播放方式。若有未保存的画布修改，可在画布的「库」面板手动插入节点。
4. 在节点的「特效精灵图」中换图，帧信息会随之更新。修改项目关联不会覆盖已有节点。将节点连到页面后，可在页面拼装编辑器里摆放。
5. 持续播放时保留「自动播放」。需要在事件发生时触发，可关闭「显示播放控件」和「自动播放」，再在游戏回调中调用 `replay()`。需要让循环图集播放一次就停时，勾选「循环图集只播放一轮」。

关联操作会把资产 ID 写入组件清单。透明特效播放器负责绘制图集，其他组件的事件需在游戏中绑定。已安装的卡片可使用「让 Agent 接入」，也可参考下方代码。

## 组件接口

| 组件与目录 ID | 关键参数 | 回调与实例方法 |
| --- | --- | --- |
| 星航图鉴 `relic-gallery` | `items`、`favoriteIds` | `onInspect(id)`、`onFavorite(id, value)`、`favorites()` |
| 航行存档管理 `save-slots` | `slots`、`activeId` | `onLoad(id, previousId)`、`onRename(id, name)`、`current()`、`slots()` |
| 祝福与遗物三选一 `relic-draft` | `choices`、`round`、`chosenId`、`compact`、`party` | `onChoose(id, round)`、`choice()` |
| 七日签到与活动奖励 `daily-signin` | `rewards`、`days`、`claimedIds`、`ended`、`poster` | `onClaim(id, day)`、`claimed()` |
| 角色档案与养成 `hero-profile` | `heroes`、`activeId`、`books` | `onSelect(id)`、`onLevelUp(id, nextLevel, cost)`、`state()` |
| 战斗状态与技能栏 `battle-hud` | `health`、`shield`、`energy`、`skills`、`paused`、`transparent` | `onCast(id, cost)`、`onReady(id)`、`cast(id)`、`resetCooldowns()` |
| 分岔航线地图 `voyage-map` | `ports`、`currentId` | `onTravel(toId, fromId)`、`onArrive(id)`、`current()` |
| 委托与任务追踪 `quest-board` | `quests`、`trackedId`、`claimedIds` | `onClaim(id)`、`onTrack(id)`、`claimed()` |
| 分支剧情对话框 `scene-dialogue` | `lines`、`startId`、`speed` | `onChoice(choiceId, lineId)`、`onLine(id)`、`onEnd(id)`、`show(id)`、`finishTyping()` |
| 随身背包与道具栏 `travel-pack` | `items` 中的 `usable` 和 `count` | `onSelect(id)`、`onUse(id)`、`update({ items })` |
| 暂停与声画设置 `pause-settings` | `music`、`sound`、`reducedMotion`、`allowRestart` | `onChange(settings)`、`onResume()`、`onRestart()`、`settings()` |
| 透明特效播放器 `effect-player` | `image`、`sheet`、`anchorX`、`anchorY`、`autoplay`、`controls`、`once` | `play()`、`pause()`、`seek(frame)`、`replay()`、`onFinish()` |

### 安装与换图

组件安装在游戏工程下的 `ruojing-components/<组件 ID>/<版本号>/`。战斗状态与技能栏从 `1.1.1` 起支持 `heroId` 同步头像，其他潮痕防线和灯港组件当前使用 `1.1.0`。每套都包含独立的 ES 模块、样式和组件清单。移除项目清单中的记录会保留工程文件。卡片的「功能、接口与文件」可查看详细说明，导出的 JSON 可导入另一项目。只有内置且可预览的版本支持直接试用。

手工接入时，先按清单的 **`preview.stylesheets` 顺序加载全部样式表**，再从 `preview.entry` 引入 `preview.mount` 指定的函数。插画放在 `-art-1.css`、`-art-2.css` 等文件里，缺少这些样式会丢失立绘和背景。为挂载容器设置明确的宽高，推荐尺寸见 `preview.width` 和 `preview.height`。画布生成的页面会自动加载样式。

- 物品、技能和奖励可传 `icon`。内置图标有 `gem`、`key`、`leaf`、`moon`、`bell`、`potion`、`compass`、`ticket`、`spark`、`book`、`pearl`、`anchor`、`shield`、`lantern`、`bolt`、`wave`。
- 在对应条目中加入 `image` 即可替换插画，例如 `{ id: 'moss', name: '苔玉', icon: 'leaf', image: './art/moss.webp' }`。列表中每项的 `id` 应为稳定且唯一的非空字符串。
- 签到和剧情的 `portrait` 可替换主立绘。角色列表为每人设置 `avatar` 和 `portrait`，对白段落也可单独传 `portrait`。航线地图和对话框支持 `background`。手工挂载时图片路径相对于游戏页面。

## 在技能释放时播放鸣钟

安装「战斗状态与技能栏」和「透明特效播放器」。把「鸣钟震波」下载的 PNG 与动画 JSON 放入工程的 `effects/`，确保 JSON 的 `image` 字段与图片文件名一致。将以下代码保存为工程根目录的 HTML 文件，用项目预览服务打开。点「鸣钟」会消耗 30 点能量，冷却 3 秒后可再次释放。

```html
<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>鸣钟震波</title>
<link rel="stylesheet" href="./ruojing-components/battle-hud/1.1.1/battle-hud.css">
<link rel="stylesheet" href="./ruojing-components/battle-hud/1.1.1/battle-hud-art-1.css">
<link rel="stylesheet" href="./ruojing-components/effect-player/1.1.0/effect-player.css">
<link rel="stylesheet" href="./ruojing-components/effect-player/1.1.0/effect-player-art-1.css">
<div style="position:relative;max-width:624px;height:340px;background:#101e32">
  <div id="hud" style="height:100%"></div>
  <div id="stage" style="position:absolute;inset:0;pointer-events:none"></div>
</div>
<script type="module">
  import { mountBattleHud } from './ruojing-components/battle-hud/1.1.1/battle-hud.js'
  import { mountEffectPlayer } from './ruojing-components/effect-player/1.1.0/effect-player.js'

  const sheet = await fetch('./effects/鸣钟震波.json').then(response => response.json())
  const effect = mountEffectPlayer(document.getElementById('stage'), {
    image: './effects/' + sheet.image, sheet, anchorY: 67, scale: 0.82,
    controls: false, autoplay: false, once: true,
  })
  let energy = 100
  const hud = mountBattleHud(document.getElementById('hud'), {
    energy, skills: [{ id: 'bell', name: '鸣钟', icon: 'bell', cost: 30, cooldown: 3 }],
    onCast(id, cost) {
      if (id !== 'bell' || energy < cost) return false
      energy -= cost
      hud.update({ energy })
      effect.replay()
    },
  })
  window.addEventListener('pagehide', () => {
    hud.destroy()
    effect.destroy()
  }, { once: true })
</script>
</html>
```

把技能栏叠在已有战斗场景上时，传入 `transparent: true` 并让挂载容器空白区域的指针事件穿透到场景。技能按钮仍可操作。帧号从 0 开始，播放器会把 JSON 中的 `origin` 对齐容器内的 `anchorX`、`anchorY` 百分比位置。

## 数据与生命周期

- 组件保留当前实例的交互状态。游戏负责校验登录天数、发放奖励、扣除库存、读写存档并应用音量设置。重新打开页面时，把已保存的数据传回参数。
- 暂停菜单的「减少动态效果」通过 `onChange` 通知游戏。系统开启减少动效时，对话框直接显示全文，播放器暂停自动播放，透明叠加的动画会消失。仍可手动播放或调用 `replay()`。
- `onCast`、`onClaim`、`onTravel`、`onChoose`、`onFavorite`、`onRename`、`onLoad`、`onLevelUp` 可同步返回 `false` 拒绝操作。需要异步校验时，先同步返回 `false`，收到结果后再用 `update(patch)` 传回已确认的数据。背包的 `onUse` 只请求使用，实际扣除后调用 `update({ items })`。
- 数值、文字和开关可绑定同类型的画布属性。生成页面后，用 `mountPage(root, overrides, runtime)` 接收属性更新。只修改标题等无关字段会保留领取记录、当前航点和本轮选择。场景卸载时调用 `destroy()` 释放定时器和监听。

更多用法见[灯港特效及命中时刻](pixel-effects.md#灯港系列)和[画布运行时](canvas-creation.md)。
