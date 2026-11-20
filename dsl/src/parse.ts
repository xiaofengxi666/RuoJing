// 语法分析：递归下降 → AST。`;` 与换行均为可选分隔符——
// 声明与语句的起始关键字无歧义，模型少写一个分号不至于多出一条修复往返。
// 出错时用恐慌模式跳到下一个语句边界继续，一次编译报告尽量多的诊断。
import type { AnimKey, Decl, EntityItem, Expr, Handler, HandlerEvent, Param, Shape, SourceFile, Stmt, TypeRef, UiItem } from "./ast.ts";
import type { Diagnostic } from "./diag.ts";
import { diag } from "./diag.ts";
import { lex } from "./lex.ts";
import type { Token } from "./lex.ts";

class ParseError extends Error {}

import { ANCHORS, ANIM_FLAGS, ANIM_TRACKS, ENTITY_ITEMS, FLAGS, TOP_LEVEL } from "./keywords.ts";

// 仅用于错误恢复同步：语句起始关键字集合比高亮用的小（else/in 不参与恢复点）
const STMT_KEYWORDS = new Set(["let", "if", "for", "return", "break", "continue"]);
const REPEAT_BODY = new Set(["spawn", "repeat"]);
const ELSE_IF_ALIASES = new Set(["elif", "elsif", "elseif"]);

export function parseSource(source: string, file: string, errors: Diagnostic[]): SourceFile {
  const tokens = lex(source, file, errors);
  return new Parser(tokens, errors).program();
}

class Parser {
  private i = 0;
  private tokens: Token[];
  private errors: Diagnostic[];
  constructor(tokens: Token[], errors: Diagnostic[]) { this.tokens = tokens; this.errors = errors; }

  private cur(): Token { return this.tokens[this.i]!; }
  private peek(k = 1): Token { return this.tokens[Math.min(this.i + k, this.tokens.length - 1)]!; }
  private get eof(): boolean { return this.cur().kind === "eof"; }

  private atPunct(p: string): boolean { const t = this.cur(); return t.kind === "punct" && t.image === p; }
  private atIdent(s?: string): boolean {
    const t = this.cur();
    return t.kind === "ident" && (s === undefined || t.image === s);
  }

  private next(): Token { return this.tokens[this.i++]!; }

  private eatPunct(p: string): boolean {
    if (this.atPunct(p)) { this.i++; return true; }
    return false;
  }

  private eatIdent(s: string): boolean {
    if (this.atIdent(s)) { this.i++; return true; }
    return false;
  }

  private expectPunct(p: string, what: string): Token {
    if (this.atPunct(p)) return this.next();
    throw this.fail(`此处应为 ${p}`, `在 ${what} 中补上 ${p}`);
  }

  private fail(message: string, hint?: string, t?: Token): ParseError {
    const tok = t ?? this.cur();
    this.errors.push(diag("RJD1100", message, tok, hint));
    return new ParseError(message);
  }

  private expectIdent(what: string): Token {
    if (this.cur().kind === "ident") return this.next();
    throw this.fail(`此处应为${what}`, undefined);
  }

  private pos(t: Token) { return { file: t.file, line: t.line, col: t.col }; }

  /** 跳过分隔符；`;` 只是可选分隔符，多处允许换行直接结束声明。 */
  private sep() {
    while (this.atPunct(";")) this.i++;
  }

  /** 块内恢复：报错构造吃掉自己所属的 `}`，外层结构不被多余的 } 顶坏。 */
  private skipBlock() {
    let depth = 0;
    while (!this.eof) {
      if (this.atPunct("{") || this.atPunct("(") || this.atPunct("[")) depth++;
      else if (this.atPunct("}") || this.atPunct(")") || this.atPunct("]")) {
        if (depth === 0) { this.i++; return; }
        depth--;
      }
      this.i++;
    }
  }

  /** 恐慌恢复：跳到下一个 `;`、`}` 或顶层声明关键字。 */
  private sync(keywords: Set<string>, keepClose = false) {
    let depth = 0;
    while (!this.eof) {
      if (depth === 0 && this.cur().kind === "ident" && keywords.has(this.cur().image)) return;
      if (this.atPunct("{") || this.atPunct("(") || this.atPunct("[")) depth++;
      else if (this.atPunct("}") || this.atPunct(")") || this.atPunct("]")) {
        if (depth === 0) { if (!(keepClose && this.atPunct("}"))) this.i++; return; }
        depth--;
      } else if (depth === 0 && this.atPunct(";")) { this.i++; return; }
      this.i++;
    }
  }

  program(): SourceFile {
    const file = this.tokens[0]?.file ?? "";
    const decls: Decl[] = [];
    this.sep();
    while (!this.eof) {
      const start = this.i;
      try {
        decls.push(this.decl());
      } catch (e) {
        if (!(e instanceof ParseError)) throw e;
        this.sync(TOP_LEVEL);
      }
      if (this.i === start) this.i++; // 防死循环兜底
      this.sep();
    }
    return { file, decls };
  }

