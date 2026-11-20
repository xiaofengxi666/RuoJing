// AST 节点定义。仅使用可擦除的 TypeScript 语法（interface / type union），
// 使 Node 24 能直接以类型擦除方式运行本包，Monaco 侧也能原样 import。
import type { Pos } from "./diag.ts";

export type Node = { pos: Pos };

// ---- 表达式 ----

export type Expr =
  | (Node & { kind: "num"; value: number })
  | (Node & { kind: "str"; value: string })
  | (Node & { kind: "bool"; value: boolean })
  | (Node & { kind: "color"; value: string })
  | (Node & { kind: "ident"; name: string })
  | (Node & { kind: "vec"; items: Expr[] })          // (x, y) / (x, y, z) 字面量
  | (Node & { kind: "unary"; op: string; arg: Expr })
  | (Node & { kind: "binary"; op: string; left: Expr; right: Expr })
  | (Node & { kind: "member"; obj: Expr; name: string })
  | (Node & { kind: "call"; callee: Expr; args: Expr[] });

// ---- 语句 ----

export type Stmt =
  | (Node & { kind: "let"; name: string; type?: TypeRef; init: Expr })
  | (Node & { kind: "assign"; target: Expr; op: string; value: Expr })
  | (Node & { kind: "if"; cond: Expr; then: Stmt[]; else: Stmt[] })
  | (Node & { kind: "for"; name: string; from: Expr; to: Expr; body: Stmt[] })
  | (Node & { kind: "return"; value?: Expr })
  | (Node & { kind: "break" })
  | (Node & { kind: "continue" })
  | (Node & { kind: "expr"; expr: Expr });

export type TypeRef = Node & { name: string };

// ---- 声明 ----

export type Param = Node & { name: string; value: Expr };

export type Shape = Node & {
  shape: string;                 // box/sphere/capsule/cylinder/plane/cone/torus/model/sprite
  params: Param[];
};

export type HandlerEvent =
  | (Node & { kind: "start" })
  | (Node & { kind: "update" })
  | (Node & { kind: "collide"; param: string; type?: TypeRef })
  | (Node & { kind: "trigger"; param: string; type?: TypeRef })
  | (Node & { kind: "timer"; interval: Expr })
  | (Node & { kind: "input"; input: string });

export type Handler = Node & { event: HandlerEvent; body: Stmt[] };

// 关键帧：time 为秒，tracks 为 position/rotation/scale/color 的取值
export type AnimKey = Node & { time: Expr; tracks: Param[] };

export type EntityItem =
  | (Node & { kind: "mesh"; shape: Shape; material?: string })
  | (Node & { kind: "collider"; shape: Shape | null; trigger: boolean })
  | (Node & { kind: "rigidbody"; options: Param[] })      // mass/kinematic/freezeRotation/gravity
  | (Node & { kind: "prop"; name: string; type?: TypeRef; init: Expr })
  | (Node & { kind: "at"; value: Expr })
  | (Node & { kind: "rotate"; value: Expr })
  | (Node & { kind: "scale"; value: Expr })
  | (Node & { kind: "tag"; name: string })
  | (Node & { kind: "audio"; name: string; loop: boolean; volume?: Expr })
  | (Node & { kind: "handler"; handler: Handler })
  // name 可省：`child gun: Turret { at … }` 让父实体的处理器能用 gun 引用它；at/rotate/scale 相对父实体
  | (Node & { kind: "child"; name?: string; entity: string; options: Param[] })
  | (Node & { kind: "anim"; name: string; flags: string[]; keys: AnimKey[] });   // loop/pingpong/auto/ease

export type Decl =
  | (Node & { kind: "game"; name: string; dimension: "2d" | "3d" })
  | (Node & { kind: "material"; name: string; props: Param[] })
  | (Node & { kind: "state"; name: string; type?: TypeRef; init: Expr })
  | (Node & { kind: "entity"; name: string; items: EntityItem[] })
  | (Node & { kind: "prefab"; name: string; items: EntityItem[] })
  | (Node & { kind: "spawn"; entity: string; at?: Expr; scatter?: { count: Expr; area: Expr; avoid: { entity: string; dist?: Expr }[] } })
  | (Node & { kind: "camera"; mode: "follow" | "fixed"; target?: string; at?: Expr; look?: Expr; options: Param[] })
  | (Node & { kind: "light"; light: "ambient" | "sun" | "point"; params: Param[] })
  | (Node & { kind: "sky"; color?: Expr; params: Param[] })
  | (Node & { kind: "ui"; items: UiItem[] })
  | (Node & { kind: "when"; cond: Expr; body: Stmt[] })
  | (Node & { kind: "fn"; name: string; params: { name: string; type?: TypeRef }[]; ret?: TypeRef; body: Stmt[] })
  | (Node & { kind: "extern"; name: string; params: { name: string; type?: TypeRef }[]; ret?: TypeRef })
  | (Node & { kind: "audio"; name: string; path: string; options: Param[] })
  | (Node & { kind: "enum"; name: string; members: { name: string; pos: Pos }[] })
  // 编译期展开的循环：body 只含 spawn 与嵌套 repeat
  | (Node & { kind: "repeat"; name: string; from: Expr; to: Expr; body: Decl[] });

export type UiItem =
  // parts 由检查器填入：文本按 {表达式} 切开后的片段，表达式已做过类型推导，各后端直接使用
  | (Node & { kind: "text"; text: string; at: string | Expr; options: Param[]; parts?: (string | Expr)[] })
  | (Node & { kind: "button"; text: string; at: string | Expr; body: Stmt[] })
  | (Node & { kind: "bar"; bind: Expr; at: string | Expr; options: Param[] });

export type SourceFile = { file: string; decls: Decl[] };
