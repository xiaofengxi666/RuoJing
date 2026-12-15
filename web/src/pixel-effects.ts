import {
  portal, rune, heal, campfire, frost, slash, hit, collect, lightning, feather, blackhole, fireflies,
  createFrame, clearFrame, createFx, composite, type EffectModule,
} from './vendor/pixelfx/library.js'
import * as starShield from './effects/star-shield.js'
import { heartMend, tideStep, windChime } from './effects/harbor-pixels.js'
import { create2DFx, type Effect2DModule } from './effects-2d.ts'
import starBloom from './effects/star-bloom.ts'
import moonCrystal from './effects/moon-crystal.ts'
import shieldHit from './effects/shield-hit.ts'
import levelUp from './effects/level-up.ts'
import meteorStrike from './effects/meteor-strike.ts'
import spiritAura from './effects/spirit-aura.ts'
import sakuraFall from './effects/sakura-fall.ts'
import poisonBubbles from './effects/poison-bubbles.ts'
import bladeCombo from './effects/blade-combo.ts'
import constellationSeal from './effects/constellation-seal.ts'
import misprintImpact from './effects/misprint-impact.ts'
import leafCurrent from './effects/leaf-current.ts'
import chainLightning from './effects/chain-lightning.ts'
import healingSpring from './effects/healing-spring.ts'
import koiCircle from './effects/koi-circle.ts'
import rainPool from './effects/rain-pool.ts'
import festivalSky from './effects/festival-sky.ts'
import prismDash from './effects/prism-dash.ts'
import tideWarning from './effects/tide-warning.ts'
import { PITCH, canRender3D, create3DFx, type Effect3DModule } from './effects-3d.ts'
import astralOrb from './effects/3d/astral-orb.ts'
import galeTornado from './effects/3d/gale-tornado.ts'
import frostSpikes from './effects/3d/frost-spikes.ts'
import blastBurst from './effects/3d/blast-burst.ts'
import spiritCrystal from './effects/3d/spirit-crystal.ts'
import coinFountain from './effects/3d/coin-fountain.ts'
import skyMeteor from './effects/3d/sky-meteor.ts'
import energyBolt from './effects/3d/energy-bolt.ts'
import thunderSlash from './effects/3d/thunder-slash.ts'
import ultimateCombo from './effects/3d/ultimate-combo.ts'
import siderealTransit from './effects/3d/sidereal-transit.ts'
import bassQuake from './effects/3d/bass-quake.ts'
import tideLotus from './effects/3d/tide-lotus.ts'
import arrowRain from './effects/3d/arrow-rain.ts'
import magmaVortex from './effects/3d/magma-vortex.ts'
import phoenixRupture from './effects/3d/phoenix-rupture.ts'
import harborLights from './effects/3d/harbor-lights.ts'
import tideGate from './effects/3d/tide-gate.ts'
import echoBell from './effects/3d/echo-bell.ts'
import starWhale from './effects/3d/star-whale.ts'
import { isSmallMagicPreset, SMALL_MAGIC_SOURCE, SPELL_EFFECTS } from './effects/3d/small-magic/index.ts'
import type { EffectComposition } from './effect-composition.ts'

