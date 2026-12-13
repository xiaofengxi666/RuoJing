# 微信适配与发布

## 找到可复现的构建入口

- **Cocos Creator**。读取项目的编辑器版本，使用对应版本文档的“微信小游戏”构建目标。保留项目中的构建选项。把引擎生成的微信产物目录导入微信开发者工具，修复落在源工程或自定义构建模板（`build-templates/wechatgame`），再重新构建复验。[Cocos Creator 3.8 发布到微信小游戏](https://docs.cocos.com/creator/3.8/manual/zh/editor/publish/publish-wechatgame.html)
- **Unity 与团结引擎**。从 `ProjectSettings/ProjectVersion.txt` 确认编辑器版本。Unity 项目核对微信小游戏转换 SDK 支持的 Unity 和 WebGL 版本；团结引擎项目按其微信小游戏平台的构建流程操作。先用小场景跑通构建、开发者工具导入与真机启动，再安排现有资源的加载与分包。[微信小游戏转换 SDK](https://docs.unity.cn/cn/tuanjiemanual/Manual/WechatSDK.html) · [团结引擎部署微信小游戏](https://docs.unity.cn/cn/tuanjiemanual/Manual/UploadWeixinMiniGame.html)
- **已有网页游戏或其他小游戏迁移**。梳理对 DOM、浏览器全局、存储、输入、音频、网络与资源加载的依赖（或 `tt.*` / `ks.*` 平台接口）。让核心规则与微信平台桥接分别维护，保留能复用的游戏逻辑。先以最小入口验证首局可运行、可操作、可重来，再接入广告与社交。
- **原生小游戏或已适配项目**。沿用现有构建与配置。核对产物入口 `game.js`、运行配置 `game.json` 和开发者工具实际读取的目录。按需要把存档、广告、音频、生命周期和资源加载接入平台能力。

## H5 / 其他平台迁微信核心对照

| 能力域 | 常见源写法（H5 / 抖音 / 快手） | 微信小游戏适配要点 |
| --- | --- | --- |
| 全局对象与画布 | `window` / `document.createElement('canvas')` / `tt.createCanvas` | 无 DOM 与 CSS；首次 `wx.createCanvas()` 为唯一上屏主画布，后续调用创建离屏画布；优先用 `wx.getWindowInfo()`（旧库回退 `wx.getSystemInfoSync()`）统一换算逻辑坐标与 `pixelRatio`。 |
| 安全区与胶囊避让 | 仅按视口宽高排版 | 读取 `safeArea` 与 `wx.getMenuButtonBoundingClientRect()`，顶部 HUD 和按钮避开刘海与右上角微信胶囊，底部留出指示条安全距离。 |
| 触摸与输入 | `pointerdown` / `tt.onTouchStart` | 使用 `wx.onTouchStart` / `onTouchMove` / `onTouchEnd` / `onTouchCancel`；在 `onHide` 和 `onTouchCancel` 释放按住状态，防止摇杆或按键卡死。 |
| 音频管理 | `Audio` / `WebAudio` / `tt.createInnerAudioContext` | 使用 `wx.createInnerAudioContext()`；短音效池化复用并及时 `destroy()`；监听 `wx.onHide` / `wx.onShow` 及 `wx.onAudioInterruptionBegin` / `End` 统一暂停与恢复。 |
| 本地存储与缓存 | `localStorage` / `tt.setStorageSync` | 使用 `wx.getStorageSync` / `wx.setStorageSync` 并加 `try/catch` 兜底；远程缓存文件用 `wx.getFileSystemManager()` 管理并控制总容量。 |
| 网络与脚本限制 | `fetch` / `XMLHttpRequest` / `eval` | 使用 `wx.request` / `wx.downloadFile` / `wx.connectSocket`，全部走公众平台已配置的 HTTPS/WSS 合法域名；禁止 `eval`、`new Function` 与远程下发可执行 JS。 |
| 生命周期与主循环 | `visibilitychange` / `requestAnimationFrame` | `wx.onHide` 暂停循环、音频与输入；`wx.onShow` 重置帧时间戳并对 `dt` 做上限钳制（如 `Math.min(dt, 0.05)`），防止切后台或看广告后时间跳变。 |

## 主包瘦身、分包与资源加载

- 首局必要代码与最小资源随主包就绪，避免首屏等待远端下载过久；后续关卡、大型图集与长音频拆入 `game.json` 的 `subpackages`（或独立分包）及远程 CDN。具体主包与总包上限以当期微信公众平台与引擎方案为准。
- 进入分包场景前调用 `wx.loadSubpackage`，确认成功后再切场景，弱网失败提供重试入口；所有资源路径严格区分大小写（Windows 模拟器不敏感，真机与打包环境会 404）。[微信小游戏开发文档](https://developers.weixin.qq.com/minigame/dev/guide/)

## 在若境验证微信交付

1. 先看若境当前项目的引擎和 `project.config.json`。微信项目的默认脚手架是小程序。新建原生小游戏可读取本 Skill 的三个示例文件放入空工程，使用实际账号的小游戏 AppID 编译预览。已有工程保留原配置，核对 `compileType: "game"` 和小游戏目录内的 `game.js`、`game.json`。若境优先读取 `gameRoot`，缺省时读取 `miniprogramRoot` 或工程根目录。
2. Cocos Creator 用源工程的“微信小游戏”目标构建。Unity 用与编辑器版本匹配的微信转换 SDK 构建或转换。H5 先完成小游戏入口和平台桥接。找到产物中含 `project.config.json` 的目录，将它导入微信开发者工具。要在若境做验收，可把该目录独立复制到源项目目录以外，在若境选择微信引擎并“打开已有工程”。后续改动回到源工程重新构建，刷新验收工程中的产物。
3. 在微信工程中运行 `engine_validate` 检查入口、JSON 与 JS 语法。`engine_detect` 检查若境后端主机上的工具配置。预览编译需要 Node.js、已登录并开启服务端口的微信开发者工具和可用 AppID。使用 `engine_export(target="preview")` 取得本版本的预览二维码。只需交付源码时可用 `engine_export(target="source")` 打包。
4. 需要真机验收时，由创作者在若境的工程面板扫码，在手机上执行约定的首局、结算与重来，按需求补测广告等路径。填写机型、实测步骤及结果，选择通过或失败。QA 调用 `engine_run` 读取该源码版本对应的记录，再按固定清单报告。收到 `DEVICE_REVIEW_REQUIRED` 时把预览交给创作者，记录提交后再执行运行检查。提交新预览或更改源码后重新核对版本；保留实际失败步骤以便修复。页面自动化仅用于 `compileType=miniprogram`。

## 真机高频问题排查

| 现象 | 验证动作与定位依据 |
| --- | --- |
| 黑屏、白屏或首局加载慢 | 分别记录启动、首帧、首次可操作三个时点，追踪阻塞脚本、大纹理、音频或网络请求；核对主包首局资源与 `wx.loadSubpackage` 顺序。 |
| 点击偏移或按钮被胶囊遮挡 | 在真机点按中心与四角，核对绘制与命中共用逻辑坐标系；核对 `pixelRatio`、`safeArea` 与 `getMenuButtonBoundingClientRect()`。 |
| 切后台或看广告后时间跳变、音轨叠加、多发奖 | 离开前记录分数、计时与奖励数，切后台回前台及关闭广告返回后，确认仅有一条主循环与一份背景音，且发奖只消费一次请求标记。 |
| 模拟器正常，真机请求或资源失败 | 核对请求域名、HTTPS/WSS 协议、资源路径大小写及公众平台 `request` / `socket` / `uploadFile` / `downloadFile` 合法域名配置。 |
| 连续玩几局后卡顿或闪退（尤其 iOS） | 排查未释放的离屏 Canvas、大纹理、重复创建的音频/广告实例与频繁子域重绘；监听 `wx.onMemoryWarning` 主动清理非当前关卡缓存。 |

## 提审高频驳回点与发布准备

1. **资质、类目与信息一致**：在微信公众平台核对主体、AppID、游戏类目、适用资质（软著/版号/备案）、适龄提示与隐私保护指引；名称、图标、简介、截图/录屏与待提审构建一致，无未实装玩法或虚假诱导文案。
2. **广告与社交合规**：激励视频明确标注奖励、主动触发、未看完不发奖；无诱导分享或强制分享；插屏与 Banner 不遮挡核心操作。详细接口规范见 [平台接口与社交](platform-apis.md)。
3. **运行与异常处理**：冷启动可进入首局、切后台立即静音暂停、断网或接口失败有降级提示不白屏、无阻断性未捕获异常或关键资源 404。
4. **提交交付记录**：记录引擎及插件版本、产物目录、开发者工具与基础库版本、实测过的 iOS/Android 机型及失败步骤，以及审核人员需要的操作说明。

交付当前可用的构建材料与验收记录。版本上传、提审与正式发布由创作者在微信开发者工具及微信公众平台完成，不要在若境调用上传或发布 CLI 命令。提交前核对账号、AppID 与版本；服务端密钥只放在受控服务端配置中。账号能力与平台要求以项目对应后台和当期官方文档为准。[微信公众平台](https://mp.weixin.qq.com/) · [微信小游戏开发文档](https://developers.weixin.qq.com/minigame/dev/guide/)