  private decl(): Decl {
    const t = this.cur();
    if (t.kind !== "ident") throw this.fail("此处应为声明（game/entity/material/…）");
    switch (t.image) {
      case "game": return this.game(t);
      case "material": return this.material(t);
      case "state": return this.stateDecl(t);
      case "entity": case "prefab": return this.entity(t, t.image as "entity" | "prefab");
      case "spawn": return this.spawn(t);
      case "camera": return this.camera(t);
      case "light": return this.light(t);
      case "sky": return this.sky(t);
      case "ui": return this.ui(t);
      case "when": return this.when(t);
      case "fn": { this.next(); return this.fn(t, false); }
      case "extern": {
        this.next();
        if (!this.eatIdent("fn")) throw this.fail("extern 后应为 fn", "写为 extern fn 名字(参数): 返回类型");
        return this.fn(t, true);
      }
      case "audio": return this.audioDecl(t);
      case "enum": return this.enumDecl(t);
      case "repeat": return this.repeat(t);
      default:
        throw this.fail(`无法识别的声明 ${t.image}`, "顶层声明可用：game/material/state/enum/entity/prefab/spawn/repeat/camera/light/sky/ui/when/fn/extern/audio", t);
    }
  }

  private enumDecl(t: Token): Decl {
    this.next();
    const name = this.expectIdent("枚举名").image;
    this.expectPunct("{", "enum 声明");
    const members: { name: string; pos: { file: string; line: number; col: number } }[] = [];
    this.sep();
    while (!this.eof && !this.atPunct("}")) {
      const m = this.expectIdent("枚举成员名");
      members.push({ name: m.image, pos: this.pos(m) });
      this.sep();
      this.eatPunct(",");
      this.sep();
    }
    this.expectPunct("}", "enum 声明结尾");
    if (!members.length) throw this.fail("enum 至少需要一个成员", "写为 enum Phase { idle, chase }", t);
    return { kind: "enum", name, members, pos: this.pos(t) };
  }

  /** `repeat i in 0..4 { spawn … }`：编译期展开，体内只允许 spawn 与嵌套 repeat。 */
  private repeat(t: Token): Decl {
    this.next();
    const name = this.expectIdent("循环变量名").image;
    if (!this.eatIdent("in")) throw this.fail("repeat 需要 in", "写为 repeat i in 0..4 { spawn Coin at (i * 2, 0) }");
    const from = this.expr();
    this.expectPunct("..", "repeat 区间");
    const to = this.expr();
    this.expectPunct("{", "repeat 声明");
    const body: Decl[] = [];
    this.sep();
    while (!this.eof && !this.atPunct("}")) {
      const k = this.cur();
      try {
        if (this.atIdent("spawn")) body.push(this.spawn(k));
        else if (this.atIdent("repeat")) body.push(this.repeat(k));
        else throw this.fail("repeat 体内只能写 spawn 或嵌套 repeat", "运行时循环请在处理器里用 for i in 0..n { spawn(类型, 位置) }", k);
      } catch (e) {
        if (!(e instanceof ParseError)) throw e;
        // 恢复点限本块：下一个 spawn/repeat 或 repeat 自己的 }（留给下面 expectPunct）
        this.sync(REPEAT_BODY, true);
      }
      this.sep();
    }
    this.expectPunct("}", "repeat 声明结尾");
    return { kind: "repeat", name, from, to, body, pos: this.pos(t) };
  }

  private game(t: Token): Decl {
    this.next();
    const nameTok = this.cur();
    let name: string;
    if (nameTok.kind === "str" || nameTok.kind === "ident") { name = nameTok.image; this.next(); }
    else throw this.fail("game 后应为游戏名");
    // 游戏名只是显示标题。模型常照搬题目里的 collect-three，词法上它是 collect - three；
    // 紧挨着的连字符直接并入名字（各后端本来就会把名字转成合法标识符）。中间有空格的不算。
    if (nameTok.kind === "ident") {
      let end = nameTok.end;
      while (this.atPunct("-") && this.cur().offset === end
          && ["ident", "num"].includes(this.peek().kind) && this.peek().offset === this.cur().end) {
        this.next();
        const part = this.next();
        name += "-" + part.image;
        end = part.end;
      }
    }
    let dimension: "2d" | "3d";
    if (this.eatIdent("3d")) dimension = "3d";
    else if (this.eatIdent("2d")) dimension = "2d";
    else throw this.fail("game 需要维度：2d 或 3d", "写为 game 名字 3d");
    return { kind: "game", name, dimension, pos: this.pos(t) };
  }

  private material(t: Token): Decl {
    this.next();
    const name = this.expectIdent("材质名").image;
    this.expectPunct("{", "material 声明");
    const props: Param[] = [];
    while (!this.eof && !this.atPunct("}")) {
      const p = this.cur();
      if (p.kind !== "ident") throw this.fail("材质属性应为名字", "可用：color/metallic/roughness/emission/opacity/texture");
      this.next();
      props.push({ name: p.image, value: this.expr(), pos: this.pos(p) });
      this.sep();
    }
    this.expectPunct("}", "material 声明结尾");
    return { kind: "material", name, props, pos: this.pos(t) };
  }