// own 标记若境自制的特效（src/effects/），其余像素特效来自 pixelfx 上游。
// kind 缺省为像素特效，由 pixelfx 运行时逐像素合成；'2d' 为 Canvas 2D 平滑绘制的特效（src/effects-2d.ts）；
// '3d' 为 three.js 渲染的立体特效（src/effects-3d.ts），按固定俯角的透视相机烘焙成同样的精灵图。
type EffectInfo = { id: string; name: string; category: string; description: string; own?: true; series?: string; previewTime?: number; composition?: EffectComposition }
export type PixelEffect = EffectInfo & { kind?: 'pixel'; module: EffectModule }
export type Smooth2DEffect = EffectInfo & { kind: '2d'; module: Effect2DModule }
export type Stage3DEffect = EffectInfo & { kind: '3d'; module: Effect3DModule }
export type GameEffect = PixelEffect | Smooth2DEffect | Stage3DEffect
export const EFFECTS: PixelEffect[] = [
  { id: 'arcane/portal', name: '星环传送门', category: '魔法', module: portal, description: '旋转的光环与粒子向中心聚拢，为场景出口或传送点增加清晰的视觉提示。' },
  { id: 'arcane/rune-circle', name: '秘法符文阵', category: '魔法', module: rune, description: '沿地面缓慢旋转的符文，适合传送、召唤或持续生效的区域。' },
  { id: 'ice/frost-nova', name: '冰霜新星', category: '战斗', module: frost, description: '蓄力后向四周展开冰晶与霜环，适合角色的范围攻击。' },
  { id: 'fire/campfire', name: '温暖营火', category: '环境', module: campfire, description: '木柴、火舌、余烬与轻烟组成的循环营火，用于营地和休息区域。' },
  { id: 'melee/sword-slash', name: '月弧斩击', category: '战斗', module: slash, description: '快速掠过的弧形刀光与细小火花，用于近战出手瞬间。' },
  { id: 'holy/heal', name: '治愈微光', category: '魔法', module: heal, description: '柔和的光芒从角色脚下升起，表达恢复生命与获得祝福。' },
  { id: 'pickups/collect-burst', name: '星光拾取', category: '反馈', module: collect, description: '短促的闪光、光环和散开的星点，用于宝石、金币和奖励拾取。' },
  { id: 'impacts/hit-spark', name: '命中火花', category: '战斗', module: hit, description: '紧凑的瞬时火花，增强接触点的辨识度与命中反馈。' },
  { id: 'lightning/lightning-strike', name: '落雷', category: '战斗', module: lightning, description: '从上方落下的闪电和地面余光，用于雷击技能或天气事件。' },
  { id: 'holy/feather-burst', name: '飞羽祝福', category: '魔法', module: feather, description: '散开的羽毛与柔光，适合复苏、获得力量或完成重要目标。' },
  { id: 'shadow/black-hole', name: '虚空漩涡', category: '魔法', module: blackhole, description: '持续旋转的暗色涡流，适合异界入口与引力区域。' },
  { id: 'weather/fireflies', name: '林间萤火', category: '环境', module: fireflies, description: '轻盈漂浮的萤火光点，为安静的夜晚场景增加层次。' },
  { id: 'ruojing/star-shield', name: '星辉护盾', category: '战斗', module: starShield, description: '罩住角色的六边形能量球，扫光自下而上掠过，受击处荡开涟漪，适合护盾、无敌与防御状态。', own: true },
  { id: 'ruojing/tide-step', name: '踏浪水花', category: '反馈', module: tideStep, own: true, series: '灯港', previewTime: .17,
    description: '脚边的水冠分瓣扬起，水珠划过弧线，落下时激起一圈圈小波纹。锚点对准鞋底，适合浅水脚步、跳跃和落地。' },
  { id: 'ruojing/wind-chime', name: '风铃存档', category: '环境', module: windChime, own: true, series: '灯港', previewTime: .37,
    description: '玻璃风铃随风摆动，金鱼纹游过罩面，纸签轻扬，脚下泛起双重光环。可循环标记存档点、路口或任务目标。' },
  { id: 'ruojing/heart-mend', name: '双心回复', category: '反馈', module: heartMend, own: true, series: '灯港', previewTime: .54,
    description: '两颗像素爱心跃起，在中间合为一颗大心。十字光点向外弹开，心形浮起淡出。适合回血、拾取生命与好感度提升。' },
]
export const EFFECTS_2D: Smooth2DEffect[] = [
  { id: 'ruojing/star-bloom', name: '星芒绽放', category: '魔法', kind: '2d', module: starBloom, own: true,
    description: '光点旋入中心、细环向内收束，蓄力后绽开十字星芒，冲击环与弧光向外扩散，火花拖着光尾飞散，余辉缓缓上浮。适合技能释放、升级与关键命中。' },
  { id: 'ruojing/moon-crystal', name: '月晶拾取', category: '反馈', kind: '2d', module: moonCrystal, own: true,
    description: '触碰后晶芯的弯月闪亮，光带绕着月晶盘旋，金色光屑向中心收拢，最后收成一枚星芒。适合宝石、道具与奖励拾取。' },
  { id: 'ruojing/shield-hit', name: '护盾受击', category: '战斗', kind: '2d', module: shieldHit, own: true,
    description: '命中点闪出十字星芒，冲击沿双弯月形的晶盾扩向两端，晶格逐片亮起；蛛网裂纹崩开，晶片翻转闪光、火花向外飞溅，最后晶盾自两端收拢成光尘与一点星光。锚点在命中点，打在另一侧时用镜像。' },
  { id: 'ruojing/level-up', name: '升级光柱', category: '反馈', kind: '2d', module: levelUp, own: true,
    description: '金色光柱自脚下升起，光环贴地扩开，法阵在脚下转动，箭头与光丝沿柱身上窜，星光在两侧闪烁，收束时柱顶亮起一枚星芒。适合升级、进阶与获得奖励。' },
  { id: 'ruojing/meteor-strike', name: '流星坠击', category: '战斗', kind: '2d', module: meteorStrike, own: true,
    description: '流星拖着火尾斜坠，落点先被照亮；落地炸开闪光、冲击环与扇形火舌，地面崩开灼热的裂纹，碎屑抛起后余烬缓缓熄灭。适合陨石术、空袭与范围轰击；镜像可改为自右上方坠落。' },
  { id: 'ruojing/blade-combo', name: '赤刃连斩', category: '战斗', kind: '2d', module: bladeCombo, own: true,
    description: '三道弯月刀光接连斩落：先交叉划出 X 形斩痕，再以一记横斩收尾，命中处炸开星芒、冲击环与集中线，火花和刀光碎片四溅，斩痕随后裂开消散。适合近战连击、暴击与技能终结；锚点在受击点，攻击者在右侧时用镜像。' },
  { id: 'ruojing/spirit-aura', name: '灵焰斗气', category: '魔法', kind: '2d', module: spiritAura, own: true,
    description: '四层焰舌自脚下升腾，两侧各有一簇外倾的副焰，边缘的波纹向上游走，火星贴着外沿上窜，地面两圈弧光反向转动。适合蓄力、强化与觉醒状态。' },
  { id: 'ruojing/sakura-fall', name: '樱花飘落', category: '环境', kind: '2d', module: sakuraFall, own: true,
    description: '远、中、近三层花瓣随风斜落，边落边摆动、翻转，间有柔光上浮。适合庭院、春日场景与过场氛围。' },
  { id: 'ruojing/poison-bubbles', name: '毒沼气泡', category: '环境', kind: '2d', module: poisonBubbles, own: true,
    description: '一摊缓缓游走的毒液，液面气泡鼓起后破裂、溅起毒滴，小气泡摇晃着上浮，毒雾贴着液面升起。适合毒沼、酸池与陷阱区域。' },
  { id: 'ruojing/constellation-seal', name: '星图回响', category: '反馈', kind: '2d', module: constellationSeal, own: true, previewTime: 1.06,
    description: '两条斜轨围住黄铜刻度盘，一点金芒依次串起七颗星，最亮的星向外送出一圈回响。适合解锁或增益提示。星图演出参考《崩坏：星穹铁道》。' },
  { id: 'ruojing/misprint-impact', name: '错版震击', category: '战斗', kind: '2d', module: misprintImpact, own: true, previewTime: .27,
    description: '青红两色沿出手方向错开，墨色网点托出一道亮黄折线。命中时定格两帧，碎色片随后飞散。适合格挡反击或破防，套色与节奏参考《绝区零》。' },
  { id: 'ruojing/leaf-current', name: '回风游叶', category: '魔法', kind: '2d', module: leafCurrent, own: true, previewTime: .8,
    description: '两束薄如笔锋的风带盘旋上升，青叶和金叶沿风带翻面，叶脉时隐时现。可循环叠在角色身上表示风属性增益，元素表现参考《原神》。' },
  { id: 'ruojing/chain-lightning', name: '连锁雷击', category: '战斗', kind: '2d', module: chainLightning, own: true, previewTime: .4,
    description: '施法点亮起电光，闪电依次跳过四个目标，每跳一次都闪出白光、荡开电环并溅出火花，折线逐帧抖动后闪烁着淡去。适合连锁闪电、弹射攻击与群体伤害；锚点在施法点，目标在右侧，镜像后向左跳。' },
  { id: 'ruojing/healing-spring', name: '治愈泉涌', category: '魔法', kind: '2d', module: healingSpring, own: true,
    description: '脚下两圈光环交替扩开，柔光自地面升起，光点螺旋上浮，十字光标随之升起淡出。可循环叠在角色身上表示持续回复、治疗区域或复活读条。' },
  { id: 'ruojing/koi-circle', name: '双鲤游印', category: '魔法', kind: '2d', module: koiCircle, own: true, series: '灯港', previewTime: .78,
    description: '朱红与青碧两尾锦鲤追逐绕行，长鳍和双尾随鱼身摆动，鳞片掠过细碎水泡。适合俯视水池、祝福光环与持续增益。' },
  { id: 'ruojing/rain-pool', name: '骤雨涟漪', category: '环境', kind: '2d', module: rainPool, own: true, series: '灯港', previewTime: 1.2,
    description: '三层斜雨由远到近加速落下，每处落点都溅起水珠和涟漪。适合雨夜、河面和潮湿街道，镜像可切换风向。' },
  { id: 'ruojing/prism-dash', name: '棱光瞬步', category: '战斗', kind: '2d', module: prismDash, own: true, series: '灯港', previewTime: .23,
    description: '蓝紫光束向右冲刺，穿过三道倾斜风环，碎棱沿路径飞散。锚点在冲刺终点，向左闪避时开启水平镜像。' },
  { id: 'ruojing/tide-warning', name: '潮汐预警', category: '战斗', kind: '2d', module: tideWarning, own: true, series: '灯港', previewTime: .64,
    description: '外圈标明危险范围，刻度依次点亮，内圈向警示符收拢。原速 1 秒时收至圆心并掀起冲击波。锚点对准地面，适合范围技能和陷阱读秒。' },
  { id: 'ruojing/festival-sky', name: '花火庆典', category: '反馈', kind: '2d', module: festivalSky, own: true, series: '灯港', previewTime: 1.18,
    description: '青、绯、紫三束烟花错时升空，金色内芯先熄灭，外层星火拖出下垂的柳枝。适合通关、节庆和奖励结算。' },
]
export const EFFECTS_3D: Stage3DEffect[] = [
  { id: 'ruojing/astral-orb', name: '星轨法球', category: '魔法', kind: '3d', module: astralOrb, own: true,
    description: '悬在半空的能量球表面流光游走，三道星环各自倾斜着绕球进动，转到近处更亮；环上的光点拖尾滑行，星屑绕球公转闪烁，地面映出转动的光环。适合法球、能量核心与可拾取的强化道具。' },
  { id: 'ruojing/gale-tornado', name: '苍岚龙卷', category: '战斗', kind: '3d', module: galeTornado, own: true,
    description: '内外两层漏斗形气流绕轴旋转，斜向的风纹自下而上游走，顶端绕着圈摆动；碎屑贴着风壁盘旋上升，地面一圈尘浪跟着转。适合风系技能、持续伤害区域与天气事件。' },
  { id: 'ruojing/frost-spikes', name: '霜晶突刺', category: '战斗', kind: '3d', module: frostSpikes, own: true,
    description: '霜花贴地蔓延，一根主刺和两圈斜向外的冰刺破土而出，棱面分出明暗、互相遮挡，碎冰四溅；立住片刻后自薄处消融，碎成上飘的冰屑。适合冰系范围攻击、地刺陷阱与控制技能。' },
  { id: 'ruojing/blast-burst', name: '烈焰爆裂', category: '战斗', kind: '3d', module: blastBurst, own: true,
    description: '白光一闪，冲击环贴地扩开，火球翻滚着膨胀，火星拖着长尾抛射、碎石翻滚飞出；火球上升并由白黄冷却成橙红与暗烟，自薄处烧穿，余烬上浮后散尽。适合爆炸、炸弹与火系终结技。' },
  { id: 'ruojing/spirit-crystal', name: '浮空灵晶', category: '环境', kind: '3d', module: spiritCrystal, own: true,
    description: '六棱晶体悬在半空自转浮动，棱面依次受光、闪出高光，芯部透出柔光；小晶片绕着它公转，转到背后时被挡住；脚下法阵缓缓转动，光尘沿光束上浮。适合存档点、祭坛、任务目标与稀有收集物。' },
  { id: 'ruojing/coin-fountain', name: '星币喷泉', category: '反馈', kind: '3d', module: coinFountain, own: true,
    description: '金光一闪，十四枚金币先后喷出，沿抛物线翻滚着升起再落下，币面星徽随朝向明暗变化并闪出高光；半空星芒闪烁，金币落地化作星光。适合开宝箱、通关奖励与大额掉落。' },
  { id: 'ruojing/sky-meteor', name: '天降陨星', category: '战斗', kind: '3d', module: skyMeteor, own: true,
    description: '落点先亮起火焰法阵，越转越快，火星自阵中升起；陨星拖着火尾自左上方加速坠落，砸中地面时白光炸开、火柱冲天，冲击环贴地扩散、斜环在空中荡开，火花四射，熔岩碎石弹跳着滚开，地面崩开灼热的裂纹后慢慢冷却。适合大招、陨石术与范围轰击；锚点在落点，自右上方坠落时用镜像。' },
  { id: 'ruojing/energy-bolt', name: '能量弹', category: '战斗', kind: '3d', module: energyBolt, own: true,
    description: '施法点亮起能量球与法阵，光点旋入、细环向球心收束；出手时光环顺着弹道荡开，能量弹拖着光尾沿弧线飞出，两颗光点绕着它螺旋前进；命中处白光炸开，冲击环贴地扩开、在空中荡开，火花顺着来势溅出。适合远程普攻、法术弹与蓄力射击；锚点在受击点，施法点在左侧 3.6 个单位，攻击者在右侧时用镜像。' },
  { id: 'ruojing/thunder-slash', name: '紫电斩', category: '战斗', kind: '3d', module: thunderSlash, own: true,
    description: '四道弯月刀光交错斩过受击点，每刀都闪出冲击环与火花；三道雷霆自高处劈下作预兆，随后两道更宽的刀光交叉成 X 形斩落，落雷与电弧自受击点迸出，冲击环扩开，余烬上浮。适合近战连击、雷系技能与终结技；锚点在受击点下方的地面。' },
  { id: 'ruojing/ultimate-combo', name: '终极连招', category: '战斗', kind: '3d', module: ultimateCombo, own: true,
    description: '能量弹、紫电斩与天降陨星接成一套 5.55 秒的连招：能量弹命中后刀光接连斩落，交叉终结斩的余烬未散，落点已亮起火焰法阵，陨星砸下收尾。原始配色下三招各用自己的颜色，换配色后统一。适合大招演出与过场；锚点在受击点下方的地面，攻击者在右侧时用镜像。' },
  ...SPELL_EFFECTS,
  { id: 'ruojing/sidereal-transit', name: '折轨星矢', category: '战斗', kind: '3d', module: siderealTransit, own: true, previewTime: .78,
    description: '三道星门沿弧线依次展开，金色棱矢自左侧施法点穿门而过，每过一道就点亮一圈刻度，命中时星屑向前飞散。空间演出参考《崩坏：星穹铁道》。' },
  { id: 'ruojing/bass-quake', name: '断拍震场', category: '战斗', kind: '3d', module: bassQuake, own: true, previewTime: .74,
    description: '八角振膜先轻击一拍，第二拍向上猛弹，荧光绿和玫红音柱沿地面错落掀起。两次命中分别触发轻重反馈，节拍和网印色块参考《绝区零》。' },
  { id: 'ruojing/tide-lotus', name: '潮生莲华', category: '魔法', kind: '3d', module: tideLotus, own: true, previewTime: 1.13,
    description: '水珠从地面升起，外层八瓣先向四周铺开，内层六瓣托起金色水滴。花心亮起时水滴跃出，两道涟漪随后扩散。水元素的通透感参考《原神》。' },
  { id: 'ruojing/arrow-rain', name: '星矢箭雨', category: '战斗', kind: '3d', module: arrowRain, own: true, previewTime: 1.4,
    description: '落点亮起六角法阵并越转越快，七支光矢自左上方接连钉入阵内，每支荡开一圈冲击环；最后一支粗大的终结光矢落在阵心，白光炸开、火花四溅。适合箭雨、范围压制与远程大招，共四次命中。锚点在法阵中心。' },
  { id: 'ruojing/magma-vortex', name: '熔核漩涡', category: '环境', kind: '3d', module: magmaVortex, own: true,
    description: '一摊熔岩绕中心旋转，暗色冷却壳在亮橙岩浆上漂移，热流自中心升起，火星沿螺旋盘旋上升；外圈焦黑的裂纹环随热度明暗。适合岩浆陷阱、火山地带与持续灼烧区域。' },
  { id: 'ruojing/phoenix-rupture', name: '焰凰破阵', category: '战斗', kind: '3d', module: phoenixRupture, own: true, previewTime: 1,
    description: '两道火弧在目标身上交汇，压成一颗炽亮的火种。金红色凤凰破阵展翼，重击掀起环形火浪，飞羽化作余烬。适合火系二段攻击与范围终结技，锚点在目标脚下。' },
  { id: 'ruojing/harbor-lights', name: '流光纸灯', category: '环境', kind: '3d', module: harborLights, own: true, series: '灯港', previewTime: 1.2,
    description: '三盏灯笼在水面错落起伏，灯芯透过鎏金花窗和灯骨，流苏随风摇曳，水面映出粼粼暖光。适合夜市、祈愿与节庆场景。' },
  { id: 'ruojing/tide-gate', name: '潮汐之门', category: '魔法', kind: '3d', module: tideGate, own: true, series: '灯港', previewTime: .85,
    description: '十六枚镶金石块围成转动的拱门，水幕向深处旋入，星点在门前升起又落入涡心。可循环标记传送门、关卡入口与秘境。' },
  { id: 'ruojing/echo-bell', name: '鸣钟震波', category: '战斗', kind: '3d', module: echoBell, own: true, series: '灯港', previewTime: .86,
    description: '青铜古钟从空中扣下，落地时金纹发亮并掀起震波，余音再触发一次轻击。适合范围控制和二段技能，锚点在钟口下方。' },
  { id: 'ruojing/star-whale', name: '星鲸跃潮', category: '战斗', kind: '3d', module: starWhale, own: true, series: '灯港', previewTime: 1.06,
    description: '星斑巨鲸从左侧破浪而出，空中摆尾，俯身入水激起第二次浪潮。适合水系召唤与两段攻击，锚点在水面中央。' },
]
// 特效训练场里可释放的招式：带命中时刻的 3D 攻击特效，先列演示页原有的四招，快捷键依次为 1、2、3……
const ARENA_FIRST = [energyBolt, thunderSlash, skyMeteor, ultimateCombo]
export const ARENA_SKILLS = [...EFFECTS_3D].filter(effect => effect.module.meta.hits)
  .sort((a, b) => (ARENA_FIRST.indexOf(a.module) + 1 || 99) - (ARENA_FIRST.indexOf(b.module) + 1 || 99))
