# 平台接口与回调

下列 `tt` 接口适用于普通抖音小游戏；Unity 项目使用已安装抖音 Unity SDK 中对应的 C# 封装。调用前结合目标宿主、基础库版本、后台开通状态与能力检测（`tt.canIUse` 或 `typeof tt.xxx === 'function'`）决定是否露出入口；任何取消、暂不可用或失败分支都必须让玩家顺畅回到当前局面。[小游戏 API 概览](https://developer.open-douyin.com/docs/resource/zh-CN/mini-game/develop/api/javascript-api/overview)

## 广告接入与防重复发奖

### 激励视频（`tt.createRewardedVideoAd`）

1. **单实例复用与防连点。** 按后台 `adUnitId` 复用同一实例，避免每次点击重复创建导致回调叠加。玩家点击明确标明奖励的按钮后，立即加请求锁并将本次请求绑定到当前局 ID 与目标奖励；展示前暂停游戏循环与背景音。[创建激励视频](https://developer.open-douyin.com/docs/resource/zh-CN/mini-game/develop/api/javascript-api/ads/tt-create-rewarded-video-ad)
2. **展示重试与失败兜底。** `ad.show()` 拒绝时可按错误类型尝试一次 `ad.load().then(() => ad.show())`；若仍失败（无填充、频控、断网），立即释放按钮锁、恢复游戏画面与音频，并给出友好提示（如「暂无可用广告，请稍后再试」）。[展示结果](https://developer.open-douyin.com/docs/resource/zh-CN/mini-game/develop/api/javascript-api/ads/rewarded-video-ad/rewarded-video-ad-show)
3. **严格按关闭回调结算。** 发奖唯一依据是 `onClose(res)`：存在 `count` 字段时取完整观看次数（单次奖励要求 `count >= 1`）；仅当宿主省略 `count` 时回退判断 `isEnded === true`。空结果、提前关闭或异常关闭均结束本次等待且不发奖。若广告位开启了平台分享兜底，同样以平台最终返回的关闭结果结算。[关闭结果与字段](https://developer.open-douyin.com/docs/resource/zh-CN/mini-game/develop/api/javascript-api/ads/rewarded-video-ad/rewarded-video-ad-on-close)
4. **幂等入账与监听清理。** 结算前校验请求仍属于当前局且未被消费，消费标记后再把奖励与领取记录写入同一笔存档更新。复用实例时保存监听函数引用，切换场景或销毁时用 `offClose` / `offError` 解除订阅。必测场景：完整观看、提前关闭、无填充、快速连点、看广告期间切后台。

### 插屏与 Banner 广告

- **插屏（`tt.createInterstitialAd`）**：仅安排在过关、结算或返回主界面等自然边界，遵守平台冷启动保护期与展示间隔，绝不在玩家操作中途弹出；加载失败静默忽略，不阻断流程。
- **Banner（`tt.createBannerAd`）**：避开底部核心操作区与异形屏安全区，进入对局或弹窗遮挡时及时 `hide()` / `destroy()`，防止误触和审核驳回。

## 录屏分享与高光传播

1. **自动录制与生命周期同步。** 通过 `tt.getGameRecorderManager()` 在对局开始调用 `start({ duration })`（通常 30–300 秒，按单局节奏定），切后台调用 `pause()`，回前台调用 `resume()`，结算或主动重开时调用 `stop()`。需要精选精彩瞬间时结合 `recordClip` 与 `clipVideo` 合成短片。
2. **最短时长与路径校验。** 在 `onStop(res)` 中记录真实 `videoPath` 与实际录制时长；抖音通常要求有效可发布录屏达到最短时长（一般 ≥ 3 秒），时长不足、录制中断或路径缺失时隐藏分享按钮或提示原因，不影响正常结算与重开。[录屏结束事件](https://developer.open-douyin.com/docs/resource/zh-CN/mini-game/develop/api/javascript-api/media/screen-recording/game-recorder-manager/game-recorder-manager-on-stop)
3. **合规拉起分享。** 玩家主动点击「分享本局」后调用 `tt.shareAppMessage({ channel: 'video', title, extra: { videoPath, videoTopics } })`，按 `success` / `fail` / `cancel` 回调更新状态并埋点。**严禁**不分享就不让继续玩或强制捆绑核心通关条件。[分享参数](https://developer.open-douyin.com/docs/resource/zh-CN/mini-game/develop/api/javascript-api/open-capacity/retweet/share-param)

## 侧边栏复访与桌面快捷方式

1. **检测再展示入口。** 调用 `tt.checkScene({ scene: 'sidebar' })`，仅在成功回调返回 `isExist === true` 时显示「侧边栏福利 / 复访」入口；不具备能力的宿主自动隐藏。[检查场景](https://developer.open-douyin.com/docs/resource/zh-CN/mini-game/develop/api/javascript-api/open-capacity/sidebar-capacity/tt-check-scene)
2. **清晰引导与跳转。** 点击入口先展示带图示或步骤说明的引导弹窗（说明如何从抖音首页侧边栏进入游戏），玩家点「去侧边栏」时调用 `tt.navigateToScene({ scene: 'sidebar' })`，将跳转成功记为导航事件，**不可**把跳转成功直接等同于已复访发奖。[跳转场景](https://developer.open-douyin.com/docs/resource/zh-CN/mini-game/develop/api/javascript-api/open-capacity/sidebar-capacity/tt-navigate-to-scene)
3. **冷热启动双路径归因。** 冷启动读取 `tt.getLaunchOptionsSync()`，热启动回前台读取当次 `tt.onShow(res)`。当且仅当命中抖音首页侧边栏卡片来源（如 `launch_from === 'homepage'` 且 `location === 'sidebar_card'`，并核对 `scene` 场景值）时开放「领取复访奖励」按钮；同一次进入只计一次，并按自然日或活动周期持久化领取标记，防止反复切前台刷奖。若仅拿到多入口共用的 `scene` 值而缺少明确细分字段，记为来源待确认，不直接发侧边栏专属奖。[启动参数](https://developer.open-douyin.com/docs/resource/zh-CN/mini-game/develop/api/javascript-api/foundation/system/lifecycle/tt-get-launch-options-sync) · [场景值表](https://developer.open-douyin.com/docs/resource/zh-CN/mini-game/develop/framework/scene-value/) · [前台事件字段](https://developer.open-douyin.com/docs/resource/zh-CN/mini-game/develop/api/javascript-api/foundation/system/lifecycle/tt-on-show)
4. **桌面快捷方式。** 按需使用 `tt.checkShortcut` / `tt.addShortcut` 检测并引导添加到桌面，同样先判断基础库支持与已添加状态，仅在自然结算后提供可选入口。

## 账号、存档、支付与内容安全

- **登录与游客首局。** 允许游客开局的轻度游戏优先用 `tt.login({ force: false })` 静默获取态或先走本地进度，避免首屏强登录弹窗造成流失；需要跨设备云存档、排行或支付时再触发强登录。将临时 `code` 发给业务服务端，由服务端调用 `code2Session` 换取 `openid` / `unionid` 并签发自有会话；AppSecret 与 `session_key` 严禁出现在客户端。[小游戏登录](https://developer.open-douyin.com/docs/resource/zh-CN/mini-game/develop/api/javascript-api/open-capacity/log-in/tt-login) · [登录凭证校验](https://developer.open-douyin.com/docs/resource/zh-CN/mini-game/develop/server/log-in/code-2-session)
- **存档版本化与合并。** 本地与云端存档携带 `schemaVersion` 与更新时间；兼容旧版本字段缺省，游客转登录或换号时按既定规则合并并可复现离线重进场景。
- **内购与内容安全。** 接入内购时按后台开通状态区分 Android / iOS 支付路径，客户端仅发起支付请求，道具发货必须以服务端核验平台订单结果为准并提供重进补单；涉及玩家自定义昵称、聊天或 UGC 内容时必须接入内容安全检测。
