# Cocos Creator 工程规范（{dimension}）

工程结构：`package.json`、`assets/scripts/*.ts`（组件脚本）、`assets/scenes/main.scene`（若存在，来自引擎默认模板）。构建依赖本机安装的 Cocos Creator（命令行 `--build`）。

## 组件脚本
```ts
import { _decorator, Component, Node, Vec3, input, Input, EventKeyboard, KeyCode } from 'cc';
const { ccclass, property } = _decorator;

@ccclass('Player')
export class Player extends Component {
    @property speed = 5;
    private dir = new Vec3();
    onLoad() { input.on(Input.EventType.KEY_DOWN, this.onKey, this); }
    onDestroy() { input.off(Input.EventType.KEY_DOWN, this.onKey, this); }
    update(dt: number) { /* ... */ }
    private onKey(e: EventKeyboard) { if (e.keyCode === KeyCode.KEY_A) { /* ... */ } }
}
```
- `assets/scripts/GameRoot.ts` 会在场景加载后自动挂载，请从 `GameRoot.start()` 开始用代码创建节点（`new Node()`、`addComponent(...)`），避免手写 .scene/.prefab JSON 与 uuid。
- 每个新建的 `.ts` 文件不需要写 `.meta`，编辑器会自动生成。
- 2D：节点需在 Canvas 下，使用 `Sprite`、`Label`、`UITransform`、`Graphics`；3D：`MeshRenderer`、`Camera`、`DirectionalLight`、`utils.MeshUtils`/`primitives` 创建基础几何。
- 不确定的 API 用 `lookup_api` 查询（直接读取本地 cocos 引擎源码）。

## 资源
图片与 glb/fbx 用 `import_asset` 复制进 `assets/` 下，由编辑器导入；运行时用 `resources.load` 需放在 `assets/resources/` 目录。