export { PITCH, canRender3D }
export type EffectFamily = 'pixel' | '2d' | '3d' | 'own'
/** 游戏特效下的分类：名称、介绍、列表和本地草稿的存储键。「自制特效」按来源汇总各种画风里带 own 标记的特效。 */
export const EFFECT_FAMILIES: Record<EffectFamily, { name: string; summary: string; intro: string; search: string; collection: string; storage: string; effects: GameEffect[] }> = {
  pixel: { name: '像素特效', summary: '逐帧像素动画，适合传送、拾取与战斗命中。', intro: '调整特效参数，保存到项目或导出透明精灵图。',
    search: '搜索特效，例如：传送、冰霜、campfire', collection: 'PIXELFX COLLECTION', storage: 'ruojing.pixel-effects', effects: EFFECTS },
  '2d': { name: '2D 特效', summary: '平滑的光晕、粒子与拖尾，适合技能和状态反馈。', intro: '平滑绘制的 2D 特效，保存到项目或导出透明精灵图。',
    search: '搜索特效，例如：星芒、月晶、护盾', collection: 'RUOJING 2D', storage: 'ruojing.effects-2d', effects: EFFECTS_2D },
  '3d': { name: '3D 特效', summary: '具有透视和遮挡的立体特效，可烘焙为精灵图。', intro: '立体场景实时渲染的 3D 特效，保存到项目或导出透明精灵图。',
    search: '搜索特效，例如：法球、龙卷、冰刺', collection: 'RUOJING 3D', storage: 'ruojing.effects-3d', effects: EFFECTS_3D },
  own: { name: '自制特效', summary: '浏览若境原创的像素、2D 与 3D 特效合集。', intro: '若境自制的像素、2D 与 3D 特效，保存到项目或导出透明精灵图。',
    search: '搜索特效，例如：升级、流星、樱花', collection: 'RUOJING ORIGINALS', storage: 'ruojing.effects-own', effects: [...EFFECTS_2D, ...EFFECTS_3D, ...EFFECTS].filter(effect => effect.own) },
}
export const ALL_EFFECTS: readonly GameEffect[] = [...EFFECTS, ...EFFECTS_2D, ...EFFECTS_3D]
/** 同时接受作品名带／不带书名标点的写法，例如「崩坏星穹铁道」。 */
export function matchesEffectSearch(effect: GameEffect, query: string) {
  const normalize = (value: string) => value.toLowerCase().replace(/[：:《》]/g, '')
  const term = normalize(query.trim())
  // 完整 ID 仍可直接查找，按名称搜索时使用当前分组。
  const id = effect.own && !term.includes('/') ? `若境自制 ruojing ${effect.id.split('/')[1]}` : effect.id
  return normalize(`${effect.name} ${id} ${effect.category} ${effect.description} ${effect.series ?? ''}`).includes(term)
}
export const FX_PALETTES = {
  original: { label: '原始', colors: undefined, swatch: '#b3a1dc' },
  violet: { label: '月紫', colors: ['#181327', '#362349', '#594379', '#8970ba', '#b6a0e5', '#e2d1fa', '#fff6ff'], swatch: '#a68ad4' },
  frost: { label: '冰蓝', colors: ['#101c33', '#20345c', '#326a95', '#5ba3c1', '#91d9e8', '#c5f6f8', '#ffffff'], swatch: '#80bfd3' },
  gold: { label: '暖金', colors: ['#281723', '#58314a', '#895155', '#c58b5b', '#e9bd78', '#ffe3a8', '#fffae5'], swatch: '#dbb77c' },
}
export type EffectOptions = { palette: keyof typeof FX_PALETTES; speed: .5 | 1 | 1.5 | 2; mirror: boolean; seed: number }
export const DEFAULT_EFFECT_OPTIONS: EffectOptions = { palette: 'original', speed: 1, mirror: false, seed: 4 }
export type ShieldFeedback = {
  version: 1; event: 'shield_hit' | 'wave_blocked'; attachment: 'Chest' | 'ShieldHand'
  sound: 'crystal' | 'metal' | 'silent'; volume_db: number; camera_shake: number
}
export const DEFAULT_SHIELD_FEEDBACK: ShieldFeedback = {
  version: 1, event: 'shield_hit', attachment: 'Chest', sound: 'crystal', volume_db: -9, camera_shake: 0.12,
}
// style 为 smooth 的图集来自 2D 或 3D 特效，游戏中应按线性过滤绘制；pixel 保持 nearest 硬边。
// dimension 为 3d 的图集由立体场景按固定俯角烘焙而成，帧布局与其余图集相同。
export type PixelEffectSheet = {
  format: 'pixelfx-spritesheet'; version: 1; effect_id: string; name: string; style: 'pixel' | 'smooth'; dimension: '2d' | '3d';
  frame_width: number; frame_height: number; frames: number; columns: number;
  fps: 30; loop: boolean; origin: [number, number]; options: EffectOptions; preview_frame?: number;
  composition?: EffectComposition
  feedback?: ShieldFeedback
  reference_effect_id?: string
}