  private typeRef(): TypeRef | undefined {
    if (!this.eatPunct(":")) return undefined;
    const t = this.cur();
    if (t.kind !== "ident") throw this.fail("类型名应为标识符", "类型：int/float/bool/string/vec2/vec3/color/entity 或实体名");
    this.next();
    return { name: t.image, pos: this.pos(t) };
  }

  private stateDecl(t: Token): Decl {
    this.next();
    const name = this.expectIdent("状态名").image;
    const type = this.typeRef();
    let init: Expr;
    if (this.eatPunct("=")) init = this.expr();
    else if (type) init = { kind: "ident", name: "__default", pos: this.pos(t) };
    else throw this.fail("state 需要初始值", "写为 state 分数: int = 0");
    return { kind: "state", name, ...(type ? { type } : {}), init, pos: this.pos(t) };
  }

  private entity(t: Token, kind: "entity" | "prefab"): Decl {
    this.next();
    const name = this.expectIdent(kind === "entity" ? "实体名" : "预制体名").image;
    this.expectPunct("{", `${kind} 声明`);
    const items: EntityItem[] = [];
    while (!this.eof && !this.atPunct("}")) {
      const start = this.i;
      try {
        items.push(this.entityItem());
      } catch (e) {
        if (!(e instanceof ParseError)) throw e;
        this.sync(ENTITY_ITEMS, true);
      }
      if (this.i === start) this.i++;
      this.sep();
    }
    this.expectPunct("}", `${kind} 声明结尾`);
    return { kind, name, items, pos: this.pos(t) };
  }

