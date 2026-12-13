export const GAME_RELEASE_PLATFORMS = [
  { id: 'steam', name: 'Steam', detail: 'Steamworks 与 SteamPipe 构建发布准备' },
  { id: 'taptap', name: 'TapTap', detail: '官方 taptap-cli 发布流程' },
  { id: 'wechat-mini-game', name: '微信小游戏', detail: '预览编译由微信开发者工具支持' },
  { id: 'douyin-mini-game', name: '抖音小游戏', detail: '检查引擎导出与官方工具兼容性' },
  { id: 'kuaishou-mini-game', name: '快手小游戏', detail: '检查引擎导出与官方工具兼容性' },
] as const

export type GameReleasePlatform = typeof GAME_RELEASE_PLATFORMS[number]['id']

const RELEASE_PROMPTS: Record<GameReleasePlatform, string> = {
  steam: '请使用 Steam 发布 Skill，协助准备将当前游戏发布到 Steam。先核对当前引擎的原生构建目标、可运行构建产物、Steamworks AppID、商店页状态、启动项、depots/packages 与 Steamworks SDK ContentBuilder。使用官方 Steamworks 文档和本机 SDK 核实 SteamPipe 配置，不猜 app_build VDF 或 steamcmd 参数；缺少受支持的构建路径时说明移植要求。不得索取或读取密码、Steam Guard 信息或 config.vdf 登录令牌，不提交凭据。配置修改、上传构建、切换 beta/default 分支、提交商店页或构建审核、正式 Release App 都是独立远端操作，每一步先说明准确目标、操作及影响，并等待我逐步确认。上传获得 BuildID 不代表构建已上线；只根据 Steamworks 实际状态报告。',
  taptap: '请使用 TapTap 发布 Skill，协助将当前游戏发布到 TapTap。先识别本项目引擎、官方 CLI 与当前构建和登录状态，判断适合的发布渠道，检查商店资料、包信息、截图及送审材料，并列出缺项向我提问。创建或修改远端商店资料、上传构建、绑定 Spark 版本、提交预检或送审前，先给出准确命令、目标和影响并等待我对该步骤明确确认。只使用官方 taptap-cli，不索取密码、令牌或 Cookie；如果 CLI、登录状态或本次任务权限不足，停在准备检查并说明我需要完成的步骤。',
  'wechat-mini-game': '请使用小游戏发布 Skill（若已启用可配合 craft-wechat-mini-game），协助准备将当前游戏发布到微信小游戏。先检查引擎、compileType=game、实际 AppID、微信开发者工具与当前构建状态。需要转换的项目先说明如何生成并打开微信工程。在微信工程中检查源码并编译预览，需真机验收时请我扫码填写实测结果，再读取本版本记录。正式上传与送审请整理材料清单和我可在微信开发者工具中完成的步骤。不要调用上传或发布 CLI 命令、编造 AppID 或索取账号密码、令牌、Cookie。',
  'douyin-mini-game': '请使用小游戏发布 Skill（若已启用可配合 craft-douyin-mini-game），协助准备将当前游戏发布到抖音小游戏。先核对当前引擎是否有官方抖音小游戏导出目标、工程格式与抖音开放平台要求，检查官方工具是否已配置，并列出缺项向我提问。若当前工程没有受支持的导出路径，说明兼容性或移植要求，不要生成伪造的平台包或猜测 CLI 命令。上传、修改商店资料或送审前，先列出准确官方步骤、目标和影响并等待我逐步确认。不要索取密码、令牌或 Cookie。',
  'kuaishou-mini-game': '请使用小游戏发布 Skill（若已启用可配合 craft-kuaishou-mini-game），协助准备将当前游戏发布到快手小游戏。先核对当前引擎是否有官方快手小游戏导出目标、工程格式与快手开放平台要求，检查官方工具是否已配置，并列出缺项向我提问。若当前工程没有受支持的导出路径，说明兼容性或移植要求，不要生成伪造的平台包或猜测 CLI 命令。上传、修改商店资料或送审前，先列出准确官方步骤、目标和影响并等待我逐步确认。不要索取密码、令牌或 Cookie。',
}

export const releasePlatformPrompt = (platform: GameReleasePlatform) => RELEASE_PROMPTS[platform]