export function describeSheet(effect: GameEffect, options: EffectOptions): PixelEffectSheet {
  const [width, height] = effect.module.meta.size
  const frames = Math.ceil(effect.module.meta.duration * 30 / options.speed)
  return { format: 'pixelfx-spritesheet', version: 1, effect_id: effect.id, name: effect.name, style: effect.composition?.style ?? (effect.kind ? 'smooth' : 'pixel'), dimension: effect.kind === '3d' ? '3d' : '2d',
    frame_width: width, frame_height: height, frames, columns: Math.ceil(Math.sqrt(frames * height / width)),
    fps: 30, loop: effect.module.meta.loop,
    origin: [options.mirror ? width - effect.module.meta.origin[0] : effect.module.meta.origin[0], effect.module.meta.origin[1]], options: { ...options },
    ...(effect.previewTime !== undefined ? { preview_frame: Math.min(frames - 1, Math.round(effect.previewTime * 30 / options.speed)) } : {}),
    ...(effect.composition ? { composition: structuredClone(effect.composition) } : {}) }
}

export function instantiateEffect(effect: PixelEffect, options: EffectOptions = DEFAULT_EFFECT_OPTIONS) {
  const { size, origin } = effect.module.meta
  const palette = FX_PALETTES[options.palette].colors
  return createFx(effect.module, { x: options.mirror ? size[0] - origin[0] : origin[0], y: origin[1],
    seed: options.seed, flip: options.mirror, ...(palette ? { palette } : {}) })
}