  private entityItem(): EntityItem {
    const t = this.cur();
    if (t.kind !== "ident") throw this.fail("实体成员应为 mesh/collider/prop/on/…");
    switch (t.image) {
      case "mesh": {
        this.next();
        const shape = this.shape();
        let material: string | undefined;
        const matParam = shape.params.find(p => p.name === "material");
        if (matParam && matParam.value.kind === "ident") {
          material = matParam.value.name;
          shape.params = shape.params.filter(p => p !== matParam);
        }
        if (this.eatIdent("material")) material = this.expectIdent("材质名").image;
        return { kind: "mesh", shape, ...(material ? { material } : {}), pos: this.pos(t) };
      }
      case "collider": {
        this.next();
        if (this.eatIdent("none")) return { kind: "collider", shape: null, trigger: false, pos: this.pos(t) };
        const shape = this.shape();
        let trigger = this.eatIdent("trigger");
        const trigParam = shape.params.find(p => p.name === "trigger");
        if (trigParam) {
          trigger = true;
          shape.params = shape.params.filter(p => p !== trigParam);
        }
        return { kind: "collider", shape, trigger, pos: this.pos(t) };
      }
      case "rigidbody": {
        this.next();
        return { kind: "rigidbody", options: this.optionBlock(new Set(["mass", "kinematic", "freezeRotation", "gravity"])), pos: this.pos(t) };
      }
      case "prop": {
        this.next();
        const name = this.expectIdent("属性名").image;
        const type = this.typeRef();
        this.expectPunct("=", "prop 声明");
        const init = this.expr();
        return { kind: "prop", name, ...(type ? { type } : {}), init, pos: this.pos(t) };
      }
      case "at": {
        this.next();
        return { kind: "at", value: this.expr(), pos: this.pos(t) };
      }
      case "rotate": {
        this.next();
        return { kind: "rotate", value: this.expr(), pos: this.pos(t) };
      }
      case "scale": {
        this.next();
        return { kind: "scale", value: this.expr(), pos: this.pos(t) };
      }
      case "tag": {
        this.next();
        // tag "hero" 与 tag hero 等价；引号里只允许标识符形式，保证各后端生成同一个标签
        const quoted = this.cur();
        if (quoted.kind === "str") {
          if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(quoted.image)) throw this.fail(`标签 ${JSON.stringify(quoted.image)} 不是标识符`, "标签用字母、数字和下划线，例如 tag hero");
          this.next();
          return { kind: "tag", name: quoted.image, pos: this.pos(t) };
        }
        return { kind: "tag", name: this.expectIdent("标签名").image, pos: this.pos(t) };
      }
      case "audio": {
        this.next();
        const p = this.cur();
        if (p.kind !== "str") throw this.fail("audio 后应为音频文件路径字符串");
        this.next();
        const options = this.optionList(new Set(["loop", "volume"]));
        const loopOpt = options.find(o => o.name === "loop");
        const volOpt = options.find(o => o.name === "volume");
        return {
          kind: "audio", name: p.image, loop: !!loopOpt,
          ...(volOpt ? { volume: volOpt.value } : {}), pos: this.pos(t),
        };
      }
      case "on": {
        this.next();
        return { kind: "handler", handler: this.handler(t), pos: this.pos(t) };
      }
      case "child": {
        // 相对变换必须写在花括号里：裸写的 at/rotate/scale 属于外层实体自己
        this.next();
        let entity = this.expectIdent("子实体的类型名").image;
        let name: string | undefined;
        // `child gun: Turret`：具名，父实体的处理器里可以用 gun 引用它
        if (this.eatPunct(":")) { name = entity; entity = this.expectIdent("子实体的类型名").image; }
        const options = this.atPunct("{") ? this.optionBlock(new Set(["at", "rotate", "scale"])) : [];
        return { kind: "child", ...(name ? { name } : {}), entity, options, pos: this.pos(t) };
      }
      case "anim": return this.anim(t);
      default:
        throw this.fail(`无法识别的实体成员 ${t.image}`, "实体成员可用：mesh/collider/rigidbody/prop/at/rotate/scale/tag/audio/child/anim/on", t);
    }
  }

  /** `anim 名 [loop|pingpong] [auto] [ease] { key 秒 { position … rotation … scale … color … } … }` */
  private anim(t: Token): EntityItem {
    this.next();
    const name = this.expectIdent("动画名").image;
    const flags: string[] = [];
    while (this.atIdent() && ANIM_FLAGS.has(this.cur().image)) flags.push(this.next().image);
    this.expectPunct("{", "anim 声明");
    const keys: AnimKey[] = [];
    this.sep();
    while (!this.eof && !this.atPunct("}")) {
      const k = this.cur();
      if (!this.eatIdent("key")) throw this.fail("anim 体内应为 key 关键帧", "写为 key 0.5 { position (0, 1, 0) scale 1.2 }", k);
      const time = this.expr();
      this.expectPunct("{", "key 关键帧");
      const tracks: Param[] = [];
      try {
        this.sep();
        while (!this.eof && !this.atPunct("}")) {
          const p = this.cur();
          if (p.kind !== "ident" || !ANIM_TRACKS.has(p.image)) {
            throw this.fail(`无法识别的动画轨道 ${p.image}`, "轨道：position/rotation/scale/color", p);
          }
          this.next();
          tracks.push({ name: p.image, value: this.expr(), pos: this.pos(p) });
          this.sep();
          this.eatPunct(",");
          this.sep();
        }
        this.expectPunct("}", "key 关键帧结尾");
      } catch (e) {
        if (!(e instanceof ParseError)) throw e;
        this.skipBlock();   // 吃掉本 key 的 }，坏关键帧降级为无轨道，不连累外层
      }
      keys.push({ time, tracks, pos: this.pos(k) });
      this.sep();
    }
    this.expectPunct("}", "anim 声明结尾");
    return { kind: "anim", name, flags, keys, pos: this.pos(t) };
  }

  /** `名 值` / 裸旗标 的参数列；遇到不属于本构造器的关键字集合即停止。 */
  private optionList(allowed: Set<string>): Param[] {
    const params: Param[] = [];
    while (this.atIdent() && allowed.has(this.cur().image)) {
      params.push(this.optionParam(allowed));
    }
    return params;
  }

  private optionParam(_allowed: Set<string>): Param {
    const p = this.next();
    if (FLAGS.has(p.image) && (this.eof || this.atPunct(";") || this.atPunct("}")
        || this.atPunct(")") || this.atIdent())) {
      return { name: p.image, value: { kind: "bool", value: true, pos: this.pos(p) }, pos: this.pos(p) };
    }
    return { name: p.image, value: this.expr(), pos: this.pos(p) };
  }

  /** `{ 名 值 … }` 参数块；也兼容不带花括号的裸参数列。 */
  private optionBlock(allowed: Set<string>): Param[] {
    if (this.eatPunct("{")) {
      const params: Param[] = [];
      while (!this.eof && !this.atPunct("}")) {
        try {
          if (!this.atIdent()) throw this.fail("参数名应为标识符");
          if (!allowed.has(this.cur().image)) {
            throw this.fail(`无法识别的参数 ${this.cur().image}`, `可用：${[...allowed].join("/")}`);
          }
          params.push(this.optionParam(allowed));
        } catch (e) {
          if (!(e instanceof ParseError)) throw e;
          // 跳到下一个可用参数名或本块的 }；} 留给下面 expectPunct
          this.sync(allowed, true);
          if (!this.atIdent() || !allowed.has(this.cur().image)) break;
        }
        this.sep();
        this.eatPunct(",");
        this.sep();
      }
      this.expectPunct("}", "参数块结尾");
      return params;
    }
    return this.optionList(allowed);
  }

  private shape(): Shape {
    const t = this.cur();
    if (t.kind !== "ident") throw this.fail("此处应为形状名", "形状：box/sphere/capsule/cylinder/plane/cone/torus/model/sprite");
    this.next();
    const shape = t.image;
    const params: Param[] = [];
    if (this.eatPunct("{")) {
      // `box { width 1 height 2 }` / `capsule { radius 0.5 trigger }`
      while (!this.eof && !this.atPunct("}")) {
        if (!this.atIdent()) throw this.fail("形状参数名应为标识符");
        const p = this.next();
        if (FLAGS.has(p.image) && (this.eof || this.atPunct("}") || this.atPunct(",") || this.atIdent())) {
          params.push({ name: p.image, value: { kind: "bool", value: true, pos: this.pos(p) }, pos: this.pos(p) });
        } else {
          params.push({ name: p.image, value: this.expr(), pos: this.pos(p) });
        }
        this.sep();
        this.eatPunct(",");
        this.sep();
      }
      this.expectPunct("}", `${shape} 参数块结尾`);
    } else if (this.eatPunct("(")) {
      this.sep();
      while (!this.eof && !this.atPunct(")")) {
        const start = this.i;
        const t = this.cur();
        const p = this.peek();
        // 命名参数 `radius 0.5`：ident 后紧跟值（而非 `(`/` ,`/`)`，那是 dir(...) 调用或旗标）。
        const named = t.kind === "ident"
          && !(p.kind === "punct" && (p.image === "(" || p.image === "," || p.image === ")"))
          && p.kind !== "eof";
        if (named) {
          this.next();
          params.push({ name: t.image, value: this.expr(), pos: this.pos(t) });
        } else {
          params.push({ name: "", value: this.expr(), pos: this.pos(t) });
        }
        this.sep();
        this.eatPunct(",");
        this.sep();
        if (this.i === start) break;
      }
      this.expectPunct(")", `${shape} 参数表`);
    }
    return { shape, params, pos: this.pos(t) };
  }

  private handler(t: Token): Handler {
    const e = this.cur();
    let event: HandlerEvent;
    if (this.eatIdent("start")) event = { kind: "start", pos: this.pos(e) };
    else if (this.eatIdent("update")) event = { kind: "update", pos: this.pos(e) };
    else if (this.eatIdent("collide") || this.eatIdent("trigger")) {
      const kind = this.tokens[this.i - 1]!.image as "collide" | "trigger";
      this.expectPunct("(", `on ${kind} 事件`);
      const param = this.expectIdent("碰撞参数名").image;
      const type = this.typeRef();
      this.expectPunct(")", `on ${kind} 事件`);
      event = { kind, param, ...(type ? { type } : {}), pos: this.pos(e) };
    } else if (this.eatIdent("timer")) {
      this.expectPunct("(", "on timer 事件");
      const interval = this.expr();
      this.expectPunct(")", "on timer 事件");
      event = { kind: "timer", interval, pos: this.pos(e) };
    } else if (this.eatIdent("input")) {
      this.expectPunct("(", "on input 事件");
      const s = this.cur();
      if (s.kind !== "str") throw this.fail("on input 需要输入名字符串", "写为 on input(\"jump\")");
      this.next();
      this.expectPunct(")", "on input 事件");
      event = { kind: "input", input: s.image, pos: this.pos(e) };
    } else {
      throw this.fail("on 后应为事件名", "事件：start/update/collide(other: 类型)/trigger/timer(秒)/input(\"名字\")", e);
    }
    const body = this.block();
    return { event, body, pos: this.pos(t) };
  }

  private spawn(t: Token): Decl {
    this.next();
    const entity = this.expectIdent("实体或预制体名").image;
    let at: Expr | undefined;
    let scatter: { count: Expr; area: Expr; avoid: { entity: string; dist?: Expr }[] } | undefined;
    if (this.eatIdent("at")) at = this.expr();
    if (this.eatIdent("scatter")) {
      if (this.eatPunct("{")) {
        // `scatter { count 9 area (-9,0,-9) to (9,0,9) avoid Player 1.5 }`
        let count: Expr | undefined;
        let area: Expr | undefined;
        const avoid: { entity: string; dist?: Expr }[] = [];
        while (!this.eof && !this.atPunct("}")) {
          const k = this.cur();
          if (this.eatIdent("count")) { count = this.expr(); }
          else if (this.eatIdent("area")) {
            const lo = this.expr();
            if (!this.eatIdent("to")) throw this.fail("area 需要 `to` 连接两个角点", "写为 area (-9,0,-9) to (9,0,9)");
            const hi = this.expr();
            area = { kind: "call", callee: { kind: "ident", name: "box", pos: this.pos(k) }, args: [lo, hi], pos: this.pos(k) };
          } else if (this.eatIdent("avoid")) {
            const n = this.expectIdent("回避的实体名").image;
            const dist = this.cur().kind === "num" ? this.expr() : undefined;
            avoid.push(dist ? { entity: n, dist } : { entity: n });
          } else {
            throw this.fail("scatter 参数应为 count/area/avoid", "写为 scatter { count 8 area a to b avoid Player 1.5 }", k);
          }
          this.sep();
          this.eatPunct(",");
          this.sep();
        }
        this.expectPunct("}", "scatter 参数块结尾");
        if (!count || !area) throw this.fail("scatter 需要 count 与 area", "写为 scatter { count 8 area (-8,0,-8) to (8,0,8) }", t);
        scatter = { count, area, avoid };
      } else {
        // 旧写法：`scatter 8 in box((-8,0,-8),(8,0,8))`
        const count = this.expr();
        if (!this.eatIdent("in")) throw this.fail("scatter 后应为 in 区域或 { 参数块 }", "写为 spawn Coin scatter { count 8 area (-8,0,-8) to (8,0,8) }");
        scatter = { count, area: this.expr(), avoid: [] };
      }
    }
    if (!at && !scatter) at = { kind: "vec", items: [
      { kind: "num", value: 0, pos: this.pos(t) },
      { kind: "num", value: 0, pos: this.pos(t) },
      { kind: "num", value: 0, pos: this.pos(t) }], pos: this.pos(t) };
    return { kind: "spawn", entity, ...(at ? { at } : {}), ...(scatter ? { scatter } : {}), pos: this.pos(t) };
  }

  private camera(t: Token): Decl {
    this.next();
    if (this.eatIdent("follow")) {
      let target: string | undefined;
      const CAM_OPTS = new Set(["target", "height", "distance", "lerp", "ahead"]);
      const options = this.atPunct("{")
        ? this.optionBlock(CAM_OPTS)
        : ((target = this.expectIdent("跟随目标实体名").image), this.optionList(CAM_OPTS));
      const tp = options.find(o => o.name === "target");
      if (tp && tp.value.kind === "ident") {
        target = tp.value.name;
        options.splice(options.indexOf(tp), 1);
      }
      if (!target) throw this.fail("follow 相机需要 target 实体名", "写为 camera follow { target Player height 7 distance 10 }");
      return { kind: "camera", mode: "follow", target, options, pos: this.pos(t) };
    }
    if (this.eatIdent("fixed")) {
      let at: Expr | undefined, look: Expr | undefined;
      const options = this.optionBlock(new Set(["at", "look", "fov"]));
      const ap = options.find(o => o.name === "at");
      const lp = options.find(o => o.name === "look");
      if (ap) { at = ap.value; options.splice(options.indexOf(ap), 1); }
      if (lp) { look = lp.value; options.splice(options.indexOf(lp), 1); }
      return { kind: "camera", mode: "fixed", ...(at ? { at } : {}), ...(look ? { look } : {}), options, pos: this.pos(t) };
    }
    throw this.fail("camera 后应为 follow 或 fixed", "写为 camera follow Player height 7 distance 10 或 camera fixed at (0,8,12) look (0,0,0)");
  }

  private light(t: Token): Decl {
    this.next();
    // directional / dir 是其他引擎里平行光的叫法，与 sun 相同
    if (this.atIdent("directional") || this.atIdent("dir")) this.tokens[this.i] = { ...this.cur(), image: "sun" };
    if (!this.atIdent("ambient") && !this.atIdent("sun") && !this.atIdent("point")) {
      throw this.fail("light 后应为 ambient/sun/point", "写为 light sun dir(5,10,4) intensity 2 shadow");
    }
    const light = this.next().image as "ambient" | "sun" | "point";
    const params: Param[] = [];
    if (this.cur().kind === "num") {
      const t2 = this.cur();
      params.push({ name: "intensity", value: this.expr(), pos: this.pos(t2) });
    }
    params.push(...this.optionBlock(new Set(["intensity", "color", "dir", "at", "range", "shadow"])));
    return { kind: "light", light, params, pos: this.pos(t) };
  }

  private sky(t: Token): Decl {
    this.next();
    if (this.atPunct("{") || this.atIdent("color") || this.atIdent("fog")) {
      const params = this.optionBlock(new Set(["color", "fog", "horizon"]));
      return { kind: "sky", params, pos: this.pos(t) };
    }
    const color = this.expr();
    const params = this.optionList(new Set(["fog", "horizon"]));
    return { kind: "sky", color, params, pos: this.pos(t) };
  }

  private ui(t: Token): Decl {
    this.next();
    this.expectPunct("{", "ui 声明");
    const items: UiItem[] = [];
    while (!this.eof && !this.atPunct("}")) {
      const start = this.i;
      try {
        items.push(this.uiItem());
      } catch (e) {
        if (!(e instanceof ParseError)) throw e;
        this.sync(new Set(["text", "button", "bar"]), true);
      }
      if (this.i === start) this.i++;
      this.sep();
    }
    this.expectPunct("}", "ui 声明结尾");
    return { kind: "ui", items, pos: this.pos(t) };
  }

  private uiAt(): string | Expr | undefined {
    if (!this.eatIdent("at")) return undefined;
    const t = this.cur();
    if (t.kind === "ident" && ANCHORS.has(t.image)) { this.next(); return t.image; }
    return this.expr();
  }

  private uiItem(): UiItem {
    const t = this.cur();
    if (t.kind !== "ident") throw this.fail("ui 成员应为 text/button/bar");
    if (t.image === "text" || t.image === "bar") {
      this.next();
      let text = "";
      let bind: Expr | undefined;
      if (t.image === "text") {
        const s = this.cur();
        if (s.kind !== "str") throw this.fail("text 后应为显示字符串", "写为 text \"得分: {score}\" at topLeft");
        text = s.image; this.next();
      } else {
        bind = this.expr();
      }
      const at = this.uiAt();
      const options = this.optionList(new Set(["size", "color", "width", "align"]));
      const base = { at: at ?? "topLeft", options, pos: this.pos(t) };
      return t.image === "text" ? { kind: "text", text, ...base } : { kind: "bar", bind: bind!, ...base };
    }
    if (t.image === "button") {
      this.next();
      const s = this.cur();
      if (s.kind !== "str") throw this.fail("button 后应为按钮文本");
      this.next();
      const at = this.uiAt();
      // `on press` 可省略：`button "重开" at center { restart() }`
      if (this.eatIdent("on")) this.eatIdent("press");
      return { kind: "button", text: s.image, at: at ?? "center", body: this.block(), pos: this.pos(t) };
    }
    if (t.image === "if" || t.image === "when") {
      throw this.fail(`ui 里不能写 ${t.image}`, "结算界面由 end(win|lose, \"文字\") 自动显示，自带重开按钮 #rjovb，删掉这段；要显示变化的值用 text \"{表达式}\"", t);
    }
    throw this.fail(`无法识别的 ui 成员 ${t.image}`, "ui 成员：text/button/bar", t);
  }

  private when(t: Token): Decl {
    this.next();
    const paren = this.eatPunct("(");
    const cond = this.expr();
    if (paren) this.expectPunct(")", "when 条件");
    return { kind: "when", cond, body: this.block(), pos: this.pos(t) };
  }

  private typedParams(): { name: string; type?: TypeRef }[] {
    const params: { name: string; type?: TypeRef }[] = [];
    if (this.eatPunct("(")) {
      while (!this.eof && !this.atPunct(")")) {
        const name = this.expectIdent("参数名").image;
        const type = this.typeRef();
        params.push(type ? { name, type } : { name });
        this.eatPunct(",");
      }
      this.expectPunct(")", "参数表");
    }
    return params;
  }

  private fn(t: Token, isExtern: boolean): Decl {
    const name = this.expectIdent("函数名").image;
    const params = this.typedParams();
    const ret = this.typeRef();
    if (isExtern) return { kind: "extern", name, params, ...(ret ? { ret } : {}), pos: this.pos(t) };
    const body = this.block();
    return { kind: "fn", name, params, ...(ret ? { ret } : {}), body, pos: this.pos(t) };
  }

  private audioDecl(t: Token): Decl {
    this.next();
    const name = this.expectIdent("音频名").image;
    const p = this.cur();
    if (p.kind !== "str") throw this.fail("audio 后应为文件路径字符串");
    this.next();
    const options = this.optionList(new Set(["volume", "loop"]));
    return { kind: "audio", name, path: p.image, options, pos: this.pos(t) };
  }

  // ---- 语句 ----

  private block(): Stmt[] {
    this.expectPunct("{", "代码块");
    const body: Stmt[] = [];
    this.sep();
    while (!this.eof && !this.atPunct("}")) {
      const start = this.i;
      try {
        body.push(this.stmt());
      } catch (e) {
        if (!(e instanceof ParseError)) throw e;
        this.sync(STMT_KEYWORDS, true);
      }
      if (this.i === start) this.i++;
      this.sep();
    }
    this.expectPunct("}", "代码块结尾");
    return body;
  }

  private stmt(): Stmt {
    const t = this.cur();
    if (t.kind === "ident") {
      switch (t.image) {
        case "let": {
          this.next();
          const name = this.expectIdent("变量名").image;
          const type = this.typeRef();
          this.expectPunct("=", "let 声明");
          const init = this.expr();
          return { kind: "let", name, ...(type ? { type } : {}), init, pos: this.pos(t) };
        }
        case "if": return this.ifStmt(t);
        case "for": return this.forStmt(t);
        case "return": {
          this.next();
          if (this.atPunct("}") || this.atPunct(";") || this.eof) return { kind: "return", pos: this.pos(t) };
          return { kind: "return", value: this.expr(), pos: this.pos(t) };
        }
        case "break": this.next(); return { kind: "break", pos: this.pos(t) };
        case "continue": this.next(); return { kind: "continue", pos: this.pos(t) };
      }
    }
    const expr = this.expr();
    const assignOps = ["=", "+=", "-=", "*=", "/=", "%="];
    for (const op of assignOps) {
      if (this.atPunct(op)) {
        this.next();
        return { kind: "assign", target: expr, op, value: this.expr(), pos: this.pos(t) };
      }
    }
    return { kind: "expr", expr, pos: this.pos(t) };
  }

  private ifStmt(t: Token): Stmt {
    this.next();
    const paren = this.eatPunct("(");
    const cond = this.expr();
    if (paren) this.expectPunct(")", "if 条件");
    const then = this.block();
    let elseBody: Stmt[] = [];
    this.sep();
    const alias = this.cur();
    if (alias.kind === "ident" && ELSE_IF_ALIASES.has(alias.image)) {
      // Python/Ruby 等语言的写法：报一条错误，再按 else if 继续解析，后面的分支照常检查
      this.fail(`不支持 ${alias.image}`, "写成 else if 条件 { … }", alias);
      elseBody = [this.ifStmt(alias)];
    } else if (this.eatIdent("else")) {
      if (this.atIdent("if")) elseBody = [this.ifStmt(this.cur())];
      else elseBody = this.block();
    }
    return { kind: "if", cond, then, else: elseBody, pos: this.pos(t) };
  }

  private forStmt(t: Token): Stmt {
    this.next();
    const paren = this.eatPunct("(");
    this.eatIdent("let");
    const name = this.expectIdent("循环变量名").image;
    if (!this.eatIdent("in")) throw this.fail("for 需要 in", "写为 for i in 0..8 { … }");
    const from = this.expr();
    this.expectPunct("..", "for 区间");
    const to = this.expr();
    if (paren) this.expectPunct(")", "for 语句");
    return { kind: "for", name, from, to, body: this.block(), pos: this.pos(t) };
  }

  // ---- 表达式（优先级递增）----

  expr(): Expr { return this.or(); }

  private binary(next: () => Expr, ops: string[]): Expr {
    let left = next();
    while (this.cur().kind === "punct" && ops.includes(this.cur().image)) {
      const op = this.next();
      const right = next();
      left = { kind: "binary", op: op.image, left, right, pos: this.pos(op) };
    }
    return left;
  }

  private or(): Expr { return this.binary(() => this.and(), ["||"]); }
  private and(): Expr { return this.binary(() => this.eq(), ["&&"]); }
  private eq(): Expr { return this.binary(() => this.rel(), ["==", "!="]); }
  private rel(): Expr { return this.binary(() => this.add(), ["<", "<=", ">", ">="]); }
  private add(): Expr { return this.binary(() => this.mul(), ["+", "-"]); }
  private mul(): Expr { return this.binary(() => this.unary(), ["*", "/", "%"]); }

  private unary(): Expr {
    const t = this.cur();
    if (t.kind === "punct" && (t.image === "!" || t.image === "-" || t.image === "+")) {
      this.next();
      return { kind: "unary", op: t.image, arg: this.unary(), pos: this.pos(t) };
    }
    return this.postfix();
  }

  private postfix(): Expr {
    let expr = this.primary();
    while (true) {
      if (this.atPunct(".")) {
        const dot = this.next();
        const name = this.expectIdent("成员名").image;
        expr = { kind: "member", obj: expr, name, pos: this.pos(dot) };
      } else if (this.atPunct("(")) {
        const open = this.next();
        const args: Expr[] = [];
        this.sep();
        while (!this.eof && !this.atPunct(")")) {
          args.push(this.expr());
          this.sep();
          if (!this.eatPunct(",")) break;
          this.sep();
        }
        this.expectPunct(")", "调用参数表");
        expr = { kind: "call", callee: expr, args, pos: this.pos(open) };
      } else return expr;
    }
  }

  private primary(): Expr {
    const t = this.cur();
    switch (t.kind) {
      case "num": {
        this.next();
        const value = Number(t.image);
        if (!Number.isFinite(value)) throw this.fail(`无效数字 ${t.image}`, undefined, t);
        return { kind: "num", value, pos: this.pos(t) };
      }
      case "str": this.next(); return { kind: "str", value: t.image, pos: this.pos(t) };
      case "color": this.next(); return { kind: "color", value: t.image, pos: this.pos(t) };
      case "ident": this.next(); return { kind: "ident", name: t.image, pos: this.pos(t) };
      case "punct":
        if (t.image === "(") {
          this.next();
          const first = this.expr();
          if (this.eatPunct(",")) {
            const items = [first, this.expr()];
            while (this.eatPunct(",")) items.push(this.expr());
            this.expectPunct(")", "向量字面量");
            if (items.length > 3) throw this.fail("向量最多 3 个分量", "用 (x, y) 或 (x, y, z)");
            return { kind: "vec", items, pos: this.pos(t) };
          }
          this.expectPunct(")", "括号表达式");
          return first;
        }
    }
    throw this.fail("此处应为表达式", undefined, t);
  }
}

/** 解析独立表达式（UI 插值等片段复用），失败返回 undefined 并已记录诊断。 */
export function parseExprTokens(tokens: Token[], errors: Diagnostic[]): Expr | undefined {
  const parser = new Parser(tokens, errors);
  try {
    const e = parser.expr();
    return e;
  } catch (err) {
    if (err instanceof ParseError) return undefined;
    throw err;
  }
}
