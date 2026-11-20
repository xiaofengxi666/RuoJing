// A deliberately restricted TypeScript front end. Nothing is evaluated while compiling.
// Both syntaxes lower into the same checked AST, IR, and engine emitters.
import ts from "typescript";
import type { AnimKey, Decl, EntityItem, Expr, Param, Shape, SourceFile, Stmt, TypeRef, UiItem } from "./ast.ts";
import type { Diagnostic, Pos } from "./diag.ts";
import { diag } from "./diag.ts";
import { ANIM_FLAGS, ANIM_TRACKS } from "./keywords.ts";

export function parseTypeScript(source: string, file: string, diagnostics: Diagnostic[]): SourceFile {
  const sf = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS);
  const pos = (node: ts.Node): Pos => {
    const point = sf.getLineAndCharacterOfPosition(node.getStart(sf));
    return { file, line: point.line + 1, col: point.character + 1 };
  };
  const fail = (node: ts.Node, message: string): never => {
    diagnostics.push(diag("RJD1201", message, pos(node), "Use the documented .rj.ts subset"));
    throw new Error("unsupported TypeScript syntax");
  };
  const name = (node: ts.Node | undefined): string => {
    if (node && (ts.isIdentifier(node) || ts.isStringLiteral(node))) return node.text;
    return fail(node ?? sf, "Expected a literal name");
  };
  const type = (node: ts.TypeNode | undefined): TypeRef | undefined => {
    if (!node) return undefined;
    const aliases: Record<string, string> = { number: "float", boolean: "bool", Vec2: "vec2", Vec3: "vec3", Entity: "entity" };
    const text = node.getText(sf);
    if (!/^[\p{L}_][\p{L}\p{N}_]*$/u.test(text)) return fail(node, "Generic and structural types are not supported");
    return { name: aliases[text] ?? text, pos: pos(node) };
  };
  const expr = (node: ts.Expression): Expr => {
    const p = { pos: pos(node) };
    if (ts.isParenthesizedExpression(node)) return expr(node.expression);
    if (ts.isNumericLiteral(node)) return { ...p, kind: "num", value: Number(node.text) };
    if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
      return /^#(?:[\da-f]{3}|[\da-f]{6})$/i.test(node.text)
        ? { ...p, kind: "color", value: node.text } : { ...p, kind: "str", value: node.text };
    }
    if (node.kind === ts.SyntaxKind.TrueKeyword || node.kind === ts.SyntaxKind.FalseKeyword) return { ...p, kind: "bool", value: node.kind === ts.SyntaxKind.TrueKeyword };
    if (node.kind === ts.SyntaxKind.NullKeyword) return { ...p, kind: "ident", name: "none" };
    if (node.kind === ts.SyntaxKind.ThisKeyword) return { ...p, kind: "ident", name: "self" };
    if (ts.isIdentifier(node)) return { ...p, kind: "ident", name: node.text };
    if (ts.isPropertyAccessExpression(node)) return { ...p, kind: "member", obj: expr(node.expression), name: node.name.text };
    if (ts.isCallExpression(node) && !node.typeArguments) return { ...p, kind: "call", callee: expr(node.expression), args: node.arguments.map(expr) };
    if (ts.isPrefixUnaryExpression(node) && [ts.SyntaxKind.MinusToken, ts.SyntaxKind.PlusToken, ts.SyntaxKind.ExclamationToken].includes(node.operator)) {
      return { ...p, kind: "unary", op: ts.tokenToString(node.operator)!, arg: expr(node.operand) };
    }
    if (ts.isBinaryExpression(node)) {
      const op = ts.tokenToString(node.operatorToken.kind)!;
      if (!["+", "-", "*", "/", "%", "==", "!=", "===", "!==", "<", ">", "<=", ">=", "&&", "||"].includes(op)) return fail(node, "Assignment is only allowed as a statement");
      return { ...p, kind: "binary", op: op === "===" ? "==" : op === "!==" ? "!=" : op, left: expr(node.left), right: expr(node.right) };
    }
    return fail(node, "Expression is outside the TypeScript subset");
  };
  const block = (node: ts.ConciseBody | ts.Statement): Stmt[] => {
    if (ts.isBlock(node)) return node.statements.flatMap(stmt);
    if (ts.isExpression(node)) return [{ kind: "expr", expr: expr(node), pos: pos(node) }];
    return stmt(node);
  };
  const stmt = (node: ts.Statement): Stmt[] => {
    const p = { pos: pos(node) };
    if (ts.isVariableStatement(node)) return node.declarationList.declarations.map(d => {
      if (!d.initializer) return fail(d, "Local variables need an initializer");
      const t = type(d.type);
      return { kind: "let", name: name(d.name), init: expr(d.initializer), ...(t ? { type: t } : {}), pos: pos(d) };
    });
    if (ts.isExpressionStatement(node)) {
      const e = node.expression;
      if (ts.isBinaryExpression(e) && ["=", "+=", "-=", "*=", "/="].includes(ts.tokenToString(e.operatorToken.kind)!)) {
        return [{ ...p, kind: "assign", target: expr(e.left), op: ts.tokenToString(e.operatorToken.kind)!, value: expr(e.right) }];
      }
      if (ts.isPostfixUnaryExpression(e) && e.operator === ts.SyntaxKind.PlusPlusToken) {
        return [{ ...p, kind: "assign", target: expr(e.operand), op: "+=", value: { ...p, kind: "num", value: 1 } }];
      }
      return [{ ...p, kind: "expr", expr: expr(e) }];
    }
    if (ts.isIfStatement(node)) return [{ ...p, kind: "if", cond: expr(node.expression), then: block(node.thenStatement), else: node.elseStatement ? block(node.elseStatement) : [] }];
    if (ts.isReturnStatement(node)) return [{ ...p, kind: "return", ...(node.expression ? { value: expr(node.expression) } : {}) }];
    if (ts.isBreakStatement(node) && !node.label) return [{ ...p, kind: "break" }];
    if (ts.isContinueStatement(node) && !node.label) return [{ ...p, kind: "continue" }];
    if (ts.isForStatement(node)) {
      const h = forHeader(node);
      return [{ ...p, kind: "for", name: h.loop, from: h.from, to: h.to, body: block(node.statement) }];
    }
    return fail(node, "Statement is outside the TypeScript subset");
  };
  // for (let i = a; i < b; i++) / i <= b —— 语句级是运行时循环，顶层同名结构是编译期 repeat
  const forHeader = (node: ts.ForStatement): { loop: string; from: Expr; to: Expr } => {
    const p = { pos: pos(node) };
    if (!(node.initializer && ts.isVariableDeclarationList(node.initializer)
        && node.initializer.declarations.length === 1 && node.condition && ts.isBinaryExpression(node.condition)
        && node.incrementor && ts.isPostfixUnaryExpression(node.incrementor) && node.incrementor.operator === ts.SyntaxKind.PlusPlusToken)) {
      fail(node, "Use for (let i = start; i < end; i++)");
    }
    const init = node.initializer as ts.VariableDeclarationList;
    const cond = node.condition as ts.BinaryExpression;
    const incr = node.incrementor as ts.PostfixUnaryExpression;
    const d = init.declarations[0]!;
    const loop = name(d.name);
    const op = cond.operatorToken.kind;
    if (!d.initializer || name(cond.left) !== loop || name(incr.operand) !== loop
        || ![ts.SyntaxKind.LessThanToken, ts.SyntaxKind.LessThanEqualsToken].includes(op)) fail(node, "Use for (let i = start; i < end; i++)");
    const end = expr(cond.right);
    return { loop, from: expr(d.initializer!), to: op === ts.SyntaxKind.LessThanToken
      ? { ...p, kind: "binary", op: "-", left: end, right: { ...p, kind: "num", value: 1 } } : end };
  };
  // 顶层 for：体内只允许 spawn(Type, at?) 与嵌套 for，等价 .rj 的 repeat i in a..b
  const repeatOf = (node: ts.ForStatement): Decl => {
    const h = forHeader(node);
    const body: Decl[] = [];
    const inner = ts.isBlock(node.statement) ? [...node.statement.statements] : [node.statement];
    for (const s of inner) {
      if (ts.isForStatement(s)) {
        body.push(repeatOf(s));
      } else if (ts.isExpressionStatement(s) && ts.isCallExpression(s.expression) && !s.expression.typeArguments
                 && ts.isIdentifier(s.expression.expression) && s.expression.expression.text === "spawn") {
        const call = s.expression, args = call.arguments;
        body.push({ pos: pos(s), kind: "spawn", entity: name(args[0] ?? fail(call, "spawn needs an entity type")),
          ...(args[1] ? { at: expr(args[1]) } : {}) });
      } else fail(s, "Compile-time for only unrolls spawn() calls and nested for");
    }
    return { pos: pos(node), kind: "repeat", name: h.loop, from: h.from, to: h.to, body };
  };
  // 类属性 child(Type, {at/rotate/scale}) 与 anim({flags}?, key(t, {tracks})*) → 子实体/动画条目
  const childOrAnim = (node: ts.Expression, key: string, mp: { pos: Pos }): EntityItem | undefined => {
    if (!ts.isCallExpression(node) || node.typeArguments || !ts.isIdentifier(node.expression)) return undefined;
    const what = node.expression.text;
    if (what === "child") {
      const target = name(node.arguments[0] ?? fail(node, "Use child(Type, {at/rotate/scale})"));
      const values = properties(node.arguments[1]);
      for (const k of values.keys()) if (!["at", "rotate", "scale"].includes(k)) fail(node, `Unknown child option ${k}; use at/rotate/scale`);
      return { ...mp, kind: "child", name: key, entity: target, options: params(values) };
    }
    if (what === "anim") {
      const flags: string[] = [];
      const keys: AnimKey[] = [];
      for (const arg of node.arguments) {
        if (ts.isObjectLiteralExpression(arg) && arg === node.arguments[0]) {
          for (const [flag, value] of properties(arg)) {
            if (!ANIM_FLAGS.has(flag)) fail(arg, `Unknown anim flag ${flag}`);
            if (value.kind === ts.SyntaxKind.TrueKeyword) flags.push(flag);
            else if (value.kind !== ts.SyntaxKind.FalseKeyword) fail(value, "Anim flags are boolean literals");
          }
        } else if (ts.isCallExpression(arg) && !arg.typeArguments && ts.isIdentifier(arg.expression) && arg.expression.text === "key") {
          const time = expr(arg.arguments[0] ?? fail(arg, "key(time, {tracks})"));
          const tracks = params(properties(arg.arguments[1]));
          for (const tr of tracks) if (!ANIM_TRACKS.has(tr.name)) fail(arg, `Unknown anim track ${tr.name}`);
          keys.push({ pos: pos(arg), time, tracks });
        } else fail(arg, "anim(...) takes an optional {flag: true} object then key(t, {track: value}) calls");
      }
      if (!keys.length) fail(node, "anim needs at least one key(t, {...})");
      return { ...mp, kind: "anim", name: key, flags, keys };
    }
    return undefined;
  };
  const properties = (node: ts.Expression | undefined): Map<string, ts.Expression> => {
    if (!node) return new Map();
    if (!ts.isObjectLiteralExpression(node)) return fail(node, "Expected a declaration options object");
    const values = new Map<string, ts.Expression>();
    for (const item of node.properties) {
      if (!ts.isPropertyAssignment(item)) return fail(item, "Only explicit declaration properties are supported");
      const key = name(item.name);
      if (values.has(key)) return fail(item, `Duplicate option ${key}`);
      values.set(key, item.initializer);
    }
    return values;
  };
  const params = (values: Map<string, ts.Expression>): Param[] => [...values].map(([name, node]) => ({ name, value: expr(node), pos: pos(node) }));
  const shape = (node: ts.Expression): { shape: Shape; material?: string; trigger: boolean } => {
    if (!ts.isCallExpression(node)) return fail(node, "Use box({...}), sphere({...}), etc. for a shape");
    let trigger = false;
    if (name(node.expression) === "trigger") {
      trigger = true;
      const inner = node.arguments[0];
      if (!inner || !ts.isCallExpression(inner)) return fail(node, "Use trigger(sphere({...}))");
      node = inner;
    }
    const call = node as ts.CallExpression;
    if (call.arguments.length > 1) return fail(call, "Shapes accept one options object");
    const values = properties(call.arguments[0]);
    const materialNode = values.get("material");
    const material = materialNode ? name(materialNode) : undefined;
    values.delete("material");
    return { shape: { shape: name(call.expression), params: params(values), pos: pos(call) }, trigger, ...(material ? { material } : {}) };
  };
  const callback = (node: ts.Expression | undefined): Stmt[] => {
    if (!node || !ts.isArrowFunction(node) || node.parameters.length || node.modifiers?.length) return fail(node ?? sf, "Use () => { ... } for a declaration callback");
    return block(node.body);
  };
  const decls: Decl[] = [];
  for (const error of (sf as ts.SourceFile & { parseDiagnostics: readonly ts.Diagnostic[] }).parseDiagnostics) {
    const point = sf.getLineAndCharacterOfPosition(error.start ?? 0);
    diagnostics.push(diag("RJD1200", ts.flattenDiagnosticMessageText(error.messageText, " "), { file, line: point.line + 1, col: point.character + 1 }));
  }
  for (const node of sf.statements) {
    try {
      const p = { pos: pos(node) };
      if (ts.isClassDeclaration(node)) {
        if (!node.name || node.heritageClauses || node.typeParameters || node.modifiers?.length) return fail(node, "Use a plain class for an entity");
        const items: EntityItem[] = [];
        for (const member of node.members) {
          if (ts.canHaveModifiers(member) && ts.getModifiers(member)?.length) fail(member, "Entity members cannot have modifiers");
          const key = name(member.name);
          const mp = { pos: pos(member) };
          if (ts.isPropertyDeclaration(member) && member.initializer) {
            const init = member.initializer;
            if (key === "mesh" || key === "collider") {
              const spec = shape(init);
              items.push(key === "mesh" ? { ...mp, kind: "mesh", shape: spec.shape, ...(spec.material ? { material: spec.material } : {}) }
                : { ...mp, kind: "collider", shape: spec.shape, trigger: spec.trigger });
            } else if (key === "rigidbody") items.push({ ...mp, kind: "rigidbody", options: params(properties(init)) });
            else if (["at", "rotate", "scale"].includes(key)) items.push({ ...mp, kind: key as "at" | "rotate" | "scale", value: expr(init) });
            else if (key === "tag") items.push({ ...mp, kind: "tag", name: name(init) });
            else {
              const named = childOrAnim(init, key, mp);
              if (named) items.push(named);
              else {
                const t = type(member.type);
                items.push({ ...mp, kind: "prop", name: key, init: expr(init), ...(t ? { type: t } : {}) });
              }
            }
          } else if (ts.isMethodDeclaration(member) && member.body && !member.asteriskToken && !member.typeParameters) {
            let event;
            if (key === "start" || key === "update") {
              if (member.parameters.length) fail(member, "start/update have no parameters; use dt for elapsed time");
              event = { ...mp, kind: key } as const;
            } else if (/^(collide|trigger)(_|$)/.test(key)) {
              const parameter = member.parameters[0];
              if (!parameter || member.parameters.length !== 1) fail(member, "Collision handlers need one typed entity parameter");
              const t = type(parameter!.type);
              event = { ...mp, kind: key.startsWith("collide") ? "collide" as const : "trigger" as const, param: name(parameter!.name), ...(t ? { type: t } : {}) };
            } else if (key.startsWith("input_") && !member.parameters.length) event = { ...mp, kind: "input" as const, input: key.slice(6) };
            else if (key === "timer" && member.parameters.length === 1 && member.parameters[0]!.initializer) event = { ...mp, kind: "timer" as const, interval: expr(member.parameters[0]!.initializer!) };
            else return fail(member, "Unknown entity handler; use start/update/collide_Name/trigger_Name/input_jump/timer(interval=2)");
            items.push({ ...mp, kind: "handler", handler: { ...mp, event, body: block(member.body) } });
          } else fail(member, "Entity fields need initializers and handlers need bodies");
        }
        decls.push({ ...p, kind: "entity", name: node.name.text, items });
      } else if (ts.isEnumDeclaration(node)) {
        if (node.modifiers?.length) fail(node, "Use a plain enum");
        decls.push({ ...p, kind: "enum", name: name(node.name), members: node.members.map(m => {
          if (m.initializer) fail(m, "Enum members do not take values");
          return { name: name(m.name), pos: pos(m) };
        }) });
      } else if (ts.isForStatement(node)) {
        decls.push(repeatOf(node));
      } else if (ts.isVariableStatement(node)) {
        if (node.declarationList.flags & ts.NodeFlags.Const) fail(node, "Top-level mutable state uses let");
        for (const d of node.declarationList.declarations) {
          if (!d.initializer) fail(d, "State needs an initializer");
          const t = type(d.type);
          decls.push({ kind: "state", name: name(d.name), init: expr(d.initializer!), pos: pos(d), ...(t ? { type: t } : {}) });
        }
      } else if (ts.isFunctionDeclaration(node) && node.name && !node.typeParameters && !node.asteriskToken) {
        if (node.modifiers?.some(modifier => modifier.kind !== ts.SyntaxKind.DeclareKeyword)) fail(node, "Only plain or declare functions are supported");
        const parameters = node.parameters.map(parameter => {
          const t = type(parameter.type);
          if (parameter.dotDotDotToken || parameter.initializer) fail(parameter, "Function parameters cannot be optional, rest, or defaulted");
          return { name: name(parameter.name), ...(t ? { type: t } : {}) };
        });
        const ret = type(node.type);
        const common = { ...p, name: node.name.text, params: parameters, ...(ret ? { ret } : {}) };
        decls.push(node.body ? { ...common, kind: "fn", body: block(node.body) } : { ...common, kind: "extern" });
      } else if (ts.isExpressionStatement(node) && ts.isCallExpression(node.expression)) {
        const call = node.expression, args = call.arguments, key = name(call.expression);
        const get = (i: number): ts.Expression => args[i] ?? fail(call, `Missing argument ${i + 1} to ${key}`);
        const options = () => properties(args[1]);
        if (key === "game") {
          const dimension = name(get(1));
          if (dimension !== "2d" && dimension !== "3d") fail(call, "game dimension must be 2d or 3d");
          decls.push({ ...p, kind: "game", name: name(get(0)), dimension: dimension as "2d" | "3d" });
        } else if (key === "material") decls.push({ ...p, kind: "material", name: name(get(0)), props: params(options()) });
        else if (key === "spawn") decls.push({ ...p, kind: "spawn", entity: name(get(0)), ...(args[1] ? { at: expr(args[1]) } : {}) });
        else if (key === "sky") decls.push({ ...p, kind: "sky", color: expr(get(0)), params: [] });
        else if (key === "when") decls.push({ ...p, kind: "when", cond: expr(get(0)), body: callback(args[1]) });
        else if (key === "audio") decls.push({ ...p, kind: "audio", name: name(get(0)), path: name(get(1)), options: params(properties(args[2])) });
        else if (key === "light") {
          const light = name(get(0));
          if (!["sun", "ambient", "point"].includes(light)) fail(call, "Unsupported light kind");
          decls.push({ ...p, kind: "light", light: light as "sun" | "ambient" | "point", params: params(options()) });
        } else if (key === "camera") {
          const mode = name(get(0)), values = options(), target = values.get("target"), at = values.get("at"), look = values.get("look");
          if (mode !== "fixed" && mode !== "follow") fail(call, "Use fixed or follow camera");
          for (const k of ["target", "at", "look"]) values.delete(k);
          decls.push({ ...p, kind: "camera", mode: mode as "fixed" | "follow", ...(target ? { target: name(target) } : {}),
            ...(at ? { at: expr(at) } : {}), ...(look ? { look: expr(look) } : {}), options: params(values) });
        } else if (["text", "button", "bar"].includes(key)) {
          const values = options(), anchor = values.get("at"); values.delete("at");
          const at = anchor ? name(anchor) : "topLeft";
          const item: UiItem = key === "text" ? { ...p, kind: "text", text: name(get(0)), at, options: params(values) }
            : key === "button" ? { ...p, kind: "button", text: name(get(0)), at, body: callback(args[2]) }
            : { ...p, kind: "bar", bind: expr(get(0)), at, options: params(values) };
          decls.push({ ...p, kind: "ui", items: [item] });
        } else fail(call, "Unknown top-level declaration");
      } else if (!ts.isEmptyStatement(node)) fail(node, "Top-level syntax is outside the TypeScript subset");
    } catch (error) {
      if (!(error instanceof Error) || error.message !== "unsupported TypeScript syntax") throw error;
    }
  }
  return { file, decls };
}
