import type { PluginManifest } from './types'

export const PIXELFX_PLUGIN: PluginManifest = {
  name: '像素特效工坊 · 专家方法', version: '0.3.0',
  description: '使用项目中的 pixelfx 动画资产，完成像素特效接入、参数匹配与实际试玩验收。',
  skills: [{ name: '接入像素游戏特效', description: '读取 pixelfx 精灵图帧信息，将循环或单次特效接入真实游戏事件并验收。',
    roles: ['vfx_engineer', 'web_engineer', 'godot_engineer', 'engine_engineer'], engines: [], enabled: true,
    instructions: `适用条件：用户已在“游戏特效 → 像素特效”中把效果加入项目，需要将其接入游戏。尚无对应资产时，说明所需效果并请创作者在该分类选择。

操作步骤：
1. 用 list_assets 查找 source=pixelfx、pixel_effect.format=pixelfx-spritesheet 的图片。从 pixel_effect 读取 effect_id、frame_width、frame_height、columns、frames、fps、loop、origin 及 options；不要从 PNG 总尺寸猜单帧大小。
2. 用 import_asset 导入到工程的 assets/fx/<语义名称>.png，保留工具同时写出的同名 JSON。引用工具返回的真实路径。已有文件先读取版本再更新。
3. 帧号 i 从 0 开始：sx=(i%columns)*frame_width，sy=floor(i/columns)*frame_height。末行不足 columns 的空白格不播放。elapsed 为本次触发后的秒数，i=floor(elapsed*fps)；循环时对 frames 取余，单次到 frames 后销毁实例。options.speed 已烘焙进帧序列，不要再次乘速率。
4. 以 origin 像素为锚点定位：绘制左上角=(目标位置-origin*缩放)。所有实例使用自己的开始时间，避免同时受一个全局帧号驱动。角色层级与效果相符；地面圈在角色下方，命中火花在接触点上方。
5. Web 用 drawImage(image,sx,sy,frame_width,frame_height,dx,dy,width,height)，关闭 imageSmoothingEnabled，优先整数缩放。Godot 使用 nearest 纹理过滤和 AtlasTexture 裁切逐帧矩形；不要把整张图集当一帧。

参数与选择：环境营火、符文圈、传送门适合循环；命中火花、拾取反馈和斩击适合单次触发。先限定同屏实例数，按实际帧率调整。说明文件中的 fps 固定 30，帧时长为 1/30 秒。配色、种子与镜像已烘焙到 PNG。

常见失败与修正：整张图闪现→检查 source rect；左右漂移→按 origin 对齐；结尾闪空白→只播放 frames 格；播放过快→去除二次 speed；背景发黑→保留 RGBA 和正确混合；像素模糊→nearest 与整数缩放；特效压住 HUD→调整绘制层级。

交付标准：在游戏中实际触发一次，确认位置、时长、循环或清理正确；暂停时随游戏时钟暂停，重开时清除旧实例。在深浅场景检查透明边缘和像素清晰度。保留来源说明和 MIT 署名。反馈资产路径、JSON 路径、触发条件与实际验收结果。PNG 图集导出成功不能代替游戏内验收。` }],
}
