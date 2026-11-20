// Cocos Creator 标准库支持代码：随工程导出到 assets/scripts/rj.ts（TypeScript，不是解释器）。
// 纯逻辑（物理、层级、动画、输入核心）复用 rjcore.ts 的共享段，与 Web 逐帧一致；
// 本文件只做宿主绑定：代码搭建场景（primitive 网格、材质、灯光、相机）、UI、输入与音频。
// 动态创建的内置资源（builtin-standard 材质、default_sprite、ui-graphics-material）
// 由 scenes/main.scene 里的 RjAssets 锚点节点静态引用，保证构建时被打包。

export const COCOS_RT = `import {
  Animation, AudioClip, AudioSource, Button, Camera, Canvas, Color, Component, DirectionalLight, EventTouch,
  Game, Graphics, Input, KeyCode, Label, Layers, Material, MeshRenderer, Node, PointLight, Prefab,
  Quat, Sprite, SpriteFrame, Texture2D, UITransform, Vec3, Widget, WrapMode, director, game, gfx, input,
  instantiate, primitives, resources, sys, utils, view,
} from 'cc';
import { In } from './rjcore';

export type RjWorld = { root: Node; uiRoot: Node; cam: Camera; ppm: number };
const modelAnimations = new WeakMap<Node, { players: Animation[]; applied: any; active: any }>();

export function col(hex: string, alpha = 1): Color {
  let h = String(hex || '#ffffff').replace(/^#/, '');
  if (h.length === 3) h = h.split('').map(c => c + c).join('');
  const n = parseInt(h, 16);
  return new Color((n >> 16) & 255, (n >> 8) & 255, n & 255, Math.round(Math.max(0, Math.min(1, alpha)) * 255));
}
function resPath(p: string): string {
  return String(p || '').replace(/^assets\\//, '').replace(/\\.(png|jpg|jpeg|webp|wav|mp3|ogg|glb|gltf)$/i, '');
}

// ===== 材质与网格（3D） =====
export function makeMaterial(m: any): Material {
  const mat = new Material();
  mat.initialize({ effectName: 'builtin-standard' });
  const c = col(m?.color ?? '#8fa4c8', m?.opacity ?? 1);
  mat.setProperty('mainColor', c);
  mat.setProperty('metallic', m?.metallic ?? 0);
  mat.setProperty('roughness', m?.roughness ?? 0.8);
  if (m?.emission) {
    mat.setProperty('emissive', col(m.emissiveColor ?? m.color));
    mat.setProperty('emissiveScale', new Vec3(m.emission, m.emission, m.emission));
  }
  if ((m?.opacity ?? 1) < 1) {
    mat.overridePipelineStates({
      blendState: { targets: [{ blend: true, blendSrc: gfx.BlendFactor.SRC_ALPHA, blendDst: gfx.BlendFactor.ONE_MINUS_SRC_ALPHA }] },
    });
  }
  if (m?.texture) {
    resources.load(resPath(m.texture) + '/texture', Texture2D, (_err, tex) => {
      if (tex) mat.setProperty('mainTexture', tex);
    });
  }
  return mat;
}

function meshNode(parent: Node, geo: any, mat: Material, name: string): Node {
  const node = new Node(name);
  node.layer = Layers.Enum.DEFAULT;
  parent.addChild(node);
  const r = node.addComponent(MeshRenderer);
  r.mesh = utils.createMesh(geo);
  r.setMaterial(mat, 0);
  return node;
}

/** 实体节点：网格挂在子节点上（胶囊由圆柱与两个半球组合），根节点只承载世界变换。 */
export function buildMesh(desc: any, MATS: any, parent: Node): Node {
  const root = new Node(desc.name || 'ent');
  root.layer = Layers.Enum.DEFAULT;
  parent.addChild(root);
  const spec = desc.mesh;
  if (!spec) return root;
  const p = spec.p ?? {};
  const mat = makeMaterial(MATS[spec.mat] ?? null);
  switch (spec.shape) {
    case 'box': meshNode(root, primitives.box({ width: p.width ?? 1, height: p.height ?? 1, depth: p.depth ?? 1 }), mat, 'box'); break;
    case 'sphere': meshNode(root, primitives.sphere(p.radius ?? 0.5, { segments: 24 }), mat, 'sphere'); break;
    case 'capsule': {
      const r = p.radius ?? 0.5, h = Math.max(0.01, (p.height ?? 1.8) - 2 * r);
      meshNode(root, primitives.cylinder(r, r, h, { radialSegments: 24 }), mat, 'body');
      for (const s of [1, -1]) {
        const cap = meshNode(root, primitives.sphere(r, { segments: 16 }), mat, 'cap');
        cap.setPosition(0, s * h / 2, 0);
      }
      break;
    }
    case 'cylinder': meshNode(root, primitives.cylinder(p.radiusTop ?? p.radius ?? 0.5, p.radiusBottom ?? p.radius ?? 0.5, p.height ?? 1, { radialSegments: 24 }), mat, 'cylinder'); break;
    case 'cone': meshNode(root, primitives.cone(p.radius ?? 0.5, p.height ?? 1, { radialSegments: 24 }), mat, 'cone'); break;
    case 'torus': meshNode(root, primitives.torus(p.radius ?? 0.5, p.tube ?? 0.15, { radialSegments: 12, tubularSegments: 24 }), mat, 'torus'); break;
    case 'plane': meshNode(root, primitives.plane({ width: p.width ?? 10, length: p.height ?? 10 }), mat, 'plane'); break;
    case 'model':
      resources.load(resPath(p.path), Prefab, (_err, prefab) => {
        if (prefab && root.isValid) {
          const instance = instantiate(prefab);
          root.addChild(instance);
          const players = instance.getComponentsInChildren(Animation);
          for (const player of players) player.stop();
          modelAnimations.set(root, { players, applied: null, active: null });
        } else if (_err) console.warn('[rj] 模型加载失败', p.path, _err);
      });
      break;
  }
  return root;
}

export function stepModel(E: any): void {
  const model = E.obj && modelAnimations.get(E.obj);
  if (!model || E.dead) return;
  if (!E.modelController) E.modelController = {
    stop() { for (const player of model.players) player.stop(); model.active = null; },
    playing(name: string) { return model.active?.name === name && model.active.isPlaying; },
  };
  const request = E.modelRequest ?? null;
  if (model.applied === request) return;
  E.modelController.stop();
  model.applied = request;
  if (!request) return;
  for (const player of model.players) {
    const state = player.getState(request.name);
    if (!state) continue;
    state.wrapMode = request.loop ? WrapMode.Loop : WrapMode.Normal;
    state.speed = request.speed;
    player.play(request.name);
    model.active = state;
    return;
  }
  console.warn('[rj] 模型缺少动作', request.name);
}

export function applyTransform(E: any): void {
  if (!E.obj) return;
  E.obj.setPosition(E.pos.x, E.pos.y, E.pos.z);
  E.obj.setRotationFromEuler(E.we.x * 180 / Math.PI, E.we.y * 180 / Math.PI, E.we.z * 180 / Math.PI);
  E.obj.setScale(E.ws.x, E.ws.y, E.ws.z);
  if (E.tint !== E.tintOn) {
    E.tintOn = E.tint;
    if (E.tint) {
      const mat = new Material();
      mat.initialize({ effectName: 'builtin-standard' });
      mat.setProperty('mainColor', col(E.tint));
      for (const r of E.obj.getComponentsInChildren(MeshRenderer)) r.setMaterial(mat, 0);
    }
  }
}

// ===== 2D 实体（Graphics / Sprite，单位：米；节点缩放负责换算成像素） =====
export function build2d(desc: any, MATS: any, parent: Node): Node {
  const root = new Node(desc.name || 'ent');
  root.layer = Layers.Enum.UI_2D;
  parent.addChild(root);
  root.addComponent(UITransform);
  const spec = desc.mesh;
  if (!spec) return root;
  const p = spec.p ?? {};
  const m = MATS[spec.mat] ?? null;
  if (spec.shape === 'sprite') {
    const sp = root.addComponent(Sprite);
    sp.sizeMode = Sprite.SizeMode.CUSTOM;
    sp.type = Sprite.Type.SIMPLE;
    const size = p.size ?? 1;
    root.getComponent(UITransform)!.setContentSize(size, size);
    resources.load(resPath(p.path) + '/spriteFrame', SpriteFrame, (_err, frame) => {
      if (frame && root.isValid) sp.spriteFrame = frame;
    });
  } else {
    const g = root.addComponent(Graphics);
    g.fillColor = col(m?.color ?? '#8fa4c8', m?.opacity ?? 1);
    if (spec.shape === 'sphere') {
      g.circle(0, 0, p.radius ?? 0.5);
      g.fill();
    } else {
      const w = p.width ?? (p.radius ?? 0.5) * 2, h = p.height ?? (p.radius ?? 0.5) * 2;
      g.fillRect(-w / 2, -h / 2, w, h);
    }
  }
  return root;
}

export function applyTransform2d(E: any, ppm: number): void {
  if (!E.obj) return;
  E.obj.setPosition(E.pos.x * ppm, E.pos.y * ppm, 0);
  E.obj.setRotationFromEuler(0, 0, E.we.z * 180 / Math.PI);
  E.obj.setScale(E.ws.x * ppm, E.ws.y * ppm, 1);
  if (E.tint !== E.tintOn) {
    E.tintOn = E.tint;
    const g = E.obj.getComponent(Graphics);
    if (g && E.tint) g.fillColor = col(E.tint);
    const sp = E.obj.getComponent(Sprite);
    if (sp && E.tint) sp.color = col(E.tint);
  }
}

// ===== 场景：相机、灯光、天空、UI 画布 =====
function uiCanvas(scene: any, sky: string, clearColor: boolean): { canvas: Node; cam: Camera } {
  const canvas = new Node('RjCanvas');
  canvas.layer = Layers.Enum.UI_2D;
  scene.addChild(canvas);
  canvas.addComponent(UITransform);
  const cc = canvas.addComponent(Canvas);
  const camNode = new Node('RjUiCamera');
  camNode.layer = Layers.Enum.UI_2D;
  canvas.addChild(camNode);
  const cam = camNode.addComponent(Camera);
  cam.projection = Camera.ProjectionType.ORTHO;
  cam.orthoHeight = 360;
  cam.near = 0;
  cam.far = 2000;
  // 3D 场景里 UI 相机只能清深度：SOLID_COLOR 会把主相机渲染好的画面整个覆盖掉
  cam.clearFlags = clearColor ? Camera.ClearFlag.SOLID_COLOR : Camera.ClearFlag.DEPTH_ONLY;
  cam.clearColor = col(sky);
  cam.visibility = 1108344832; // 与 Creator 默认 UI 相机一致（含 UI_2D 层）
  camNode.setPosition(0, 0, 1000);
  cc.cameraComponent = cam;
  const widget = canvas.addComponent(Widget);
  widget.isAlignLeft = widget.isAlignRight = widget.isAlignTop = widget.isAlignBottom = true;
  widget.left = widget.right = widget.top = widget.bottom = 0;
  widget.alignMode = Widget.AlignMode.ALWAYS;
  return { canvas, cam };
}

export function buildWorld(scene: any, dim: string, CAM: any, LIGHTS: any[], SKY: any, EXT: any): RjWorld {
  const root = new Node('RjWorld');
  scene.addChild(root);
  let cam: Camera;
  if (dim === '3d') {
    const camNode = new Node('RjCamera');
    scene.addChild(camNode);
    cam = camNode.addComponent(Camera);
    cam.projection = Camera.ProjectionType.PERSPECTIVE;
    cam.fov = CAM.fov || 60;
    cam.near = 0.1;
    cam.far = 500;
    cam.clearFlags = Camera.ClearFlag.SOLID_COLOR;
    cam.clearColor = col(SKY.color);
    cam.visibility = 1822425087; // 与 Creator 默认主相机一致
    if (CAM.mode === 'fixed') {
      camNode.setPosition(CAM.at[0], CAM.at[1], CAM.at[2]);
      camNode.lookAt(new Vec3(CAM.look[0], CAM.look[1], CAM.look[2]));
    } else {
      camNode.setPosition(0, CAM.height ?? 7, CAM.distance ?? 10);
      camNode.lookAt(new Vec3(0, 0, 0));
    }
    const amb = scene.globals.ambient;
    const fog = scene.globals.fog;
    for (const l of LIGHTS) {
      if (l.kind === 'ambient') {
        const c = col(l.color);
        amb.skyColorLDR.set(c.x, c.y, c.z, 1);
        amb.skyIllumLDR = l.intensity;
        amb.groundAlbedoLDR.set(0.2, 0.2, 0.2, 1);
      } else if (l.kind === 'sun') {
        const node = new Node('RjSun');
        scene.addChild(node);
        const light = node.addComponent(DirectionalLight);
        light.color = col(l.color);
        light.illuminanceLDR = l.intensity * 1.7;
        light.illuminance = l.intensity * 65000;
        node.lookAt(new Vec3(-l.dir[0], -l.dir[1], -l.dir[2]));
      } else {
        const node = new Node('RjPoint');
        scene.addChild(node);
        node.setPosition(l.at[0], l.at[1], l.at[2]);
        const light = node.addComponent(PointLight);
        light.color = col(l.color);
        light.luminosityLDR = l.intensity;
        light.range = l.range;
      }
    }
    if (SKY.fog) {
      fog.enabled = true;
      fog.fogColor = col(SKY.color);
      fog.fogStart = SKY.fog * 0.5;
      fog.fogEnd = SKY.fog;
    }
  } else {
    cam = null as any;
  }
  const ui = uiCanvas(scene, SKY.color, dim !== '3d');
  const size = view.getDesignResolutionSize();
  const ppm = Math.min(size.width / 2 / EXT.w, size.height / 2 / EXT.h);
  return { root, uiRoot: ui.canvas, cam: dim === '3d' ? cam! : ui.cam, ppm };
}

// ===== UI：文本、按钮、进度条、结算面板 =====
function anchor(node: Node, at: any): void {
  const w = node.addComponent(Widget);
  w.alignMode = Widget.AlignMode.ON_WINDOW_RESIZE;
  if (Array.isArray(at)) {
    node.setPosition(at[0], at[1], 0);
    return;
  }
  const pad = 12;
  const name = typeof at === 'string' ? at : 'topLeft';
  if (name.includes('Left')) { w.isAlignLeft = true; w.left = pad; }
  if (name.includes('Right')) { w.isAlignRight = true; w.right = pad; }
  if (name === 'top' || name === 'bottom' || name === 'center') { w.isAlignHorizontalCenter = true; w.horizontalCenter = 0; }
  if (name.startsWith('top')) { w.isAlignTop = true; w.top = pad; }
  if (name.startsWith('bottom')) { w.isAlignBottom = true; w.bottom = pad; }
  if (name === 'left' || name === 'right' || name === 'center') { w.isAlignVerticalCenter = true; w.verticalCenter = 0; }
}

function uiNode(parent: Node, name: string, w: number, h: number): Node {
  const node = new Node(name);
  node.layer = Layers.Enum.UI_2D;
  parent.addChild(node);
  const t = node.addComponent(UITransform);
  t.setContentSize(w, h);
  return node;
}

function label(parent: Node, text: string, size: number, color: string, align: string): Label {
  const node = uiNode(parent, 'label', 400, size + 8);
  const l = node.addComponent(Label);
  l.string = text;
  l.fontSize = size;
  l.color = col(color);
  l.horizontalAlign = align === 'center' ? Label.HorizontalAlign.CENTER : align === 'right' ? Label.HorizontalAlign.RIGHT : Label.HorizontalAlign.LEFT;
  l.verticalAlign = Label.VerticalAlign.CENTER;
  l.overflow = Label.Overflow.NONE;
  return l;
}

let overPanel: Node | null = null;
let overTitle: Label | null = null;
let overMsg: Label | null = null;

export function buildUI(root: Node, uis: any[], onRestart: () => void): void {
  for (const item of uis) {
    if (item.k === 'text') {
      const l = label(root, '', item.size, item.color, item.align);
      anchor(l.node, item.at);
      item._el = l;
    } else if (item.k === 'button') {
      const node = uiNode(root, 'button', 160, 48);
      const sp = node.addComponent(Sprite);
      sp.type = Sprite.Type.SIMPLE;
      sp.sizeMode = Sprite.SizeMode.CUSTOM;
      sp.color = col('#1c2b45');
      const btn = node.addComponent(Button);
      btn.target = node;
      btn.transition = Button.Transition.COLOR;
      btn.pressedColor = col('#2a3f63');
      const l = label(node, item.text, 20, '#eaf2ff', 'center');
      l.node.getComponent(UITransform)!.setContentSize(160, 48);
      anchor(node, item.at);
      node.on(Button.EventType.CLICK, () => item.on());
    } else if (item.k === 'bar') {
      const wrap = uiNode(root, 'bar', item.width, 12);
      const bg = wrap.addComponent(Graphics);
      bg.fillColor = new Color(255, 255, 255, 38);
      bg.fillRect(-item.width / 2, -6, item.width, 12);
      const fillNode = uiNode(wrap, 'fill', item.width, 12);
      const fill = fillNode.addComponent(Graphics);
      fill.fillColor = col(item.color);
      anchor(wrap, item.at);
      item._el = fill;
      item._w = item.width;
    }
  }
  // 结算覆盖层：默认隐藏，end/restart 时切换
  overPanel = uiNode(root, 'over', 10, 10);
  const ov = overPanel.addComponent(Sprite);
  ov.type = Sprite.Type.SIMPLE;
  ov.sizeMode = Sprite.SizeMode.CUSTOM;
  ov.color = new Color(10, 14, 24, 184);
  const full = overPanel.addComponent(Widget);
  full.isAlignLeft = full.isAlignRight = full.isAlignTop = full.isAlignBottom = true;
  full.left = full.right = full.top = full.bottom = 0;
  full.alignMode = Widget.AlignMode.ALWAYS;
  overTitle = label(overPanel, '', 42, '#eaf2ff', 'center');
  overTitle.node.setPosition(0, 60, 0);
  overMsg = label(overPanel, '', 20, '#9eb2d0', 'center');
  overMsg.node.setPosition(0, 0, 0);
  const again = uiNode(overPanel, 'again', 200, 52);
  again.setPosition(0, -70, 0);
  const sp = again.addComponent(Sprite);
  sp.type = Sprite.Type.SIMPLE;
  sp.sizeMode = Sprite.SizeMode.CUSTOM;
  sp.color = col('#1c2b45');
  const btn = again.addComponent(Button);
  btn.target = again;
  btn.transition = Button.Transition.COLOR;
  const l = label(again, '再来一局', 22, '#eaf2ff', 'center');
  l.node.getComponent(UITransform)!.setContentSize(200, 52);
  again.on(Button.EventType.CLICK, () => onRestart());
  overPanel.active = false;
}

export function tickUI(uis: any[]): void {
  for (const item of uis) {
    if (item._el && item.k === 'text') item._el.string = String(item.get());
    else if (item._el && item.k === 'bar') {
      const ratio = Math.max(0, Math.min(1, item.get() ?? 0));
      if (ratio !== item._r) {
        item._r = ratio;
        const g = item._el as Graphics;
        g.clear();
        g.fillColor = col(item.color);
        g.fillRect(-item._w / 2, -6, item._w * ratio, 12);
      }
    }
  }
}

export function setOver(result: string, msg: string): void {
  if (!overPanel) return;
  overPanel.active = true;
  if (overTitle) overTitle.string = result === 'win' ? '胜利' : '失败';
  if (overMsg) overMsg.string = msg;
}
export function hideOver(): void { if (overPanel) overPanel.active = false; }

// ===== 输入：键盘 + 触摸；摇杆与触屏按钮只在触屏设备上创建 =====
const CODES: Record<number, string> = {
  [KeyCode.KEY_W]: 'KeyW', [KeyCode.KEY_A]: 'KeyA', [KeyCode.KEY_S]: 'KeyS', [KeyCode.KEY_D]: 'KeyD',
  [KeyCode.ARROW_LEFT]: 'ArrowLeft', [KeyCode.ARROW_RIGHT]: 'ArrowRight',
  [KeyCode.ARROW_UP]: 'ArrowUp', [KeyCode.ARROW_DOWN]: 'ArrowDown',
  [KeyCode.SPACE]: 'Space', [KeyCode.ENTER]: 'Enter', [KeyCode.KEY_E]: 'KeyE',
  [KeyCode.ESCAPE]: 'Escape', [KeyCode.KEY_P]: 'KeyP',
};
// 与 rjcore 的 KEYMAP 同步：input.pressed/down 的语义按名字归并
const NAME_OF: Record<string, string[]> = { jump: ['Space'], action: ['Enter', 'KeyE'], pause: ['Escape', 'KeyP'] };

export function initInput(hooks: { onPause?: () => void; onBlur?: () => void }): void {
  input.on(Input.EventType.KEY_DOWN, (e: any) => {
    const code = CODES[e.keyCode];
    if (!code || e.repeat) return;
    In.held[code] = true;
    for (const [name, codes] of Object.entries(NAME_OF)) if (codes.includes(code)) In.pressedKeys[name] = true;
    if (code === 'Escape' || code === 'KeyP') hooks.onPause?.();
  });
  input.on(Input.EventType.KEY_UP, (e: any) => {
    const code = CODES[e.keyCode];
    if (code) delete In.held[code];
  });
  game.on(Game.EVENT_HIDE, () => { In.held = Object.create(null); In.joy = null; hooks.onBlur?.(); });
  const move = (e: EventTouch) => {
    const p = e.getLocation();
    const size = view.getVisibleSize();
    In.ptr = { x: p.x / size.width * 2 - 1, y: p.y / size.height * 2 - 1 };
  };
  input.on(Input.EventType.TOUCH_START, (e: EventTouch) => { move(e); In.tapF = true; });
  input.on(Input.EventType.TOUCH_MOVE, move);
}

export function touchControls(root: Node, pads: [string, string][]): void {
  if (!sys.isMobile) return;
  // 摇杆：左下圆形区域，拖动驱动 In.joy
  const joy = uiNode(root, 'joy', 120, 120);
  joy.setPosition(-9999, -9999, 0); // 位置由下面的 Widget 决定
  const jw = joy.addComponent(Widget);
  jw.isAlignLeft = true; jw.left = 24;
  jw.isAlignBottom = true; jw.bottom = 24;
  jw.alignMode = Widget.AlignMode.ALWAYS;
  const g = joy.addComponent(Graphics);
  g.strokeColor = new Color(255, 255, 255, 64);
  g.lineWidth = 2;
  g.circle(0, 0, 60);
  g.stroke();
  g.fillColor = new Color(255, 255, 255, 77);
  g.circle(0, 0, 26);
  g.fill();
  const knob = uiNode(joy, 'knob', 52, 52);
  const kg = knob.addComponent(Graphics);
  kg.fillColor = new Color(255, 255, 255, 77);
  kg.circle(0, 0, 26);
  kg.fill();
  let touching = false;
  const setJoy = (e: EventTouch) => {
    const local = joy.getComponent(UITransform)!.convertToNodeSpaceAR(new Vec3(e.getUILocation().x, e.getUILocation().y, 0));
    let dx = local.x / 60, dy = local.y / 60;
    const l = Math.sqrt(dx * dx + dy * dy);
    if (l > 1) { dx /= l; dy /= l; }
    In.joy = { x: dx, y: dy };
    knob.setPosition(dx * 34, dy * 34, 0);
  };
  joy.on(Node.EventType.TOUCH_START, (e: EventTouch) => { touching = true; In.tapF = false; setJoy(e); e.propagationStopped = true; });
  joy.on(Node.EventType.TOUCH_MOVE, (e: EventTouch) => { if (touching) setJoy(e); e.propagationStopped = true; });
  const end = () => { touching = false; In.joy = null; knob.setPosition(0, 0, 0); };
  joy.on(Node.EventType.TOUCH_END, end);
  joy.on(Node.EventType.TOUCH_CANCEL, end);
  for (const [name, text] of pads) {
    const node = uiNode(root, 'pad-' + name, 64, 64);
    const w = node.addComponent(Widget);
    w.isAlignRight = true; w.right = 24;
    w.isAlignBottom = true; w.bottom = name === 'jump' ? 24 : 100;
    w.alignMode = Widget.AlignMode.ALWAYS;
    const sp = node.addComponent(Sprite);
    sp.type = Sprite.Type.SIMPLE;
    sp.sizeMode = Sprite.SizeMode.CUSTOM;
    sp.color = new Color(28, 43, 69, 153);
    const l = label(node, text, 22, '#eaf2ff', 'center');
    l.node.getComponent(UITransform)!.setContentSize(64, 64);
    node.on(Node.EventType.TOUCH_START, (e: EventTouch) => {
      In.pressedKeys[name] = true; In.pad[name] = true; In.tapF = false; e.propagationStopped = true;
    });
    const up = () => { delete In.pad[name]; };
    node.on(Node.EventType.TOUCH_END, up);
    node.on(Node.EventType.TOUCH_CANCEL, up);
  }
}

// ===== 音频 =====
let audioNode: Node | null = null;
export function playPath(path: string, volume: number, loop: boolean): void {
  resources.load(resPath(path), AudioClip, (_err, clip) => {
    if (!clip) return;
    if (!audioNode || !audioNode.isValid) {
      audioNode = new Node('RjAudio');
      director.getScene()!.addChild(audioNode);
    }
    const src = audioNode.addComponent(AudioSource);
    src.clip = clip;
    src.volume = Math.max(0, Math.min(1, volume ?? 1));
    src.loop = !!loop;
    src.play();
    if (!loop) {
      const timer = clip.getDuration() + 0.5;
      setTimeout(() => { if (src.isValid) src.destroy(); }, timer * 1000);
    }
  });
}
`;
