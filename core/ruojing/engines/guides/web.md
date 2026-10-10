# 网页小游戏规范（{dimension}）

目标：在桌面和手机浏览器中直接打开 `index.html` 即可游玩，无需构建步骤，单个文件夹可部署到任意静态服务器。

## 结构
- `index.html`：入口，`<script type="module" src="src/main.js">`。
- `src/*.js`：原生 ES Module，按职责拆分（`game.js` 主循环、`input.js` 输入、`scenes/*.js` 关卡/界面、`audio.js` 音效）。相对导入必须带 `.js` 后缀。
- `assets/`：图片、模型、音频（通过 `import_asset` 复制进来，代码中使用相对路径 `./assets/xxx.png`）。
- 不要使用 npm 包、打包器、TypeScript、JSX。

## 2D（Canvas 2D）
- 使用 `requestAnimationFrame` + 固定上限的 `dt`（`Math.min(dt, 0.05)`）。
- 按 `devicePixelRatio` 缩放画布；逻辑坐标使用 CSS 像素。
- 图片加载：`const img = new Image(); img.src = './assets/x.png'; await img.decode();`，全部加载完成后再开始游戏。
- 碰撞用 AABB / 圆形检测即可；粒子、震屏、缓动能显著提升手感。

## 3D（three.js）
- 已配置 importmap：`import * as THREE from 'three'`，扩展用 `import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'`、`'three/addons/controls/OrbitControls.js'`。
- `renderer.setAnimationLoop(loop)`；监听 resize 更新相机与渲染尺寸。
- 加载 glb：`const gltf = await new GLTFLoader().loadAsync('./assets/x.glb'); scene.add(gltf.scene);`（Y 轴向上，单位米）。

## 通用要求
- 同时支持键盘与触屏/鼠标（`pointerdown`/`pointermove`），手机竖屏/横屏都可玩。
- 有完整循环：标题/开始 → 游玩 → 失败或胜利 → 重新开始；显示分数等 HUD（可用绝对定位的 DOM 元素）。
- 音频需在首次用户交互后再 `AudioContext.resume()`；可以用 WebAudio 合成简单音效，无需音频文件。
- 最高分可存 `localStorage`。
- 不要访问外部网络（three.js 已本地化）。

## 自检流程
写完调用 `engine_validate`（引用文件检查 + `node --check` 语法检查），再调用 `engine_run`（无头浏览器加载并收集运行时错误），有错误就修复后重试。