/** 播放器：fx 推进时间，draw 把当前帧画到 (x, y)。3D 播放器可 rewind 回到开头，并须在弃用时 dispose 释放显存。 */
export type EffectPlayer = {
  fx: { readonly t: number; update(dt: number): void }
  draw(ctx: CanvasRenderingContext2D, x?: number, y?: number): void
  rewind?(): void; dispose?(): void
}
export function makePlayer(effect: GameEffect, options: EffectOptions = DEFAULT_EFFECT_OPTIONS): EffectPlayer {
  if (effect.kind === '3d') {
    const fx = create3DFx(effect.module, { palette: FX_PALETTES[options.palette].colors, seed: options.seed, flip: options.mirror })
    return { fx, draw: (ctx, x = 0, y = 0) => fx.draw(ctx, x, y), rewind: fx.rewind, dispose: fx.dispose }
  }
  if (effect.kind === '2d') {
    const fx = create2DFx(effect.module, { palette: FX_PALETTES[options.palette].colors, seed: options.seed, flip: options.mirror })
    return { fx, draw: (ctx, x = 0, y = 0) => fx.draw(ctx, x, y) }
  }
  const frame = createFrame(...effect.module.meta.size), image = new ImageData(...effect.module.meta.size)
  const fx = instantiateEffect(effect, options)
  return { fx, draw(ctx, x = 0, y = 0) {
    clearFrame(frame); fx.draw(frame); composite(frame, image.data, null); ctx.putImageData(image, x, y)
  } }
}

