# 游戏特效 · 像素特效

从侧栏打开「游戏特效」，选择「像素特效」。也可以从「扩展中心 → 游戏特效 · 像素特效」直接进入。分类内有 12 款本地渲染的 pixelfx 效果，可按魔法、战斗、环境、反馈筛选，或按名称搜索和收藏。

![游戏特效分类入口](screenshots/ui-game-effects.png)

## 制作与保存

1. 选择特效，在右侧播放、暂停或重新播放。调整原始／月紫／冰蓝／暖金配色、0.5–2 倍速度、水平镜像与粒子变化。
2. 用深色、浅色或透明棋盘背景检查效果。背景只影响预览，导出的图片保持 RGBA。
3. 选择项目，点击「加入项目资产」。资产库保存精灵图、单帧预览、帧信息和制作参数。「恢复已保存特效」可以重新打开该资产的参数，继续制作新版本。
4. 需要单独使用时，分别下载「精灵图 PNG」和「动画 JSON」，两者放在同一目录。「当前帧 PNG」用于静态画面。

收藏与当前参数保存在浏览器本地；项目资产保存在若境项目目录。保存新版本会新增资产，原版本仍可使用。

![游戏特效中的像素特效编辑器](screenshots/ui-pixel-effects.png)

## 交给专家接入游戏

在扩展中心添加「像素特效工坊 · 专家方法」，并在本次任务中选择「接入像素游戏特效」Skill。插件安装后可在技能中心查看和启停。

可描述：把项目中的「星环传送门」放到关卡出口，循环播放；接触后切换关卡，并实际试玩验证位置、透明边缘和触发逻辑。

专家通过 `list_assets` 读取 `source=pixelfx` 资产和 `pixel_effect` 帧信息，再用 `import_asset` 导入工程。工具同时写入 PNG 和同名 JSON；已有文件沿用工程的版本检查。项目 API 中该信息位于 `asset.meta.pixel_effect`。

## 动画格式

`format` 为 `pixelfx-spritesheet`，`version` 为 `1`，从左到右、从上到下排列帧。最后一行可能有空白格，播放范围由 `frames` 决定。

| 字段 | 含义 |
| --- | --- |
| `image` | JSON 所在目录中的 PNG 文件名；导入游戏时自动更新 |
| `frame_width` / `frame_height` | 单帧像素宽高 |
| `columns` / `frames` | 每行列数／有效帧总数 |
| `fps` / `loop` | 固定 30 FPS／是否循环 |
| `origin` | 相对于单帧左上角的锚点 `[x, y]` |
| `effect_id` / `options` | 特效来源及配色、速度、镜像、种子，用于恢复编辑 |

帧 `i` 的裁切起点为 `(i % columns * frame_width, floor(i / columns) * frame_height)`。速度已经烘焙到图集中，按 `fps` 播放即可。绘制左上角应减去 `origin * 缩放`，采用 nearest 过滤以保留像素边缘。单次效果播完后移除实例，循环效果对帧数取余。

## 来源与使用范围

特效来自 [pixelfx](https://github.com/patch-gg/pixelfx) 0.3.0，按 MIT 许可使用；保留 [LICENSE](../web/src/vendor/pixelfx/LICENSE) 与 [NOTICE](../web/src/vendor/pixelfx/NOTICE.md)。选用效果与依赖保存在 `web/src/vendor/pixelfx`。

本次提供本地制作、资产保存与专家接入方法。游戏中的触发位置、时长、层级和性能由具体项目验证；本地导出成功不代表已完成游戏内验收。界面与 API 均不需要图像生成服务，自动接入游戏仍使用项目所配置的专家模型。
