# 《潮痕防线》地图与素材复核

核对范围为若境内置模板 `tpl_00000000ad01`、三套组件 1.1.0，以及本项目保留的贴图生成程序。检查了地图路径、角色与界面绘制代码、音频来源和随包图片。未发现直接引用其他游戏的地图文件、角色图片或录音。没有逐一比对外部游戏的全部关卡、美术与历史版本，不能据此认定不存在侵权。

## 海图与玩法

![晴湾栈桥、落日船坞和深蓝信标的竖屏实机画面](screenshots/tideline/maps.webp)

原版的红蓝方框、斜切头像、职业名与朝向部署组合在一起，容易让人联想到《明日方舟》。新版保留格子布防和六名队员，重绘了珊瑚漩涡、灯塔、铜轮、缆桩、岗位徽记与队员面板。关卡选择、队员朝向、地面阻挡和技能充能等常见玩法仍有同类游戏的特征。

| 海图 | 路线安排 | 开闸时要考虑的选择 |
| --- | --- | --- |
| 晴湾栈桥 | 两座折桥绕过浅滩，在灯塔前汇合 | 先拦长桥闪鳍，下一波可转去拦另一侧的岩甲 |
| 落日船坞 | 两端来敌，三路分流，两座灯塔共享耐久 | 中桥分流前可以拦两路，也能把潮水留给反向来敌 |
| 深蓝信标 | 四路从海湾边缘绕进内港，经弯桥接近灯塔 | 渊冠不受回潮影响，末波可把闸门留给侧翼援兵 |

地形和拐点由 `game/src/rules.js` 的 `STAGES` 定义。每波可开一处回潮闸，首只海兽触发后锁定，普通地面海兽沿来路退两格。浮翼和渊冠不受影响。默认首关中，保留两名预置队员，只增援砾岸和夜珀，全程不放技能。规则回放 `no-skills` 不开闸，漏一只。对照回放 `gate-strategy` 按波次换闸，推回九只，零漏敌。

## 图像与音频

- 海面由固定种子的噪声、浅滩、礁石和水面折光生成。栈桥图集由石板、纹理、木板和铆钉等绘图步骤生成。组件使用原图的缩小版。
- `game/src/faces.js` 和 `actors.js` 绘制头像、队员及海兽。`scene.js`、`harbor.js` 和 `view.js` 负责地形、港景和动态地标。`icons.js`、`signatures.js` 分别绘制图标和技能特效。
- `game/src/audio.js` 用 Web Audio 合成旋律、节拍和事件提示音。场景、技能和音效都可以在本地运行。

## 复现贴图

复核时使用 Python 3.12、NumPy 2.5.2、OpenCV Python 5.0.0.93、SciPy 1.18.1 和 Pillow 12.3.0。以下命令在内存中重新绘制、编码并逐字节比对，不改写现有贴图。其他版本的编码器或数值库可能生成不同字节。

在若境仓库根目录运行

```powershell
.\.venv\Scripts\python.exe -B -X utf8 core/scripts/verify_tideline_art.py core/ruojing/game_starters/tpl_00000000ad01/game/assets --compact core/ruojing/component_assets/art
```

在解压后的 Tideline-Kit 根目录运行

```powershell
python verify_tideline_art.py tpl_00000000ad01/game/assets --compact art
```

| 图片 | SHA-256 |
| --- | --- |
| lagoon.webp | `374c531061159edf4f3ed76e5916ca5cb835193cd2b634a7923330bfa347e6d7` |
| pier.webp | `395fa21a06e27bb328bc59a611f7bde6c6541f41be42b257132272bc8f4211b2` |
| tideline-lagoon.webp | `c881e213598cf9eedd691dedb5de28632b5edb03ca0e0dd8d190b40afc5b1bf3` |
| tideline-pier.webp | `19862cb8bbad0b9659edd40997acf2792b02ad8ae6fc8ba9c2e6e656d477f47d` |

哈希一致说明生成代码能复现随包图片。它无法证明从未参考其他作品，也不能替代权属和授权记录。
