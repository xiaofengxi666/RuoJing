# Web 绑骨角色：让模型跟随控制器

先把角色停在地面标记上，关掉移动输入，观察两件事：碰撞体有没有走；只播放跑步片段时，皮肤有没有离开碰撞体。前者查控制器或输入；只有后者才处理根位移。

**校准一次。** 在运行混合器之前使用已核对的站立参考姿势；若导出文件的初始姿势不是站姿，先由模型师确认参考姿势，不拿倒地帧量身高。列出实际骨名和片段名，从骨架确认骨盆，不猜 `animations[0]` 或第一个 Bone。检查角色正面和游戏前方，给外观层一个以弧度计的 `yaw`；分不清前后时用迈步方向复核，左右骨间距不能单独区分正背。包围盒只量角色本体，不带展示台、武器特效或场景。碰撞半径、转向和速度沿用玩法配置，不随换皮变化。

新建的 three.js 工程可在 `src/main.js` 按需接线。示例中 `actor` 是已加入同一场景的控制器节点，原点在脚底、Y 向上；`rigSpec` 是该模型已核对的骨名、片段名、身高和朝向。

```js
import * as THREE from 'three';
import { loadModel } from '../vendor/ruojing-models.js';
import { mountInPlaceCharacter } from '../vendor/ruojing-rig.js';

const gltf = await loadModel(new URL('../assets/models/hero.glb', import.meta.url).href, scene);
const hips = gltf.scene.getObjectByName(rigSpec.hips);
const walk = THREE.AnimationClip.findByName(gltf.animations, rigSpec.walk);
if (!walk) throw new Error(`找不到行走片段：${rigSpec.walk}`);
const rig = mountInPlaceCharacter(actor, gltf.scene, hips, rigSpec);
const mixer = new THREE.AnimationMixer(gltf.scene);
mixer.clipAction(walk).play();
function updateVisual(seconds) {
  mixer.update(seconds);
  rig.pinHorizontalMotion();
}
```

`rigSpec.height` 使用 `actor` 的本地单位，`yaw` 只校正模型。每帧更新控制器后调用一次 `updateVisual(seconds)`，最后渲染。模块在角色坐标系测量骨盆，用外观节点抵消 X/Z 偏移；即便髋骨的父级有倾角，也不删原片段的位置轨道或上下起伏。这种锁定也会抵消骨盆的侧摆，适合由控制器负责位移的行走/跑步；依赖动画驱动的突进、腾跃或演出不要直接套这条规则。旧工程可从新建的 three.js 工程取同版本校准模块；加载器的安装工具不安装它。没有蒙皮或骨盆的静态模型不要走这条路径。

**验收。** 同一段跑步在原地和角色转向后各播一轮：记录角色本地空间的髋点，X/Z 应接近零，而带上下起伏的片段 Y 仍应变化。再让控制器走一步，确认碰撞体和模型一起走；换第二个尺寸不同的模型应能走同一路线。截图核对脚底、正面、武器是否跟手。加载/绘制证据不能证明朝向正确或没有滑步。永久销毁时照常释放混合器、模型资源和加载观测，并从 actor 移除 `rig.visual`。