export async function renderSheet(effect: GameEffect, options: EffectOptions, signal: AbortSignal, progress: (value: number) => void) {
  const meta = describeSheet(effect, options), canvas = document.createElement('canvas')
  canvas.width = meta.columns * meta.frame_width; canvas.height = Math.ceil(meta.frames / meta.columns) * meta.frame_height
  const context = canvas.getContext('2d')!
  const player = makePlayer(effect, options)
  try {
    for (let i = 0; i < meta.frames; i++) {
      signal.throwIfAborted()
      player.draw(context, i % meta.columns * meta.frame_width, Math.floor(i / meta.columns) * meta.frame_height)
      player.fx.update(options.speed / meta.fps)
      if (i % 10 === 0) { progress(Math.round(i / meta.frames * 100)); await new Promise<void>(resolve => requestAnimationFrame(() => resolve())) }
    }
    signal.throwIfAborted()
    const png = await canvasBlob(canvas)
    progress(100)
    return { png, meta }
  } finally { player.dispose?.(); canvas.width = 0; canvas.height = 0 }
}

export function canvasBlob(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) => canvas.toBlob(blob => blob ? resolve(blob) : reject(new Error('浏览器无法导出 PNG，请重试。')), 'image/png'))
}
export function blobBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(',')[1]); reader.onerror = () => reject(new Error('无法读取导出的 PNG'))
    reader.readAsDataURL(blob)
  })
}
export function downloadBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob), link = document.createElement('a')
  link.href = url; link.download = name; link.click(); setTimeout(() => URL.revokeObjectURL(url), 3000)
}
export function sheetJson(meta: PixelEffectSheet, image: string) {
  if (meta.composition) return JSON.stringify({ ...meta, image, source: '用户制作' }, null, 2)
  if (isSmallMagicPreset(meta.effect_id)) return JSON.stringify({ ...meta, image, ...SMALL_MAGIC_SOURCE }, null, 2)
  if (meta.style === 'smooth') return JSON.stringify({ ...meta, image, source: '若境自制' }, null, 2)
  return JSON.stringify({ ...meta, image, source: 'https://github.com/patch-gg/pixelfx', library_version: '0.3.0', license: 'MIT',
    attribution: 'Copyright (c) 2026 Patch; Copyright (c) 2026 Hugo Duprez' }, null, 2)
}
